"""Hạn mức chi tiêu tháng, cảnh báo cho admin và báo cáo usage của org (Spec 122 §4–§6).

- Cổng việc mới (`UsageGate`): tenant đã tiêu bằng khóa nền tảng tới hạn mức (`Allowance.blocks_new_work`) thì request
  mới tới agent có model trả bằng khóa nền tảng bị từ chối: API trả 402 `usage_cap_reached`, worker đánh dấu request
  `failed` cùng mã đó (request xếp hàng trước, routine). Agent có model trên khóa riêng đang active của org (BYOK) vẫn
  nhận việc. Việc đang chạy làm tiếp tới hạn mức + phần du di (quy tắc ST-7, `OpenAIModelPort._routes`).
- Cảnh báo (`UsageAlerts`): lần đầu vượt 80% và 100% trong tháng, mỗi admin của org gốc (`connector.manage` trên org,
  như trang khóa API) nhận một thông báo `org.usage.warning` / `org.usage.cap_reached` mở Cài đặt › Sử dụng; khóa
  `source_effect_key` giữ mỗi ngưỡng một lần mỗi tháng dù nhiều process cùng vượt.
- Báo cáo (`UsageServices.report`): tháng dương lịch UTC, `admin.view` ở org của viewer. Org gốc thấy cả tenant (org gốc
  và mọi space), space chỉ thấy dòng của chính nó; hạn mức luôn là của org gốc.
"""

import json
import logging
import re
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import Date, and_, cast, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Connection, Engine

from api.errors import ApiError
from governance.auth.actions import Action, ResourceType
from governance.auth.policy import PrincipalType
from harness.runtime.messages import platform_message
from harness.runtime.pricing import load_prices
from persistence.notifications import next_notification_sequence
from persistence.orgs import root_org
from persistence.outbox import append_event
from persistence.provider_keys import BYOK_PROVIDERS, list_keys
from persistence.schema import model_usage_hourly, notifications, orgs, principals, run_usage, runs
from persistence.usage_ledger import (
    WARNING_FRACTION, Allowance, grace_micros, micros_to_usd, month_bounds, read_allowance,
)
from persistence.user_preferences import user_locale

logger = logging.getLogger(__name__)

USAGE_CAP_REACHED = "usage_cap_reached"
NOTIFY_WARNING = "org.usage.warning"
NOTIFY_REACHED = "org.usage.cap_reached"
USAGE_TARGET = "settings:usage"
TOP_RUNS = 10
_MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def own_providers(conn: Connection, billing_org: str) -> set[str]:
    """Provider có khóa riêng đang active của org gốc."""
    return {provider for provider, key in list_keys(conn, billing_org).items()
            if key.status == "active" and provider in BYOK_PROVIDERS}


def cap_reached_error() -> ApiError:
    return ApiError(402, USAGE_CAP_REACHED, platform_message("request.usage_cap_reached"))


class UsageGate:
    """Cổng nhận việc mới theo hạn mức. `allowance(org)` đọc hạn mức của tenant chứa org (worker: sổ có cache; API: đọc
    thẳng); `provider_of(org, agent)` là provider của model agent sẽ dùng. `notify` (`UsageAlerts`): lần đầu cổng từ chối
    việc của tenant trong tháng thì báo admin ngưỡng 100%, kể cả khi không lời gọi nào vừa vượt ngưỡng (owner hạ hạn mức
    xuống dưới chi tiêu, đổi tháng giữa chừng)."""

    def __init__(self, engine: Engine, *, allowance: Callable[[str], Allowance] | None = None,
                 provider_of: Callable[[str, str], str | None] | None = None,
                 config_dir: Path | None = None, notify: Callable[[str, str, Allowance], None] | None = None,
                 clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> None:
        self._engine = engine
        self._clock = clock
        self._allowance = allowance or self._read
        self._config_dir = config_dir
        self._provider_of = provider_of or self._agent_provider
        self._notify = notify
        self._notified: set[tuple[str, str]] = set()

    def _read(self, org_id: str) -> Allowance:
        with self._engine.connect() as conn:
            return read_allowance(conn, root_org(conn, org_id), self._clock())

    def _agent_provider(self, org_id: str, agent_id: str) -> str | None:
        from agents.effective import agent_model_binding
        from task_services.agent_configuration import config_directory

        try:
            return agent_model_binding(self._engine, self._config_dir or config_directory(), org_id, agent_id).provider
        except Exception:  # Template/catalog lỗi: để đường chạy bình thường báo lỗi đó
            logger.warning("không xác định được model của agent %s (org %s)", agent_id, org_id, exc_info=True)
            return None

    def blocked(self, org_id: str, agent_ids: Iterable[str]) -> Allowance | None:
        """Hạn mức đang chặn khi có ít nhất một agent đích chạy trên khóa nền tảng; None = được nhận việc."""
        try:
            allowance = self._allowance(org_id)
        except Exception:  # sổ usage là ước lượng chi phí, không phải cổng an toàn: lỗi đọc không chặn việc
            logger.warning("org %s: không đọc được hạn mức chi tiêu", org_id, exc_info=True)
            return None
        if not allowance.blocks_new_work:
            return None
        with self._engine.connect() as conn:
            own = own_providers(conn, allowance.billing_org_id)
        if all(self._provider_of(org_id, agent_id) in own for agent_id in agent_ids):
            return None
        self._alert(allowance)
        return allowance

    def _alert(self, allowance: Allowance) -> None:
        key = (allowance.billing_org_id, allowance.period_start.strftime("%Y-%m"))
        if self._notify is None or key in self._notified:
            return
        self._notified.add(key)
        try:  # khóa `source_effect_key` giữ một thông báo mỗi tháng dù sổ hay process khác đã báo
            self._notify(allowance.billing_org_id, "reached", allowance)
        except Exception:
            logger.warning("không gửi được thông báo hạn mức %s", allowance.billing_org_id, exc_info=True)

    def check(self, org_id: str, agent_ids: Iterable[str]) -> None:
        if self.blocked(org_id, list(agent_ids)) is not None:
            raise cap_reached_error()


def usage_admins(services: Any, org_id: str) -> list[str]:
    """Người dùng active giữ `connector.manage` trên org gốc (người đặt khóa API riêng được)."""
    policy = services.policy_document(org_id)
    holders = {grant.principal_id for grant in policy.grants
               if grant.principal_type is PrincipalType.USER and grant.action is Action.CONNECTOR_MANAGE
               and grant.resource_type is ResourceType.CONNECTOR and grant.resource_id == org_id}
    if not holders:
        return []
    with services.engine.connect() as conn:
        return list(conn.execute(select(principals.c.principal_id).where(
            principals.c.org_id == org_id, principals.c.kind == "user", principals.c.status == "active",
            principals.c.principal_id.in_(sorted(holders))).order_by(principals.c.principal_id)).scalars())


def _usd(micros: int | None) -> str:
    return f"{(micros or 0) / 1_000_000:.2f}"


class UsageAlerts:
    """`Notifier` của `UsageLedger`: thông báo ngưỡng cho admin của org gốc."""

    def __init__(self, services: Any) -> None:
        self._services = services

    def __call__(self, billing_org: str, threshold: str, allowance: Allowance) -> None:
        recipients = usage_admins(self._services, billing_org)
        if not recipients:
            return
        month = allowance.period_start.strftime("%Y-%m")
        if threshold == "reached":
            kind, message_key = NOTIFY_REACHED, "usage.cap_reached"
            params = {"cap": _usd(allowance.cap_micros)}
        else:
            percent = round(100 * allowance.spent_micros / allowance.cap_micros) if allowance.cap_micros else 0
            kind, message_key = NOTIFY_WARNING, "usage.cap_warning"
            params = {"percent": str(percent), "spent": _usd(allowance.spent_micros), "cap": _usd(allowance.cap_micros)}
        key = f"usage-cap:{billing_org}:{month}:{threshold}"
        with self._services.engine.begin() as conn:
            for recipient in recipients:
                # Spec 140 §8e: mỗi người nhận đọc theo ngôn ngữ tài khoản của mình.
                summary = platform_message(message_key, locale=user_locale(conn, billing_org, recipient), **params)
                notification_id = f"ntf:{key}:{recipient}"
                sequence = next_notification_sequence(conn, billing_org, recipient)
                inserted = conn.execute(pg_insert(notifications).values(
                    notification_id=notification_id, org_id=billing_org, recipient_id=recipient, sequence=sequence,
                    kind=kind, target_ref=USAGE_TARGET, summary=summary, source_effect_key=key,
                ).on_conflict_do_nothing().returning(notifications.c.notification_id)).one_or_none()
                if inserted is None:
                    continue
                append_event(conn, org_id=billing_org, aggregate_type="notification", aggregate_id=notification_id,
                             event_type="notification.created",
                             payload={"notification_id": notification_id, "sequence": sequence},
                             audience={"user_ids": [recipient]}, correlation_id=key)


def parse_month(month: str | None, now: datetime) -> datetime:
    """`YYYY-MM` → thời điểm trong tháng đó (UTC); không có → tháng hiện tại; sai dạng → 422."""
    if not month:
        return now
    match = _MONTH.match(month)
    if match is None:
        raise ApiError(422, "invalid_month", "Tháng phải có dạng YYYY-MM.")
    return datetime(int(match.group(1)), int(match.group(2)), 1, tzinfo=UTC)


class UsageServices:
    def __init__(self, services: Any, *, clock: Callable[[], datetime] | None = None,
                 env: Mapping[str, str] | None = None, config_dir: Path | None = None) -> None:
        self.services = services
        self.engine = services.engine
        self._clock = clock or (lambda: datetime.now(UTC))
        self._env = env
        self._config_dir = config_dir

    def _admin(self, caller: str):
        context = self.services.viewer(caller)
        self.services.authorize(context, Action.ADMIN_VIEW, ResourceType.ADMIN, context.org_id)
        return context

    def _prices_as_of(self) -> str | None:
        from task_services.agent_configuration import config_directory

        try:
            return load_prices(str(self._config_dir or config_directory())).as_of or None
        except (OSError, ValueError, json.JSONDecodeError):
            return None

    def report(self, caller: str, month: str | None = None) -> dict[str, Any]:
        context = self._admin(caller)
        now = self._clock()
        start, end = month_bounds(parse_month(month, now))
        if start > now:
            raise ApiError(422, "invalid_month", "Tháng chưa bắt đầu.")
        h = model_usage_hourly.c
        with self.engine.connect() as conn:
            root = root_org(conn, context.org_id)
            tenant = root == context.org_id
            allowance = read_allowance(conn, root, start if end <= now else now, self._env)
            in_month = and_(h.billing_org_id == root, h.hour >= start, h.hour < end,
                            *(() if tenant else (h.org_id == context.org_id,)))
            sums = (func.coalesce(func.sum(h.calls), 0).label("calls"),
                    func.coalesce(func.sum(h.unpriced_calls), 0).label("unpriced_calls"),
                    func.coalesce(func.sum(h.input_tokens), 0).label("input_tokens"),
                    func.coalesce(func.sum(h.cached_input_tokens), 0).label("cached_input_tokens"),
                    func.coalesce(func.sum(h.cache_write_tokens), 0).label("cache_write_tokens"),
                    func.coalesce(func.sum(h.output_tokens), 0).label("output_tokens"),
                    func.coalesce(func.sum(h.cost_micros), 0).label("cost_micros"))
            by_model = conn.execute(select(h.provider, h.model, h.billing, *sums).where(in_month)
                                    .group_by(h.provider, h.model, h.billing)
                                    .order_by(func.sum(h.cost_micros).desc(), h.provider, h.model)).all()
            by_purpose = conn.execute(select(h.purpose, *sums).where(in_month).group_by(h.purpose)
                                      .order_by(func.sum(h.cost_micros).desc(), h.purpose)).all()
            by_org = conn.execute(select(h.org_id, func.max(orgs.c.name).label("name"), *sums)
                                  .select_from(model_usage_hourly.outerjoin(orgs, orgs.c.org_id == h.org_id))
                                  .where(in_month).group_by(h.org_id)
                                  .order_by(func.sum(h.cost_micros).desc(), h.org_id)).all()
            day = cast(func.timezone("UTC", h.hour), Date).label("day")
            daily = conn.execute(select(day, h.billing, func.sum(h.cost_micros).label("cost_micros"))
                                 .where(in_month).group_by(day, h.billing).order_by(day)).all()
            run_orgs = [context.org_id] if not tenant else [
                root, *conn.execute(select(orgs.c.org_id).where(orgs.c.parent_org_id == root)).scalars()]
            # Chi phí của cả cây: run con cộng vào run gốc của nó (cùng `root_run_id`).
            trees = (select(run_usage.c.root_run_id.label("run_id"),
                            func.sum(run_usage.c.cost_micros).label("cost_micros"),
                            func.sum(run_usage.c.platform_cost_micros).label("platform_cost_micros"))
                     .where(run_usage.c.org_id.in_(run_orgs)).group_by(run_usage.c.root_run_id).subquery())
            top = conn.execute(
                select(trees.c.run_id, runs.c.org_id, runs.c.agent_id, trees.c.cost_micros, trees.c.platform_cost_micros,
                       runs.c.status, runs.c.created_at)
                .select_from(trees.join(runs, runs.c.run_id == trees.c.run_id))
                .where(runs.c.created_at >= start, runs.c.created_at < end, trees.c.cost_micros > 0)
                .order_by(trees.c.cost_micros.desc()).limit(TOP_RUNS)).all()
        days: dict[str, dict[str, float]] = {}
        cursor = start
        # Tháng hiện tại: tới hết hôm nay (UTC), không vẽ ngày chưa tới.
        last = min(end, datetime(now.year, now.month, now.day, tzinfo=UTC) + timedelta(days=1))
        while cursor < last:
            days[cursor.date().isoformat()] = {"platform_usd": 0.0, "byok_usd": 0.0}
            cursor += timedelta(days=1)
        for row in daily:
            bucket = days.setdefault(row.day.isoformat(), {"platform_usd": 0.0, "byok_usd": 0.0})
            bucket[f"{row.billing}_usd"] = micros_to_usd(int(row.cost_micros))
        own_rows = sum(int(row.cost_micros) for row in by_org)

        def totals(row: Any) -> dict[str, Any]:
            return {"calls": int(row.calls), "unpriced_calls": int(row.unpriced_calls),
                    "input_tokens": int(row.input_tokens), "cached_input_tokens": int(row.cached_input_tokens),
                    "cache_write_tokens": int(row.cache_write_tokens), "output_tokens": int(row.output_tokens),
                    "cost_usd": micros_to_usd(int(row.cost_micros))}

        cap = allowance.cap_micros
        return {
            "org_id": context.org_id, "billing_org_id": root, "scope": "tenant" if tenant else "space",
            "month": start.strftime("%Y-%m"), "period_start": start, "period_end": end, "generated_at": now,
            "current": start <= now < end,
            "state": "unlimited" if cap is None else allowance.state,
            "cap_usd": None if cap is None else micros_to_usd(cap),
            "grace_usd": None if cap is None else micros_to_usd(grace_micros(cap)),
            "warning_percent": round(WARNING_FRACTION * 100),
            "spent_usd": micros_to_usd(allowance.spent_micros), "byok_usd": micros_to_usd(allowance.byok_micros),
            "percent": None if not cap else round(100 * allowance.spent_micros / cap, 1),
            "total_usd": micros_to_usd(own_rows),
            "prices_as_of": self._prices_as_of(),
            "by_model": [{"provider": row.provider, "model": row.model, "billing": row.billing, **totals(row)}
                         for row in by_model],
            "by_purpose": [{"purpose": row.purpose, **totals(row)} for row in by_purpose],
            "by_org": [{"org_id": row.org_id, "name": row.name or row.org_id, **totals(row)} for row in by_org],
            "daily": [{"date": date, **values} for date, values in days.items()],
            "top_runs": [{"run_id": row.run_id, "org_id": row.org_id, "agent_id": row.agent_id,
                          "status": row.status, "created_at": row.created_at,
                          "cost_usd": micros_to_usd(int(row.cost_micros)),
                          "platform_usd": micros_to_usd(int(row.platform_cost_micros))} for row in top],
        }

    def cost_series(self, context: Any, since: datetime, until: datetime, bucket_hours: int,
                    count: int) -> list[dict[str, Any]]:
        """Chuỗi chi phí cho tab Chi phí của trang quản trị (thay số liệu LangSmith): một chuỗi `all` theo khoảng
        `bucket_hours`, đọc từ sổ usage của org (org gốc: cả tenant)."""
        h = model_usage_hourly.c
        width = bucket_hours * 3600
        item = {"calls": [0] * count, "errors": [0] * count, "prompt_tokens": [0] * count,
                "completion_tokens": [0] * count, "cost_usd": [0.0] * count}
        with self.engine.connect() as conn:
            root = root_org(conn, context.org_id)
            scope = h.billing_org_id == root if root == context.org_id else h.org_id == context.org_id
            rows = conn.execute(select(h.hour, func.sum(h.calls).label("calls"),
                                       func.sum(h.input_tokens).label("input_tokens"),
                                       func.sum(h.output_tokens).label("output_tokens"),
                                       func.sum(h.cost_micros).label("cost_micros"))
                                .where(scope, h.hour >= since - timedelta(hours=1), h.hour < until)
                                .group_by(h.hour)).all()
        for row in rows:
            # Giờ đầu bắt đầu trước `since` (cắt giữa giờ) tính vào khoảng đầu.
            index = max(0, int((row.hour - since).total_seconds() // width))
            if index >= count:
                continue
            item["calls"][index] += int(row.calls)
            item["prompt_tokens"][index] += int(row.input_tokens)
            item["completion_tokens"][index] += int(row.output_tokens)
            item["cost_usd"][index] += int(row.cost_micros) / 1_000_000
        return [{"key": "all", **item, "cost_usd": [round(value, 6) for value in item["cost_usd"]],
                 "p50_ms": [None] * count, "p99_ms": [None] * count}]
