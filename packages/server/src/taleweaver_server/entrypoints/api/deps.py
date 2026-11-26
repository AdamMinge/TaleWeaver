"""Request dependencies: the services and the logged-in user."""

from typing import Annotated

from fastapi import Depends, Header, Request

from taleweaver_server.domain.errors import UnauthorizedError
from taleweaver_server.domain.models import User
from taleweaver_server.entrypoints.wiring import Services

BEARER = "bearer "


def get_services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


def bearer_token(authorization: Annotated[str | None, Header()] = None) -> str:
    if authorization is None or not authorization.lower().startswith(BEARER):
        raise UnauthorizedError("not logged in")
    return authorization[len(BEARER) :].strip()


ServicesDep = Annotated[Services, Depends(get_services)]
TokenDep = Annotated[str, Depends(bearer_token)]


async def current_user(services: ServicesDep, token: TokenDep) -> User:
    return await services.authenticate.execute(token)


UserDep = Annotated[User, Depends(current_user)]
