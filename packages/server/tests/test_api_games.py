from api_helpers import client, login, memory_app

NEW_GAME = {
    "pack_id": "base",
    "archetype_id": "soldier",
    "hero_name": "Mira",
    "title": "Drowned Road",
    "premise": "A caravan vanished.",
}


async def test_packs_and_archetypes() -> None:
    m = memory_app()
    await m.add_user()
    await m.publish_base_pack()
    async with client(m.app) as c:
        auth = await login(c)
        packs = (await c.get("/packs", headers=auth)).json()
        assert [(p["pack_id"], p["revision"]) for p in packs] == [("base", 1)]
        archetypes = (await c.get("/packs/base/archetypes", headers=auth)).json()
        assert [a["id"] for a in archetypes] == ["soldier", "scout"]
        assert archetypes[0]["attributes"]["might"] == 4
        missing = await c.get("/packs/nope/archetypes", headers=auth)
        assert missing.status_code == 404 and missing.json()["code"] == "not_found"


async def test_create_list_and_archive() -> None:
    m = memory_app()
    await m.add_user()
    await m.publish_base_pack()
    async with client(m.app) as c:
        auth = await login(c)
        created = await c.post("/games", json=NEW_GAME, headers=auth)
        assert created.status_code == 201
        game_id = created.json()["id"]
        listed = (await c.get("/games", headers=auth)).json()
        assert [(g["id"], g["hero_name"], g["hero_level"], g["status"]) for g in listed] == [
            (game_id, "Mira", 1, "active")
        ]
        assert (await c.delete(f"/games/{game_id}", headers=auth)).status_code == 204
        assert (await c.get("/games", headers=auth)).json() == []


async def test_other_players_game_is_not_found() -> None:
    m = memory_app()
    await m.add_user()
    await m.add_user("bob")
    await m.publish_base_pack()
    async with client(m.app) as c:
        game_id = (await c.post("/games", json=NEW_GAME, headers=await login(c))).json()["id"]
        r = await c.delete(f"/games/{game_id}", headers=await login(c, "bob"))
    assert r.status_code == 404


async def test_unknown_pack_and_bad_request() -> None:
    m = memory_app()
    await m.add_user()
    await m.publish_base_pack()
    async with client(m.app) as c:
        auth = await login(c)
        unknown = await c.post("/games", json=NEW_GAME | {"pack_id": "nope"}, headers=auth)
        blank = await c.post("/games", json=NEW_GAME | {"hero_name": "   "}, headers=auth)
        missing = await c.post("/games", json={"pack_id": "base"}, headers=auth)
    assert unknown.status_code == 404
    assert blank.status_code == 422 and blank.json()["code"] == "invalid_request"
    assert missing.status_code == 422
