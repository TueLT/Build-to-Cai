"""Xuất dữ liệu của tổ chức (Spec 113 §2, check B6) trên PostgreSQL dưới RLS + HTTP thật.

- Quản trị viên org gốc (`role.manage`) yêu cầu bản xuất; worker dựng zip của cả tenant: dòng của org gốc và mọi space, mọi
  blob của từng org, manifest đúng số dòng; không có dòng/blob của tenant khác; không có secret (khóa provider đã mã hóa,
  hash token phiên, mã liên kết một lần).
- Một bản `queued`/`running` mỗi tổ chức (409); người không có quyền 403; từ một space 403 `root_org_only`.
- Lease: worker chết thì worker khác nhận lại, worker cũ không ghi được kết quả; quá 3 lần → `failed` + thông báo.
- Tải: chưa xong 409, xong thì zip + audit, quá hạn thì blob bị xóa và 410.
- Mọi bảng có cột org được phân loại; cột có tên giống secret phải được khai.

Tenant riêng mỗi test (fixture `root`/`two_spaces` của `test_spaces`), dữ liệu tổng hợp, kho blob local của test.
"""

import base64
import io
import json
import re
import uuid
import zipfile
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert, select, text, update

from persistence.blobs import BlobGarbageCollector, default_blob_store, referenced_digests
from persistence.org_export import (
    MAX_ATTEMPTS, SKIPPED_COLUMNS, SKIPPED_TABLES, ExportLeaseLost, claim_export, exported_tables, finish_export,
    org_column_of, renew_lease, run_export, run_next_export,
)
from persistence.schema import (
    PgVector, audit_events, computer_profiles, computer_saved_logins, computer_sessions, feedback, identity_link_codes,
    metadata, notifications, org_exports, org_provider_keys, orgs, user_sessions,
)
from test_spaces import ADMIN, OUTSIDER, TEACHER_A, TEACHER_B, h, root, two_spaces  # noqa: F401

pytestmark = pytest.mark.goal("B6")

URL = "/api/v1/org/exports"
SECRET = f"SECRET-{uuid.uuid4().hex}"
# Hạn lease và hạn archive được so với `now()` của Postgres: mốc "đã qua" lấy theo cùng đồng hồ đó.
PAST = text("now() - interval '1 second'")


def drain(engine, store) -> None:
    """Chạy job xuất tới khi hàng đợi trống (DB test dùng chung: có thể gặp bản xuất của test khác, xử lý luôn)."""
    for _ in range(50):
        if run_next_export(engine, store) is None:
            return
    raise AssertionError("hàng đợi xuất dữ liệu không trống sau 50 lượt")


def export_status(engine, export_id: str) -> dict:
    with engine.connect() as conn:
        return dict(conn.execute(select(org_exports).where(org_exports.c.export_id == export_id)).mappings().one())


def seed_tenant_data(engine, org: str, spaces: list[dict], store) -> dict:
    """Dòng có nội dung riêng ở org gốc và từng space, ba loại secret, blob ở mỗi org; một tenant khác có canary riêng."""
    marks = {"root": f"ROOT-{uuid.uuid4().hex}", "other": f"OTHER-{uuid.uuid4().hex}"}
    other = f"org-exp-other-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(insert(orgs).values(org_id=other, name="Tenant khác", created_by="test"))
        conn.execute(insert(feedback).values(feedback_id=f"fb-{uuid.uuid4().hex}", org_id=org, principal_id=ADMIN,
                                             category="idea", message=marks["root"]))
        conn.execute(insert(feedback).values(feedback_id=f"fb-{uuid.uuid4().hex}", org_id=other, principal_id="u-x",
                                             category="idea", message=marks["other"]))
        conn.execute(insert(org_provider_keys).values(
            org_id=org, provider="openai", ciphertext=SECRET.encode(), wrapped_key=SECRET.encode(),
            kms_key_id=f"kms-{SECRET}", key_last4="ab12", key_fingerprint=f"fp-{SECRET}", status="active",
            validated_at=datetime.now(UTC), updated_by=ADMIN))
        conn.execute(insert(identity_link_codes).values(code_hash=f"code-{SECRET}", org_id=org, principal_id=ADMIN,
                                                        expires_at=datetime.now(UTC) + timedelta(minutes=5)))
        for space in spaces:
            marks[space["org_id"]] = f"SPACE-{uuid.uuid4().hex}"
            conn.execute(insert(feedback).values(feedback_id=f"fb-{uuid.uuid4().hex}", org_id=space["org_id"],
                                                 principal_id=TEACHER_A, category="bug", message=marks[space["org_id"]]))
        session_org = spaces[0]["org_id"]
        conn.execute(insert(user_sessions).values(
            session_id=f"ses_{uuid.uuid4().hex}", token_hash=f"tok-{SECRET}", org_id=session_org,
            principal_id=TEACHER_A, auth_method="google", expires_at=datetime.now(UTC) + timedelta(days=1)))
        # Máy tính của agent: token phiên, địa chỉ nội bộ, mật khẩu đã lưu (mã hóa), hồ sơ trình duyệt (blob).
        conn.execute(insert(computer_sessions).values(
            session_id=f"cs_{uuid.uuid4().hex}", org_id=org, agent_id="agent-x", principal_id=ADMIN, kind="browser",
            backend="local", status="ended", endpoint=f"http://10.0.0.9:{SECRET}", token_sealed={"ct": SECRET},
            viewport_width=1280, viewport_height=800, expires_at=datetime.now(UTC)))
        conn.execute(insert(computer_saved_logins).values(
            login_id=f"cl_{uuid.uuid4().hex}", org_id=org, agent_id="agent-x", principal_id=ADMIN,
            origin="https://shop.example", username_hint="a…@shop.example", sealed={"ct": SECRET}))
    profile = store.put(org, f"browser profile {SECRET}".encode())
    with engine.begin() as conn:
        conn.execute(insert(computer_profiles).values(org_id=org, agent_id="agent-x", principal_id=ADMIN, kind="browser",
                                                      backend="local", digest=profile, size_bytes=10))
    blobs = {org: store.put(org, f"file of root {marks['root']}".encode()),
             other: store.put(other, f"file of other {marks['other']}".encode())}
    for space in spaces:
        blobs[space["org_id"]] = store.put(space["org_id"], f"file of {marks[space['org_id']]}".encode())
    return {"marks": marks, "other": other, "blobs": blobs}


def read_zip(content: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_root_admin_exports_whole_tenant_without_secrets_or_other_tenants(two_spaces, engine):
    client, org, spaces = two_spaces
    store = default_blob_store()
    seeded = seed_tenant_data(engine, org, spaces, store)

    requested = client.post(URL, headers=h(ADMIN, org))
    assert requested.status_code == 202, requested.text
    export_id = requested.json()["export_id"]
    assert requested.json()["status"] == "queued"
    # Một bản chưa xong mỗi tổ chức.
    again = client.post(URL, headers=h(ADMIN, org))
    assert again.status_code == 409 and again.json()["code"] == "export_in_progress"
    listed = client.get(URL, headers=h(ADMIN, org)).json()["items"]
    assert [(item["export_id"], item["status"], item["download_url"]) for item in listed] == [(export_id, "queued", None)]
    assert client.get(f"{URL}/{export_id}/download", headers=h(ADMIN, org)).json()["code"] == "export_not_ready"

    drain(engine, store)
    row = export_status(engine, export_id)
    assert row["status"] == "ready" and row["attempts"] == 1 and row["archive_digest"]
    assert row["expires_at"] - row["finished_at"] == timedelta(days=7)
    item = client.get(URL, headers=h(ADMIN, org)).json()["items"][0]
    assert item["download_url"] == f"/api/v1/org/exports/{export_id}/download" and item["size_bytes"] > 0

    downloaded = client.get(item["download_url"], headers=h(ADMIN, org))
    assert downloaded.status_code == 200, downloaded.text
    assert downloaded.headers["content-type"] == "application/zip"
    assert downloaded.headers["content-disposition"].startswith(f'attachment; filename="cai-export-{org}-')
    files = read_zip(downloaded.content)

    manifest = json.loads(files["manifest.json"])
    assert manifest["format"] == "cai-org-export" and manifest["root_org_id"] == org
    assert [o["org_id"] for o in manifest["orgs"]] == [org, *sorted(s["org_id"] for s in spaces)]
    # Số dòng trong manifest khớp file của từng bảng; có đủ mọi bảng được xuất.
    assert set(manifest["tables"]) == {item.table.name for item in exported_tables()}
    for table, count in manifest["tables"].items():
        assert len(files[f"tables/{table}.jsonl"].splitlines()) == count, table
    feedback_rows = [json.loads(line) for line in files["tables/feedback.jsonl"].splitlines()]
    messages = {row["message"] for row in feedback_rows}
    assert seeded["marks"]["root"] in messages
    assert all(seeded["marks"][s["org_id"]] in messages for s in spaces)
    assert {row["org_id"] for row in feedback_rows} <= {org, *(s["org_id"] for s in spaces)}
    # Blob của từng org trong tenant; không có của tenant khác.
    for owner, digest in seeded["blobs"].items():
        assert (f"files/{owner}/{digest}" in files) is (owner != seeded["other"]), owner
    # Không có gì của tenant khác, không có secret (cả dạng base64), không có bảng bị bỏ.
    everything = b"".join(files.values())
    assert seeded["marks"]["other"].encode() not in everything and seeded["other"].encode() not in everything
    assert SECRET.encode() not in everything
    assert base64.b64encode(SECRET.encode()) not in everything
    assert not any(name == f"tables/{table}.jsonl" for table in SKIPPED_TABLES for name in files)
    assert manifest["skipped_files"]["computer_profiles"]
    assert len(files["tables/computer_saved_logins.jsonl"].splitlines()) >= 1
    keys = [json.loads(line) for line in files["tables/org_provider_keys.jsonl"].splitlines()]
    assert [(k["provider"], k["key_last4"], "ciphertext" in k) for k in keys] == [("openai", "ab12", False)]
    sessions = [json.loads(line) for line in files["tables/user_sessions.jsonl"].splitlines()]
    assert sessions and all("token_hash" not in s for s in sessions)
    assert "README.txt" in files

    with engine.connect() as conn:
        events = conn.execute(select(audit_events.c.event, audit_events.c.actor_id, audit_events.c.reason_code).where(
            audit_events.c.org_id == org, audit_events.c.resource_id == export_id).order_by(audit_events.c.created_seq)
        ).all()
        note = conn.execute(select(notifications.c.kind, notifications.c.recipient_id, notifications.c.target_ref).where(
            notifications.c.org_id == org, notifications.c.target_ref == export_id)).all()
    assert [e.event for e in events] == ["org.export_requested", "org.exported", "org.export_downloaded"]
    assert events[0].reason_code == "orgs=" + ",".join([org, *sorted(s["org_id"] for s in spaces)])
    assert note == [("org.export_ready", ADMIN, export_id)]


def test_only_root_org_owner_can_export(two_spaces, engine):
    client, org, spaces = two_spaces
    # Không có role.manage ở org gốc.
    for principal in (TEACHER_A, TEACHER_B):
        assert client.post(URL, headers=h(principal, org)).status_code == 403
        assert client.get(URL, headers=h(principal, org)).status_code == 403
    # Từ một space: chỉ làm ở org gốc.
    space = spaces[0]["org_id"]
    response = client.post(URL, headers=h(TEACHER_A, space))
    assert response.status_code == 403 and response.json()["code"] == "root_org_only"
    assert client.get(f"{URL}/exp_{'0' * 32}/download", headers=h(ADMIN, org)).json()["code"] == "export_not_found"


def test_dead_worker_is_replaced_and_attempts_run_out_with_a_notification(root, engine):
    client, org = root
    store = default_blob_store()
    export_id = client.post(URL, headers=h(ADMIN, org)).json()["export_id"]

    def claim_mine():
        # DB dùng chung: bỏ qua (xử lý luôn) bản xuất của test khác cho tới khi nhận được bản của test này.
        for _ in range(50):
            claimed = claim_export(engine)
            assert claimed is not None
            if claimed.export_id == export_id:
                return claimed
            run_export(engine, store, claimed)
        raise AssertionError("không nhận được bản xuất của test")

    def expire_lease():
        # Theo đồng hồ của DB (claim so với now() của DB): đồng hồ máy chạy test có thể lệch với Postgres trong Docker.
        with engine.begin() as conn:
            conn.execute(update(org_exports).where(org_exports.c.export_id == export_id).values(
                lease_until=PAST))

    first = claim_mine()
    expire_lease()  # worker đầu "chết" giữa chừng
    second = claim_mine()
    assert (first.attempts, second.attempts) == (1, 2)
    with pytest.raises(ExportLeaseLost):
        renew_lease(engine, first)
    assert not finish_export(engine, first, digest="0" * 64, size=1, manifest={"tables": {}, "files": 0, "orgs": []})
    assert export_status(engine, export_id)["status"] == "running"

    expire_lease()
    assert claim_mine().attempts == MAX_ATTEMPTS
    expire_lease()  # lần thứ MAX_ATTEMPTS + 1 → failed ngay khi nhận
    for _ in range(50):
        claimed = claim_export(engine)
        if claimed is None:
            break
        run_export(engine, store, claimed)
    row = export_status(engine, export_id)
    assert (row["status"], row["error_code"], row["archive_digest"]) == ("failed", "export_failed", None)
    with engine.connect() as conn:
        kinds = conn.execute(select(notifications.c.kind).where(
            notifications.c.org_id == org, notifications.c.target_ref == export_id)).scalars().all()
    assert kinds == ["org.export_failed"]
    # Bản lỗi không chặn bản mới.
    assert client.post(URL, headers=h(ADMIN, org)).status_code == 202


def test_expired_archive_is_deleted_and_download_is_gone(root, engine):
    client, org = root
    store = default_blob_store()
    export_id = client.post(URL, headers=h(ADMIN, org)).json()["export_id"]
    drain(engine, store)
    digest = export_status(engine, export_id)["archive_digest"]
    # GC không xóa archive còn hạn (bảng trỏ tới blob).
    with engine.connect() as conn:
        assert referenced_digests(conn, org, [digest]) == {digest}
    assert BlobGarbageCollector(engine, store).collect(org, [digest]) == 0 and store.exists(org, digest)

    from persistence.org_export import expire_exports

    with engine.begin() as conn:
        conn.execute(update(org_exports).where(org_exports.c.export_id == export_id).values(
            expires_at=PAST))
    assert expire_exports(engine, store) >= 1
    row = export_status(engine, export_id)
    assert (row["status"], row["archive_digest"]) == ("expired", None)
    assert not store.exists(org, digest)
    gone = client.get(f"{URL}/{export_id}/download", headers=h(ADMIN, org))
    assert gone.status_code == 410 and gone.json()["code"] == "export_expired"
    assert client.get(URL, headers=h(ADMIN, org)).json()["items"][0]["status"] == "expired"


# Cột có tên giống secret trong bảng được xuất, đã xem và không phải secret.
REVIEWED_COLUMNS = {
    ("corpus_snapshots", "content_hash"), ("knowledge_chunks", "content_hash"), ("sandbox_executions", "content_hash"),
    ("sandbox_executions", "code"), ("org_provider_keys", "key_last4"), ("turn_requests", "fencing_token"),
    ("routines", "webhook_token_hint"), ("computer_actions", "evidence_hash"),
}
_SECRET_LIKE = re.compile(r"token|secret|hash|cipher|wrapped|password|nonce|kms|fingerprint|credential|^code$")
_COUNTERS = re.compile(r"(^|_)tokens$|_tokens$|^max_tokens$")


def test_every_org_table_is_classified_and_secret_like_columns_are_reviewed():
    names = {table.name for table in metadata.sorted_tables}
    assert set(SKIPPED_TABLES) <= names
    for table, columns in SKIPPED_COLUMNS.items():
        assert table in names and set(columns) <= set(metadata.tables[table].c.keys()), table
    unreviewed = []
    for item in exported_tables():
        assert org_column_of(item.table) is not None
        for column in item.columns:
            if _SECRET_LIKE.search(column) and not _COUNTERS.search(column) \
                    and (item.table.name, column) not in REVIEWED_COLUMNS:
                unreviewed.append(f"{item.table.name}.{column}")
        assert not any(isinstance(item.table.c[c].type, PgVector) for c in item.columns)
    assert not unreviewed, f"Cột giống secret chưa phân loại trong persistence/org_export.py: {unreviewed}"


AUDIT_URL = "/api/v1/admin/audit/export"


def test_admin_exports_filtered_audit_as_csv_and_jsonl(root, engine, monkeypatch):
    """Spec 113 §5 (AD-14): cùng bộ lọc với tab Audit, mới nhất trước, CSV có BOM và chống CSV injection, có trần dòng."""
    import csv

    from persistence.audit import append_audit
    from task_services import admin as admin_module

    client, org = root
    with engine.begin() as conn:
        for index in range(3):
            append_audit(conn, org_id=org, actor_id="user-x", event="ticket.created", resource_type="ticket",
                         resource_id=f"T-{index}", decision="allow", reason_code="=HYPERLINK(\"http://x\")" if index == 2
                         else f"note-{index}")
        append_audit(conn, org_id=org, actor_id="user-y", event="space.opened", resource_type="space",
                     resource_id="s-1", decision="deny")

    assert client.get(AUDIT_URL, headers=h(TEACHER_A, org)).status_code == 403
    response = client.get(AUDIT_URL, headers=h(ADMIN, org), params={"action": "ticket.created", "format": "csv"})
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/csv")
    assert response.headers["content-disposition"].startswith(f'attachment; filename="cai-audit-{org}-')
    assert response.headers["x-cai-truncated"] == "false"
    assert response.content.startswith(b"\xef\xbb\xbf")
    rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    assert [row["resource_id"] for row in rows] == ["T-2", "T-1", "T-0"]
    assert rows[0]["reason_code"] == "'=HYPERLINK(\"http://x\")"
    assert {row["event"] for row in rows} == {"ticket.created"}

    jsonl = client.get(AUDIT_URL, headers=h(ADMIN, org), params={"decision": "deny", "format": "jsonl"})
    assert jsonl.status_code == 200 and jsonl.headers["content-type"].startswith("application/x-ndjson")
    records = [json.loads(line) for line in jsonl.text.splitlines()]
    assert [(r["event"], r["actor_id"]) for r in records if r["resource_id"] == "s-1"] == [("space.opened", "user-y")]
    assert all(r["decision"] == "deny" for r in records)

    monkeypatch.setattr(admin_module, "AUDIT_EXPORT_MAX_ROWS", 2)
    capped = client.get(AUDIT_URL, headers=h(ADMIN, org), params={"action": "ticket.created"})
    assert capped.headers["x-cai-truncated"] == "true"
    assert len(list(csv.DictReader(io.StringIO(capped.content.decode("utf-8-sig"))))) == 2
    with engine.connect() as conn:
        exported = conn.execute(select(audit_events.c.reason_code).where(
            audit_events.c.org_id == org, audit_events.c.event == "audit.exported").order_by(audit_events.c.created_seq)
        ).scalars().all()
    assert exported == ["rows=3", f"rows={len(records)}", "rows=2"]
