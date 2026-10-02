import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.db_support import alembic_config_for, derived_database_url, ensure_database, migrated_engine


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
