from __future__ import annotations

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import JSONResponse

from app import config
from app.attendance.repository import AttendanceFiguresRecord
from app.auth.guards import REQUIRE_ADMIN, REQUIRE_MEMBER
from app.auth.schemas import AccountClaims
from app.db.unit_of_work import AbstractUnitOfWork
from app.dependencies import get_uow
from app.sessions import templates
from app.sessions.dependencies import (
    get_session_caller,
    get_session_instance_repo,
    get_session_reader,
    get_session_template_repo,
    get_session_type_repo,
)
from app.sessions.ical import FeedSegment, FeedSession, build_ical, feed_url_name
from app.sessions.reader import (
    SessionCaller,
    SessionRead,
    SessionReader,
    admin_read,
    checkin_link,
    segment_read,
)
from app.sessions.repository import (
    AbstractSessionInstanceRepository,
    AbstractSessionTemplateRepository,
    AbstractSessionTypeRepository,
    SessionInstanceRecord,
    SessionTemplateRecord,
    SessionTypeNameTaken,
    SessionTypeRecord,
)
from app.sessions.schemas import (
    GenerateRequest,
    SegmentCreate,
    SessionInstanceCreate,
    SessionInstanceRead,
    SessionInstanceUpdate,
    SessionTemplateCreate,
    SessionTemplateExtend,
    SessionTemplateRead,
    SessionTemplateUpdate,
    SessionTypeCreate,
    SessionTypeRead,
    SessionTypeUpdate,
)
from app.settings.dependencies import get_dojo_settings_repo
from app.settings.repository import AbstractDojoSettingsRepository

router = APIRouter(tags=["sessions"])


def _to_admin_response(record: SessionInstanceRecord) -> SessionInstanceRead:
    """What an Admin write returns. The Attendance figures are zero: only
    ``SessionReader`` fills them in (#646)."""
    return admin_read(
        record, AttendanceFiguresRecord(attendance_count=0, is_checked_in=False)
    )


def _to_type_response(record: SessionTypeRecord) -> SessionTypeRead:
    return SessionTypeRead(id=record.id, name=record.name, colour=record.colour)


def _to_template_response(record: SessionTemplateRecord) -> SessionTemplateRead:
    return SessionTemplateRead(
        id=record.id,
        title=record.title,
        start_date=record.start_date,
        end_date=record.end_date,
        start_time=record.start_time,
        duration_minutes=record.duration_minutes,
        recurrence=record.recurrence,
        day_of_week=record.day_of_week,
        location=record.location,
        recurrence_days=record.recurrence_days,
        interval_weeks=record.interval_weeks,
        info=record.info,
        coach_notes=record.coach_notes,
        is_active=record.is_active,
        segments=[segment_read(s) for s in record.segments],
    )


_TypeRepo = Annotated[AbstractSessionTypeRepository, Depends(get_session_type_repo)]
_TmplRepo = Annotated[
    AbstractSessionTemplateRepository, Depends(get_session_template_repo)
]
_InstRepo = Annotated[
    AbstractSessionInstanceRepository, Depends(get_session_instance_repo)
]
_UoW = Annotated[AbstractUnitOfWork, Depends(get_uow)]
_Admin = Annotated[AccountClaims, Depends(REQUIRE_ADMIN)]
_Member = Annotated[AccountClaims, Depends(REQUIRE_MEMBER)]
_Caller = Annotated[SessionCaller, Depends(get_session_caller)]
_Reader = Annotated[SessionReader, Depends(get_session_reader)]


async def _require_known_types(
    segments: list[SegmentCreate] | None, type_repo: AbstractSessionTypeRepository
) -> None:
    # Checked here rather than left to the foreign key, whose violation would
    # surface as an unmapped 500 (#586). A 422, not a 404: the unknown id is a
    # reference inside the body, not the resource the path names.
    if not segments:
        return
    known = {t.id for t in await type_repo.list()}
    if any(str(tid) not in known for seg in segments for tid in seg.type_ids):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Session type not found",
        )


def _parse_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc


# ---------------------------------------------------------------------------
# Session types
# ---------------------------------------------------------------------------


@router.get("/session-types")
async def list_session_types(
    _claims: _Member, repo: _TypeRepo
) -> list[SessionTypeRead]:
    return [_to_type_response(r) for r in await repo.list()]


@router.put("/session-types/{type_id}")
async def update_session_type(
    type_id: uuid.UUID,
    payload: SessionTypeUpdate,
    _claims: _Admin,
    repo: _TypeRepo,
    uow: _UoW,
) -> SessionTypeRead:
    result = await repo.update(str(type_id), payload.colour)
    if result is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Session type not found"
        )
    await uow.commit()
    return _to_type_response(result)


def _feed_session(
    record: SessionInstanceRecord, type_names: dict[str, str]
) -> FeedSession:
    return FeedSession(
        id=record.id,
        title=record.title,
        date=record.date,
        location=record.location,
        info=record.info,
        cancelled=record.cancelled,
        checkin_link=checkin_link(record.id),
        segments=[
            FeedSegment(
                start_time=segment.start_time,
                duration_minutes=segment.duration_minutes,
                title=segment.title,
                type_names=[type_names.get(tid, "") for tid in segment.type_ids],
            )
            for segment in record.segments
        ],
    )


@router.get("/sessions/ical/{name}")
async def get_sessions_ical(
    name: str,
    repo: _InstRepo,
    type_repo: _TypeRepo,
    settings_repo: Annotated[
        AbstractDojoSettingsRepository, Depends(get_dojo_settings_repo)
    ],
) -> Response:
    settings = await settings_repo.get()
    # The URL must end in the current dojo name. Renaming the dojo breaks
    # existing subscriptions on purpose: members re-subscribe, and the URL
    # never names a dojo that no longer exists.
    if name != feed_url_name(settings.dojo_name):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Calendar feed not found"
        )
    sessions = await repo.list_upcoming()
    type_names = {t.id: t.name for t in await type_repo.list()}
    content = build_ical(
        [_feed_session(s, type_names) for s in sessions],
        tz_name=config.TIMEZONE,
        calendar_name=settings.dojo_name,
    )
    return Response(content=content, media_type="text/calendar; charset=utf-8")


@router.post("/session-types", status_code=status.HTTP_201_CREATED)
async def create_session_type(
    payload: SessionTypeCreate,
    _claims: _Admin,
    repo: _TypeRepo,
    uow: _UoW,
) -> SessionTypeRead:
    try:
        result = await repo.add(payload.name)
        await uow.commit()
    except SessionTypeNameTaken as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=str(exc)
        ) from exc
    return _to_type_response(result)


def _type_is_referenced(
    type_id: str,
    templates: list[SessionTemplateRecord],
    instances: list[SessionInstanceRecord],
) -> bool:
    return any(type_id in seg.type_ids for t in templates for seg in t.segments) or any(
        type_id in seg.type_ids for i in instances for seg in i.segments
    )


@router.delete("/session-types/{type_id}")
async def delete_session_type(
    type_id: uuid.UUID,
    _claims: _Admin,
    repo: _TypeRepo,
    template_repo: _TmplRepo,
    instance_repo: _InstRepo,
    uow: _UoW,
) -> SessionTypeRead:
    existing = await repo.get(str(type_id))
    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Session type not found"
        )
    templates = await template_repo.list()
    instances = await instance_repo.list()
    if _type_is_referenced(str(type_id), templates, instances):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Session type '{existing.name}' cannot be deleted because it is"
                " referenced by one or more session segments."
            ),
        )
    deleted = await repo.delete(str(type_id))
    if deleted is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Session type not found"
        )
    await uow.commit()
    return _to_type_response(deleted)


# ---------------------------------------------------------------------------
# Session templates
# ---------------------------------------------------------------------------


@router.post("/sessions/templates", status_code=status.HTTP_201_CREATED)
async def create_session_template(
    payload: SessionTemplateCreate,
    _claims: _Admin,
    repo: _TmplRepo,
    instance_repo: _InstRepo,
    type_repo: _TypeRepo,
    uow: _UoW,
) -> SessionTemplateRead:
    await _require_known_types(payload.segments, type_repo)
    template = await templates.create(payload.model_dump(), repo, instance_repo)
    await uow.commit()
    return _to_template_response(template)


@router.get("/sessions/templates/{template_id}")
async def get_session_template(
    template_id: uuid.UUID,
    _claims: _Admin,
    repo: _TmplRepo,
) -> SessionTemplateRead:
    template = await repo.get(str(template_id))
    if template is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Template not found"
        )
    return _to_template_response(template)


@router.post("/sessions/templates/{template_id}/generate")
async def generate_session_instances(
    template_id: uuid.UUID,
    payload: GenerateRequest,
    _claims: _Admin,
    template_repo: _TmplRepo,
    instance_repo: _InstRepo,
    uow: _UoW,
) -> list[SessionInstanceRead]:
    try:
        created = await templates.generate_to_horizon(
            str(template_id),
            _parse_date(payload.horizon),
            template_repo,
            instance_repo,
        )
    except templates.TemplateChangeRefused as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    if created is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Template not found"
        )
    await uow.commit()
    return [_to_admin_response(record) for record in created]


# ---------------------------------------------------------------------------
# Session instances
# ---------------------------------------------------------------------------


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def create_adhoc_session(
    payload: SessionInstanceCreate,
    _claims: _Admin,
    repo: _InstRepo,
    type_repo: _TypeRepo,
    template_repo: _TmplRepo,
    uow: _UoW,
) -> SessionInstanceRead:
    await _require_known_types(payload.segments, type_repo)
    # Same reason, and the same 422, as the types: template_id is a foreign
    # key named in the body (#586).
    if (
        payload.template_id is not None
        and await template_repo.get(str(payload.template_id)) is None
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Template not found",
        )
    result = await repo.add(payload.model_dump())
    await uow.commit()
    return _to_admin_response(result)


@router.post("/sessions/{instance_id}/cancel")
async def cancel_session_instance(
    instance_id: uuid.UUID,
    _claims: _Admin,
    repo: _InstRepo,
    uow: _UoW,
) -> SessionInstanceRead:
    record = await repo.cancel(str(instance_id))
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session instance not found",
        )
    await uow.commit()
    return _to_admin_response(record)


@router.post("/sessions/{instance_id}/reinstate")
async def reinstate_session_instance(
    instance_id: uuid.UUID,
    _claims: _Admin,
    repo: _InstRepo,
    uow: _UoW,
) -> SessionInstanceRead:
    """Undo a Cancellation (#579). A cancelled series stays cancelled: this
    puts back only the one Session."""
    record = await repo.reinstate(str(instance_id))
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session instance not found",
        )
    await uow.commit()
    return _to_admin_response(record)


# response_model here is for OpenAPI only: a union does not choose by role. It
# accepts any dict as the admin model, so a returned dict would carry the
# coach_notes it holds to a member, and gain "coach_notes": null when it holds
# none. The reader picked the caller's model, so these routes serialize that
# model themselves (#619).
@router.get("/sessions", response_model=list[SessionRead])
async def list_upcoming_sessions(
    _claims: _Member,
    caller: _Caller,
    reader: _Reader,
    from_date: Annotated[date | None, Query(alias="from")] = None,
    to_date: Annotated[date | None, Query(alias="to")] = None,
) -> JSONResponse:
    if from_date is not None and to_date is not None:
        sessions = await reader.in_window(caller, from_date, to_date)
    else:
        sessions = await reader.upcoming(caller)
    return JSONResponse([s.model_dump(mode="json") for s in sessions])


@router.get("/sessions/{instance_id}", response_model=SessionRead)
async def get_session_instance(
    instance_id: uuid.UUID,
    _claims: _Member,
    caller: _Caller,
    reader: _Reader,
) -> JSONResponse:
    session = await reader.get(caller, str(instance_id))
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session instance not found",
        )
    return JSONResponse(session.model_dump(mode="json"))


@router.put("/sessions/{instance_id}")
async def update_session_instance(
    instance_id: uuid.UUID,
    payload: SessionInstanceUpdate,
    _claims: _Admin,
    repo: _InstRepo,
    type_repo: _TypeRepo,
    uow: _UoW,
) -> SessionInstanceRead:
    await _require_known_types(payload.segments, type_repo)
    record = await repo.update(str(instance_id), payload.changes())
    if record is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session instance not found",
        )
    await uow.commit()
    return _to_admin_response(record)


@router.patch("/sessions/templates/{template_id}")
async def update_session_template(
    template_id: uuid.UUID,
    payload: SessionTemplateUpdate,
    _claims: _Admin,
    template_repo: _TmplRepo,
    instance_repo: _InstRepo,
    type_repo: _TypeRepo,
    uow: _UoW,
) -> SessionTemplateRead:
    await _require_known_types(payload.segments, type_repo)
    try:
        template = await templates.reschedule(
            str(template_id), payload.changes(), template_repo, instance_repo
        )
    except templates.TemplateChangeRefused as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    if template is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Template not found"
        )
    await uow.commit()
    return _to_template_response(template)


@router.post("/sessions/templates/{template_id}/extend")
async def extend_session_template(
    template_id: uuid.UUID,
    payload: SessionTemplateExtend,
    _claims: _Admin,
    template_repo: _TmplRepo,
    instance_repo: _InstRepo,
    uow: _UoW,
) -> SessionTemplateRead:
    try:
        template = await templates.extend(
            str(template_id),
            _parse_date(payload.end_date),
            template_repo,
            instance_repo,
        )
    except templates.TemplateChangeRefused as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)
        ) from exc
    if template is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Template not found"
        )
    await uow.commit()
    return _to_template_response(template)


@router.delete("/sessions/templates/{template_id}")
async def delete_session_template(
    template_id: uuid.UUID,
    _claims: _Admin,
    template_repo: _TmplRepo,
    instance_repo: _InstRepo,
    uow: _UoW,
) -> SessionTemplateRead:
    template = await templates.cancel(str(template_id), template_repo, instance_repo)
    if template is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Template not found"
        )
    await uow.commit()
    return _to_template_response(template)
