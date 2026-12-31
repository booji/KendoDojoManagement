from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.core.security_logger import log_admin_event
from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow
from app.grades.dependencies import get_grade_repo
from app.grades.repository import AbstractGradeRepository
from app.members.dependencies import get_member_lifecycle, get_member_repo
from app.members.lifecycle import (
    ErasureRefused,
    LastAdmin,
    MemberLifecycle,
    MemberNotFound,
)
from app.members.repository import (
    AbstractMemberRepository,
    MemberEmailTaken,
    MemberRecord,
)
from app.members.schemas import (
    CreateMemberRequest,
    MemberListItem,
    MemberResponse,
    UpdateMemberRequest,
)

router = APIRouter(tags=["members"])

_Repo = Annotated[AbstractMemberRepository, Depends(get_member_repo)]
_UoW = Annotated[AbstractUnitOfWork, Depends(get_uow)]
_Admin = Annotated[AccountClaims, Depends(REQUIRE_ADMIN)]
_Member = Annotated[AccountClaims, Depends(REQUIRE_MEMBER)]
_Lifecycle = Annotated[MemberLifecycle, Depends(get_member_lifecycle)]
_GradeRepo = Annotated[AbstractGradeRepository, Depends(get_grade_repo)]


def _to_response(record: MemberRecord) -> MemberResponse:
    return MemberResponse(
        id=record.id,
        email=record.email,
        first_name=record.first_name,
        surname=record.surname,
        display_name=record.display_name,
        dob=record.dob,
        join_date=record.join_date,
        membership_status=record.membership_status,
        is_coach=record.is_coach,
        is_first_aider=record.is_first_aider,
        emergency_contact_name=record.emergency_contact_name,
        emergency_contact_phone=record.emergency_contact_phone,
        anonymised_at=(
            record.anonymised_at.isoformat() if record.anonymised_at else None
        ),
        anonymised_by=record.anonymised_by,
    )


# ---------------------------------------------------------------------------
# POST /members — admin only
# ---------------------------------------------------------------------------


@router.post("/members", status_code=status.HTTP_201_CREATED)
async def create_member(
    payload: CreateMemberRequest,
    claims: _Admin,
    repo: _Repo,
    uow: _UoW,
) -> MemberResponse:
    data = payload.model_dump()
    # Convert date fields to ISO strings for storage
    if data["dob"] is not None:
        data["dob"] = data["dob"].isoformat()
    data["join_date"] = data["join_date"].isoformat()
    try:
        record = await repo.add(data)
        await uow.commit()
    except MemberEmailTaken as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    log_admin_event("member_created", claims.sub, member_id=record.id)
    return _to_response(record)


# ---------------------------------------------------------------------------
# GET /members — admin only, with optional status and search filters
# ---------------------------------------------------------------------------


@router.get("/members")
async def list_members(
    _claims: _Admin,
    repo: _Repo,
    grade_repo: _GradeRepo,
    status: str | None = None,
    search: str | None = None,
) -> list[MemberListItem]:
    records = await repo.list(status=status, search=search)
    grades = await grade_repo.get_current_grades([r.id for r in records])
    return [
        MemberListItem(
            **_to_response(r).model_dump(),
            current_grade_name=grades[r.id].display_name if r.id in grades else None,
        )
        for r in records
    ]


# ---------------------------------------------------------------------------
# GET /members/{id} — admin sees any; member sees own only
# ---------------------------------------------------------------------------


@router.get("/members/{member_id}")
async def get_member(
    member_id: uuid.UUID,
    claims: _Member,
    repo: _Repo,
) -> MemberResponse:
    record = await repo.get(str(member_id))
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Member not found"
        )
    # Admins may see any member; non-admins may only see their own profile
    if claims.role != "admin":
        user_id = record.user_id
        if user_id != claims.sub:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Access denied",
            )
    return _to_response(record)


# ---------------------------------------------------------------------------
# PUT /members/{id} — admin only, partial update
# ---------------------------------------------------------------------------


@router.put("/members/{member_id}")
async def update_member(
    member_id: uuid.UUID,
    payload: UpdateMemberRequest,
    claims: _Admin,
    lifecycle: _Lifecycle,
    uow: _UoW,
) -> MemberResponse:
    try:
        updated = await lifecycle.update(str(member_id), payload.changes())
    except MemberNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except LastAdmin as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    await uow.commit()
    log_admin_event(
        "member_updated",
        claims.sub,
        member_id=updated.member.id,
        changed_fields=updated.changed_fields,
    )
    return _to_response(updated.member)


# ---------------------------------------------------------------------------
# POST /members/{id}/erase — admin only, irreversible anonymisation (GDPR)
# ---------------------------------------------------------------------------


@router.post("/members/{member_id}/erase")
async def erase_member(
    member_id: uuid.UUID,
    claims: _Admin,
    lifecycle: _Lifecycle,
    uow: _UoW,
) -> MemberResponse:
    try:
        erased = await lifecycle.erase(str(member_id), actor_id=claims.sub)
    except MemberNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)
        ) from exc
    except ErasureRefused as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    await uow.commit()
    log_admin_event("member_erased", claims.sub, member_id=erased.id)
    return _to_response(erased)
