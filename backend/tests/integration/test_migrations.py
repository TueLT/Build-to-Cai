import pytest
from alembic import command
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError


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
                " VALUES ('p-ao', 1, 'org-ao', 'run-ao', 'create_hr_handoff', 'hr', 'ops', 'p-ao/r1', '{}', 'd',"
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
