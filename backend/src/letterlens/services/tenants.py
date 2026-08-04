"""Joining an employer tenant with an invite code."""

from __future__ import annotations

from letterlens.api.errors import not_found
from letterlens.container import Container
from letterlens.db import DbContext
from letterlens.db import repo as R
from letterlens.services.principal import Principal


class TenantService:
    def __init__(self, container: Container) -> None:
        self.c = container

    def redeem(self, principal: Principal, code: str) -> None:
        with self.c.db.session(DbContext.as_system()) as conn:
            result = R.redeem_invite(conn, code, principal.user_id)
            if result is None:
                raise not_found("invite")
            R.audit(
                conn,
                principal.user_id,
                "invite.redeem",
                "tenant",
                result["tenant_id"],
                tenant_id=result["tenant_id"],
                details={"role": result["role"]},
            )
