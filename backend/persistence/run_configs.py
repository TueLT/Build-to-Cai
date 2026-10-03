"""Pin run và catalog execution cùng transaction; child kế thừa bundle của parent.

Snapshot pin cả phiên bản graph (Spec 015 §3): run có `graph_version` khác phiên bản hiện hành
(kể cả snapshot tạo trước Spec 015, không có field) không chạy tiếp được, worker kết thúc run với
`graph_version_retired` như tiền lệ `missing_run_configuration`.
"""
import logging
import time
from contextlib import contextmanager

from sqlalchemy import BigInteger, case, cast, func, insert, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from pydantic import ValidationError

from agents.snapshot import GRAPH_VERSION, RuntimeSnapshot
from harness.runtime.budget import TreeLimits, TreeUsage
from persistence.harness_stores import PgRunStore, _run_record, _run_values
from persistence.schema import run_config_snapshots, run_tree_budgets, run_usage, runs

logger = logging.getLogger("cai.budget")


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


_TREE_USAGE = text(
    """
    SELECT model_steps,
           input_tokens - cached_input_tokens + ROUND(cached_input_tokens * CAST(:cached_weight AS double precision))
           + output_tokens AS tokens,
           active_ms + CASE WHEN active_count > 0 AND active_since IS NOT NULL
                            THEN (EXTRACT(EPOCH FROM clock_timestamp() - active_since) * 1000)::bigint
                            ELSE 0 END AS active_ms
    FROM run_tree_budgets WHERE root_run_id = :root
    """
)


class PgTreeBudget:
    """TreeBudgetPort bền (Spec 015 §2, Spec 036): ngân sách của cả cây theo run gốc + sổ usage từng run (`run_usage`).

    `consume` tăng bộ đếm trong một câu lệnh có điều kiện `model_steps < limit`, nên các nhánh chạy song song không
    vượt trần. Lượt bị cắt giữa chừng (crash) vẫn được tính: đếm dư, không đếm thiếu. Thời gian chạy của cây là hợp các
    khoảng `segment` (đếm khoảng đang mở); worker chết giữa khoảng thì khoảng đó còn mở và thời gian tiếp tục tăng — cũng
    đếm dư. Lỗi ghi token/thời gian chỉ log: sổ usage không được làm hỏng run.
    """

    def __init__(self, engine, limits: TreeLimits | int) -> None:
        limits = TreeLimits(steps=limits) if isinstance(limits, int) else limits
        if limits.steps < 1:
            raise ValueError("limit phải >= 1")
        self._engine = engine
        self.limits = limits

    @property
    def limit(self) -> int:
        return self.limits.steps

    @staticmethod
    def _root(conn, run_id: str):
        return conn.execute(_ROOT_OF, {"run_id": run_id}).first()

    @staticmethod
    def _tree_usage(conn, root_run_id: str, weight: float = 1.0) -> TreeUsage:
        row = conn.execute(_TREE_USAGE, {"root": root_run_id, "cached_weight": weight}).first()
        if row is None:
            return TreeUsage()
        return TreeUsage(steps=int(row.model_steps), tokens=int(row.tokens), active_seconds=int(row.active_ms) / 1000)

    @staticmethod
    def _bump_run(conn, root, run_id: str, agent_id: str, **increments: int) -> None:
        statement = pg_insert(run_usage).values(run_id=run_id, org_id=root.org_id, root_run_id=root.run_id,
                                                agent_id=agent_id, **increments)
        conn.execute(statement.on_conflict_do_update(
            index_elements=[run_usage.c.run_id],
            set_={**{key: run_usage.c[key] + value for key, value in increments.items()}, "updated_at": func.now()}))

    def consume(self, run_id: str, *, agent_id: str = "", limit: int | None = None) -> TreeUsage | None:
        limit = self.limits.steps if limit is None else limit
        with self._engine.begin() as conn:
            root = self._root(conn, run_id)
            if root is None or limit < 1:
                return None  # run không nối được về run gốc: fail closed
            statement = pg_insert(run_tree_budgets).values(root_run_id=root.run_id, org_id=root.org_id,
                                                           model_steps=1)
            statement = statement.on_conflict_do_update(
                index_elements=[run_tree_budgets.c.root_run_id],
                set_={"model_steps": run_tree_budgets.c.model_steps + 1, "updated_at": func.now()},
                where=run_tree_budgets.c.model_steps < limit,
            ).returning(run_tree_budgets.c.model_steps)
            if conn.execute(statement).first() is None:
                return None
            if agent_id:
                self._bump_run(conn, root, run_id, agent_id, model_steps=1)
            return self._tree_usage(conn, root.run_id, self.limits.cached_input_weight)

    def release(self, run_id: str, *, agent_id: str = "") -> None:
        """Hoàn một lượt vừa `consume` (Spec 051 §3): lời gọi lỗi tạm thời, run chờ provider rồi chạy lại đúng lượt đó —
        lượt cây không tính hai lần. Không xuống dưới 0."""
        with self._engine.begin() as conn:
            root = self._root(conn, run_id)
            if root is None:
                return
            conn.execute(update(run_tree_budgets).where(run_tree_budgets.c.root_run_id == root.run_id).values(
                model_steps=func.greatest(run_tree_budgets.c.model_steps - 1, 0), updated_at=func.now()))
            if agent_id:
                conn.execute(update(run_usage).where(run_usage.c.run_id == run_id).values(
                    model_steps=func.greatest(run_usage.c.model_steps - 1, 0), updated_at=func.now()))

    def record_provider_wait(self, run_id: str, *, agent_id: str, retries: int, wait_ms: int) -> None:
        """`run_usage.model_retries` / `provider_wait_ms` (Spec 051 §6): chỉ con số; lỗi chỉ log."""
        if retries <= 0 and wait_ms <= 0:
            return
        try:
            with self._engine.begin() as conn:
                root = self._root(conn, run_id)
                if root is not None:
                    self._bump_run(conn, root, run_id, agent_id, model_retries=max(0, int(retries)),
                                   provider_wait_ms=max(0, int(wait_ms)))
        except Exception:
            logger.warning("run %s: không ghi được số lần thử lại/thời gian chờ provider", run_id, exc_info=True)

    def usage(self, run_id: str) -> TreeUsage:
        with self._engine.connect() as conn:
            root = self._root(conn, run_id)
            return TreeUsage() if root is None else self._tree_usage(conn, root.run_id, self.limits.cached_input_weight)

    def record_tokens(self, run_id: str, *, agent_id: str, input_tokens: int, output_tokens: int,
                      cached_input_tokens: int = 0) -> None:
        """Lưu số thô (token vào gồm phần cache, phần cache riêng — Spec 041); trọng số áp lúc đọc ngân sách."""
        cached = min(max(0, cached_input_tokens), max(0, input_tokens))
        with self._engine.begin() as conn:
            root = self._root(conn, run_id)
            if root is None:
                return
            statement = pg_insert(run_tree_budgets).values(root_run_id=root.run_id, org_id=root.org_id,
                                                           input_tokens=input_tokens, output_tokens=output_tokens,
                                                           cached_input_tokens=cached)
            conn.execute(statement.on_conflict_do_update(
                index_elements=[run_tree_budgets.c.root_run_id],
                set_={"input_tokens": run_tree_budgets.c.input_tokens + input_tokens,
                      "output_tokens": run_tree_budgets.c.output_tokens + output_tokens,
                      "cached_input_tokens": run_tree_budgets.c.cached_input_tokens + cached,
                      "updated_at": func.now()}))
            self._bump_run(conn, root, run_id, agent_id, input_tokens=input_tokens, output_tokens=output_tokens,
                           cached_input_tokens=cached)
            # Spec 055 §7: token vào của lời gọi model đầu tiên của run (lần ghi đầu; mọi usage khác của run — rerank,
            # bộ duyệt tự động — đến sau lượt model đầu) để ước lượng phần cố định của lượt kế tiếp.
            if input_tokens > 0:
                conn.execute(update(run_usage).where(run_usage.c.run_id == run_id,
                                                     run_usage.c.first_input_tokens.is_(None))
                             .values(first_input_tokens=input_tokens))

    @contextmanager
    def segment(self, run_id: str, *, agent_id: str):
        root = None
        try:
            with self._engine.begin() as conn:
                root = self._root(conn, run_id)
                if root is not None:
                    statement = pg_insert(run_tree_budgets).values(
                        root_run_id=root.run_id, org_id=root.org_id, active_count=1, active_since=func.clock_timestamp())
                    conn.execute(statement.on_conflict_do_update(
                        index_elements=[run_tree_budgets.c.root_run_id],
                        set_={"active_count": run_tree_budgets.c.active_count + 1,
                              "active_since": case((run_tree_budgets.c.active_count == 0, func.clock_timestamp()),
                                                   else_=run_tree_budgets.c.active_since),
                              "updated_at": func.now()}))
        except Exception:
            logger.warning("run %s: không mở được khoảng tính thời gian của cây", run_id, exc_info=True)
            root = None
        started = time.monotonic()
        try:
            yield
        finally:
            if root is not None:
                self._close_segment(root, run_id, agent_id, int((time.monotonic() - started) * 1000))

    def _close_segment(self, root, run_id: str, agent_id: str, elapsed_ms: int) -> None:
        closing = run_tree_budgets.c.active_count == 1
        try:
            with self._engine.begin() as conn:
                conn.execute(update(run_tree_budgets).where(run_tree_budgets.c.root_run_id == root.run_id).values(
                    active_count=func.greatest(run_tree_budgets.c.active_count - 1, 0),
                    active_ms=run_tree_budgets.c.active_ms + case(
                        (closing & run_tree_budgets.c.active_since.isnot(None),
                         cast(func.extract("epoch", func.clock_timestamp() - run_tree_budgets.c.active_since) * 1000,
                              BigInteger)),
                        else_=0),
                    active_since=case((closing, None), else_=run_tree_budgets.c.active_since),
                    updated_at=func.now()))
                self._bump_run(conn, root, run_id, agent_id, active_ms=max(0, elapsed_ms))
        except Exception:
            logger.warning("run %s: không đóng được khoảng tính thời gian của cây", run_id, exc_info=True)

    def used(self, root_run_id: str) -> int:
        with self._engine.connect() as conn:
            value = conn.execute(select(run_tree_budgets.c.model_steps).where(
                run_tree_budgets.c.root_run_id == root_run_id)).scalar()
        return value or 0
