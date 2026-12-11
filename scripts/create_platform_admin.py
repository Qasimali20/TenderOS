#!/usr/bin/env python
"""Create (or reset the password of) a platform administrator. The password is read from a prompt.

    cd backend && uv run python ../scripts/create_platform_admin.py admin@example.org "Full Name"
"""
from __future__ import annotations

import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
from sqlalchemy import func, select  # noqa: E402

from app.core.passwords import MIN_LENGTH, hash_password  # noqa: E402
from app.db.enums import OrgType, Role  # noqa: E402
from app.db.models import Organization, User  # noqa: E402
from app.db.session import session_scope  # noqa: E402

if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    email, name = sys.argv[1].lower(), sys.argv[2]
    password = getpass.getpass("Password: ")
    if len(password) < MIN_LENGTH or password != getpass.getpass("Repeat password: "):
        sys.exit(f"Passwords must match and be at least {MIN_LENGTH} characters long.")
    with session_scope() as db:
        org = db.scalars(select(Organization).where(Organization.name == "TENDEROS Platform")).first()
        if org is None:
            org = Organization(name="TENDEROS Platform", organization_type=OrgType.PLATFORM.value)
            db.add(org)
            db.flush()
        user = db.scalars(select(User).where(func.lower(User.email) == email)).first()
        if user is None:
            db.add(User(organization_id=org.id, role=Role.PLATFORM_ADMIN.value, email=email, name=name,
                        password_hash=hash_password(password)))
            print(f"Created platform administrator {email}")
        elif user.organization_id == org.id:
            user.password_hash = hash_password(password)
            print(f"Password reset for {email}")
        else:
            sys.exit("This email address belongs to a user of another organisation.")
