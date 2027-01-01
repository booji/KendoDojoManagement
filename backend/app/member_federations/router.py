from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow
from app.federations.dependencies import get_federation_repo
from app.federations.repository import AbstractFederationRepository
from app.member_federations.dependencies import get_member_federation_repo
from app.member_federations.repository import (
    AbstractMemberFederationRepository,
    MemberFederationRecord,
)
from app.member_federations.schemas import (
    MemberFederationCreate,
    MemberFederationResponse,
    MemberFederationUpdate,
    compute_renewal_status,
)
from app.members.access import member_for_admin, own_member
from app.members.repository import MemberRecord

router = APIRouter(tags=["member_federations"])

_MfRepo = Annotated[
    AbstractMemberFederationRepository, Depends(get_member_federation_repo)
]
_FedRepo = Annotated[AbstractFederationRepository, Depends(get_federation_repo)]
_UoW = Annotated[AbstractUnitOfWork, Depends(get_uow)]
_MemberForAdmin = Annotated[MemberRecord, Depends(member_for_admin)]
_OwnMember = Annotated[MemberRecord, Depends(own_member)]


def _to_response(record: MemberFederationRecord) -> MemberFederationResponse:
    return MemberFederationResponse(
        id=record.id,
        member_id=record.member_id,
        federation_id=record.federation_id,
        federation_name=record.federation_name,
        member_number=record.member_number,
        renewal_date=record.renewal_date,
        renewal_status=compute_renewal_status(record.renewal_date),
    )


# ===========================================================================
# The operations, on a Member the route has resolved
#
# Both URL families below call these; they differ only in whose memberships
# they act on. The route commits.
# ===========================================================================


def _membership_not_found() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_404_NOT_FOUND, detail="Membership not found"
    )


async def _check_belongs_to(
    member: MemberRecord, mf_id: uuid.UUID, mf_repo: AbstractMemberFederationRepository
) -> None:
    existing = await mf_repo.get(str(mf_id))
    if existing is None or existing.member_id != member.id:
        raise _membership_not_found()


async def _list(
    member: MemberRecord, mf_repo: AbstractMemberFederationRepository
) -> list[MemberFederationResponse]:
    return [_to_response(r) for r in await mf_repo.get_for_member(member.id)]


async def _add(
    member: MemberRecord,
    payload: MemberFederationCreate,
    fed_repo: AbstractFederationRepository,
    mf_repo: AbstractMemberFederationRepository,
) -> MemberFederationResponse:
    # Checked here rather than left to the foreign key, whose violation would
    # surface as an unmapped 500 (#586). A 422, not a 404: the federation is
    # named in the body, not the path.
    federation = await fed_repo.get(str(payload.federation_id))
    if federation is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Federation not found",
        )
    # Only a new membership: one that predates the deactivation stays editable.
    if not federation.is_active:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Federation is inactive",
        )
    data = payload.model_dump(mode="json")
    data["member_id"] = member.id
    return _to_response(await mf_repo.add(data))


async def _update(
    member: MemberRecord,
    mf_id: uuid.UUID,
    payload: MemberFederationUpdate,
    mf_repo: AbstractMemberFederationRepository,
) -> MemberFederationResponse:
    await _check_belongs_to(member, mf_id, mf_repo)
    record = await mf_repo.update(str(mf_id), payload.changes())
    if record is None:
        raise _membership_not_found()
    return _to_response(record)


async def _remove(
    member: MemberRecord, mf_id: uuid.UUID, mf_repo: AbstractMemberFederationRepository
) -> None:
    await _check_belongs_to(member, mf_id, mf_repo)
    await mf_repo.remove(str(mf_id))


# ===========================================================================
# Admin endpoints — /members/{member_id}/federations
# ===========================================================================


@router.get("/members/{member_id}/federations")
async def admin_list_member_federations(
    member: _MemberForAdmin, mf_repo: _MfRepo
) -> list[MemberFederationResponse]:
    return await _list(member, mf_repo)


@router.post("/members/{member_id}/federations", status_code=status.HTTP_201_CREATED)
async def admin_add_member_federation(
    member: _MemberForAdmin,
    payload: MemberFederationCreate,
    fed_repo: _FedRepo,
    mf_repo: _MfRepo,
    uow: _UoW,
) -> MemberFederationResponse:
    added = await _add(member, payload, fed_repo, mf_repo)
    await uow.commit()
    return added


@router.put("/members/{member_id}/federations/{mf_id}")
async def admin_update_member_federation(
    member: _MemberForAdmin,
    mf_id: uuid.UUID,
    payload: MemberFederationUpdate,
    mf_repo: _MfRepo,
    uow: _UoW,
) -> MemberFederationResponse:
    updated = await _update(member, mf_id, payload, mf_repo)
    await uow.commit()
    return updated


@router.delete(
    "/members/{member_id}/federations/{mf_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def admin_remove_member_federation(
    member: _MemberForAdmin, mf_id: uuid.UUID, mf_repo: _MfRepo, uow: _UoW
) -> None:
    await _remove(member, mf_id, mf_repo)
    await uow.commit()


# ===========================================================================
# Self-service endpoints — /accounts/me/federations
# ===========================================================================


@router.get("/accounts/me/federations")
async def me_list_federations(
    member: _OwnMember, mf_repo: _MfRepo
) -> list[MemberFederationResponse]:
    return await _list(member, mf_repo)


@router.post("/accounts/me/federations", status_code=status.HTTP_201_CREATED)
async def me_add_federation(
    member: _OwnMember,
    payload: MemberFederationCreate,
    fed_repo: _FedRepo,
    mf_repo: _MfRepo,
    uow: _UoW,
) -> MemberFederationResponse:
    added = await _add(member, payload, fed_repo, mf_repo)
    await uow.commit()
    return added


@router.put("/accounts/me/federations/{mf_id}")
async def me_update_federation(
    member: _OwnMember,
    mf_id: uuid.UUID,
    payload: MemberFederationUpdate,
    mf_repo: _MfRepo,
    uow: _UoW,
) -> MemberFederationResponse:
    updated = await _update(member, mf_id, payload, mf_repo)
    await uow.commit()
    return updated


@router.delete(
    "/accounts/me/federations/{mf_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    response_model=None,
)
async def me_remove_federation(
    member: _OwnMember, mf_id: uuid.UUID, mf_repo: _MfRepo, uow: _UoW
) -> None:
    await _remove(member, mf_id, mf_repo)
    await uow.commit()
