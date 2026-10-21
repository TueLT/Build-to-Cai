"""File tải lên hội thoại (Spec 026) trên PostgreSQL + HTTP + runner thật, Template test `_sample_files`.

Model port OpenAI thật + backend Code Interpreter thật với client OpenAI giả trong bộ nhớ (`tests.sandbox_support`):
không gọi OpenAI. File đều tổng hợp.

- Tải lên/liệt kê/tải về/xóa theo quyền; loại sai, giả đuôi, quá lớn bị từ chối có mã; audit `file.uploaded` /
  `file.deleted` không có nội dung (acceptance 1, 2, 5).
- `attachment_refs` trỏ file hội thoại khác / đã xóa / quá số file → 422 (acceptance 2).
- Luồng agent: điều phối thấy 3 file (metadata), ảnh vào request model, `read_file` đọc theo đoạn; giao agent có sandbox
  (CSV vào container) và agent không có tool (metadata + preview); con chỉ thấy file cha truyền qua `input_refs`
  (acceptance 3, 4); tin sau dùng lại file cũ; file đã xóa không đính kèm lại được.
"""

import hashlib
import json
import uuid

import pytest
from sqlalchemy import select, update

from harness.coordination import runner
from harness.runtime.openai_model import _Decision
from harness.runtime.types import DelegationRequest
from persistence.blobs import default_blob_store
from persistence.checkpoint import postgres_checkpointer
from persistence.schema import audit_events, conversation_files, run_files, turn_requests
from tests.sandbox_support import (
    FakeOpenAI, FakeResponse, code_call, container_of, request_context, request_images,
)
from test_effect_routing import api, seed_template, worker_for  # noqa: F401  (fixture `api`)

ORG = "org-sample-files"
OWNER, OTHER, ADMIN = "user-files-owner", "user-files-other", "user-files-admin"
LEAD, READER, ANALYST, SUMMARIZER = "file-lead", "file-reader", "file-analyst", "file-summarizer"
CSV = b"kho,so_luong\nkho-a,10\nkho-b,7\nkho-a,3\n"
NOTES = ("Ghi chú tổng hợp: kiểm kê kho-a vào thứ hai. " * 40).encode()
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


def decision(**overrides) -> _Decision:
    body = dict.fromkeys(_Decision.model_fields)
    body.update(outcome_kind="final", summary="xong")
    return _Decision.model_validate({**body, **overrides})


def report(statement: str, refs: list[str]) -> dict:
    return {"observations": [{"statement": statement, "claim_type": "observation", "source_refs": refs,
                              "metric_id": None, "formula_ref": None}],
            "hypotheses": [], "limitations": [], "recommended_action": None, "source_refs": refs}


@pytest.fixture
def files_api(api, engine, monkeypatch):  # noqa: F811
    monkeypatch.setenv("CAI_SANDBOX_BACKEND", "openai_code_interpreter")
    seed_template(engine, "_sample_files", ORG)
    # Request của test trước (tin nhắn chỉ để kiểm đính kèm) không được worker của test sau nhận trước.
    with engine.begin() as conn:
        conn.execute(update(turn_requests).where(turn_requests.c.org_id == ORG, turn_requests.c.status == "queued")
                     .values(status="cancelled"))
    return api


def new_conversation(client, headers, user=OWNER, agent=LEAD) -> str:
    created = client.post("/api/v1/conversations", json={"target_agent_id": agent}, headers=headers(user))
    assert created.status_code == 201, created.text
    return created.json()["conversation_id"]


def upload(client, headers, conversation_id, name, content, mime="application/octet-stream", user=OWNER):
    return client.post(f"/api/v1/conversations/{conversation_id}/files", headers=headers(user),
                       files={"file": (name, content, mime)})


def post(client, headers, conversation_id, text, refs, user=OWNER, agent=LEAD):
    return client.post(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(user),
                       json={"target_agent_id": agent, "text": text, "attachment_refs": refs})


def test_upload_list_download_delete_with_permissions_and_audit(files_api, engine, monkeypatch):
    client, headers = files_api
    conversation_id = new_conversation(client, headers)
    ok = upload(client, headers, conversation_id, "ton-kho.csv", CSV, "text/csv")
    assert ok.status_code == 201, ok.text
    body = ok.json()
    assert (body["kind"], body["mime_type"], body["size_bytes"]) == ("table", "text/csv", len(CSV))
    assert body["table_meta"] == {"row_count": 3, "column_count": 2, "columns": ["kho", "so_luong"], "sheets": []}
    file_id = body["file_id"]

    # Loại sai, giả đuôi, quá lớn, rỗng: từ chối có mã rõ (acceptance 1).
    assert upload(client, headers, conversation_id, "trinh-chieu.pptx", b"PK\x03\x04").json()["code"] == \
        "file_type_not_allowed"
    fake = upload(client, headers, conversation_id, "anh.png", CSV)
    assert (fake.status_code, fake.json()["code"]) == (422, "file_content_mismatch")
    monkeypatch.setenv("CAI_UPLOAD_MAX_BYTES", "20")
    big = upload(client, headers, conversation_id, "ton-kho.csv", CSV)
    assert (big.status_code, big.json()["code"]) == (413, "file_too_large")
    monkeypatch.delenv("CAI_UPLOAD_MAX_BYTES")
    missing = client.post(f"/api/v1/conversations/{conversation_id}/files", headers=headers(OWNER), json={})
    assert missing.status_code == 422

    # Liệt kê, tải về (attachment; ảnh mới được inline).
    listed = client.get(f"/api/v1/conversations/{conversation_id}/files", headers=headers(OWNER)).json()["items"]
    assert [item["file_id"] for item in listed] == [file_id]
    download = client.get(f"/api/v1/files/{file_id}/content", headers=headers(OWNER), params={"disposition": "inline"})
    assert download.status_code == 200 and download.content == CSV
    assert download.headers["content-disposition"].startswith("attachment;")
    assert download.headers["x-content-type-options"] == "nosniff"

    # Người không đọc được hội thoại: không liệt kê/tải/tải lên/xóa được (acceptance 2).
    for response in (client.get(f"/api/v1/conversations/{conversation_id}/files", headers=headers(OTHER)),
                     client.get(f"/api/v1/files/{file_id}/content", headers=headers(OTHER)),
                     upload(client, headers, conversation_id, "x.csv", CSV, user=OTHER),
                     client.delete(f"/api/v1/files/{file_id}", headers=headers(OTHER))):
        assert response.status_code == 403, response.text

    # Tin nhắn đính kèm file, rồi quản trị org xóa file (xóa mềm).
    assert post(client, headers, conversation_id, "Xem file này", [file_id]).status_code == 202
    deleted = client.delete(f"/api/v1/files/{file_id}", headers=headers(ADMIN))
    assert deleted.status_code == 200 and deleted.json()["deleted_at"]
    again = client.delete(f"/api/v1/files/{file_id}", headers=headers(OWNER))
    assert again.status_code == 200  # idempotent
    gone = client.get(f"/api/v1/files/{file_id}/content", headers=headers(OWNER))
    assert (gone.status_code, gone.json()["code"]) == (410, "file_deleted")
    assert client.get(f"/api/v1/conversations/{conversation_id}/files", headers=headers(OWNER)).json()["items"] == []
    messages = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=headers(OWNER)).json()["items"]
    (attachment,) = messages[0]["attachments"]
    assert attachment["file_id"] == file_id and attachment["deleted"] is True and attachment["name"] == "ton-kho.csv"
    # File đã xóa không đính kèm lại được.
    assert post(client, headers, conversation_id, "Lại", [file_id]).json()["code"] == "attachment_invalid"

    with engine.connect() as conn:
        events = conn.execute(select(audit_events).where(
            audit_events.c.org_id == ORG, audit_events.c.resource_id == file_id,
            audit_events.c.event.in_(["file.uploaded", "file.deleted"]))).mappings().all()
        row = conn.execute(select(conversation_files).where(conversation_files.c.file_id == file_id)).mappings().one()
    assert sorted((item["event"], item["actor_id"]) for item in events) == [("file.deleted", ADMIN),
                                                                           ("file.uploaded", OWNER)]
    assert all(item["payload_digest"] == f"sha256:{row['sha256']}" for item in events)
    # Xóa mềm, nội dung giữ lại (Spec 064: trong kho blob, `content` NULL).
    assert row["deleted_by"] == ADMIN and row["content"] is None
    assert default_blob_store().get(ORG, row["sha256"]) == CSV


def test_attachment_refs_must_belong_to_the_same_conversation(files_api, monkeypatch):
    client, headers = files_api
    first, second = new_conversation(client, headers), new_conversation(client, headers)
    file_id = upload(client, headers, first, "ghi-chu.txt", NOTES, "text/plain").json()["file_id"]
    other = post(client, headers, second, "Dùng file của hội thoại khác", [file_id])
    assert (other.status_code, other.json()["code"]) == (422, "attachment_invalid")
    unknown = post(client, headers, second, "File không tồn tại", ["cf_" + "0" * 32])
    assert unknown.json()["code"] == "attachment_invalid"
    monkeypatch.setenv("CAI_UPLOAD_MAX_FILES_PER_MESSAGE", "1")
    extra = upload(client, headers, first, "ghi-chu-2.txt", b"hai", "text/plain").json()["file_id"]
    too_many = post(client, headers, first, "Hai file", [file_id, extra])
    assert (too_many.status_code, too_many.json()["code"]) == (422, "too_many_attachments")
    # Người khác không đính kèm được file vào hội thoại không phải của mình.
    assert post(client, headers, first, "x", [file_id], user=OTHER).status_code == 403


class Script:
    """Kịch bản lượt model theo agent; ghi lại request để kiểm context, ảnh và container."""

    def __init__(self, client: FakeOpenAI, files: dict[str, str]) -> None:
        self.client = client
        self.files = files
        self.requests: list[tuple[str, dict]] = []
        self.code_call = f"ci_files_{uuid.uuid4().hex[:8]}"

    def src(self, name: str) -> str:
        return f"file:{self.files[name]}"

    def __call__(self, request):
        context = request_context(request)
        agent = context["agent_id"]
        self.requests.append((agent, request))
        results = context.get("tool_results", [])
        if agent == LEAD:
            reads = [r for r in results if r["tool_id"] == "files_read"]
            if not reads:
                # Spec 063: `files_read` thay `read_file` cho file đính kèm.
                return FakeResponse(output_parsed=decision(
                    outcome_kind="tool_request", tool="files_read", summary=None,
                    conversation_files_query={"file_id": self.files["notes"], "limit": 100}))
            if not context.get("child_results"):
                return FakeResponse(output_parsed=decision(outcome_kind="delegate", summary=None, delegations=[
                    DelegationRequest(delegation_key="tinh", target_agent_id=ANALYST, allowed_scope_ref="x",
                                      objective="Tính tổng số lượng theo kho (tổng hợp)",
                                      input_refs=[self.src("csv")]),
                    DelegationRequest(delegation_key="mo-ta", target_agent_id=SUMMARIZER, allowed_scope_ref="x",
                                      objective="Mô tả nhanh bảng tồn kho (tổng hợp)",
                                      input_refs=[self.src("csv"), "file:" + self.files["foreign"]])]))
            return FakeResponse(output_parsed=decision(summary="Đã đọc ghi chú và bảng.", report=report(
                "Ghi chú nói về kiểm kê kho-a; bảng có dữ liệu hai kho", [self.src("notes"), self.src("csv")])))
        if agent == ANALYST:
            container = container_of(request)
            return FakeResponse(
                output_parsed=decision(summary="Tổng kho-a là 13 (thăm dò).", report=report(
                    "Tổng số lượng kho-a là 13 (thăm dò)", ["sandbox:turn-1", self.src("csv")])),
                output=[code_call(self.code_call, container, "pd.read_csv(glob('/mnt/data/*ton-kho.csv')[0])",
                                  logs="kho-a 13")])
        if agent == SUMMARIZER:
            return FakeResponse(output_parsed=decision(summary="Bảng có 3 dòng, 2 cột.", report=report(
                "Bảng tồn kho có 3 dòng dữ liệu", [self.src("csv")])))
        raise AssertionError(agent)


def test_agents_use_attachments_by_kind_and_children_see_only_passed_files(files_api, engine, database_url,
                                                                           monkeypatch):
    client, headers = files_api
    conversation_id = new_conversation(client, headers)
    ids = {
        "notes": upload(client, headers, conversation_id, "ghi-chu.txt", NOTES, "text/plain").json()["file_id"],
        "csv": upload(client, headers, conversation_id, "ton-kho.csv", CSV, "text/csv").json()["file_id"],
        "png": upload(client, headers, conversation_id, "anh.png", PNG, "image/png").json()["file_id"],
    }
    # File của hội thoại khác: model truyền cho con cũng không được thấy.
    other_conversation = new_conversation(client, headers)
    ids["foreign"] = upload(client, headers, other_conversation, "x.csv", CSV, "text/csv").json()["file_id"]
    fake = FakeOpenAI()
    script = Script(fake, ids)
    fake.responses.handler = script
    monkeypatch.setattr(runner, "OpenAI", lambda **kwargs: fake)
    accepted = post(client, headers, conversation_id, "Đọc ghi chú và tính tổng theo kho",
                    [ids["notes"], ids["csv"], ids["png"]])
    assert accepted.status_code == 202, accepted.text

    with postgres_checkpointer(database_url) as cp:
        worker = worker_for(engine, cp, ORG)
        processed = worker.poll_once()
        if processed.status == "waiting_children":
            processed = worker.resume_completed_assignments()[0]
    assert processed.status == "succeeded", processed

    by_agent: dict[str, list[dict]] = {}
    for agent, request in script.requests:
        by_agent.setdefault(agent, []).append(request)
    # Điều phối: 3 file (metadata), ảnh gửi kèm mỗi lượt, nội dung văn bản không tự vào context.
    first = by_agent[LEAD][0]
    attachments = {item["file_id"]: item for item in request_context(first)["attachments"]}
    assert set(attachments) == {ids["notes"], ids["csv"], ids["png"]}
    assert attachments[ids["notes"]]["readable"] and attachments[ids["png"]]["image_attached"]
    assert attachments[ids["csv"]]["row_count"] == 3 and attachments[ids["csv"]]["columns"] == ["kho", "so_luong"]
    assert len(request_images(first)) == 1 and request_images(first)[0].startswith("data:image/png;base64,")
    assert NOTES.decode()[:60] not in json.dumps(request_context(first), ensure_ascii=False)
    # files_read (file đính kèm): đoạn đầu 100 ký tự, cite `file:<file_id>`.
    second = request_context(by_agent[LEAD][1])
    (read,) = [r for r in second["tool_results"] if r["tool_id"] == "files_read"]
    assert read["evidence"][0]["excerpt"] == NOTES.decode()[:100] and read["truncated"]
    # Spec 050: view dùng handle; chú giải của nguồn file là tên file (cùng handle với `source` của attachment).
    handle = read["evidence"][0]["source"]
    assert handle == attachments[ids["notes"]]["source"] and "source_ref" not in read["evidence"][0]
    assert any(line.startswith(f"{handle}: ") for line in request_context(first)["sources"])

    # Agent có sandbox: chỉ CSV được truyền, nằm trong container; không có preview, không thấy ảnh/văn bản.
    (analyst,) = by_agent[ANALYST]
    analyst_files = request_context(analyst)["attachments"]
    assert [item["file_id"] for item in analyst_files] == [ids["csv"]]
    assert analyst_files[0]["in_sandbox"] and analyst_files[0]["preview_rows"] == []
    assert request_images(analyst) == []
    assert fake.container_file_names(container_of(analyst)) == {"ton-kho.csv"}
    stored = next(value for value in fake.files_store.values() if value["name"] == "ton-kho.csv")
    assert stored["content"] == CSV
    # Agent không có tool: metadata + vài dòng đầu; file hội thoại khác không được thấy dù được truyền.
    (summarizer,) = by_agent[SUMMARIZER]
    summary_files = request_context(summarizer)["attachments"]
    assert [item["file_id"] for item in summary_files] == [ids["csv"]]
    assert summary_files[0]["preview_rows"] == [["kho-a", "10"], ["kho-b", "7"], ["kho-a", "3"]]
    assert not summary_files[0]["in_sandbox"]

    with engine.connect() as conn:
        copied = conn.execute(select(run_files).where(run_files.c.origin == "attachment",
                                                      run_files.c.call_id == ids["csv"])).mappings().all()
    assert len(copied) == 1 and copied[0]["origin_source_id"] == f"file:{ids['csv']}"

    # Nguồn `file:` mở được qua source viewer; người ngoài hội thoại thì không.
    source = client.get(f"/api/v1/sources/file:{ids['notes']}", headers=headers(OWNER),
                        params={"expected_hash": hashlib.sha256(NOTES).hexdigest()})
    assert source.status_code == 200 and source.json()["kind"] == "file", source.text
    assert client.get(f"/api/v1/sources/file:{ids['notes']}", headers=headers(OTHER),
                      params={"expected_hash": "x"}).status_code == 403

    # Tin sau trong cùng hội thoại dùng lại file cũ (đính kèm lại); file đã xóa thì không.
    fake.responses.handler = lambda request: FakeResponse(output_parsed=decision(
        summary="Vẫn thấy bảng.", report=report("Bảng tồn kho vẫn có", [f"file:{ids['csv']}"])))
    assert post(client, headers, conversation_id, "Xem lại bảng", [ids["csv"]], agent=SUMMARIZER).status_code == 202
    with postgres_checkpointer(database_url) as cp:
        again = worker_for(engine, cp, ORG).poll_once()
    assert again.status == "succeeded", again
    last = fake.responses.calls[-1]
    assert [item["file_id"] for item in request_context(last)["attachments"]] == [ids["csv"]]
    assert client.delete(f"/api/v1/files/{ids['csv']}", headers=headers(OWNER)).status_code == 200
    assert post(client, headers, conversation_id, "Lại", [ids["csv"]]).json()["code"] == "attachment_invalid"


def test_reply_attachment_reaches_the_waiting_run(files_api, engine, database_url, monkeypatch):
    client, headers = files_api
    conversation_id = new_conversation(client, headers)
    fake = FakeOpenAI()
    seen: list[list[str]] = []

    def handler(request):
        context = request_context(request)
        seen.append([item["file_id"] for item in context.get("attachments", [])])
        if not context.get("attachments"):
            return FakeResponse(output_parsed=decision(outcome_kind="human_request", wait_reason="input",
                                                       summary="Gửi giúp tôi file ghi chú?"))
        return FakeResponse(output_parsed=decision(summary="Đã nhận file.", report=report(
            "Người dùng gửi ghi chú", [f"file:{context['attachments'][0]['file_id']}"])))

    fake.responses.handler = handler
    monkeypatch.setattr(runner, "OpenAI", lambda **kwargs: fake)
    assert post(client, headers, conversation_id, "Đọc ghi chú của tôi", []).status_code == 202
    with postgres_checkpointer(database_url) as cp:
        worker = worker_for(engine, cp, ORG)
        waiting = worker.poll_once()
        assert waiting.status == "waiting_human", waiting
        run = client.get(f"/api/v1/runs/{waiting.run_id}", headers=headers(OWNER)).json()
        file_id = upload(client, headers, conversation_id, "ghi-chu.txt", NOTES, "text/plain").json()["file_id"]
        replied = client.post(f"/api/v1/runs/{waiting.run_id}/replies", headers=headers(OWNER), json={
            "wait_id": run["wait_id"], "wait_revision": run["wait_revision"], "text": "Đây", "attachment_refs": [file_id]})
        assert replied.status_code == 202, replied.text
        (resumed,) = worker.resume_replied_runs()
    assert resumed.status == "succeeded", resumed
    assert seen == [[], [file_id]]
