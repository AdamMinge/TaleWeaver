"""The open invites and the background jobs."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response

from taleweaver_server.application.admin_jobs import KINDS, STATUSES
from taleweaver_server.domain.errors import DomainError

from ..session import PATH
from ._common import Session, _page_number, _services, _uuid, back, not_found, page, require_csrf

router = APIRouter(dependencies=[Depends(require_csrf)])

NO_INVITE = "No such invite."
NO_JOB = "No such job."


# --- invites ----------------------------------------------------------------------------


@router.get("/invites")
async def invites(request: Request, session: Session) -> HTMLResponse:
    rows = await _services(request).office.open_invites.execute(session.user)
    return page(request, "invites.html", session, rows=rows)


@router.post("/invites/{invite_id}/revoke")
async def revoke_invite(request: Request, session: Session, invite_id: str) -> Response:
    wanted = _uuid(invite_id)
    if wanted is None:
        return not_found(request, session, NO_INVITE)
    try:
        await _services(request).office.revoke_invite.execute(session.user, wanted)
    except DomainError as e:
        return back(f"{PATH}/invites", error=str(e))
    return back(f"{PATH}/invites", done="Invite revoked.")


# --- jobs --------------------------------------------------------------------------------


@router.get("/jobs")
async def jobs(request: Request, session: Session) -> HTMLResponse:
    query = request.query_params
    status = next((s for s in STATUSES if s == query.get("status")), None)
    kind = next((k for k in KINDS if k == query.get("kind")), None)
    view = await _services(request).office.jobs.execute(
        session.user, status, kind, _page_number(query.get("page"))
    )
    return page(
        request,
        "jobs.html",
        session,
        view=view,
        status=status or "",
        kind=kind or "",
        statuses=STATUSES,
        kinds=KINDS,
    )


async def _job_action(request: Request, session: Session, job_id: str, *, retry: bool) -> Response:
    wanted = _uuid(job_id)
    if wanted is None:
        return not_found(request, session, NO_JOB)
    office = _services(request).office
    try:
        if retry:
            await office.retry_job.execute(session.user, wanted)
        else:
            await office.cancel_job.execute(session.user, wanted)
    except DomainError as e:
        return back(f"{PATH}/jobs", error=str(e))
    return back(f"{PATH}/jobs", done="Queued again." if retry else "Cancelled.")


@router.post("/jobs/{job_id}/retry")
async def retry_job(request: Request, session: Session, job_id: str) -> Response:
    return await _job_action(request, session, job_id, retry=True)


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(request: Request, session: Session, job_id: str) -> Response:
    return await _job_action(request, session, job_id, retry=False)
