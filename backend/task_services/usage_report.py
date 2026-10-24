"""Báo cáo usage để đặt ngân sách theo số liệu (Spec 036 §4).

Từ root: `npm run usage:report -- --org <org_id> [--since YYYY-MM-DD] [--json]` (cần CAI_DATABASE_URL trong .env).
Trực tiếp: `uv run --env-file ../.env --directory backend python -m task_services.usage_report --org <org_id>`.

Đọc `run_usage` (mỗi run: lượt model, token vào + ra, thời gian worker chạy graph) và `run_tree_budgets` (mỗi cây) cùng
kết quả ở `runs` (succeeded/failed, kết quả một phần và lý do) và Template version run đã pin. In theo agent (một run)
và theo cây (run gốc): p50/p95/max của lượt, token, thời gian; số run hết ngân sách; trần gợi ý.

Trần gợi ý = max(⌈1,5 × p95⌉, max của các run thành công đầy đủ): không bao giờ thấp hơn mức một run thành công đã
cần. Run chạm trần là số liệu bị cắt (nhu cầu thật có thể lớn hơn), nên báo cáo đếm riêng; nhiều run chạm trần thì nâng
trần rồi đo lại thay vì tin p95. Operator tự đặt env/thiết lập org/`budget` của Template; lệnh này chỉ đọc, không ghi.
Run tạo trước migration 0030 không có số liệu và không nằm trong báo cáo.

Spec 041: `tokens` là **token tính ngân sách** = vào chưa cache + vào đã cache × `CAI_BUDGET_CACHED_INPUT_WEIGHT` + ra
(cùng công thức worker dùng để so với trần), nên trần gợi ý đúng đơn vị của env. Cột `cache` = tỷ lệ token vào đọc từ
prompt cache (`cached_input_tokens` / `input_tokens`, migration 0033; run trước đó tính là 0).
"""

import argparse
import json
import math
import sys
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, time, timezone
from typing import Any

from sqlalchemy import text

from harness.runtime.budget import weighted_tokens
from persistence.tenancy import system_entry

SUGGEST_FACTOR = 1.5

_RUN_ROWS = text(
    """
    SELECT u.run_id, u.root_run_id, u.agent_id, u.model_steps, u.input_tokens, u.output_tokens,
           u.cached_input_tokens,
           u.active_ms, r.status, r.parent_run_id IS NULL AS is_root, r.output -> 'partial' AS partial,
           r.failure ->> 'code' AS failure_code, (s.snapshot -> 'template' ->> 'version')::int AS template_version
    FROM run_usage u
    JOIN runs r ON r.org_id = u.org_id AND r.run_id = u.run_id
    LEFT JOIN run_config_snapshots s ON s.org_id = u.org_id AND s.run_id = u.run_id
    WHERE u.org_id = :org AND r.created_at >= :since
    """
)

_TREE_ROWS = text(
    """
    SELECT b.root_run_id, b.model_steps, b.input_tokens, b.output_tokens, b.cached_input_tokens, b.active_ms, r.status,
           r.agent_id, r.output -> 'partial' AS partial, r.failure ->> 'code' AS failure_code
    FROM run_tree_budgets b
    JOIN runs r ON r.org_id = b.org_id AND r.run_id = b.root_run_id
    WHERE b.org_id = :org AND r.created_at >= :since AND r.status IN ('succeeded', 'failed', 'cancelled')
    """
)


@dataclass(frozen=True)
class UsageRow:
    """Một run (hoặc một cây) đã kết thúc. `partial`: lý do kết quả một phần (Spec 036) hoặc None."""

    key: str
    steps: int
    tokens: int
    seconds: float
    status: str
    partial: dict[str, Any] | None = None
    template_version: int | None = None
    # Spec 041: token vào (gồm phần cache) và phần đọc từ prompt cache; `tokens` là token tính ngân sách.
    input_tokens: int = 0
    cached_input_tokens: int = 0

    @property
    def budget_exhausted(self) -> bool:
        return bool(self.partial) and self.partial.get("reason") == "budget_exhausted"

    @property
    def complete_success(self) -> bool:
        return self.status == "succeeded" and not self.partial


def percentile(values: Sequence[float], q: float) -> float:
    """Phân vị theo nearest-rank (giá trị quan sát được, không nội suy); rỗng → 0."""
    if not values:
        return 0
    ordered = sorted(values)
    return ordered[max(0, math.ceil(q * len(ordered)) - 1)]


def suggest(values: Sequence[float], successful: Sequence[float]) -> int:
    """Trần gợi ý: max(⌈1,5 × p95⌉, max của run thành công đầy đủ); rỗng → 0 (không đủ số liệu)."""
    if not values:
        return 0
    return int(max(math.ceil(SUGGEST_FACTOR * percentile(values, 0.95)), max(successful, default=0)))


@dataclass
class Group:
    name: str
    rows: list[UsageRow] = field(default_factory=list)

    def stats(self, metric: str) -> dict[str, float]:
        values = [getattr(row, metric) for row in self.rows]
        successful = [getattr(row, metric) for row in self.rows if row.complete_success]
        return {"p50": percentile(values, 0.5), "p95": percentile(values, 0.95), "max": max(values, default=0),
                "suggested": suggest(values, successful)}

    def summary(self) -> dict[str, Any]:
        reasons: dict[str, int] = {}
        for row in self.rows:
            if row.partial:
                key = row.partial.get("budget") or row.partial.get("reason") or "unknown"
                reasons[key] = reasons.get(key, 0) + 1
        return {
            "name": self.name, "runs": len(self.rows),
            "budget_exhausted": sum(row.budget_exhausted for row in self.rows),
            "partial": sum(bool(row.partial) for row in self.rows),
            "failed": sum(row.status == "failed" for row in self.rows),
            "partial_reasons": dict(sorted(reasons.items())),
            "template_versions": sorted({row.template_version for row in self.rows if row.template_version}),
            "steps": self.stats("steps"), "tokens": self.stats("tokens"), "seconds": self.stats("seconds"),
            "input_tokens": sum(row.input_tokens for row in self.rows),
            "cached_input_tokens": sum(row.cached_input_tokens for row in self.rows),
            "cache_ratio": _ratio(sum(row.cached_input_tokens for row in self.rows),
                                  sum(row.input_tokens for row in self.rows)),
        }


def _ratio(part: int, whole: int) -> float:
    return round(part / whole, 4) if whole else 0.0


def aggregate(runs: Iterable[tuple[str, UsageRow]], trees: Iterable[UsageRow]) -> dict[str, Any]:
    """Gộp số liệu: theo agent (mỗi run) và cho mọi cây; kèm trần env gợi ý."""
    by_agent: dict[str, Group] = {}
    for agent_id, row in runs:
        by_agent.setdefault(agent_id, Group(agent_id)).rows.append(row)
    agents = [group.summary() for _, group in sorted(by_agent.items())]
    tree = Group("tree")
    tree.rows.extend(trees)
    tree_summary = tree.summary()
    all_runs = Group("run")
    for group in by_agent.values():
        all_runs.rows.extend(group.rows)
    run_summary = all_runs.summary()
    return {
        "agents": agents, "runs": run_summary, "trees": tree_summary,
        "suggested_env": {
            "CAI_RUN_MAX_MODEL_STEPS": run_summary["steps"]["suggested"],
            "CAI_RUN_MAX_TOKENS": run_summary["tokens"]["suggested"],
            "CAI_RUN_TREE_MAX_MODEL_STEPS": tree_summary["steps"]["suggested"],
            "CAI_RUN_TREE_MAX_TOKENS": tree_summary["tokens"]["suggested"],
            "CAI_RUN_TREE_MAX_SECONDS": math.ceil(tree_summary["seconds"]["suggested"]),
        },
    }


def _tokens(row, weight: float) -> dict[str, int]:
    inputs, cached = int(row["input_tokens"]), int(row["cached_input_tokens"])
    return {"tokens": weighted_tokens(inputs, int(row["output_tokens"]), cached, weight), "input_tokens": inputs,
            "cached_input_tokens": cached}


def load(conn, org_id: str, since: datetime, cached_weight: float | None = None) -> dict[str, Any]:
    """`cached_weight` None = `CAI_BUDGET_CACHED_INPUT_WEIGHT` hiện hành (như worker)."""
    if cached_weight is None:
        from runtime_config import cached_input_weight

        cached_weight = cached_input_weight()
    params = {"org": org_id, "since": since}
    runs = []
    for row in conn.execute(_RUN_ROWS, params).mappings():
        if row["status"] not in {"succeeded", "failed", "cancelled"}:
            continue  # run chưa kết thúc: số liệu còn tăng
        runs.append((row["agent_id"], UsageRow(
            key=row["run_id"], steps=int(row["model_steps"]), seconds=int(row["active_ms"]) / 1000,
            status=row["status"], partial=row["partial"], template_version=row["template_version"],
            **_tokens(row, cached_weight))))
    trees = [UsageRow(key=row["root_run_id"], steps=int(row["model_steps"]), seconds=int(row["active_ms"]) / 1000,
                      status=row["status"], partial=row["partial"], **_tokens(row, cached_weight))
             for row in conn.execute(_TREE_ROWS, params).mappings()]
    report = aggregate(runs, trees)
    report["cached_input_weight"] = cached_weight
    return report


def _fmt(stats: dict[str, float], *, seconds: bool = False) -> str:
    cell = (lambda value: f"{value:.1f}") if seconds else (lambda value: f"{int(value)}")
    return f"{cell(stats['p50'])}/{cell(stats['p95'])}/{cell(stats['max'])}"


def render(report: dict[str, Any], *, org_id: str, since: date) -> str:
    lines = [f"Usage report — org {org_id}, từ {since.isoformat()}: {report['runs']['runs']} run đã kết thúc, "
             f"{report['trees']['runs']} cây", ""]
    header = (f"{'agent':<28} {'runs':>5} {'steps p50/p95/max':>18} {'tokens p50/p95/max':>26} "
              f"{'giây p50/p95/max':>20} {'hết NS':>6} {'1 phần':>6} {'failed':>6} {'gợi ý steps':>11} "
              f"{'gợi ý tokens':>12} {'cache':>6}")
    lines += ["Theo agent (một run)", header]
    for group in [*report["agents"], {**report["runs"], "name": "(mọi agent)"}]:
        lines.append(f"{group['name'][:28]:<28} {group['runs']:>5} {_fmt(group['steps']):>18} "
                     f"{_fmt(group['tokens']):>26} {_fmt(group['seconds'], seconds=True):>20} "
                     f"{group['budget_exhausted']:>6} {group['partial']:>6} {group['failed']:>6} "
                     f"{group['steps']['suggested']:>11} {group['tokens']['suggested']:>12} "
                     f"{_pct(group.get('cache_ratio', 0)):>6}")
    tree = report["trees"]
    lines += ["", "Theo cây (run gốc + mọi run được giao việc)",
              f"{'cây':<28} {tree['runs']:>5} {_fmt(tree['steps']):>18} {_fmt(tree['tokens']):>26} "
              f"{_fmt(tree['seconds'], seconds=True):>20} {tree['budget_exhausted']:>6} {tree['partial']:>6} "
              f"{tree['failed']:>6} {tree['steps']['suggested']:>11} {tree['tokens']['suggested']:>12} "
              f"{_pct(tree.get('cache_ratio', 0)):>6}"]
    reasons = report["runs"]["partial_reasons"]
    if reasons:
        lines += ["", "Lý do kết quả một phần (run): " + ", ".join(f"{key}={value}" for key, value in reasons.items())]
    weight = report.get("cached_input_weight")
    if weight is not None:
        lines += ["", f"tokens = token tính ngân sách: vào chưa cache + vào đã cache × {weight:g} "
                      "(CAI_BUDGET_CACHED_INPUT_WEIGHT) + ra; cache = tỷ lệ token vào đọc từ prompt cache."]
    lines += ["", "Trần gợi ý = max(⌈1,5 × p95⌉, max của run thành công đầy đủ). Run hết ngân sách là số liệu bị cắt.",
              "Gợi ý env (operator tự đặt; trang Cài đặt chỉ hạ được, Template `budget` đặt theo agent):"]
    for name, value in report["suggested_env"].items():
        lines.append(f"  {name}={value}" if value else f"  {name}=(chưa đủ số liệu)")
    return "\n".join(lines)


def _pct(value: float) -> str:
    return f"{value * 100:.0f}%"


@system_entry("cli: báo cáo dùng model của một org")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="usage:report", description="Báo cáo usage run/cây để đặt ngân sách.")
    parser.add_argument("--org", required=True, help="org_id")
    parser.add_argument("--since", type=date.fromisoformat, default=date(1970, 1, 1),
                        help="chỉ tính run tạo từ ngày này (YYYY-MM-DD, UTC)")
    parser.add_argument("--json", action="store_true", help="in JSON thay vì bảng")
    args = parser.parse_args(argv)
    from persistence.db import create_admin_engine_from_env

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")  # console Windows mặc định cp1252 không in được tiếng Việt

    engine = create_admin_engine_from_env()
    try:
        with engine.connect() as conn:
            report = load(conn, args.org, datetime.combine(args.since, time.min, tzinfo=timezone.utc))
    finally:
        engine.dispose()
    print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else render(report, org_id=args.org,
                                                                                    since=args.since))
    return 0


if __name__ == "__main__":
    sys.exit(main())
