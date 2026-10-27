import json
import shutil

import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from agents.snapshot import RuntimeSnapshot, TemplatePin
from domain.canonical import content_digest
from harness.runtime.types import ChildResult, ToolCallError, ToolCallResult
from persistence.run_configs import load_snapshot
from template.loader import template_content, template_digest, template_from_content
from tests.template_fixtures import load_template_dir
from template.runtime import TemplateAgentRegistry
from tests.db_support import alembic_config_for, derived_database_url, ensure_database, migrated_engine
from tests.template_fixtures import FIXTURE_TEMPLATES, REPO


# Test ở đây downgrade/upgrade schema nên dùng database riêng `<db test>_migrations` (dựng mới mỗi phiên): không phụ
# thuộc dữ liệu file test khác để lại (vd request `failed` chặn downgrade) dù chạy theo thứ tự nào (pytest-xdist).
@pytest.fixture(scope="module")
def migrations_url(database_url):
    url = derived_database_url(database_url, "migrations")
    ensure_database(url)
    return url


@pytest.fixture(scope="module")
def engine(migrations_url):
    engine = migrated_engine(migrations_url)
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def alembic_config(migrations_url):
    return alembic_config_for(migrations_url)


def test_migration_matches_schema_metadata(engine, alembic_config):
    command.check(alembic_config)  # raise nếu schema.py lệch migration


def test_pgvector_extension_installed(engine):
    with engine.connect() as conn:
        assert conn.execute(text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")).scalar()


def test_decisions_are_append_only(engine):
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO conversations VALUES ('c-ao', 'org-ao', 'u', 'a', now(), 0)"))
        conn.execute(
            text(
                "INSERT INTO principals (principal_id, org_id, kind, display_name)"
                " VALUES ('u', 'org-ao', 'user', 'u')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO execution_scopes (scope_ref, org_id, initiator_user_id)"
                " VALUES ('s', 'org-ao', 'u')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO runs (run_id, org_id, initiator_id, agent_id, execution_scope_ref, objective, status)"
                " VALUES ('run-ao', 'org-ao', 'u', 'a', 's', 'o', 'waiting_human')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO proposals (proposal_id, revision, org_id, run_id, action, recipient_ref, approver_ref,"
                " payload_ref, payload, content_digest, expires_at)"
                " VALUES ('p-ao', 1, 'org-ao', 'run-ao', 'assign_task', 'hr', 'ops', 'p-ao/r1', '{}', 'd',"
                " now() + interval '1 hour')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO decisions (decision_id, org_id, proposal_id, revision, actor_id, choice)"
                " VALUES ('d-ao', 'org-ao', 'p-ao', 1, 'ops', 'approve')"
            )
        )
    for statement in ("UPDATE decisions SET choice = 'reject' WHERE decision_id = 'd-ao'",
                      "DELETE FROM decisions WHERE decision_id = 'd-ao'"):
        with pytest.raises(DBAPIError, match="append-only"):
            with engine.begin() as conn:
                conn.execute(text(statement))


def test_links_across_org_are_rejected(engine):
    with pytest.raises(DBAPIError, match="foreign key"):
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO conversations VALUES ('c-org-a', 'org-a', 'u', 'a', now(), 0)"))
            conn.execute(
                text(
                    "INSERT INTO messages (message_id, org_id, conversation_id, sequence, author_ref, text)"
                    " VALUES ('m-org-b', 'org-b', 'c-org-a', 1, 'u', 'x')"
                )
            )


def test_0013_backfills_effect_type_from_proposal(engine, alembic_config):
    """Row effect tạo trước 0013 nhận effect_type = action của đúng proposal/revision (Spec 009 §9)."""
    command.downgrade(alembic_config, "0012")
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO principals (principal_id, org_id, kind, display_name) VALUES ('u13', 'org-13', 'user', 'u')"))
            conn.execute(text("INSERT INTO execution_scopes (scope_ref, org_id, initiator_user_id) VALUES ('s13', 'org-13', 'u13')"))
            conn.execute(text("INSERT INTO runs (run_id, org_id, initiator_id, agent_id, execution_scope_ref, objective, status)"
                              " VALUES ('run-13', 'org-13', 'u13', 'a', 's13', 'o', 'succeeded')"))
            conn.execute(text("INSERT INTO proposals (proposal_id, revision, org_id, run_id, action, recipient_ref, approver_ref,"
                              " payload_ref, payload, content_digest, expires_at)"
                              " VALUES ('p-13', 1, 'org-13', 'run-13', 'assign_task', 'r', 'u13', 'p-13/r1', '{}', 'd',"
                              " now() + interval '1 hour')"))
            conn.execute(text("INSERT INTO effects (effect_key, org_id, handoff_id, proposal_id, proposal_revision,"
                              " requester_id, run_id, payload_digest) VALUES ('e-13', 'org-13', 'h-13', 'p-13', 1, 'u13', 'run-13', 'd')"))
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert conn.execute(text("SELECT effect_type FROM effects WHERE effect_key = 'e-13'")).scalar_one() == "assign_task"
        assert conn.execute(text("SELECT recipient_candidates FROM proposals WHERE proposal_id = 'p-13'")).scalar_one() == []


def test_0020_numbers_existing_runs_proposals_and_audit(engine, alembic_config):
    """Row tạo trước 0020 nhận `created_seq` (run/proposal theo created_at); row mới nhận số lớn hơn (Spec 013)."""
    command.downgrade(alembic_config, "0019")
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO principals (principal_id, org_id, kind, display_name) VALUES ('u20', 'org-20', 'user', 'u')"))
            conn.execute(text("INSERT INTO execution_scopes (scope_ref, org_id, initiator_user_id) VALUES ('s20', 'org-20', 'u20')"))
            for run_id, age in (("run-20-new", "1 minute"), ("run-20-old", "2 hours")):
                conn.execute(text("INSERT INTO runs (run_id, org_id, initiator_id, agent_id, execution_scope_ref, objective,"
                                  f" status, created_at) VALUES ('{run_id}', 'org-20', 'u20', 'a', 's20', 'o', 'succeeded',"
                                  f" now() - interval '{age}')"))
            conn.execute(text("INSERT INTO proposals (proposal_id, revision, org_id, run_id, action, recipient_ref, approver_ref,"
                              " payload_ref, payload, content_digest, expires_at)"
                              " VALUES ('p-20', 1, 'org-20', 'run-20-old', 'assign_task', 'r', 'u20', 'p-20/r1', '{}', 'd',"
                              " now() + interval '1 hour')"))
            conn.execute(text("INSERT INTO audit_events (event_id, org_id, actor_id, event, resource_type, resource_id, decision)"
                              " VALUES ('audit-20', 'org-20', 'u20', 'authorization:admin.view', 'admin', 'org-20', 'allow')"))
    finally:
        command.upgrade(alembic_config, "head")
    with engine.begin() as conn:
        old, new = (conn.execute(text(f"SELECT created_seq FROM runs WHERE run_id = '{run_id}'")).scalar_one()
                    for run_id in ("run-20-old", "run-20-new"))
        assert old < new
        assert conn.execute(text("SELECT created_seq FROM proposals WHERE proposal_id = 'p-20'")).scalar_one() is not None
        existing = conn.execute(text("SELECT created_seq FROM audit_events WHERE event_id = 'audit-20'")).scalar_one()
        conn.execute(text("INSERT INTO runs (run_id, org_id, initiator_id, agent_id, execution_scope_ref, objective, status)"
                          " VALUES ('run-20-after', 'org-20', 'u20', 'a', 's20', 'o', 'queued')"))
        conn.execute(text("INSERT INTO audit_events (event_id, org_id, actor_id, event, resource_type, resource_id, decision)"
                          " VALUES ('audit-20-after', 'org-20', 'u20', 'authorization:admin.view', 'admin', 'org-20', 'deny')"))
        after = conn.execute(text("SELECT created_seq FROM runs WHERE run_id = 'run-20-after'")).scalar_one()
        audit_after = conn.execute(text("SELECT created_seq FROM audit_events WHERE event_id = 'audit-20-after'")).scalar_one()
    assert after > new and audit_after > existing


def test_0035_backfills_keyword_index_for_existing_chunks_and_downgrades(engine, alembic_config):
    """Chunk ingest trước 0036 có `search_vector` ngay sau migrate (cột generated), không cần ingest lại."""
    command.downgrade(alembic_config, "0035")
    try:
        with engine.begin() as conn:
            assert conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'knowledge_chunks'"
                                     " AND column_name = 'search_vector'")).scalar_one() == 0
            conn.execute(text(
                "INSERT INTO knowledge_chunks (org_id, corpus_id, chunk_id, document_id, source_version, passage_locator,"
                " content, content_hash, source_ref_json, embedding, embedding_config_version, index_generation)"
                " VALUES ('org-35', 'kb-35', 'c1', 'd1', 'v1', 'Quy định > Khóa pháp lý', 'Xe MP007 bị khóa pháp lý',"
                " 'h', '{}'::jsonb, array_fill(0.1::real, ARRAY[1536])::vector, 'e1', 'g1')"))
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        matched = conn.execute(text(
            "SELECT chunk_id FROM knowledge_chunks WHERE org_id = 'org-35'"
            " AND search_vector @@ to_tsquery('simple', 'khoa & phap & ly & mp007')")).scalars().all()
    assert matched == ["c1"]


def test_0041_and_0042_upgrade_and_downgrade(engine, alembic_config):
    """Spec 050 (0041: handle nguồn theo hội thoại) và Spec 052 (0042: run_files tự mô tả, memo tool) lên/xuống."""

    def exists(conn, table: str, column: str | None = None) -> bool:
        if column is None:
            return conn.execute(text("SELECT to_regclass(:name) IS NOT NULL"), {"name": table}).scalar_one()
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = :table"
                                      " AND column_name = :column"), {"table": table, "column": column}).scalar_one())

    command.downgrade(alembic_config, "0040")
    try:
        with engine.connect() as conn:
            assert not exists(conn, "conversation_source_handles") and not exists(conn, "tool_call_memos")
            assert not exists(conn, "run_files", "args") and not exists(conn, "run_files", "reused_from")
        command.upgrade(alembic_config, "0041")
        with engine.connect() as conn:
            assert exists(conn, "conversation_source_handles") and not exists(conn, "tool_call_memos")
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert exists(conn, "tool_call_memos") and exists(conn, "run_files", "meta")


def test_0043_message_report_upgrade_and_downgrade(engine, alembic_config):
    """Spec 054 §4 (0043): `messages.report` (observation/giả thuyết/giới hạn dạng cấu trúc) lên/xuống."""

    def has_report(conn) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'messages'"
                                      " AND column_name = 'report'")).scalar_one())

    command.downgrade(alembic_config, "0042")
    try:
        with engine.connect() as conn:
            assert not has_report(conn)
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert has_report(conn)

def test_0044_user_approval_mode_upgrade_and_downgrade(engine, alembic_config):
    """Spec 054 (0044): `user_preferences`, `turn_requests.approval_mode` (dòng cũ = `plan_first`, mặc định mới = `auto`),
    công tắc org và version của kế hoạch; lên/xuống."""

    def column(conn, table: str, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = :table"
                                      " AND column_name = :name"), {"table": table, "name": name}).scalar_one())

    command.downgrade(alembic_config, "0042")
    try:
        with engine.begin() as conn:
            assert not column(conn, "turn_requests", "approval_mode")
            assert conn.execute(text("SELECT to_regclass('user_preferences')")).scalar_one() is None
            conn.execute(text("INSERT INTO conversations (conversation_id, org_id, created_by, target_agent_id)"
                              " VALUES ('c-44', 'org-44', 'u-44', 'a-44')"))
            conn.execute(text("INSERT INTO messages (message_id, org_id, conversation_id, sequence, author_ref, text)"
                              " VALUES ('m-44', 'org-44', 'c-44', 1, 'u-44', 'tổng hợp')"))
            conn.execute(text("INSERT INTO turn_requests (request_id, org_id, conversation_id, requester_id,"
                              " enqueue_sequence, message_id, target_agent_id, status)"
                              " VALUES ('r-44-old', 'org-44', 'c-44', 'u-44', 1, 'm-44', 'a-44', 'finished')"))
        command.upgrade(alembic_config, "0044")
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO turn_requests (request_id, org_id, conversation_id, requester_id,"
                              " enqueue_sequence, message_id, target_agent_id, status)"
                              " VALUES ('r-44-new', 'org-44', 'c-44', 'u-44', 2, 'm-44', 'a-44', 'finished')"))
            modes = dict(conn.execute(text("SELECT request_id, approval_mode FROM turn_requests"
                                           " WHERE org_id = 'org-44'")).all())
            assert modes == {"r-44-old": "plan_first", "r-44-new": "auto"}
            assert column(conn, "org_model_settings", "auto_mode_disabled") and column(conn, "run_plans", "version")
        with pytest.raises(DBAPIError):
            with engine.begin() as conn:
                conn.execute(text("UPDATE turn_requests SET approval_mode = 'manual' WHERE request_id = 'r-44-new'"))
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM turn_requests WHERE org_id = 'org-44'"))
            conn.execute(text("DELETE FROM messages WHERE org_id = 'org-44'"))
            conn.execute(text("DELETE FROM conversations WHERE org_id = 'org-44'"))
        command.upgrade(alembic_config, "head")


def test_0045_approval_classifier_upgrade_and_downgrade(engine, alembic_config):
    """Spec 054 slice 3 (0045: `proposals.auto_review`, `decisions.on_behalf_of`, bộ đếm chặn của request) lên/xuống."""

    def column(conn, table: str, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = :table"
                                      " AND column_name = :column"), {"table": table, "column": name}).scalar_one())

    added = [("proposals", "auto_review"), ("decisions", "on_behalf_of"), ("turn_requests", "auto_review_blocks"),
             ("turn_requests", "auto_review_consecutive_blocks")]
    command.downgrade(alembic_config, "0044")
    try:
        with engine.connect() as conn:
            assert not any(column(conn, table, name) for table, name in added)
            assert column(conn, "turn_requests", "approval_mode")  # 0044 (stub slice 2) còn nguyên
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert all(column(conn, table, name) for table, name in added)


def test_0046_message_addressed_to_upgrade_and_downgrade(engine, alembic_config):
    """Spec 055 §2 (0046: `messages.addressed_to`, mặc định `[]`) lên/xuống."""

    def column(conn) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'messages'"
                                      " AND column_name = 'addressed_to'")).scalar_one())

    command.downgrade(alembic_config, "0045")
    try:
        with engine.connect() as conn:
            assert not column(conn)
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert column(conn)


def test_0047_run_guidance_stop_requester_queue_upgrade_and_downgrade(engine, alembic_config):
    """Spec 055 §4 slice 2 (0047: index active theo requester, `runs.guidance_revision`/`stop_requested_at`,
    `messages.source_message_id`) lên/xuống."""

    def column(conn, table: str, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = :table"
                                      " AND column_name = :column"), {"table": table, "column": name}).scalar_one())

    def index(conn, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM pg_indexes WHERE indexname = :name"),
                                 {"name": name}).scalar_one())

    added = [("runs", "guidance_revision"), ("runs", "stop_requested_at"), ("messages", "source_message_id")]
    command.downgrade(alembic_config, "0046")
    try:
        with engine.connect() as conn:
            assert not any(column(conn, table, name) for table, name in added)
            assert index(conn, "uq_turn_requests_one_active_per_conversation")
            assert not index(conn, "uq_turn_requests_one_active_per_requester")
            assert column(conn, "messages", "addressed_to")  # 0046 còn nguyên
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert all(column(conn, table, name) for table, name in added)
        # Spec 062 §4 (0058) thay unique index một-request-active bằng index thường (trần kiểm ở claim).
        assert index(conn, "ix_turn_requests_active_per_requester")
        assert not index(conn, "uq_turn_requests_one_active_per_requester")
        assert not index(conn, "uq_turn_requests_one_active_per_conversation")


def test_0058_parallel_requests_task_number_upgrade_and_downgrade(engine, alembic_config):
    """Spec 062 §4 (0058): bỏ unique index một-request-active mỗi requester, thêm `turn_requests.task_number`; lên/xuống."""

    def column(conn) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'turn_requests'"
                                      " AND column_name = 'task_number'")).scalar_one())

    def index(conn, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM pg_indexes WHERE indexname = :name"),
                                 {"name": name}).scalar_one())

    command.downgrade(alembic_config, "0057")
    try:
        with engine.connect() as conn:
            assert not column(conn)
            assert index(conn, "uq_turn_requests_one_active_per_requester")
            assert not index(conn, "ix_turn_requests_active_per_requester")
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert column(conn)
        assert index(conn, "ix_turn_requests_active_per_requester")
        assert not index(conn, "uq_turn_requests_one_active_per_requester")


def test_0059_file_bytes_in_blob_store_upgrade_and_downgrade(engine, alembic_config):
    """Spec 064 (0059): bỏ check `content`/`reused_from` của `run_files`, thêm index (org, digest); lên/xuống."""

    def constraint(conn) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM pg_constraint WHERE conname = "
                                      "'ck_run_files_content_or_reused'")).scalar_one())

    def index(conn, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM pg_indexes WHERE indexname = :name"),
                                 {"name": name}).scalar_one())

    from persistence.blobs import default_blob_store

    content = b"FIXTURE,0059\n"
    digest = default_blob_store().put("org-0059", content)
    with engine.connect() as conn:
        assert not constraint(conn)
        assert index(conn, "ix_run_files_org_id_digest") and index(conn, "ix_conversation_files_org_id_sha256")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO conversations VALUES ('c-0059', 'org-0059', 'u', 'a', now(), 0)"))
        conn.execute(text("INSERT INTO conversation_files (file_id, org_id, conversation_id, uploader_ref, name, "
                          "mime_type, kind, size_bytes, sha256) VALUES ('cf-0059', 'org-0059', 'c-0059', 'u', 'a.csv', "
                          "'text/csv', 'table', 13, :digest)"), {"digest": digest})
    command.downgrade(alembic_config, "0058")
    try:
        with engine.connect() as conn:
            # Code trước Spec 064 chỉ đọc `content`: downgrade chép byte từ kho trở lại.
            assert bytes(conn.execute(text("SELECT content FROM conversation_files WHERE file_id = 'cf-0059'"))
                         .scalar_one()) == content
            assert constraint(conn)
            assert not index(conn, "ix_run_files_org_id_digest")
            assert not index(conn, "ix_conversation_files_org_id_sha256")
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert not constraint(conn) and index(conn, "ix_run_files_org_id_digest")


def test_0048_child_parent_dialogue_upgrade_and_downgrade(engine, alembic_config):
    """Spec 055 §5 (0048: `runs.status = waiting_parent`, `wait_reason = parent`, `assignments.reference_assignment_ids`)
    lên/xuống."""

    def column(conn) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'assignments'"
                                      " AND column_name = 'reference_assignment_ids'")).scalar_one())

    def accepts(conn, constraint: str, value: str) -> bool:
        definition = conn.execute(text("SELECT pg_get_constraintdef(oid) FROM pg_constraint WHERE conname = :name"),
                                  {"name": constraint}).scalar_one()
        return f"'{value}'" in definition

    command.downgrade(alembic_config, "0047")
    try:
        with engine.connect() as conn:
            assert not column(conn)
            assert not accepts(conn, "ck_runs_status", "waiting_parent")
            assert not accepts(conn, "ck_runs_wait_reason", "parent")
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert column(conn)
        assert accepts(conn, "ck_runs_status", "waiting_parent") and accepts(conn, "ck_runs_wait_reason", "parent")


def test_0049_rooms_upgrade_and_downgrade(engine, alembic_config):
    """Spec 055 slice 4 (0049: `conversations.kind/room_id`, `messages.visibility`, `runs.wait_addressee`) lên/xuống;
    hội thoại phòng cần `room_id`, mỗi (org, room_id) một hội thoại phòng, tin cũ là `room`."""

    def column(conn, table: str, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = :table"
                                      " AND column_name = :name"), {"table": table, "name": name}).scalar_one())

    added = [("conversations", "kind"), ("conversations", "room_id"), ("messages", "visibility"),
             ("runs", "wait_addressee")]
    command.downgrade(alembic_config, "0048")
    try:
        with engine.begin() as conn:
            assert not any(column(conn, table, name) for table, name in added)
            conn.execute(text("INSERT INTO conversations (conversation_id, org_id, created_by, target_agent_id)"
                              " VALUES ('c-49', 'org-49', 'u-49', 'a-49')"))
            conn.execute(text("INSERT INTO messages (message_id, org_id, conversation_id, sequence, author_ref, text)"
                              " VALUES ('m-49', 'org-49', 'c-49', 1, 'u-49', 'tổng hợp')"))
        command.upgrade(alembic_config, "0049")
        with engine.begin() as conn:
            assert tuple(conn.execute(text("SELECT kind, room_id FROM conversations WHERE conversation_id = 'c-49'"))
                         .one()) == ("direct", None)
            assert conn.execute(text("SELECT visibility FROM messages WHERE message_id = 'm-49'")).scalar_one() == "room"
            conn.execute(text("INSERT INTO conversations (conversation_id, org_id, created_by, target_agent_id, kind,"
                              " room_id) VALUES ('c-49-room', 'org-49', 'svc-49', 'a-49', 'room', 'phong-49')"))
        for statement in (
            "INSERT INTO conversations (conversation_id, org_id, created_by, target_agent_id, kind, room_id)"
            " VALUES ('c-49-dup', 'org-49', 'svc-49', 'a-49', 'room', 'phong-49')",
            "INSERT INTO conversations (conversation_id, org_id, created_by, target_agent_id, kind)"
            " VALUES ('c-49-noroom', 'org-49', 'svc-49', 'a-49', 'room')",
            "UPDATE messages SET visibility = 'team' WHERE message_id = 'm-49'",
        ):
            with pytest.raises(DBAPIError):
                with engine.begin() as conn:
                    conn.execute(text(statement))
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM messages WHERE org_id = 'org-49'"))
            conn.execute(text("DELETE FROM conversations WHERE org_id = 'org-49'"))
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert all(column(conn, table, name) for table, name in added)


def test_0050_conversation_summaries_upgrade_and_downgrade(engine, alembic_config):
    """Spec 055 §7 (0050: bảng tóm tắt + job, ngưỡng của org, token vào lời gọi đầu) lên/xuống; ngưỡng phải 0 < mềm <
    cứng ≤ 100, mặc định 50/75."""
    previous = "0049"

    def exists(conn, table: str, name: str | None = None) -> bool:
        if name is None:
            return bool(conn.execute(text("SELECT to_regclass(:table) IS NOT NULL"), {"table": table}).scalar_one())
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = :table"
                                      " AND column_name = :column"), {"table": table, "column": name}).scalar_one())

    added = [("org_model_settings", "compaction_soft_pct"), ("org_model_settings", "compaction_hard_pct"),
             ("run_usage", "first_input_tokens"), ("conversation_summaries", None), ("conversation_summary_jobs", None)]
    command.downgrade(alembic_config, previous)
    try:
        with engine.connect() as conn:
            assert not any(exists(conn, table, name) for table, name in added)
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert all(exists(conn, table, name) for table, name in added)
    insert = ("INSERT INTO org_model_settings (org_id, revision, actor_id, idempotency_key, request_digest{columns}) "
              "VALUES ('org-50', :revision, 'u', :key, 'd'{values})")
    try:
        with engine.begin() as conn:
            conn.execute(text(insert.format(columns="", values="")), {"revision": 1, "key": "k1"})
            row = conn.execute(text("SELECT compaction_soft_pct, compaction_hard_pct FROM org_model_settings "
                                    "WHERE org_id = 'org-50'")).one()
            assert tuple(row) == (50, 75)
        for soft, hard in ((75, 75), (0, 50), (50, 101), (80, 60)):
            with pytest.raises(DBAPIError), engine.begin() as conn:
                conn.execute(text(insert.format(columns=", compaction_soft_pct, compaction_hard_pct",
                                                values=", :soft, :hard")),
                             {"revision": 2, "key": f"k-{soft}-{hard}", "soft": soft, "hard": hard})
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM org_model_settings WHERE org_id = 'org-50'"))


def test_0052_follow_up_assignment_upgrade_and_downgrade(engine, alembic_config):
    """0052: `turn_requests.follow_up_assignment_id` (hỏi tiếp trong việc đã xong của agent) lên/xuống."""
    query = text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'turn_requests'"
                 " AND column_name = 'follow_up_assignment_id'")
    command.downgrade(alembic_config, "0051")
    try:
        with engine.connect() as conn:
            assert conn.execute(query).scalar_one() == 0
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert conn.execute(query).scalar_one() == 1


def test_0053_google_sign_in_upgrade_and_downgrade(engine, alembic_config):
    """0053 (Spec 057): `google_identities`, `user_sessions`, `google_signin_states`, cột
    `user_preferences.calendar_freebusy_shared` (mặc định true) lên/xuống; email lưu lowercase, unique toàn cục."""
    tables = text("SELECT count(*) FROM information_schema.tables WHERE table_name IN "
                  "('google_identities', 'user_sessions', 'google_signin_states')")
    column = text("SELECT column_default FROM information_schema.columns WHERE table_name = 'user_preferences'"
                  " AND column_name = 'calendar_freebusy_shared'")
    command.downgrade(alembic_config, "0052")
    try:
        with engine.connect() as conn:
            assert conn.execute(tables).scalar_one() == 0
            assert conn.execute(column).one_or_none() is None
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert conn.execute(tables).scalar_one() == 3
        assert conn.execute(column).scalar_one() == "true"
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO principals (principal_id, org_id, kind, display_name)"
                          " VALUES ('u-0053', 'org-0053', 'user', 'u')"))
    with pytest.raises(DBAPIError):
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO google_identities (org_id, principal_id, email, updated_by)"
                              " VALUES ('org-0053', 'u-0053', 'An@Example.test', 'admin')"))


def test_0054_message_shared_by_upgrade_and_downgrade(engine, alembic_config):
    """0054 (issue #109): `messages.shared_by` / `shared_at` (NULL cho tin cũ) lên/xuống."""
    columns = text("SELECT column_name FROM information_schema.columns WHERE table_name = 'messages'"
                   " AND column_name IN ('shared_by', 'shared_at') ORDER BY column_name")
    command.downgrade(alembic_config, "0053")
    try:
        with engine.connect() as conn:
            assert conn.execute(columns).scalars().all() == []
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert conn.execute(columns).scalars().all() == ["shared_at", "shared_by"]


def test_0055_template_version_note_upgrade_and_downgrade(engine, alembic_config):
    """0055 (Spec 061): `template_versions.change_note` nullable, tối đa 500 ký tự; downgrade bỏ cột."""
    query = text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'template_versions'"
                 " AND column_name = 'change_note'")
    command.downgrade(alembic_config, "0054")
    try:
        with engine.connect() as conn:
            assert conn.execute(query).scalar_one() == 0
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert conn.execute(query).scalar_one() == 1


def test_0060_to_0062_skill_blobs_routine_weekdays_memory_owner_upgrade_and_downgrade(engine, alembic_config):
    """Spec 063 §3: 0060 `template_blobs`, 0061 `routines.weekdays/deleted_at`, 0062 memory hai kho (path cũ vào
    `/memories/shared`, kho riêng bị bỏ khi hạ); lên/xuống."""

    def column(conn, table: str, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = :t "
                                      "AND column_name = :c"), {"t": table, "c": name}).scalar_one())

    command.downgrade(alembic_config, "0059")
    try:
        with engine.begin() as conn:
            assert not conn.execute(text("SELECT to_regclass('template_blobs')")).scalar_one()
            assert not column(conn, "routines", "weekdays") and not column(conn, "memory_files", "owner_id")
            conn.execute(text("DELETE FROM memory_files WHERE org_id = 'org-0062'"))
            conn.execute(text("INSERT INTO memory_files (org_id, agent_id, path, revision, content, content_sha256, "
                              "size_bytes) VALUES ('org-0062', 'a', '/memories/MEMORY.md', 1, 'x', 's', 1)"))
        command.upgrade(alembic_config, "head")
        with engine.begin() as conn:
            assert conn.execute(text("SELECT path, owner_id FROM memory_files WHERE org_id = 'org-0062'")).one() == (
                "/memories/shared/MEMORY.md", "")
            conn.execute(text("INSERT INTO memory_files (org_id, agent_id, owner_id, path, revision, content, "
                              "content_sha256, size_bytes) VALUES ('org-0062', 'a', 'user-a', '/memories/user/p.md', 1, "
                              "'y', 's', 1)"))
            assert column(conn, "routines", "weekdays") and column(conn, "routines", "deleted_at")
        command.downgrade(alembic_config, "0059")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT path FROM memory_files WHERE org_id = 'org-0062'")).scalars().all() == [
                "/memories/MEMORY.md"]
    finally:
        command.upgrade(alembic_config, "head")
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM memory_files WHERE org_id = 'org-0062'"))
    with engine.connect() as conn:
        assert conn.execute(text("SELECT to_regclass('template_blobs')")).scalar_one()


def test_0064_task_context_upgrade_and_downgrade(engine, alembic_config):
    """Spec 066: 0064 `assignments.thread_root_id` + `runs.guidance_seen_revision` (dữ liệu cũ = `guidance_revision`,
    chỉ dẫn gửi trước migration không đánh thức run nào); lên/xuống."""

    def column(conn, table: str, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = :t "
                                      "AND column_name = :c"), {"t": table, "c": name}).scalar_one())

    command.downgrade(alembic_config, "0063")
    try:
        with engine.connect() as conn:
            assert not column(conn, "assignments", "thread_root_id")
            assert not column(conn, "runs", "guidance_seen_revision")
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert column(conn, "assignments", "thread_root_id") and column(conn, "runs", "guidance_seen_revision")
        assert conn.execute(text("SELECT count(*) FROM runs WHERE guidance_seen_revision <> guidance_revision"
                                 )).scalar_one() == 0


def test_0065_workspace_widgets_upgrade_downgrade_and_immutable_versions(engine, alembic_config):
    """Spec 068 §1: 0065 thêm 4 bảng workspace; version thẻ bất biến (trigger chặn UPDATE/DELETE); hạ cấp xoá bảng. Ở head
    bảng mang tên của 0068 (Spec 084)."""
    tables = ("artifacts", "artifact_versions", "workspace_layouts", "artifact_states")
    old_tables = ("workspace_widgets", "workspace_widget_versions", "workspace_widget_states")

    def exists(conn, name: str) -> bool:
        return bool(conn.execute(text("SELECT to_regclass(:t)"), {"t": name}).scalar_one())

    with engine.begin() as conn:
        conn.execute(text("INSERT INTO principals (principal_id, org_id, kind, display_name) VALUES "
                          "('user-0065', 'org-0065', 'user', 'Người 0065') ON CONFLICT DO NOTHING"))
        conn.execute(text("INSERT INTO artifacts (org_id, artifact_id, owner_principal_id, current_version) "
                          "VALUES ('org-0065', 'wg_0065', 'user-0065', 1)"))
        conn.execute(text("INSERT INTO artifact_versions (org_id, artifact_id, version, title, html_sha256, "
                          "size_bytes, source_kind, created_by) VALUES ('org-0065', 'wg_0065', 1, 'Thẻ', 'abc', 3, "
                          "'artifact_render', 'user-0065')"))
    for statement in ("UPDATE artifact_versions SET title = 'Sửa' WHERE artifact_id = 'wg_0065'",
                      "DELETE FROM artifact_versions WHERE artifact_id = 'wg_0065'"):
        with pytest.raises(DBAPIError, match="immutable"), engine.begin() as conn:
            conn.execute(text(statement))
    with pytest.raises(DBAPIError), engine.begin() as conn:  # nguồn chỉ gồm artifact_render (Q2: bỏ đường compose)
        conn.execute(text("INSERT INTO artifact_versions (org_id, artifact_id, version, title, html_sha256, "
                          "size_bytes, source_kind, created_by) VALUES ('org-0065', 'wg_0065', 2, 'Thẻ', 'abc', 3, "
                          "'compose', 'user-0065')"))
    command.downgrade(alembic_config, "0064")
    try:
        with engine.connect() as conn:
            assert not any(exists(conn, name) for name in (*tables, *old_tables))
    finally:
        command.upgrade(alembic_config, "head")
    with engine.begin() as conn:
        assert all(exists(conn, name) for name in tables)
        conn.execute(text("DELETE FROM principals WHERE principal_id = 'user-0065'"))


def test_0066_conversation_soft_delete_columns(engine, alembic_config):
    """0066 thêm `conversations.deleted_at` / `deleted_by` (nullable, hội thoại cũ chưa xóa); hạ cấp bỏ hai cột."""

    def column(conn, table: str, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = :table"
                                      " AND column_name = :name"), {"table": table, "name": name}).scalar_one())

    with engine.connect() as conn:
        assert column(conn, "conversations", "deleted_at") and column(conn, "conversations", "deleted_by")
    command.downgrade(alembic_config, "0065")
    try:
        with engine.connect() as conn:
            assert not column(conn, "conversations", "deleted_at")
            assert not column(conn, "conversations", "deleted_by")
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert column(conn, "conversations", "deleted_at") and column(conn, "conversations", "deleted_by")


def test_0067_widget_data_sources_column_and_snapshot_table(engine, alembic_config):
    """Spec 068 §7: 0067 thêm cột `data_sources` của bảng version (nullable, version cũ không có nguồn) và bảng snapshot
    theo người xem; version vẫn bất biến kể cả cột mới; hạ cấp bỏ cả hai. Ở head bảng mang tên của 0068 (Spec 084)."""

    def column(conn, versions: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = :t "
                                      "AND column_name = 'data_sources'"), {"t": versions}).scalar_one())

    def table(conn, name: str) -> bool:
        return bool(conn.execute(text("SELECT to_regclass(:t)"), {"t": name}).scalar_one())

    with engine.begin() as conn:
        assert column(conn, "artifact_versions") and table(conn, "artifact_data")
        conn.execute(text("INSERT INTO principals (principal_id, org_id, kind, display_name) VALUES "
                          "('user-0067', 'org-0067', 'user', 'Người 0067') ON CONFLICT DO NOTHING"))
        conn.execute(text("INSERT INTO artifacts (org_id, artifact_id, owner_principal_id, current_version) "
                          "VALUES ('org-0067', 'wg_0067', 'user-0067', 1)"))
        conn.execute(text("INSERT INTO artifact_versions (org_id, artifact_id, version, title, html_sha256, "
                          "size_bytes, source_kind, created_by, data_sources) VALUES ('org-0067', 'wg_0067', 1, 'Thẻ', "
                          "'abc', 3, 'artifact_render', 'user-0067', '[{\"key\": \"a\"}]'::jsonb)"))
        conn.execute(text("INSERT INTO artifact_versions (org_id, artifact_id, version, title, html_sha256, "
                          "size_bytes, source_kind, created_by) VALUES ('org-0067', 'wg_0067', 2, 'Thẻ', 'abc', 3, "
                          "'artifact_render', 'user-0067')"))
        assert conn.execute(text("SELECT data_sources FROM artifact_versions WHERE artifact_id = 'wg_0067' "
                                 "AND version = 2")).scalar_one() is None
        conn.execute(text("INSERT INTO artifact_data (org_id, principal_id, ref, artifact_version, data, errors) "
                          "VALUES ('org-0067', 'user-0067', 'user:wg_0067', '1', '{\"a\": 1}'::jsonb, '[]'::jsonb)"))
        assert conn.execute(text("SELECT fetched_at FROM artifact_data WHERE org_id = 'org-0067'")).scalar_one() is not None
    with pytest.raises(DBAPIError, match="immutable"), engine.begin() as conn:
        conn.execute(text("UPDATE artifact_versions SET data_sources = NULL WHERE artifact_id = 'wg_0067'"))
    with pytest.raises(DBAPIError), engine.begin() as conn:  # snapshot cần người xem có thật (foreign key)
        conn.execute(text("INSERT INTO artifact_data (org_id, principal_id, ref, artifact_version, data, errors) "
                          "VALUES ('org-0067', 'user-khong-co', 'user:wg_0067', '1', '{}'::jsonb, '[]'::jsonb)"))
    command.downgrade(alembic_config, "0066")
    try:
        with engine.connect() as conn:
            assert not column(conn, "workspace_widget_versions") and not table(conn, "workspace_widget_data")
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:  # dòng thử ở lại trong database `_migrations` (dựng mới mỗi phiên)
        assert column(conn, "artifact_versions") and table(conn, "artifact_data")


def test_0068_artifact_naming_renames_and_keeps_rows(engine, alembic_config):
    """Spec 084: 0068 đổi tên bảng/cột/constraint/index/trigger của thẻ HTML sang artifact, giữ nguyên dòng (CHECK nguồn
    nhận cả hai tên; 0069 chuyển dòng cũ sang `artifact_render`). Hạ cấp đổi tên ngược và đưa nguồn về `widget_render`;
    nâng lại ra đúng tên mới."""

    def names(conn, pattern: str) -> set[str]:
        constraints = conn.execute(text("SELECT conname FROM pg_constraint WHERE conname LIKE :p"), {"p": pattern})
        others = conn.execute(text("SELECT relname FROM pg_class WHERE relname LIKE :p UNION "
                                   "SELECT tgname FROM pg_trigger WHERE tgname LIKE :p UNION "
                                   "SELECT proname FROM pg_proc WHERE proname LIKE :p"), {"p": pattern})
        return {*constraints.scalars(), *others.scalars()}

    with engine.begin() as conn:
        assert not names(conn, "%workspace_widget%")
        conn.execute(text("INSERT INTO principals (principal_id, org_id, kind, display_name) VALUES "
                          "('user-0068', 'org-0068', 'user', 'Người 0068') ON CONFLICT DO NOTHING"))
        conn.execute(text("INSERT INTO artifacts (org_id, artifact_id, owner_principal_id, current_version) "
                          "VALUES ('org-0068', 'wg_0068', 'user-0068', 2)"))
        for version in (1, 2):
            conn.execute(text("INSERT INTO artifact_versions (org_id, artifact_id, version, title, html_sha256, "
                              "size_bytes, source_kind, created_by) VALUES ('org-0068', 'wg_0068', :v, 'Thẻ', 'abc', 3, "
                              "'artifact_render', 'user-0068')"), {"v": version})
        conn.execute(text("INSERT INTO artifact_states (org_id, principal_id, ref, artifact_version, state, version) "
                          "VALUES ('org-0068', 'user-0068', 'user:wg_0068', '2', '{}'::jsonb, 1)"))
    with pytest.raises(DBAPIError, match="artifact_versions is immutable"), engine.begin() as conn:
        conn.execute(text("UPDATE artifact_versions SET title = 'Sửa' WHERE artifact_id = 'wg_0068'"))
    command.downgrade(alembic_config, "0067")
    try:
        with engine.begin() as conn:
            assert not names(conn, "%artifact%")
            assert conn.execute(text("SELECT version, source_kind FROM workspace_widget_versions WHERE widget_id = "
                                     "'wg_0068' ORDER BY version")).all() == [(1, "widget_render"), (2, "widget_render")]
            assert conn.execute(text("SELECT widget_version FROM workspace_widget_states WHERE org_id = 'org-0068'"
                                     )).scalar_one() == "2"
        with pytest.raises(DBAPIError, match="workspace_widget_versions is immutable"), engine.begin() as conn:
            conn.execute(text("DELETE FROM workspace_widget_versions WHERE widget_id = 'wg_0068'"))
    finally:
        command.upgrade(alembic_config, "head")
    with engine.begin() as conn:
        assert not names(conn, "%workspace_widget%")
        assert {"pk_artifacts", "fk_artifact_versions_org_id_artifact_id_artifacts", "ck_artifact_versions_source_kind",
                "ix_artifacts_org_owner", "artifact_versions_immutable", "prevent_artifact_version_mutation",
                } <= names(conn, "%artifact%")
        assert conn.execute(text("SELECT DISTINCT source_kind FROM artifact_versions WHERE artifact_id = 'wg_0068'"
                                 )).scalars().all() == ["artifact_render"]  # 0069 chuyển dòng hạ cấp đã đổi
        conn.execute(text("DELETE FROM artifact_states WHERE org_id = 'org-0068'"))


# Tên trước Spec 084, test tự đổi ngược (không dùng code của migration): (tên mới, tên cũ).
_BEFORE_084 = (("artifact_render", "widget_render"), ("artifact_key", "widget_key"),
               ("artifact_data_invalid", "widget_data_invalid"), ("rendering-artifacts", "rendering-widgets"),
               ("artifacts/", "widgets/"), (".artifact.html", ".widget.html"), ("<!--cai-artifact ", "<!--cai-widget "))
_CARD_0069 = '<!--cai-artifact {"title": "Tồn kho"}-->\n<div class="k-stat">42</div>\n'


def _before_084(value):
    raw = json.dumps(value, ensure_ascii=False)
    for new, old in _BEFORE_084:
        raw = raw.replace(new, old)
    return json.loads(raw)


def _artifact_template(tmp_path):
    """`_sample` + một artifact Template, agent điều phối bind `artifact_render` và skill `rendering-artifacts`."""
    directory = tmp_path / "_sample"
    shutil.copytree(FIXTURE_TEMPLATES / "_sample", directory)
    (directory / "artifacts").mkdir()
    (directory / "artifacts" / "ton-kho.artifact.html").write_text(_CARD_0069, encoding="utf-8", newline="\n")
    tools = directory / "tools.yaml"
    tools.write_text(tools.read_text(encoding="utf-8") + "  - tool_id: artifact_render\n    description: Dựng artifact\n",
                     encoding="utf-8")
    agent = directory / "agents" / "sample-orchestrator.yaml"
    agent.write_text(agent.read_text(encoding="utf-8").replace(
        "files_save]",
        "files_save, artifact_render]\nskills: [rendering-artifacts]"), encoding="utf-8")
    (directory / "skills" / "rendering-artifacts").mkdir()
    (directory / "skills" / "rendering-artifacts" / "SKILL.md").write_text(
        "---\nskill_id: rendering-artifacts\nname: Dựng artifact\ndescription: Dùng khi cần hiện số liệu thành artifact\n"
        "required_tools: [artifact_render]\n---\n\nGọi artifact_render với artifact_key ton-kho (file "
        "artifacts/ton-kho.artifact.html, dòng đầu <!--cai-artifact {…}-->); người dùng ghim lên workspace thành widget.\n",
        encoding="utf-8")
    return load_template_dir(directory)


def test_0069_moves_stored_data_to_artifact_names_and_back(engine, alembic_config, tmp_path):
    """Spec 084 Q6: 0069 chuyển dữ liệu đã lưu sang tên mới — Template version (nội dung + digest đúng như app tính), cấu
    hình run đã pin (snapshot, digest Template, `config_version` ở cả hai bảng; `load_snapshot` đọc được), kết quả nhánh
    con (`files`, tool/mã lỗi), tên file hội thoại, nguồn version artifact (CHECK chỉ còn tên mới). Dòng không có tên cũ
    giữ nguyên; trigger bất biến vẫn bật. Hạ cấp trả lại đúng dữ liệu cũ."""
    template = _artifact_template(tmp_path)
    content, digest = template_content(template), template_digest(template)
    plain = template_content(load_template_dir(FIXTURE_TEMPLATES / "_sample"))
    registry = TemplateAgentRegistry(template, TemplatePin(org_id="org-0069", version=1, digest=digest),
                                     REPO / "configs" / "models.json", revisions={},
                                     active_agent_ids={agent.member_id for agent in template.agents})
    snapshot = RuntimeSnapshot.capture(registry, max_output_tokens=100, model_timeout_seconds=10)
    assert "artifact_render" in json.dumps(snapshot.model_dump(mode="json"))
    tool_result = ToolCallResult(tool_id="artifact_render", call_id="c-0069", status="error",
                                 error=ToolCallError(code="artifact_data_invalid", message="nguồn không dùng được"))
    child = ChildResult(assignment_id="as-0069", delegation_key="k-0069", child_run_id=None, agent_id="stock-analyst",
                        status="succeeded", tool_results=[tool_result]).model_dump(mode="json")
    old_content = _before_084(content)
    old_content["widgets"] = old_content.pop("artifacts")
    old_digest = content_digest(old_content)
    old_snapshot = _before_084(snapshot.model_dump(mode="json"))
    old_snapshot["template"]["digest"] = old_digest
    old_version = content_digest(old_snapshot)
    old_child = _before_084(child)
    old_child["artifacts"] = old_child.pop("files")

    def rows(conn) -> dict:
        return {
            "templates": conn.execute(text("SELECT version, content, digest FROM template_versions WHERE org_id = "
                                           "'org-0069' ORDER BY version")).all(),
            "snapshot": conn.execute(text("SELECT s.snapshot, s.config_version, r.config_version FROM run_config_snapshots"
                                          " s JOIN runs r USING (run_id) WHERE s.run_id = 'run-0069'")).one(),
            "child": conn.execute(text("SELECT result FROM assignments WHERE assignment_id = 'as-0069'")).scalar_one(),
            "files": conn.execute(text("SELECT name FROM conversation_files WHERE org_id = 'org-0069' ORDER BY name")
                                  ).scalars().all(),
            "source_kind": conn.execute(text("SELECT source_kind FROM artifact_versions WHERE org_id = 'org-0069'")
                                        ).scalar_one(),
        }

    command.downgrade(alembic_config, "0068")
    try:
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO principals (principal_id, org_id, kind, display_name) VALUES "
                              "('user-0069', 'org-0069', 'user', 'Người 0069')"))
            conn.execute(text("INSERT INTO execution_scopes (scope_ref, org_id, initiator_user_id) VALUES "
                              "('scope-0069', 'org-0069', 'user-0069')"))
            for version, body, body_digest in ((1, old_content, old_digest), (2, plain, content_digest(plain))):
                conn.execute(text("INSERT INTO template_versions (org_id, version, template_id, content, digest, created_by)"
                                  " VALUES ('org-0069', :v, 'sample', CAST(:c AS jsonb), :d, 'user-0069')"),
                             {"v": version, "c": json.dumps(body, ensure_ascii=False), "d": body_digest})
            conn.execute(text("INSERT INTO runs (run_id, org_id, initiator_id, agent_id, config_version, "
                              "execution_scope_ref, objective, status) VALUES ('run-0069', 'org-0069', 'user-0069', "
                              "'sample-orchestrator', :v, 'scope-0069', 'Dựng thẻ', 'waiting_human')"), {"v": old_version})
            conn.execute(text("INSERT INTO run_config_snapshots (run_id, org_id, config_version, snapshot) VALUES "
                              "('run-0069', 'org-0069', :v, CAST(:s AS jsonb))"),
                         {"v": old_version, "s": json.dumps(old_snapshot, ensure_ascii=False)})
            conn.execute(text("INSERT INTO assignments (assignment_id, org_id, parent_run_id, delegation_key, "
                              "target_agent_id, objective, allowed_scope_ref, status, result) VALUES ('as-0069', "
                              "'org-0069', 'run-0069', 'k-0069', 'stock-analyst', 'Số liệu', 'scope-0069', 'completed', "
                              "CAST(:r AS jsonb))"), {"r": json.dumps(old_child, ensure_ascii=False)})
            conn.execute(text("INSERT INTO conversations (conversation_id, org_id, created_by, target_agent_id) VALUES "
                              "('conv-0069', 'org-0069', 'user-0069', 'sample-orchestrator')"))
            for file_id, name in (("cf_0069a", "ton-kho.widget.html"), ("cf_0069b", "ghi-chu.md")):
                conn.execute(text("INSERT INTO conversation_files (file_id, org_id, conversation_id, uploader_ref, name, "
                                  "mime_type, kind, size_bytes, sha256, content, origin) VALUES (:f, 'org-0069', "
                                  "'conv-0069', 'agent:sample-orchestrator', :n, 'text/html', 'text', 2, 'abc', 'hi', "
                                  "'agent')"), {"f": file_id, "n": name})
            conn.execute(text("INSERT INTO artifacts (org_id, artifact_id, owner_principal_id, current_version) "
                              "VALUES ('org-0069', 'wg_0069', 'user-0069', 1)"))
            conn.execute(text("INSERT INTO artifact_versions (org_id, artifact_id, version, title, html_sha256, "
                              "size_bytes, source_kind, created_by) VALUES ('org-0069', 'wg_0069', 1, 'Thẻ', 'abc', 3, "
                              "'widget_render', 'user-0069')"))
    finally:
        command.upgrade(alembic_config, "head")

    try:
        with engine.begin() as conn:
            moved = rows(conn)
            assert moved["templates"] == [(1, content, digest), (2, plain, content_digest(plain))]
            migrated = template_from_content(moved["templates"][0].content)
            assert [item.artifact_key for item in migrated.artifacts] == ["ton-kho"]
            assert template_digest(migrated) == digest
            pinned = snapshot.model_dump(mode="json")
            assert moved["snapshot"] == (pinned, snapshot.version, snapshot.version)
            assert load_snapshot(conn, "run-0069").version == snapshot.version
            assert moved["child"] == child and ChildResult.model_validate(moved["child"]).tool_results == [tool_result]
            assert moved["files"] == ["ghi-chu.md", "ton-kho.artifact.html"]
            assert moved["source_kind"] == "artifact_render"
        for statement in ("UPDATE template_versions SET digest = 'x' WHERE org_id = 'org-0069'",
                          "UPDATE run_config_snapshots SET config_version = 'x' WHERE run_id = 'run-0069'",
                          "UPDATE artifact_versions SET title = 'Sửa' WHERE org_id = 'org-0069'"):
            with pytest.raises(DBAPIError, match="immutable"), engine.begin() as conn:
                conn.execute(text(statement))
        with pytest.raises(DBAPIError, match="ck_artifact_versions_source_kind"), engine.begin() as conn:
            conn.execute(text("INSERT INTO artifact_versions (org_id, artifact_id, version, title, html_sha256, size_bytes,"
                              " source_kind, created_by) VALUES ('org-0069', 'wg_0069', 2, 'Thẻ', 'abc', 3, "
                              "'widget_render', 'user-0069')"))

        command.downgrade(alembic_config, "0068")
        try:
            with engine.connect() as conn:
                back = rows(conn)
                assert back["templates"] == [(1, old_content, old_digest), (2, plain, content_digest(plain))]
                assert back["snapshot"] == (old_snapshot, old_version, old_version)
                assert back["child"] == old_child
                assert back["files"] == ["ghi-chu.md", "ton-kho.widget.html"]
        finally:
            command.upgrade(alembic_config, "head")
        with engine.connect() as conn:
            assert rows(conn)["templates"][0] == (1, content, digest)
    finally:
        with engine.begin() as conn:  # dòng thử không chặn test hạ cấp khác (vd 0059 cần blob của file hội thoại)
            immutable = {"artifact_versions": "artifact_versions_immutable", "run_config_snapshots": "run_config_immutable",
                         "template_versions": "template_versions_immutable"}
            # conversation_reads: upgrade tới head (0089) đánh dấu đã đọc cho hội thoại có sẵn, nên xóa trước conversations.
            for table in ("artifact_versions", "artifacts", "conversation_files", "conversation_reads", "conversations",
                          "assignments", "run_config_snapshots", "template_versions", "runs", "execution_scopes",
                          "principals"):
                if table in immutable:
                    conn.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER {immutable[table]}"))
                conn.execute(text(f"DELETE FROM {table} WHERE org_id = 'org-0069'"))
                if table in immutable:
                    conn.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER {immutable[table]}"))


def test_0070_effect_task_result_turn_columns(engine, alembic_config):
    """0070 thêm `tasks.wake_state` (CHECK, index `pending`) và `turn_requests.result_task_id` (unique khi khác NULL);
    hạ cấp bỏ cả hai."""

    def column(conn, table: str, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = :table"
                                      " AND column_name = :name"), {"table": table, "name": name}).scalar_one())

    def index(conn, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM pg_indexes WHERE indexname = :name"),
                                 {"name": name}).scalar_one())

    with engine.connect() as conn:
        assert column(conn, "tasks", "wake_state") and column(conn, "turn_requests", "result_task_id")
        assert index(conn, "ix_tasks_wake_pending") and index(conn, "uq_turn_requests_org_id_result_task_id")
    with pytest.raises(DBAPIError, match="ck_tasks_wake_state"), engine.begin() as conn:
        conn.execute(text("INSERT INTO tasks (task_id, org_id, requester_id, assignee_ref, objective, wake_state) "
                          "VALUES ('task-0070', 'org-0070', 'u', 'v', 'o', 'other')"))
    command.downgrade(alembic_config, "0069")
    try:
        with engine.connect() as conn:
            assert not column(conn, "tasks", "wake_state") and not column(conn, "turn_requests", "result_task_id")
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert column(conn, "tasks", "wake_state") and column(conn, "turn_requests", "result_task_id")


def test_0071_moves_current_templates_to_definitions_and_back(engine, alembic_config):
    """Spec 087 §2: 0071 thêm `orgs`, `template_defs`, `template_def_blobs`. Org có Template hiện hành thành org gốc ghim
    định nghĩa version 1 dựng lại đúng version hiện hành (bỏ `org_id`, `org:<org>` → `org:self`, cùng digest như app
    tính); blob của version đó chép sang. Định nghĩa bất biến. Hạ cấp xóa ba bảng, `template_versions` giữ nguyên."""
    from template.loader import load_definition_dir
    from template.store import TemplateStore, lock_org

    definition = load_definition_dir(FIXTURE_TEMPLATES / "_sample")
    old, current = (template_content(definition.render("org-0071")) | {"name": "Bản cũ"},
                    template_content(definition.render("org-0071")))

    def tables(conn) -> set[str]:
        return set(conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_name IN "
                                     "('orgs', 'template_defs', 'template_def_blobs')")).scalars())

    command.downgrade(alembic_config, "0070")
    try:
        with engine.begin() as conn:
            assert tables(conn) == set()
            for version, body in ((1, old), (2, current)):
                conn.execute(text("INSERT INTO template_versions (org_id, version, template_id, content, digest, "
                                  "created_by) VALUES ('org-0071', :v, '_sample', CAST(:c AS jsonb), :d, 'test')"),
                             {"v": version, "c": json.dumps(body, ensure_ascii=False), "d": content_digest(body)})
            conn.execute(text("INSERT INTO template_current (org_id, version) VALUES ('org-0071', 2)"))
            conn.execute(text("INSERT INTO template_blobs (org_id, digest, template_version) VALUES "
                              "('org-0071', 'blob-old', 1), ('org-0071', 'blob-0071', 2)"))
            # Version không phải hiện hành của org khác: không chuyển.
            conn.execute(text("INSERT INTO template_versions (org_id, version, template_id, content, digest, created_by)"
                              " VALUES ('org-0071-none', 1, '_sample', '{}', 'd', 'test')"))
    finally:
        command.upgrade(alembic_config, "head")

    try:
        with engine.connect() as conn:
            org = conn.execute(text("SELECT * FROM orgs WHERE org_id = 'org-0071'")).mappings().one()
            assert (org["parent_org_id"], org["name"], org["template_owner_org_id"], org["template_id"],
                    org["template_version"], org["slot_values"], org["status"]) == (
                None, definition.content["name"], "org-0071", "_sample", 1, {}, "active")
            row = conn.execute(text("SELECT content, digest, created_by FROM template_defs "
                                    "WHERE owner_org_id = 'org-0071'")).one()
            assert (row.content, row.digest, row.created_by) == (definition.content, definition.digest, "migration-0071")
            assert conn.execute(text("SELECT digest FROM template_def_blobs WHERE owner_org_id = 'org-0071'")
                                ).scalars().all() == ["blob-0071"]
            assert conn.execute(text("SELECT count(*) FROM orgs WHERE org_id = 'org-0071-none'")).scalar_one() == 0
        # Dựng lại từ định nghĩa chuyển sang cho đúng version hiện hành: không ghi version mới.
        with engine.begin() as conn:
            lock_org(conn, "org-0071")
            pin = TemplateStore.render_org(conn, "org-0071", created_by="test")
        assert (pin.version, pin.digest) == (2, content_digest(current))
        with pytest.raises(DBAPIError, match="template_defs is immutable"), engine.begin() as conn:
            conn.execute(text("DELETE FROM template_defs WHERE owner_org_id = 'org-0071'"))

        command.downgrade(alembic_config, "0070")
        try:
            with engine.connect() as conn:
                assert tables(conn) == set()
                assert conn.execute(text("SELECT count(*) FROM template_versions WHERE org_id = 'org-0071'")
                                    ).scalar_one() == 2
        finally:
            command.upgrade(alembic_config, "head")
    finally:
        with engine.begin() as conn:
            conn.execute(text("UPDATE orgs SET template_owner_org_id = NULL, template_id = NULL, template_version = NULL "
                              "WHERE org_id = 'org-0071'"))
            for table, trigger, column in (("template_def_blobs", None, "owner_org_id"),
                                           ("template_defs", "template_defs_immutable", "owner_org_id"),
                                           ("orgs", None, "org_id"), ("template_blobs", None, "org_id"),
                                           ("template_current", None, "org_id"),
                                           ("template_versions", "template_versions_immutable", "org_id")):
                if trigger:
                    conn.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER {trigger}"))
                conn.execute(text(f"DELETE FROM {table} WHERE {column} LIKE 'org-0071%'"))
                if trigger:
                    conn.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER {trigger}"))


def test_0072_choice_questions_columns(engine, alembic_config):
    """0072 (Spec 086) thêm `messages.choices` và `run_replies.choice_answers` (jsonb nullable, dữ liệu cũ NULL); hạ cấp
    bỏ hai cột."""

    def column(conn, table: str, name: str) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = :table"
                                      " AND column_name = :name"), {"table": table, "name": name}).scalar_one())

    with engine.connect() as conn:
        assert column(conn, "messages", "choices") and column(conn, "run_replies", "choice_answers")
    command.downgrade(alembic_config, "0071")
    try:
        with engine.connect() as conn:
            assert not column(conn, "messages", "choices")
            assert not column(conn, "run_replies", "choice_answers")
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert column(conn, "messages", "choices") and column(conn, "run_replies", "choice_answers")


def test_0073_principals_key_per_org_and_lossless_downgrade(engine, alembic_config):
    """Spec 087 §7: 0073 đổi khóa chính `principals` sang `(principal_id, org_id)` (một id có danh tính ở nhiều org).
    Hạ cấp khi mỗi id chỉ ở một org trả khóa về `principal_id`; đã có id ở nhiều org thì giữ khóa ghép, không xóa dòng."""

    def key_columns(conn) -> list[str]:
        return conn.execute(text(
            "SELECT a.attname FROM pg_constraint c JOIN pg_attribute a ON a.attrelid = c.conrelid"
            " AND a.attnum = ANY(c.conkey) WHERE c.conname = 'pk_principals' ORDER BY array_position(c.conkey, a.attnum)"
        )).scalars().all()

    insert_principal = text("INSERT INTO principals (principal_id, org_id, kind, display_name) "
                            "VALUES ('user-0073', :org, 'user', 'Người 0073')")
    with engine.connect() as conn:
        assert key_columns(conn) == ["principal_id", "org_id"]
    try:
        command.downgrade(alembic_config, "0072")
        with engine.connect() as conn:
            assert key_columns(conn) == ["principal_id"]
        command.upgrade(alembic_config, "head")
        with engine.begin() as conn:
            for org in ("org-0073-a", "org-0073-b"):
                conn.execute(insert_principal, {"org": org})
        command.downgrade(alembic_config, "0072")
        with engine.connect() as conn:
            assert key_columns(conn) == ["principal_id", "org_id"]
            assert conn.execute(text("SELECT count(*) FROM principals WHERE principal_id = 'user-0073'")
                                ).scalar_one() == 2
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM principals WHERE principal_id = 'user-0073'"))
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert key_columns(conn) == ["principal_id", "org_id"]


def test_0074_ticket_source_org_column(engine, alembic_config):
    """0074 (Spec 087 §9) thêm `tickets.source_org_id` (nullable; ticket cũ NULL = gửi từ chính org); hạ cấp bỏ cột."""

    def column(conn) -> bool:
        return bool(conn.execute(text("SELECT count(*) FROM information_schema.columns WHERE table_name = 'tickets'"
                                      " AND column_name = 'source_org_id'")).scalar_one())

    with engine.connect() as conn:
        assert column(conn)
    command.downgrade(alembic_config, "0073")
    try:
        with engine.connect() as conn:
            assert not column(conn)
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert column(conn)


def test_0075_user_locale_and_notification_preferences(engine, alembic_config):
    """0075 (Spec 140 §5) thêm `user_preferences.locale` (vi/en hoặc NULL) và `notification_preferences` (JSONB, mặc
    định `{}`); hạ cấp bỏ cả hai."""

    def columns(conn) -> set[str]:
        return set(conn.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name ="
                                     " 'user_preferences' AND column_name IN ('locale', 'notification_preferences')")
                                ).scalars().all())

    with engine.connect() as conn:
        assert columns(conn) == {"locale", "notification_preferences"}
    command.downgrade(alembic_config, "0074")
    try:
        with engine.connect() as conn:
            assert columns(conn) == set()
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert columns(conn) == {"locale", "notification_preferences"}


def test_0077_conversation_title(engine, alembic_config):
    """0077 (Spec 140 D18) thêm `conversations.title` (NULL = tên tự động, 1..80 ký tự); hạ cấp bỏ cột."""

    def columns(conn) -> set[str]:
        return set(conn.execute(text("SELECT column_name FROM information_schema.columns WHERE table_name ="
                                     " 'conversations' AND column_name = 'title'")).scalars().all())

    with engine.connect() as conn:
        assert columns(conn) == {"title"}
    command.downgrade(alembic_config, "0076")
    try:
        with engine.connect() as conn:
            assert columns(conn) == set()
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert columns(conn) == {"title"}


def test_0092_agent_computer_tables(engine, alembic_config):
    """0092 (Spec 170–172) thêm năm bảng `computer_*`; một khóa phiên chỉ có một phiên sống; hạ cấp xoá bảng."""
    names = ("computer_sessions", "computer_profiles", "computer_actions", "computer_saved_logins", "computer_policies")

    def tables(conn) -> set[str]:
        return set(conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_name LIKE"
                                     " 'computer_%'")).scalars())

    with engine.begin() as conn:
        assert tables(conn) >= set(names)
        conn.execute(text("INSERT INTO principals (org_id, principal_id, kind, display_name) VALUES"
                          " ('org-mig76', 'user-mig76', 'user', 'U') ON CONFLICT DO NOTHING"))
        row = ("INSERT INTO computer_sessions (session_id, org_id, agent_id, principal_id, kind, backend, status,"
               " viewport_width, viewport_height, expires_at) VALUES (:id, 'org-mig76', 'a', 'user-mig76', 'browser',"
               " 'local', :status, 1280, 800, now())")
        conn.execute(text(row), {"id": "cs-1", "status": "ended"})
        conn.execute(text(row), {"id": "cs-2", "status": "ready"})
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text(row), {"id": "cs-3", "status": "starting"})
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM computer_sessions WHERE org_id = 'org-mig76'"))
    command.downgrade(alembic_config, "0094")
    try:
        with engine.connect() as conn:
            assert not tables(conn) & set(names)
    finally:
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert tables(conn) >= set(names)


def test_0098_computer_devices(engine, alembic_config):
    """0098 (Spec 173) thêm bốn bảng máy của người dùng và `device_id` của phiên: một phiên sống cho mỗi khóa trên máy
    cloud và mỗi máy người dùng riêng; hạ cấp đóng phiên trên máy người, xoá bảng, trả unique index cũ."""
    names = {"computer_devices", "computer_device_pairings", "computer_device_sites", "computer_device_uses"}

    def tables(conn) -> set[str]:
        return set(conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_name LIKE"
                                     " 'computer_device%'")).scalars())

    row = ("INSERT INTO computer_sessions (session_id, org_id, agent_id, principal_id, kind, backend, status,"
           " viewport_width, viewport_height, expires_at, device_id) VALUES (:id, 'org-mig93', 'a', 'user-mig93',"
           " 'browser', :backend, 'ready', 1280, 800, now(), :device)")
    with engine.begin() as conn:
        assert tables(conn) == names
        conn.execute(text("INSERT INTO principals (org_id, principal_id, kind, display_name) VALUES"
                          " ('org-mig93', 'user-mig93', 'user', 'U') ON CONFLICT DO NOTHING"))
        for device in ("cd-1", "cd-2"):
            conn.execute(text("INSERT INTO computer_devices (device_id, org_id, principal_id, name, token_hash) VALUES"
                              " (:id, 'org-mig93', 'user-mig93', 'Laptop', :hash)"), {"id": device, "hash": device})
        conn.execute(text(row), {"id": "cs-93-cloud", "backend": "local", "device": None})
        conn.execute(text(row), {"id": "cs-93-d1", "backend": "device", "device": "cd-1"})
        conn.execute(text(row), {"id": "cs-93-d2", "backend": "device", "device": "cd-2"})
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text(row), {"id": "cs-93-d1b", "backend": "device", "device": "cd-1"})
    with pytest.raises(DBAPIError), engine.begin() as conn:
        conn.execute(text(row), {"id": "cs-93-cloud-b", "backend": "local", "device": None})
    with engine.begin() as conn:  # hạ cấp cần trả unique index cũ: chỉ còn một phiên sống cho khóa
        conn.execute(text("UPDATE computer_sessions SET status = 'ended' WHERE session_id = 'cs-93-cloud'"))
    command.downgrade(alembic_config, "0097")
    try:
        with engine.connect() as conn:
            assert not tables(conn)
            statuses = dict(conn.execute(text("SELECT session_id, status FROM computer_sessions"
                                              " WHERE org_id = 'org-mig93'")).all())
            assert statuses == {"cs-93-cloud": "ended", "cs-93-d1": "ended", "cs-93-d2": "ended"}
    finally:
        with engine.begin() as conn:
            conn.execute(text("DELETE FROM computer_sessions WHERE org_id = 'org-mig93'"))
        command.upgrade(alembic_config, "head")
    with engine.connect() as conn:
        assert tables(conn) == names


def test_0101_existing_root_orgs_keep_the_shared_google_account(engine, alembic_config):
    """0101 (Spec 175 §2): org gốc có trước migration ghi Google `shared` (agent chạy như trước); space không có dòng
    (đọc chế độ của org gốc); org tạo sau migration theo mặc định của danh mục. Hạ cấp xóa bảng và hai cột."""
    def columns(conn) -> set[tuple[str, str]]:
        return set(conn.execute(text("SELECT table_name, column_name FROM information_schema.columns"
                                     " WHERE column_name = 'account_mode'")).all())

    command.downgrade(alembic_config, "0100")
    try:
        with engine.begin() as conn:
            assert columns(conn) == set()
            conn.execute(text("INSERT INTO orgs (org_id, parent_org_id, name, created_by) VALUES"
                              " ('org-mig101', NULL, 'Gốc', 'test'), ('org-mig101-space', 'org-mig101', 'Space', 'test')"))
        command.upgrade(alembic_config, "head")
        with engine.begin() as conn:
            rows = conn.execute(text("SELECT org_id, connector_id, mode, version, updated_by FROM org_connector_modes"
                                     " WHERE org_id LIKE 'org-mig101%'")).all()
            assert rows == [("org-mig101", "google-workspace", "shared", 1, "system:migration-0101")]
            assert columns(conn) == {("audit_events", "account_mode"), ("proposals", "account_mode")}
            with pytest.raises(DBAPIError), conn.begin_nested():
                conn.execute(text("UPDATE org_connector_modes SET mode = 'both' WHERE org_id = 'org-mig101'"))
        command.downgrade(alembic_config, "0100")
        with engine.connect() as conn:
            assert columns(conn) == set()
            assert conn.execute(text("SELECT to_regclass('org_connector_modes')")).scalar() is None
    finally:
        command.upgrade(alembic_config, "head")
        with engine.begin() as conn:
            # Nâng cấp lại cũng ghi `shared` cho org gốc của test khác trong phiên: bỏ để chúng theo mặc định như trước.
            conn.execute(text("DELETE FROM org_connector_modes WHERE updated_by = 'system:migration-0101'"))
            conn.execute(text("DELETE FROM orgs WHERE org_id LIKE 'org-mig101%'"))
