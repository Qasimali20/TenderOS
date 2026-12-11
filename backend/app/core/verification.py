"""Organisation verification: the platform confirms who an organisation is before it can deal with others."""
from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.db.models import Organization

VERIFIED = "verified"


def require_verified(db: Session, organization_id: str, action: str) -> None:
    """Refuse an action that affects other organisations until this one has been verified."""
    org = db.get(Organization, organization_id)
    if org is None or org.verification_status != VERIFIED:
        state = org.verification_status if org else "unknown"
        hint = {"pending": "Your verification request is being reviewed.",
                "rejected": "Your verification request was not accepted; see Company & Team for the reason."}.get(
                    state, "Submit your registration details under Company & Team.")
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Your organisation must be verified before it can {action}. {hint}")
