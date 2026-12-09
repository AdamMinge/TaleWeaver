"""Picking a game's models from every provider the server has set up: what the admin is
offered, what the checks refuse, and what the settings page says about each provider."""

import asyncio
import re
from typing import Any
from uuid import UUID

import pytest
from admin_web_helpers import site
from builders import fixed_live
from fakes import memory_uow_factory
from game_models_helpers import game_with
from llm_fakes import ScriptedLLM
from settings_helpers import DEFAULTS
from taleweaver_server.adapters.llm.router import RoutedLLM
from taleweaver_server.application import model_choices
from taleweaver_server.application.games import NewGame
from taleweaver_server.application.model_choices import ModelChoices, check_model
from taleweaver_server.application.settings import LiveSettings
from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.models import GameOptions

QWEN = "local/qwen3:8b"


def test_a_games_models_may_be_any_available_providers() -> None:
    game = game_with(GameOptions(main_model=QWEN, cheap_model="gpt-6-luna"))
    both = LiveSettings(memory_uow_factory(), DEFAULTS, "openai", frozenset({"openai", "local"}))
    assert both.models_for(game) == (QWEN, "gpt-6-luna")
    cloud = LiveSettings(memory_uow_factory(), DEFAULTS, "openai", frozenset({"openai"}))
    assert cloud.models_for(game) == DEFAULTS.models  # local isn't set up: the server's


def test_check_model_refuses_unavailable_and_empty_local() -> None:
    with pytest.raises(DomainError, match="no local model server"):
        check_model(QWEN, frozenset({"openai"}))
    with pytest.raises(DomainError, match="this server has no anthropic key"):
        check_model("claude-haiku-5-5", frozenset({"openai"}))
    with pytest.raises(DomainError, match="names no model"):
        check_model("local/", frozenset({"local"}))
    check_model("gpt-6-luna", frozenset({"openai"}))
    check_model(QWEN, frozenset({"local"}))
    check_model("my-own-model", frozenset({"openai"}))  # a name no provider claims: kept


async def test_model_choices_lists_defaults_priced_and_local(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    replies: list[Any] = [[QWEN], RuntimeError("down")]

    async def lister() -> list[str]:
        reply = replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return list(reply)

    choices = ModelChoices(fixed_live(), frozenset({"openai", "local"}), lister)
    assert await choices.refresh() == [QWEN]
    known = choices.known()
    assert known[:2] == ["claude-opus-5-5", "claude-haiku-5-5"]  # the server's own first
    assert "gpt-6-luna" in known and QWEN in known and len(known) == len(set(known))
    assert not any(m.startswith("claude-") for m in known[2:])  # no anthropic key here
    assert await choices.refresh() == [QWEN]  # the server went away: the last list stands

    async def slow() -> list[str]:
        await asyncio.sleep(1)
        return ["local/late"]

    monkeypatch.setattr(model_choices, "LIST_TIMEOUT", 0.01)
    patient = ModelChoices(fixed_live(), frozenset({"local"}), slow)
    assert await patient.refresh() == [] and "local/late" not in patient.known()
    assert ModelChoices(fixed_live(), frozenset(), None).providers == frozenset()


class FakeLocal:
    provider = "local"

    async def models(self) -> list[str]:
        return [QWEN]


def game_site(**settings: Any) -> tuple[Any, str]:
    """The admin site on a server with Anthropic and a local server holding QWEN."""
    llm = RoutedLLM({"anthropic": ScriptedLLM([]), "local": FakeLocal()}, default="anthropic")  # type: ignore[dict-item]
    s = site(llm=llm, anthropic_api_key="test-key-not-real", local_url="http://o/v1", **settings)

    async def make() -> str:
        await s.m.publish_base_pack()
        game_id = await s.m.services.create_game.execute(
            NewGame(
                owner_id=s.admin.id,
                pack_id="base",
                archetype_id="soldier",
                hero_name="Mira",
                title="Road",
            )
        )
        return str(game_id)

    game_id = asyncio.run(make())
    s.login()
    return s, game_id


def select(page: str, name: str) -> str:
    found = re.search(rf'<select[^>]*name="{name}"[^>]*>(.*?)</select>', page, re.S)
    assert found, f"no <select name={name}>"
    return found.group(1)


def flash(s: Any, response: Any) -> str:
    assert response.status_code == 303, response.text[:300]
    return str(s.client.get(response.headers["location"]).text)


async def test_choices_are_grouped_by_provider() -> None:
    async def lister() -> list[str]:
        return [QWEN]

    choices = ModelChoices(fixed_live(), frozenset({"openai", "local"}), lister)
    await choices.refresh()
    groups = {g.label: g.models for g in choices.groups()}
    assert list(groups) == ["Anthropic", "OpenAI", "Local"]
    assert groups["Anthropic"] == ("claude-opus-5-5", "claude-haiku-5-5")  # the server's own
    assert "gpt-6-luna" in groups["OpenAI"] and groups["Local"] == (QWEN,)


async def test_only_offered_models_pass() -> None:
    asked: list[int] = []

    async def lister() -> list[str]:
        asked.append(1)
        return [QWEN]

    choices = ModelChoices(fixed_live(), frozenset({"openai", "local"}), lister)
    await choices.check(QWEN)  # not listed yet: the local server is asked again
    assert asked == [1]
    await choices.check("gpt-6-luna")
    with pytest.raises(DomainError, match="has no price on this server"):
        await choices.check("gpt-7-unpriced")
    with pytest.raises(DomainError, match="ollama pull llama9"):
        await choices.check("local/llama9")
    with pytest.raises(DomainError, match="no anthropic key"):
        await choices.check("claude-sonnet-5-5")  # priced, but no key for it
    await choices.check("gpt-7-unpriced", keep=("gpt-7-unpriced",))  # what's saved now stays


def test_the_game_page_offers_every_available_model_in_a_select() -> None:
    s, game_id = game_site()
    page = s.client.get(f"/admin/games/{game_id}").text
    main = select(page, "main")
    assert '<option value="" selected>' in main  # the server's models
    assert '<optgroup label="Local">' in main and f'<option value="{QWEN}">' in main
    assert "claude-haiku-5-5" in select(page, "cheap") and "datalist" not in page
    saved = s.post(f"/admin/games/{game_id}/models", main=QWEN, cheap="claude-haiku-5-5")
    assert "Models saved" in flash(s, saved)
    again = s.client.get(f"/admin/games/{game_id}").text
    assert f'<option value="{QWEN}" selected>' in select(again, "main")
    refused = s.post(f"/admin/games/{game_id}/models", main="claude-9-new", cheap=QWEN)
    assert "claude-9-new has no price on this server" in flash(s, refused)


def test_a_saved_model_no_longer_offered_is_shown_and_kept() -> None:
    from game_models_helpers import give_models

    s, game_id = game_site()
    asyncio.run(give_models(s.m.store, UUID(game_id), ("claude-old-1", "claude-haiku-5-5")))
    main = select(s.client.get(f"/admin/games/{game_id}").text, "main")
    assert '<option value="claude-old-1" selected>claude-old-1 (not offered now)' in main
    kept = s.post(f"/admin/games/{game_id}/models", main="claude-old-1", cheap=QWEN)
    assert "Models saved" in flash(s, kept)


def test_the_settings_page_picks_the_servers_models_from_a_select() -> None:
    s, _ = game_site()
    page = s.client.get("/admin/settings").text
    main = select(page, "main")
    assert '<option value="claude-opus-5-5" selected>' in main and QWEN in main
    assert '<option value="" ' not in main  # the server always has models
    assert "claude-haiku-5-5" in select(page, "cheap")
    assert "Models saved." in flash(s, s.post("/admin/settings/models", main=QWEN, cheap=QWEN))
    assert s.m.services.live.snapshot.models == (QWEN, QWEN)
    refused = s.post("/admin/settings/models", main="claude-9-new", cheap=QWEN)
    assert "claude-9-new has no price on this server" in flash(s, refused)


def test_settings_page_says_which_providers_are_set_up() -> None:
    s = site(openai_api_key="test-key-not-real-0123", local_url="http://ollama.lan:11434/v1")
    s.login()
    page = s.client.get("/admin/settings").text
    assert re.search(r"anthropic</t[hd]>\s*<td>not set up</td>", page), page[:3000]
    assert re.search(r"openai</t[hd]>\s*<td>key set</td>", page)
    assert re.search(r"local</t[hd]>\s*<td>URL set</td>", page)
    assert "test-key-not-real" not in page and "ollama.lan" not in page
