"""Test mode (admins): list the prepared scenarios, and start one as a fresh test game."""

from fastapi import APIRouter, status
from taleweaver_protocol import SandboxGame, ScenarioInfo

from taleweaver_server.application.views import game_summary
from taleweaver_server.domain.errors import NotFoundError

from .deps import ServicesDep, UserDep

router = APIRouter()


@router.get("/sandbox/scenarios")
async def list_scenarios(user: UserDep, services: ServicesDep) -> list[ScenarioInfo]:
    return [
        ScenarioInfo(id=s.id, title=s.title, summary=s.summary, opens=s.opens.kind)
        for s in services.list_scenarios.execute(user)
    ]


@router.post("/sandbox/scenarios/{scenario_id}", status_code=status.HTTP_201_CREATED)
async def start_scenario(scenario_id: str, user: UserDep, services: ServicesDep) -> SandboxGame:
    game_id = await services.start_scenario.execute(user, scenario_id)
    scenario = next(s for s in services.list_scenarios.execute(user) if s.id == scenario_id)
    world = await services.load_world.execute(game_id, owner_id=user.id)
    if not world.party:
        raise NotFoundError("game", game_id)
    return SandboxGame(
        game=game_summary(world.game, world.party[0]), command=scenario.opens.command
    )
