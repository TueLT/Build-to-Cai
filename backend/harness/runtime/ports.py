"""Port inject vào graph; adapter thật (OpenAI, source registry, Task Services) nằm ngoài harness."""

from typing import Protocol

from harness.runtime.types import (
    EffectReceipt,
    EffectRequest,
    KnowledgeQuery,
    KnowledgeResult,
    MetricQuery,
    MetricsResult,
    ModelContext,
    Outcome,
)


class ModelPort(Protocol):
    """Nhận context giới hạn, trả một outcome có cấu trúc theo outcome_kind."""

    def decide(self, context: ModelContext) -> Outcome: ...


class MetricsPort(Protocol):
    """ReadMetrics; adapter tự authorize theo scope_ref, không tin quyền do model khai."""

    def read_metrics(self, query: MetricQuery, *, scope_ref: str) -> MetricsResult: ...


class KnowledgePort(Protocol):
    """RetrieveEvidence; kiểm access trước khi đưa excerpt vào context."""

    def retrieve_evidence(self, query: KnowledgeQuery, *, scope_ref: str) -> KnowledgeResult: ...


class ContextKnowledgePort(Protocol):
    """Nạp corpus `full_context` được bind và được phép vào context đầu run (ADR 010 §1).

    Trả kết quả theo từng corpus (evidence tách theo section); corpus không được phép bị bỏ qua.
    """

    def load(self, agent_id: str, scope_ref: str) -> list[KnowledgeResult]: ...


class EffectPort(Protocol):
    """Áp dụng effect đã duyệt (task + notification cho người nhận); idempotent theo effect_key.

    Cùng effect_key phải trả lại receipt đã commit, không tạo task/notification
    thứ hai. Ba gate binding/caller/recipient (Spec 003 §5, Spec 009 §5) thuộc adapter.
    """

    def apply(self, request: EffectRequest) -> EffectReceipt: ...
