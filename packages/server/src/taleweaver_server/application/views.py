"""Protocol view models built from domain objects (the server computes what clients show)."""

from taleweaver_engine.character import CharacterSheet
from taleweaver_protocol import GameSummary, UserInfo

from taleweaver_server.domain.models import Game, User


def user_info(user: User) -> UserInfo:
    return UserInfo(id=user.id, username=user.username, role=user.role.value)


def game_summary(game: Game, hero: CharacterSheet) -> GameSummary:
    return GameSummary(
        id=game.id,
        title=game.title,
        pack_id=game.chain[-1].pack_id,
        hero_name=hero.name,
        hero_level=hero.level,
        last_played_at=game.last_played_at,
        status=game.status.value,
    )
