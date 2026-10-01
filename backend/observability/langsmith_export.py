"""Exporter LangSmith (Spec 038): span cAI → run LangSmith qua `Client.batch_ingest_runs`.

- Client tạo tường minh từ `TracingSettings` (key, endpoint, workspace); không dùng biến tự bật tracing của
  LangChain (`LANGSMITH_TRACING` luôn bị ép `false`, xem `runtime_config.apply_tracing_policy`).
- `auto_batch_tracing=False`: hàng đợi/lô do `Tracer` quản lý (có trần, thread nền riêng); exporter chỉ gửi lô.
- Che dữ liệu bằng hook của SDK: `hide_inputs`/`hide_outputs` theo `CAI_TRACING_HIDE_INPUTS`/`_OUTPUTS`
  (https://docs.langchain.com/langsmith/mask-inputs-outputs) và `anonymizer` = `create_secret_anonymizer` (regex secret
  của SDK: Bearer, header Authorization/x-api-key, key OpenAI/LangSmith/GitHub/Google…, JWT, credential trong URL).
  Lớp che theo key và theo giá trị env secret đã chạy trước ở `Tracer` (`observability.masking`).

Đổi backend (OpenTelemetry → Langfuse tự host): viết exporter khác cùng giao diện `SpanExporter`, giữ nguyên hook.
"""

from collections.abc import Sequence
from typing import Any

from observability.tracing import Span
from runtime_config import TracingSettings

# Timeout kết nối/đọc khi gửi lô (ms): gửi chạy ở thread nền nên không chặn run, nhưng không để treo lâu.
EXPORT_TIMEOUT_MS = (5_000, 15_000)


def secret_anonymizer():
    """Anonymizer của SDK với bộ luật secret mặc định (`DEFAULT_SECRET_RULES`); header kết nối của cAI là
    `Authorization: Bearer <token>` (MCP, Google) nên luật Bearer/Authorization của SDK che được. Token đọc từ env
    còn bị che theo giá trị ở `observability.masking` trước khi tới đây."""
    from langsmith.anonymizer import create_secret_anonymizer

    return create_secret_anonymizer()


def build_client(settings: TracingSettings) -> Any:
    from langsmith import Client

    return Client(api_url=settings.endpoint, api_key=settings.api_key, workspace_id=settings.workspace_id,
                  auto_batch_tracing=False, timeout_ms=EXPORT_TIMEOUT_MS, anonymizer=secret_anonymizer(),
                  hide_inputs=settings.hide_inputs, hide_outputs=settings.hide_outputs)


def run_dict(span: Span, project: str, *, update: bool) -> dict[str, Any]:
    """Một span → dict run của LangSmith (định dạng `batch_ingest_runs`: bắt buộc `trace_id` + `dotted_order`)."""
    data: dict[str, Any] = {
        "id": str(span.id), "trace_id": str(span.trace_id), "dotted_order": span.dotted_order,
        "parent_run_id": str(span.parent_id) if span.parent_id else None, "name": span.name,
        "run_type": span.run_type, "start_time": span.start_time, "session_name": project,
        "extra": {"metadata": dict(span.metadata)}, "tags": list(span.tags),
    }
    if span.end_time is not None:
        data["end_time"] = span.end_time
    if span.inputs is not None and not update:
        data["inputs"] = span.inputs
    if span.outputs is not None:
        data["outputs"] = span.outputs
    if span.error:
        data["error"] = span.error
    return data


class LangSmithExporter:
    def __init__(self, settings: TracingSettings, client: Any | None = None) -> None:
        self._project = settings.project
        self._client = client if client is not None else build_client(settings)

    def export(self, posts: Sequence[Span], patches: Sequence[Span]) -> None:
        if not posts and not patches:
            return
        self._client.batch_ingest_runs(create=[run_dict(span, self._project, update=False) for span in posts],
                                       update=[run_dict(span, self._project, update=True) for span in patches])

    def close(self) -> None:
        cleanup = getattr(self._client, "cleanup", None)
        if callable(cleanup):
            cleanup()
