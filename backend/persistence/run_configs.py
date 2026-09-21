"""Pin run và catalog execution cùng transaction; child kế thừa bundle của parent."""
from sqlalchemy import insert, select
from pydantic import ValidationError

from agents.snapshot import RuntimeSnapshot
from persistence.harness_stores import PgRunStore, _run_record, _run_values
from persistence.schema import run_config_snapshots, runs


class MissingRunConfiguration(RuntimeError):
    pass


def load_snapshot(conn, run_id: str) -> RuntimeSnapshot:
    row = conn.execute(select(run_config_snapshots.c.snapshot, run_config_snapshots.c.config_version,
                              runs.c.config_version.label("run_version"))
        .join(runs, (runs.c.run_id == run_config_snapshots.c.run_id) &
              (runs.c.org_id == run_config_snapshots.c.org_id))
        .where(runs.c.run_id == run_id)).one_or_none()
    if row is None:
        raise MissingRunConfiguration(f"Run {run_id} thiếu config snapshot; không thể dùng cấu hình hiện tại")
    try:
        snapshot = RuntimeSnapshot.model_validate(row.snapshot)
    except ValidationError as exc:
        raise MissingRunConfiguration(f"Run {run_id} có config snapshot không hợp lệ") from exc
    if snapshot.version != row.config_version or row.run_version != row.config_version:
        raise MissingRunConfiguration(f"Run {run_id} có config snapshot không khớp version")
    return snapshot


class PgPinnedRunStore(PgRunStore):
    def __init__(self, engine, snapshot: RuntimeSnapshot):
        super().__init__(engine)
        self._snapshot = RuntimeSnapshot.model_validate(snapshot.model_dump(mode="json"))

    def create(self, run):
        with self._engine.begin() as conn:
            snapshot = load_snapshot(conn, run.parent_run_id) if run.parent_run_id else self._snapshot
            if snapshot.version != self._snapshot.version:
                raise MissingRunConfiguration("Graph không khớp config snapshot của parent")
            if run.agent_id not in {agent.agent_id for agent in snapshot.agents}:
                raise MissingRunConfiguration("Agent không có trong config snapshot")
            values = _run_values(run.model_dump()) | {"config_version": snapshot.version}
            row = conn.execute(insert(runs).values(**values).returning(runs)).one()
            conn.execute(insert(run_config_snapshots).values(run_id=run.run_id, org_id=run.org_id,
                config_version=snapshot.version, snapshot=snapshot.model_dump(mode="json")))
        return _run_record(row)
