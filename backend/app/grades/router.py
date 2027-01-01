from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.core.security_logger import log_admin_event
from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow
from app.grades.dependencies import get_grade_repo
from app.grades.repository import (
    AbstractGradeRepository,
    PromotionNotPending,
    PromotionRecord,
)
from app.grades.schemas import (
    CurrentGradeResponse,
    Grade,
    GradeHistoryEntry,
    PendingGradeEntry,
    SetGradeRequest,
    SetGradeResponse,
)
from app.members.access import (
    member_for_admin,
    member_for_admin_or_self,
    own_member_in_path,
)
from app.members.repository import MemberRecord

router = APIRouter(tags=["grades"])

_GradeRepo = Annotated[AbstractGradeRepository, Depends(get_grade_repo)]
_Admin = Annotated[AccountClaims, Depends(REQUIRE_ADMIN)]
_Member = Annotated[AccountClaims, Depends(REQUIRE_MEMBER)]
_MemberForAdmin = Annotated[MemberRecord, Depends(member_for_admin)]
_AdminOrSelf = Annotated[MemberRecord, Depends(member_for_admin_or_self)]
_UoW = Annotated[AbstractUnitOfWork, Depends(get_uow)]


async def _proposing_member(
    claims: _Member,
    own: Annotated[MemberRecord | None, Depends(own_member_in_path)],
) -> MemberRecord:
    """The Member in the path, for that Member only.

    Closed to Admins even for themselves: they assign a Grade, already
    confirmed, rather than propose one for an Admin to approve.
    """
    if claims.role == "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admins cannot use the member propose endpoint",
        )
    if own is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You may only propose a grade for your own record",
        )
    return own


_Proposer = Annotated[MemberRecord, Depends(_proposing_member)]


def _to_set_grade_response(record: PromotionRecord) -> SetGradeResponse:
    return SetGradeResponse(
        id=record.id,
        member_id=record.member_id,
        grade=record.grade,
        display_name=record.display_name,
        awarded_at=record.promoted_at,
        assigned_by=record.assigned_by,
        status=record.status,
    )


def _to_history_response(
    record: PromotionRecord, *, include_assigned_by: bool
) -> GradeHistoryEntry:
    return GradeHistoryEntry(
        id=record.id,
        member_id=record.member_id,
        grade=record.grade,
        display_name=record.display_name,
        promoted_at=record.promoted_at,
        assigned_by=record.assigned_by if include_assigned_by else None,
        status=record.status,
    )


# ---------------------------------------------------------------------------
# GET /grades/pending — admin only
# ---------------------------------------------------------------------------


@router.get("/grades/pending")
async def list_pending_grades(
    claims: _Admin,
    grade_repo: _GradeRepo,
) -> list[PendingGradeEntry]:
    entries = await grade_repo.list_pending()
    return [
        PendingGradeEntry(
            id=e.id,
            member_id=e.member_id,
            member_name=e.member_name,
            grade=e.grade,
            display_name=e.display_name,
            promoted_at=e.promoted_at,
            status=e.status,
        )
        for e in entries
    ]


# ---------------------------------------------------------------------------
# POST /members/{member_id}/grades — admin only
# ---------------------------------------------------------------------------


@router.post("/members/{member_id}/grades", status_code=status.HTTP_201_CREATED)
async def set_member_grade(
    member: _MemberForAdmin,
    body: SetGradeRequest,
    claims: _Admin,
    grade_repo: _GradeRepo,
    uow: _UoW,
) -> SetGradeResponse:
    if body.grade == Grade.MUKYUU:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="MUKYUU cannot be assigned",
        )

    awarded_at = (body.awarded_at or datetime.now(UTC)).astimezone(UTC).isoformat()
    record = await grade_repo.add_promotion(
        member_id=member.id,
        grade=body.grade.value,
        display_name=body.grade.display_name,
        assigned_by=claims.sub,
        promoted_at=awarded_at,
        status="confirmed",
    )
    await uow.commit()
    log_admin_event(
        "grade_assigned", claims.sub, member_id=member.id, grade_entry_id=record.id
    )
    return _to_set_grade_response(record)


# ---------------------------------------------------------------------------
# POST /members/{member_id}/grades/propose — member only (own record)
# ---------------------------------------------------------------------------


@router.post("/members/{member_id}/grades/propose", status_code=status.HTTP_201_CREATED)
async def propose_member_grade(
    member: _Proposer,
    body: SetGradeRequest,
    grade_repo: _GradeRepo,
    uow: _UoW,
) -> SetGradeResponse:
    if body.grade == Grade.MUKYUU:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="MUKYUU cannot be proposed",
        )

    proposed_at = (body.awarded_at or datetime.now(UTC)).astimezone(UTC).isoformat()
    record = await grade_repo.add_promotion(
        member_id=member.id,
        grade=body.grade.value,
        display_name=body.grade.display_name,
        assigned_by=None,
        promoted_at=proposed_at,
        status="pending",
    )
    await uow.commit()
    return _to_set_grade_response(record)


# ---------------------------------------------------------------------------
# GET /members/{member_id}/grades/current — member (own) or admin (any)
# ---------------------------------------------------------------------------


@router.get("/members/{member_id}/grades/current")
async def get_current_grade(
    member: _AdminOrSelf, grade_repo: _GradeRepo
) -> CurrentGradeResponse:
    current = await grade_repo.get_current_grade(member.id)
    if current is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No grade history found"
        )

    return CurrentGradeResponse(
        grade=current.grade,
        display_name=current.display_name,
        awarded_at=current.promoted_at,
    )


# ---------------------------------------------------------------------------
# GET /members/{member_id}/grades — member (own) or admin (any)
# ---------------------------------------------------------------------------


@router.get("/members/{member_id}/grades", response_model_exclude_none=True)
async def get_grade_history(
    member: _AdminOrSelf,
    claims: _Member,
    grade_repo: _GradeRepo,
) -> list[GradeHistoryEntry]:
    is_admin = claims.role == "admin"
    history = await grade_repo.get_history(member.id)
    return [_to_history_response(e, include_assigned_by=is_admin) for e in history]


# ---------------------------------------------------------------------------
# POST /members/{member_id}/grades/{entry_id}/approve — admin only
# ---------------------------------------------------------------------------


@router.post("/members/{member_id}/grades/{entry_id}/approve")
async def approve_grade_entry(
    member_id: uuid.UUID,
    entry_id: uuid.UUID,
    claims: _Admin,
    grade_repo: _GradeRepo,
    uow: _UoW,
) -> GradeHistoryEntry:
    try:
        record = await grade_repo.approve_entry(
            str(member_id), str(entry_id), claims.sub
        )
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Grade entry not found"
        )
    except PromotionNotPending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Entry is not pending"
        )
    await uow.commit()
    log_admin_event(
        "grade_approved",
        claims.sub,
        member_id=str(member_id),
        grade_entry_id=str(entry_id),
    )
    return _to_history_response(record, include_assigned_by=True)


# ---------------------------------------------------------------------------
# DELETE /members/{member_id}/grades/{entry_id} — admin only
# ---------------------------------------------------------------------------


@router.delete(
    "/members/{member_id}/grades/{entry_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def delete_grade_entry(
    member_id: uuid.UUID,
    entry_id: uuid.UUID,
    claims: _Admin,
    grade_repo: _GradeRepo,
    uow: _UoW,
) -> None:
    try:
        await grade_repo.delete_entry(str(member_id), str(entry_id))
    except KeyError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Grade entry not found"
        )
    except PromotionNotPending:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Only pending entries may be deleted",
        )
    await uow.commit()
    log_admin_event(
        "grade_rejected",
        claims.sub,
        member_id=str(member_id),
        grade_entry_id=str(entry_id),
    )
