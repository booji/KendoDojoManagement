from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Response
from pydantic import BaseModel

from app.accounts.dependencies import get_account_prefs_repo
from app.accounts.preferences_repository import AbstractAccountPrefsRepo, Theme
from app.auth.guards import REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.auth.session_cookie import set_theme_cookie
from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow
from app.members.access import no_member_record, own_member
from app.members.dependencies import get_member_repo
from app.members.repository import AbstractMemberRepository, MemberRecord
from app.members.router import _to_response
from app.members.schemas import MemberResponse, SelfUpdateMemberRequest

router = APIRouter(prefix="/accounts", tags=["accounts"])

_Repo = Annotated[AbstractMemberRepository, Depends(get_member_repo)]
_UoW = Annotated[AbstractUnitOfWork, Depends(get_uow)]
_Member = Annotated[AccountClaims, Depends(REQUIRE_MEMBER)]
_OwnMember = Annotated[MemberRecord, Depends(own_member)]
_PrefsRepo = Annotated[AbstractAccountPrefsRepo, Depends(get_account_prefs_repo)]


class _PreferencesResponse(BaseModel):
    theme: Theme


class _PreferencesUpdate(BaseModel):
    theme: Theme


# ---------------------------------------------------------------------------
# GET /accounts/me/member — returns the Member record linked to the caller
# ---------------------------------------------------------------------------


@router.get("/me/member")
async def get_my_member(member: _OwnMember) -> MemberResponse:
    return _to_response(member)


# ---------------------------------------------------------------------------
# PUT /accounts/me/member — partial update, including completing onboarding,
# which never creates a Member: the Account already belongs to one (#432)
# ---------------------------------------------------------------------------


@router.put("/me/member")
async def put_my_member(
    member: _OwnMember,
    payload: SelfUpdateMemberRequest,
    repo: _Repo,
    uow: _UoW,
) -> MemberResponse:
    updated = await repo.update(member.id, payload.changes())
    if updated is None:
        raise no_member_record()
    await uow.commit()
    return _to_response(updated)


# ---------------------------------------------------------------------------
# GET /accounts/me/preferences — returns caller's saved preferences
# ---------------------------------------------------------------------------


@router.get("/me/preferences")
async def get_my_preferences(
    claims: _Member,
    repo: _PrefsRepo,
    response: Response,
) -> _PreferencesResponse:
    theme = await repo.get_theme(claims.sub) or "system"
    # Seed the readable cookie so the next document load resolves this theme
    # before first paint rather than flashing the OS default (#324).
    set_theme_cookie(response, theme)
    return _PreferencesResponse(theme=theme)


# ---------------------------------------------------------------------------
# PUT /accounts/me/preferences — saves preferences and returns them
# ---------------------------------------------------------------------------


@router.put("/me/preferences")
async def put_my_preferences(
    payload: _PreferencesUpdate,
    claims: _Member,
    repo: _PrefsRepo,
    uow: _UoW,
    response: Response,
) -> _PreferencesResponse:
    theme = await repo.set_theme(claims.sub, payload.theme)
    await uow.commit()
    set_theme_cookie(response, theme)
    return _PreferencesResponse(theme=theme)
