"""A player's games: list, create, archive."""

from uuid import UUID

from fastapi import APIRouter, Response, status
from taleweaver_protocol import CreatedResponse, GameSummary, NewGameRequest

from taleweaver_server.application.games import NewGame
from taleweaver_server.domain.models import GameOptions

from .deps import ServicesDep, UserDep

router = APIRouter()


@router.get("/games")
async def list_games(user: UserDep, services: ServicesDep) -> list[GameSummary]:
    return await services.list_games.execute(user.id)


@router.post("/games", status_code=status.HTTP_201_CREATED)
async def create_game(
    body: NewGameRequest, user: UserDep, services: ServicesDep
) -> CreatedResponse:
    new = NewGame(
        owner_id=user.id,
        pack_id=body.pack_id,
        archetype_id=body.archetype_id,
        hero_name=body.hero_name,
        title=body.title,
        premise=body.premise,
        options=GameOptions.model_validate(body.options.model_dump()),
    )
    return CreatedResponse(id=await services.create_game.execute(new))


@router.delete("/games/{game_id}", status_code=status.HTTP_204_NO_CONTENT)
async def archive_game(game_id: UUID, user: UserDep, services: ServicesDep) -> Response:
    await services.archive_game.execute(game_id, user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
