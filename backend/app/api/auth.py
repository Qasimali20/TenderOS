"""Accounts: organisation sign-up, password sign-in and team management."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import read_upload
from app.config import get_settings
from app.core import audit
from app.core.auth import Principal, current_principal, issue_token, principal_for_user
from app.core.tenant_scope import demo_workspace
from app.core.passwords import hash_password, verify_password
from app.core.permissions import ASSIGNABLE_ROLES, ROLE_PERMISSIONS, Perm, require
from app.db.base import utcnow
from app.db.enums import OrgType, Role
from app.db.models import Organization, SupplierProfile, User
from app.db.session import get_db
from app.schemas.inputs import Login, PasswordChange, Register, TeamMemberCreate, TeamMemberPatch, VerificationDecision
from app.services import document_service

router = APIRouter(tags=["auth"])

# Sliding-window limit on sign-in and sign-up attempts per client address (single-node, in process).
_WINDOW, _MAX_ATTEMPTS = 300.0, 12
_attempts: dict[str, deque[float]] = defaultdict(deque)
_lock = threading.Lock()


def _throttle(request: Request) -> None:
    key = request.client.host if request.client else "unknown"
    now = time.monotonic()
    with _lock:
        window = _attempts[key]
        while window and now - window[0] > _WINDOW:
            window.popleft()
        if len(window) >= _MAX_ATTEMPTS:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts. Try again in a few minutes.",
                                headers={"Retry-After": str(int(_WINDOW - (now - window[0])) + 1)})
        window.append(now)


def _me(principal: Principal) -> dict:
    return {"user_id": principal.user_id, "name": principal.name, "email": principal.email,
            "role": principal.role.value, "organization_id": principal.organization_id,
            "organization_name": principal.organization_name,
            "organization_type": principal.organization_type.value,
            "organization_verified": principal.organization_verified,
            "permissions": sorted(ROLE_PERMISSIONS.get(principal.role, frozenset()))}


def _member(user: User) -> dict:
    return {"id": user.id, "name": user.name, "email": user.email, "role": user.role, "status": user.status,
            "last_login_at": user.last_login_at.isoformat() if user.last_login_at else None,
            "created_at": user.created_at.isoformat()}


def _email_taken(db: Session, email: str) -> bool:
    return db.scalar(select(User.id).where(func.lower(User.email) == email)) is not None


@router.post("/auth/register", status_code=status.HTTP_201_CREATED)
def register(body: Register, request: Request, db: Session = Depends(get_db)) -> dict:
    """Create an organisation and its first user. The first user administers the organisation's team."""
    _throttle(request)
    email, org_name = body.email.lower(), " ".join(body.organization_name.split())
    # Sample organisations and visitors' demo workspaces are recognised by these markers, and demo workspaces
    # are deleted on a timer. A registered organisation must never be mistaken for one.
    if "(sample" in org_name.lower() or email.endswith(("-sample.test", "@sample-authority.test")):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            "That name or email address is reserved for the sample scenario. Please choose another.")
    if _email_taken(db, email):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email address already exists")
    if db.scalar(select(Organization.id).where(func.lower(Organization.name) == org_name.lower())):
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "An organisation with this name is already registered. Ask its administrator to add you.")
    org_type = OrgType(body.organization_type)
    org = Organization(name=org_name, organization_type=org_type.value)
    db.add(org)
    db.flush()
    role = Role.SUPPLIER_ADMIN if org_type is OrgType.SUPPLIER else Role.PROCUREMENT_OFFICER
    user = User(organization_id=org.id, role=role.value, email=email, name=body.name.strip(),
                password_hash=hash_password(body.password), last_login_at=utcnow())
    db.add(user)
    if org_type is OrgType.SUPPLIER:
        db.add(SupplierProfile(organization_id=org.id, legal_name=org_name))
    db.flush()
    principal = principal_for_user(user, org)
    audit.record(db, principal, "ORGANIZATION_REGISTERED", "organization", org.id,
                 metadata={"organization_type": org_type.value})
    db.commit()
    return {"token": issue_token(user), "user": _me(principal)}


@router.post("/auth/login")
def login(body: Login, request: Request, db: Session = Depends(get_db)) -> dict:
    _throttle(request)
    row = db.execute(select(User, Organization).join(Organization, Organization.id == User.organization_id)
                     .where(func.lower(User.email) == body.email.lower())).first()
    user, org = row if row else (None, None)
    valid = verify_password(body.password, user.password_hash if user else None)
    if not valid or user is None or user.status != "active" or org.status != "active":
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Email address or password is incorrect")
    if get_settings().demo_lock_template and org.name.endswith("(sample)"):
        # The shared sample scenario is the template every demo copy is made from; nobody edits it directly.
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Sample accounts are opened with the Try the demo button, "
                            "which gives you a private copy of the scenario.")
    user.last_login_at = utcnow()
    principal = principal_for_user(user, org)
    audit.record(db, principal, "USER_SIGNED_IN", "user", user.id)
    db.commit()
    return {"token": issue_token(user), "user": _me(principal)}


@router.get("/me")
def me(principal: Principal = Depends(current_principal)) -> dict:
    return _me(principal)


@router.post("/me/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(body: PasswordChange, principal: Principal = Depends(current_principal),
                    db: Session = Depends(get_db)) -> None:
    user = db.get(User, principal.user_id)
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "The current password is incorrect")
    user.password_hash = hash_password(body.new_password)
    audit.record(db, principal, "PASSWORD_CHANGED", "user", user.id)
    db.commit()


@router.get("/organizations")
def organizations(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> list[dict]:
    stmt = select(Organization).order_by(Organization.name)
    if not principal.is_platform_admin:
        stmt = stmt.where(Organization.id == principal.organization_id)
    return [{"id": o.id, "name": o.name, "organization_type": o.organization_type, "status": o.status}
            for o in db.scalars(stmt)]


@router.get("/organizations/{organization_id}")
def organization(organization_id: str, principal: Principal = Depends(current_principal),
                 db: Session = Depends(get_db)) -> dict:
    org = db.get(Organization, organization_id)
    if org is None or not (principal.is_platform_admin or org.id == principal.organization_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    return {"id": org.id, "name": org.name, "organization_type": org.organization_type, "status": org.status}


# --------------------------------------------------------------------------------------- verification
def _verification(org: Organization, db: Session, *, detail: bool = False) -> dict:
    data = {"id": org.id, "name": org.name, "organization_type": org.organization_type,
            "verification_status": org.verification_status, "registration_number": org.registration_number,
            "verification_note": org.verification_note, "verification_document_id": org.verification_document_id,
            "requested_at": org.verification_requested_at.isoformat() if org.verification_requested_at else None,
            "verified_at": org.verified_at.isoformat() if org.verified_at else None,
            "created_at": org.created_at.isoformat()}
    if detail:
        users = list(db.scalars(select(User).where(User.organization_id == org.id).order_by(User.created_at)))
        data |= {"users": len(users), "contact": {"name": users[0].name, "email": users[0].email} if users else None}
    return data


@router.get("/organization/verification")
def my_verification(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    return _verification(db.get(Organization, principal.organization_id), db)


@router.post("/organization/verification")
async def request_verification(
    registration_number: str = Form(..., min_length=3, max_length=120), file: UploadFile = File(...),
    principal: Principal = Depends(require(Perm.TEAM_MANAGE)), db: Session = Depends(get_db),
) -> dict:
    """Submit the organisation's registration number and a supporting document for review by the platform."""
    org = db.get(Organization, principal.organization_id)
    if org.verification_status == "verified":
        raise HTTPException(status.HTTP_409_CONFLICT, "Your organisation is already verified")
    stored = document_service.store_document(
        db, organization_id=org.id, uploaded_by=principal.user_id, filename=file.filename or "registration.pdf",
        data=await read_upload(file), classification="verification", embed=False)
    org.registration_number, org.verification_document_id = registration_number.strip(), stored.document.id
    org.verification_status, org.verification_requested_at, org.verification_note = "pending", utcnow(), None
    audit.record(db, principal, "VERIFICATION_REQUESTED", "organization", org.id,
                 metadata={"document_id": stored.document.id})
    db.commit()
    return _verification(org, db)


@router.get("/admin/organizations")
def admin_organizations(principal: Principal = Depends(require(Perm.ADMIN)), db: Session = Depends(get_db)) -> list[dict]:
    """Every registered organisation with its verification state. Platform administrators only."""
    order = {"pending": 0, "unverified": 1, "rejected": 2, "verified": 3}
    rows = [o for o in db.scalars(select(Organization)) if o.organization_type != OrgType.PLATFORM.value]
    rows.sort(key=lambda o: (order.get(o.verification_status, 9), o.created_at))
    return [_verification(o, db, detail=True) for o in rows]


@router.post("/admin/organizations/{organization_id}/verification")
def decide_verification(organization_id: str, body: VerificationDecision,
                        principal: Principal = Depends(require(Perm.ADMIN)), db: Session = Depends(get_db)) -> dict:
    org = db.get(Organization, organization_id)
    if org is None or org.organization_type == OrgType.PLATFORM.value:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organization not found")
    if body.decision == "rejected" and not (body.note or "").strip():
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Give the reason, so the organisation knows what to correct")
    org.verification_status, org.verification_note = body.decision, (body.note or "").strip() or None
    org.verified_by, org.verified_at = principal.user_id, utcnow()
    audit.record(db, principal, "ORGANIZATION_VERIFICATION_DECIDED", "organization", org.id, visible_to=[org.id],
                 metadata={"decision": body.decision, "note": org.verification_note})
    db.commit()
    return _verification(org, db, detail=True)


# ------------------------------------------------------------------------------------------------- team
@router.get("/team")
def team(principal: Principal = Depends(current_principal), db: Session = Depends(get_db)) -> dict:
    rows = db.scalars(select(User).where(User.organization_id == principal.organization_id).order_by(User.created_at))
    return {"members": [_member(u) for u in rows],
            "assignable_roles": [r.value for r in ASSIGNABLE_ROLES.get(principal.organization_type, ())]}


@router.post("/team", status_code=status.HTTP_201_CREATED)
def add_member(body: TeamMemberCreate, principal: Principal = Depends(require(Perm.TEAM_MANAGE)),
               db: Session = Depends(get_db)) -> dict:
    """Add a colleague with an initial password, which they change after their first sign-in."""
    if Role(body.role) not in ASSIGNABLE_ROLES.get(principal.organization_type, ()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "This role does not exist in your type of organisation")
    if demo_workspace(principal.organization_name):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Team accounts cannot be created inside a demo workspace. "
                            "Register your organisation to add colleagues.")
    email = body.email.lower()
    if email.endswith(("-sample.test", "@sample-authority.test")):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "That email address is reserved for the sample scenario.")
    if _email_taken(db, email):
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email address already exists")
    user = User(organization_id=principal.organization_id, role=body.role, email=email, name=body.name.strip(),
                password_hash=hash_password(body.password))
    db.add(user)
    db.flush()
    audit.record(db, principal, "TEAM_MEMBER_ADDED", "user", user.id, metadata={"role": body.role})
    db.commit()
    return _member(user)


@router.patch("/team/{user_id}")
def update_member(user_id: str, body: TeamMemberPatch, principal: Principal = Depends(require(Perm.TEAM_MANAGE)),
                  db: Session = Depends(get_db)) -> dict:
    user = db.get(User, user_id)
    if user is None or user.organization_id != principal.organization_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Team member not found")
    if user.id == principal.user_id and (body.role is not None or body.status is not None):
        raise HTTPException(status.HTTP_409_CONFLICT, "You cannot change your own role or deactivate yourself")
    before = {"role": user.role, "status": user.status}
    if body.role is not None:
        if Role(body.role) not in ASSIGNABLE_ROLES.get(principal.organization_type, ()):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "This role does not exist in your type of organisation")
        user.role = body.role
    if body.status is not None:
        user.status = body.status
    if body.password is not None:
        user.password_hash = hash_password(body.password)
    audit.record(db, principal, "TEAM_MEMBER_UPDATED", "user", user.id, metadata={
        "before": before, "after": {"role": user.role, "status": user.status},
        "password_reset": body.password is not None})
    db.commit()
    return _member(user)
