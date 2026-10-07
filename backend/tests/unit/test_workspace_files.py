"""Built-in `workspace_files` (Spec 031 §1): list/read/write file của cây run trên `SandboxStore`.

Store giả theo protocol `SandboxStore` (PostgreSQL thật là test integration); trọng tâm: ranh giới file run được phép
thấy, `source.read` từng file, trần byte/số file khi write (RunFileRejected → lỗi có cấu trúc), không nhận đường dẫn.
"""

import hashlib

import pytest
from pydantic import ValidationError

from harness.runtime.sandbox import RunFile
from harness.runtime.types import SandboxQuery, ToolRequestOutcome, WorkspaceQuery
from harness.runtime.workspace import WORKSPACE_TOOL_ID, WorkspaceFilesTool


def run_file(name: str, content: bytes, *, file_id: str = "rf_1", source: str = "file:x",
             origin: str = "tool_call") -> RunFile:
    return RunFile(file_id=file_id, run_id="run_child", name=name, mime_type="text/plain", size_bytes=len(content),
                   digest=hashlib.sha256(content).hexdigest(), origin_source_id=source, origin=origin)


class FakeStore:
    def __init__(self, files, *, content=b"") -> None:
        self._files = list(files)
        self._content = content or "nội dung file của run".encode()
        self.stored: list[dict] = []

    def visible_files(self, run_id):
        return list(self._files)

    def file_content(self, file_id):
        return self._content

    def root_run_id(self, run_id):
        return "run_root"

    def store_tool_result(self, *, run_id, agent_id, tool_id, call_id, source_id, content, args=None, meta=None,
                          name=None):
        self.stored.append({"name": name, "content": content, "tool_id": tool_id})
        return run_file(name or "file", content, file_id="rf_new", source=source_id)

    def active_container(self, run_id):
        return None

    def save_container(self, **kwargs):
        pass

    def known_produced(self, run_id):
        return set()

    def produced_budget(self, run_id):
        return 10

    def save_produced(self, **kwargs):
        raise AssertionError("workspace tool không harvest")

    def record_execution(self, **kwargs):
        raise AssertionError("workspace tool không ghi execution")


class RejectedStore(FakeStore):
    def store_tool_result(self, **kwargs):
        class Rejected(Exception):
            code = "not_allowed"
            message = "run này đã tạo 20 file, tối đa 20"

        raise Rejected()


def make_tool(files, *, permits=lambda scope, source: True, store=None) -> WorkspaceFilesTool:
    return WorkspaceFilesTool(store or FakeStore(files), permits=permits, max_chars=1000)


# --- Query validator: chặn đường dẫn, khớp op với field ---


@pytest.mark.parametrize("payload", [
    {"op": "read", "name": "../etc/passwd"},
    {"op": "read", "name": "a/b.txt"},
    {"op": "read", "name": "a\\b.txt"},
    {"op": "write", "name": "..", "content": "x"},
    {"op": "read"},
    {"op": "read", "name": "a.txt", "file_id": "rf_1"},
    {"op": "write", "name": "a.txt"},
    {"op": "list", "name": "a.txt"},
    {"op": "read", "name": "a.txt", "content": "x"},
])
def test_query_rejects_paths_and_mismatched_fields(payload):
    with pytest.raises(ValidationError):
        WorkspaceQuery.model_validate(payload)


def test_query_valid_shapes():
    assert WorkspaceQuery.model_validate({"op": "list"}).op == "list"
    assert WorkspaceQuery.model_validate({"op": "read", "name": "a.txt"}).name == "a.txt"
    assert WorkspaceQuery.model_validate({"op": "write", "name": "a.txt", "content": "x"}).op == "write"


def test_tool_request_outcome_keeps_workspace_query():
    outcome = ToolRequestOutcome.model_validate({"outcome_kind": "tool_request", "tool": "workspace_files",
                                                 "workspace_query": {"op": "list"}})
    assert outcome.workspace_query.op == "list"
    with pytest.raises(ValidationError):
        ToolRequestOutcome.model_validate({"outcome_kind": "tool_request", "tool": "workspace_files",
                                           "sandbox_query": SandboxQuery(code="print(1)")})


# --- list / read / write ---


def test_list_shows_only_permitted_files():
    ok = run_file("số-liệu.csv", b"a\n1\n", file_id="rf_ok", source="file:ok")
    secret = run_file("secret.csv", b"s\n", file_id="rf_no", source="file:no")
    tool = make_tool([ok, secret], permits=lambda scope, source: source == "file:ok")
    result = tool.run(WorkspaceQuery(op="list"), run_id="run_child", agent_id="a", scope_ref="scope", call_id="c1")
    assert result.status == "ok"
    assert "số-liệu.csv" in result.evidence[0].excerpt
    assert "secret.csv" not in result.evidence[0].excerpt


def test_read_by_name_uses_ascii_folding_and_chunks():
    file = run_file("báo cáo.txt", b"x" * 1500, file_id="rf_1")
    store = FakeStore([file], content=b"x" * 1500)
    tool = make_tool([file], store=store)
    result = tool.run(WorkspaceQuery(op="read", name="bao-cao.txt", offset=1400), run_id="r", agent_id="a",
                      scope_ref="s", call_id="c1")
    assert result.status == "ok"
    assert result.truncated is False
    assert len(result.evidence[0].excerpt) == 100
    assert result.limitations[0].startswith("báo cáo.txt (file_id rf_1): ký tự 1400")
    # Còn nội dung → limitation chỉ dẫn đọc tiếp
    result = tool.run(WorkspaceQuery(op="read", name="bao-cao.txt"), run_id="r", agent_id="a", scope_ref="s",
                      call_id="c2")
    assert result.truncated is True
    assert any("offset=1000" in item for item in result.limitations)


def test_read_missing_file_is_structured_error():
    tool = make_tool([run_file("a.txt", b"x")])
    result = tool.run(WorkspaceQuery(op="read", name="khong-co.txt"), run_id="r", agent_id="a", scope_ref="s",
                      call_id="c1")
    assert result.status == "error"
    assert result.error.code == "not_allowed"


def test_read_denied_when_source_read_lost():
    file = run_file("a.txt", b"x", source="file:gone")
    tool = make_tool([file], permits=lambda scope, source: source != "file:gone")
    result = tool.run(WorkspaceQuery(op="read", name="a.txt"), run_id="r", agent_id="a", scope_ref="s", call_id="c1")
    assert result.status == "error"  # file không vào danh sách được phép → not_allowed (không lộ tên)


def test_write_stores_new_run_file_with_model_name():
    store = FakeStore([], content=b"")
    tool = make_tool([], store=store)
    result = tool.run(WorkspaceQuery(op="write", name="tổng hợp.csv", content="a,b\n1,2\n"), run_id="r", agent_id="a",
                      scope_ref="s", call_id="c1")
    assert result.status == "ok"
    assert store.stored[0]["name"] == "tong-hop.csv"  # fold ASCII trước khi lưu (workspace là ảnh phẳng ASCII)
    assert store.stored[0]["tool_id"] == WORKSPACE_TOOL_ID
    assert "rf_new" in result.limitations[0]


def test_write_budget_rejection_is_structured():
    tool = make_tool([], store=RejectedStore([]))
    result = tool.run(WorkspaceQuery(op="write", name="a.txt", content="x"), run_id="r", agent_id="a", scope_ref="s",
                      call_id="c1")
    assert result.status == "error"
    assert result.error.code == "not_allowed"
    assert "20 file" in result.error.message
