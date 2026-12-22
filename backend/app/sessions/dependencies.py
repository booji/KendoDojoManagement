from typing import Annotated

from fastapi import Depends

from app.attendance.dependencies import get_attendance_repo
from app.attendance.repository import AbstractAttendanceRepository
from app.auth.guards import REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow
from app.members.dependencies import get_current_member_id
from app.sessions.reader import SessionCaller, SessionReader
from app.sessions.repository import (
    AbstractSessionInstanceRepository,
    AbstractSessionTemplateRepository,
    AbstractSessionTypeRepository,
    SqlSessionInstanceRepository,
    SqlSessionTemplateRepository,
    SqlSessionTypeRepository,
)


def get_session_type_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractSessionTypeRepository:
    return SqlSessionTypeRepository(uow.session)


def get_session_template_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractSessionTemplateRepository:
    return SqlSessionTemplateRepository(uow.session)


def get_session_instance_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractSessionInstanceRepository:
    return SqlSessionInstanceRepository(uow.session)


def get_session_caller(
    claims: Annotated[AccountClaims, Depends(REQUIRE_MEMBER)],
    member_id: Annotated[str | None, Depends(get_current_member_id)],
) -> SessionCaller:
    return SessionCaller(is_admin=claims.role == "admin", member_id=member_id)


def get_session_reader(
    sessions: Annotated[
        AbstractSessionInstanceRepository, Depends(get_session_instance_repo)
    ],
    attendance: Annotated[AbstractAttendanceRepository, Depends(get_attendance_repo)],
) -> SessionReader:
    return SessionReader(sessions, attendance)
