from typing import Annotated

from fastapi import Depends

from app.attendance.repository import (
    AbstractAttendanceRepository,
    SqlAttendanceRepository,
)
from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow


def get_attendance_repo(
    uow: Annotated[AbstractUnitOfWork, Depends(get_uow)],
) -> AbstractAttendanceRepository:
    return SqlAttendanceRepository(uow.session)
