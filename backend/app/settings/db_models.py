from datetime import UTC, datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import UUIDBase


class DojoSettings(UUIDBase):
    """The defaults live in `DEFAULT_DOJO_SETTINGS` (repository.py), not here."""

    __tablename__ = "dojo_settings"
    # One row per instance, held by the database (#431): a unique index on a
    # constant makes every row collide with every other.
    __table_args__ = (
        Index("uq_dojo_settings_single_row", text("(true)"), unique=True),
    )

    dojo_name: Mapped[str] = mapped_column(String(255), nullable=False)
    logo_url: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    primary_colour: Mapped[str] = mapped_column(String(7), nullable=False)
    checkin_window_before_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    checkin_window_after_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    background_image_url: Mapped[str | None] = mapped_column(
        String(1024), nullable=True
    )
    login_show_background: Mapped[bool] = mapped_column(Boolean, nullable=False)
    login_show_logo: Mapped[bool] = mapped_column(Boolean, nullable=False)
    login_show_name: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
