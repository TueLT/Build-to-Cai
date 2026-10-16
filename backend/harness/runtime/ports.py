"""Port inject vào graph; adapter thật (OpenAI, source registry, Task Services) nằm ngoài harness."""

from collections.abc import Sequence
from contextlib import AbstractContextManager
from datetime import datetime
from typing import Any, Protocol

from harness.runtime.budget import TreeLimits, TreeUsage
from harness.runtime.artifact_data import ArtifactDataContext
from harness.runtime.types import (
    ConversationFilesQuery,
    EffectReceipt,
    EffectRequest,
    FileQuery,
    KnowledgeQuery,
    KnowledgeResult,
    MeetingQuery,
    MemoryCommand,
    MetricQuery,
    MetricsResult,
    ModelContext,
    Outcome,
    TemplateChangeQuery,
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

    `outlines` (Spec 053): thẻ mục lục corpus `outline` đã nạp đầu run; graph chỉ truyền khi query có `section_refs`
    (port không đọc section thì không cần nhận tham số này).
    """

    def retrieve_evidence(self, query: KnowledgeQuery, *, scope_ref: str,
                          approved_corpora: frozenset[str] = frozenset(),
                          outlines: Sequence[KnowledgeResult] = ()) -> KnowledgeResult: ...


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

    Tính cùng tập corpus đích với `knowledge_search`/`knowledge_read` (corpus_refs tường minh, hoặc mọi corpus
    được bind và được phép khi để trống) nhưng không truy xuất gì.
    """

    def approval_targets(self, query: KnowledgeQuery, *, scope_ref: str) -> list[str]: ...


class ContextKnowledgePort(Protocol):
    """Nạp corpus `full_context` và thẻ mục lục corpus `outline` (Spec 053) được bind và được phép vào context đầu run
    (ADR 010 §1).

    Trả kết quả theo từng corpus (evidence tách theo section; thẻ outline chỉ có mục lục); corpus không được phép bị bỏ
    qua.
    """

    def load(self, agent_id: str, scope_ref: str) -> list[KnowledgeResult]: ...


class EffectPort(Protocol):
    """Áp dụng effect đã duyệt (task + notification cho người nhận); idempotent theo effect_key.

    Cùng effect_key phải trả lại receipt đã commit, không tạo task/notification
    thứ hai. Ba gate binding/caller/recipient (Spec 003 §5, Spec 009 §5) thuộc adapter.
    """

    def apply(self, request: EffectRequest) -> EffectReceipt: ...


class FileReadPort(Protocol):
    """Phần đọc file đính kèm của built-in `files_read` (Spec 026; thay `read_file`, Spec 063): đoạn văn bản của file
    được đưa cho run. File không được đưa/đã xóa/không phải văn bản → kết quả `status=error`; requester mất quyền đọc
    hội thoại → `status=denied` (run chờ quyền). `serves`: file là file văn bản được đưa cho run (đọc qua port này)."""

    def serves(self, run_id: str, file_id: str) -> bool: ...

    def read_file(self, query: FileQuery, *, run_id: str, scope_ref: str, call_id: str) -> ToolCallResult: ...


class MemoryPort(Protocol):
    """Built-in `memory` (F16): một lệnh trên kho `/memories` của (org, agent). Lỗi lệnh (path sai, thiếu file,
    vượt trần) → kết quả `status=error` kèm thông điệp cho model sửa; mất quyền → `status=denied` (run chờ quyền)."""

    def run(self, command: MemoryCommand, *, run_id: str, agent_id: str, scope_ref: str,
            call_id: str) -> ToolCallResult: ...


class MeetingPort(Protocol):
    """Built-in `calendar_find_free_slots` (Spec 057 §4): khung giờ trống chung với đồng nghiệp. Lỗi (người được mời không
    hợp lệ, server lịch không truy cập được…) → kết quả `status=error`/cờ trong kết quả, run không chết; mất quyền →
    `status=denied` (run chờ quyền)."""

    def find(self, query: MeetingQuery, *, run_id: str, scope_ref: str, call_id: str) -> ToolCallResult: ...


class TemplateChangePort(Protocol):
    """Built-in `template_request_change` (Spec 058 §8): tạo yêu cầu sửa Template cho admin duyệt, dưới danh tính requester
    (requester có `template.propose` ∩ agent bind tool). Không áp thay đổi. Lỗi (thiếu quyền, đối tượng không có, thay
    đổi không hợp lệ, requester tự sửa được) → `status=error` kèm thông điệp cho model báo lại requester."""

    def propose(self, query: TemplateChangeQuery, *, run_id: str, scope_ref: str, call_id: str) -> ToolCallResult: ...


class TaskJoinPort(Protocol):
    """Spec 062 §5: việc đang chạy khác của chính requester với cùng agent gốc trong hội thoại (`running_tasks`), và
    `task_join` — chuyển tin mở request của run gốc thành câu trả lời (việc đang hỏi requester) hoặc điều hướng của việc
    #n, dưới danh tính requester (`request.reply`, cùng đường với `POST /runs/{id}/replies|guidance`).

    - `running_tasks(run_id)`: mỗi việc một dòng "#n · tên việc · trạng thái"; rỗng khi run không phải run gốc của
      request hội thoại hoặc không có việc nào.
    - `problem(run_id, task_number)`: lý do không join được (đưa model sửa), None = được.
    - `join(run_id, task_number)`: `{"number", "title", "mode": "reply"|"guidance", "request_id"}`; raise khi việc đã
      kết thúc/đổi trạng thái hoặc bị từ chối quyền."""

    def running_tasks(self, run_id: str) -> list[str]: ...

    def problem(self, run_id: str, task_number: int) -> str | None: ...

    def join(self, run_id: str, task_number: int) -> dict[str, Any]: ...


class TaskContextPort(Protocol):
    """Spec 066: ngữ cảnh của việc giao — việc đã giao để tiếp nối (`continue_task`) và nhắn vào việc đang chạy
    (`task_message`). Không cấp quyền: chỉ việc của chính requester, chỉ con trực tiếp của run.

    - `handed_tasks(run_id)`: việc đã xong agent của run đã giao cho chính requester trong hội thoại (mới nhất trước, tối
      đa N), mỗi việc một dòng "assignment_id · @agent · tên việc · trạng thái · giờ"; rỗng khi không có.
    - `continue_problem(run_id, target_agent_id, assignment_id)`: lý do không tiếp nối được (đưa model sửa, không mang nội
      dung việc kia), None = được.
    - `running_children(run_id)`: việc đang chạy run này đã giao (con trực tiếp), mỗi việc một dòng như trên.
    - `message_problem(run_id, assignment_id)`: lý do không nhắn được (không phải con trực tiếp, đã xong…), None = được.
    - `send(run_id, assignment_id, text, *, key)`: ghi chỉ dẫn của agent run này cho run con (tin
      `msg:<run con>:guidance:<n>`, tác giả = agent giao việc); idempotent theo `key`; trả `{"message_id",
      "target_agent_id"}`. Raise khi việc vừa kết thúc."""

    def handed_tasks(self, run_id: str) -> list[str]: ...

    def continue_problem(self, run_id: str, target_agent_id: str, assignment_id: str) -> str | None: ...

    def running_children(self, run_id: str) -> list[str]: ...

    def message_problem(self, run_id: str, assignment_id: str) -> str | None: ...

    def send(self, run_id: str, assignment_id: str, text: str, *, key: str) -> dict[str, Any]: ...


class SandboxExecPort(Protocol):
    """Built-in `sandbox_run` backend docker (Spec 031 §2): chạy code Python trong container không mạng của cây run.

    Platform là bên chạy: file của run được phép thấy được materialize vào `/work`, code chạy với trần
    CPU/RAM/thời gian, file sinh ra thành file của run, mỗi lần chạy là một nguồn `sandbox:<call_id>` có audit trước
    khi trả kết quả. Lỗi chạy code → `status=error` (model sửa); mất quyền đọc nguồn của file → `status=denied`.
    """

    def run(self, code: str, *, run_id: str, agent_id: str, scope_ref: str, call_id: str) -> ToolCallResult: ...


class ConversationFilesPort(Protocol):
    """Built-in `files_list` / `files_read` / `files_save` (Spec 031 §1, tách theo Spec 063; `op` của query theo tool): file
    của hội thoại và file của yêu cầu.

    `list`/`read` file của yêu cầu (mỗi file còn `source.read` trên nguồn tạo ra — requester ∩ agent ∩ task, có audit)
    và file của hội thoại (membership hội thoại + câu trả lời tạo ra file đã chia sẻ, Q20); `write`/`keep` lưu file mới
    vào hội thoại kèm `sources` — nguồn trong state của run (evidence của run và cây con, nguồn history), ghi làm gốc. Lỗi → `status=error`; agent không còn quyền dùng tool → `status=denied`.
    """

    def run(self, query: "ConversationFilesQuery", *, run_id: str, agent_id: str, scope_ref: str, call_id: str,
            sources: Sequence[str] = (), artifact_data: "ArtifactDataContext | None" = None) -> ToolCallResult:
        """`artifact_data` (Spec 068 §7): chỉ `artifact_render` có `data` — kết quả tool của chính run và gate "tool đọc gọi trực
        tiếp" của gateway connector, để kiểm nguồn số liệu của thẻ trong cây run."""
        ...


class TreeBudgetPort(Protocol):
    """Ngân sách của cả cây run và sổ usage theo run (Spec 015 §2, Spec 036). Adapter bền (PostgreSQL) vì một cây
    chạy qua nhiều lượt worker; tính theo run gốc của cây chứa `run_id`.

    - `consume`: ghi thêm một lượt model nếu cây đã dùng < `limit` lượt (run gốc: trần cây; run con: trần trừ phần
      dự trữ) trong một thao tác nguyên tử, trả usage của cây sau lượt đó; None = cây từ chối (không gọi model).
    - `record_tokens`: cộng token vào + ra của một lượt model vào run và cây; `cached_input_tokens` (Spec 041) là phần
      token vào đọc từ prompt cache, lưu riêng và tính ngân sách với trọng số `limits.cached_input_weight`.
    - `segment`: một khoảng worker chạy graph của run; thời gian chạy của cây là hợp các khoảng này (không tính lúc
      chờ người hay nằm trong hàng chờ).
    - `usage`: usage hiện tại của cây (đọc).
    - `release` (Spec 051, tùy chọn): hoàn lượt vừa `consume` khi lời gọi lỗi tạm thời và run chờ provider rồi chạy lại
      lượt đó — lượt cây không tính hai lần. `record_provider_wait` (tùy chọn): số lần thử lại và thời gian chờ provider
      của run (`run_usage.model_retries`, `run_usage.provider_wait_ms`). Graph gọi qua `getattr` nên port không có hai
      hàm này vẫn dùng được.
    """

    limits: TreeLimits

    def consume(self, run_id: str, *, agent_id: str, limit: int) -> TreeUsage | None: ...

    def usage(self, run_id: str) -> TreeUsage: ...

    def record_tokens(self, run_id: str, *, agent_id: str, input_tokens: int, output_tokens: int,
                      cached_input_tokens: int = 0) -> None: ...

    def segment(self, run_id: str, *, agent_id: str) -> AbstractContextManager[None]: ...


class MemberQuestionPort(Protocol):
    """Câu hỏi `ask_member` (Spec 055 §6). `problem`: lý do model thấy được khi câu hỏi không dùng được (người được hỏi
    không còn là thành viên phòng, là requester, hoặc request đã hỏi đủ `CAI_MAX_MEMBER_QUESTIONS` người), None = hỏi
    được. Adapter kiểm thành viên theo role của phòng ở Template hiện hành + `conversation.read` của người được hỏi; lỗi
    adapter → coi như không hỏi được (fail closed). `display_name`: tên hiển thị (ở org của run) cho nhãn "Trả lời của <Người>"."""

    def problem(self, run_id: str, addressee: str) -> str | None: ...

    def display_name(self, run_id: str, principal_id: str) -> str: ...


class PlanStorePort(Protocol):
    """Kế hoạch của run lưu ngay lúc graph ghi (Spec 062, sửa đổi 12/10/2026 — F5/F6).

    - `now(run_id, step_no)`: giờ của database cho `created_at` của bản kế hoạch lượt `step_no` lập — cùng đồng hồ với
      tin/dòng vết (`now()` của PostgreSQL) và **không sớm hơn câu tiến độ của chính lượt đó** (F6, 12/10/2026): câu model
      viết kèm `plan_update` được ghi trước bản kế hoạch, nhưng đồng hồ database có thể bị chỉnh lùi giữa hai lần ghi (đo
      ở máy local: đồng hồ container chạy nhanh rồi bị kéo lùi ~1,7 s), nên giờ bản kế hoạch lấy max với giờ câu đó.
    - `applied(run_id, plan)`: lưu bản vừa áp dụng (`PlanState` dạng JSON) để thẻ kế hoạch hiện ngay, không đợi hết đoạn
      graph; idempotent (orchestrator vẫn lưu lại sau đoạn). Adapter lỗi: graph chỉ log (trừ mất lease)."""

    def now(self, run_id: str, step_no: int) -> datetime: ...

    def applied(self, run_id: str, plan: dict[str, Any]) -> None: ...


class PausePort(Protocol):
    """Cờ tạm dừng của request gốc của cây chứa `run_id` (Spec 045). Graph hỏi ở điểm an toàn (đầu lượt model, trước
    lời gọi tool); True → run dừng (`wait_reason = paused`). Adapter lỗi thì trả False (tạm dừng không phải cổng quyền)."""

    def pause_requested(self, run_id: str) -> bool: ...


class RunSteeringPort(Protocol):
    """Điều hướng và Dừng riêng một run (Spec 055 §4). Graph hỏi ở điểm an toàn (đầu lượt model; Dừng cả trước lời gọi
    tool). Adapter lỗi thì trả rỗng/False (không phải cổng quyền).

    - `guidance_since(run_id, seen)`: chỉ dẫn gửi cho riêng run có số thứ tự > `seen`, theo thứ tự; mỗi item
      `{"revision": n, "author_ref": ..., "text": ...}`; Spec 066 §3: `"from_parent": True` khi tác giả là agent giao việc
      (`task_message`), thiếu = requester.
    - `stop_requested(run_id)`: run hoặc một run tổ tiên của nó (tới run được bấm Dừng) có cờ Dừng."""

    def guidance_since(self, run_id: str, seen: int) -> list[dict]: ...

    def stop_requested(self, run_id: str) -> bool: ...
