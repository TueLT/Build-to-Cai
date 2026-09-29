"""Port inject vào graph; adapter thật (OpenAI, source registry, Task Services) nằm ngoài harness."""

from typing import Protocol

from harness.runtime.types import (
    EffectReceipt,
    EffectRequest,
    FileQuery,
    KnowledgeQuery,
    KnowledgeResult,
    MetricQuery,
    MetricsResult,
    ModelContext,
    Outcome,
    ToolCallOutcome,
    ToolCallResult,
)


class ModelPort(Protocol):
    """Nhận context giới hạn, trả một outcome có cấu trúc theo outcome_kind."""

    def decide(self, context: ModelContext) -> Outcome: ...


class MetricsPort(Protocol):
    """ReadMetrics; adapter tự authorize theo scope_ref, không tin quyền do model khai."""

    def read_metrics(self, query: MetricQuery, *, scope_ref: str) -> MetricsResult: ...


class KnowledgePort(Protocol):
    """RetrieveEvidence; kiểm access trước khi đưa excerpt vào context.

    `approved_corpora`: corpus cần duyệt (Template `requires_approval`) mà con người đã duyệt truy
    xuất trong run này. Adapter không truy xuất corpus cần duyệt nằm ngoài tập này (fail closed);
    duyệt không thay kiểm quyền.
    """

    def retrieve_evidence(self, query: KnowledgeQuery, *, scope_ref: str,
                          approved_corpora: frozenset[str] = frozenset()) -> KnowledgeResult: ...


class ToolDrift(RuntimeError):
    """Server/tool lệch manifest đã pin trong Template version run (Spec 012 §4.3): run dừng, không gọi.

    Thông điệp an toàn để ghi vào failure của run (không chứa secret hay nội dung server).
    """


class ConnectorToolPort(Protocol):
    """Gate `tool.execute` cho tool connector (Spec 012 §4); adapter tự kiểm quyền theo scope_ref.

    Thứ tự: args theo inputSchema đã pin → quyền requester ∩ agent ∩ scope (`tool.execute` và
    `source.read` trên tool) → drift (khi
    `verify_manifest`, lần gọi đầu mỗi run) → egress → credential → gọi → cắt output → audit
    `tool_call`. Deny trả `status="denied"` (run chờ quyền); drift raise `ToolDrift`; lỗi khác là
    kết quả `status="error"` có cấu trúc, run không chết.
    """

    def call_tool(self, request: ToolCallOutcome, *, run_id: str, agent_id: str, scope_ref: str,
                  verify_manifest: bool) -> ToolCallResult: ...


class RetrievalApprovalPort(Protocol):
    """Luật duyệt truy xuất của Template (Phase H): corpus cần duyệt mà truy vấn này sẽ chạm tới.

    Tính cùng tập corpus đích với `retrieve_evidence` (corpus_refs tường minh, hoặc mọi corpus
    được bind và được phép khi để trống) nhưng không truy xuất gì.
    """

    def approval_targets(self, query: KnowledgeQuery, *, scope_ref: str) -> list[str]: ...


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


class FileReadPort(Protocol):
    """Built-in `read_file` (Spec 026): đoạn văn bản của file hội thoại được đưa cho run. File không được đưa/đã xóa/
    không phải văn bản → kết quả `status=error`; requester mất quyền đọc hội thoại → `status=denied` (run chờ quyền)."""

    def read_file(self, query: FileQuery, *, run_id: str, scope_ref: str, call_id: str) -> ToolCallResult: ...


class TreeBudgetPort(Protocol):
    """Budget lượt model cho cả cây run (Spec 015 §2, Q15.13, `CAI_RUN_TREE_MAX_MODEL_STEPS`).

    `consume(run_id)` ghi thêm một lượt model cho cây chứa run (tính theo run gốc) và trả False khi
    cây đã dùng hết `limit`; khi đó lượt model không được gọi. Adapter bền (PostgreSQL) vì một cây
    chạy qua nhiều lượt worker.
    """

    limit: int

    def consume(self, run_id: str) -> bool: ...
