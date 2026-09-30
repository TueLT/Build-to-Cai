"""Đọc các lần chạy code trong sandbox của một run (Spec 024 §4: trace hiển thị code + output theo run).

Quyền đọc theo run như `GET /runs/{id}` (`PlatformServices.get_run` → `authorize`). Code/output suy ra từ file của
run nên viewer còn phải có `source.read` trên nguồn `sandbox:<call_id>` (tool `code_sandbox`) và trên nguồn tạo ra
từng file đầu vào; thiếu quyền thì nội dung bị ẩn (`withheld`), giữ metadata lần chạy. Source viewer
(`GET /sources/sandbox:<call_id>`) dựng lại evidence từ cùng bản ghi (`sandbox_evidence`).
"""

from typing import Any

from governance.auth.actions import Action, ResourceType
from harness.runtime.sandbox import SandboxExecution
from harness.runtime.sandbox.runtime import sandbox_evidence
from persistence.sandbox import execution_by_call, executions_for_run
from task_services.platform import Conflict, Denied, NotFound


def _execution(row: dict[str, Any]) -> SandboxExecution:
    return SandboxExecution(call_id=row["call_id"], container_id=row["container_id"], code=row["code"],
                            outputs=tuple(row["outputs"] or ()), status=row["status"])


def _inputs(row: dict[str, Any]) -> list[str]:
    return [item["origin_source_id"] for item in row["files"] or [] if item.get("origin_source_id")]


class SandboxServices:
    def __init__(self, services: Any) -> None:
        self._services = services

    def _readable(self, context, row: dict[str, Any]) -> bool:
        try:
            self._services.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, f"sandbox:{row['call_id']}")
            for source_id in sorted(set(_inputs(row))):
                self._services.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
        except Denied:
            return False
        return True

    def list_for_run(self, verified_user_id: str, run_id: str) -> dict[str, Any]:
        self._services.get_run(verified_user_id, run_id=run_id)  # authorize theo quyền đọc run
        context = self._services.viewer(verified_user_id)
        with self._services.engine.connect() as conn:
            rows = executions_for_run(conn, context.org_id, run_id)
        items = []
        for row in rows:
            visible = self._readable(context, row)
            items.append({
                "call_id": row["call_id"], "source_id": f"sandbox:{row['call_id']}", "agent_ref": row["agent_id"],
                "status": row["status"], "code": row["code"] if visible else None,
                "outputs": [item for item in row["outputs"] or [] if item.get("type") == "logs"] if visible else [],
                "files": [{"file_id": item["file_id"], "name": item["name"], "digest": item["digest"]}
                          for item in row["files"] or []],
                "produced_files": [{"file_id": item["file_id"], "name": item["name"], "digest": item["digest"]}
                                   for item in row["produced_files"] or []],
                "duration_ms": row["duration_ms"], "created_at": row["created_at"], "withheld": not visible,
            })
        return {"run_id": run_id, "items": items}

    def source(self, context, call_id: str, expected_hash: str) -> dict[str, Any]:
        """Nội dung nguồn `sandbox:<call_id>` (caller đã authorize `source.read` trên chính nguồn này)."""
        with self._services.engine.connect() as conn:
            row = execution_by_call(conn, context.org_id, call_id)
        if row is None:
            raise NotFound("Không tìm thấy lần chạy code cho citation này.")
        for source_id in sorted(set(_inputs(row))):
            self._services.authorize(context, Action.SOURCE_READ, ResourceType.SOURCE, source_id)
        evidence, _ = sandbox_evidence(_execution(row), _inputs(row))
        if evidence.source_ref.content_hash != expected_hash:
            raise Conflict("Nguồn đã đổi phiên bản; không trình bày dữ liệu mới như citation cũ.")
        return {"source_ref": evidence.source_ref.model_dump(mode="json"), "kind": "tool",
                "title": "code_sandbox", "body": evidence.excerpt, "rows": [],
                "passage_locator": evidence.passage_locator}
