"""The games inspector: everything about one game, archive, delete and export."""

import json
import re
from dataclasses import dataclass
from uuid import UUID, uuid4

import pytest
from api_helpers import MemoryApp, memory_app
from brain_builders import OPENING
from fakes import memory_uow_factory
from llm_fakes import ScriptedLLM
from taleweaver_server.application.admin_games import (
    ArchiveGameAsAdmin,
    DeleteGame,
    ExportGame,
    InspectGame,
    SearchGames,
)
from taleweaver_server.application.games import NewGame
from taleweaver_server.application.model_choices import ModelChoices
from taleweaver_server.domain.errors import DomainError, NotFoundError
from taleweaver_server.domain.memory import Fact
from taleweaver_server.domain.models import GameStatus, User, UserRole
from taleweaver_server.domain.world import Entity, EntityKind


class Sink:
    async def chunk(self, text: str) -> None:
        pass

    async def send(self, message: object) -> None:
        pass


@dataclass
class Desk:
    m: MemoryApp
    admin: User
    owner: User
    game_id: UUID

    @property
    def factory(self):  # type: ignore[no-untyped-def]
        return memory_uow_factory(self.m.store)

    async def audit(self) -> list[str]:
        async with self.factory() as uow:
            return [e.action for e in await uow.audit.recent(50, 0)]


async def desk() -> Desk:
    m = memory_app(llm=ScriptedLLM(list(OPENING), model="claude-opus-5-5"))
    admin = await m.add_user("root", role=UserRole.ADMIN)
    owner = await m.add_user("mira")
    await m.publish_base_pack()
    game_id = await m.services.create_game.execute(
        NewGame(
            owner_id=owner.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="Drowned Road",
        )
    )
    assert m.services.game_master is not None
    await m.services.game_master.opening(game_id, owner.id, Sink())  # a turn, a story, usage
    async with memory_uow_factory(m.store)() as uow:
        await uow.entities.put(
            Entity(
                game_id=game_id,
                id="cult",
                kind=EntityKind.FACTION,
                name="The Cult",
                summary="hidden",
                secret=True,
                created_turn=0,
                updated_turn=0,
            )
        )
        await uow.memory.add_fact(
            Fact(
                id=uuid4(),
                game_id=game_id,
                subject_id="cult",
                text="The cult took the wagons.",
                secret=True,
                created_turn=0,
            )
        )
        await uow.notes.add(game_id, "remember the ferryman", m.clock())
        await uow.commit()
    return Desk(m, admin, owner, game_id)


async def test_search_by_status_owner_and_title() -> None:
    d = await desk()
    search = SearchGames(d.factory)
    page = await search.execute(d.admin, "", "", "", 1)
    assert [r.title for r in page.rows] == ["Drowned Road"] and page.paging.pages == 1
    assert (await search.execute(d.admin, "ended", "", "", 1)).rows == []
    assert (await search.execute(d.admin, "", "nobody", "", 1)).rows == []
    assert len((await search.execute(d.admin, "", "mira", "drown", 1)).rows) == 1


async def test_inspection_has_everything_secrets_marked() -> None:
    d = await desk()
    seen = await InspectGame(d.factory).execute(d.admin, d.game_id, 1, 1)
    assert seen.game.title == "Drowned Road" and seen.owner == "mira"
    assert seen.state.turn == 0 and seen.party[0].title.startswith("Mira")
    assert seen.inventory == {"potion": 2}
    assert any(e.id == "cult" and e.secret for e in seen.entities)
    assert any(f.secret and "wagons" in f.text for f in seen.facts)
    assert [t.number for t in seen.turns] == [0] and seen.story and not seen.story_more
    assert seen.usage_total > 0 and seen.usage


async def test_delete_needs_the_exact_title_and_is_audited() -> None:
    d = await desk()
    delete = DeleteGame(d.factory, d.m.clock)
    with pytest.raises(DomainError, match=re.escape("Type the game's title to delete it.")):
        await delete.execute(d.admin, d.game_id, "drowned road")
    await delete.execute(d.admin, d.game_id, "Drowned Road")
    async with d.factory() as uow:
        assert await uow.games.get(d.game_id) is None
        assert await uow.usage.spent(d.owner.id, d.m.clock().replace(year=2000)) > 0
    assert await d.audit() == ["delete_game"]
    with pytest.raises(NotFoundError):
        await InspectGame(d.factory).execute(d.admin, d.game_id, 1, 1)


async def test_export_bundle_round_trips_and_has_no_secrets() -> None:
    d = await desk()
    bundle = await ExportGame(d.factory, d.m.clock).execute(d.admin, d.game_id)
    text = json.dumps(bundle)
    again = json.loads(text)
    for section in (
        "format",
        "exported_at",
        "game",
        "state",
        "content",
        "party",
        "inventory",
        "entities",
        "facts",
        "memory_docs",
        "turns",
        "story",
        "notes",
        "usage",
    ):
        assert section in again, section
    assert again["format"] == 1 and again["game"]["title"] == "Drowned Road"
    assert again["notes"][0]["text"] == "remember the ferryman"
    for forbidden in ("password_hash", "token_hash", "code_hash", "embedding"):
        assert f'"{forbidden}"' not in text, forbidden
    assert "plain:" not in text
    assert await d.audit() == ["export_game"]


async def test_archive_is_audited() -> None:
    d = await desk()
    await ArchiveGameAsAdmin(d.factory, d.m.clock).execute(d.admin, d.game_id)
    async with d.factory() as uow:
        game = await uow.games.get(d.game_id)
    assert game is not None and game.status == GameStatus.ARCHIVED
    assert await d.audit() == ["archive_game"]
    seen = await InspectGame(d.factory).execute(d.admin, d.game_id, 1, 1)  # still inspectable
    assert seen.game.status == GameStatus.ARCHIVED


async def test_players_are_forbidden_and_unknown_games_not_found() -> None:
    from taleweaver_server.domain.errors import ForbiddenError

    d = await desk()
    with pytest.raises(ForbiddenError):
        await InspectGame(d.factory).execute(d.owner, d.game_id, 1, 1)
    with pytest.raises(NotFoundError):
        await ExportGame(d.factory, d.m.clock).execute(d.admin, uuid4())


async def test_delete_matches_titles_with_odd_whitespace() -> None:
    d = await desk()
    odd = await d.m.services.create_game.execute(
        NewGame(
            owner_id=d.owner.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="Drowned  Road\tPart 2",
        )
    )
    delete = DeleteGame(d.factory, d.m.clock)
    with pytest.raises(DomainError):
        await delete.execute(d.admin, odd, "Drowned Road Part 3")
    # What an admin can type: the whitespace collapses, as the page shows it.
    assert await delete.execute(d.admin, odd, " Drowned Road Part 2 ") == "Drowned  Road\tPart 2"
    with pytest.raises(DomainError):  # case still matters
        await delete.execute(d.admin, d.game_id, "drowned road")


async def test_set_game_models_validates_audits_and_clears() -> None:
    from builders import fixed_live
    from taleweaver_server.application.admin_games import SetGameModels

    d = await desk()
    live = fixed_live(d.factory)
    choices = ModelChoices(live, frozenset({"anthropic"}), None)
    set_models = SetGameModels(d.factory, d.m.clock, live, choices)
    for main, cheap, sentence in [
        ("gpt-6.2-astra", "claude-opus-5", "gpt-6.2-astra is an openai model"),
        ("", "claude-opus-5", "Set both models, or neither."),
        ("claude sonnet", "claude-opus-5", "isn't a model id"),
    ]:
        with pytest.raises(DomainError, match=re.escape(sentence)):
            await set_models.execute(d.admin, d.game_id, main, cheap)
    await set_models.execute(d.admin, d.game_id, "claude-sonnet-5-5", "claude-opus-5")
    async with d.factory() as uow:
        game = await uow.games.get(d.game_id)
    assert game is not None and (game.options.main_model, game.options.cheap_model) == (
        "claude-sonnet-5-5",
        "claude-opus-5",
    )
    d.m.clock.advance(seconds=1)
    await set_models.execute(d.admin, d.game_id, "", "")  # back to the server's
    async with d.factory() as uow:
        game = await uow.games.get(d.game_id)
    assert game is not None and game.options.main_model == "" == game.options.cheap_model
    assert await d.audit() == ["set_game_models", "set_game_models"]
    async with d.factory() as uow:
        entries = await uow.audit.recent(50, 0)
    assert all(e.detail["game"] == str(d.game_id) for e in entries)  # titles can repeat
