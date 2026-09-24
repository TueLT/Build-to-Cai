"""Policy document có version: registry + grants + approval rules (Spec 005 §1, §3)."""

import hashlib
import json
from collections.abc import Mapping
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, PrivateAttr, model_validator

from governance.auth.actions import ACTION_REGISTRY, Action, ResourceType, registry_snapshot
from governance.auth.context import ConcreteId


class PrincipalType(StrEnum):
    USER = "user"
    AGENT = "agent"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class GrantCondition(_Frozen):
    """Điều kiện tối thiểu; key lạ bị reject khi load."""

    # Grant của agent chỉ áp dụng khi actor_chain có coordinator này (specialist chỉ qua coordinator).
    via_coordinator_agent_id: ConcreteId | None = None


class Grant(_Frozen):
    grant_id: ConcreteId
    principal_type: PrincipalType
    principal_id: ConcreteId
    action: Action
    resource_type: ResourceType
    resource_id: ConcreteId
    condition: GrantCondition = GrantCondition()
    obligations: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _check_shape(self) -> "Grant":
        if ACTION_REGISTRY[self.action].resource_type is not self.resource_type:
            raise ValueError("resource_type không khớp action")
        if (
            self.condition.via_coordinator_agent_id is not None
            and self.principal_type is not PrincipalType.AGENT
        ):
            raise ValueError("via_coordinator_agent_id chỉ dùng cho grant của agent")
        return self


class ApprovalRule(_Frozen):
    """Action cần human approval; resource_id None áp dụng mọi resource của action đó."""

    rule_id: ConcreteId
    action: Action
    resource_id: ConcreteId | None = None


class PolicyDocument(_Frozen):
    """policy_version tính từ nội dung (kể cả registry trong code), không nhận từ input."""

    org_id: ConcreteId
    grants: tuple[Grant, ...] = ()
    approval_rules: tuple[ApprovalRule, ...] = ()

    _policy_version: str = PrivateAttr(default="")

    @model_validator(mode="after")
    def _check_unique_ids(self) -> "PolicyDocument":
        grant_ids = [grant.grant_id for grant in self.grants]
        if len(grant_ids) != len(set(grant_ids)):
            raise ValueError("grant_id bị trùng")
        rule_ids = [rule.rule_id for rule in self.approval_rules]
        if len(rule_ids) != len(set(rule_ids)):
            raise ValueError("rule_id bị trùng")
        return self

    def model_post_init(self, __context: Any) -> None:
        self._policy_version = _compute_policy_version(self)

    @property
    def policy_version(self) -> str:
        return self._policy_version


def _compute_policy_version(document: PolicyDocument) -> str:
    # Fingerprint nội bộ của policy, không phải canonical payload serializer của Spec 004.
    content = {
        "registry": registry_snapshot(),
        "org_id": document.org_id,
        "grants": sorted(
            (grant.model_dump(mode="json") for grant in document.grants),
            key=lambda item: item["grant_id"],
        ),
        "approval_rules": sorted(
            (rule.model_dump(mode="json") for rule in document.approval_rules),
            key=lambda item: item["rule_id"],
        ),
    }
    encoded = json.dumps(content, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


# Tên cũ trong file policy legacy (trước Spec 009 §5) → tên hiện hành. Chỉ áp lúc load file,
# không nhận trong Template; xóa cùng file policy legacy ở Phase F.
LEGACY_POLICY_ALIASES: dict[str, str] = {"handoff.read": "effect.read", "handoff": "effect"}


def _legacy_aliases(data: Mapping[str, Any]) -> dict[str, Any]:
    def entry(item: Any, keys: tuple[str, ...]) -> Any:
        if not isinstance(item, Mapping):
            return item
        return {key: LEGACY_POLICY_ALIASES.get(value, value) if key in keys and isinstance(value, str) else value
                for key, value in item.items()}

    document = dict(data)
    if isinstance(document.get("grants"), list):
        document["grants"] = [entry(item, ("action", "resource_type")) for item in document["grants"]]
    if isinstance(document.get("approval_rules"), list):
        document["approval_rules"] = [entry(item, ("action",)) for item in document["approval_rules"]]
    return document


def load_policy(data: PolicyDocument | Mapping[str, Any]) -> PolicyDocument:
    """Validate policy từ object/dict; wildcard, action lạ hoặc field lạ → ValidationError."""
    if isinstance(data, PolicyDocument):
        return PolicyDocument.model_validate(data.model_dump())
    return PolicyDocument.model_validate(_legacy_aliases(data))
