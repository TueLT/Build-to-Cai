"""Xóa tổ chức (Spec 113 §3, check B6) trên PostgreSQL dưới RLS + HTTP thật.

- Lên lịch cần `role.manage` ở org gốc và gõ đúng tên; hủy được trong ân hạn; mọi thành viên của tenant (org gốc và mọi
  space) nhận thông báo; audit đủ.
- Job xóa: mọi dòng của tenant ở mọi bảng của database (kể cả bảng append-only), mọi blob, checkpoint LangGraph, gọi
  `forget_org` cho từng org; tenant khác không đổi một dòng nào; bản ghi còn lại không có id người.
- Job chết giữa chừng thì lần sau xong; worker cũ mất lease không ghi được; hết lượt thử thì dừng chờ người vận hành.
- Trigger append-only vẫn chặn mọi DELETE/UPDATE ngoài job xóa.
- Lỗi thu hồi token connector được thử lại theo lịch lùi dần.

Tenant riêng mỗi test (fixture `root`/`two_spaces` của `test_spaces`), dữ liệu tổng hợp, kho blob local của test.
"""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from langgraph.checkpoint.base import empty_checkpoint
from sqlalchemy import insert, select, text, update
from sqlalchemy.exc import DBAPIError

from persistence import org_deletion
from persistence.blobs import default_blob_store
from persistence.checkpoint import postgres_checkpointer
from persistence.org_deletion import (
    CONNECTOR_RETRY_LIMIT, KEPT_TABLES, MAX_ATTEMPTS, PURGE_FAILED, ConnectorForget, claim_deletion,
    retry_connector_forgets, run_purge, run_next_purge,
)
from persistence.schema import (
    audit_events, conversations, decisions, execution_scopes, feedback, notifications, org_deletions,
    org_provider_keys, orgs, principals, proposals, run_config_snapshots, runs, user_sessions,
)
from persistence.tenancy import tenant_scope
from test_spaces import ADMIN, TEACHER_A, TEACHER_B, V1, h, root, template_id, two_spaces  # noqa: F401

pytestmark = pytest.mark.goal("B6")

URL = "/api/v1/org/deletion"


class FakeForget:
    """`forget_org` giả: ghi org đã gọi; `failing` = org trả lỗi ở server `https://mcp.example.test`."""

    def __init__(self, failing: set[str] | None = None) -> None:
        self.calls: list[str] = []
        self.failing = failing or set()

    def __call__(self, org_id: str) -> list[ConnectorForget]:
        self.calls.append(org_id)
        error = "unavailable" if org_id in self.failing else None
        return [ConnectorForget(org_id=org_id, origin="https://mcp.example.test", connector_ids=("google-workspace",),
                                removed=0 if error else 1, revoked=0 if error else 1, error_code=error)]


def drain(engine, store, forget) -> None:
    """Chạy job xóa tới khi hết lịch tới hạn (DB test dùng chung: có thể gặp lịch của test khác, xử lý luôn)."""
    for _ in range(20):
        if run_next_purge(engine, store, forget=forget) is None:
            return
    raise AssertionError("còn lịch xóa tới hạn sau 20 lượt")


# Code xóa dùng `now()` của Postgres; test đặt và so mốc giờ theo cùng đồng hồ đó. Đồng hồ Python có thể lệch đồng hồ DB
# (Docker Postgres trên Windows lệch 0,4–0,9 s), so lẫn hai đồng hồ thì test đỏ ngẫu nhiên.
PAST = text("now() - interval '1 second'")


def db_now(engine) -> datetime:
    with engine.connect() as conn:
        return conn.execute(text("SELECT now()")).scalar_one()


def make_due(engine, org: str) -> None:
    with engine.begin() as conn:
        conn.execute(update(org_deletions).where(org_deletions.c.org_id == org, org_deletions.c.status == "scheduled")
                     .values(scheduled_for=PAST))


def deletion_row(engine, org: str) -> dict:
    with engine.connect() as conn:
        return dict(conn.execute(select(org_deletions).where(org_deletions.c.org_id == org)
                                 .order_by(org_deletions.c.created_seq.desc())).mappings().first())


def seed_activity(engine, database_url, org: str, user: str, mark: str) -> str:
    """Hội thoại, run, đề xuất + quyết định (append-only), snapshot cấu hình run (immutable), góp ý, khóa provider, phiên
    đăng nhập và một checkpoint LangGraph của run, trong `org`."""
    suffix = uuid.uuid4().hex[:8]
    run_id, proposal = f"run-del-{suffix}", f"prop-del-{suffix}"
    with engine.begin() as conn:
        conn.execute(insert(conversations).values(conversation_id=f"conv-del-{suffix}", org_id=org, created_by=user,
                                                  target_agent_id="lead"))
        conn.execute(insert(execution_scopes).values(scope_ref=f"scope-del-{suffix}", org_id=org,
                                                     initiator_user_id=user))
        conn.execute(insert(runs).values(run_id=run_id, org_id=org, initiator_id=user, agent_id="lead",
                                         execution_scope_ref=f"scope-del-{suffix}", conversation_id=f"conv-del-{suffix}",
                                         objective=mark, status="succeeded"))
        conn.execute(insert(proposals).values(
            proposal_id=proposal, revision=1, org_id=org, run_id=run_id, action="email.send", recipient_ref=user,
            approver_ref=user, payload_ref=f"payload-{suffix}", payload={"text": mark}, content_digest="d" * 64,
            expires_at=datetime.now(UTC) + timedelta(days=1)))
        conn.execute(insert(decisions).values(decision_id=f"dec-del-{suffix}", org_id=org, proposal_id=proposal,
                                              revision=1, actor_id=user, choice="approve"))
        conn.execute(insert(run_config_snapshots).values(run_id=run_id, org_id=org, config_version="v1",
                                                         snapshot={"mark": mark}))
        conn.execute(insert(feedback).values(feedback_id=f"fb-{suffix}", org_id=org, principal_id=user,
                                             category="idea", message=mark))
        conn.execute(insert(user_sessions).values(
            session_id=f"ses_{uuid.uuid4().hex}", token_hash=f"tok-{suffix}", org_id=org, principal_id=user,
            auth_method="google", expires_at=datetime.now(UTC) + timedelta(days=1)))
    with postgres_checkpointer(database_url) as saver:
        saver.put({"configurable": {"thread_id": run_id, "checkpoint_ns": ""}}, empty_checkpoint(), {}, {})
    return run_id


def other_tenant(engine, database_url, store) -> dict:
    """Một tenant khác có đủ loại dữ liệu như tenant bị xóa."""
    other = f"org-del-other-{uuid.uuid4().hex[:8]}"
    user = f"u-{other}"
    with engine.begin() as conn:
        conn.execute(insert(orgs).values(org_id=other, name="Tenant khác", created_by="test"))
        conn.execute(insert(principals).values(principal_id=user, org_id=other, kind="user", display_name="Người khác"))
        conn.execute(insert(org_provider_keys).values(
            org_id=other, provider="openai", ciphertext=b"x", wrapped_key=b"x", kms_key_id="kms", key_last4="zz99",
            key_fingerprint="fp", status="active", validated_at=datetime.now(UTC), updated_by=user))
        conn.execute(insert(audit_events).values(event_id=f"evt-{uuid.uuid4().hex}", org_id=other, actor_id=user,
                                                 event="test.other", resource_type="org", resource_id=other,
                                                 decision="allow"))
    run_id = seed_activity(engine, database_url, other, user, f"OTHER-{uuid.uuid4().hex}")
    return {"org": other, "run": run_id, "blob": store.put(other, b"file of the other tenant")}


def org_columns(owner_engine) -> dict[str, list[str]]:
    """Mọi bảng thường của schema public → các cột text có tên chứa `org` (org_id, owner_org_id, source_org_id…)."""
    with owner_engine.connect() as conn:
        rows = conn.execute(text("""
            SELECT c.table_name, c.column_name FROM information_schema.columns c
            JOIN information_schema.tables t ON t.table_schema = c.table_schema AND t.table_name = c.table_name
            WHERE c.table_schema = 'public' AND t.table_type = 'BASE TABLE' AND c.column_name LIKE '%org%'
              AND c.data_type = 'text' ORDER BY 1, 2""")).all()
    out: dict[str, list[str]] = {}
    for table, column in rows:
        out.setdefault(table, []).append(column)
    return out


def rows_of(owner_engine, orgs_: list[str], *, skip: set[str] = frozenset()) -> dict[str, int]:
    """Số dòng có cột org thuộc `orgs_` ở mọi bảng của database (vai trò chủ bảng: không qua RLS)."""
    counts = {}
    with owner_engine.connect() as conn:
        for table, columns in org_columns(owner_engine).items():
            if table in skip:
                continue
            where = " OR ".join(f'"{column}" = ANY(:orgs)' for column in columns)
            count = conn.execute(text(f'SELECT count(*) FROM "{table}" WHERE {where}'), {"orgs": orgs_}).scalar()
            if count:
                counts[table] = count
    return counts


def checkpoint_count(owner_engine, run_ids: list[str]) -> int:
    with owner_engine.connect() as conn:
        return conn.execute(text("SELECT count(*) FROM checkpoints WHERE thread_id = ANY(:ids)"), {"ids": run_ids}).scalar()


def test_root_owner_schedules_cancels_and_every_member_is_told(two_spaces, engine):
    client, org, spaces = two_spaces
    space_ids = [space["org_id"] for space in spaces]
    with engine.connect() as conn:
        name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == org)).scalar_one()

    view = client.get(URL, headers=h(ADMIN, org)).json()
    assert view == {"status": "none", "scheduled_for": None, "requested_by": None, "requested_by_name": None,
                    "requested_at": None, "org_name": name, "grace_days": 14}
    # Chỉ chủ org gốc; từ một space thì 403 `root_org_only`.
    for principal in (TEACHER_A, TEACHER_B):
        assert client.get(URL, headers=h(principal, org)).status_code == 403
        assert client.post(URL, headers=h(principal, org), json={"confirm_org_name": name}).status_code == 403
    from_space = client.post(URL, headers=h(TEACHER_A, space_ids[0]), json={"confirm_org_name": name})
    assert from_space.status_code == 403 and from_space.json()["code"] == "root_org_only"
    # Spec 140 §8e (E2): giảng viên A chọn tiếng Anh ở org gốc (ở các space vẫn chưa chọn).
    english = client.put("/api/v1/me/preferences", headers=h(TEACHER_A, org) | {"Idempotency-Key": "j6-locale"},
                         json={"expected_version": 0, "locale": "en"})
    assert english.status_code == 200, english.text

    # Sai tên (kể cả khác hoa thường) → 422; khoảng trắng hai đầu được bỏ.
    for wrong in ("tên khác", name.upper() if name.upper() != name else name.lower()):
        rejected = client.post(URL, headers=h(ADMIN, org), json={"confirm_org_name": wrong})
        assert rejected.status_code == 422 and rejected.json()["code"] == "confirm_name_mismatch"
    scheduled = client.post(URL, headers=h(ADMIN, org), json={"confirm_org_name": f"  {name} "})
    assert scheduled.status_code == 202, scheduled.text
    body = scheduled.json()
    assert (body["status"], body["requested_by"], body["requested_by_name"]) == ("scheduled", ADMIN, "Quản trị trường")
    assert datetime.fromisoformat(body["scheduled_for"]) - datetime.fromisoformat(body["requested_at"]) \
        == timedelta(days=14)
    again = client.post(URL, headers=h(ADMIN, org), json={"confirm_org_name": name})
    assert again.status_code == 409 and again.json()["code"] == "deletion_scheduled"
    assert client.get(URL, headers=h(ADMIN, org)).json()["status"] == "scheduled"
    # Đang có lịch vẫn xuất được dữ liệu.
    assert client.post("/api/v1/org/exports", headers=h(ADMIN, org)).status_code == 202

    row = deletion_row(engine, org)
    assert row["org_ids"] == [org, *sorted(space_ids)]
    with engine.connect() as conn:
        told = conn.execute(select(notifications.c.org_id, notifications.c.recipient_id, notifications.c.target_ref,
                                   notifications.c.summary)
                            .where(notifications.c.kind == "org.deletion_scheduled",
                                   notifications.c.org_id.in_([org, *space_ids]))).all()
        members = conn.execute(select(principals.c.org_id, principals.c.principal_id).where(
            principals.c.org_id.in_([org, *space_ids]), principals.c.kind == "user",
            principals.c.status == "active")).all()
    assert sorted((n.org_id, n.recipient_id) for n in told) == sorted((m.org_id, m.principal_id) for m in members)
    assert {n.target_ref for n in told} == {org}
    # Giảng viên A ở org gốc và cả hai space: một thông báo ở mỗi org.
    assert sorted(n.org_id for n in told if n.recipient_id == TEACHER_A) == sorted([org, *space_ids])
    # Mỗi người đọc theo ngôn ngữ tài khoản của mình ở org đó; ngày tiếng Anh viết năm-tháng-ngày.
    when = datetime.fromisoformat(body["scheduled_for"])
    summaries = {(n.org_id, n.recipient_id): n.summary for n in told}
    assert summaries[(org, TEACHER_A)] == (
        f"Your organization will be permanently deleted on {when:%Y-%m-%d %H:%M} UTC, with every space, conversation "
        "and file. Save the data you need before then. An administrator can cancel the deletion in Settings › Data.")
    assert summaries[(org, ADMIN)].startswith(f"Tổ chức sẽ bị xóa vĩnh viễn vào {when:%d/%m/%Y %H:%M} UTC,")
    assert summaries[(space_ids[0], TEACHER_A)].startswith("Tổ chức sẽ bị xóa vĩnh viễn vào ")

    cancelled = client.delete(URL, headers=h(ADMIN, org))
    assert cancelled.status_code == 204, cancelled.text
    assert client.get(URL, headers=h(ADMIN, org)).json()["status"] == "none"
    twice = client.delete(URL, headers=h(ADMIN, org))
    assert twice.status_code == 409 and twice.json()["code"] == "no_deletion_scheduled"
    row = deletion_row(engine, org)
    assert (row["status"], row["cancelled_by"]) == ("cancelled", ADMIN)
    with engine.connect() as conn:
        cancelled_notes = conn.execute(select(notifications.c.org_id, notifications.c.recipient_id,
                                              notifications.c.summary).where(
            notifications.c.kind == "org.deletion_cancelled", notifications.c.org_id.in_([org, *space_ids]))).all()
        events = conn.execute(select(audit_events.c.event).where(
            audit_events.c.org_id == org, audit_events.c.event.like("org.deletion_%"))
            .order_by(audit_events.c.created_seq)).scalars().all()
    assert len(cancelled_notes) == len(members)
    cancelled_texts = {(n.org_id, n.recipient_id): n.summary for n in cancelled_notes}
    assert cancelled_texts[(org, TEACHER_A)] == ("The organization's deletion was cancelled. The organization and its "
                                                 "data are kept.")
    assert cancelled_texts[(org, ADMIN)] == "Lịch xóa tổ chức đã được hủy. Tổ chức và dữ liệu được giữ nguyên."
    assert events == ["org.deletion_scheduled", "org.deletion_cancelled"]
    # Hủy xong lên lịch lại được.
    assert client.post(URL, headers=h(ADMIN, org), json={"confirm_org_name": name}).status_code == 202


def test_purge_removes_every_tenant_row_blob_and_checkpoint_and_no_other_tenant_row(
        two_spaces, engine, owner_engine, database_url):
    client, org, spaces = two_spaces
    store = default_blob_store()
    other = other_tenant(engine, database_url, store)
    other_before = rows_of(owner_engine, [other["org"]])
    with engine.connect() as conn:
        name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == org)).scalar_one()
    run_ids = [seed_activity(engine, database_url, org, ADMIN, "ROOT")]
    run_ids += [seed_activity(engine, database_url, space["org_id"], TEACHER_A, "SPACE") for space in spaces]
    blobs = {space["org_id"]: store.put(space["org_id"], b"space file") for space in spaces} | {org: store.put(org, b"x")}
    with engine.begin() as conn:
        conn.execute(insert(org_provider_keys).values(
            org_id=org, provider="anthropic", ciphertext=b"x", wrapped_key=b"x", kms_key_id="kms", key_last4="aa11",
            key_fingerprint="fp", status="active", validated_at=datetime.now(UTC), updated_by=ADMIN))

    # Một lịch đã hủy trước đó: sau khi xóa, nó cũng không còn id người.
    assert client.post(URL, headers=h(ADMIN, org), json={"confirm_org_name": name}).status_code == 202
    assert client.delete(URL, headers=h(ADMIN, org)).status_code == 204
    assert client.post(URL, headers=h(ADMIN, org), json={"confirm_org_name": name}).status_code == 202
    # Space tạo trong ân hạn cũng bị xóa.
    late = client.post(V1, headers=h(ADMIN, org), json={"name": "Lớp mở muộn", "template_id": template_id(engine, org),
                                                         "slot_values": {"kho": "folder-late"}, "members": []})
    assert late.status_code == 201, late.text
    tenant = [org, *sorted([space["org_id"] for space in spaces] + [late.json()["org_id"]])]
    before = rows_of(owner_engine, tenant)
    for table in ("audit_events", "decisions", "run_config_snapshots", "template_versions", "template_defs",
                  "principals", "user_sessions", "feedback", "org_provider_keys", "notifications", "orgs"):
        assert before.get(table), table
    assert checkpoint_count(owner_engine, run_ids) == len(run_ids)

    # Chưa tới hạn: job không làm gì với tenant này.
    forget = FakeForget()
    drain(engine, store, forget)
    assert deletion_row(engine, org)["status"] == "scheduled" and org not in forget.calls

    make_due(engine, org)
    drain(engine, store, forget)
    row = deletion_row(engine, org)
    assert row["status"] == "purged" and row["attempts"] == 1 and row["error_code"] is None
    assert (row["requested_by"], row["cancelled_by"]) == (None, None)
    with owner_engine.connect() as conn:
        tombstones = conn.execute(select(org_deletions.c.status, org_deletions.c.requested_by, org_deletions.c.cancelled_by)
                                  .where(org_deletions.c.org_id == org).order_by(org_deletions.c.created_seq)).all()
    assert [tuple(t) for t in tombstones] == [("cancelled", None, None), ("purged", None, None)]
    assert row["org_ids"] == tenant
    assert row["summary"]["orgs"] == tenant and row["summary"]["org_rows"] == len(tenant)
    assert row["summary"]["checkpoints"] == len(run_ids) and row["summary"]["blobs"] >= len(blobs)
    assert row["connectors_pending"] is False
    assert sorted(item["org_id"] for item in row["connectors"]) == tenant
    assert [c for c in forget.calls if c in tenant] == tenant

    # Không còn dòng nào của tenant ở bất kỳ bảng nào (trừ bản ghi xóa và sổ chi phí); không blob, không checkpoint.
    assert rows_of(owner_engine, tenant, skip=set(KEPT_TABLES)) == {}
    assert checkpoint_count(owner_engine, run_ids) == 0
    assert all(list(store.iter_digests(item)) == [] for item in tenant)
    # Tenant khác không đổi một dòng nào; blob và checkpoint của nó còn.
    assert rows_of(owner_engine, [other["org"]]) == other_before
    assert store.exists(other["org"], other["blob"])
    assert checkpoint_count(owner_engine, [other["run"]]) == 1
    # Bản ghi còn lại không có id người.
    with owner_engine.connect() as conn:
        tombstone = conn.execute(text("SELECT row_to_json(d)::text FROM org_deletions d WHERE deletion_id = :id"),
                                 {"id": row["deletion_id"]}).scalar()
    assert ADMIN not in tombstone and TEACHER_A not in tombstone
    # Người của tenant không vào được nữa.
    assert client.get(URL, headers=h(ADMIN, org)).status_code in (401, 403)


def test_purge_survives_a_crash_and_a_dead_worker_and_stops_after_max_attempts(root, engine, owner_engine, database_url,
                                                                               monkeypatch):
    client, org = root
    store = default_blob_store()
    with engine.connect() as conn:
        name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == org)).scalar_one()
    run_id = seed_activity(engine, database_url, org, ADMIN, "CRASH")
    store.put(org, b"blob before crash")
    assert client.post(URL, headers=h(ADMIN, org), json={"confirm_org_name": name}).status_code == 202
    make_due(engine, org)
    forget = FakeForget()

    def claim_mine():
        for _ in range(20):
            claimed = claim_deletion(engine)
            assert claimed is not None
            if claimed.org_id == org:
                return claimed
            run_purge(engine, store, claimed, forget=forget)
        raise AssertionError("không nhận được lịch xóa của test")

    def expire_lease():
        with engine.begin() as conn:
            conn.execute(update(org_deletions).where(org_deletions.c.org_id == org, org_deletions.c.status == "purging")
                         .values(lease_until=PAST))

    # Lượt 1 chết sau khi đã xóa dòng, trước khi xóa blob: lần sau làm lại và xong.
    def crash(*_args):
        raise RuntimeError("worker chết giữa chừng")

    monkeypatch.setattr(org_deletion, "_delete_blobs", crash)
    first = claim_mine()
    assert run_purge(engine, store, first, forget=forget) == "error"
    row = deletion_row(engine, org)
    assert (row["status"], row["error_code"]) == ("purging", "RuntimeError")
    assert row["lease_until"] > db_now(engine)  # chờ RETRY_DELAY rồi mới nhận lại
    monkeypatch.undo()

    # Worker 2 nhận lại sau lease; worker 2 "chết", worker 3 nhận lại và worker 2 không ghi được gì nữa.
    expire_lease()
    second = claim_mine()
    expire_lease()
    third = claim_mine()
    assert (first.attempts, second.attempts, third.attempts) == (1, 2, 3)
    assert run_purge(engine, store, second, forget=forget) == "lease_lost"
    assert run_purge(engine, store, third, forget=forget) == "purged"
    row = deletion_row(engine, org)
    assert (row["status"], row["attempts"], row["error_code"]) == ("purged", 3, None)
    assert rows_of(owner_engine, [org], skip=set(KEPT_TABLES)) == {}
    assert checkpoint_count(owner_engine, [run_id]) == 0 and list(store.iter_digests(org)) == []

    # Lịch hết lượt thử: không nhận nữa, `purge_failed`, chờ người vận hành.
    stuck = f"org-del-stuck-{uuid.uuid4().hex[:8]}"
    with engine.begin() as conn:
        conn.execute(insert(orgs).values(org_id=stuck, name="Kẹt", created_by="test"))
        conn.execute(insert(org_deletions).values(
            deletion_id=f"del_{uuid.uuid4().hex}", org_id=stuck, org_ids=[stuck], status="purging",
            scheduled_for=text("now() - interval '1 day'"), attempts=MAX_ATTEMPTS - 1, lease_until=PAST))
    monkeypatch.setattr(org_deletion, "_delete_blobs", crash)
    for _ in range(20):
        claimed = claim_deletion(engine)
        if claimed is None:
            break
        run_purge(engine, store, claimed, forget=forget)
    monkeypatch.undo()
    stuck_row = deletion_row(engine, stuck)
    assert (stuck_row["status"], stuck_row["attempts"], stuck_row["error_code"]) == ("purging", MAX_ATTEMPTS,
                                                                                     PURGE_FAILED)
    with engine.begin() as conn:
        conn.execute(update(org_deletions).where(org_deletions.c.org_id == stuck).values(lease_until=PAST))
    claimed = claim_deletion(engine)
    assert claimed is None or claimed.org_id != stuck


def test_append_only_tables_still_refuse_changes_outside_the_purge(root, engine):
    _client, org = root
    with engine.begin() as conn:
        conn.execute(insert(audit_events).values(event_id=f"evt-{uuid.uuid4().hex}", org_id=org, actor_id=ADMIN,
                                                 event="test.keep", resource_type="org", resource_id=org,
                                                 decision="allow"))

    def attempt(statement: str, purge_org: str | None) -> None:
        with tenant_scope(org), engine.begin() as conn:
            if purge_org:
                conn.execute(text("SELECT set_config('cai.purge_org', :o, true)"), {"o": purge_org})
            conn.execute(text(statement), {"org": org})

    # Không có lịch `purging`: đặt `cai.purge_org` cũng không xóa được.
    for purge_org in (None, org):
        with pytest.raises(DBAPIError, match="audit_events is append-only"):
            attempt("DELETE FROM audit_events WHERE org_id = :org", purge_org)
        with pytest.raises(DBAPIError, match="template_versions is immutable"):
            attempt("DELETE FROM template_versions WHERE org_id = :org", purge_org)
    # Có lịch `purging` nhưng không đặt `cai.purge_org`: vẫn bị chặn; UPDATE luôn bị chặn.
    with engine.begin() as conn:
        conn.execute(insert(org_deletions).values(
            deletion_id=f"del_{uuid.uuid4().hex}", org_id=org, org_ids=[org], status="purging",
            scheduled_for=text("now()"), lease_until=text("now() + interval '1 hour'"), attempts=1))
    with pytest.raises(DBAPIError, match="audit_events is append-only"):
        attempt("DELETE FROM audit_events WHERE org_id = :org", None)
    with pytest.raises(DBAPIError, match="audit_events is append-only"):
        attempt("UPDATE audit_events SET event = 'x' WHERE org_id = :org", org)
    with pytest.raises(DBAPIError, match="template_defs is immutable"):
        attempt("UPDATE template_defs SET template_id = template_id WHERE owner_org_id = :org", org)
    # Đặt `cai.purge_org` cho một org khác: không xóa được dòng của org này.
    with pytest.raises(DBAPIError, match="audit_events is append-only"):
        attempt("DELETE FROM audit_events WHERE org_id = :org", "org-khac")
    with engine.begin() as conn:
        conn.execute(update(org_deletions).where(org_deletions.c.org_id == org).values(status="purged"))


def test_connector_forget_errors_are_retried_with_backoff_then_given_up(root, engine, monkeypatch):
    client, org = root
    store = default_blob_store()
    with engine.connect() as conn:
        name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == org)).scalar_one()
    assert client.post(URL, headers=h(ADMIN, org), json={"confirm_org_name": name}).status_code == 202
    make_due(engine, org)
    drain(engine, store, FakeForget(failing={org}))
    row = deletion_row(engine, org)
    assert row["status"] == "purged" and row["summary"]["connector_errors"] == 1
    assert row["connectors_pending"] is True and row["connectors"][0]["error_code"] == "unavailable"
    assert timedelta(minutes=59) < row["connectors_next_at"] - db_now(engine) <= timedelta(hours=1)

    def make_retry_due():
        with engine.begin() as conn:
            conn.execute(update(org_deletions).where(org_deletions.c.deletion_id == row["deletion_id"]).values(
                connectors_next_at=PAST))

    # Server vẫn lỗi: lùi 2 giờ; rồi server trở lại: hết việc.
    make_retry_due()
    still = FakeForget(failing={org})
    assert retry_connector_forgets(engine, forget=still) >= 1 and org in still.calls
    after = deletion_row(engine, org)
    assert after["connectors_pending"] is True and after["connectors_attempts"] == 1
    assert timedelta(hours=1, minutes=59) < after["connectors_next_at"] - db_now(engine) <= timedelta(hours=2)
    make_retry_due()
    retry_connector_forgets(engine, forget=FakeForget())
    done = deletion_row(engine, org)
    assert (done["connectors_pending"], done["connectors_next_at"], done["connectors_attempts"]) == (False, None, 2)
    assert [item["error_code"] for item in done["connectors"]] == [None]

    # Hết `CONNECTOR_RETRY_LIMIT` lần: thôi thử, lỗi giữ trong bản ghi.
    with engine.begin() as conn:
        conn.execute(update(org_deletions).where(org_deletions.c.deletion_id == row["deletion_id"]).values(
            connectors=row["connectors"], connectors_pending=True, connectors_attempts=CONNECTOR_RETRY_LIMIT - 1,
            connectors_next_at=PAST))
    retry_connector_forgets(engine, forget=FakeForget(failing={org}))
    given_up = deletion_row(engine, org)
    assert (given_up["connectors_pending"], given_up["connectors_attempts"]) == (False, CONNECTOR_RETRY_LIMIT)
    assert given_up["connectors"][0]["error_code"] == "unavailable"


def test_operator_cli_schedules_expedites_cancels_and_retries(root, engine, database_url, monkeypatch, capsys):
    from task_services import org_deletion_admin

    client, org = root
    monkeypatch.setenv("CAI_ADMIN_DATABASE_URL", database_url)
    with engine.connect() as conn:
        name = conn.execute(select(orgs.c.name).where(orgs.c.org_id == org)).scalar_one()
    assert org_deletion_admin.main(["schedule", "--org", org, "--confirm-name", "sai tên"]) == 2
    assert org_deletion_admin.main(["schedule", "--org", org, "--confirm-name", name]) == 0
    assert client.get(URL, headers=h(ADMIN, org)).json()["requested_by"] == "cli:owner"
    assert org_deletion_admin.main(["retry", "--org", org]) == 1
    assert org_deletion_admin.main(["expedite", "--org", org]) == 0
    assert deletion_row(engine, org)["scheduled_for"] <= db_now(engine)
    assert org_deletion_admin.main(["list", "--json"]) == 0
    assert org in capsys.readouterr().out
    assert org_deletion_admin.main(["cancel", "--org", org]) == 0
    assert org_deletion_admin.main(["cancel", "--org", org]) == 1
    with engine.connect() as conn:
        events = conn.execute(select(audit_events.c.event, audit_events.c.actor_id).where(
            audit_events.c.org_id == org, audit_events.c.event.like("org.deletion_%"))
            .order_by(audit_events.c.created_seq)).all()
    assert events == [("org.deletion_scheduled", "cli:owner"), ("org.deletion_expedited", "cli:owner"),
                      ("org.deletion_cancelled", "cli:owner")]
