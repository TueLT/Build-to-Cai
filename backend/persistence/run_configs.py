"""Pin run và catalog execution cùng transaction; child kế thừa bundle của parent.

Snapshot pin cả phiên bản graph (Spec 015 §3): run có `graph_version` khác phiên bản hiện hành
(kể cả snapshot tạo trước Spec 015, không có field) không chạy tiếp được, worker kết thúc run với
`graph_version_retired` như tiền lệ `missing_run_configuration`.
"""
from sqlalchemy import func, insert, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from pydantic import ValidationError

from agents.snapshot import GRAPH_VERSION, RuntimeSnapshot
from persistence.harness_stores import PgRunStore, _run_record, _run_values
from persistence.schema import run_config_snapshots, run_tree_budgets, runs


class MissingRunConfiguration(RuntimeError):
    code = "missing_run_configuration"
    message = "Không thể khôi phục cấu hình đã pin. Cần tạo request mới."


class GraphVersionRetired(MissingRunConfiguration):
    """Run pin phiên bản graph đã ngừng dùng (Spec 015 §3, Q15.7): người dùng tạo request mới."""

    code = "graph_version_retired"
    message = "Run chạy trên phiên bản graph đã ngừng dùng. Cần tạo request mới."


def check_graph_version(raw: dict, run_id: str) -> None:
    pinned = raw.get("graph_version") if isinstance(raw, dict) else None
    if pinned != GRAPH_VERSION:
        raise GraphVersionRetired(f"Run {run_id} pin graph_version={pinned}, hiện hành {GRAPH_VERSION}")


def load_snapshot(conn, run_id: str) -> RuntimeSnapshot:
    row = conn.execute(select(run_config_snapshots.c.snapshot, run_config_snapshots.c.config_version,
                              runs.c.config_version.label("run_version"))
        .join(runs, (runs.c.run_id == run_config_snapshots.c.run_id) &
              (runs.c.org_id == run_config_snapshots.c.org_id))
        .where(runs.c.run_id == run_id)).one_or_none()
    if row is None:
        raise MissingRunConfiguration(f"Run {run_id} thiếu config snapshot; không thể dùng cấu hình hiện tại")
    # Kiểm phiên bản graph trước khi parse: snapshot cũ có thể không còn khớp model hiện hành.
    check_graph_version(row.snapshot, run_id)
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


_ROOT_OF = text(
    """
    WITH RECURSIVE chain AS (
        SELECT run_id, parent_run_id, org_id, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.org_id, c.depth + 1
        FROM runs r JOIN chain c ON r.run_id = c.parent_run_id AND r.org_id = c.org_id
        WHERE c.depth < 64
    )
    SELECT run_id, org_id FROM chain WHERE parent_run_id IS NULL
    """
)


class PgTreeBudget:
    """TreeBudgetPort bền: đếm lượt model của cả cây theo run gốc (Spec 015 §2).

    `consume` tăng bộ đếm trong một câu lệnh có điều kiện `model_steps < limit`, nên các nhánh chạy
    song song không vượt trần. Lượt bị cắt giữa chừng (crash) vẫn được tính: đếm dư, không đếm thiếu.
    """

    def __init__(self, engine, limit: int) -> None:
        if limit < 1:
            raise ValueError("limit phải >= 1")
        self._engine = engine
        self.limit = limit

    def consume(self, run_id: str) -> bool:
        with self._engine.begin() as conn:
            root = conn.execute(_ROOT_OF, {"run_id": run_id}).first()
            if root is None:
                return False  # run không nối được về run gốc: fail closed
            statement = pg_insert(run_tree_budgets).values(root_run_id=root.run_id, org_id=root.org_id,
                                                           model_steps=1)
            statement = statement.on_conflict_do_update(
                index_elements=[run_tree_budgets.c.root_run_id],
                set_={"model_steps": run_tree_budgets.c.model_steps + 1, "updated_at": func.now()},
                where=run_tree_budgets.c.model_steps < self.limit,
            ).returning(run_tree_budgets.c.model_steps)
            return conn.execute(statement).first() is not None

    def used(self, root_run_id: str) -> int:
        with self._engine.connect() as conn:
            value = conn.execute(select(run_tree_budgets.c.model_steps).where(
                run_tree_budgets.c.root_run_id == root_run_id)).scalar()
        return value or 0
