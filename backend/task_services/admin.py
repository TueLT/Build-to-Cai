"""Dashboard quản trị chỉ đọc của một org (Spec 013).

- **Quyền:** mọi method kiểm `admin.view` trên `org:<org_id>` của chính viewer trước khi đọc gì
  (fail closed, có audit như mọi decision). Org lấy từ record principal, không nhận từ client, nên
  admin org này không đọc được dữ liệu org khác.
- **Chỉ metadata:** ID, trạng thái, thời điểm, người/agent, mã lý do/lỗi, digest. Không trả objective,
  message, output, payload proposal, comment của decision, nội dung evidence/kết quả tool, giá trị
  field Template hay secret. `admin.view` không cấp quyền đọc nội dung; nội dung vẫn theo quyền thường.
- **Thứ tự:** mới nhất trước theo `created_seq` (migration 0020) hoặc `version` của Template, không
  theo `created_at`. Phân trang theo quy ước chung (mặc định 50, tối đa 100), cursor gắn với loại list
  và org.
- **Cần chú ý** (Spec 093 §2): Tổng quan kèm `attention`: org đang xem hoặc space của nó có corpus Drive chưa sẵn
  sàng (đếm + mã lỗi gần nhất, không tên file), và connector `org_oauth` đang được dùng (binding/corpus trong Template
  org đang chạy hoặc trong định nghĩa org sở hữu) mà tài khoản của org kết nối chưa `connected`.
- **Trace:** `trace_id` của run là id của run trong hệ tracing, suy tất định từ `run_id` (Spec 038:
  `observability.ids.trace_id_for`; run gốc = trace id); `trace_url` theo `CAI_TRACE_URL_TEMPLATE` (rỗng = không link).
"""

import csv
import hashlib
import io
import json
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, and_, func, or_, select

from domain.canonical import content_digest
from governance.auth.actions import Action, ResourceType
from governance.auth.context import ExecutionContext
from integrations.mcp_account import AccountStatus, account_status
from integrations.mcp_client import McpCallError, allowed_origins, directory_entry, entry_limits
from integrations.mcp_directory import DirectoryEntry, DirectoryError, load_directory
from integrations.mcp_probe import ConnectorProbe, ProbeResult
from knowledge import legacy
from knowledge.drive_corpus import HINTS, drive_corpora
from persistence.audit import TOOL_CALL_EVENT, append_audit
from persistence.orgs import root_org
from persistence.schema import (
    audit_events, decisions, orgs, proposals, runs, template_current, template_defs, template_versions, turn_requests,
)
import logging
import time
from statistics import median
from collections.abc import Callable
from dataclasses import asdict

from observability.ids import run_span_id, trace_id_for, utc
from observability.llm_reader import MAX_RUNS as MAX_LANGSMITH_RUNS
from observability.llm_reader import (
    TraceRead, aggregate_cost, aggregate_feedback, aggregate_llm, fetch_cost_runs, fetch_feedback_runs, fetch_llm_runs, fetch_root_traces,
)
from observability.trace_reader import TraceTree, fetch_trace_runs, normalize_trace
from runtime_config import (
    ConfigurationError, TracingSettings, trace_url, trace_url_template, tracing_enabled, tracing_settings,
)
from task_services.pagination import InvalidCursor, Page, decode_cursor, encode_cursor, resolve_limit
from task_services.connectors import owned_tool_ids, tool_users
from task_services.corpora import drive_statuses, last_error
from task_services.platform import Denied, NotFound, PlatformServices
from template.connectors import DIRECTORY_REF_PREFIX, McpParams
from template.discovery import schema_compatible
from template.errors import TemplateNotConfigured
from template.loader import SECTION_FILES, TEMPLATE_FILE, template_from_content
from template.model import Template, TemplateMeta
from template.repository import current_pin, load_template
from template.validate import destructive_hint
from persistence.tenancy import start_thread, tenant_scope

# Cửa sổ của tab Tổng quan (Spec 013 §2), chỉ cho số liệu dạng sự kiện (run lỗi, dead letter, phê duyệt
# hết hạn, lỗi tool call) tính theo thời điểm xảy ra. Run đang chạy/chờ và phê duyệt đang chờ đếm theo
# trạng thái hiện tại, không lọc thời gian (quyết định Project Lead, platform-core §15).
OVERVIEW_WINDOW = timedelta(hours=24)
RANGE_HOURS = {"24h": 24, "7d": 168, "14d": 336}
METRICS_MAX_SERIES = 8
# Cache ngắn trong bộ nhớ cho số liệu đọc từ LangSmith (mỗi lần mở tab đỡ gọi lại hàng chục trang); không lưu ra đĩa.
LANGSMITH_CACHE_SECONDS = 120
LANGSMITH_METRICS_CACHE: dict[tuple, tuple[float, dict]] = {}
# Bản cũ hơn LANGSMITH_CACHE_SECONDS nhưng chưa quá mức này vẫn được trả ngay trong lúc làm mới ở nền.
LANGSMITH_STALE_SECONDS = 1800
LANGSMITH_REFRESHING: set[tuple] = set()


def spawn_background(work: Callable[[], None]) -> None:
    """Chạy `work` ở thread nền (test thay bằng chạy đồng bộ)."""
    start_thread(work, name="langsmith-refresh")

# Trần số run đọc khi tính số liệu theo agent (mới nhất trước); vượt trần thì số liệu chỉ phản ánh phần mới nhất.
AGENT_STATS_MAX_RUNS = 20_000
WAITING_RUN_STATUSES = ("queued", "waiting_children", "waiting_human", "waiting_parent")
# Action của proposal không phải effect của Template (cùng quy ước với `api.mappers`).
STEP_ACTION = "step.approval"
ASSIGNMENT_ACTION = "assignment.human_task"
# Khóa định danh phần tử list trong nội dung Template: diff theo ID thay vì theo vị trí.
_ITEM_ID_KEYS = ("role_id", "member_id", "corpus_id", "tool_id", "trigger_id", "effect_type", "rule_id", "skill_id")
TOOL_MANIFESTS_FILE = "(tool_manifests)"

# Dùng chung cho mọi request của process: kết quả kiểm tra connector chỉ cache ngắn.
DEFAULT_PROBE = ConnectorProbe()
logger = logging.getLogger("cai.admin")
# Số bước tối đa đi lên theo `parent_run_id` để tìm run gốc của cây (chặn vòng lặp do dữ liệu hỏng).
MAX_RUN_DEPTH = 32
TraceFetcher = Callable[[TracingSettings, str], list]
AccountReader = Callable[[DirectoryEntry, str], AccountStatus]
# Tài khoản org chưa dùng được → mã gợi ý trong `HINTS` của corpus Drive (cùng câu với màn Spaces).
ACCOUNT_HINTS = {"not_connected": "google_not_connected", "reauth_required": "google_reauth_required",
                 "unavailable": "unavailable"}


def _uses_server(content: dict[str, Any], ref: str) -> bool:
    """Định nghĩa Template (nội dung version mới nhất) bind tool hoặc corpus (Spec 176: chỉ khi kho tri thức legacy còn
    nối) vào `server_ref` này."""
    params = [item.get("params") for item in content.get("tools") or []]
    if legacy.WIRED:
        params += [(item.get("source") or {}).get("params") for item in content.get("corpora") or []]
    return any(isinstance(item, dict) and item.get("server_ref") == ref for item in params)


def approval_kind(action: str) -> str:
    return {STEP_ACTION: "step", ASSIGNMENT_ACTION: "assignment"}.get(action, "effect")


@dataclass(frozen=True)
class TimeRange:
    since: datetime | None = None
    until: datetime | None = None

    def apply(self, query: Select, column) -> Select:
        if self.since is not None:
            query = query.where(column >= self.since)
        if self.until is not None:
            query = query.where(column < self.until)
        return query


# Spec 113 §5: trần dòng mỗi lần xuất audit và cỡ lô đọc DB.
AUDIT_EXPORT_MAX_ROWS = 100_000
AUDIT_EXPORT_BATCH = 1000
AUDIT_EXPORT_COLUMNS = ("event_id", "sequence", "created_at", "event", "actor_id", "agent_id", "run_id", "resource_type",
                        "resource_id", "decision", "reason_code", "policy_version", "call_id", "connector",
                        "target_origin", "duration_ms")
# OWASP CSV Injection: ô mở đầu bằng các ký tự này bị bảng tính hiểu là công thức.
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


@dataclass(frozen=True)
class AuditExport:
    filename: str
    media_type: str
    truncated: bool
    chunks: Iterator[bytes]


def csv_cell(value: Any) -> str:
    if value is None:
        return ""
    text = value.isoformat() if isinstance(value, datetime) else str(value)
    return "'" + text if text.startswith(_CSV_FORMULA_PREFIXES) else text


def _audit_csv(rows: Iterator[dict[str, Any]]) -> Iterator[bytes]:
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    buffer.write("\ufeff")
    writer.writerow(AUDIT_EXPORT_COLUMNS)
    for count, row in enumerate(rows, start=1):
        writer.writerow([csv_cell(row[name]) for name in AUDIT_EXPORT_COLUMNS])
        if count % AUDIT_EXPORT_BATCH == 0:
            yield buffer.getvalue().encode("utf-8")
            buffer.seek(0)
            buffer.truncate()
    if buffer.getvalue():
        yield buffer.getvalue().encode("utf-8")


def _audit_jsonl(rows: Iterator[dict[str, Any]]) -> Iterator[bytes]:
    batch: list[str] = []
    for row in rows:
        batch.append(json.dumps(row, default=lambda value: value.isoformat(), ensure_ascii=False))
        if len(batch) == AUDIT_EXPORT_BATCH:
            yield ("\n".join(batch) + "\n").encode("utf-8")
            batch = []
    if batch:
        yield ("\n".join(batch) + "\n").encode("utf-8")


class AdminServices:
    def __init__(self, services: PlatformServices, *, probe: ConnectorProbe | None = None,
                 trace_fetcher: TraceFetcher | None = None, account: AccountReader | None = None) -> None:
        self._services = services
        self._engine = services.engine
        self._probe = probe or DEFAULT_PROBE
        self._account = account or (lambda entry, org_id: account_status(entry, org_id))
        self._trace_fetcher = trace_fetcher or fetch_trace_runs
        self._llm_fetcher = fetch_llm_runs
        self._cost_fetcher = fetch_cost_runs
        self._traces_fetcher = fetch_root_traces
        self._feedback_fetcher = fetch_feedback_runs

    # --- Quyền ---

    def _admin(self, verified_user_id: str) -> ExecutionContext:
        context = self._services.viewer(verified_user_id)
        self._services.authorize(context, Action.ADMIN_VIEW, ResourceType.ADMIN, context.org_id)
        return context

    def can_view(self, verified_user_id: str) -> bool:
        """Probe có audit cho `GET /me/access` (Spec 140 PR 8b): cùng kiểm quyền với mọi route của dashboard."""
        try:
            self._admin(verified_user_id)
        except Denied:
            return False
        return True

    # --- Tổng quan ---

    def overview(self, verified_user_id: str) -> dict[str, Any]:
        context = self._admin(verified_user_id)
        org_id = context.org_id
        tracing = _tracing_view()
        with self._engine.connect() as conn:
            now = conn.execute(select(func.now())).scalar_one()
            since = now - OVERVIEW_WINDOW
            # Trạng thái hiện tại, bất kể lúc tạo: run chờ/chạy lâu hơn 24 giờ vẫn được đếm.
            running, waiting = conn.execute(
                select(func.count().filter(runs.c.status == "running"),
                       func.count().filter(runs.c.status.in_(WAITING_RUN_STATUSES)))
                .where(runs.c.org_id == org_id)).one()
            pending = conn.execute(select(func.count()).where(
                proposals.c.org_id == org_id, proposals.c.status == "pending",
                proposals.c.expires_at > now)).scalar_one()
            # Sự kiện trong 24 giờ, theo thời điểm xảy ra: run lỗi theo lần cập nhật cuối (failed là trạng
            # thái kết thúc), phê duyệt hết hạn theo `expires_at`, dead letter theo lần cập nhật cuối.
            failed = conn.execute(select(func.count()).where(
                runs.c.org_id == org_id, runs.c.status == "failed", runs.c.updated_at >= since)).scalar_one()
            expired = conn.execute(select(func.count()).where(
                proposals.c.org_id == org_id, proposals.c.status == "pending",
                proposals.c.expires_at <= now, proposals.c.expires_at > since)).scalar_one()
            dead_letters = conn.execute(select(func.count()).where(
                turn_requests.c.org_id == org_id, turn_requests.c.status == "failed",
                turn_requests.c.updated_at >= since)).scalar_one()
            tool_errors = conn.execute(select(func.count()).where(
                audit_events.c.org_id == org_id, audit_events.c.event == TOOL_CALL_EVENT,
                audit_events.c.reason_code != "ok", audit_events.c.created_at >= since)).scalar_one()
            attention = self._documents_attention(conn, org_id) + self._connection_attention(conn, org_id)
        return {
            "org_id": org_id, "window_start": since, "generated_at": now,
            "runs_running": running, "runs_waiting": waiting, "runs_failed": failed,
            "approvals_pending": pending, "approvals_expired": expired,
            "dead_letters": dead_letters, "tool_call_errors": tool_errors,
            "attention": attention,
            **tracing,
        }

    def _documents_attention(self, conn, org_id: str) -> list[dict[str, Any]]:
        """Org đang xem và các space của nó có corpus Drive chưa sẵn sàng: số đếm + lỗi gần nhất (Spec 093 §2). Spec 176:
        kho tri thức đã tháo, không còn mục này."""
        if not legacy.WIRED:
            return []
        rows = conn.execute(select(orgs.c.org_id, orgs.c.name).where(
            or_(orgs.c.org_id == org_id, orgs.c.parent_org_id == org_id), orgs.c.status == "active")
            .order_by(orgs.c.parent_org_id.is_not(None), orgs.c.created_at, orgs.c.org_id)).all()
        names = {row.org_id: row.name for row in rows}
        items = []
        for org in [org_id, *(row.org_id for row in rows if row.org_id != org_id)]:
            pin = current_pin(conn, org)
            if pin is None:
                continue
            statuses = drive_statuses(self._engine, load_template(conn, org, pin.version), conn)
            pending = [item for item in statuses if not item.ready]
            if not pending:
                continue
            failed = last_error(statuses)
            items.append({"kind": "documents_not_loaded", "org_id": org, "name": names.get(org, org),
                          "detail": failed.error_code if failed is not None else None,
                          "hint": HINTS.get(failed.error_code) if failed is not None else None,
                          "pending": len(pending), "total": len(statuses)})
        return items

    def _connection_attention(self, conn, org_id: str) -> list[dict[str, Any]]:
        """Connector `org_oauth` đang được dùng mà tài khoản của org kết nối chưa dùng được (Spec 093 §2)."""
        try:
            entries = [entry for entry in load_directory().connectors if entry.org_oauth]
        except DirectoryError:
            return []
        if not entries:
            return []
        pin = current_pin(conn, org_id)
        template = load_template(conn, org_id, pin.version) if pin is not None else None
        definitions = [row.content for row in conn.execute(
            select(template_defs.c.content).where(template_defs.c.owner_org_id == org_id)
            .distinct(template_defs.c.template_id)
            .order_by(template_defs.c.template_id, template_defs.c.version.desc()))]
        connection = root_org(conn, org_id)
        items = []
        for entry in entries:
            ref = f"{DIRECTORY_REF_PREFIX}{entry.connector_id}"
            # Spec 176: corpus Drive không còn dùng kết nối (kho tri thức đã tháo).
            used = template is not None and (bool(owned_tool_ids(template, entry)) or legacy.WIRED and any(
                corpus.source.params.get("server_ref") == ref for corpus in drive_corpora(template)))
            if not used and not any(_uses_server(content, ref) for content in definitions):
                continue
            status = self._account(entry, connection).status
            if status == "connected":
                continue
            code = ACCOUNT_HINTS.get(status)
            items.append({"kind": "connection_needs_reconnect", "org_id": connection, "name": entry.name,
                          "detail": status, "hint": HINTS.get(code) if code else None, "pending": None,
                          "total": None})
        return items

    # --- Số liệu theo thời gian cho tab Trace (Monitoring) ---

    def run_metrics(self, verified_user_id: str, *, range_: str = "7d", group_by: str = "none") -> dict[str, Any]:
        """Trace (run gốc) theo khoảng thời gian: số lượng thành công/lỗi, thời lượng p50/p99, và lời gọi tool từ audit.
        `group_by=agent` tách mỗi agent một chuỗi (tối đa METRICS_MAX_SERIES agent đông nhất). Chỉ số đếm và thời lượng."""
        context = self._admin(verified_user_id)
        self._warm_langsmith(context.org_id)
        hours = RANGE_HOURS[range_]
        bucket_hours = 1 if hours <= 24 else 6 if hours <= 168 else 12
        count = hours // bucket_hours
        with self._engine.connect() as conn:
            now = conn.execute(select(func.now())).scalar_one()
            since = now - timedelta(hours=hours)
            run_rows = conn.execute(
                select(runs.c.agent_id, runs.c.status, runs.c.created_at, runs.c.updated_at)
                .where(runs.c.org_id == context.org_id, runs.c.parent_run_id.is_(None), runs.c.created_at >= since)
                .order_by(runs.c.created_seq.desc()).limit(AGENT_STATS_MAX_RUNS)).all()
            tool_rows = conn.execute(
                select(audit_events.c.agent_id, audit_events.c.reason_code, audit_events.c.created_at)
                .where(audit_events.c.org_id == context.org_id, audit_events.c.event == TOOL_CALL_EVENT,
                       audit_events.c.created_at >= since)
                .order_by(audit_events.c.created_at.desc()).limit(AGENT_STATS_MAX_RUNS)).all()

        def slot(moment: datetime) -> int | None:
            index = int((moment - since).total_seconds() // (bucket_hours * 3600))
            return index if 0 <= index < count else None

        def key_of(agent_id: str | None) -> str:
            return agent_id or "—" if group_by == "agent" else "all"

        series: dict[str, dict[str, Any]] = {}

        def bucket_of(key: str) -> dict[str, Any]:
            return series.setdefault(key, {
                "runs": [0] * count, "success": [0] * count, "error": [0] * count, "tool_calls": [0] * count,
                "tool_errors": [0] * count, "durations": [[] for _ in range(count)]})

        for row in run_rows:
            index = slot(row.created_at)
            if index is None:
                continue
            item = bucket_of(key_of(row.agent_id))
            item["runs"][index] += 1
            item["success"][index] += row.status == "succeeded"
            item["error"][index] += row.status == "failed"
            if row.status in ("succeeded", "failed", "cancelled"):
                item["durations"][index].append(max(int((row.updated_at - row.created_at).total_seconds() * 1000), 0))
        for row in tool_rows:
            index = slot(row.created_at)
            if index is None:
                continue
            item = bucket_of(key_of(row.agent_id))
            item["tool_calls"][index] += 1
            item["tool_errors"][index] += row.reason_code != "ok"

        def percentile(values: list[int], q: float) -> int | None:
            if not values:
                return None
            ordered = sorted(values)
            return ordered[min(len(ordered) - 1, max(int(q * len(ordered) + 0.999999) - 1, 0))]

        if not series:
            bucket_of("all" if group_by == "none" else "—")
        ranked = sorted(series.items(), key=lambda kv: -sum(kv[1]["runs"]))[:METRICS_MAX_SERIES]
        return {
            "window_start": since, "generated_at": now, "range": range_, "group_by": group_by, "bucket_hours": bucket_hours,
            "buckets": [since + timedelta(hours=bucket_hours * index) for index in range(count)],
            "series": [{"key": key, "runs": item["runs"], "success": item["success"], "error": item["error"],
                        "p50_ms": [percentile(values, 0.5) for values in item["durations"]],
                        "p99_ms": [percentile(values, 0.99) for values in item["durations"]],
                        "tool_calls": item["tool_calls"], "tool_errors": item["tool_errors"]} for key, item in ranked],
        }

    # --- Lời gọi LLM, token, chi phí và điểm phản hồi: đọc từ LangSmith (Spec 062) ---

    def _compute_langsmith(self, org_id: str, kind: str, range_: str, group_by: str) -> dict[str, Any]:
        """Đọc LangSmith và gom số liệu (không kiểm quyền: nơi gọi đã kiểm). Chỉ kết quả `ok` mới được cache."""
        if kind == "traces":
            return self._compute_traces(org_id, range_)
        aggregate, fetch = self._langsmith_ops(kind)
        hours = RANGE_HOURS[range_]
        bucket_hours = 1 if hours <= 24 else 6 if hours <= 168 else 12
        count = hours // bucket_hours
        with self._engine.connect() as conn:
            now = conn.execute(select(func.now())).scalar_one()
        since = now - timedelta(hours=hours)
        view: dict[str, Any] = {
            "state": "ok", "error_type": None, "truncated": False, "window_start": since, "generated_at": now, "range": range_,
            "bucket_hours": bucket_hours, "buckets": [since + timedelta(hours=bucket_hours * index) for index in range(count)],
            "series": []}
        if kind in ("llm", "cost"):
            view["group_by"] = group_by
        empty = aggregate([], since, bucket_hours, count, group_by) if kind in ("llm", "cost") else []
        settings = tracing_settings()
        if settings is None:
            return {**view, "state": "tracing_off", "series": empty}
        try:
            started = time.monotonic()
            read = fetch(settings, since, now)
        except Exception as error:  # mạng/LangSmith: chỉ ghi tên loại lỗi, không lộ message (có thể chứa URL/key)
            logger.warning("đọc số liệu LangSmith (%s) lỗi: %s", kind, type(error).__name__)
            return {**view, "state": "unavailable", "error_type": type(error).__name__[:80], "series": empty}
        logger.info("đọc %d run (%s) từ LangSmith trong %.1f giây", len(read.runs), kind, time.monotonic() - started)
        view["truncated"] = read.truncated
        view["series"] = aggregate(read.runs, since, bucket_hours, count, group_by)
        LANGSMITH_METRICS_CACHE[(org_id, kind, range_, group_by)] = (time.monotonic(), view)
        return view

    def _compute_traces(self, org_id: str, range_: str) -> dict[str, Any]:
        """Mọi trace gốc của project LangSmith trong khoảng thời gian; trace khớp run cAI của org được gắn agent/người yêu cầu."""
        template = trace_url_template()
        with self._engine.connect() as conn:
            now = conn.execute(select(func.now())).scalar_one()
        since = now - timedelta(hours=RANGE_HOURS[range_])
        view: dict[str, Any] = {"state": "ok", "error_type": None, "truncated": False, "window_start": since,
                                "generated_at": now, "range": range_, "total": 0, "matched": 0, "traces": []}
        settings = tracing_settings()
        if settings is None:
            return {**view, "state": "tracing_off"}
        started = time.monotonic()
        try:
            read = self._traces_fetcher(settings, since, now)
        except Exception as error:  # chỉ ghi tên loại lỗi, không lộ message (có thể chứa URL/key)
            logger.warning("đọc danh sách trace LangSmith lỗi: %s", type(error).__name__)
            return {**view, "state": "unavailable", "error_type": type(error).__name__[:80]}
        logger.info("đọc %d trace từ LangSmith trong %.1f giây", len(read.runs), time.monotonic() - started)
        items = [item for item in read.runs if getattr(item, "id", None) is not None and isinstance(getattr(item, "start_time", None), datetime)]
        candidates = ["run_" + str(item.id).replace("-", "") for item in items]
        owned: dict[str, Any] = {}
        with self._engine.connect() as conn:
            for start in range(0, len(candidates), 1000):
                for row in conn.execute(select(runs.c.run_id, runs.c.agent_id, runs.c.initiator_id, runs.c.status).where(
                        runs.c.org_id == org_id, runs.c.run_id.in_(candidates[start:start + 1000]))):
                    owned[row.run_id] = row
        rows = []
        for item, candidate in zip(items, candidates):
            row = owned.get(candidate)
            end = getattr(item, "end_time", None)
            cost = getattr(item, "total_cost", None)
            rows.append({
                "trace_id": str(item.id), "run_id": row.run_id if row else None, "agent_id": row.agent_id if row else None,
                "initiator_id": row.initiator_id if row else None, "run_status": row.status if row else None,
                "name": str(getattr(item, "name", "") or "")[:200],
                "state": "error" if getattr(item, "error", None) else "ok" if isinstance(end, datetime) else "running",
                "started_at": item.start_time,
                "duration_ms": max(int((utc(end) - utc(item.start_time)).total_seconds() * 1000), 0) if isinstance(end, datetime) else None,
                "total_tokens": int(getattr(item, "total_tokens", 0) or 0),
                "total_cost_usd": round(float(cost), 6) if cost is not None else None,
                "trace_url": trace_url(str(item.id)) if template else None})
        view.update(total=len(rows), matched=len(owned), truncated=read.truncated, traces=rows)
        LANGSMITH_METRICS_CACHE[(org_id, "traces", range_, "none")] = (time.monotonic(), view)
        return view

    def traces(self, verified_user_id: str, *, range_: str = "7d") -> dict[str, Any]:
        return self._langsmith_metrics(verified_user_id, "traces", range_, "none")

    def _langsmith_ops(self, kind: str):
        if kind == "llm":
            return aggregate_llm, self._llm_fetcher
        if kind == "cost":
            return aggregate_cost, self._cost_fetcher
        return (lambda raw, since, bucket_hours, count, _group=None: aggregate_feedback(raw, since, bucket_hours, count)), self._feedback_fetcher

    def _refresh_in_background(self, org_id: str, kind: str, range_: str, group_by: str) -> None:
        key = (org_id, kind, range_, group_by)
        if key in LANGSMITH_REFRESHING:
            return
        LANGSMITH_REFRESHING.add(key)

        def work() -> None:
            try:
                self._compute_langsmith(org_id, kind, range_, group_by)
            finally:
                LANGSMITH_REFRESHING.discard(key)
        spawn_background(work)

    def _langsmith_metrics(self, verified_user_id: str, kind: str, range_: str, group_by: str) -> dict[str, Any]:
        """Số liệu từ LangSmith: còn tươi (dưới LANGSMITH_CACHE_SECONDS) thì trả ngay; cũ nhưng chưa quá LANGSMITH_STALE_SECONDS
        thì trả bản cũ ngay và làm mới ở nền (người xem không phải chờ); chưa có gì thì đọc ngay."""
        context = self._admin(verified_user_id)
        hit = LANGSMITH_METRICS_CACHE.get((context.org_id, kind, range_, group_by))
        if hit:
            age = time.monotonic() - hit[0]
            if age < LANGSMITH_CACHE_SECONDS:
                return hit[1]
            if age < LANGSMITH_STALE_SECONDS:
                self._refresh_in_background(context.org_id, kind, range_, group_by)
                return hit[1]
        return self._compute_langsmith(context.org_id, kind, range_, group_by)

    def _warm_langsmith(self, org_id: str) -> None:
        """Làm nóng sẵn bản mặc định (7 ngày) ở nền khi người xem mở tab Trace, để lúc bấm sang Lời gọi LLM, Chi phí hay Điểm
        phản hồi đã có số liệu. Không làm gì khi tracing tắt hoặc đã có bản trong cache."""
        try:
            if not tracing_enabled():
                return
        except ConfigurationError:
            return
        for kind, group_by in (("llm", "none"), ("feedback", "none")):
            hit = LANGSMITH_METRICS_CACHE.get((org_id, kind, "7d", group_by))
            if not hit or time.monotonic() - hit[0] >= LANGSMITH_CACHE_SECONDS:
                self._refresh_in_background(org_id, kind, "7d", group_by)

    @staticmethod
    def _empty() -> list:
        return []

    def llm_metrics(self, verified_user_id: str, *, range_: str = "7d", group_by: str = "none") -> dict[str, Any]:
        return self._langsmith_metrics(verified_user_id, "llm", range_, group_by)

    def cost_metrics(self, verified_user_id: str, *, range_: str = "7d") -> dict[str, Any]:
        """Token và chi phí theo thời gian từ sổ usage của cAI (Spec 122 §5, thay LangSmith làm nguồn chi phí): mọi lời
        gọi provider có usage, kể cả lời gọi phụ, theo bảng giá `configs/prices.json`. Org gốc thấy cả tenant."""
        from task_services.usage import UsageServices

        context = self._admin(verified_user_id)
        hours = RANGE_HOURS[range_]
        bucket_hours = 1 if hours <= 24 else 6 if hours <= 168 else 12
        count = hours // bucket_hours
        with self._engine.connect() as conn:
            now = conn.execute(select(func.now())).scalar_one()
        since = now - timedelta(hours=hours)
        series = UsageServices(self._services).cost_series(context, since, now, bucket_hours, count)
        return {"state": "ok", "error_type": None, "truncated": False, "window_start": since, "generated_at": now,
                "range": range_, "group_by": "none", "bucket_hours": bucket_hours,
                "buckets": [since + timedelta(hours=bucket_hours * index) for index in range(count)], "series": series}

    def feedback_metrics(self, verified_user_id: str, *, range_: str = "7d") -> dict[str, Any]:
        return self._langsmith_metrics(verified_user_id, "feedback", range_, "none")

    # --- Số liệu theo agent (24 giờ) ---

    def agent_stats(self, verified_user_id: str) -> dict[str, Any]:
        """Số run, thành công/lỗi, thời lượng trung vị, phê duyệt đang chờ và số run theo giờ của từng agent trong org,
        trong 24 giờ gần nhất theo lúc tạo run. Chỉ số đếm và thời lượng, không nội dung (Spec 062)."""
        context = self._admin(verified_user_id)
        org_id = context.org_id
        with self._engine.connect() as conn:
            now = conn.execute(select(func.now())).scalar_one()
            since = now - OVERVIEW_WINDOW
            rows = conn.execute(
                select(runs.c.agent_id, runs.c.status, runs.c.created_at, runs.c.updated_at)
                .where(runs.c.org_id == org_id, runs.c.created_at >= since)
                .order_by(runs.c.created_seq.desc()).limit(AGENT_STATS_MAX_RUNS)).all()
            waiting = dict(conn.execute(
                select(runs.c.agent_id, func.count()).select_from(
                    proposals.join(runs, and_(runs.c.org_id == proposals.c.org_id, runs.c.run_id == proposals.c.run_id)))
                .where(proposals.c.org_id == org_id, proposals.c.status == "pending", proposals.c.expires_at > now)
                .group_by(runs.c.agent_id)).all())
        stats: dict[str, dict[str, Any]] = {}
        org_hourly, org_failed = [0] * 24, [0] * 24
        for row in rows:
            item = stats.setdefault(row.agent_id, {"runs": 0, "succeeded": 0, "failed": 0, "durations": [],
                                                   "hourly": [0] * 24})
            item["runs"] += 1
            item["succeeded"] += row.status == "succeeded"
            item["failed"] += row.status == "failed"
            if row.status == "succeeded":
                item["durations"].append(max(int((row.updated_at - row.created_at).total_seconds() * 1000), 0))
            hours_ago = int((now - row.created_at).total_seconds() // 3600)
            slot = 23 - min(max(hours_ago, 0), 23)
            item["hourly"][slot] += 1
            org_hourly[slot] += 1
            org_failed[slot] += row.status == "failed"
        agents = []
        for agent_id in sorted(set(stats) | set(waiting)):
            item = stats.get(agent_id, {"runs": 0, "succeeded": 0, "failed": 0, "durations": [], "hourly": [0] * 24})
            agents.append({
                "agent_id": agent_id, "runs": item["runs"], "succeeded": item["succeeded"], "failed": item["failed"],
                "waiting_approvals": int(waiting.get(agent_id, 0)),
                "p50_duration_ms": int(median(item["durations"])) if item["durations"] else None,
                "hourly": item["hourly"]})
        return {"window_start": since, "generated_at": now, "hourly": org_hourly, "hourly_failed": org_failed,
                "agents": agents}

    # --- Trace của một run (Spec 062) ---

    def run_trace(self, verified_user_id: str, run_id: str) -> dict[str, Any]:
        """Cây bước của run đọc từ LangSmith, chỉ cấu trúc. Run phải thuộc org của viewer (khác org → NotFound).
        Cây của run con là nhánh của nó trong trace của run gốc (Spec 038 §2)."""
        context = self._admin(verified_user_id)
        with self._engine.connect() as conn:
            root_id, current = run_id, run_id
            for _ in range(MAX_RUN_DEPTH):
                row = conn.execute(select(runs.c.parent_run_id).where(
                    runs.c.org_id == context.org_id, runs.c.run_id == current)).first()
                if row is None:
                    if current == run_id:
                        raise NotFound("run")
                    break
                root_id = current
                if not row.parent_run_id:
                    break
                current = row.parent_run_id
        view = {"run_id": run_id, "trace_id": trace_id_for(root_id), "state": "ok", "total_ms": 0,
                "total_tokens": 0, "truncated": False, "error_type": None, "spans": []}
        settings = tracing_settings()
        if settings is None:
            return {**view, "state": "tracing_off"}
        try:
            raw = self._trace_fetcher(settings, trace_id_for(root_id))
        except Exception as error:  # mạng/LangSmith: không lộ message (có thể chứa URL/key) ra response hay log
            logger.warning("đọc trace lỗi: %s", type(error).__name__)
            return {**view, "state": "unavailable", "error_type": type(error).__name__[:80]}
        tree: TraceTree | None = normalize_trace(raw, str(run_span_id(run_id)))
        if tree is None:
            return {**view, "state": "not_found"}
        return {**view, "total_ms": tree.total_ms, "total_tokens": tree.total_tokens, "truncated": tree.truncated,
                "spans": [asdict(span) for span in tree.spans]}

    # --- Runs & hàng đợi ---

    def runs(self, verified_user_id: str, *, status: str | None = None, agent_id: str | None = None,
             time_range: TimeRange = TimeRange(), root_only: bool = False, cursor: str | None = None,
             limit: int | None = None) -> Page:
        context = self._admin(verified_user_id)
        template = trace_url_template()
        query = select(runs.c.run_id, runs.c.status, runs.c.wait_reason, runs.c.agent_id, runs.c.initiator_id,
                       runs.c.parent_run_id, runs.c.request_id, runs.c.conversation_id, runs.c.failure,
                       runs.c.created_at, runs.c.updated_at, runs.c.created_seq).where(runs.c.org_id == context.org_id)
        if status is not None:
            query = query.where(runs.c.status == status)
        if agent_id is not None:
            query = query.where(runs.c.agent_id == agent_id)
        if root_only:
            query = query.where(runs.c.parent_run_id.is_(None))
        query = time_range.apply(query, runs.c.created_at)

        def view(row) -> dict[str, Any]:
            failure = row.failure if isinstance(row.failure, dict) else {}
            return {
                "run_id": row.run_id, "status": row.status, "wait_reason": row.wait_reason, "agent_id": row.agent_id,
                "initiator_id": row.initiator_id, "parent_run_id": row.parent_run_id, "request_id": row.request_id,
                "conversation_id": row.conversation_id,
                # Chỉ mã lỗi: message của failure có thể mang chữ do model sinh.
                "failure_code": failure.get("code") if isinstance(failure.get("code"), str) else None,
                "created_at": row.created_at, "updated_at": row.updated_at, "sequence": row.created_seq,
                "trace_id": trace_id_for(row.run_id),
                "trace_url": trace_url(trace_id_for(row.run_id)) if template else None,
            }

        return self._page(query, runs.c.created_seq, f"admin-runs:{context.org_id}", cursor, limit, view)

    def requests(self, verified_user_id: str, *, status: str | None = None, agent_id: str | None = None,
                 time_range: TimeRange = TimeRange(), cursor: str | None = None, limit: int | None = None) -> Page:
        context = self._admin(verified_user_id)
        t = turn_requests.c
        query = select(t.request_id, t.conversation_id, t.requester_id, t.target_agent_id, t.status, t.run_id,
                       t.enqueue_sequence, t.attempts, t.lease_expires_at, t.next_attempt_at, t.failure_code,
                       t.claimed_at, t.created_at, t.updated_at, t.created_seq).where(t.org_id == context.org_id)
        if status is not None:
            query = query.where(t.status == status)
        if agent_id is not None:
            query = query.where(t.target_agent_id == agent_id)
        query = time_range.apply(query, t.created_at)

        def view(row) -> dict[str, Any]:
            return {
                "request_id": row.request_id, "conversation_id": row.conversation_id, "requester_id": row.requester_id,
                "target_agent_id": row.target_agent_id, "status": row.status, "run_id": row.run_id,
                "enqueue_sequence": row.enqueue_sequence, "attempts": row.attempts,
                "lease_expires_at": row.lease_expires_at, "next_attempt_at": row.next_attempt_at,
                "failure_code": row.failure_code, "claimed_at": row.claimed_at, "created_at": row.created_at,
                "updated_at": row.updated_at, "sequence": row.created_seq,
            }

        return self._page(query, t.created_seq, f"admin-requests:{context.org_id}", cursor, limit, view)

    # --- Phê duyệt ---

    def approvals(self, verified_user_id: str, *, kind: str | None = None, state: str | None = None,
                  time_range: TimeRange = TimeRange(), cursor: str | None = None, limit: int | None = None) -> Page:
        context = self._admin(verified_user_id)
        p = proposals.c
        with self._engine.connect() as conn:
            now = conn.execute(select(func.now())).scalar_one()
        query = select(p.proposal_id, p.revision, p.action, p.status, p.run_id, p.approver_ref, p.recipient_ref,
                       p.expires_at, p.created_at, p.created_seq).where(p.org_id == context.org_id)
        if kind == "step":
            query = query.where(p.action == STEP_ACTION)
        elif kind == "assignment":
            query = query.where(p.action == ASSIGNMENT_ACTION)
        elif kind == "effect":
            query = query.where(p.action.not_in([STEP_ACTION, ASSIGNMENT_ACTION]))
        if state == "pending":
            query = query.where(p.status == "pending", p.expires_at > now)
        elif state == "expired":
            query = query.where(p.status == "pending", p.expires_at <= now)
        elif state is not None:
            query = query.where(p.status == state)
        query = time_range.apply(query, p.created_at)
        page = self._page(query, p.created_seq, f"admin-approvals:{context.org_id}", cursor, limit, lambda row: row)
        decided = self._decisions(context.org_id, [(row.proposal_id, row.revision) for row in page.items])
        items = []
        for row in page.items:
            decision = decided.get((row.proposal_id, row.revision))
            expired = row.status == "pending" and row.expires_at <= now
            items.append({
                "proposal_id": row.proposal_id, "revision": row.revision, "kind": approval_kind(row.action),
                "action": row.action, "status": row.status, "state": "expired" if expired else row.status,
                "run_id": row.run_id, "approver_ref": row.approver_ref, "recipient_ref": row.recipient_ref,
                "created_at": row.created_at, "expires_at": row.expires_at, "sequence": row.created_seq,
                # Không trả comment của decision: là nội dung người duyệt viết.
                "decision": None if decision is None else {
                    "decision_id": decision.decision_id, "actor_id": decision.actor_id, "choice": decision.choice,
                    "decided_at": decision.created_at},
            })
        return Page(items=items, next_cursor=page.next_cursor)

    def _decisions(self, org_id: str, keys: list[tuple[str, int]]) -> dict[tuple[str, int], Any]:
        if not keys:
            return {}
        d = decisions.c
        condition = or_(*(and_(d.proposal_id == proposal_id, d.revision == revision) for proposal_id, revision in keys))
        with self._engine.connect() as conn:
            rows = conn.execute(select(d.decision_id, d.proposal_id, d.revision, d.actor_id, d.choice, d.created_at)
                                .where(d.org_id == org_id, condition).order_by(d.created_seq)).all()
        return {(row.proposal_id, row.revision): row for row in rows}  # decision cuối của revision thắng

    # --- Kết nối (MCP) ---

    def connectors(self, verified_user_id: str) -> dict[str, Any]:
        context = self._admin(verified_user_id)
        org_id = context.org_id
        template = self._current_template(org_id)
        try:
            allowlist = allowed_origins()
        except McpCallError as error:
            raise ConfigurationError(error.message) from None
        manifests = {manifest.tool_id: manifest for manifest in template.tool_manifests}
        bindings = [binding for binding in template.tools if binding.connector == "mcp"]

        probes: dict[tuple[str, str | None], ProbeResult] = {}
        with self._engine.connect() as conn:
            connection = root_org(conn, org_id)  # Spec 087 §8: space gọi MCP bằng org gốc
        tools = []
        for binding in bindings:
            params = McpParams.model_validate(binding.params)
            key = (params.server_ref, params.auth_ref)
            if key not in probes:
                probes[key] = self._probe.check(connection, params)
            result = probes[key]
            manifest = manifests.get(binding.tool_id)
            drift, reason = _drift(manifest, params, result)
            try:
                entry = directory_entry(params)
            except McpCallError as error:
                raise ConfigurationError(error.message) from None
            tools.append({
                "tool_id": binding.tool_id, "connector": "mcp", "remote_tool": params.remote_tool,
                "risk_tier": params.risk_tier, "server_ref": params.server_ref,
                "server_origin": manifest.server_origin if manifest else None,
                "input_schema_digest": manifest.input_schema_digest if manifest else None,
                "drift": drift, "drift_reason": reason,
                "bound_agents": tool_users(template, binding.tool_id),
                # Spec 022: trần ghi của mục danh mục và giới hạn đang áp (env chung nếu binding `env:`).
                "allow_write": bool(entry and entry.allow_write), "limits": entry_limits(entry),
            })

        servers = []
        seen_origins: set[str] = set()
        for (server_ref, _), result in probes.items():
            origin = result.origin or next((manifests[t["tool_id"]].server_origin for t in tools
                                            if t["server_ref"] == server_ref and t["tool_id"] in manifests), None)
            if origin:
                seen_origins.add(origin)
            servers.append({
                "origin": origin, "server_ref": server_ref, "allowlisted": origin in allowlist if origin else False,
                "reachability": result.reachability, "error_code": result.error_code, "latency_ms": result.latency_ms,
                "checked_at": result.checked_at, "cached": result.cached,
                "tool_ids": [t["tool_id"] for t in tools if t["server_ref"] == server_ref],
            })
        # Origin có trong allowlist mà Template không bind: không biết đường dẫn MCP nên không kiểm tra.
        for origin in sorted(allowlist - seen_origins):
            servers.append({"origin": origin, "server_ref": None, "allowlisted": True, "reachability": "not_checked",
                            "error_code": None, "latency_ms": None, "checked_at": None, "cached": False,
                            "tool_ids": []})

        a = audit_events.c
        with self._engine.connect() as conn:
            calls = conn.execute(
                select(a.created_seq, a.created_at, a.actor_id, a.agent_id, a.run_id, a.resource_id, a.decision,
                       a.reason_code, a.duration_ms, a.target_origin, a.call_id)
                .where(a.org_id == org_id, a.event == TOOL_CALL_EVENT)
                .order_by(a.created_seq.desc()).limit(resolve_limit(None))).all()
        return {
            "template_version": self._current_version(org_id),
            "servers": servers,
            "tools": tools,
            "recent_calls": [{
                "sequence": row.created_seq, "created_at": row.created_at, "requester_id": row.actor_id,
                "agent_id": row.agent_id, "run_id": row.run_id, "tool_id": row.resource_id, "decision": row.decision,
                "result": row.reason_code, "duration_ms": row.duration_ms, "target_origin": row.target_origin,
                "call_id": row.call_id,
            } for row in calls],
        }

    # --- Audit ---

    def _audit_query(self, context: ExecutionContext, *, action: str | None, actor_id: str | None,
                     decision: str | None, time_range: TimeRange, scope: str) -> Select:
        a = audit_events.c
        query = select(a.event_id, a.created_seq, a.created_at, a.event, a.actor_id, a.agent_id, a.run_id,
                       a.resource_type, a.resource_id, a.decision, a.reason_code, a.policy_version, a.call_id,
                       a.connector, a.target_origin, a.duration_ms).where(a.org_id == context.org_id)
        if action is not None:
            # `agent.execute` khớp cả `authorization:agent.execute`; tên event đầy đủ khớp chính xác.
            query = query.where(or_(a.event == action, a.event.endswith(":" + action, autoescape=True)))
        if actor_id is not None:
            query = query.where(a.actor_id == actor_id)
        if decision is not None:
            query = query.where(a.decision == decision)
        if scope == "significant" and action is None:
            routine = and_(a.event.startswith("authorization:", autoescape=True),
                           or_(a.event.endswith(".read", autoescape=True), a.event.endswith(".view", autoescape=True)),
                           a.decision.is_distinct_from("deny"))
            query = query.where(~routine)
        return time_range.apply(query, a.created_at)

    @staticmethod
    def _audit_view(row) -> dict[str, Any]:
        return {
            "event_id": row.event_id, "sequence": row.created_seq, "created_at": row.created_at, "event": row.event,
            "actor_id": row.actor_id, "agent_id": row.agent_id, "run_id": row.run_id,
            "resource_type": row.resource_type, "resource_id": row.resource_id, "decision": row.decision,
            "reason_code": row.reason_code, "policy_version": row.policy_version, "call_id": row.call_id,
            "connector": row.connector, "target_origin": row.target_origin, "duration_ms": row.duration_ms,
        }

    def audit(self, verified_user_id: str, *, action: str | None = None, actor_id: str | None = None,
              decision: str | None = None, time_range: TimeRange = TimeRange(), cursor: str | None = None,
              limit: int | None = None, scope: str = "all") -> Page:
        """`scope=significant` bỏ các lượt xem thường lệ (`authorization:*.read` / `*.view` được cho phép): mỗi lần mở một trang là
        hàng chục dòng loại này và chìm các sự kiện thật. Lượt xem bị từ chối vẫn hiện; khi người dùng lọc theo `action` cụ thể thì
        `scope` không áp dụng (đang tìm đúng loại sự kiện đó)."""
        context = self._admin(verified_user_id)
        query = self._audit_query(context, action=action, actor_id=actor_id, decision=decision, time_range=time_range,
                                  scope=scope)
        return self._page(query, audit_events.c.created_seq, f"admin-audit:{context.org_id}", cursor, limit,
                          self._audit_view)

    def audit_export(self, verified_user_id: str, *, fmt: str, action: str | None = None, actor_id: str | None = None,
                     decision: str | None = None, time_range: TimeRange = TimeRange(), scope: str = "all") -> AuditExport:
        """Spec 113 §5 (AD-14): cùng bộ lọc với `audit`, mới nhất trước, tối đa `AUDIT_EXPORT_MAX_ROWS` dòng; stream theo lô
        (không nạp hết vào bộ nhớ). CSV có BOM UTF-8 (Excel đọc đúng tiếng Việt), ô bắt đầu bằng `= + - @` (hoặc tab/CR)
        thêm `'` ở đầu (chống CSV injection). Audit `audit.exported` trước khi trả dữ liệu."""
        context = self._admin(verified_user_id)
        org_id = context.org_id
        query = self._audit_query(context, action=action, actor_id=actor_id, decision=decision, time_range=time_range,
                                  scope=scope).order_by(audit_events.c.created_seq.desc())
        filters = {"action": action, "actor_id": actor_id, "decision": decision, "scope": scope, "format": fmt,
                   "since": time_range.since.isoformat() if time_range.since else None,
                   "until": time_range.until.isoformat() if time_range.until else None}
        with self._engine.begin() as conn:
            total = conn.execute(select(func.count()).select_from(
                query.limit(AUDIT_EXPORT_MAX_ROWS + 1).subquery())).scalar_one()
            append_audit(conn, org_id=org_id, actor_id=verified_user_id, event="audit.exported", resource_type="admin",
                         resource_id=org_id, decision="allow", payload_digest=content_digest(filters),
                         reason_code=f"rows={min(total, AUDIT_EXPORT_MAX_ROWS)}")
        engine = self._engine
        limited = query.limit(AUDIT_EXPORT_MAX_ROWS)

        def rows() -> Iterator[dict[str, Any]]:
            # Stream chạy sau khi route trả response: tự đặt phạm vi tenant của org (không dựa vào context của request).
            with tenant_scope(org_id), engine.connect() as conn:
                result = conn.execution_options(stream_results=True, yield_per=AUDIT_EXPORT_BATCH).execute(limited)
                for row in result:
                    yield self._audit_view(row)

        chunks = _audit_csv(rows()) if fmt == "csv" else _audit_jsonl(rows())
        stamp = datetime.now(UTC).strftime("%Y%m%d")
        return AuditExport(filename=f"cai-audit-{org_id}-{stamp}.{fmt}",
                           media_type="text/csv; charset=utf-8" if fmt == "csv" else "application/x-ndjson",
                           truncated=total > AUDIT_EXPORT_MAX_ROWS, chunks=chunks)

    # --- Template ---

    def template_versions(self, verified_user_id: str, *, cursor: str | None = None, limit: int | None = None) -> Page:
        context = self._admin(verified_user_id)
        v = template_versions.c
        current = self._current_version(context.org_id)
        query = select(v.version, v.template_id, v.digest, v.created_by, v.created_at, v.change_note).where(
            v.org_id == context.org_id)
        return self._page(query, v.version, f"admin-template-versions:{context.org_id}", cursor, limit,
                          lambda row: {"version": row.version, "template_id": row.template_id, "digest": row.digest,
                                       "created_by": row.created_by, "created_at": row.created_at,
                                       "current": row.version == current, "note": row.change_note})

    def template_diff(self, verified_user_id: str, *, from_version: int, to_version: int) -> dict[str, Any]:
        context = self._admin(verified_user_id)
        v = template_versions.c
        with self._engine.connect() as conn:
            rows = {row.version: row for row in conn.execute(
                select(v.version, v.digest, v.content).where(v.org_id == context.org_id,
                                                              v.version.in_([from_version, to_version]))).all()}
        if from_version not in rows or to_version not in rows:
            raise NotFound("template_version")
        before = template_files(template_from_content(rows[from_version].content))
        after = template_files(template_from_content(rows[to_version].content))
        files = []
        for name in sorted(before.keys() | after.keys()):
            if name not in after:
                files.append({"file": name, "change": "removed", "fields": []})
            elif name not in before:
                files.append({"file": name, "change": "added", "fields": []})
            elif before[name] != after[name]:
                files.append({"file": name, "change": "changed", "fields": diff_fields(before[name], after[name])})
        return {"from_version": from_version, "to_version": to_version, "from_digest": rows[from_version].digest,
                "to_digest": rows[to_version].digest, "files": files}

    # --- Nội bộ ---

    def _page(self, query: Select, sequence, kind: str, cursor: str | None, limit: int | None, to_view) -> Page:
        """Mới nhất trước theo cột sequence; đọc dư một dòng để biết còn trang sau."""
        limit = resolve_limit(limit)
        key = decode_cursor(kind, cursor)
        if key:
            boundary = key.get("sequence")
            if set(key) != {"sequence"} or not isinstance(boundary, int) or isinstance(boundary, bool):
                raise InvalidCursor(kind)
            query = query.where(sequence < boundary)
        with self._engine.connect() as conn:
            rows = conn.execute(query.order_by(sequence.desc()).limit(limit + 1)).all()
        next_cursor = None
        if len(rows) > limit:
            rows = rows[:limit]
            next_cursor = encode_cursor(kind, {"sequence": getattr(rows[-1], sequence.name)})
        return Page(items=[to_view(row) for row in rows], next_cursor=next_cursor)

    def _current_version(self, org_id: str) -> int | None:
        with self._engine.connect() as conn:
            return conn.execute(select(template_current.c.version).where(
                template_current.c.org_id == org_id)).scalar_one_or_none()

    def _current_template(self, org_id: str) -> Template:
        with self._engine.connect() as conn:
            pin = current_pin(conn, org_id)
            if pin is None:
                raise TemplateNotConfigured(org_id)
            content = conn.execute(select(template_versions.c.content).where(
                template_versions.c.org_id == org_id, template_versions.c.version == pin.version)).scalar_one()
        return template_from_content(content)


def _tracing_view() -> dict[str, bool]:
    return {"tracing_enabled": tracing_enabled(), "trace_links_enabled": trace_url_template() is not None}


def _drift(manifest, params: McpParams, result: ProbeResult) -> tuple[str, str | None]:
    """So manifest đã pin với `tools/list` hiện tại, cùng luật với kiểm drift của gate (Spec 012 §4.3)."""
    if manifest is None:
        return "unknown", "not_pinned"
    if result.tools is None:
        return "unknown", None
    if result.origin != manifest.server_origin:
        return "drift", "origin_changed"
    live = result.tools.get(manifest.remote_tool)
    if live is None:
        return "drift", "tool_missing"
    schema, annotations = live
    if not schema_compatible(manifest, schema):
        return "drift", "schema_changed"
    if destructive_hint(annotations) and not params.writes:
        return "drift", "destructive_hint"  # tool ghi (W/X, Spec 022) được phép khai destructiveHint
    return "in_sync", None


# --- Diff Template theo file/trường (chỉ đường dẫn, không giá trị) ---


def template_files(template: Template) -> dict[str, Any]:
    """Nội dung version theo layout file của Template (như export); file dữ liệu so bằng hash."""
    files: dict[str, Any] = {
        TEMPLATE_FILE: {field: getattr(template, field) for field in TemplateMeta.model_fields},
    }
    if template.default_scopes:  # Spec 047: khai trong template.yaml
        files[TEMPLATE_FILE]["default_scopes"] = {connector: scope.model_dump(mode="json")
                                                  for connector, scope in template.default_scopes.items()}
    for name, (_, field) in SECTION_FILES.items():
        value = getattr(template, field)
        files[name] = value.model_dump(mode="json") if field == "rules" else {
            field: [item.model_dump(mode="json") for item in value]}
    for agent in template.agents:
        files[f"agents/{agent.member_id}.yaml"] = agent.model_dump(mode="json")
    for skill in template.skills:
        # Spec 063 §3: skill là thư mục; file kèm so bằng hash (text) / sha256 của blob.
        folder = f"skills/{skill.skill_id}"
        files[f"{folder}/SKILL.md"] = skill.model_dump(mode="json", exclude={"references", "files"})
        for relative, text in skill.references.items():
            files[f"{folder}/{relative}"] = {"sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}
        for item in skill.files:
            files[f"{folder}/{item.path}"] = {"sha256": item.sha256}
    for artifact in template.artifacts:
        # Spec 068 §2: artifact so theo manifest (field ở dòng đầu + sha256 của file).
        files[artifact.file.path] = artifact.model_dump(mode="json")
    for relative, text in template.files.items():
        files[relative] = {"sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}
    if template.tool_manifests:
        files[TOOL_MANIFESTS_FILE] = {manifest.tool_id: manifest.model_dump(mode="json")
                                      for manifest in template.tool_manifests}
    return files


def _item_id(item: Any) -> str | None:
    if isinstance(item, dict):
        for key in _ITEM_ID_KEYS:
            if isinstance(item.get(key), str):
                return item[key]
    return None


def _flatten(value: Any, path: str, out: dict[str, Any]) -> None:
    if isinstance(value, dict) and value:
        for key, inner in value.items():
            _flatten(inner, f"{path}.{key}" if path else str(key), out)
    elif isinstance(value, list) and value:
        ids = [_item_id(item) for item in value]
        keyed = all(ids) and len(set(ids)) == len(ids)
        for index, item in enumerate(value):
            _flatten(item, f"{path}[{ids[index] if keyed else index}]", out)
    else:
        # Lá (hoặc dict/list rỗng): giữ giá trị để so; không bao giờ trả ra ngoài.
        out[path] = content_digest({"v": value})


def diff_fields(before: Any, after: Any) -> list[dict[str, str]]:
    left: dict[str, Any] = {}
    right: dict[str, Any] = {}
    _flatten(before, "", left)
    _flatten(after, "", right)
    changes = []
    for path in sorted(left.keys() | right.keys()):
        if path not in right:
            changes.append({"path": path, "change": "removed"})
        elif path not in left:
            changes.append({"path": path, "change": "added"})
        elif left[path] != right[path]:
            changes.append({"path": path, "change": "changed"})
    return changes

