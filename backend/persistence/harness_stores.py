"""RunStore và AssignmentStore của harness trên PostgreSQL (Spec 003 §2)."""

from typing import Any

from sqlalchemy import Engine, func, insert, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from harness.coordination.orchestrator import AssignmentRecord, RunRecord
from persistence.schema import assignments, runs

# RunRecord.scope_ref ↔ cột execution_scope_ref; các field khác trùng tên cột.
_RUN_FIELD_TO_COLUMN = {"scope_ref": "execution_scope_ref"}
_RUN_COLUMN_TO_FIELD = {v: k for k, v in _RUN_FIELD_TO_COLUMN.items()}


def _run_values(fields: dict[str, Any]) -> dict[str, Any]:
    return {_RUN_FIELD_TO_COLUMN.get(k, k): v for k, v in fields.items()}


def _run_record(row: Any) -> RunRecord:
    data = {_RUN_COLUMN_TO_FIELD.get(k, k): v for k, v in row._mapping.items()}
    return RunRecord.model_validate({k: data[k] for k in RunRecord.model_fields if k in data})


def _assignment_record(row: Any) -> AssignmentRecord:
    data = dict(row._mapping)
    return AssignmentRecord.model_validate({k: data[k] for k in AssignmentRecord.model_fields})


class PgRunStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def create(self, run: RunRecord) -> RunRecord:
        with self._engine.begin() as conn:
            row = conn.execute(insert(runs).values(**_run_values(run.model_dump())).returning(runs)).one()
        return _run_record(row)

    def get(self, run_id: str) -> RunRecord:
        with self._engine.connect() as conn:
            row = conn.execute(select(runs).where(runs.c.run_id == run_id)).one_or_none()
        if row is None:
            raise KeyError(run_id)
        return _run_record(row)

    def update(self, run_id: str, *, expected_status: set[str] | None = None, **changes: Any) -> RunRecord | None:
        """Compare-and-set trong một câu UPDATE; trả None nếu status không nằm trong expected_status."""
        statement = (
            update(runs)
            .where(runs.c.run_id == run_id)
            .values(**_run_values(changes), version=runs.c.version + 1, updated_at=func.now())
        )
        if expected_status is not None:
            statement = statement.where(runs.c.status.in_(sorted(expected_status)))
        with self._engine.begin() as conn:
            row = conn.execute(statement.returning(runs)).one_or_none()
        if row is None:
            if expected_status is None:
                raise KeyError(run_id)
            return None
        return _run_record(row)


class PgAssignmentStore:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def create(self, assignment: AssignmentRecord) -> AssignmentRecord:
        """Idempotent theo (org_id, parent_run_id, delegation_key): trả bản đã có."""
        values = assignment.model_dump()
        with self._engine.begin() as conn:
            row = conn.execute(
                pg_insert(assignments)
                .values(**values)
                .on_conflict_do_nothing(index_elements=["org_id", "parent_run_id", "delegation_key"])
                .returning(assignments)
            ).one_or_none()
            if row is None:
                row = conn.execute(
                    select(assignments).where(
                        assignments.c.org_id == assignment.org_id,
                        assignments.c.parent_run_id == assignment.parent_run_id,
                        assignments.c.delegation_key == assignment.delegation_key,
                    )
                ).one()
        return _assignment_record(row)

    def get(self, assignment_id: str) -> AssignmentRecord:
        with self._engine.connect() as conn:
            row = conn.execute(select(assignments).where(assignments.c.assignment_id == assignment_id)).one_or_none()
        if row is None:
            raise KeyError(assignment_id)
        return _assignment_record(row)

    def list_for_parent(self, parent_run_id: str) -> list[AssignmentRecord]:
        with self._engine.connect() as conn:
            rows = conn.execute(
                select(assignments)
                .where(assignments.c.parent_run_id == parent_run_id)
                .order_by(assignments.c.created_at, assignments.c.assignment_id)
            ).all()
        return [_assignment_record(row) for row in rows]

    def mark_dispatched(self, assignment_id: str) -> bool:
        with self._engine.begin() as conn:
            row = conn.execute(
                update(assignments)
                .where(assignments.c.assignment_id == assignment_id, assignments.c.status == "pending_dispatch")
                .values(status="dispatched", updated_at=func.now())
                .returning(assignments.c.assignment_id)
            ).one_or_none()
        return row is not None

    def record_result(self, assignment_id: str, result: dict[str, Any]) -> bool:
        """Chỉ ghi lần đầu; kết quả trùng không ghi đè."""
        with self._engine.begin() as conn:
            row = conn.execute(
                update(assignments)
                .where(assignments.c.assignment_id == assignment_id, assignments.c.result.is_(None))
                .values(result=result, status="completed", updated_at=func.now())
                .returning(assignments.c.assignment_id)
            ).one_or_none()
        return row is not None
