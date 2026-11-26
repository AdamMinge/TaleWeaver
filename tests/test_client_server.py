"""The real client against the real server (in-memory storage), in one process."""

import httpx
from api_helpers import PASSWORD, memory_app
from taleweaver_client.api import ApiClient
from taleweaver_protocol import NewGameRequest
from taleweaver_server.domain.models import UserRole


async def test_api_client_against_the_real_server() -> None:
    m = memory_app()
    await m.add_user("root", role=UserRole.ADMIN)
    await m.publish_base_pack()
    transport = httpx.ASGITransport(app=m.app)
    async with ApiClient("http://test", transport=transport) as anonymous:
        admin = anonymous.with_token((await anonymous.login("root", PASSWORD)).token)
        invite = await admin.create_invite()
        joined = await anonymous.redeem_invite(invite.code, "mira", "a long password")
        player = anonymous.with_token(joined.token)
        assert (await player.me()).username == "mira"
        assert [p.pack_id for p in await player.packs()] == ["base"]
        archetype = (await player.archetypes("base"))[0]
        game_id = await player.create_game(
            NewGameRequest(
                pack_id="base", archetype_id=archetype.id, hero_name="Mira", title="Drowned Road"
            )
        )
        assert [g.id for g in await player.games()] == [game_id]
        await player.archive_game(game_id)
        assert await player.games() == []
        await player.logout()
