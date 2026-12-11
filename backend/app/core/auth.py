"""Session authentication: signed, short-lived bearer tokens issued after a password sign-in.
Every request is authenticated and every permission is enforced server-side from the token's subject."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

import jwt
from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db.base import utcnow
from app.db.enums import OrgType, Role
from app.db.models import Organization, User
from app.db.session import get_db

_ALGORITHM = "HS256"
_bearer = HTTPBearer(auto_error=False)


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: str
    name: str
    email: str
    role: Role
    organization_id: str
    organization_name: str
    organization_type: OrgType
    organization_verified: bool = True

    @property
    def is_supplier(self) -> bool:
        return self.organization_type is OrgType.SUPPLIER

    @property
    def is_authority(self) -> bool:
        return self.organization_type is OrgType.AUTHORITY

    @property
    def is_platform_admin(self) -> bool:
        return self.role is Role.PLATFORM_ADMIN


def issue_token(user: User) -> str:
    settings = get_settings()
    now = utcnow()
    payload = {"sub": user.id, "iat": now, "exp": now + timedelta(hours=settings.session_hours)}
    return jwt.encode(payload, settings.secret_key, algorithm=_ALGORITHM)


def _principal_from_token(token: str, db: Session) -> Principal:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired session")
    try:
        claims = jwt.decode(token, get_settings().secret_key, algorithms=[_ALGORITHM])
    except jwt.PyJWTError as exc:
        raise unauthorized from exc
    row = db.query(User, Organization).join(Organization, Organization.id == User.organization_id).filter(
        User.id == claims.get("sub"), User.status == "active", Organization.status == "active"
    ).first()
    if row is None:
        raise unauthorized
    return principal_for_user(*row)


def principal_for_user(user: User, org: Organization) -> Principal:
    return Principal(
        user_id=user.id, name=user.name, email=user.email, role=Role(user.role),
        organization_id=org.id, organization_name=org.name, organization_type=OrgType(org.organization_type),
        organization_verified=org.verification_status == "verified",
    )


def current_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    db: Session = Depends(get_db),
) -> Principal:
    if credentials is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    principal = _principal_from_token(credentials.credentials, db)
    request.state.principal = principal
    return principal


def stream_principal(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    access_token: str | None = Query(default=None),
    db: Session = Depends(get_db),
) -> Principal:
    """For EventSource and <img>, which cannot set headers: accept the same token as a query parameter."""
    token = credentials.credentials if credentials else access_token
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Authentication required")
    principal = _principal_from_token(token, db)
    request.state.principal = principal
    return principal
