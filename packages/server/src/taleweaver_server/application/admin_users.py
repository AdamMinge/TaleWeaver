"""The admin's heavier user controls: roles, deleting accounts, signing someone out
everywhere, and the invites still waiting to be used."""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from taleweaver_server.domain.errors import DomainError
from taleweaver_server.domain.models import User, UserRole
from taleweaver_server.domain.ports import Clock, UnitOfWorkFactory

from .admin import _user, audit, require_admin

OWN_ROLE = "You can't change your own role."
DELETE_YOURSELF = "You can't delete yourself."
INVITE_GONE = "That invite is already used or gone."


class _AdminAction:
    def __init__(self, uow_factory: UnitOfWorkFactory, clock: Clock) -> None:
        self._uow_factory, self._clock = uow_factory, clock


class ChangeRole(_AdminAction):
    async def execute(self, admin: User, username: str, role: UserRole) -> None:
        """Never your own: the last admin can't lock themselves out by accident."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            user = await _user(uow, username)
            if user.id == admin.id:
                raise DomainError(OWN_ROLE)
            await uow.users.set_role(user.id, role)
            await audit(uow, self._clock, admin, "set_role", user.username, {"role": role.value})
            await uow.commit()


class DeleteUser(_AdminAction):
    async def execute(self, admin: User, username: str) -> None:
        """Their games, tokens, spend and invites go with them. Someone in the audit log
        stays (the repository refuses): disable them instead."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            user = await _user(uow, username)
            if user.id == admin.id:
                raise DomainError(DELETE_YOURSELF)
            await uow.users.delete(user.id)
            await audit(uow, self._clock, admin, "delete_user", user.username)
            await uow.commit()


class SignOutEverywhere(_AdminAction):
    async def execute(self, admin: User, username: str) -> None:
        require_admin(admin)
        async with self._uow_factory() as uow:
            user = await _user(uow, username)
            await uow.tokens.delete_for_user(user.id)
            await audit(uow, self._clock, admin, "sign_out", user.username)
            await uow.commit()


@dataclass(frozen=True)
class InviteRow:
    id: UUID
    role: UserRole
    created_by: str  # the maker's username
    created_at: datetime
    expires_at: datetime


class OpenInvites(_AdminAction):
    async def execute(self, admin: User) -> list[InviteRow]:
        """Unused invites that still work, newest first."""
        require_admin(admin)
        async with self._uow_factory() as uow:
            found = await uow.invites.open(self._clock())
            makers: dict[UUID, User | None] = {}
            for invite in found:
                if invite.created_by not in makers:
                    makers[invite.created_by] = await uow.users.get(invite.created_by)
            return [
                InviteRow(
                    id=i.id,
                    role=i.role,
                    created_by=m.username if (m := makers[i.created_by]) else "?",
                    created_at=i.created_at,
                    expires_at=i.expires_at,
                )
                for i in found
            ]


class RevokeInvite(_AdminAction):
    async def execute(self, admin: User, id: UUID) -> None:
        require_admin(admin)
        async with self._uow_factory() as uow:
            if not await uow.invites.revoke(id):
                raise DomainError(INVITE_GONE)
            await audit(uow, self._clock, admin, "revoke_invite", str(id))
            await uow.commit()
