"""Gear: wearing, taking off and drinking, one change at a time."""

import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from builders import FakeClock, user
from fakes import MemoryStore, memory_uow_factory
from pack_builders import FIGHT_ENTRIES, pack_files
from taleweaver_protocol import GearIntent
from taleweaver_server.application.games import CreateGame, GameWorld, LoadGameWorld, NewGame
from taleweaver_server.application.gear import GearError, GearService, gear_view
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.domain.models import GameStatus


@dataclass
class Rack:
    store: MemoryStore
    game_id: UUID
    owner_id: UUID
    service: GearService

    def uow(self) -> Any:
        return memory_uow_factory(self.store)()

    async def world(self) -> GameWorld:
        return await LoadGameWorld(memory_uow_factory(self.store)).execute(
            self.game_id, owner_id=self.owner_id
        )

    async def act(self, action: str, **kw: Any) -> Any:
        intent = GearIntent(member=kw.pop("member", "hero"), action=action, **kw)  # type: ignore[arg-type]
        return await self.service.act(self.game_id, self.owner_id, intent)

    async def hero(self, **update: Any) -> Any:
        async with self.uow() as uow:
            hero = await uow.party.hero(self.game_id)
            if update:
                hero = hero.model_copy(update=update)
                await uow.party.save(self.game_id, hero)
                await uow.commit()
            return hero

    async def bag(self) -> dict[str, int]:
        async with self.uow() as uow:
            return await uow.inventory.counts(self.game_id)

    async def give(self, item: str, n: int = 1) -> None:
        async with self.uow() as uow:
            await uow.inventory.change(self.game_id, item, n)
            await uow.commit()


async def rack() -> Rack:
    store, clock = MemoryStore(), FakeClock()
    factory = memory_uow_factory(store)
    owner = user()
    async with factory() as uow:
        await uow.users.add(owner)
        await uow.commit()
    await PublishPackVersion(factory, clock).execute(pack_files(entries=FIGHT_ENTRIES))
    game_id = await CreateGame(factory, clock, lambda: 7).execute(
        NewGame(
            owner_id=owner.id, pack_id="base", archetype_id="soldier", hero_name="Mira", title="T"
        )
    )
    return Rack(store, game_id, owner.id, GearService(factory, clock))


async def test_view_lists_slots_bag_and_stats() -> None:
    r = await rack()
    await r.give("axe")
    view = gear_view(await r.world(), "")
    assert [w.label for w in view.worn] == ["Main hand", "Off hand", "Armor", "Accessory"]
    main = view.worn[0]
    assert (main.item, main.name) == ("sword", "Sword") and (
        "Attack",
        "slash 4 → —",
    ) in main.compare
    assert view.worn[1].item == "" and view.worn[1].name == "—"
    by_item = {line.item: line for line in view.bag}
    assert [line.name for line in view.bag] == ["Axe", "Potion"]
    assert by_item["potion"].action == "drink" and by_item["potion"].count == 2
    assert (
        by_item["axe"].action == "wear"
        and ("Attack", "slash 4 → slash 6") in by_item["axe"].compare
    )
    assert ("Attack", "slash 4") in view.stats and view.hp == "44/44" and view.mp == "11/11"
    assert view.members == [("hero", "Mira")] and view.member == "hero"


async def test_wear_swaps_and_puts_the_old_item_back() -> None:
    r = await rack()
    await r.give("axe")
    step = await r.act("wear", item="axe")
    assert [b.text for b in step.blocks] == ["Mira wears Axe; Sword goes back in the bag."]
    assert (await r.hero()).equipment["main_hand"] == "axe"
    assert (await r.bag()) == {"potion": 2, "sword": 1}
    view = step.screen.view
    assert ("Attack", "slash 6") in view.stats and view.done == step.blocks[0].text
    off = await r.act("take_off", slot="main_hand")
    assert [b.text for b in off.blocks] == ["Mira takes off Axe."]
    assert "main_hand" not in (await r.hero()).equipment and (await r.bag())["axe"] == 1
    plain = await r.act("wear", item="sword")
    assert [b.text for b in plain.blocks] == ["Mira wears Sword."]


async def test_take_off_and_drink() -> None:
    r = await rack()
    with pytest.raises(GearError, match="already at full health"):
        await r.act("use", item="potion")
    await r.hero(hp=10)
    step = await r.act("use", item="potion")
    assert [b.text for b in step.blocks] == ["Mira drinks Potion: +10 HP."]
    assert (await r.bag())["potion"] == 1 and (await r.hero()).hp == 20


async def test_refusals() -> None:
    r = await rack()
    with pytest.raises(GearError, match="isn't in the bag"):
        await r.act("wear", item="axe")
    with pytest.raises(GearError, match="nothing is worn there"):
        await r.act("take_off", slot="off_hand")
    await r.give("greataxe")
    with pytest.raises(GearError, match=re.escape("needs level 3 (Mira is L1)")):
        await r.act("wear", item="greataxe")
    with pytest.raises(GearError, match="No one in the party is called"):
        await r.act("look", member="bram")
    async with r.uow() as uow:
        state = await uow.games.get_state(r.game_id)
        await uow.games.save_state(state.model_copy(update={"pending_fight": {"x": 1}}))
        await uow.commit()
    with pytest.raises(GearError, match=re.escape("Not during a fight.")):
        await r.act("look")
    async with r.uow() as uow:
        await uow.games.save_state(state)
        await uow.games.set_status(r.game_id, GameStatus.ENDED)
        await uow.commit()
    with pytest.raises(GearError, match=re.escape("This story has ended.")):
        await r.act("look")
    assert await r.bag() == {"greataxe": 1, "potion": 2}


async def test_too_hurt_to_take_off() -> None:
    r = await rack()
    await r.give("mail")
    await r.act("wear", item="mail")
    await r.hero(hp=1)
    with pytest.raises(GearError, match="too hurt for that change of gear"):
        await r.act("take_off", slot="armor")
    hero = await r.hero()
    assert hero.equipment["armor"] == "mail" and hero.hp == 1
