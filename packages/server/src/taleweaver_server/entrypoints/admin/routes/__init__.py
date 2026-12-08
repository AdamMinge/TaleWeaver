"""The admin routes, one module per area. Pages are server-rendered; forms post and
redirect (POST-redirect-GET). Every POST but the sign-in has its CSRF token checked by the
area's router before the route runs."""

from fastapi import APIRouter

from ..session import PATH
from . import auth, data, games, office, packs, pictures, settings, users
from ._common import ADMINS_ONLY, STATIC_DIR, page

router = APIRouter()
for area in (
    auth.public,
    auth.router,
    users.router,
    office.router,
    games.router,
    data.router,
    packs.router,
    pictures.router,
    settings.router,
):
    router.include_router(area, prefix=PATH)  # every admin page lives under /admin

__all__ = ["ADMINS_ONLY", "STATIC_DIR", "page", "router"]
