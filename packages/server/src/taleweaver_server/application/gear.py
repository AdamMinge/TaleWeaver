"""Gear: one member's worn slots beside the party's bag. Each change happens at once,
with its own line in the story; the engine decides what can be worn or used."""

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

from taleweaver_engine.character import CharacterSheet, current_hp_mp, sheet_stats
from taleweaver_engine.content import Item, Slot
from taleweaver_engine.equipment import (
    NO_ATTACK,
    WEARABLE,
    EquipmentError,
    StatChange,
    can_equip,
    equip,
    preview,
    preview_unequip,
    stat_numbers,
    unequip,
    usable_outside_combat,
    use_outside_combat,
)
from taleweaver_protocol import GearIntent, GearLine, GearView, ScreenState, ServerMessage, WornLine

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.models import NewBlock, StoredBlock
from taleweaver_server.domain.ports import Clock, UnitOfWork, UnitOfWorkFactory

from .command_base import CommandContext, CommandError, member
from .games import GameWorld, closed_reason, locked_world, world_in
from .pictures.paths import game_picture
from .views import item_rows

ONLY_IN_A_FIGHT = "only in a fight"


class GearError(DomainError):
    """A gear change that can't happen; the message is for the player."""


def _rows(changes: Sequence[StatChange]) -> list[tuple[str, str]]:
    return [(c.label, f"{c.before} → {c.after}") for c in changes]


def _label(slot: Slot) -> str:
    return slot.value.replace("_", " ").capitalize()


def _member(world: GameWorld, wanted: str) -> CharacterSheet:
    try:
        return member(world, [wanted] if wanted else [])
    except CommandError as e:
        raise GearError(str(e)) from None


def hp_mp(sheet: CharacterSheet, world: GameWorld) -> tuple[str, str]:
    """ "30/44", "5/11": HP and MP as a member's row shows them."""
    stats = sheet_stats(sheet, world.registry)
    hp, mp = current_hp_mp(sheet, stats)
    return f"{hp}/{stats.max_hp}", f"{mp}/{stats.max_mp}"


def gear_view(world: GameWorld, member_id: str, *, done: str = "") -> GearView:
    sheet = _member(world, member_id)
    registry = world.registry
    worn = []
    for slot in WEARABLE:
        item_id = sheet.equipment.get(slot)
        item = registry.find(Item, item_id) if item_id else None
        worn.append(
            WornLine(
                slot=slot.value,
                label=_label(slot),
                item=item_id or "",
                name=item.name if item else (item_id or NO_ATTACK),
                about=item_rows(item, registry) if item else [],
                compare=_rows(preview_unequip(sheet, slot, registry)) if item_id else [],
                picture=game_picture(world.game.id, "item", item_id) if item_id else "",
            )
        )
    bag = []
    items = [(i, registry.find(Item, i)) for i, n in world.inventory.items() if n > 0]
    for item_id, item in sorted(((i, it) for i, it in items if it), key=lambda p: p[1].name):
        action, note, compare = "", "", []
        if item.slot in WEARABLE:
            reason = can_equip(sheet, item)
            action, note = ("", reason) if reason else ("wear", "")
            compare = [] if reason else _rows(preview(sheet, item, registry))
        elif item.use is not None:
            action, note = ("drink", "") if usable_outside_combat(item) else ("", ONLY_IN_A_FIGHT)
        bag.append(
            GearLine(
                item=item_id,
                name=item.name,
                count=world.inventory[item_id],
                action=action,
                note=note,
                about=item_rows(item, registry),
                compare=compare,
                picture=game_picture(world.game.id, "item", item_id),
            )
        )
    hp, mp = hp_mp(sheet, world)
    return GearView(
        member=sheet.id,
        members=[(s.id, s.name) for s in world.party],
        worn=worn,
        bag=bag,
        stats=list(stat_numbers(sheet, registry).items()),
        hp=hp,
        mp=mp,
        done=done,
    )


@dataclass(frozen=True)
class GearStep:
    screen: ScreenState
    blocks: list[StoredBlock]


def _carried(world: GameWorld, item_id: str) -> Item:
    item = world.registry.find(Item, item_id)
    if item is None or world.inventory.get(item_id, 0) < 1:
        raise GearError(f"{item.name if item else 'That'} isn't in the bag.")
    return item


class GearService:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory = uow_factory
        self._clock = clock

    async def act(self, game_id: UUID, owner_id: UUID, intent: GearIntent) -> GearStep:
        async with locked_world(self._uow_factory, game_id, owner_id, GearError) as (uow, world):
            sheet = _member(world, intent.member)
            if intent.action == "look":
                return GearStep(ScreenState(screen="gear", view=gear_view(world, sheet.id)), [])
            try:
                line = await self._change(uow, world, sheet, intent)
            except EquipmentError as e:
                raise GearError(str(e)) from None
            blocks = await uow.story.append(
                game_id, world.state.turn, [NewBlock(kind="change", text=line)], self._clock()
            )
            after = await world_in(uow, game_id, owner_id)
            await uow.commit()
        view = gear_view(after, sheet.id, done=line)
        return GearStep(ScreenState(screen="gear", view=view), blocks)

    @staticmethod
    async def _change(
        uow: UnitOfWork, world: GameWorld, sheet: CharacterSheet, intent: GearIntent
    ) -> str:
        game_id, registry = world.game.id, world.registry
        if intent.action == "take_off":
            slot = next((s for s in WEARABLE if s.value == intent.slot), None)
            if slot is None or slot not in sheet.equipment:
                raise GearError("nothing is worn there")
            done = unequip(sheet, slot, registry)
            await uow.party.save(game_id, done.sheet)
            off = registry.find(Item, done.displaced or "")
            await uow.inventory.change(game_id, done.displaced or "", 1)
            return f"{sheet.name} takes off {off.name if off else done.displaced}."
        item = _carried(world, intent.item)
        if intent.action == "wear":
            worn = equip(sheet, item, registry)
            await uow.party.save(game_id, worn.sheet)
            await uow.inventory.change(game_id, item.id, -1)
            if worn.displaced is None:
                return f"{sheet.name} wears {item.name}."
            await uow.inventory.change(game_id, worn.displaced, 1)
            old = registry.find(Item, worn.displaced)
            back = old.name if old else worn.displaced
            return f"{sheet.name} wears {item.name}; {back} goes back in the bag."
        used = use_outside_combat(sheet, item, registry)
        await uow.party.save(game_id, used.sheet)
        await uow.inventory.change(game_id, item.id, -1)
        return f"{sheet.name} drinks {item.name}: {used.text}."


@dataclass(frozen=True)
class GearCommand:
    """`/gear [who]`: its answer is the gear screen."""

    name: str = "gear"
    usage: str = "/gear [who]"
    help: str = "wear, take off or drink, for one member"
    admin_only: bool = False

    async def run(self, ctx: CommandContext, args: Sequence[str]) -> list[ServerMessage]:
        if reason := closed_reason(ctx.world):
            raise CommandError(reason)
        sheet = member(ctx.world, args)
        return [ScreenState(screen="gear", view=gear_view(ctx.world, sheet.id))]
