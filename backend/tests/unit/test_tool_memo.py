"""Spec 052: tái dùng kết quả tool đọc trong một request (gate), export tự mô tả trong prompt, file của con.

Gate thật (`McpToolGateway`) trên Template `_sample_sandbox` đổi binding sang `directory:servicedesk`; lời gọi server được
thay bằng hàm đếm (không mạng); kho memo/file trong bộ nhớ. Dữ liệu tổng hợp.
"""

import hashlib
import json
from pathlib import Path

import pytest
from mcp.types import CallToolResult, TextContent

import integrations.mcp_gateway as gateway_module
from harness.runtime.context_window import condense_child
from harness.runtime.native_protocol import native_rules, native_sandbox_block
from harness.runtime.openai_model import OpenAIModelPort
from harness.runtime.sandbox import RunFile, describe_table, file_lines, short_meta
from harness.runtime.source_handles import REPORT_GUIDE
from harness.runtime.transcript import begin_turn
from harness.runtime.types import (
    ChildFileRef, ChildResult, Evidence, ModelContext, SourceRef, ToolCallOutcome, ToolCallResult,
)
from integrations.mcp_gateway import COVERING_NOTE, REUSED_NOTE, McpToolGateway, covers
from persistence.tool_memos import Memo
from template.errors import TemplateError
from tests.template_fixtures import load_template_dir
from tests.mcp_support import use_directory
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
SANDBOX_TEMPLATE = FIXTURE_TEMPLATES / "_sample_sandbox"
ANALYST = "ticket-analyst"
VERSION = "2026-09-29T06:10:00+07:00|abc"


@pytest.fixture
def template(monkeypatch, tmp_path, mcp_fixture_server):
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url},
                  servicedesk={"risk_tier": "R", "reuse_tools": ["export_tickets", "lookup_ticket"]})
    base = load_template_dir(SANDBOX_TEMPLATE)
    tools = [tool.model_copy(update={"params": {**tool.params, "server_ref": "directory:servicedesk"}})
             if tool.connector == "mcp" else tool for tool in base.tools]
    return base.model_copy(update={"tools": tools})


class Memos:
    """Kho memo trong bộ nhớ: phạm vi = run gốc của `roots` (một request). `candidates` (R-03) lấy cột/meta từ `files`."""

    def __init__(self, roots: dict[str, str], files=None) -> None:
        self.roots = roots
        self.files = files
        self.rows: dict[tuple[str, str], Memo] = {}
        self.tools: dict[tuple[str, str], str] = {}

    def lookup(self, run_id, memo_key):
        return self.rows.get((self.roots[run_id], memo_key))

    def store(self, run_id, memo_key, *, tool_id, call_id, data_version, result, file_id):
        self.rows.setdefault((self.roots[run_id], memo_key), Memo(call_id, data_version, result, file_id))
        self.tools.setdefault((self.roots[run_id], memo_key), tool_id)

    def candidates(self, run_id, tool_id):
        out = []
        for (root, key), memo in self.rows.items():
            if root != self.roots[run_id] or self.tools[(root, key)] != tool_id or memo.file_id is None:
                continue
            stored = self.files.stored[int(memo.file_id.removeprefix("rf_")) - 1]
            out.append(Memo(memo.call_id, memo.data_version, memo.result, memo.file_id, memo_key=key,
                            columns=describe_table(stored["content"])[3], meta=stored.get("meta")))
        return out


class Files:
    max_file_bytes = 100_000

    def __init__(self) -> None:
        self.stored: list[dict] = []
        self.reused: list[tuple[str, str]] = []

    def store_tool_result(self, **values):
        self.stored.append(values)
        mime, _, rows, columns = describe_table(values["content"])
        return RunFile(file_id=f"rf_{len(self.stored)}", run_id=values["run_id"], name="ticket-export-x.csv",
                       mime_type=mime, size_bytes=len(values["content"]),
                       digest=hashlib.sha256(values["content"]).hexdigest(), origin_source_id=values["source_id"],
                       row_count=rows, columns=columns, tool_id=values["tool_id"], args=values.get("args"),
                       meta=values.get("meta"))

    def reuse_file(self, *, run_id, agent_id, file_id):
        self.reused.append((run_id, file_id))
        return RunFile(file_id=file_id, run_id="run-1", name="ticket-export-x.csv", mime_type="text/csv",
                       size_bytes=1, digest="d", origin_source_id="s")


class Server:
    """Thay `call_tool` của gate: đếm lời gọi, trả CSV + structuredContent + `_meta.data_version` (nếu có)."""

    def __init__(self, version: str | None = VERSION, error: bool = False, text: str = "a,b\n1,2\n",
                 structured: dict | None = None) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.version = version
        self.error = error
        self.text = text
        self.structured = structured or {"as_of": "2026-09-29T06:00:00+07:00", "rows": 1}

    def __call__(self, target, settings, remote_tool, args, **kwargs):
        self.calls.append((remote_tool, dict(args)))
        meta = {"data_version": self.version} if self.version else None
        return CallToolResult(content=[TextContent(type="text", text=self.text)], isError=self.error,
                              structuredContent=self.structured, _meta=meta)


def gate(template, monkeypatch, *, roots=None, permits=True, server=None):
    server = server or Server()
    monkeypatch.setattr(gateway_module, "call_tool", server)
    audits, files = [], Files()
    memos = Memos(roots or {"run-1": "root-1", "run-2": "root-1", "run-3": "root-2"}, files)
    gw = McpToolGateway(template, permits=lambda *args: permits, audit=audits.append, files=files, memos=memos,
                        environment="test")
    return gw, server, audits, files, memos


def export(gw, run_id="run-1", args=None, tool_id="ticket_export"):
    return gw.call_tool(ToolCallOutcome(tool_id=tool_id, args=args or {}), run_id=run_id, agent_id=ANALYST,
                        scope_ref="s", verify_manifest=False)


def test_same_read_in_same_request_is_reused_without_calling_server(template, monkeypatch):
    gw, server, audits, files, _ = gate(template, monkeypatch)
    first = export(gw)
    again = export(gw, run_id="run-2")  # run con anh em được giao lại, cùng request
    assert len(server.calls) == 1 and first.status == again.status == "ok"
    assert again.evidence[0].source_ref == first.evidence[0].source_ref  # cùng source_id, content_hash
    assert again.call_id == first.call_id and again.reused_from_call == first.call_id
    assert REUSED_NOTE in again.limitations and first.reused_from_call is None
    assert files.reused == [("run-2", "rf_1")]  # file gốc thấy được ở run mới
    assert files.stored[0]["args"] == {} and files.stored[0]["meta"]["as_of"] == "2026-09-29T06:00:00+07:00"
    assert [(item.result, item.call_id) for item in audits] == [("ok", first.call_id), ("ok_reused", first.call_id)]
    # Kết quả `result: context` cũng tái dùng được.
    lookup = export(gw, args={"ticket_id": "TCK-1001"}, tool_id="ticket_lookup")
    assert export(gw, run_id="run-2", args={"ticket_id": "TCK-1001"}, tool_id="ticket_lookup").call_id == lookup.call_id
    assert len(server.calls) == 2


def test_different_key_other_request_or_no_data_version_calls_server(template, monkeypatch):
    gw, server, _, _, _ = gate(template, monkeypatch)
    export(gw, args={"ticket_id": "TCK-1001"}, tool_id="ticket_lookup")
    export(gw, args={"ticket_id": "TCK-1002"}, tool_id="ticket_lookup")  # khác args
    export(gw, run_id="run-3", args={"ticket_id": "TCK-1001"}, tool_id="ticket_lookup")  # request khác
    assert len(server.calls) == 3
    unversioned, plain, *_ = gate(template, monkeypatch, server=Server(version=None))
    export(unversioned)
    export(unversioned, run_id="run-2")
    assert len(plain.calls) == 2  # connector không khai data_version → không tái dùng
    failing, errors, *_ = gate(template, monkeypatch, server=Server(error=True))
    export(failing)
    export(failing)
    assert len(errors.calls) == 2  # kết quả gốc lỗi → không lưu


def test_reuse_needs_directory_switch_and_pinned_read_only_idempotent_annotations(template, monkeypatch, tmp_path,
                                                                                    mcp_fixture_server):
    manifests = [item.model_copy(update={"annotations": {**item.annotations, "idempotentHint": False}})
                 for item in template.tool_manifests]
    no_idempotent = template.model_copy(update={"tool_manifests": manifests})
    gw, server, *_ = gate(no_idempotent, monkeypatch)
    export(gw)
    export(gw)
    assert len(server.calls) == 2
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url}, servicedesk={"risk_tier": "R"})
    gw, server, *_ = gate(template, monkeypatch)
    export(gw)
    export(gw)
    assert len(server.calls) == 2  # tool không bật trong mục danh mục


def test_denied_agent_never_receives_a_memo(template, monkeypatch):
    gw, server, audits, _, memos = gate(template, monkeypatch)
    export(gw)
    denied, _, denied_audits, _, _ = gate(template, monkeypatch, permits=False)
    denied._memos = memos  # memo có sẵn kết quả
    result = export(denied, run_id="run-2")
    assert result.status == "denied" and result.evidence == []
    assert [(item.decision, item.result) for item in denied_audits] == [("deny", "denied")]


def test_directory_switch_is_per_tool_and_validated():
    from integrations.mcp_directory import DirectoryEntry

    base = {"connector_id": "fleet-db", "name": "x", "url": "http://127.0.0.1:1/mcp"}
    assert DirectoryEntry(**base).reuse_tools == ()
    assert DirectoryEntry(**base, reuse_tools=["fleet_export_kpi"]).reuse_tools == ("fleet_export_kpi",)
    with pytest.raises(ValueError):
        DirectoryEntry(**base, reuse_tools=["không hợp lệ"])


# --- R-03: export hẹp hơn dùng lại file đã export trong request (file phủ lời gọi) ---

COVER = {"columns": "columns", "filters": "filters", "limit": "limit"}
SCHEMA = {"type": "object", "required": ["view"], "properties": {
    "view": {"type": "string"}, "time_to": {"type": "string", "default": ""},
    "filters": {"type": "string", "default": ""}, "columns": {"type": "string", "default": ""},
    "limit": {"type": "integer", "default": 0}}}
# Hình dạng S11 (03/10, dữ liệu tổng hợp): trạng thái xe tại mốc của 4 điểm, mọi cột.
BASE = {"view": "vehicle_status_asof", "time_to": "2026-10-13 06:10",
        "filters": json.dumps({"diem_id": ["D05", "D06", "D07", "D08"]}), "limit": 200000}
FILE_COLUMNS = ("vehicle_id", "trang_thai", "diem_id", "ts", "as_of")


def test_covers_narrower_call_only_with_same_other_args_and_untruncated_file():
    def check(wanted, original=BASE, columns=FILE_COLUMNS, meta=None):
        return covers(original, wanted, COVER, schema=SCHEMA, columns=columns,
                      meta={"truncated": False} if meta is None else meta)

    assert check(BASE)
    # Hẹp hơn: ít điểm hơn, lọc thêm cột có trong file, ít cột hơn, limit khác, arg thiếu = mặc định của schema.
    assert check({**BASE, "filters": json.dumps({"diem_id": "D06"}), "columns": "vehicle_id,trang_thai", "limit": 1000})
    assert check({**BASE, "filters": {"diem_id": ["D05"], "trang_thai": "san_sang"}, "columns": ""})
    assert check({key: value for key, value in BASE.items() if key != "limit"})
    # Không phủ: khác mốc/view, rộng hơn (bỏ lọc, thêm điểm), cột không có trong file, lọc cột không có trong file.
    assert not check({**BASE, "time_to": "2026-10-12 06:10"})
    assert not check({**BASE, "view": "vehicle_status_log"})
    assert not check({**BASE, "filters": "{}"})
    assert not check({**BASE, "filters": json.dumps({"diem_id": ["D05", "D09"]})})
    assert not check({**BASE, "columns": "vehicle_id,soc_pct"})
    assert not check({**BASE, "filters": json.dumps({"diem_id": "D05", "xuong_id": "X1"})})
    # File gốc chỉ chọn vài cột thì không phủ lời gọi lấy mọi cột.
    assert not check(BASE, original={**BASE, "columns": "vehicle_id,diem_id"}, columns=("vehicle_id", "diem_id", "as_of"))
    # File gốc bị cắt hoặc connector không khai `truncated` → không phủ; lọc không đọc được → không phủ.
    assert not check({**BASE, "limit": 10}, meta={"truncated": True})
    assert not check(BASE, meta={"rows": 1})
    assert not check({**BASE, "filters": "{không phải json"})
    assert not covers(BASE, BASE, {}, schema=SCHEMA, columns=FILE_COLUMNS, meta={"truncated": False})


@pytest.fixture
def cover_template(monkeypatch, tmp_path, mcp_fixture_server):
    """`ticket_export` với inputSchema có view/khung/lọc/cột/limit; mục danh mục khai `reuse_cover_args`."""
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url},
                  servicedesk={"risk_tier": "R", "reuse_tools": ["export_tickets"], "reuse_cover_args": COVER})
    base = load_template_dir(SANDBOX_TEMPLATE)
    tools = [tool.model_copy(update={"params": {**tool.params, "server_ref": "directory:servicedesk"}})
             if tool.connector == "mcp" else tool for tool in base.tools]
    manifests = [item.model_copy(update={"input_schema": SCHEMA}) if item.tool_id == "ticket_export" else item
                 for item in base.tool_manifests]
    return base.model_copy(update={"tools": tools, "tool_manifests": manifests})


def covering_server():
    return Server(text="vehicle_id,trang_thai,diem_id,ts,as_of\nX1,san_sang,D05,t,a\nX2,sua_chua,D06,t,a\n",
                  structured={"as_of": "2026-10-13T06:10:00+07:00", "rows": 2, "truncated": False})


def test_confirmation_round_narrower_export_reuses_covering_file(cover_template, monkeypatch):
    gw, server, audits, files, _ = gate(cover_template, monkeypatch, server=covering_server())
    first = export(gw, args=BASE)
    # Vòng xác nhận (run con khác, cùng request): lọc một điểm, ít cột, limit khác → file gốc, không gọi server.
    narrow = export(gw, run_id="run-2", args={**BASE, "filters": json.dumps({"diem_id": ["D06"]}),
                                              "columns": "vehicle_id,trang_thai", "limit": 1000})
    assert len(server.calls) == 1 and len(files.stored) == 1
    assert narrow.status == "ok" and narrow.call_id == first.call_id and narrow.reused_from_call == first.call_id
    assert narrow.evidence[0].source_ref == first.evidence[0].source_ref and narrow.args == first.args
    assert COVERING_NOTE in narrow.limitations and REUSED_NOTE not in narrow.limitations
    assert files.reused == [("run-2", "rf_1")]
    assert [(item.result, item.call_id) for item in audits] == [("ok", first.call_id), ("ok_reused", first.call_id)]
    # Rộng hơn (mọi điểm), khác mốc hay khác request → gọi server thật.
    export(gw, run_id="run-2", args={**BASE, "filters": ""})
    export(gw, run_id="run-2", args={**BASE, "time_to": "2026-10-12 06:10"})
    export(gw, run_id="run-3", args={**BASE, "filters": json.dumps({"diem_id": ["D06"]})})
    assert len(server.calls) == 4


def test_covering_needs_directory_cover_args_and_untruncated_original(cover_template, monkeypatch, tmp_path,
                                                                      mcp_fixture_server):
    truncated = covering_server()
    truncated.structured = {**truncated.structured, "truncated": True}
    gw, server, *_ = gate(cover_template, monkeypatch, server=truncated)
    export(gw, args=BASE)
    export(gw, run_id="run-2", args={**BASE, "limit": 1000})
    assert len(server.calls) == 2  # file gốc bị cắt: không biết có đủ dòng
    use_directory(monkeypatch, tmp_path, {"servicedesk": mcp_fixture_server.url},
                  servicedesk={"risk_tier": "R", "reuse_tools": ["export_tickets"]})
    gw, server, *_ = gate(cover_template, monkeypatch, server=covering_server())
    export(gw, args=BASE)
    export(gw, run_id="run-2", args={**BASE, "limit": 1000})
    export(gw, run_id="run-2", args=BASE)
    assert len(server.calls) == 2  # không khai reuse_cover_args: chỉ lời gọi trùng hệt được tái dùng


def test_directory_cover_args_are_validated():
    from integrations.mcp_directory import DirectoryEntry

    base = {"connector_id": "fleet-db", "name": "x", "url": "http://127.0.0.1:1/mcp"}
    assert DirectoryEntry(**base).reuse_cover_args == {}
    assert DirectoryEntry(**base, reuse_cover_args=COVER).reuse_cover_args == COVER
    with pytest.raises(ValueError):
        DirectoryEntry(**base, reuse_cover_args={"filters": "range"})


def test_template_cannot_declare_reuse(tmp_path):
    import shutil

    target = tmp_path / "tpl"
    shutil.copytree(SANDBOX_TEMPLATE, target)
    tools = target / "tools.yaml"
    tools.write_text(tools.read_text(encoding="utf-8").replace("    result: file\n", "    result: file\n    reuse: true\n"),
                     encoding="utf-8")
    with pytest.raises(TemplateError):
        load_template_dir(target)


# --- Export tự mô tả trong prompt, file của con, hướng dẫn report ---


def test_file_list_shows_call_args_and_meta_and_hides_sidecars():
    files = [RunFile(file_id="rf_1", run_id="r", name="export-tinh-trang-xe-1a2b3c4d.csv", mime_type="text/csv",
                     size_bytes=10, digest="d", origin_source_id="mcp:x:1", row_count=100, columns=("vehicle_id", "as_of"),
                     tool_id="fleet_export_vehicles", args={"view": "vehicle_status_asof", "time_to": "2026-09-28 06:00"},
                     meta={"as_of": "2026-09-28T06:00:00+07:00", "rows": 100, "dataset": {"digest": "a" * 64},
                           "limitations": ["x"]}),
             RunFile(file_id="rf_2", run_id="r", name="export-tinh-trang-xe-1a2b3c4d.csv.meta.json",
                     mime_type="application/json", size_bytes=10, digest="d", origin_source_id="mcp:x:1",
                     origin="meta")]
    (line,) = file_lines(files)
    assert "lời gọi: fleet_export_vehicles(time_to=2026-09-28 06:00, view=vehicle_status_asof)" in line
    assert "meta: as_of=2026-09-28T06:00:00+07:00, rows=100" in line and "a" * 64 not in line
    block = native_sandbox_block(type("Turn", (), {"files": files})(), True)
    assert ".meta.json" in block and "KHÔNG theo thứ tự glob" in block
    assert "kể cả file được giao qua input_refs" in block and "chỉ export khi thiếu dữ liệu" in block
    assert short_meta({"time_filter": {"from": "a", "to": "b"}, "x": None, "y": [1]}) == {
        "time_filter.from": "a", "time_filter.to": "b"}


def _ref(source_id):
    return SourceRef(source_id=source_id, connection_ref="c", provider="mcp", locator="l", source_version="manifest:1",
                     content_hash="h", citation_ref=source_id, synthetic=False, access_ref="a")


def test_child_files_replace_uncited_stubs_and_are_citable_by_handle():
    source = "mcp:fleet_export_vehicles:c1"
    child = ChildResult(
        assignment_id="as-1", delegation_key="k", child_run_id="rc", agent_id="a02", status="succeeded",
        summary="FIXTURE", citations=[],
        tool_results=[ToolCallResult(tool_id="fleet_export_vehicles", call_id="c1", status="ok",
                                     args={"view": "vehicle_status_asof", "time_to": "2026-09-28 06:00"},
                                     evidence=[Evidence(evidence_id="c1:0", source_ref=_ref(source), passage_locator="p",
                                                        excerpt="tóm tắt file", retrieved_at="2026-09-29T00:00:00Z")])],
        files=[ChildFileRef(file_id="rf_1", name="export.csv", tool_id="fleet_export_vehicles",
                            args={"view": "vehicle_status_asof", "time_to": "2026-09-28 06:00"},
                            meta={"as_of": "2026-09-28T06:00:00+07:00"}, row_count=100, source_id=source)])
    view = condense_child(child, 500)
    assert view.tool_results == [] and view.files == child.files  # stub không còn, file giữ
    context = ModelContext(run_id="r", agent_id="a01", phase="synthesize", objective="o", scope_ref="s",
                           child_results={"as-1": view})
    transcript = begin_turn(context, protocol="native", model="m", step="s")
    item = next(json.loads(entry["i"]["content"][0]["text"]) for entry in transcript["entries"]
                if "child_results" in entry["i"].get("content", [{}])[0].get("text", ""))
    assert "artifacts" not in item["child_results"]["as-1"]
    child_file = item["child_results"]["as-1"]["files"][0]
    assert child_file["source"] == "S1" and child_file["args"]["time_to"] == "2026-09-28 06:00"
    assert item["child_results"]["as-1"]["uncited_sources"] == ["S1"]
    assert item["sources"] == ["S1: fleet_export_vehicles(time_to=2026-09-28 06:00, view=vehicle_status_asof)"]


def test_child_result_saved_before_the_rename_still_loads_its_files():
    # Spec 084: kết quả con đã lưu trước khi đổi tên mang key `artifacts`; đọc ra `files`, ghi lại chỉ có `files`.
    saved = {"assignment_id": "as-1", "delegation_key": "k", "child_run_id": "rc", "agent_id": "a02",
             "status": "succeeded", "summary": "FIXTURE", "citations": [],
             "artifacts": [{"file_id": "rf_1", "name": "export.csv", "source_id": "mcp:x:1"}]}
    child = ChildResult.model_validate(saved)
    assert [item.file_id for item in child.files] == ["rf_1"]
    dumped = child.model_dump(mode="json")
    assert "artifacts" not in dumped and dumped["files"][0]["file_id"] == "rf_1"


def test_instructions_carry_soft_report_guideline_without_truncation():
    context = ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s")
    assert REPORT_GUIDE in native_rules(context) and "1.000–2.000 token" in REPORT_GUIDE
    registry = type("R", (), {"get": lambda self, agent_id: type("C", (), {
        "instructions": "FIXTURE", "role": "r", "model_ref": "m", "tool_ids": (), "skill_ids": [],
        "delegate_agent_ids": []})()})()
    port = OpenAIModelPort(None, registry, max_output_tokens=10, request_timeout_seconds=1)
    assert REPORT_GUIDE in port._instructions("FIXTURE", context)


def test_parent_is_told_to_pass_child_files_on_confirmation_rounds():
    from harness.runtime.types import DelegateOption

    context = ModelContext(run_id="r", agent_id="a01", phase="act", objective="o", scope_ref="s",
                           delegates=[DelegateOption(agent_id="a02", display_name="A02", description="FIXTURE")])
    hint = "truyền file_id (rf_…) của các file đó"
    assert hint in native_rules(context)
    assert hint not in native_rules(ModelContext(run_id="r", agent_id="a", phase="act", objective="o", scope_ref="s"))
    registry = type("R", (), {"get": lambda self, agent_id: type("C", (), {
        "instructions": "FIXTURE", "role": "r", "model_ref": "m", "tool_ids": (), "skill_ids": [],
        "delegate_agent_ids": ["a02"]})()})()
    port = OpenAIModelPort(None, registry, max_output_tokens=10, request_timeout_seconds=1)
    assert hint in port._instructions("FIXTURE", context)
