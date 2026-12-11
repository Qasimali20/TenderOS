"""Role-based permissions. One table, checked on the server for every route."""
from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum

from fastapi import Depends, HTTPException, status

from app.core.auth import Principal, current_principal
from app.db.enums import OrgType, Role


class Perm(StrEnum):
    TENDER_READ = "tender:read"
    TENDER_MANAGE = "tender:manage"            # create, upload, analyse
    TENDER_APPROVE = "tender:approve"          # approve requirements, publish
    RUBRIC_MANAGE = "rubric:manage"
    RUBRIC_APPROVE = "rubric:approve"
    AMENDMENT_MANAGE = "amendment:manage"
    AMENDMENT_APPROVE = "amendment:approve"
    BIDS_OPEN = "bids:open"
    BIDS_EVALUATE = "bids:evaluate"
    SCORES_APPROVE = "scores:approve"
    EVALUATION_APPROVE = "evaluation:approve"
    SUPPLIER_PROFILE = "supplier:profile"
    SUPPLIER_EVIDENCE = "supplier:evidence"
    SUPPLIER_BID = "supplier:bid"
    SUPPLIER_BID_APPROVE = "supplier:bid_approve"
    AUDIT_READ = "audit:read"
    TEAM_MANAGE = "team:manage"
    SOURCES_SYNC = "sources:sync"              # refresh notices from public procurement portals
    ADMIN = "admin"


_AUTHORITY_READ = {Perm.TENDER_READ, Perm.AUDIT_READ}

ROLE_PERMISSIONS: dict[Role, frozenset[Perm]] = {
    Role.SUPPLIER_ADMIN: frozenset({
        Perm.TENDER_READ, Perm.SUPPLIER_PROFILE, Perm.SUPPLIER_EVIDENCE, Perm.SUPPLIER_BID,
        Perm.SUPPLIER_BID_APPROVE, Perm.AUDIT_READ, Perm.TEAM_MANAGE,
    }),
    Role.BID_MANAGER: frozenset({Perm.TENDER_READ, Perm.SUPPLIER_BID, Perm.AUDIT_READ}),
    Role.PROCUREMENT_OFFICER: frozenset(_AUTHORITY_READ | {
        Perm.TENDER_MANAGE, Perm.TENDER_APPROVE, Perm.RUBRIC_MANAGE, Perm.RUBRIC_APPROVE,
        Perm.AMENDMENT_MANAGE, Perm.AMENDMENT_APPROVE, Perm.BIDS_OPEN, Perm.TEAM_MANAGE,
    }),
    Role.EVALUATOR: frozenset(_AUTHORITY_READ | {Perm.BIDS_EVALUATE, Perm.SCORES_APPROVE}),
    Role.APPROVER: frozenset(_AUTHORITY_READ | {Perm.EVALUATION_APPROVE, Perm.AMENDMENT_APPROVE}),
    Role.PLATFORM_ADMIN: frozenset({Perm.TENDER_READ, Perm.AUDIT_READ, Perm.ADMIN, Perm.TEAM_MANAGE,
                                    Perm.SOURCES_SYNC}),
}

# Roles an organisation's administrator may give to colleagues, by organisation type.
ASSIGNABLE_ROLES: dict[OrgType, tuple[Role, ...]] = {
    OrgType.SUPPLIER: (Role.SUPPLIER_ADMIN, Role.BID_MANAGER),
    OrgType.AUTHORITY: (Role.PROCUREMENT_OFFICER, Role.EVALUATOR, Role.APPROVER),
    OrgType.PLATFORM: (Role.PLATFORM_ADMIN,),
}


def has(principal: Principal, perm: Perm) -> bool:
    return perm in ROLE_PERMISSIONS.get(principal.role, frozenset())


def require(*perms: Perm) -> Callable[..., Principal]:
    """Dependency factory: the caller must hold every listed permission."""

    def dependency(principal: Principal = Depends(current_principal)) -> Principal:
        missing = [p for p in perms if not has(principal, p)]
        if missing:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"Role '{principal.role}' is not permitted to perform this action ({', '.join(missing)})",
            )
        return principal

    return dependency
