"""File tải lên hội thoại (Spec 026): kiểm loại theo nội dung, metadata bảng, cấu hình, validator `files_read`, Context
Builder file đính kèm, phần đọc file đính kèm của built-in `files_read` (thay `read_file`, Spec 063), ảnh vào request
model, kịch bản model scripted. Dữ liệu tổng hợp, không gọi
OpenAI (client giả trong bộ nhớ)."""

import io
import zipfile
from pathlib import Path

import pytest

from agents.snapshot import TemplatePin
from domain.sources import file_source_id, parse_file_source_id
from domain.uploads import UploadRejected, inspect_upload, sanitize_name
from harness.coordination.graphs import Budgets, _model_step, known_source_ids
from harness.runtime.budget import RunLimits
from harness.runtime.attachments import AttachmentContextModel, FileReader
from harness.runtime.openai_model import OpenAIModelPort, _Decision, _to_outcome
from harness.runtime.scripted_model import ModelScript, ScriptedModelPort
from harness.runtime.types import (
    ConversationFilesQuery, FileQuery, FinalOutcome, ModelContext, ToolCallOutcome, ToolRequestOutcome,
)
from runtime_config import (
    ConfigurationError, upload_max_bytes, upload_max_files_per_message, upload_table_preview_rows,
)
from template.errors import TemplateError
from template.loader import check_template, template_content, template_digest
from tests.template_fixtures import load_template_dir
from template.model import Template, ToolBinding
from template.runtime import TemplateAgentRegistry
from tests.sandbox_support import FakeOpenAI, FakeResponse
from tests.template_fixtures import FIXTURE_TEMPLATES

REPO = Path(__file__).resolve().parents[3]
FILES_TEMPLATE = FIXTURE_TEMPLATES / "_sample_files"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
CSV = b"kho,so_luong,ngay\nkho-a,10,2026-01-01\nkho-b,7,2026-01-02\nkho-a,3,2026-01-03\n"


class _FixedTimeZip:
    def __init__(self, archive: zipfile.ZipFile) -> None:
        self._archive = archive

    def writestr(self, name: str, content) -> None:
        self._archive.writestr(zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0)), content)


def xlsx(rows: list[list[str]], *, sheet: str = "Ton kho", extra_entries: dict[str, bytes] | None = None) -> bytes:
    """XLSX tổng hợp tối thiểu (inline string) dựng bằng zipfile."""
    cells = []
    for r, row in enumerate(rows, start=1):
        values = "".join(f'<c r="{chr(65 + c)}{r}" t="inlineStr"><is><t>{value}</t></is></c>'
                         for c, value in enumerate(row))
        cells.append(f'<row r="{r}">{values}</row>')
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    buffer = io.BytesIO()
    # Thời điểm cố định: nội dung (và ID tham số test) giống nhau giữa các lần dựng, cần cho pytest-xdist.
    with zipfile.ZipFile(buffer, "w") as zipped:
        archive = _FixedTimeZip(zipped)
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", f'<workbook xmlns="{main}" xmlns:r="{rel}"><sheets>'
                                            f'<sheet name="{sheet}" sheetId="1" r:id="rId1"/></sheets></workbook>')
        archive.writestr("xl/_rels/workbook.xml.rels",
                         '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                         '<Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
        archive.writestr("xl/worksheets/sheet1.xml", f'<worksheet xmlns="{main}"><sheetData>{"".join(cells)}'
                                                     '</sheetData></worksheet>')
        for name, content in (extra_entries or {}).items():
            archive.writestr(name, content)
    return buffer.getvalue()


# --- Kiểm loại theo nội dung (acceptance 1) ---


@pytest.mark.parametrize(("name", "content", "kind", "mime"), [
    ("ton-kho.csv", CSV, "table", "text/csv"),
    ("ghi-chu.txt", "Ghi chú tổng hợp có dấu tiếng Việt".encode(), "text", "text/plain"),
    ("readme.MD", b"# Tieu de\n", "text", "text/markdown"),
    ("cau-hinh.json", b'{"a": [1, 2]}', "text", "application/json"),
    ("anh.png", PNG, "image", "image/png"),
    ("anh.jpeg", JPG, "image", "image/jpeg"),
    ("bang.xlsx", xlsx([["kho", "so_luong"], ["kho-a", "10"]]), "table",
     "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
])
def test_accepts_allowed_types_by_content(name, content, kind, mime):
    inspected = inspect_upload(name, content)
    assert (inspected.kind, inspected.mime_type) == (kind, mime)


@pytest.mark.parametrize(("name", "content", "code"), [
    ("bao-cao.pdf", b"khong phai pdf", "file_content_mismatch"),  # Spec 169: PDF nhận theo nội dung thật
    ("tai-lieu.docx", b"PK\x03\x04", "file_content_mismatch"),
    ("bang.docx", xlsx([["a"]]), "file_content_mismatch"),           # zip nhưng không phải văn bản Word
    ("trinh-chieu.pptx", b"PK\x03\x04", "file_type_not_allowed"),
    ("khong-duoi", b"abc", "file_type_not_allowed"),
    ("anh.png", b"GIF89a....", "file_content_mismatch"),        # giả đuôi: nội dung không phải PNG
    ("anh.jpg", PNG, "file_content_mismatch"),                  # PNG đổi đuôi thành .jpg
    ("bang.csv", PNG, "file_content_mismatch"),                 # nhị phân giả đuôi .csv
    ("ghi-chu.txt", b"\xff\xfe\x00a", "file_content_mismatch"),  # không phải UTF-8
    ("cau-hinh.json", b"{khong hop le", "file_content_mismatch"),
    ("bang.xlsx", b"PK\x03\x04 khong phai zip", "file_content_mismatch"),
    ("bang.xlsx", b"%PDF-1.7", "file_content_mismatch"),
    ("rong.txt", b"", "file_empty"),
    ("bang.csv", b"\n\n", "file_content_mismatch"),
])
def test_rejects_wrong_type_fake_extension_and_bad_content(name, content, code):
    with pytest.raises(UploadRejected) as error:
        inspect_upload(name, content)
    assert error.value.code == code


def test_zip_that_is_not_a_workbook_is_rejected():
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("word/document.xml", "<w/>")
    with pytest.raises(UploadRejected, match="xlsx"):
        inspect_upload("bang.xlsx", buffer.getvalue())


def test_xlsx_with_doctype_is_rejected():
    content = xlsx([["a"]], extra_entries={"xl/sharedStrings.xml": b'<!DOCTYPE x [<!ENTITY e "x">]><sst/>'})
    with pytest.raises(UploadRejected, match="DOCTYPE"):
        inspect_upload("bang.xlsx", content)


def test_table_meta_for_csv_and_xlsx():
    meta = inspect_upload("ton-kho.csv", CSV).table_meta
    assert meta["row_count"] == 3 and meta["column_count"] == 3
    assert meta["columns"] == ["kho", "so_luong", "ngay"]
    assert meta["preview"][0] == ["kho-a", "10", "2026-01-01"]
    book = inspect_upload("bang.xlsx", xlsx([["kho", "so_luong"], ["kho-a", "10"], ["kho-b", "7"]])).table_meta
    assert book["row_count"] == 2 and book["columns"] == ["kho", "so_luong"]
    assert book["sheets"] == [{"name": "Ton kho", "row_count": 2, "column_count": 2}]
    assert book["preview"] == [["kho-a", "10"], ["kho-b", "7"]]


def test_sanitize_name_strips_paths_and_control_chars():
    assert sanitize_name("..\\..\\C:/tmp/bao\x00cao.csv") == "baocao.csv"
    assert sanitize_name("  Tồn   kho\n.csv ") == "Tồn kho.csv"
    assert sanitize_name("") == "file"
    long = sanitize_name("a" * 500 + ".csv")
    assert len(long) == 200 and long.endswith(".csv")


# --- Cấu hình (ADR 007) ---


def test_upload_limits_defaults_and_ceilings(monkeypatch):
    for name in ("CAI_UPLOAD_MAX_BYTES", "CAI_UPLOAD_MAX_FILES_PER_MESSAGE", "CAI_UPLOAD_TABLE_PREVIEW_ROWS"):
        monkeypatch.delenv(name, raising=False)
    assert (upload_max_bytes(), upload_max_files_per_message(), upload_table_preview_rows()) == (20_000_000, 5, 5)
    monkeypatch.setenv("CAI_UPLOAD_MAX_BYTES", "50000001")
    with pytest.raises(ConfigurationError, match="không được vượt 50000000"):
        upload_max_bytes()
    monkeypatch.setenv("CAI_UPLOAD_MAX_FILES_PER_MESSAGE", "0")
    with pytest.raises(ConfigurationError):
        upload_max_files_per_message()
    monkeypatch.setenv("CAI_UPLOAD_TABLE_PREVIEW_ROWS", "abc")
    with pytest.raises(ConfigurationError) as error:
        upload_table_preview_rows()
    assert "abc" not in str(error.value)  # không echo giá trị env


# --- Nguồn `file:` ---


def test_file_source_ids():
    assert file_source_id("cf_" + "a" * 32) == "file:cf_" + "a" * 32
    assert parse_file_source_id("file:cf_" + "a" * 32) == "cf_" + "a" * 32
    assert parse_file_source_id("file:../etc") is None and parse_file_source_id("cf_" + "a" * 32) is None


# --- Validator binding `files_read` (Spec 063: thay `read_file`) ---


@pytest.fixture
def template(monkeypatch) -> Template:
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")
    return load_template_dir(FILES_TEMPLATE)


def test_sample_files_template_validates(template):
    check_template(template)


def test_files_read_binding_has_no_connector_and_attachment_is_reserved():
    with pytest.raises(ValueError, match="files_read"):
        ToolBinding(tool_id="files_read", connector="mcp", params={"server_ref": "env:X"})
    with pytest.raises(ValueError, match="dành riêng"):
        ToolBinding(tool_id="attachment", connector="mcp", params={"server_ref": "env:X"})
    assert ToolBinding(tool_id="files_read").connector is None
    # Spec 063: tên cũ báo rõ tên mới (gợi ý, không phải alias).
    with pytest.raises(ValueError, match="`read_file` đổi tên thành `files_read` \\(Spec 063\\)"):
        ToolBinding(tool_id="read_file")


def test_agent_using_files_read_needs_binding(template):
    content = template_content(template)
    content["tools"] = [tool for tool in content["tools"] if tool["tool_id"] != "files_read"]
    with pytest.raises(TemplateError, match="files_read"):
        check_template(Template.model_validate(content))


def test_files_read_goes_through_tool_request_not_tool_call():
    with pytest.raises(ValueError):
        ToolCallOutcome(tool_id="files_read", args={"file_id": "x"})
    with pytest.raises(ValueError):
        ToolCallOutcome(tool_id="attachment", args={})
    with pytest.raises(ValueError, match="conversation_files_query"):
        ToolRequestOutcome(tool="files_read")
    request = ToolRequestOutcome(tool="files_read",
                                 conversation_files_query=ConversationFilesQuery(op="read", file_id="cf_1", offset=5))
    assert request.conversation_files_query.limit is None
    with pytest.raises(ValueError, match="files_read không làm op list"):
        ToolRequestOutcome(tool="files_read", conversation_files_query=ConversationFilesQuery(op="list"))


# --- Context Builder + files_read (file đính kèm) + ảnh (không DB) ---


FILE_TEXT = "cf_" + "1" * 32
FILE_TABLE = "cf_" + "2" * 32
FILE_IMAGE = "cf_" + "3" * 32
TEXT = "Dòng đầu của ghi chú tổng hợp. " * 20


def row(file_id, name, kind, mime, content, meta=None):
    return {"file_id": file_id, "conversation_id": "conv-1", "name": name, "kind": kind, "mime_type": mime,
            "size_bytes": len(content), "sha256": f"sha-{file_id[-4:]}", "table_meta": meta, "text_meta": None,
            "_content": content}


ROWS = [
    row(FILE_TEXT, "ghi-chu.txt", "text", "text/plain", TEXT.encode()),
    row(FILE_TABLE, "ton-kho.csv", "table", "text/csv", CSV, inspect_upload("ton-kho.csv", CSV).table_meta),
    row(FILE_IMAGE, "anh.png", "image", "image/png", PNG),
]


class MemoryAttachments:
    def __init__(self, rows):
        self.rows = rows

    def visible_files(self, run_id):
        return [{k: v for k, v in item.items() if k != "_content"} for item in self.rows]

    def content(self, file_id):
        return next(item["_content"] for item in self.rows if item["file_id"] == file_id)

    def text(self, file_id):
        item = next(item for item in self.rows if item["file_id"] == file_id)
        return item.get("_text", item["_content"].decode("utf-8-sig", errors="replace"))


@pytest.fixture
def registry(template):
    pin = TemplatePin(org_id=template.org_id, version=1, digest=template_digest(template))
    return TemplateAgentRegistry(template, pin, REPO / "configs" / "models.json", revisions={},
                                 active_agent_ids={agent.member_id for agent in template.agents})


class Capture:
    def __init__(self):
        self.contexts = []

    def decide(self, context):
        self.contexts.append(context)
        return FinalOutcome(summary="xong")


def context_for(agent):
    return ModelContext(run_id="run-1", agent_id=agent, phase="act", objective="xem file", scope_ref="scope")


def test_context_lists_metadata_preview_only_without_sandbox_and_publishes_citable_source(registry):
    inner = Capture()
    model = AttachmentContextModel(inner, MemoryAttachments(ROWS), registry, sandbox_enabled=True, preview_rows=2)
    state = {"run_id": "run-1", "agent_id": "file-summarizer", "objective": "x", "scope_ref": "s", "tool_results": []}
    update = _model_step(model, state, context_for("file-summarizer"), Budgets(run=RunLimits(steps=4)))
    (seen,) = inner.contexts
    by_id = {item.file_id: item for item in seen.attachments}
    table = by_id[FILE_TABLE]
    assert (table.row_count, table.column_count, table.columns) == (3, 3, ["kho", "so_luong", "ngay"])
    assert table.preview_rows == [["kho-a", "10", "2026-01-01"], ["kho-b", "7", "2026-01-02"]]
    assert not table.in_sandbox and "Không có sandbox" in table.notes[0]
    assert not by_id[FILE_TEXT].readable and by_id[FILE_TEXT].notes  # không bind files_read
    assert by_id[FILE_IMAGE].image_attached
    assert TEXT not in seen.model_dump_json()  # nội dung văn bản không tự vào context
    # Mỗi file là nguồn cite được `file:<file_id>`, gộp vào tool_results một lần.
    assert [item["call_id"] for item in update["tool_results"]] == [FILE_TEXT, FILE_TABLE, FILE_IMAGE]
    assert file_source_id(FILE_TABLE) in known_source_ids({**state, **update})
    again = _model_step(model, {**state, **update}, ModelContext.model_validate(
        {**context_for("file-summarizer").model_dump(), "tool_results": update["tool_results"]}),
        Budgets(run=RunLimits(steps=4)))
    assert "tool_results" not in again  # đã có trong state: không gộp lại


def test_agent_with_sandbox_sees_no_preview(registry):
    inner = Capture()
    AttachmentContextModel(inner, MemoryAttachments(ROWS), registry, sandbox_enabled=True,
                           preview_rows=5).decide(context_for("file-analyst"))
    table = next(item for item in inner.contexts[0].attachments if item.kind == "table")
    assert table.in_sandbox and table.preview_rows == []
    inner = Capture()
    AttachmentContextModel(inner, MemoryAttachments(ROWS), registry, sandbox_enabled=False,
                           preview_rows=5).decide(context_for("file-analyst"))
    table = next(item for item in inner.contexts[0].attachments if item.kind == "table")
    assert not table.in_sandbox and table.preview_rows  # sandbox tắt ở deployment: preview


def test_files_read_reads_attachment_chunks_and_rejects_other_files():
    store = MemoryAttachments(ROWS)
    reader = FileReader(store, permits=lambda scope, source: True, max_chars=100)
    # Spec 063: `files_read` đọc qua đây chỉ file văn bản được đưa cho run; file khác đi qua tool file hội thoại.
    assert reader.serves("run-1", FILE_TEXT) and reader.serves("run-1", f"file:{FILE_TEXT}")
    assert not reader.serves("run-1", FILE_TABLE) and not reader.serves("run-1", "rf_1")
    first = reader.read_file(FileQuery(file_id=FILE_TEXT), run_id="run-1", scope_ref="s", call_id="c1")
    assert first.status == "ok" and first.truncated and first.tool_id == "files_read"
    assert first.evidence[0].excerpt == TEXT[:100]
    assert first.evidence[0].source_ref.source_id == file_source_id(FILE_TEXT)
    assert first.evidence[0].passage_locator == "chars:0-100"
    assert any("offset=100" in note for note in first.limitations)
    second = reader.read_file(FileQuery(file_id=f"file:{FILE_TEXT}", offset=550, limit=1000), run_id="run-1",
                              scope_ref="s", call_id="c2")
    assert second.evidence[0].excerpt == TEXT[550:650] and not second.truncated  # trần ký tự mỗi lượt
    assert reader.read_file(FileQuery(file_id=FILE_TABLE), run_id="run-1", scope_ref="s",
                            call_id="c3").error.code == "invalid_args"
    assert reader.read_file(FileQuery(file_id="cf_" + "9" * 32), run_id="run-1", scope_ref="s",
                            call_id="c4").error.code == "not_allowed"
    denied = FileReader(store, permits=lambda scope, source: False, max_chars=100)
    assert denied.read_file(FileQuery(file_id=FILE_TEXT), run_id="run-1", scope_ref="s", call_id="c5").status == "denied"


def decision(**overrides) -> _Decision:
    body = dict.fromkeys(_Decision.model_fields)
    body.update(outcome_kind="final", summary="xong")
    return _Decision.model_validate({**body, **overrides})


def test_image_is_sent_as_input_image_with_context_text(registry):
    client = FakeOpenAI()
    client.responses.handler = lambda request: FakeResponse(output_parsed=decision())
    store = MemoryAttachments(ROWS)
    port = OpenAIModelPort(client, registry, max_output_tokens=100, request_timeout_seconds=5,
                           attachment_content=store.content)
    model = AttachmentContextModel(port, store, registry, sandbox_enabled=False, preview_rows=2)
    assert isinstance(model.decide(context_for("file-lead")), FinalOutcome)
    (request,) = client.responses.calls
    # Spec 046 §7: message context, message của yêu cầu (objective, file + ảnh), message của lượt, cuối cùng chỉ dẫn
    # của bước (developer).
    message, step = request["input"][1], request["input"][-1]
    assert step["role"] == "developer"
    parts = message["content"]
    assert message["role"] == "user" and parts[0]["type"] == "input_text"
    assert [part["type"] for part in parts[1:]] == ["input_image"]
    assert parts[1]["image_url"].startswith("data:image/png;base64,")
    assert '"attachments"' in parts[0]["text"] and "file:<file_id>" in request["instructions"]


def test_model_without_image_input_gets_metadata_and_limitation(registry, tmp_path):
    models = tmp_path / "models.json"
    source = (REPO / "configs" / "models.json").read_text(encoding="utf-8")
    models.write_text(source.replace('"model": "gpt-5.6-luna",', '"model": "gpt-5.6-luna", "image_input": false,'),
                      encoding="utf-8")
    template = load_template_dir(FILES_TEMPLATE)
    blind = TemplateAgentRegistry(template, registry.template_pin, models, revisions={},
                                  active_agent_ids={agent.member_id for agent in template.agents})
    store = MemoryAttachments(ROWS)
    inner = Capture()
    AttachmentContextModel(inner, store, blind, sandbox_enabled=False, preview_rows=2).decide(context_for("file-lead"))
    image = next(item for item in inner.contexts[0].attachments if item.kind == "image")
    assert not image.image_attached and "không nhận ảnh" in image.notes[0]


def test_decision_maps_files_read_request():
    outcome = _to_outcome(decision(outcome_kind="tool_request", tool="files_read", summary=None,
                                   conversation_files_query={"op": None, "file_id": FILE_TEXT, "offset": None,
                                                             "limit": 50, "name": None, "content": None}))
    assert outcome["conversation_files_query"] == {"op": "read", "file_id": FILE_TEXT, "limit": 50}
    assert ToolRequestOutcome.model_validate(outcome).conversation_files_query.offset is None


def test_scripted_model_placeholders_for_attachments(registry):
    script = ModelScript.model_validate({"rules": [{
        "agent": "file-lead", "when": ["attachments"],
        "outcome": {"outcome_kind": "final", "summary": "Đã nhận {attachments}", "report": {
            "observations": [{"statement": "Có file đính kèm", "claim_type": "observation",
                              "source_refs": "$attachment_source_ids"}]}}}]})
    inner = ScriptedModelPort(script, registry)
    outcome = AttachmentContextModel(inner, MemoryAttachments(ROWS[1:2]), registry, sandbox_enabled=False,
                                     preview_rows=2).decide(context_for("file-lead"))
    assert outcome.summary == "Đã nhận ton-kho.csv [table, 3 dòng, 3 cột (kho, so_luong, ngay)]"
    assert outcome.report.observations[0].source_refs == [file_source_id(FILE_TABLE)]
    assert ScriptedModelPort(script, registry).decide(context_for("file-lead")).code == "script_no_match"
