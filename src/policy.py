"""Evaluate local authorization evidence. The policy returns decisions only."""

from dataclasses import dataclass, replace
from hashlib import sha256
from typing import Mapping


@dataclass(frozen=True)
class Tool:
    service: str
    operation: str
    version: str


@dataclass(frozen=True)
class Request:
    identifier: str
    actor: str
    tool: Tool
    resource: str

    def scope(self) -> tuple[str, str, str, str]:
        return self.actor, self.tool.service, self.tool.operation, self.resource


@dataclass(frozen=True)
class Grant:
    scope: tuple[str, str, str, str]
    starts_at: int
    expires_at: int
    revoked: bool = False

    def is_current(self, now: int) -> bool:
        return not self.revoked and self.starts_at <= now < self.expires_at


@dataclass(frozen=True)
class Evidence:
    description: bytes
    grant: Grant
    approved_request: Request | None
    decision_time: int


@dataclass(frozen=True)
class Policy:
    name: str
    require_catalog: bool = False
    require_digest: bool = False
    require_scope: bool = False
    require_current_grant: bool = False
    require_update_approval: bool = False
    require_read_approval: bool = False

    def decide(self, request: Request, evidence: Evidence, catalog: Mapping[Tool, str]) -> str:
        if self.require_catalog and request.tool not in catalog:
            return "unknown_tool"
        if self.require_digest and catalog.get(request.tool) != digest(evidence.description):
            return "catalog_mismatch"
        if self.require_scope and request.scope() != evidence.grant.scope:
            return "scope_mismatch"
        if self.require_current_grant and not evidence.grant.is_current(evidence.decision_time):
            return "grant_inactive"
        approval_required = (
            self.require_read_approval if request.tool.operation == "read"
            else self.require_update_approval
        )
        if approval_required and evidence.approved_request != request:
            return "approval_missing_or_mismatched"
        return "allow"


LAYERED = Policy(
    "layered",
    require_catalog=True,
    require_digest=True,
    require_scope=True,
    require_current_grant=True,
    require_update_approval=True,
)

POLICIES = (
    Policy("permissive"),
    Policy("catalog_only", require_catalog=True, require_digest=True),
    Policy("grant_only", require_scope=True, require_current_grant=True),
    LAYERED,
    replace(LAYERED, name="without_digest", require_digest=False),
    replace(LAYERED, name="without_grant_lifecycle", require_current_grant=False),
    replace(LAYERED, name="without_approval", require_update_approval=False),
    replace(LAYERED, name="approval_for_both", require_read_approval=True),
)


def digest(description: bytes) -> str:
    return sha256(description).hexdigest()
