"""Schema platform tuần 1 (Spec 003 §2, ADR 005): đề xuất để review trong PR.

Sinh từ persistence/schema.py; thêm tay extension pgvector và trigger append-only cho decisions.

Revision ID: 0001
Revises: 
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = '0001'
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table('conversations',
    sa.Column('conversation_id', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('created_by', sa.Text(), nullable=False),
    sa.Column('target_agent_id', sa.Text(), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.PrimaryKeyConstraint('conversation_id', name=op.f('pk_conversations')),
    sa.UniqueConstraint('org_id', 'conversation_id', name=op.f('uq_conversations_org_id_conversation_id'))
    )
    op.create_table('idempotency_keys',
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('requester_id', sa.Text(), nullable=False),
    sa.Column('operation', sa.Text(), nullable=False),
    sa.Column('idempotency_key', sa.Text(), nullable=False),
    sa.Column('payload_digest', sa.Text(), nullable=False),
    sa.Column('result_ref', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('org_id', 'requester_id', 'operation', 'idempotency_key', name=op.f('pk_idempotency_keys'))
    )
    op.create_table('notifications',
    sa.Column('notification_id', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('recipient_id', sa.Text(), nullable=False),
    sa.Column('sequence', sa.BigInteger(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('target_ref', sa.Text(), nullable=False),
    sa.Column('summary', sa.Text(), nullable=False),
    sa.Column('source_effect_key', sa.Text(), nullable=True),
    sa.Column('read_at', postgresql.TIMESTAMP(timezone=True), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('notification_id', name=op.f('pk_notifications')),
    sa.UniqueConstraint('org_id', 'recipient_id', 'sequence', name=op.f('uq_notifications_org_id_recipient_id_sequence')),
    sa.UniqueConstraint('org_id', 'source_effect_key', 'recipient_id', name=op.f('uq_notifications_org_id_source_effect_key_recipient_id'))
    )
    op.create_table('outbox_events',
    sa.Column('event_id', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('aggregate_type', sa.Text(), nullable=False),
    sa.Column('aggregate_id', sa.Text(), nullable=False),
    sa.Column('aggregate_version', sa.BigInteger(), nullable=True),
    sa.Column('event_type', sa.Text(), nullable=False),
    sa.Column('schema_version', sa.Text(), nullable=False),
    sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('audience', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('correlation_id', sa.Text(), nullable=False),
    sa.Column('causation_id', sa.Text(), nullable=True),
    sa.Column('delivery_seq', sa.BigInteger(), nullable=True),
    sa.Column('dispatched_at', postgresql.TIMESTAMP(timezone=True), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.PrimaryKeyConstraint('event_id', name=op.f('pk_outbox_events')),
    sa.UniqueConstraint('delivery_seq', name=op.f('uq_outbox_events_delivery_seq'))
    )
    op.create_index('ix_outbox_events_undispatched', 'outbox_events', ['created_at'], unique=False, postgresql_where=sa.text('delivery_seq IS NULL'))
    op.create_table('routines',
    sa.Column('routine_id', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('creator_id', sa.Text(), nullable=False),
    sa.Column('agent_id', sa.Text(), nullable=False),
    sa.Column('task_content', sa.Text(), nullable=False),
    sa.Column('schedule', sa.Text(), nullable=False),
    sa.Column('timezone', sa.Text(), nullable=False),
    sa.Column('enabled', sa.Boolean(), server_default=sa.text('true'), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.PrimaryKeyConstraint('routine_id', name=op.f('pk_routines')),
    sa.UniqueConstraint('org_id', 'routine_id', name=op.f('uq_routines_org_id_routine_id'))
    )
    op.create_table('messages',
    sa.Column('message_id', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('conversation_id', sa.Text(), nullable=False),
    sa.Column('sequence', sa.BigInteger(), nullable=False),
    sa.Column('author_ref', sa.Text(), nullable=False),
    sa.Column('request_id', sa.Text(), nullable=True),
    sa.Column('run_id', sa.Text(), nullable=True),
    sa.Column('text', sa.Text(), nullable=True),
    sa.Column('content_ref', sa.Text(), nullable=True),
    sa.Column('source_refs', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint('text IS NOT NULL OR content_ref IS NOT NULL', name=op.f('ck_messages_has_content')),
    sa.ForeignKeyConstraint(['org_id', 'conversation_id'], ['conversations.org_id', 'conversations.conversation_id'], name=op.f('fk_messages_org_id_conversation_id_conversations')),
    sa.PrimaryKeyConstraint('message_id', name=op.f('pk_messages')),
    sa.UniqueConstraint('org_id', 'conversation_id', 'sequence', name=op.f('uq_messages_org_id_conversation_id_sequence')),
    sa.UniqueConstraint('org_id', 'message_id', name=op.f('uq_messages_org_id_message_id'))
    )
    op.create_table('routine_occurrences',
    sa.Column('occurrence_id', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('routine_id', sa.Text(), nullable=False),
    sa.Column('scheduled_at', postgresql.TIMESTAMP(timezone=True), nullable=False),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('request_id', sa.Text(), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('submitted', 'skipped', 'failed')", name=op.f('ck_routine_occurrences_status')),
    sa.ForeignKeyConstraint(['org_id', 'routine_id'], ['routines.org_id', 'routines.routine_id'], name=op.f('fk_routine_occurrences_org_id_routine_id_routines')),
    sa.PrimaryKeyConstraint('occurrence_id', name=op.f('pk_routine_occurrences')),
    sa.UniqueConstraint('org_id', 'routine_id', 'scheduled_at', name=op.f('uq_routine_occurrences_org_id_routine_id_scheduled_at'))
    )
    op.create_table('tasks',
    sa.Column('task_id', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('requester_id', sa.Text(), nullable=False),
    sa.Column('assignee_ref', sa.Text(), nullable=False),
    sa.Column('objective', sa.Text(), nullable=False),
    sa.Column('conversation_id', sa.Text(), nullable=True),
    sa.Column('source_task_id', sa.Text(), nullable=True),
    sa.Column('status', sa.Text(), server_default=sa.text("'open'"), nullable=False),
    sa.Column('result_ref', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.CheckConstraint("status IN ('open', 'in_progress', 'waiting', 'completed', 'failed', 'cancelled')", name=op.f('ck_tasks_status')),
    sa.ForeignKeyConstraint(['org_id', 'conversation_id'], ['conversations.org_id', 'conversations.conversation_id'], name=op.f('fk_tasks_org_id_conversation_id_conversations')),
    sa.ForeignKeyConstraint(['org_id', 'source_task_id'], ['tasks.org_id', 'tasks.task_id'], name=op.f('fk_tasks_org_id_source_task_id_tasks')),
    sa.PrimaryKeyConstraint('task_id', name=op.f('pk_tasks')),
    sa.UniqueConstraint('org_id', 'task_id', name=op.f('uq_tasks_org_id_task_id'))
    )
    op.create_table('turn_requests',
    sa.Column('request_id', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('conversation_id', sa.Text(), nullable=False),
    sa.Column('requester_id', sa.Text(), nullable=False),
    sa.Column('enqueue_sequence', sa.BigInteger(), nullable=False),
    sa.Column('message_id', sa.Text(), nullable=False),
    sa.Column('target_agent_id', sa.Text(), nullable=False),
    sa.Column('status', sa.Text(), server_default=sa.text("'queued'"), nullable=False),
    sa.Column('run_id', sa.Text(), nullable=True),
    sa.Column('claimed_at', postgresql.TIMESTAMP(timezone=True), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.CheckConstraint("status IN ('queued', 'active', 'finished', 'cancelled')", name=op.f('ck_turn_requests_status')),
    sa.ForeignKeyConstraint(['org_id', 'conversation_id'], ['conversations.org_id', 'conversations.conversation_id'], name=op.f('fk_turn_requests_org_id_conversation_id_conversations')),
    sa.ForeignKeyConstraint(['org_id', 'message_id'], ['messages.org_id', 'messages.message_id'], name=op.f('fk_turn_requests_org_id_message_id_messages')),
    sa.PrimaryKeyConstraint('request_id', name=op.f('pk_turn_requests')),
    sa.UniqueConstraint('org_id', 'conversation_id', 'enqueue_sequence', name=op.f('uq_turn_requests_org_id_conversation_id_enqueue_sequence')),
    sa.UniqueConstraint('org_id', 'request_id', name=op.f('uq_turn_requests_org_id_request_id'))
    )
    op.create_index('ix_turn_requests_queued', 'turn_requests', ['status', 'created_at'], unique=False, postgresql_where=sa.text("status = 'queued'"))
    op.create_index('uq_turn_requests_one_active_per_conversation', 'turn_requests', ['org_id', 'conversation_id'], unique=True, postgresql_where=sa.text("status = 'active'"))
    op.create_table('runs',
    sa.Column('run_id', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('request_id', sa.Text(), nullable=True),
    sa.Column('task_id', sa.Text(), nullable=True),
    sa.Column('conversation_id', sa.Text(), nullable=True),
    sa.Column('initiator_id', sa.Text(), nullable=False),
    sa.Column('agent_id', sa.Text(), nullable=False),
    sa.Column('config_version', sa.Text(), nullable=True),
    sa.Column('execution_scope_ref', sa.Text(), nullable=False),
    sa.Column('parent_run_id', sa.Text(), nullable=True),
    sa.Column('objective', sa.Text(), nullable=False),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('wait_reason', sa.Text(), nullable=True),
    sa.Column('proposal', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('last_decision', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('output', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('failure', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.CheckConstraint("status IN ('queued', 'running', 'waiting_children', 'waiting_human', 'succeeded', 'failed', 'cancelled')", name=op.f('ck_runs_status')),
    sa.CheckConstraint("wait_reason IS NULL OR wait_reason IN ('approval', 'access', 'input')", name=op.f('ck_runs_wait_reason')),
    sa.ForeignKeyConstraint(['org_id', 'conversation_id'], ['conversations.org_id', 'conversations.conversation_id'], name=op.f('fk_runs_org_id_conversation_id_conversations')),
    sa.ForeignKeyConstraint(['org_id', 'parent_run_id'], ['runs.org_id', 'runs.run_id'], name=op.f('fk_runs_org_id_parent_run_id_runs')),
    sa.ForeignKeyConstraint(['org_id', 'request_id'], ['turn_requests.org_id', 'turn_requests.request_id'], name=op.f('fk_runs_org_id_request_id_turn_requests')),
    sa.ForeignKeyConstraint(['org_id', 'task_id'], ['tasks.org_id', 'tasks.task_id'], name=op.f('fk_runs_org_id_task_id_tasks')),
    sa.PrimaryKeyConstraint('run_id', name=op.f('pk_runs')),
    sa.UniqueConstraint('org_id', 'run_id', name=op.f('uq_runs_org_id_run_id'))
    )
    op.create_index('ix_runs_parent', 'runs', ['parent_run_id'], unique=False)
    op.create_table('assignments',
    sa.Column('assignment_id', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('parent_run_id', sa.Text(), nullable=False),
    sa.Column('child_run_id', sa.Text(), nullable=False),
    sa.Column('delegation_key', sa.Text(), nullable=False),
    sa.Column('target_agent_id', sa.Text(), nullable=False),
    sa.Column('objective', sa.Text(), nullable=False),
    sa.Column('input_refs', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
    sa.Column('allowed_scope_ref', sa.Text(), nullable=False),
    sa.Column('status', sa.Text(), server_default=sa.text("'pending_dispatch'"), nullable=False),
    sa.Column('result', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('pending_dispatch', 'dispatched', 'completed')", name=op.f('ck_assignments_status')),
    sa.ForeignKeyConstraint(['org_id', 'parent_run_id'], ['runs.org_id', 'runs.run_id'], name=op.f('fk_assignments_org_id_parent_run_id_runs')),
    sa.PrimaryKeyConstraint('assignment_id', name=op.f('pk_assignments')),
    sa.UniqueConstraint('child_run_id', name=op.f('uq_assignments_child_run_id')),
    sa.UniqueConstraint('org_id', 'parent_run_id', 'delegation_key', name=op.f('uq_assignments_org_id_parent_run_id_delegation_key'))
    )
    op.create_table('proposals',
    sa.Column('proposal_id', sa.Text(), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('run_id', sa.Text(), nullable=False),
    sa.Column('action', sa.Text(), nullable=False),
    sa.Column('recipient_ref', sa.Text(), nullable=False),
    sa.Column('approver_ref', sa.Text(), nullable=False),
    sa.Column('payload_ref', sa.Text(), nullable=False),
    sa.Column('payload', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('content_digest', sa.Text(), nullable=False),
    sa.Column('status', sa.Text(), server_default=sa.text("'pending'"), nullable=False),
    sa.Column('expires_at', postgresql.TIMESTAMP(timezone=True), nullable=False),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.CheckConstraint("status IN ('pending', 'approved', 'rejected', 'superseded')", name=op.f('ck_proposals_status')),
    sa.CheckConstraint('revision >= 1', name=op.f('ck_proposals_revision_positive')),
    sa.ForeignKeyConstraint(['org_id', 'run_id'], ['runs.org_id', 'runs.run_id'], name=op.f('fk_proposals_org_id_run_id_runs')),
    sa.PrimaryKeyConstraint('proposal_id', 'revision', name=op.f('pk_proposals')),
    sa.UniqueConstraint('org_id', 'proposal_id', 'revision', name=op.f('uq_proposals_org_id_proposal_id_revision')),
    sa.UniqueConstraint('payload_ref', name=op.f('uq_proposals_payload_ref'))
    )
    op.create_table('runtime_outcomes',
    sa.Column('activation_id', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('run_id', sa.Text(), nullable=False),
    sa.Column('outcome_kind', sa.Text(), nullable=False),
    sa.Column('payload_digest', sa.Text(), nullable=False),
    sa.Column('receipt_ref', sa.Text(), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("outcome_kind IN ('tool_request', 'delegate', 'human_request', 'final', 'failure')", name=op.f('ck_runtime_outcomes_outcome_kind')),
    sa.ForeignKeyConstraint(['org_id', 'run_id'], ['runs.org_id', 'runs.run_id'], name=op.f('fk_runtime_outcomes_org_id_run_id_runs')),
    sa.UniqueConstraint('org_id', 'activation_id', name=op.f('uq_runtime_outcomes_org_id_activation_id'))
    )
    op.create_table('decisions',
    sa.Column('decision_id', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('proposal_id', sa.Text(), nullable=False),
    sa.Column('revision', sa.Integer(), nullable=False),
    sa.Column('actor_id', sa.Text(), nullable=False),
    sa.Column('choice', sa.Text(), nullable=False),
    sa.Column('comment', sa.Text(), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("choice <> 'revise' OR (comment IS NOT NULL AND comment <> '')", name=op.f('ck_decisions_revise_has_comment')),
    sa.CheckConstraint("choice IN ('approve', 'reject', 'revise')", name=op.f('ck_decisions_choice')),
    sa.ForeignKeyConstraint(['org_id', 'proposal_id', 'revision'], ['proposals.org_id', 'proposals.proposal_id', 'proposals.revision'], name=op.f('fk_decisions_org_id_proposal_id_revision_proposals')),
    sa.PrimaryKeyConstraint('decision_id', name=op.f('pk_decisions'))
    )
    # Decision append-only (Spec 003 §2): DB từ chối UPDATE/DELETE.
    op.execute(
        """
        CREATE FUNCTION decisions_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'decisions là append-only';
        END;
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER decisions_append_only BEFORE UPDATE OR DELETE ON decisions "
        "FOR EACH ROW EXECUTE FUNCTION decisions_append_only()"
    )
    op.create_table('effects',
    sa.Column('effect_key', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('handoff_id', sa.Text(), nullable=True),
    sa.Column('proposal_id', sa.Text(), nullable=True),
    sa.Column('proposal_revision', sa.Integer(), nullable=True),
    sa.Column('requester_id', sa.Text(), nullable=False),
    sa.Column('run_id', sa.Text(), nullable=False),
    sa.Column('payload_digest', sa.Text(), nullable=False),
    sa.Column('status', sa.Text(), server_default=sa.text("'pending'"), nullable=False),
    sa.Column('failure_code', sa.Text(), nullable=True),
    sa.Column('created_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('version', sa.Integer(), server_default=sa.text('0'), nullable=False),
    sa.CheckConstraint("status IN ('pending', 'waiting_access', 'succeeded', 'failed')", name=op.f('ck_effects_status')),
    sa.ForeignKeyConstraint(['org_id', 'proposal_id', 'proposal_revision'], ['proposals.org_id', 'proposals.proposal_id', 'proposals.revision'], name=op.f('fk_effects_org_id_proposal_id_proposal_revision_proposals')),
    sa.ForeignKeyConstraint(['org_id', 'run_id'], ['runs.org_id', 'runs.run_id'], name=op.f('fk_effects_org_id_run_id_runs')),
    sa.PrimaryKeyConstraint('effect_key', name=op.f('pk_effects')),
    sa.UniqueConstraint('handoff_id', name=op.f('uq_effects_handoff_id')),
    sa.UniqueConstraint('org_id', 'effect_key', name=op.f('uq_effects_org_id_effect_key'))
    )
    op.create_table('receipts',
    sa.Column('effect_key', sa.Text(), nullable=False),
    sa.Column('org_id', sa.Text(), nullable=False),
    sa.Column('proposal_id', sa.Text(), nullable=True),
    sa.Column('proposal_revision', sa.Integer(), nullable=True),
    sa.Column('task_id', sa.Text(), nullable=False),
    sa.Column('notification_id', sa.Text(), nullable=False),
    sa.Column('committed_at', postgresql.TIMESTAMP(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.ForeignKeyConstraint(['org_id', 'effect_key'], ['effects.org_id', 'effects.effect_key'], name=op.f('fk_receipts_org_id_effect_key_effects')),
    sa.ForeignKeyConstraint(['org_id', 'task_id'], ['tasks.org_id', 'tasks.task_id'], name=op.f('fk_receipts_org_id_task_id_tasks')),
    sa.PrimaryKeyConstraint('effect_key', name=op.f('pk_receipts'))
    )


def downgrade() -> None:
    op.drop_table('receipts')
    op.drop_table('effects')
    op.drop_table('decisions')
    op.execute("DROP FUNCTION decisions_append_only()")
    op.drop_table('runtime_outcomes')
    op.drop_table('proposals')
    op.drop_table('assignments')
    op.drop_index('ix_runs_parent', table_name='runs')
    op.drop_table('runs')
    op.drop_index('uq_turn_requests_one_active_per_conversation', table_name='turn_requests', postgresql_where=sa.text("status = 'active'"))
    op.drop_index('ix_turn_requests_queued', table_name='turn_requests', postgresql_where=sa.text("status = 'queued'"))
    op.drop_table('turn_requests')
    op.drop_table('tasks')
    op.drop_table('routine_occurrences')
    op.drop_table('messages')
    op.drop_table('routines')
    op.drop_index('ix_outbox_events_undispatched', table_name='outbox_events', postgresql_where=sa.text('delivery_seq IS NULL'))
    op.drop_table('outbox_events')
    op.drop_table('notifications')
    op.drop_table('idempotency_keys')
    op.drop_table('conversations')
