"""The authenticated caller and the database context derived from it."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from letterlens.api.auth import Identity
from letterlens.db import Database, DbContext
from letterlens.db.repo import Membership, memberships, resolve_user

PLATFORM_ADMIN_GROUP = "platform_admin"
_CACHE_SECONDS = 60


@dataclass(frozen=True)
class Principal:
    identity: Identity
    user: dict[str, Any]
    memberships: tuple[Membership, ...]

    @property
    def user_id(self) -> str:
        return str(self.user["id"])

    def is_tenant_admin(self, tenant_id: str) -> bool:
        return any(m.tenant_id == tenant_id and m.role == "admin" for m in self.memberships)

    @property
    def is_platform_admin(self) -> bool:
        return PLATFORM_ADMIN_GROUP in self.identity.groups

    @property
    def plan(self) -> str:
        expires = self.user.get("plan_expires_at")
        if self.user["plan"] == "plus" and (expires is None or expires > datetime.now(UTC)):
            return "plus"
        if self.memberships:
            return "plus"  # employer benefit
        return "free"

    @property
    def ctx(self) -> DbContext:
        return DbContext(user_id=self.user_id)


