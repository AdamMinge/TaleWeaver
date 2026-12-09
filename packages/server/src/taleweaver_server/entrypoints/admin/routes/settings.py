"""Server settings: models, prices, default limits, memory cadence."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from taleweaver_server.domain.errors import (
    DomainError,
)

from ..session import PATH
from ._common import (
    Session,
    _amount,
    _services,
    back,
    page,
    require_csrf,
)

router = APIRouter(dependencies=[Depends(require_csrf)])

SETTINGS = f"{PATH}/settings"
FormText = Annotated[str, Form()]


def _whole(text: str) -> int:
    try:
        return int(text.strip())
    except ValueError:
        raise DomainError(f"{text.strip()[:20]!r} isn't a whole number.") from None


@router.get("/settings")
async def settings_page(request: Request, session: Session) -> HTMLResponse:
    services = _services(request)
    view = await services.settings_view.execute(session.user)
    await services.model_choices.refresh()
    choices = services.model_choices.groups()
    return page(request, "settings.html", session, view=view, choices=choices)


@router.post("/settings/models")
async def save_models(
    request: Request,
    session: Session,
    main: FormText = "",
    cheap: FormText = "",
) -> RedirectResponse:
    try:
        await _services(request).save_models.execute(session.user, main, cheap)
    except DomainError as e:
        return back(SETTINGS, error=str(e))
    return back(SETTINGS, done="Models saved.")


@router.post("/settings/prices")
async def save_prices(  # noqa: PLR0913, PLR0917 - the form's fields
    request: Request,
    session: Session,
    model: FormText = "",
    input: FormText = "",
    output: FormText = "",
    cache_read: FormText = "",
    cache_write: FormText = "",
    remove: FormText = "",
) -> RedirectResponse:
    texts = None if remove else (input, output, cache_read, cache_write)
    try:
        await _services(request).save_prices.execute(session.user, model, texts)
    except DomainError as e:
        return back(SETTINGS, error=str(e))
    name = model.strip()[:60]
    return back(
        SETTINGS, done=f"Override removed for {name}." if remove else f"Prices saved for {name}."
    )


@router.post("/settings/limits")
async def save_default_limits(
    request: Request,
    session: Session,
    daily: FormText = "",
    monthly: FormText = "",
) -> RedirectResponse:
    try:
        await _services(request).save_default_limits.execute(
            session.user, _amount(daily), _amount(monthly)
        )
    except DomainError as e:
        return back(SETTINGS, error=str(e))
    return back(SETTINGS, done="Default limits saved.")


@router.post("/settings/memory")
async def save_memory(
    request: Request,
    session: Session,
    window: FormText = "",
    idle_minutes: FormText = "",
) -> RedirectResponse:
    try:
        await _services(request).save_memory.execute(
            session.user, _whole(window), _whole(idle_minutes)
        )
    except DomainError as e:
        return back(SETTINGS, error=str(e))
    return back(SETTINGS, done="Memory cadence saved.")
