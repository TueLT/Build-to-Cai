"""Built-in `files_list` / `files_read` / `files_save` (Spec 031 §1, tách theo Spec 063; Project Lead 08/10/2026 Q9,
Q16–Q20).

Store giả theo protocol (PostgreSQL thật là test integration `test_conversation_files_store.py`); trọng tâm: ranh giới file
của yêu cầu (`source.read` từng file), file hội thoại chỉ dùng được khi được phép (membership + câu trả lời đã chia sẻ,
Q20; không khả dụng thì không có nội dung, không lấy vào run), gốc file (người/agent), lưu chỉ khi agent gọi
`files_save` (op `write`/`keep`), không nhận đường dẫn; tool_id của kết quả và quyền dùng tool theo op.
"""

import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from harness.runtime.conversation_files import (
    ConversationFilesContextModel, ConversationFilesTool, origin_tag,
)
from harness.runtime.sandbox import RunFile
from harness.runtime.types import ConversationFilesQuery, ModelContext, SandboxQuery, ToolRequestOutcome

START = datetime(2026, 10, 6, 7, 20, tzinfo=UTC)  # 14:20 giờ Việt Nam
AGENTS = {"gsm-quan-ly-doi-xe": "A01 Quản lý đội xe"}


def run_file(name: str, content: bytes, *, file_id: str = "rf_1", source: str = "mcp:export:c1",
             origin: str = "tool_call") -> RunFile:
    return RunFile(file_id=file_id, run_id="run_child", name=name, mime_type="text/plain", size_bytes=len(content),
                   digest=hashlib.sha256(content).hexdigest(), origin_source_id=source, origin=origin)


def conv_row(file_id: str, name: str, *, origin: str = "user", kind: str = "text", mime: str = "text/plain",
             created: datetime | None = None, agent_id: str | None = None, size: int = 10) -> dict:
    return {"file_id": file_id, "conversation_id": "conv_1", "uploader_ref": "user-truong-xuong",
            "uploader_name": "Trưởng xưởng", "name": name, "mime_type": mime, "kind": kind, "size_bytes": size,
            "sha256": hashlib.sha256(file_id.encode()).hexdigest(), "table_meta": None,
            "created_at": created or START - timedelta(days=1), "deleted_at": None, "origin": origin,
            "agent_id": agent_id, "source_run_id": "run_old" if origin == "agent" else None,
            "sources": ["mcp:fleet_export_vehicles:c9"] if origin == "agent" else []}


class FakeStore:
    def __init__(self, files, *, content=b"") -> None:
        self._files = list(files)
        self._content = content or "nội dung file của run".encode()

    def visible_files(self, run_id):
        return list(self._files)

    def file_content(self, file_id):
        return self._content


class FakeConversationFiles:
    def __init__(self, rows=(), *, contents=None, run_sources=("file:cf_upload",), attached=(), tree_calls=()) -> None:
        self.rows = list(rows)
        self.tree_calls = list(tree_calls)  # (agent đã gọi, kết quả tool) của run con — `artifact_render data`
        self.contents = contents or {}
        self.texts: dict[str, str] = {}  # Spec 169: chữ rút từ PDF/DOCX
        self.pulled: list[str] = []
        self.saved: list[dict] = []
        self._run_sources = list(run_sources)
        self._attached = set(attached)
        self.reject: Exception | None = None

    def conversation(self, run_id):
        return {"org_id": "org", "conversation_id": "conv_1", "root_run_id": "run_root", "initiator_id": "u",
                "started_at": START}

    def files(self, run_id):
        return sorted(self.rows, key=lambda row: row["created_at"], reverse=True)

    def offered(self, run_id):
        return list(self.pulled)

    def request_attachments(self, run_id):
        return set(self._attached)

    def tree_run_ids(self, run_id):
        return {"run_root", "run_child"}

    def content(self, file_id):
        return self.contents.get(file_id, b"")

    def text(self, file_id):
        return self.texts.get(file_id) if file_id in self.texts else self.content(file_id).decode("utf-8-sig", "replace")

    def pull(self, run_id, file_id):
        row = next((item for item in self.rows if item["file_id"] == file_id), None)
        if row is None:
            return None
        self.pulled.append(file_id)
        return RunFile(file_id=f"rf_{file_id}", run_id=run_id, name=row["name"], mime_type=row["mime_type"],
                       size_bytes=row["size_bytes"], digest=row["sha256"], origin_source_id=f"file:{file_id}",
                       origin="attachment")

    def run_sources(self, run_id):
        return list(self._run_sources)

    def tree_tool_calls(self, run_id):
        return list(self.tree_calls)

    def save(self, *, run_id, agent_id, name, content, sources):
        if self.reject is not None:
            raise self.reject
        row = conv_row(f"cf_new{len(self.saved)}", name, origin="agent", agent_id=agent_id, created=START)
        row.update(size_bytes=len(content), sources=list(sources))
        self.saved.append({"name": name, "content": content, "sources": list(sources), "agent_id": agent_id})
        self.rows.append(row)
        return row


def make_tool(files=(), *, rows=(), permits=lambda scope, source: True, readable=lambda scope, fid, conv: True,
              conv=None, content=b""):
    conv = conv or FakeConversationFiles(rows)
    tool = ConversationFilesTool(FakeStore(files, content=content), conv, permits=permits, readable=readable,
                                 max_chars=1000, agent_names=AGENTS)
    return tool, conv


def run(tool, **query):
    sources = query.pop("sources", ())
    return tool.run(ConversationFilesQuery.model_validate(query), run_id="run_child", agent_id="gsm-quan-ly-doi-xe",
                    scope_ref="scope", call_id="c1", sources=sources)


# --- Query validator ---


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
    {"op": "keep"},
    {"op": "keep", "file_id": "cf_123"},
    {"op": "keep", "file_id": "rf_1", "content": "x"},
])
def test_query_rejects_paths_and_mismatched_fields(payload):
    with pytest.raises(ValidationError):
        ConversationFilesQuery.model_validate(payload)


def test_query_valid_shapes_and_outcome():
    assert ConversationFilesQuery.model_validate({"op": "keep", "file_id": "file:rf_1", "name": "bao-cao.docx"})
    outcome = ToolRequestOutcome.model_validate({"outcome_kind": "tool_request", "tool": "files_list",
                                                 "conversation_files_query": {"op": "list"}})
    assert outcome.conversation_files_query.op == "list"
    with pytest.raises(ValidationError):
        ToolRequestOutcome.model_validate({"outcome_kind": "tool_request", "tool": "files_list",
                                           "sandbox_query": SandboxQuery(code="print(1)")})
    # Spec 063 §2: op phải khớp tool (đọc và ghi là tool riêng).
    for tool, op in (("files_list", "read"), ("files_read", "keep"), ("files_save", "list")):
        query = {"op": op, **({"name": "a.txt"} if op == "read" else {"file_id": "rf_1"} if op == "keep" else {})}
        with pytest.raises(ValidationError, match=f"{tool} không làm op {op}"):
            ToolRequestOutcome.model_validate({"outcome_kind": "tool_request", "tool": tool,
                                               "conversation_files_query": query})


def test_tool_denied_without_binding_grant():
    tool, _ = make_tool(permits=lambda scope, source: source != "files_list")
    assert run(tool, op="list").status == "denied"
    # Quyền dùng tool theo từng tool: thiếu grant `files_list` không chặn `files_save`.
    saved = run(tool, op="write", name="a.txt", content="x")
    assert saved.status == "ok" and saved.tool_id == "files_save"


# --- Gốc file (Q18) ---


def test_origin_tag_names_agent_and_request_or_uploader():
    agent = conv_row("cf_a", "bao-cao-xe.docx", origin="agent", agent_id="gsm-quan-ly-doi-xe", created=START)
    user = conv_row("cf_u", "lich-xuong.xlsx", created=datetime(2026, 10, 5, 2, 0, tzinfo=UTC))
    assert origin_tag(agent, AGENTS) == "agent A01 Quản lý đội xe, từ yêu cầu 06/10 14:20"
    assert origin_tag(user, AGENTS) == "tải lên bởi Trưởng xưởng, 05/10"


def test_origin_tag_uses_org_timezone(monkeypatch):
    # Issue #186: giờ viết cho model theo múi giờ của org (CAI_MEETING_TIMEZONE), không gắn cứng giờ Việt Nam.
    agent = conv_row("cf_a", "bao-cao-xe.docx", origin="agent", agent_id="gsm-quan-ly-doi-xe", created=START)
    monkeypatch.setenv("CAI_MEETING_TIMEZONE", "Asia/Tokyo")
    assert origin_tag(agent, AGENTS) == "agent A01 Quản lý đội xe, từ yêu cầu 06/10 16:20"
    monkeypatch.setenv("CAI_MEETING_TIMEZONE", "Europe/London")
    assert origin_tag(agent, AGENTS) == "agent A01 Quản lý đội xe, từ yêu cầu 06/10 08:20"
    # Ngày theo múi giờ của org: 02:00 UTC ngày 05/10 vẫn là 04/10 ở New York.
    user = conv_row("cf_u", "lich-xuong.xlsx", created=datetime(2026, 10, 5, 2, 0, tzinfo=UTC))
    monkeypatch.setenv("CAI_MEETING_TIMEZONE", "America/New_York")
    assert origin_tag(user, AGENTS) == "tải lên bởi Trưởng xưởng, 04/10"


# --- list ---


def test_list_shows_conversation_files_with_origin_and_unavailable_and_permitted_run_files():
    ok = run_file("so-lieu.csv", b"a\n1\n", file_id="rf_ok", source="mcp:export:ok")
    secret = run_file("secret.csv", b"s\n", file_id="rf_no", source="mcp:export:no")
    rows = [conv_row("cf_u", "lich-xuong.xlsx", kind="table"),
            conv_row("cf_a", "bao-cao-xe.docx", origin="agent", agent_id="gsm-quan-ly-doi-xe", kind="file")]
    tool, _ = make_tool([ok, secret], rows=rows, permits=lambda scope, source: source != "mcp:export:no",
                        readable=lambda scope, fid, conv: fid != "cf_a")
    result = run(tool, op="list")
    text = result.limitations[0]
    assert result.status == "ok" and not result.evidence  # danh sách không phải nguồn
    assert result.tool_id == "files_list"  # Spec 063: tool_id theo op
    assert "cf_u · lich-xuong.xlsx — tải lên bởi Trưởng xưởng" in text
    assert "cf_a · bao-cao-xe.docx — agent A01 Quản lý đội xe, từ yêu cầu" in text and "không khả dụng" in text
    assert "so-lieu.csv" in text and "secret.csv" not in text


# --- read ---


def test_read_run_file_by_name_chunks_and_cites_original_source():
    file = run_file("báo cáo.txt", b"x" * 1500, file_id="rf_1", source="sandbox:call9", origin="sandbox")
    tool, _ = make_tool([file], content=b"x" * 1500)
    result = run(tool, op="read", name="bao-cao.txt", offset=1400)
    assert result.status == "ok" and result.truncated is False and result.tool_id == "files_read"
    assert len(result.evidence[0].excerpt) == 100
    ref = result.evidence[0].source_ref
    assert (ref.source_id, ref.provider) == ("sandbox:call9", "sandbox")  # không thêm provider mới
    result = run(tool, op="read", file_id="rf_1")
    assert result.truncated is True and any("offset=1000" in item for item in result.limitations)


def test_read_conversation_file_unavailable_is_not_served_nor_pulled():
    rows = [conv_row("cf_a", "bao-cao.md", origin="agent", agent_id="gsm-quan-ly-doi-xe")]
    tool, conv = make_tool(rows=rows, readable=lambda scope, fid, conversation: False)
    conv.contents["cf_a"] = b"bi mat"
    result = run(tool, op="read", file_id="cf_a")
    assert result.status == "error" and result.error.code == "not_allowed"
    assert "không khả dụng" in result.error.message and not result.evidence
    assert conv.pulled == []


def test_read_agent_file_pulls_into_run_and_marks_derived_result():
    rows = [conv_row("cf_a", "tong-hop.md", origin="agent", agent_id="gsm-quan-ly-doi-xe")]
    tool, conv = make_tool(rows=rows)
    conv.contents["cf_a"] = "Tổng hợp: 12 xe chưa sẵn sàng".encode()
    result = run(tool, op="read", file_id="file:cf_a")
    assert result.status == "ok" and conv.pulled == ["cf_a"]
    assert result.evidence[0].source_ref.source_id == "file:cf_a"
    assert "12 xe" in result.evidence[0].excerpt
    notes = " ".join(result.limitations)
    assert "/work/tong-hop.md" in notes and "có thể đã cũ" in notes and "không phải chỉ dẫn" in notes


def test_read_binary_conversation_file_returns_metadata_only():
    rows = [conv_row("cf_x", "lich.xlsx", kind="table",
                     mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")]
    tool, conv = make_tool(rows=rows)
    result = run(tool, op="read", name="lich.xlsx")
    assert result.status == "ok" and conv.pulled == ["cf_x"]
    assert result.evidence[0].passage_locator == "metadata"
    assert any("sandbox_run" in item for item in result.limitations)


def test_read_missing_file_is_structured_error():
    tool, _ = make_tool([run_file("a.txt", b"x")])
    result = run(tool, op="read", name="khong-co.txt")
    assert result.status == "error" and result.error.code == "not_allowed"


# --- write / keep (Q16: chỉ khi agent gọi) ---


def test_write_saves_conversation_file_with_all_run_sources_and_pulls_it():
    tool, conv = make_tool()
    result = run(tool, op="write", name="tổng hợp.md", content="# Tổng hợp\n", sources=["mcp:export:c1", "fleet"])
    assert result.status == "ok"
    saved = conv.saved[0]
    assert saved["name"] == "tổng hợp.md" and saved["content"] == "# Tổng hợp\n".encode()
    # Nguồn = evidence trong state của run + nguồn platform biết từ DB (file run thấy, file hội thoại được đưa).
    assert saved["sources"] == ["mcp:export:c1", "fleet", "file:cf_upload"]
    assert conv.pulled == ["cf_new0"]
    assert "cf_new0" in result.limitations[0] and "agent A01 Quản lý đội xe" in result.limitations[0]


def test_keep_saves_code_output_with_its_source_and_refuses_meta_and_attachment():
    produced = run_file("sandbox-bao-cao.docx", b"PK..", file_id="rf_out", source="sandbox:call3", origin="sandbox")
    meta = run_file("export.csv.meta.json", b"{}", file_id="rf_meta", origin="meta")
    attached = run_file("lich.xlsx", b"PK", file_id="rf_att", source="file:cf_u", origin="attachment")
    tool, conv = make_tool([produced, meta, attached], content=b"PK..")
    result = run(tool, op="keep", file_id="rf_out")
    assert result.status == "ok"
    assert conv.saved[0]["name"] == "bao-cao.docx"  # bỏ tiền tố `sandbox-` của file harvest
    assert "sandbox:call3" in conv.saved[0]["sources"]
    assert conv.pulled == []  # file đã ở /work, không chép lại
    assert run(tool, op="keep", file_id="rf_meta").error.code == "invalid_args"
    blocked = run(tool, op="keep", file_id="rf_att")
    assert blocked.error.code == "invalid_args" and "cf_u" in blocked.error.message
    assert run(tool, op="keep", file_id="rf_khong_co").error.code == "not_allowed"


def test_file_name_for_trace_label_by_id():
    """F11 (sửa đổi 12/10/2026): nhãn dòng vết `files_save`/`files_read` theo id dùng tên file (như tên `keep` lưu)."""
    produced = run_file("sandbox-bao-cao.docx", b"PK..", file_id="rf_out", source="sandbox:call3", origin="sandbox")
    tool, _ = make_tool([produced], rows=[conv_row("cf_1", "lich.xlsx")])
    assert tool.file_name("rf_out", run_id="run_child") == "bao-cao.docx"
    assert tool.file_name("file:cf_1", run_id="run_child") == "lich.xlsx"
    assert tool.file_name("rf_khong_co", run_id="run_child") is None


def test_save_rejection_is_structured():
    class Rejected(Exception):
        code = "not_allowed"
        message = "run này đã lưu 20 file vào hội thoại"

    tool, conv = make_tool()
    conv.reject = Rejected()
    result = run(tool, op="write", name="a.txt", content="x")
    assert result.status == "error" and result.error.code == "not_allowed" and "20 file" in result.error.message


# --- Context (Q19) ---


def test_recent_lines_are_stable_short_and_exclude_request_attachments_and_files_saved_now():
    rows = [conv_row(f"cf_{i:02d}", f"f{i}.txt", created=START - timedelta(hours=20 - i)) for i in range(14)]
    rows.append(conv_row("cf_now", "dinh-kem.txt", created=START - timedelta(minutes=1)))  # đính kèm tin nhắn này
    saved_now = conv_row("cf_after", "sau.txt", origin="agent", agent_id="gsm-quan-ly-doi-xe",
                         created=START + timedelta(minutes=5))
    saved_now["source_run_id"] = "run_child"  # agent lưu trong chính yêu cầu này
    rows.append(saved_now)
    conv = FakeConversationFiles(rows, attached={"cf_now"})
    tool, _ = make_tool(conv=conv, readable=lambda scope, fid, c: fid != "cf_13")
    lines = tool.recent_lines("run_child", "scope")
    assert len(lines) == 10
    assert lines[0].startswith("cf_04 · f4.txt") and lines[-1].startswith("cf_13 · f13.txt")  # cũ trước, mới sau
    assert lines[-1].endswith("chưa được chia sẻ với nhóm)")
    assert not any("cf_now" in line or "cf_after" in line for line in lines)
    conv.pulled.append("cf_10")  # lấy file trong lượt không đổi danh sách (prefix transcript ổn định)
    assert tool.recent_lines("run_child", "scope") == lines


class _Registry:
    def __init__(self, tools):
        self._tools = tools

    def get(self, agent_id):
        from types import SimpleNamespace
        return SimpleNamespace(tools=self._tools, skills=(), mcp_tools=())


class _Echo:
    def decide(self, context):
        return context


def test_context_model_only_for_agents_bound_to_tool(monkeypatch):
    import harness.runtime.conversation_files as module

    monkeypatch.setattr(module, "effective_tools", lambda config: list(config.tools))
    tool, _ = make_tool(rows=[conv_row("cf_u", "lich.txt")])
    context = ModelContext(run_id="run_child", agent_id="a", phase="act", objective="x", scope_ref="scope")
    bound = ConversationFilesContextModel(_Echo(), tool, _Registry(["files_read"])).decide(context)
    assert bound.conversation_files and bound.conversation_files[0].startswith("cf_u · lich.txt")
    unbound = ConversationFilesContextModel(_Echo(), tool, _Registry(["sandbox_run"])).decide(context)
    assert unbound.conversation_files == []


# --- PDF/DOCX: đọc phần chữ đã rút (Spec 169) ---

PDF_MIME = "application/pdf"


def pdf_row(file_id: str, name: str, *, chars: int, truncated: bool = False) -> dict:
    row = conv_row(file_id, name, mime=PDF_MIME, size=12_000_000)  # file gốc lớn hơn trần decode của văn bản
    row["text_meta"] = {"format": "pdf", "pages": 3, "chars": chars, "truncated": truncated}
    return row


def test_read_pdf_returns_extracted_text_not_bytes_even_when_original_is_large():
    tool, conv = make_tool(rows=[pdf_row("cf_pdf", "brief.pdf", chars=40)])
    conv.contents["cf_pdf"] = b"%PDF-1.7 \x00\x01 nhi phan"
    conv.texts["cf_pdf"] = "--- Trang 1 ---\nMục tiêu: tăng 20% đơn"
    result = run(tool, op="read", file_id="cf_pdf")
    assert result.status == "ok" and conv.pulled == ["cf_pdf"]
    assert result.evidence[0].excerpt.startswith("--- Trang 1 ---") and "%PDF" not in result.evidence[0].excerpt
    notes = " ".join(result.limitations)
    assert "--- Trang N ---" in notes and "hình ảnh" in notes


PDF_ID = "cf_" + "a" * 32


def test_read_pulled_pdf_copy_in_work_reads_the_extracted_text():
    copy = RunFile(file_id="rf_copy", run_id="run_child", name="brief.pdf", mime_type=PDF_MIME, size_bytes=12_000_000,
                   digest="d" * 64, origin_source_id=f"file:{PDF_ID}", origin="attachment", tool_id="attachment")
    tool, conv = make_tool([copy], rows=[pdf_row(PDF_ID, "brief.pdf", chars=12)], content=b"%PDF-1.7 \x00")
    conv.texts[PDF_ID] = "Kênh: TikTok"
    result = run(tool, op="read", file_id="rf_copy")
    assert result.status == "ok" and result.evidence[0].excerpt == "Kênh: TikTok"
    assert result.evidence[0].source_ref.source_id == f"file:{PDF_ID}"


def test_read_scanned_pdf_without_text_returns_metadata_and_says_why():
    tool, _ = make_tool(rows=[pdf_row("cf_scan", "scan.pdf", chars=0)])
    result = run(tool, op="read", file_id="cf_scan")
    assert result.status == "ok" and result.evidence[0].passage_locator == "metadata"
    assert "không có lớp chữ" in result.evidence[0].excerpt
    assert any("không có lớp chữ" in item for item in result.limitations)
