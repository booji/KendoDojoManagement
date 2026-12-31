from __future__ import annotations

from abc import ABC, abstractmethod
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.record import Record
from app.grades.db_models import GradeHistory
from app.grades.schemas import PromotionStatus
from app.members.db_models import Member
from app.members.schemas import member_name


class PromotionNotPending(Exception):
    """Only a pending Promotion can be approved or deleted."""


class PromotionRecord(Record):
    """One Promotion as the repository hands it back.

    No field has a default: a mapper that forgets a column must fail (#690).
    """

    id: str
    member_id: str
    grade: str
    display_name: str
    promoted_at: str
    # None until an Admin confirms a Promotion the Member proposed.
    assigned_by: str | None
    status: PromotionStatus


class PendingPromotionRecord(PromotionRecord):
    """A Promotion waiting for an Admin, with the name of its Member."""

    member_name: str


class AbstractGradeRepository(ABC):
    @abstractmethod
    async def get_current_grades(
        self, member_ids: list[str]
    ) -> dict[str, PromotionRecord]:
        """Each Member's current Grade, by member id: their latest *confirmed*
        Promotion.

        A pending, self-reported Promotion is nobody's current Grade until an
        Admin confirms it (#565). A Member with no confirmed Promotion (Mukyū)
        is absent from the result.
        """
        ...

    async def get_current_grade(self, member_id: str) -> PromotionRecord | None:
        """get_current_grades for one Member; None when they are Mukyū."""
        return (await self.get_current_grades([member_id])).get(member_id)

    @abstractmethod
    async def add_promotion(
        self,
        member_id: str,
        grade: str,
        display_name: str,
        assigned_by: str | None,
        promoted_at: str,
        status: PromotionStatus = "confirmed",
    ) -> PromotionRecord: ...

    @abstractmethod
    async def get_history(self, member_id: str) -> list[PromotionRecord]: ...

    @abstractmethod
    async def approve_entry(
        self, member_id: str, entry_id: str, approved_by: str
    ) -> PromotionRecord:
        """Transition a pending entry to confirmed, setting assigned_by.

        Raises KeyError if entry not found.
        Raises PromotionNotPending if entry is not pending.
        """
        ...

    @abstractmethod
    async def delete_entry(self, member_id: str, entry_id: str) -> None:
        """Remove a pending entry.

        Raises KeyError if entry not found.
        Raises PromotionNotPending if entry is not pending: a confirmed one stays.
        """
        ...

    @abstractmethod
    async def delete_for_member(self, member_id: str) -> None:
        """The Member's whole Grade History, confirmed entries included: only
        erasure may do this (#447)."""
        ...

    @abstractmethod
    async def list_pending(self) -> list[PendingPromotionRecord]: ...


def _to_record(row: GradeHistory) -> PromotionRecord:
    return PromotionRecord(
        id=row.id,
        member_id=row.member_id,
        grade=row.grade,
        display_name=row.display_name,
        promoted_at=row.promoted_at,
        assigned_by=row.assigned_by,
        status=row.status,
    )


class SqlGradeRepository(AbstractGradeRepository):
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_current_grades(
        self, member_ids: list[str]
    ) -> dict[str, PromotionRecord]:
        # The one place the confirmed-only rule lives (#565).
        if not member_ids:
            return {}
        result = await self._session.execute(
            select(GradeHistory)
            .where(
                GradeHistory.member_id.in_(member_ids),
                GradeHistory.status == "confirmed",
            )
            .order_by(GradeHistory.member_id, GradeHistory.promoted_at.desc())
            .distinct(GradeHistory.member_id)
        )
        return {obj.member_id: _to_record(obj) for obj in result.scalars().all()}

    async def add_promotion(
        self,
        member_id: str,
        grade: str,
        display_name: str,
        assigned_by: str | None,
        promoted_at: str,
        status: PromotionStatus = "confirmed",
    ) -> PromotionRecord:
        obj = GradeHistory(
            id=str(uuid4()),
            member_id=member_id,
            grade=grade,
            display_name=display_name,
            assigned_by=assigned_by,
            promoted_at=promoted_at,
            status=status,
        )
        self._session.add(obj)
        await self._session.flush()
        return _to_record(obj)

    async def get_history(self, member_id: str) -> list[PromotionRecord]:
        result = await self._session.execute(
            select(GradeHistory)
            .where(GradeHistory.member_id == member_id)
            .order_by(GradeHistory.promoted_at.asc())
        )
        return [_to_record(obj) for obj in result.scalars().all()]

    async def approve_entry(
        self, member_id: str, entry_id: str, approved_by: str
    ) -> PromotionRecord:
        result = await self._session.execute(
            select(GradeHistory).where(
                GradeHistory.id == entry_id,
                GradeHistory.member_id == member_id,
            )
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            raise KeyError(f"Entry {entry_id} not found")
        if obj.status != "pending":
            raise PromotionNotPending("Entry is not pending")
        obj.status = "confirmed"
        obj.assigned_by = approved_by
        await self._session.flush()
        return _to_record(obj)

    async def delete_entry(self, member_id: str, entry_id: str) -> None:
        result = await self._session.execute(
            select(GradeHistory).where(
                GradeHistory.id == entry_id,
                GradeHistory.member_id == member_id,
            )
        )
        obj = result.scalar_one_or_none()
        if obj is None:
            raise KeyError(f"Entry {entry_id} not found")
        if obj.status != "pending":
            raise PromotionNotPending("Only pending entries may be deleted")
        await self._session.delete(obj)
        await self._session.flush()

    async def delete_for_member(self, member_id: str) -> None:
        await self._session.execute(
            delete(GradeHistory).where(GradeHistory.member_id == member_id)
        )

    async def list_pending(self) -> list[PendingPromotionRecord]:
        result = await self._session.execute(
            select(GradeHistory, Member.display_name, Member.first_name, Member.surname)
            .join(Member, GradeHistory.member_id == Member.id)
            .where(GradeHistory.status == "pending")
            .order_by(GradeHistory.promoted_at.asc())
        )
        return [
            PendingPromotionRecord(
                **_to_record(gh).model_dump(),
                # Nothing refuses a blank first name, which member_name has no
                # name for: one must not fail the whole queue.
                member_name=member_name(display_name, first_name, surname) or surname,
            )
            for gh, display_name, first_name, surname in result.all()
        ]
