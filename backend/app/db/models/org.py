from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, created_at, pk


class Organization(Base):
    __tablename__ = "organizations"

    id: Mapped[str] = pk("ORG")
    name: Mapped[str] = mapped_column(String(200), unique=True)
    organization_type: Mapped[str] = mapped_column(String(20), index=True)
    status: Mapped[str] = mapped_column(String(20), default="active")
    # Identity check by the platform: unverified | pending | verified | rejected. An unverified organisation can
    # work privately, but cannot publish tenders or lodge bids with another organisation.
    verification_status: Mapped[str] = mapped_column(String(20), default="unverified", index=True)
    registration_number: Mapped[str | None] = mapped_column(String(120))
    verification_document_id: Mapped[str | None] = mapped_column(String(40))
    verification_note: Mapped[str | None] = mapped_column(Text)
    verification_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    verified_by: Mapped[str | None] = mapped_column(String(40))
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = pk("USR")
    organization_id: Mapped[str] = mapped_column(ForeignKey("organizations.id"), index=True)
    role: Mapped[str] = mapped_column(String(30))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(20), default="active")
    # scrypt hash. NULL only for accounts that cannot sign in.
    password_hash: Mapped[str | None] = mapped_column(String(300))
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = created_at()
