"""Which Member a request is about, and whether its caller may act on them (#713).

A route names one of these dependencies in its signature and receives the
resolved Member; it never loads the Member in the path, or compares them with
the caller, itself. Each builds on a guard from ``app.auth.guards``, so a
signed-out caller is refused before any Member is looked up.

Routers import this module. The ``dependencies`` modules of grades and
member_federations cannot: members' own wiring imports them.
"""

import uuid
from typing import Annotated

from fastapi import Depends, HTTPException, status

from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.members.dependencies import get_member_repo
from app.members.repository import AbstractMemberRepository, MemberRecord

_Repo = Annotated[AbstractMemberRepository, Depends(get_member_repo)]


async def member_for_admin_or_self(
    member_id: uuid.UUID,
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    repo: _Repo,
) -> MemberRecord:
    """The Member in the path, for an Admin or that Member themselves.

    A Member gets the same 403 for an id that does not exist as for someone
    else's, so they cannot tell which ids are real.
    """
    if claims.role == "admin":
        return await _existing(member_id, repo)
    own = await own_member_in_path(member_id, claims, repo)
    if own is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="Access denied"
        )
    return own


async def own_member_in_path(
    member_id: uuid.UUID,
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    repo: _Repo,
) -> MemberRecord | None:
    """The Member in the path if the caller is that Member, otherwise None.

    For a route that words its own refusal; the others take
    ``member_for_admin_or_self``. It loads the caller's record, not the one in
    the path, so another Member's personal data is never read for them.
    """
    own = await repo.get_by_user_id(claims.sub)
    return own if own is not None and own.id == str(member_id) else None


async def member_for_admin(
    member_id: uuid.UUID,
    _claims: Annotated[AccountClaims, Depends(REQUIRE_ADMIN)],
    repo: _Repo,
) -> MemberRecord:
    """The Member in the path, for an Admin only."""
    return await _existing(member_id, repo)


async def own_member(
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    repo: _Repo,
) -> MemberRecord:
    """The caller's own Member, for a path that names none.

    Every Account belongs to a Member, so the 404 is a broken invariant
    (#432). A route that serves such an Account anyway takes
    ``app.members.dependencies.get_current_member_id``.
    """
    member = await repo.get_by_user_id(claims.sub)
    if member is None:
        raise no_member_record()
    return member


def no_member_record() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND,
        detail="No member record linked to this account",
    )


async def _existing(
    member_id: uuid.UUID, repo: AbstractMemberRepository
) -> MemberRecord:
    member = await repo.get(str(member_id))
    if member is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Member not found"
        )
    return member
