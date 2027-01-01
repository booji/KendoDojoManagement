"""Updating and erasing a Member (#711).

What barring a Member from signing in must also do, and everything that must
go when one is erased, are decided here and nowhere else.

Nothing here commits: the caller owns the transaction. Every change an
operation makes is therefore kept or lost together, and an exception raised
part-way leaves nothing behind once the caller rolls back.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from app.auth.account_repository import AbstractAccountRepository
from app.auth.auth_session_repository import AbstractAuthSessionRepository
from app.auth.auth_sessions import end_every_auth_session
from app.auth.invite_repository import AbstractInviteRepository
from app.core.security_logger import changed_fields
from app.grades.repository import AbstractGradeRepository
from app.member_federations.repository import AbstractMemberFederationRepository
from app.members.admin_directory import AbstractAdminDirectory
from app.members.db_models import BARRED_FROM_SIGN_IN
from app.members.repository import AbstractMemberRepository, MemberRecord

# `id` is not here: the row is anonymised in place, so Attendance still has a
# Member to point at (ADR-0006).
_ANONYMOUS: dict[str, Any] = {
    "first_name": "Deleted",
    "surname": "member",
    "email": None,
    "display_name": None,
    "dob": None,
    "emergency_contact_name": None,
    "emergency_contact_phone": None,
}


class MemberNotFound(Exception):
    """No such Member, or they were deleted meanwhile."""

    def __init__(self) -> None:
        super().__init__("Member not found")


class LastAdmin(Exception):
    """Barring the last Admin who may sign in would leave nobody able to
    administer the dojo. The message is for the Admin."""

    def __init__(self) -> None:
        super().__init__("Cannot archive or suspend the last admin")


class ErasureRefused(Exception):
    """The Member may not be erased. The message is for the Admin."""


@dataclass(frozen=True)
class UpdatedMember:
    member: MemberRecord
    # Names only, for the audit event (#460).
    changed_fields: list[str]


@dataclass(frozen=True, kw_only=True)
class MemberLifecycle:
    members: AbstractMemberRepository
    admins: AbstractAdminDirectory
    auth_sessions: AbstractAuthSessionRepository
    accounts: AbstractAccountRepository
    invites: AbstractInviteRepository
    grades: AbstractGradeRepository
    federations: AbstractMemberFederationRepository

    async def update(self, member_id: str, changes: dict[str, Any]) -> UpdatedMember:
        """Apply ``changes``, Membership Status included.

        Raises MemberNotFound, or LastAdmin.
        """
        before = await self.members.get(member_id)
        if before is None:
            raise MemberNotFound
        barring = changes.get("membership_status") in BARRED_FROM_SIGN_IN
        # Recovery refuses barred Members too, so the last Admin would have no
        # way back (#484). count_admins locks the admin rows, so two Admins
        # barring each other at once serialise.
        if (
            barring
            and await self.admins.is_admin(before.user_id)
            and await self.admins.count_admins() <= 1
        ):
            raise LastAdmin
        after = await self.members.update(member_id, changes)
        if after is None:  # deleted between the read and the write
            raise MemberNotFound
        # The guard refuses a barred Member's Auth Sessions anyway, but only
        # while the bar lasts: reinstating them before the rows expired would
        # revive them (#484).
        if barring and before.user_id:
            await end_every_auth_session(self.auth_sessions, before.user_id)
        return UpdatedMember(
            member=after,
            changed_fields=changed_fields(
                before.model_dump(), after.model_dump(), changes
            ),
        )

    async def erase(self, member_id: str, actor_id: str) -> MemberRecord:
        """Anonymise the Member and delete what else identifies them.

        ``actor_id`` is the Account of the Admin erasing them. Raises
        MemberNotFound, or ErasureRefused.

        Attendance is kept, so session head-counts stay true: one check-in
        among many identifies no one. Grade History is not: a Grade and the
        date it was awarded can single out a kendoka (a dojo has few high
        grades, and federation results are often published), so it would stay
        personal data under "Deleted member" (#447).
        """
        member = await self.members.get(member_id)
        if member is None:
            raise MemberNotFound
        # No last-Admin check: only an archived Member can be erased, and
        # barring the last Admin is refused above (#484).
        if member.membership_status != "archived":
            raise ErasureRefused("Member must be archived before erasure")
        if member.user_id == actor_id:
            raise ErasureRefused("You cannot erase yourself")

        if member.user_id is not None:
            await self.accounts.delete(member.user_id)
        # By the email read above: the scrub below clears it.
        await self.invites.delete_for_member(member_id, member.email)
        await self.grades.delete_for_member(member_id)
        await self.federations.delete_for_member(member_id)
        erased = await self.members.update(
            member_id,
            {
                **_ANONYMOUS,
                "anonymised_at": datetime.now(UTC),
                "anonymised_by": actor_id,
            },
        )
        if erased is None:  # deleted between the read and the write
            raise MemberNotFound
        return erased
