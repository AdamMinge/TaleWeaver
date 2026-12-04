"""Test games have no game master: no model call ever, even on a server that has one."""

import asyncio
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from api_helpers import MemoryApp, memory_app
from llm_fakes import ScriptedLLM
from pack_builders import FIGHT_ENTRIES
from starlette.testclient import TestClient
from taleweaver_protocol import Action, Command, ErrorMessage, ScreenState, StoryBlock, TurnDone
from taleweaver_server.domain.models import UserRole
from taleweaver_server.domain.sandbox import Scenario
from test_play_ws import hello, intent, receive, remember, until_done

NO_GM = "No game master in test mode."
BOSS = Scenario.model_validate(
    {
        "id": "boss",
        "title": "Fight · a boss",
        "summary": "a wolf boss",
        "pack": "base",
        "hero": {"archetype": "soldier", "name": "Mira", "level": 3},
        "inventory": {"potion": 2},
        "coins": 10,
        "opens": {"fight": {"foes": [{"creature": "wolf", "name": "Pack Leader", "boss": True}]}},
    }
)
SHOP = Scenario.model_validate(
    {
        "id": "shop",
        "title": "Shop · potions",
        "summary": "a merchant",
        "pack": "base",
        "hero": {"archetype": "soldier", "name": "Mira"},
        "coins": 30,
        "merchant": {"id": "haske", "name": "Old Haske", "stock": {"potion": 3}},
        "opens": {"shop": "haske"},
    }
)


class Scenarios:
    def all(self) -> list[Scenario]:
        return [BOSS, SHOP]

    def get(self, id: str) -> Scenario | None:
        return next((s for s in self.all() if s.id == id), None)


@dataclass
class Desk:
    m: MemoryApp
    llm: ScriptedLLM
    token: str

    def start(self, scenario_id: str) -> UUID:
        async def go() -> UUID:
            admin = next(u for u in await self.users() if u.username == "root")
            return await self.m.services.start_scenario.execute(admin, scenario_id)

        return asyncio.run(go())

    async def users(self) -> list[Any]:
        from fakes import memory_uow_factory

        async with memory_uow_factory(self.m.store)() as uow:
            return await uow.users.list()

    def socket(self, client: TestClient, game_id: UUID) -> Any:
        return client.websocket_connect(
            f"/api/v1/games/{game_id}/play", headers={"Authorization": f"Bearer {self.token}"}
        )


def desk() -> Desk:
    llm = ScriptedLLM([], model="claude-opus-5-5")  # any call would fail the test

    async def make() -> Desk:
        m = memory_app(llm=llm, scenarios=Scenarios())
        await m.add_user("root", role=UserRole.ADMIN)
        await m.publish_base_pack(FIGHT_ENTRIES)
        from api_helpers import PASSWORD

        _, token = await m.services.login.execute("root", PASSWORD)
        return Desk(m, llm, token)

    return asyncio.run(make())


def test_a_test_game_never_calls_the_model() -> None:
    d = desk()
    game_id = d.start("boss")
    with TestClient(d.m.app) as client, d.socket(client, game_id) as ws:
        hello(ws)
        screen = remember(receive(ws))  # the fight, shown on connect: no opening turn
        for _ in range(200):
            if screen.view.outcome:
                break
            screen = remember(intent(ws, "Attack"))
        assert screen.view.outcome in ("victory", "defeat")
        after = until_done(ws)
        story = [m.text for m in after if isinstance(m, StoryBlock)]
        assert story and story[-1].startswith(("Victory.", "Defeat."))
        ws.send_text(Action(text="I look around").model_dump_json())
        refused = receive(ws)
        ws.send_text(Command(name="retry").model_dump_json())
        retried = receive(ws)
    for reply in (refused, retried):
        assert isinstance(reply, ErrorMessage) and reply.code == "gm_off" and reply.message == NO_GM
    assert d.llm.calls == []


def test_connecting_to_a_shop_scenario_runs_no_opening() -> None:
    d = desk()
    game_id = d.start("shop")
    with TestClient(d.m.app) as client, d.socket(client, game_id) as ws:
        hello(ws)
        ws.send_text(Command(name="shop", args=["haske"]).model_dump_json())
        shop = receive(ws)
    assert isinstance(shop, ScreenState) and shop.screen == "shop"
    assert not isinstance(shop, TurnDone) and d.llm.calls == []
