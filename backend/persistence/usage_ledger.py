"""Sổ usage, chi phí và hạn mức tháng của org (Spec 122 §3–§5).

- `record`: một `UsageEvent` (harness.runtime.metering) → cộng vào dòng giờ của `model_usage_hourly` và vào chi phí của
  run (`run_usage.cost_micros`, `platform_cost_micros`). Chi phí micro-USD theo bảng giá lúc ghi.
- Hạn mức: chi tiêu bằng khóa nền tảng của cả tenant (org gốc + space) trong tháng dương lịch UTC, so với hạn mức của
  org gốc (`org_usage_caps`, không có dòng = `CAI_FREE_TIER_MONTHLY_CAP_USD`, mặc định 10). Khóa riêng của org (BYOK) chỉ
  đo, không tính vào hạn mức.
- Trạng thái (`Allowance.state`): `ok`; `warning` từ 80%; `reached` từ 100% (không nhận yêu cầu mới); `exhausted` từ
  100% + phần du di (10% hạn mức, tối thiểu $0.50): lượt model trả bằng khóa nền tảng dừng (quy tắc ST-7, Spec 122 §4).
- Vượt 80% và 100% lần đầu trong tháng: báo cho admin của org gốc (một lần mỗi ngưỡng mỗi tháng).
- `allowance` cache ngắn trong process (`ALLOWANCE_CACHE_SECONDS`) và cộng dồn chi tiêu của chính process ngay khi ghi,
  để kiểm mỗi lượt model không tốn một truy vấn.
"""

import logging
import math
import os
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import case, func, literal, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, Engine

from harness.runtime.metering import UsageEvent
from harness.runtime.pricing import PriceTable
from persistence.orgs import root_org
from persistence.schema import model_usage_hourly, org_usage_caps, run_usage
from persistence.tenancy import current_org

logger = logging.getLogger(__name__)

CAP_ENV = "CAI_FREE_TIER_MONTHLY_CAP_USD"
DEFAULT_CAP_USD = 10.0
MICROS_PER_USD = 1_000_000
WARNING_FRACTION = 0.8
GRACE_FRACTION = 0.10
GRACE_MIN_MICROS = 500_000
ALLOWANCE_CACHE_SECONDS = 10.0
UNATTRIBUTED = "_platform"

State = Literal["ok", "warning", "reached", "exhausted"]

_ROOT_RUN = text(
    """
    WITH RECURSIVE chain AS (
        SELECT run_id, parent_run_id, org_id, agent_id, 0 AS depth FROM runs WHERE run_id = :run_id
        UNION ALL
        SELECT r.run_id, r.parent_run_id, r.org_id, r.agent_id, c.depth + 1
        FROM runs r JOIN chain c ON r.run_id = c.parent_run_id AND r.org_id = c.org_id
        WHERE c.depth < 64
    )
    SELECT run_id FROM chain WHERE parent_run_id IS NULL
    """
)


class CapConfigurationError(ValueError):
    pass


def default_cap_micros(env: Mapping[str, str] | None = None) -> int:
    raw = ((os.environ if env is None else env).get(CAP_ENV) or "").strip()
    if not raw:
        return round(DEFAULT_CAP_USD * MICROS_PER_USD)
    try:
        value = float(raw)
    except ValueError:
        raise CapConfigurationError(f"{CAP_ENV} phải là số USD (ví dụ 10)") from None
    if not math.isfinite(value) or value < 0:
        raise CapConfigurationError(f"{CAP_ENV} phải là số USD không âm")
    return round(value * MICROS_PER_USD)


def month_bounds(now: datetime) -> tuple[datetime, datetime]:
    start = now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end = start.replace(year=start.year + 1, month=1) if start.month == 12 else start.replace(month=start.month + 1)
    return start, end


def grace_micros(cap: int) -> int:
    return max(GRACE_MIN_MICROS, round(cap * GRACE_FRACTION))


@dataclass(frozen=True)
class Allowance:
    billing_org_id: str
    period_start: datetime
    period_end: datetime
    cap_micros: int | None  # None = không giới hạn
    spent_micros: int  # chi tiêu bằng khóa nền tảng trong tháng
    byok_micros: int = 0

    @property
    def state(self) -> State:
        cap = self.cap_micros
        if cap is None:
            return "ok"
        if self.spent_micros >= cap + grace_micros(cap):
            return "exhausted"
        if self.spent_micros >= cap:
            return "reached"
        if self.spent_micros >= cap * WARNING_FRACTION:
            return "warning"
        return "ok"

    @property
    def blocks_new_work(self) -> bool:
        return self.state in ("reached", "exhausted")

    @property
    def blocks_platform_turns(self) -> bool:
        return self.state == "exhausted"


Notifier = Callable[[str, str, Allowance], None]  # (org gốc, `warning` | `reached`, hạn mức)


def cap_micros(conn: Connection, billing_org_id: str, env: Mapping[str, str] | None = None) -> int | None:
    row = conn.execute(select(org_usage_caps.c.monthly_cap_micros, org_usage_caps.c.unlimited).where(
        org_usage_caps.c.org_id == billing_org_id)).first()
    if row is None:
        return default_cap_micros(env)
    return None if row.unlimited else int(row.monthly_cap_micros)


def month_spend(conn: Connection, billing_org_id: str, start: datetime, end: datetime) -> tuple[int, int]:
    """(chi tiêu bằng khóa nền tảng, chi tiêu bằng khóa riêng) của tenant trong [start, end)."""
    row = conn.execute(select(
        func.coalesce(func.sum(case((model_usage_hourly.c.billing == "platform", model_usage_hourly.c.cost_micros),
                                    else_=0)), 0),
        func.coalesce(func.sum(case((model_usage_hourly.c.billing == "byok", model_usage_hourly.c.cost_micros),
                                    else_=0)), 0),
    ).where(model_usage_hourly.c.billing_org_id == billing_org_id, model_usage_hourly.c.hour >= start,
            model_usage_hourly.c.hour < end)).one()
    return int(row[0]), int(row[1])


def read_allowance(conn: Connection, billing_org_id: str, now: datetime,
                   env: Mapping[str, str] | None = None) -> Allowance:
    start, end = month_bounds(now)
    platform, byok = month_spend(conn, billing_org_id, start, end)
    return Allowance(billing_org_id=billing_org_id, period_start=start, period_end=end,
                     cap_micros=cap_micros(conn, billing_org_id, env), spent_micros=platform, byok_micros=byok)


class UsageLedger:
    """Sổ PostgreSQL của `Meter` (worker, API) và cổng hạn mức. `notify` gửi thông báo ngưỡng (None = không gửi)."""

    def __init__(self, engine: Engine, prices: PriceTable, *, notify: Notifier | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC),
                 monotonic: Callable[[], float] = time.monotonic, cache_seconds: float = ALLOWANCE_CACHE_SECONDS,
                 env: Mapping[str, str] | None = None) -> None:
        self._engine = engine
        self._prices = prices
        self._notify = notify
        self._clock = clock
        self._monotonic = monotonic
        self._cache_seconds = cache_seconds
        self._env = env
        self._lock = threading.Lock()
        self._allowances: dict[str, tuple[float, Allowance]] = {}
        self._roots: dict[str, str] = {}
        self._notified: set[tuple[str, str, str]] = set()

    # --- Ghi ---

    def cost_micros(self, event: UsageEvent) -> tuple[int, bool]:
        if event.tool is not None:
            return self._prices.tool_cost_micros(event.tool)
        return self._prices.cost_micros(event.provider, event.model, event.usage)

    def record(self, event: UsageEvent) -> None:
        cost, priced = self.cost_micros(event)
        scope = event.scope
        usage = event.usage
        with self._engine.begin() as conn:
            # Thiếu org trong phạm vi đo → org của phạm vi DB hiện hành (Spec 110); vẫn thiếu thì dòng không gán org.
            org = scope.org_id or current_org() or UNATTRIBUTED
            billing_org = UNATTRIBUTED if org == UNATTRIBUTED else self._root(conn, org)
            values = dict(calls=1, unpriced_calls=0 if priced or event.tool else 1,
                          input_tokens=usage.input_tokens, cached_input_tokens=usage.cached_input_tokens,
                          cache_write_tokens=usage.cache_write_tokens, output_tokens=usage.output_tokens,
                          cost_micros=cost)
            statement = pg_insert(model_usage_hourly).values(
                org_id=org, hour=func.date_trunc("hour", func.now()), provider=event.provider,
                model=event.model or "unknown", billing=event.billing, purpose=scope.purpose,
                billing_org_id=billing_org, **values)
            conn.execute(statement.on_conflict_do_update(
                index_elements=[model_usage_hourly.c.org_id, model_usage_hourly.c.hour, model_usage_hourly.c.provider,
                                model_usage_hourly.c.model, model_usage_hourly.c.billing,
                                model_usage_hourly.c.purpose],
                set_={**{key: model_usage_hourly.c[key] + value for key, value in values.items()},
                      "updated_at": func.now()}))
            if scope.run_id and cost:
                self._bump_run(conn, scope.run_id, scope.agent_id, cost, event.billing == "platform")
        if event.billing == "platform" and cost and billing_org != UNATTRIBUTED:
            self._spent(billing_org, cost)

    @staticmethod
    def _bump_run(conn: Connection, run_id: str, agent_id: str | None, cost: int, platform: bool) -> None:
        increments = {"cost_micros": cost, "platform_cost_micros": cost if platform else 0}
        row = conn.execute(select(literal(1)).select_from(run_usage).where(run_usage.c.run_id == run_id)).first()
        if row is not None:
            conn.execute(run_usage.update().where(run_usage.c.run_id == run_id).values(
                **{key: run_usage.c[key] + value for key, value in increments.items()}, updated_at=func.now()))
            return
        # Lời gọi đầu của run: dòng usage chưa có (sổ token ghi sau response) → tạo như `PgTreeBudget._bump_run`.
        root = conn.execute(_ROOT_RUN, {"run_id": run_id}).scalar()
        org = conn.execute(text("SELECT org_id, agent_id FROM runs WHERE run_id = :run_id"), {"run_id": run_id}).first()
        if root is None or org is None:
            return
        statement = pg_insert(run_usage).values(run_id=run_id, org_id=org.org_id, root_run_id=root,
                                                agent_id=agent_id or org.agent_id, **increments)
        conn.execute(statement.on_conflict_do_update(
            index_elements=[run_usage.c.run_id],
            set_={**{key: run_usage.c[key] + value for key, value in increments.items()}, "updated_at": func.now()}))

    def _root(self, conn: Connection, org_id: str) -> str:
        with self._lock:
            cached = self._roots.get(org_id)
        if cached is not None:
            return cached
        root = root_org(conn, org_id)
        with self._lock:
            self._roots[org_id] = root
        return root

    def _spent(self, billing_org: str, cost: int) -> None:
        """Cộng chi tiêu vừa ghi vào bản cache (process này), rồi báo ngưỡng nếu vừa vượt."""
        with self._lock:
            hit = self._allowances.get(billing_org)
            if hit is not None:
                self._allowances[billing_org] = (hit[0], replace(hit[1], spent_micros=hit[1].spent_micros + cost))
        if self._notify is None:
            return
        allowance = self.allowance(billing_org)
        state = allowance.state
        threshold = "reached" if state in ("reached", "exhausted") else "warning" if state == "warning" else None
        if threshold is None:
            return
        month = allowance.period_start.strftime("%Y-%m")
        keys = [(billing_org, month, "warning")] + ([(billing_org, month, "reached")] if threshold == "reached" else [])
        for key in keys:
            with self._lock:
                if key in self._notified:
                    continue
                self._notified.add(key)
            try:
                self._notify(billing_org, key[2], allowance)
            except Exception:
                logger.warning("không gửi được thông báo hạn mức %s %s", billing_org, key[2], exc_info=True)

    # --- Đọc ---

    def allowance(self, org_id: str, *, fresh: bool = False) -> Allowance:
        """Hạn mức tháng của tenant chứa `org_id` (cache `cache_seconds`)."""
        now = self._monotonic()
        with self._engine.connect() as conn:
            billing_org = self._root(conn, org_id)
            with self._lock:
                hit = self._allowances.get(billing_org)
            if hit is not None and not fresh and now - hit[0] < self._cache_seconds \
                    and hit[1].period_end > self._clock():
                return hit[1]
            allowance = read_allowance(conn, billing_org, self._clock(), self._env)
        with self._lock:
            self._allowances[billing_org] = (now, allowance)
        return allowance

    def forget(self, billing_org: str) -> None:
        """Bỏ cache (owner vừa đổi hạn mức trong cùng process)."""
        with self._lock:
            self._allowances.pop(billing_org, None)


def set_cap(conn: Connection, org_id: str, *, actor: str, usd: float | None = None, unlimited: bool = False) -> None:
    """Hạn mức của org gốc: `usd` (số USD), `unlimited`, hoặc cả hai không đặt = quay về mặc định (xóa dòng)."""
    if usd is None and not unlimited:
        conn.execute(org_usage_caps.delete().where(org_usage_caps.c.org_id == org_id))
        return
    if usd is not None and (not math.isfinite(usd) or usd < 0):
        raise CapConfigurationError("hạn mức phải là số USD không âm")
    values: dict[str, Any] = {"monthly_cap_micros": None if unlimited else round(float(usd) * MICROS_PER_USD),
                              "unlimited": unlimited, "updated_by": actor}
    statement = pg_insert(org_usage_caps).values(org_id=org_id, **values)
    conn.execute(statement.on_conflict_do_update(index_elements=[org_usage_caps.c.org_id],
                                                 set_={**values, "updated_at": func.now()}))


def micros_to_usd(micros: int) -> float:
    return round(micros / MICROS_PER_USD, 6)
