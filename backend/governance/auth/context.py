"""ExecutionContext, ResourceRef và execution scope đã resolve (Spec 005 §2)."""

from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, model_validator

from governance.auth.actions import ACTION_REGISTRY, Action, ResourceType

_WILDCARD_CHARS = ("*", "?")


def _require_concrete_id(value: str) -> str:
    if not value or not value.strip():
        raise ValueError("id rỗng")
    if any(ch in value for ch in _WILDCARD_CHARS):
        raise ValueError("không cho phép wildcard trong id")
    return value


ConcreteId = Annotated[str, AfterValidator(_require_concrete_id)]


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class ExecutionContext(_Frozen):
    """Context do resolver dựng per-request/activation; không serialize ra wire hay checkpoint."""

    context_id: ConcreteId
    org_id: ConcreteId
    initiator_user_id: ConcreteId
    actor_agent_id: ConcreteId | None = None
    actor_chain: tuple[ConcreteId, ...] = ()
    run_id: ConcreteId | None = None
    task_id: ConcreteId | None = None
    conversation_id: ConcreteId | None = None
    config_version: ConcreteId | None = None
    execution_scope_ref: ConcreteId | None = None

    @property
    def is_agent_execution(self) -> bool:
        return self.actor_agent_id is not None or self.run_id is not None


class ResourceRef(_Frozen):
    """Một resource cụ thể; không có dạng "mọi resource"."""

    org_id: ConcreteId
    resource_type: ResourceType
    resource_id: ConcreteId


class ScopeEntry(_Frozen):
    action: Action
    resource_type: ResourceType
    resource_id: ConcreteId

    @model_validator(mode="after")
    def _resource_matches_action(self) -> "ScopeEntry":
        if ACTION_REGISTRY[self.action].resource_type is not self.resource_type:
            raise ValueError("resource_type không khớp action")
        return self


class ExecutionScope(_Frozen):
    """Scope đã resolve từ execution_scope_ref; child phải bằng hoặc hẹp hơn parent."""

    scope_ref: ConcreteId
    org_id: ConcreteId
    initiator_user_id: ConcreteId
    agent_id: ConcreteId | None = None
    parent_scope_ref: ConcreteId | None = None
    entries: frozenset[ScopeEntry] = frozenset()

    def permits(self, action: Action, resource: ResourceRef) -> bool:
        entry = ScopeEntry(
            action=action,
            resource_type=resource.resource_type,
            resource_id=resource.resource_id,
        )
        return resource.org_id == self.org_id and entry in self.entries
