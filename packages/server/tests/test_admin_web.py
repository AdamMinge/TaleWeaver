"""The admin pages over HTTP: who gets in, the session cookie, CSRF, and the dashboard."""

import asyncio
import re
from decimal import Decimal
from typing import Any

from admin_web_helpers import Site, site
from api_helpers import PASSWORD
from fakes import memory_uow_factory
from taleweaver_server.application.games import NewGame
from taleweaver_server.domain.models import User, UserRole


def test_login_sets_a_strict_http_only_cookie() -> None:
    s = site()
    wrong = s.login(password="not the password at all")
    assert wrong.status_code == 200 and "Wrong username or password." in wrong.text
    ok = s.login()
    assert ok.status_code == 303 and ok.headers["location"] == "/admin"
    cookie = ok.headers["set-cookie"]
    assert cookie.startswith("tw_admin=") and "HttpOnly" in cookie
    assert "SameSite=strict" in cookie or "SameSite=Strict" in cookie
    assert "Path=/admin" in cookie and "Secure" not in cookie
    assert s.client.get("/admin").status_code == 200


def test_prod_cookie_is_secure() -> None:
    s = site(environment="prod", admin_password="a long enough admin password")
    assert "Secure" in s.login().headers["set-cookie"]


def test_pages_redirect_without_a_session() -> None:
    s = site()
    page = s.client.get("/admin", follow_redirects=False)
    assert page.status_code == 303 and page.headers["location"] == "/admin/login"
    s.client.cookies.set("tw_admin", "made-up", path="/admin")
    again = s.client.get("/admin", follow_redirects=False)
    assert again.status_code == 303
    assert s.client.get("/admin/login").status_code == 200


def test_players_and_disabled_admins_are_refused() -> None:
    s = site()
    player = s.login("mira")
    assert player.status_code == 200 and "Admins only." in player.text
    assert "tw_admin" not in player.headers.get("set-cookie", "")
    s.login()

    async def disable() -> None:
        async with memory_uow_factory(s.m.store)() as uow:
            await uow.users.set_disabled(s.admin.id, True)
            await uow.commit()

    asyncio.run(disable())
    assert s.client.get("/admin", follow_redirects=False).status_code == 303


def test_a_header_token_is_not_a_session() -> None:
    s = site()

    async def token() -> str:
        _, raw = await s.m.services.login.execute("root", PASSWORD)
        return raw

    raw = asyncio.run(token())
    page = s.client.get(
        "/admin", headers={"Authorization": f"Bearer {raw}"}, follow_redirects=False
    )
    assert page.status_code == 303


def test_logout_revokes_the_token() -> None:
    s = site()
    s.login()
    raw = s.client.cookies.get("tw_admin")
    out = s.client.post("/admin/logout", data={"csrf": s.csrf()}, follow_redirects=False)
    assert out.status_code == 303 and out.headers["location"] == "/admin/login"
    s.client.cookies.set("tw_admin", raw or "", path="/admin")
    assert s.client.get("/admin", follow_redirects=False).status_code == 303


def test_post_without_csrf_is_refused() -> None:
    s = site()
    s.login()
    missing = s.client.post("/admin/logout", data={}, follow_redirects=False)
    assert missing.status_code == 403 and "The form expired" in missing.text
    wrong = s.client.post("/admin/logout", data={"csrf": "0" * 64}, follow_redirects=False)
    assert wrong.status_code == 403
    assert s.client.get("/admin").status_code == 200  # still signed in


def test_dashboard_shows_spend_jobs_and_games_escaped() -> None:
    s = site()

    async def a_game() -> None:
        await s.m.publish_base_pack()
        owner = next(u for u in await _users(s) if u.username == "mira")
        await s.m.services.create_game.execute(
            NewGame(
                owner_id=owner.id,
                pack_id="base",
                archetype_id="soldier",
                hero_name="Mira",
                title="<script>x",
            )
        )

    asyncio.run(a_game())
    s.login()
    page = s.client.get("/admin").text
    assert "&lt;script&gt;x" in page and "<script>x" not in page
    assert "Spend today" in page and "$0.00" in page and "queued" in page
    assert 'name="csrf"' in page and "Sign out" in page


async def _users(s: Site) -> list[User]:
    async with memory_uow_factory(s.m.store)() as uow:
        return await uow.users.list()


# --- users, invites and the audit log --------------------------------------------------


def post(s: Site, path: str, **form: str) -> Any:
    return s.client.post(path, data={"csrf": s.csrf(), **form}, follow_redirects=False)


def test_users_page_lists_spend_and_limits() -> None:
    s = site()
    s.login()
    page = s.client.get("/admin/users").text
    assert "mira" in page and "root" in page and "$2.00" in page and "$20.00" in page
    assert "default" in page


def test_create_user_from_the_form_then_log_in_as_them() -> None:
    s = site()
    s.login()
    made = post(s, "/admin/users", username="bram", password="a fine password", role="player")
    assert made.status_code == 303 and "/admin/users" in made.headers["location"]
    user, _ = asyncio.run(s.m.services.login.execute("bram", "a fine password"))
    assert user.username == "bram" and user.role == UserRole.PLAYER
    taken = post(s, "/admin/users", username="bram", password="a fine password", role="player")
    assert "already taken" in s.client.get(taken.headers["location"]).text


def test_invite_shows_the_code_once() -> None:
    s = site()
    s.login()
    shown = post(s, "/admin/invites", role="player")
    assert shown.status_code == 200
    code = re.search(r'<code class="secret">([^<]+)</code>', shown.text)
    assert code, shown.text[:800]
    assert "won't be shown again" in shown.text
    for path in ("/admin/users", "/admin/audit", "/admin"):
        assert code.group(1) not in s.client.get(path).text
    assert "invite" in s.client.get("/admin/audit").text


def test_limits_form_sets_and_clears() -> None:
    s = site()
    s.login()
    done = post(s, "/admin/users/mira/limits", daily="5", monthly="")
    assert done.status_code == 303
    page = s.client.get("/admin/users/mira").text
    assert "$5.00" in page and "$20.00" in page
    post(s, "/admin/users/mira/limits", daily="", monthly="")
    assert "$5.00" not in s.client.get("/admin/users/mira").text
    bad = post(s, "/admin/users/mira/limits", daily="lots", monthly="")
    assert "isn&#39;t an amount" in s.client.get(bad.headers["location"]).text


def test_disable_enable_and_reset_from_the_user_page() -> None:
    s = site()
    s.login()
    _, mira_token = asyncio.run(s.m.services.login.execute("mira", PASSWORD))
    reset = post(s, "/admin/users/mira/password", password="another fine password")
    assert reset.status_code == 303
    from taleweaver_server.domain.errors import UnauthorizedError

    try:
        asyncio.run(s.m.services.authenticate.execute(mira_token))
        raise AssertionError("the old token still works")
    except UnauthorizedError:
        pass
    assert s.client.get("/admin").status_code == 200  # the admin's own session survives
    post(s, "/admin/users/mira/disable")
    assert "disabled" in s.client.get("/admin/users/mira").text.lower()
    post(s, "/admin/users/mira/enable")
    user, _ = asyncio.run(s.m.services.login.execute("mira", "another fine password"))
    assert user.username == "mira"


def test_cannot_disable_yourself_shows_the_message() -> None:
    s = site()
    s.login()
    refused = post(s, "/admin/users/root/disable")
    assert (
        "You can&#39;t disable your own account." in s.client.get(refused.headers["location"]).text
    )
    assert s.client.get("/admin").status_code == 200


def test_audit_page_pages_newest_first() -> None:
    from datetime import timedelta
    from uuid import uuid4

    from taleweaver_server.domain.models import AuditEntry

    s = site()

    async def many() -> None:
        async with memory_uow_factory(s.m.store)() as uow:
            for i in range(60):
                await uow.audit.add(
                    AuditEntry(
                        id=uuid4(),
                        at=s.m.clock() + timedelta(minutes=i),
                        admin_id=s.admin.id,
                        action="set_limits",
                        target=f"user{i:02}",
                    )
                )
            await uow.commit()

    asyncio.run(many())
    s.login()
    first = s.client.get("/admin/audit").text
    assert "user59" in first and "user10" in first and "user09" not in first
    assert first.index("user59") < first.index("user58")
    second = s.client.get("/admin/audit?page=2").text
    assert "user09" in second and "user00" in second and "user10" not in second


def test_no_hash_in_any_page() -> None:
    s = site()
    s.login()
    post(s, "/admin/users", username="bram", password="a fine password", role="player")
    for path in (
        "/admin",
        "/admin/users",
        "/admin/users/mira",
        "/admin/users/bram",
        "/admin/audit",
    ):
        page = s.client.get(path).text
        assert "plain:" not in page and "$argon2" not in page, path


def test_every_form_has_csrf() -> None:
    s = site()
    s.login()
    for path in ("/admin", "/admin/users", "/admin/users/mira", "/admin/audit"):
        page = s.client.get(path).text
        forms = re.findall(r'<form method="post".*?</form>', page, re.S)
        assert forms, path
        for form in forms:
            assert 'name="csrf"' in form, (path, form[:200])


def test_audit_page_tolerates_a_bad_page_number() -> None:
    s = site()
    s.login()
    for bad in ("abc", "-3", "0", "99999999999999999999"):
        assert s.client.get(f"/admin/audit?page={bad}").status_code == 200, bad


def test_messages_never_come_from_the_url() -> None:
    s = site()
    phish = s.client.get("/admin/login?error=Your+password+was+reset;+use+the+emailed+one").text
    assert "emailed" not in phish
    s.login()
    assert "Hacked" not in s.client.get("/admin?done=Hacked").text
    refused = post(s, "/admin/users/root/disable")
    assert "?" not in refused.headers["location"]  # no message in the URL
    shown = s.client.get(refused.headers["location"]).text
    assert "You can&#39;t disable your own account." in shown
    again = s.client.get(refused.headers["location"]).text  # shown once
    assert "disable your own account" not in again


def test_admin_pages_send_hardening_headers() -> None:
    s = site()
    for path in ("/admin/login", "/admin/static/admin.css"):
        headers = s.client.get(path).headers
        expected = "no-cache" if "/static/" in path else "no-store"
        assert headers["cache-control"] == expected, path
        assert headers["x-frame-options"] == "DENY"
        assert headers["content-security-policy"] == CSP
        assert headers["referrer-policy"] == "same-origin"
        assert headers["x-content-type-options"] == "nosniff"
    s.login()
    assert s.client.get("/admin").headers["cache-control"] == "no-store"


def test_limits_check_scale_and_range() -> None:
    s = site()
    s.login()
    tiny = post(s, "/admin/users/mira/limits", daily="0.005", monthly="")
    assert "A limit can have at most two decimals." in s.client.get(tiny.headers["location"]).text
    huge = post(s, "/admin/users/mira/limits", daily="1e9", monthly="")
    assert "A limit must be below 100,000,000." in s.client.get(huge.headers["location"]).text
    ok = post(s, "/admin/users/mira/limits", daily="99999999.99", monthly="")
    assert "Limits saved." in s.client.get(ok.headers["location"]).text


def test_non_ascii_csrf_is_refused_not_a_500() -> None:
    s = site()
    s.login()
    refused = s.client.post("/admin/logout", data={"csrf": "\u00e9" * 64}, follow_redirects=False)
    assert refused.status_code == 403


# --- the games inspector ---------------------------------------------------------------


def with_game(title: str = "Drowned Road") -> tuple[Site, str]:
    s = site()

    async def make() -> str:
        await s.m.publish_base_pack()
        owner = next(u for u in await _users(s) if u.username == "mira")
        game_id = await s.m.services.create_game.execute(
            NewGame(
                owner_id=owner.id,
                pack_id="base",
                archetype_id="soldier",
                hero_name="Mira",
                title=title,
            )
        )
        from taleweaver_server.domain.models import NewBlock

        async with memory_uow_factory(s.m.store)() as uow:
            await uow.story.append(
                game_id, 0, [NewBlock(kind="narration", text="<b>bold</b> words")], s.m.clock()
            )
            await uow.commit()
        return str(game_id)

    return s, asyncio.run(make())


def test_games_page_filters() -> None:
    s, game_id = with_game()
    s.login()
    assert game_id in s.client.get("/admin/games").text
    assert game_id not in s.client.get("/admin/games?status=ended").text
    assert game_id in s.client.get("/admin/games?owner=mira&q=drown").text
    assert game_id not in s.client.get("/admin/games?owner=nobody").text
    assert s.client.get("/admin/games?page=abc&status=weird").status_code == 200


def test_game_page_escapes_story_plans_and_titles() -> None:
    s, game_id = with_game("<i>Road</i>")
    s.login()
    page = s.client.get(f"/admin/games/{game_id}").text
    assert "&lt;i&gt;Road&lt;/i&gt;" in page and "<i>Road</i>" not in page
    assert "&lt;b&gt;bold&lt;/b&gt; words" in page
    assert "Mira" in page and "potion" in page


def test_export_downloads_as_an_attachment() -> None:
    s, game_id = with_game()
    s.login()
    got = s.client.get(f"/admin/games/{game_id}/export")
    assert got.status_code == 200 and got.headers["content-type"].startswith("application/json")
    assert (
        got.headers["content-disposition"]
        == f'attachment; filename="taleweaver-game-{game_id}.json"'
    )
    assert got.json()["game"]["id"] == game_id


def test_delete_flow_with_a_wrong_then_right_title() -> None:
    s, game_id = with_game()
    s.login()
    form = s.client.get(f"/admin/games/{game_id}/delete").text
    assert "Drowned Road" in form and 'name="csrf"' in form
    wrong = post(s, f"/admin/games/{game_id}/delete", title="drowned road")
    assert "Type the game&#39;s title to delete it." in s.client.get(wrong.headers["location"]).text
    right = post(s, f"/admin/games/{game_id}/delete", title="Drowned Road")
    assert right.headers["location"] == "/admin/games"
    assert "Deleted" in s.client.get("/admin/games").text
    assert s.client.get(f"/admin/games/{game_id}").status_code == 404


def test_archive_from_the_game_page() -> None:
    s, game_id = with_game()
    s.login()
    done = post(s, f"/admin/games/{game_id}/archive")
    assert done.status_code == 303
    assert "archived" in s.client.get(f"/admin/games/{game_id}").text


def test_bad_game_ids_are_404_pages() -> None:
    s = site()
    s.login()
    for path in ("/admin/games/not-a-uuid", f"/admin/games/{'0' * 8}-0000-0000-0000-{'0' * 12}"):
        got = s.client.get(path)
        assert got.status_code == 404 and "No such game" in got.text, path


def test_an_open_connection_to_a_deleted_game_gets_not_found() -> None:
    from starlette.websockets import WebSocketDisconnect
    from taleweaver_protocol import (
        CLOSE_NOT_FOUND,
        PROTOCOL_VERSION,
        Command,
        ErrorMessage,
        Hello,
        parse_server_message,
    )

    s, game_id = with_game()
    _, token = asyncio.run(s.m.services.login.execute("mira", PASSWORD))
    with s.client.websocket_connect(
        f"/api/v1/games/{game_id}/play", headers={"Authorization": f"Bearer {token}"}
    ) as ws:
        ws.send_text(Hello(protocol_version=PROTOCOL_VERSION).model_dump_json())
        ws.receive_text()  # welcome
        s.login()
        post(s, f"/admin/games/{game_id}/delete", title="Drowned Road")
        ws.send_text(Command(name="party").model_dump_json())
        seen = []
        try:
            while True:
                seen.append(parse_server_message(ws.receive_text()))
        except WebSocketDisconnect as e:
            code = e.code
    assert code == CLOSE_NOT_FOUND
    assert any(isinstance(m, ErrorMessage) and m.code == "not_found" for m in seen)


# --- the data browser ------------------------------------------------------------------


def test_data_index_and_a_table_page() -> None:
    s, game_id = with_game()
    s.login()
    index = s.client.get("/admin/data").text
    assert "story_blocks" in index and "auth_tokens" not in index
    page = s.client.get(f"/admin/data/story_blocks?game={game_id}").text
    assert "words" in page and "seq" in page


def test_data_unknown_table_is_404() -> None:
    s = site()
    s.login()
    for name in ("auth_tokens", "nope", "users;drop"):
        assert s.client.get(f"/admin/data/{name}").status_code == 404, name


def test_data_bad_game_and_page_values_are_ignored() -> None:
    s, _ = with_game()
    s.login()
    for query in ("game=not-a-uuid", "page=-4", "page=abc", "game=&page=999999999999"):
        assert s.client.get(f"/admin/data/story_blocks?{query}").status_code == 200, query
    assert s.client.get("/admin/data/users?game=" + "1" * 36).status_code == 200


def test_data_cells_are_escaped_and_cut() -> None:
    s, game_id = with_game()

    async def note() -> None:
        async with memory_uow_factory(s.m.store)() as uow:
            await uow.notes.add(UUID(game_id), "<script>" + "y" * 400, s.m.clock())
            await uow.commit()

    from uuid import UUID

    asyncio.run(note())
    s.login()
    page = s.client.get(f"/admin/data/notes?game={game_id}").text
    assert "&lt;script&gt;" in page and "<script>y" not in page
    assert "y" * 300 not in page and "…" in page


def test_the_data_index_groups_and_counts_the_tables() -> None:
    s, _ = with_game()
    s.login()
    index = s.client.get("/admin/data").text
    players, games, system = (index.index(f">{g}</h3>") for g in ("Players", "Games", "System"))
    assert players < index.index('<code class="fw-bold">users</code>') < games
    assert games < index.index('<code class="fw-bold">turns</code>') < system
    assert system < index.index('<code class="fw-bold">jobs</code>')
    users = re.search(r'users</code>\s*<span class="h3 m-0 tw-num">(\d+)</span>', index)
    assert users and users.group(1) == "2"  # root and mira
    assert "What the player reads, block by block." in index


def test_a_table_is_searched_ordered_and_paged_keeping_its_filters() -> None:
    s, game_id = with_game()
    s.login()
    page = s.client.get(f"/admin/data/story_blocks?game={game_id}&q=BOLD&order=oldest").text
    assert "&lt;b&gt;bold&lt;/b&gt; words" in page
    assert 'value="BOLD"' in page and '<option value="oldest" selected>' in page
    assert f'<option value="{game_id}" selected>Drowned Road' in page  # the game, by title
    assert "1\N{EN DASH}1 of 1" in page
    none = s.client.get("/admin/data/story_blocks?q=nothing-like-this").text
    assert "No rows match." in none


def test_a_game_id_names_its_game_and_scopes_to_it() -> None:
    s, game_id = with_game()
    s.login()
    page = s.client.get("/admin/data/story_blocks?view=table").text
    link = f'href="/admin/data/story_blocks?view=table&amp;game={game_id}"'
    assert link in page and ">Drowned Road</a>" in page
    scoped = s.client.get(f"/admin/data/story_blocks?game={game_id}").text
    assert f'href="/admin/games/{game_id}">Drowned Road</a>' in scoped


def test_wide_tables_open_as_cards_with_their_json_whole() -> None:
    s, game_id = with_game()
    s.login()
    cards = s.client.get(f"/admin/data/party_members?game={game_id}").text
    assert 'class="tw-fields tw-data-card' in cards and '<pre class="tw-pre tw-json">' in cards
    assert "&#34;name&#34;: &#34;Mira&#34;" in cards  # the sheet, indented
    table = s.client.get(f"/admin/data/party_members?game={game_id}&view=table").text
    assert "tw-data-card" not in table and 'class="tw-json-short"' in table
    narrow = s.client.get("/admin/data/users").text
    assert "tw-data-card" not in narrow and ">no</span>" in narrow  # disabled: a badge


# --- packs ----------------------------------------------------------------------------


def _zip_bytes(**files: str) -> bytes:
    import io
    import zipfile

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        for name, text in files.items():
            z.writestr(name.replace("__", "."), text)
    return buffer.getvalue()


def test_packs_page_upload_report_publish_flow() -> None:
    from pack_builders import pack_files

    s = site()
    asyncio.run(s.m.publish_base_pack())
    s.login()
    newer = pack_files(version=2, setting="# A darker world")
    files = {"pack__yml": newer.manifest, "setting__md": newer.setting}
    files |= {name.replace(".", "__"): text for name, text in newer.entries.items()}
    data = _zip_bytes(**files)
    report = s.client.post(
        "/admin/packs/upload",
        data={"csrf": s.csrf("/admin/packs")},
        files={"file": ("base.zip", data, "application/zip")},
        follow_redirects=False,
    )
    assert report.status_code == 200 and "draft" in report.text.lower() and "item" in report.text
    version_id = re.search(r"/admin/packs/versions/([0-9a-f-]{36})/publish", report.text)
    assert version_id, report.text[:600]
    packs = s.client.get("/admin/packs").text
    assert "r2" in packs and "draft" in packs.lower()
    done = post(s, f"/admin/packs/versions/{version_id.group(1)}/publish")
    assert done.status_code == 303 and "Published" in s.client.get(done.headers["location"]).text


def test_upload_refusal_shows_the_sentence() -> None:
    s = site()
    s.login()
    refused = s.client.post(
        "/admin/packs/upload",
        data={"csrf": s.csrf("/admin/packs")},
        files={"file": ("x.zip", b"not a zip", "application/zip")},
        follow_redirects=False,
    )
    assert "That file isn&#39;t a zip." in s.client.get(refused.headers["location"]).text


def test_export_downloads_a_zip() -> None:
    import io
    import zipfile

    s = site()
    asyncio.run(s.m.publish_base_pack())
    s.login()
    page = s.client.get("/admin/packs").text
    link = re.search(r'href="(/admin/packs/versions/[0-9a-f-]{36}/export)"', page)
    assert link, page[:600]
    got = s.client.get(link.group(1))
    assert got.headers["content-type"] == "application/zip"
    assert got.headers["content-disposition"] == 'attachment; filename="base-r1.zip"'
    assert "pack.yml" in zipfile.ZipFile(io.BytesIO(got.content)).namelist()


DEFAULT_BADGE = '<span class="badge bg-green-lt">default</span>'


def test_browse_entries_and_make_default() -> None:
    s = site()
    asyncio.run(s.m.publish_base_pack())
    s.login()
    page = s.client.get("/admin/packs/base").text
    browse = re.search(r'href="(/admin/packs/versions/[0-9a-f-]{36}/entries)"', page)
    assert browse, page[:600]
    kinds = s.client.get(browse.group(1)).text
    assert "archetype" in kinds and "item" in kinds
    items = s.client.get(browse.group(1) + "?kind=item").text
    assert "sword" in items and "main hand" in items
    sword = s.client.get(browse.group(1) + "/item/sword").text
    assert "&#34;slot&#34;: &#34;main_hand&#34;" in sword  # the whole entry, as JSON
    assert DEFAULT_BADGE not in s.client.get("/admin/packs").text
    done = post(s, "/admin/packs/base/default")
    assert done.status_code == 303
    after = s.client.get(done.headers["location"]).text
    assert "base is now the default pack." in after and DEFAULT_BADGE in after
    _, raw = asyncio.run(s.m.services.login.execute("root", PASSWORD))
    listed = s.client.get("/api/v1/packs", headers={"Authorization": f"Bearer {raw}"})
    assert listed.json()[0]["default"] is True


# --- settings ---------------------------------------------------------------------------


def test_settings_page_shows_keys_only_as_set_or_not_set() -> None:
    s = site(anthropic_api_key="test-key-not-real-0123456789")
    s.login()
    page = s.client.get("/admin/settings").text
    assert "test-key-not-real" not in page and "0123456789" not in page
    assert re.search(r"Anthropic key</t[hd]>\s*<td>set</td>", page), page[:2000]
    assert re.search(r"OpenAI key</t[hd]>\s*<td>not set</td>", page)
    assert "claude-opus-5-5" in page and "$20.00" in page
    assert 'href="/admin/settings"' in page and 'href="/admin/packs"' in page


def test_settings_forms_save_and_refuse_with_sentences() -> None:
    s = site()
    s.login()

    def flash(response: Any) -> str:
        assert response.status_code == 303, response.text[:300]
        return s.client.get(response.headers["location"]).text

    assert "gpt-6.2-astra is an openai model" in flash(
        post(s, "/admin/settings/models", main="gpt-6.2-astra", cheap="claude-haiku-5-5")
    )
    assert "Models saved." in flash(
        post(s, "/admin/settings/models", main="claude-sonnet-5-5", cheap="claude-haiku-5-5")
    )
    assert s.m.services.live.snapshot.models[0] == "claude-sonnet-5-5"
    assert "The memory window is 2 to 50 turns." in flash(
        post(s, "/admin/settings/memory", window="1", idle_minutes="20")
    )
    assert "isn&#39;t a whole number" in flash(
        post(s, "/admin/settings/memory", window="many", idle_minutes="20")
    )
    assert "Memory cadence saved." in flash(
        post(s, "/admin/settings/memory", window="12", idle_minutes="45")
    )
    prices = {"input": "2", "output": "10", "cache_read": "0.1", "cache_write": "2.5"}
    assert "Prices saved for claude-sonnet-5-5." in flash(
        post(s, "/admin/settings/prices", model="claude-sonnet-5-5", **prices)
    )
    assert "0 or more" in flash(
        post(s, "/admin/settings/prices", model="claude-sonnet-5-5", **(prices | {"input": "-1"}))
    )
    assert "Override removed for claude-sonnet-5-5." in flash(
        post(s, "/admin/settings/prices", model="claude-sonnet-5-5", remove="1")
    )
    assert "Default limits saved." in flash(
        post(s, "/admin/settings/limits", daily="3.50", monthly="30")
    )
    assert "A limit can&#39;t be negative." in flash(
        post(s, "/admin/settings/limits", daily="-1", monthly="30")
    )
    assert s.m.services.live.snapshot.daily_limit == Decimal("3.50")


# --- the Tabler shell ---------------------------------------------------------------------

CSP = "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'"


def every_admin_page() -> tuple[Site, list[str]]:
    s, game_id = with_game()
    s.login()
    paths = [
        "/admin",
        "/admin/users",
        "/admin/users/mira",
        "/admin/users/mira/delete",
        "/admin/invites",
        "/admin/jobs",
        "/admin/audit",
        "/admin/games",
        f"/admin/games/{game_id}",
        f"/admin/games/{game_id}/delete",
        "/admin/data",
        "/admin/packs",
        "/admin/packs/base",
        "/admin/settings",
    ]
    data = re.search(r'href="(/admin/data/[a-z_]+)"', s.client.get("/admin/data").text)
    entries = re.search(
        r'href="(/admin/packs/versions/[0-9a-f-]{36}/entries)"',
        s.client.get("/admin/packs/base").text,
    )
    assert data and entries
    browse = entries.group(1)
    previews = [f"{browse}?kind=item", f"{browse}?q=sword", f"{browse}/item/sword"]
    tables = [f"/admin/data/turns?game={game_id}", "/admin/data/story_blocks?q=words&view=table"]
    return s, [*paths, data.group(1), *tables, browse, *previews, f"{browse}/archetype/soldier"]


def test_every_admin_page_loads_only_its_own_files() -> None:
    s, paths = every_admin_page()
    pages = {path: s.client.get(path) for path in paths}
    s.client.post("/admin/logout", data={"csrf": s.csrf()})
    pages["/admin/login"] = s.client.get("/admin/login")
    for path, response in pages.items():
        assert response.status_code == 200, path
        html = response.text
        assert "/admin/static/tabler/tabler.min.css" in html, path
        assert "/admin/static/tabler/tabler.min.js" in html and "/admin/static/admin.js" in html, (
            path
        )
        for tag in re.findall(r"<script\b[^>]*>", html):
            src = re.search(r'src="([^"]+)"', tag)
            assert src and src.group(1).startswith("/admin/static/"), (path, tag)
        for tag in re.findall(r"<link\b[^>]*>", html):
            href = re.search(r'href="([^"]+)"', tag)
            assert href and href.group(1).startswith("/admin/static/"), (path, tag)
        assert 'style="' not in html and "<style" not in html, path
    for asset in ("tabler/tabler.min.css", "tabler/tabler.min.js", "admin.js", "tabler/LICENSE"):
        assert s.client.get(f"/admin/static/{asset}").status_code == 200, asset


def test_the_sidebar_marks_the_current_page() -> None:
    s = site()
    s.login()
    users = s.client.get("/admin/users").text
    assert re.search(r'nav-item active">\s*<a[^>]*href="/admin/users"', users)
    assert not re.search(r'nav-item active">\s*<a[^>]*href="/admin/games"', users)
    dashboard = s.client.get("/admin").text
    assert re.search(r'nav-item active">\s*<a[^>]*href="/admin"', dashboard)


def test_flash_messages_are_alerts() -> None:
    s = site()
    s.login()
    done = post(s, "/admin/users/mira/limits", daily="5", monthly="")
    shown = s.client.get(done.headers["location"]).text
    assert re.search(r'class="alert alert-success[^"]*"[^>]*>[\s\S]*Limits saved\.', shown)
    refused = post(s, "/admin/users/root/disable")
    shown = s.client.get(refused.headers["location"]).text
    assert re.search(r'class="alert alert-danger[^"]*"[^>]*>[\s\S]*disable your own account', shown)


# --- the pages on Tabler -------------------------------------------------------------------


def test_dashboard_shows_stat_cards() -> None:
    s = site()
    s.login()
    page = s.client.get("/admin").text
    assert page.count('class="card card-sm"') >= 4
    for label in ("Spend today", "This month", "Jobs queued", "Jobs failed"):
        assert label in page, label


def test_lists_show_status_badges() -> None:
    s, _ = with_game()
    s.login()
    games = s.client.get("/admin/games").text
    assert re.search(r'class="badge [^"]*"[^>]*>\s*active\s*<', games)
    packs = s.client.get("/admin/packs").text
    assert re.search(r'class="badge [^"]*"[^>]*>\s*published\s*<', packs)
    users = s.client.get("/admin/users").text
    assert re.search(r'class="badge [^"]*"[^>]*>\s*active\s*<', users)


def test_destructive_buttons_are_red() -> None:
    s, game_id = with_game()
    s.login()
    delete = s.client.get(f"/admin/games/{game_id}/delete").text
    assert re.search(
        r'class="btn btn-danger[^"]*"[^>]*>[^<]*(<svg[\s\S]*?</svg>)?\s*Delete for good', delete
    )
    user = s.client.get("/admin/users/mira").text
    assert re.search(r'class="btn btn-outline-danger[^"]*"[^>]*>[\s\S]*?Disable', user)


def test_tables_scroll_on_narrow_screens() -> None:
    s, paths = every_admin_page()
    for path in paths:
        page = s.client.get(path).text
        assert page.count("<table") == page.count('class="table-responsive'), path


# --- review fixes ----------------------------------------------------------------------------


def test_static_files_are_revalidated_not_downloaded_again() -> None:
    s = site()
    first = s.client.get("/admin/static/tabler/tabler.min.css")
    assert first.headers["cache-control"] == "no-cache" and first.headers.get("etag")
    again = s.client.get(
        "/admin/static/tabler/tabler.min.css", headers={"If-None-Match": first.headers["etag"]}
    )
    assert again.status_code == 304
    assert again.headers["x-content-type-options"] == "nosniff"


def test_the_game_page_names_each_pager_and_old_wording_stays() -> None:
    s, game_id = with_game()
    s.login()
    pager = s.client.get(f"/admin/games/{game_id}?turns=2&story=2").text
    assert "Newer turns" in pager and "Newer story" in pager
    assert "Save a model's prices" in s.client.get("/admin/settings").text
    assert "per game" in s.client.get("/admin/data").text
    s.client.post("/admin/logout", data={"csrf": s.csrf()})
    assert 'form method="post" action="/admin/login">' in s.client.get("/admin/login").text


def test_the_game_page_sets_models() -> None:
    s, game_id = with_game()
    s.login()
    page = s.client.get(f"/admin/games/{game_id}").text
    assert f'action="/admin/games/{game_id}/models"' in page
    done = post(
        s, f"/admin/games/{game_id}/models", main="claude-sonnet-5-5", cheap="claude-opus-5"
    )
    shown = s.client.get(done.headers["location"]).text
    assert "Models saved for this game." in shown and 'value="claude-sonnet-5-5"' in shown
    refused = post(s, f"/admin/games/{game_id}/models", main="gpt-6.2-astra", cheap="claude-opus-5")
    assert "openai model" in s.client.get(refused.headers["location"]).text


def admin_routes(routes: Any, prefix: str = "") -> list[tuple[str, str]]:
    """Every (method, path) the app serves, through included routers."""
    from starlette.routing import Route

    found: list[tuple[str, str]] = []
    for r in routes:
        if hasattr(r, "include_context"):
            found += admin_routes(r.original_router.routes, prefix + r.include_context.prefix)
        elif isinstance(r, Route):
            found += [(m, prefix + r.path) for m in sorted((r.methods or set()) - {"HEAD"})]
    return sorted(p for p in found if p[1].startswith("/admin"))


ADMIN_ROUTES = [
    ("GET", "/admin"),
    ("GET", "/admin/audit"),
    ("GET", "/admin/data"),
    ("GET", "/admin/data/{name}"),
    ("GET", "/admin/games"),
    ("GET", "/admin/games/{game_id}"),
    ("GET", "/admin/games/{game_id}/delete"),
    ("GET", "/admin/games/{game_id}/export"),
    ("GET", "/admin/invites"),
    ("GET", "/admin/jobs"),
    ("GET", "/admin/login"),
    ("GET", "/admin/packs"),
    ("GET", "/admin/packs/versions/{version_id}/entries"),
    ("GET", "/admin/packs/versions/{version_id}/entries/{kind}/{entry_id}"),
    ("GET", "/admin/packs/versions/{version_id}/export"),
    ("GET", "/admin/packs/{pack_id}"),
    ("GET", "/admin/packs/{pack_id}/pictures"),
    ("GET", "/admin/pictures/{key:path}"),
    ("GET", "/admin/settings"),
    ("GET", "/admin/users"),
    ("GET", "/admin/users/{username}"),
    ("GET", "/admin/users/{username}/delete"),
    ("POST", "/admin/games/{game_id}/archive"),
    ("POST", "/admin/games/{game_id}/delete"),
    ("POST", "/admin/games/{game_id}/models"),
    ("POST", "/admin/invites"),
    ("POST", "/admin/invites/{invite_id}/revoke"),
    ("POST", "/admin/jobs/{job_id}/cancel"),
    ("POST", "/admin/jobs/{job_id}/retry"),
    ("POST", "/admin/login"),
    ("POST", "/admin/logout"),
    ("POST", "/admin/packs/default/clear"),
    ("POST", "/admin/packs/upload"),
    ("POST", "/admin/packs/versions/{version_id}/discard"),
    ("POST", "/admin/packs/versions/{version_id}/publish"),
    ("POST", "/admin/packs/{pack_id}/default"),
    ("POST", "/admin/packs/{pack_id}/pictures/{action}"),
    ("POST", "/admin/pictures/remake"),
    ("POST", "/admin/settings/limits"),
    ("POST", "/admin/settings/memory"),
    ("POST", "/admin/settings/models"),
    ("POST", "/admin/settings/prices"),
    ("POST", "/admin/users"),
    ("POST", "/admin/users/{username}/delete"),
    ("POST", "/admin/users/{username}/disable"),
    ("POST", "/admin/users/{username}/enable"),
    ("POST", "/admin/users/{username}/limits"),
    ("POST", "/admin/users/{username}/password"),
    ("POST", "/admin/users/{username}/role"),
    ("POST", "/admin/users/{username}/sign-out"),
]


def test_the_admin_route_table_is_pinned() -> None:
    assert admin_routes(site().m.app.routes) == ADMIN_ROUTES


def test_every_admin_post_refuses_a_missing_csrf() -> None:
    from uuid import uuid4

    s = site()
    s.login()
    posts = [path for method, path in ADMIN_ROUTES if method == "POST" and path != "/admin/login"]
    assert len(posts) == 27
    for path in posts:
        url = re.sub(r"\{(username)\}", "mira", path)
        url = re.sub(r"\{\w+\}", str(uuid4()), url)
        refused = s.client.post(url, data={}, follow_redirects=False)
        assert refused.status_code == 403 and "The form expired" in refused.text, (
            path,
            refused.status_code,
        )


# --- plan 10: admin fixes ----------------------------------------------------------------


def test_uploading_without_a_file_says_so() -> None:
    s = site()
    s.login()
    sent = s.client.post(
        "/admin/packs/upload", data={"csrf": s.csrf("/admin/packs")}, follow_redirects=False
    )
    assert sent.status_code == 303 and sent.headers["location"] == "/admin/packs"
    assert "Choose a zip file to upload." in s.client.get("/admin/packs").text


def test_the_game_pagers_keep_each_others_page() -> None:
    s, game_id = with_game()
    s.login()
    page = s.client.get(f"/admin/games/{game_id}?turns=2&story=3").text
    newer_turns = re.search(r'href="([^"]*)"[^>]*>\s*Newer turns', page)
    newer_story = re.search(r'href="([^"]*)"[^>]*>\s*Newer story', page)
    assert newer_turns and "turns=1" in newer_turns[1] and "story=3" in newer_turns[1]
    assert newer_story and "story=2" in newer_story[1] and "turns=2" in newer_story[1]


def test_the_games_inspector_marks_test_games() -> None:
    from taleweaver_server.domain.models import GameOptions

    s, real_id = with_game()

    async def make_test_game() -> str:
        owner = next(u for u in await _users(s) if u.username == "mira")
        new = NewGame(
            owner_id=owner.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="A test game",
            options=GameOptions(sandbox="fight_two_wolves"),
        )
        return str(await s.m.services.create_game.execute(new))

    test_id = asyncio.run(make_test_game())
    s.login()
    games = s.client.get("/admin/games").text
    row = re.search(r"A test game.*?</tr>", games, re.S)
    assert row and re.search(r'class="badge [^"]*"[^>]*>\s*test\s*<', row[0])
    real = re.search(r"Drowned Road.*?</tr>", games, re.S)
    assert real and ">test<" not in real[0].replace(" ", "")
    page = s.client.get(f"/admin/games/{test_id}").text
    assert re.search(r'class="badge [^"]*"[^>]*>\s*test\s*<', page)
    assert real_id


def test_the_dashboard_and_user_page_mark_test_games() -> None:
    from taleweaver_server.domain.models import GameOptions

    s, _ = with_game()

    async def make_test_game() -> None:
        owner = next(u for u in await _users(s) if u.username == "mira")
        new = NewGame(
            owner_id=owner.id,
            pack_id="base",
            archetype_id="soldier",
            hero_name="Mira",
            title="A test game",
            options=GameOptions(sandbox="fight_two_wolves"),
        )
        await s.m.services.create_game.execute(new)

    asyncio.run(make_test_game())
    s.login()
    for path in ("/admin", "/admin/users/mira"):
        page = s.client.get(path).text
        row = re.search(r"A test game.*?</tr>", page, re.S)
        assert row and re.search(r'class="badge [^"]*"[^>]*>\s*test\s*<', row[0]), path


def test_a_form_parsed_by_the_csrf_check_is_closed(monkeypatch: Any) -> None:
    from starlette.datastructures import FormData

    closed: list[bool] = []
    original = FormData.close

    async def close(self: FormData) -> None:
        closed.append(True)
        await original(self)

    monkeypatch.setattr(FormData, "close", close)
    s = site()
    s.login()
    s.client.post(
        "/admin/logout",
        data={"csrf": s.csrf()},
        files={"extra": ("x.txt", b"a file nobody asked for", "text/plain")},
        follow_redirects=False,
    )
    assert closed  # logout takes no form fields: the CSRF check's parse is closed too


def test_an_admins_play_token_does_not_open_the_panel() -> None:
    s = site()

    async def token() -> str:
        _, raw = await s.m.services.login.execute("root", PASSWORD)  # a play sign-in
        return raw

    s.client.cookies.set("tw_admin", asyncio.run(token()), path="/admin")
    assert s.client.get("/admin", follow_redirects=False).status_code == 303


def test_the_admin_cookie_lasts_a_week_at_most() -> None:
    cookie = site().login().headers["set-cookie"]
    assert "Max-Age=604800" in cookie
