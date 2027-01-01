from typing import Annotated

from fastapi import Depends

from app.auth.account_repository import AbstractAccountRepository
from app.auth.auth_session_repository import AbstractAuthSessionRepository
from app.auth.dependencies import (
    get_account_repo,
    get_auth_session_repo,
    get_invite_repo,
)
from app.auth.guards import REQUIRE_MEMBER
from app.auth.invite_repository import AbstractInviteRepository
from app.auth.schemas import AccountClaims
from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow
from app.grades.dependencies import get_grade_repo
from app.grades.repository import AbstractGradeRepository
from app.member_federations.dependencies import get_member_federation_repo
from app.member_federations.repository import AbstractMemberFederationRepository
from app.members.admin_directory import AbstractAdminDirectory, SqlAdminDirectory
from app.members.lifecycle import MemberLifecycle
from app.members.repository import AbstractMemberRepository, SqlMemberRepository


def get_member_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractMemberRepository:
    return SqlMemberRepository(uow.session)


def get_admin_directory(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractAdminDirectory:
    return SqlAdminDirectory(uow.session)


def get_member_lifecycle(
    members: Annotated[AbstractMemberRepository, Depends(get_member_repo)],
    admins: Annotated[AbstractAdminDirectory, Depends(get_admin_directory)],
    auth_sessions: Annotated[
        AbstractAuthSessionRepository, Depends(get_auth_session_repo)
    ],
    accounts: Annotated[AbstractAccountRepository, Depends(get_account_repo)],
    invites: Annotated[AbstractInviteRepository, Depends(get_invite_repo)],
    grades: Annotated[AbstractGradeRepository, Depends(get_grade_repo)],
    federations: Annotated[
        AbstractMemberFederationRepository, Depends(get_member_federation_repo)
    ],
) -> MemberLifecycle:
    return MemberLifecycle(
        members=members,
        admins=admins,
        auth_sessions=auth_sessions,
        accounts=accounts,
        invites=invites,
        grades=grades,
        federations=federations,
    )


async def get_current_member_id(
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    member_repo: Annotated[AbstractMemberRepository, Depends(get_member_repo)],
) -> str | None:
    """The Member id of the caller, or None if their Account has no member record.

    Attendance is keyed by Member id (#340) while an access token carries an
    Account id, so writing a self check-in and reading "am I checked in" need
    this mapping. A route about a Member takes one of ``app.members.access``'s
    dependencies instead. Resolving it once here is what keeps the repositories
    speaking a single kind of identifier.

    None rather than a 403: an admin with no member record may legitimately
    read a session list (they are simply never checked in). Routes that must
    write attendance reject the None themselves.
    """
    member = await member_repo.get_by_user_id(claims.sub)
    return member.id if member else None
