"""`/model`: an admin switches this game's models between turns, to try a local model
against a cloud one in play."""

from typing import Any

from api_helpers import MemoryApp, memory_app
from fakes import memory_uow_factory
from llm_fakes import ScriptedLLM
from taleweaver_protocol import ErrorMessage, Panel, ServerMessage
from taleweaver_server.adapters.llm.router import RoutedLLM
from taleweaver_server.application.games import NewGame
from taleweaver_server.domain.models import User, UserRole

QWEN = "local/qwen3:8b"


class Table:
    def __init__(self, m: MemoryApp, game_id: Any, owner: User) -> None:
        self.m, self.game_id = m, game_id
        self.player = owner
        self.admin = owner.model_copy(update={"role": UserRole.ADMIN})

    async def run(self, line: str, user: User | None = None) -> ServerMessage:
        name, *args = line.lstrip("/").split()
        (reply,) = await self.m.services.commands.run(self.game_id, user or self.admin, name, args)
        return reply

    async def panel(self, line: str) -> dict[str, str]:
        reply = await self.run(line)
        assert isinstance(reply, Panel) and reply.title == "Models", reply
        return dict(reply.rows)

    async def stored(self) -> tuple[str, str]:
        async with memory_uow_factory(self.m.store)() as uow:
            game = await uow.games.get(self.game_id)
        assert game is not None
        return game.options.main_model, game.options.cheap_model


class FakeLocal:
    provider = "local"

    async def models(self) -> list[str]:
        return [QWEN]


async def table() -> Table:
    llm = RoutedLLM({"openai": ScriptedLLM([]), "local": FakeLocal()}, default="openai")  # type: ignore[dict-item]
    m = memory_app(
        llm=llm, llm_provider="openai", openai_api_key="test-key-not-real", local_url="http://o/v1"
    )
    owner = await m.add_user()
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
    return Table(m, game_id, owner)


async def test_model_is_for_admins_only() -> None:
    t = await table()
    refused = await t.run("/model", t.player)
    assert isinstance(refused, ErrorMessage) and refused.message.startswith(
        "unknown command: /model"
    )
    (catalog_help,) = await t.m.services.commands.run(t.game_id, t.player, "help", [])
    assert isinstance(catalog_help, Panel)
    assert not any(u.startswith("/model") for u, _ in catalog_help.rows)


async def test_model_shows_sets_and_resets() -> None:
    t = await table()
    shown = await t.panel("/model")
    assert shown["Main"] == "gpt-6.2-astra (server's)"
    assert shown["Providers"] == "local, openai" and "gpt-6-luna" in shown["Choices"]
    one = await t.panel(f"/model {QWEN}")
    assert await t.stored() == (QWEN, QWEN) and one["Main"] == QWEN == one["Cheap"]
    two = await t.panel(f"/model {QWEN} gpt-6-luna")
    assert await t.stored() == (QWEN, "gpt-6-luna") and two["Cheap"] == "gpt-6-luna"
    reset = await t.panel("/model reset")
    assert await t.stored() == ("", "")
    assert reset["Main"].endswith("(server's)") and reset["Cheap"].endswith("(server's)")


async def test_model_refuses_what_cant_run() -> None:
    t = await table()
    await t.panel("/model gpt-6-luna")
    for line, words in [
        ("/model local/", "names no model"),
        ("/model claude-haiku-5-5", "no anthropic key"),
        ("/model gpt-7-unpriced", "has no price on this server"),
        ("/model local/llama9", "ollama pull llama9"),
        (f"/model {QWEN} gpt-6-luna extra", "/model [main] [cheap] | reset"),
    ]:
        reply = await t.run(line)
        assert isinstance(reply, ErrorMessage) and words in reply.message, (line, reply)
    assert await t.stored() == ("gpt-6-luna", "gpt-6-luna")


async def test_model_suggestions_list_known_models() -> None:
    t = await table()
    world = await t.m.services.load_world.execute(t.game_id, owner_id=t.admin.id)
    catalog = t.m.services.commands.catalog(world, t.admin)
    (entry,) = [c for c in catalog.commands if c.name == "model"]
    values = [c.value for c in entry.choices]
    assert values == t.m.services.model_choices.known() and "gpt-6-luna" in values
    player_catalog = t.m.services.commands.catalog(world, t.player)
    assert "model" not in [c.name for c in player_catalog.commands]
