"""Permission-based role access control.

Roles are coarse (``admin``, ``operator``, ``viewer``); all authorization checks
are expressed against explicit permissions so UI, API, bot and services share
one policy. Services re-check critical permissions before performing actions.
"""
from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, ConfigDict

from convai.domain.enums import UserRole
from convai.errors import AuthorizationError


class Permission(str, Enum):
    ANALYTICS_READ = "analytics:read"
    CONVERSATIONS_READ = "conversations:read"
    KNOWLEDGE_READ = "knowledge:read"
    HITL_READ = "hitl:read"
    HITL_RESOLVE = "hitl:resolve"
    HITL_DISPATCH = "hitl:dispatch"
    CAMPAIGNS_READ = "campaigns:read"
    CAMPAIGNS_MANAGE = "campaigns:manage"
    CAMPAIGNS_APPROVE = "campaigns:approve"
    RECEIPTS_READ = "receipts:read"
    RECEIPT_VERIFY = "receipts:verify"
    KNOWLEDGE_WRITE = "knowledge:write"
    CONFIG_MANAGE = "config:manage"


_VIEWER_PERMISSIONS = frozenset(
    {
        Permission.ANALYTICS_READ,
        Permission.CONVERSATIONS_READ,
        Permission.KNOWLEDGE_READ,
        Permission.HITL_READ,
        Permission.CAMPAIGNS_READ,
        Permission.RECEIPTS_READ,
    }
)

_OPERATOR_PERMISSIONS = _VIEWER_PERMISSIONS | frozenset(
    {
        Permission.HITL_RESOLVE,
        Permission.HITL_DISPATCH,
    }
)

_ADMIN_PERMISSIONS = _OPERATOR_PERMISSIONS | frozenset(
    {
        Permission.CAMPAIGNS_MANAGE,
        Permission.CAMPAIGNS_APPROVE,
        Permission.RECEIPT_VERIFY,
        Permission.KNOWLEDGE_WRITE,
        Permission.CONFIG_MANAGE,
    }
)

ROLE_PERMISSIONS: dict[UserRole, frozenset[Permission]] = {
    UserRole.VIEWER: _VIEWER_PERMISSIONS,
    UserRole.OPERATOR: _OPERATOR_PERMISSIONS,
    UserRole.ADMIN: _ADMIN_PERMISSIONS,
}


class Principal(BaseModel):
    """Authenticated operator identity."""

    model_config = ConfigDict(frozen=True)

    username: str
    role: UserRole = UserRole.VIEWER
    session_id: str | None = None

    @property
    def permissions(self) -> frozenset[Permission]:
        return ROLE_PERMISSIONS.get(self.role, frozenset())

    def has(self, permission: Permission) -> bool:
        return permission in self.permissions

    def require(self, permission: Permission) -> None:
        if not self.has(permission):
            raise AuthorizationError(
                f"Permission {permission.value!r} is required for this action",
                details={"required_permission": permission.value},
            )


def principal_for_role(username: str, role: UserRole | str, *, session_id: str | None = None) -> Principal:
    if isinstance(role, str):
        role = UserRole(role.strip().lower())
    return Principal(username=username, role=role, session_id=session_id)


# A trusted system actor used for internal service calls (worker, pollers).
SYSTEM_PRINCIPAL = Principal(username="system", role=UserRole.ADMIN)


__all__ = [
    "ROLE_PERMISSIONS",
    "SYSTEM_PRINCIPAL",
    "Permission",
    "Principal",
    "principal_for_role",
]
