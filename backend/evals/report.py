"""Điểm, cổng regression và file kết quả của eval (Spec 123 §5–§6).

- Lần chạy (trial) đạt khi mọi grader được tính đều đạt. Ca: `pass_rate` (tỉ lệ lần đạt), `pass_at_k` (ít nhất một lần
  đạt), `pass_all_k` (mọi lần đạt; pass^k). Điểm bộ = 100 × trung bình `pass_rate` các ca; điểm chung = trung bình mọi ca.
- Cổng: model scripted tất định nên mọi ca phải đạt; live so với baseline của cùng model, một bộ tụt quá
  `live_tolerance_points` điểm là regression. Không có baseline thì chỉ báo cáo, trừ khi mọi lần chạy đều hỏng.
- So sánh hai lần chạy (C1): chênh điểm chung tối đa `max_gap` điểm.
"""

import json
import statistics
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.dataset import Case, Mode
from evals.graders import GradeResult, Trace

RESULTS_FORMAT = 1
FINAL_TEXT_LIMIT = 2000


@dataclass
class TrialResult:
    trace: Trace
    grades: list[GradeResult]
    duration_ms: int
    cost_usd: float = 0.0

    @property
    def passed(self) -> bool:
        counted = [grade for grade in self.grades if grade.passed is not None]
        return self.trace.error is None and bool(counted) and all(grade.passed for grade in counted)

    def as_json(self) -> dict[str, Any]:
        trace = self.trace
        return {"passed": self.passed, "state": trace.state, "failure_code": trace.failure_code, "error": trace.error,
                "duration_ms": self.duration_ms, "cost_usd": round(self.cost_usd, 6), "run_ids": trace.run_ids,
                # Đọc transcript khi chấm sai (Spec 123 §6): câu trả lời cuối, cắt ở FINAL_TEXT_LIMIT ký tự.
                "final_text": (trace.final_text or "")[:FINAL_TEXT_LIMIT],
                "tool_calls": [{"tool_id": call.tool_id, "status": call.status} for call in trace.tool_calls],
                "approvals": [{"action": item.action, "status": item.status, "effect_status": item.effect_status}
                              for item in trace.approvals],
                "graders": [grade.as_json() for grade in self.grades]}


@dataclass
class CaseResult:
    case: Case
    trials: list[TrialResult]

    @property
    def pass_rate(self) -> float:
        return sum(trial.passed for trial in self.trials) / len(self.trials)

    def as_json(self) -> dict[str, Any]:
        return {"id": self.case.id, "suite": self.case.suite, "lang": self.case.lang, "tags": self.case.tags,
                "pass_rate": round(self.pass_rate, 4), "pass_at_k": any(trial.passed for trial in self.trials),
                "pass_all_k": all(trial.passed for trial in self.trials), "k": len(self.trials),
                "trials": [trial.as_json() for trial in self.trials]}


def score(cases: list[CaseResult]) -> float:
    return round(100 * statistics.fmean(case.pass_rate for case in cases), 2) if cases else 0.0


def suite_scores(cases: list[CaseResult]) -> dict[str, float]:
    names = sorted({case.case.suite for case in cases})
    return {name: score([case for case in cases if case.case.suite == name]) for name in names}


def gate(mode: Mode, cases: list[CaseResult], baseline: dict[str, Any] | None, tolerance: float) -> dict[str, Any]:
    reasons: list[str] = []
    if mode == "scripted":
        reasons += [f"{case.case.id} không đạt trên model scripted" for case in cases if case.pass_rate < 1]
    else:
        # Không lần chạy nào ra kết quả của model (run hỏng, hết giờ, lỗi runner): khóa hoặc stack hỏng, eval không đo
        # được gì, kể cả khi chưa có baseline.
        trials = [trial for case in cases for trial in case.trials]
        if trials and all(trial.trace.error or trial.trace.state in {"failed", "timeout"} for trial in trials):
            reasons.append("mọi lần chạy đều hỏng (khóa provider hoặc stack); xem .local/evals/stack/backend.log")
    if mode == "live" and baseline is not None:
        current = suite_scores(cases)
        for name, before in sorted((baseline.get("suites") or {}).items()):
            if name in current and current[name] < before - tolerance:
                reasons.append(f"bộ {name}: {current[name]:.1f} điểm, baseline {before:.1f} (cho phép tụt {tolerance:g})")
    return {"passed": not reasons, "reasons": reasons, "baseline": baseline is not None or mode == "scripted"}


def results_document(*, mode: Mode, model_ref: str | None, cases: list[CaseResult], started_at: datetime,
                     git_sha: str | None, judge: dict[str, Any] | None, gate_result: dict[str, Any],
                     baseline_path: str | None) -> dict[str, Any]:
    return {"format_version": RESULTS_FORMAT, "mode": mode, "model_ref": model_ref, "git_sha": git_sha,
            "started_at": started_at.isoformat(), "finished_at": datetime.now(UTC).isoformat(),
            "score": score(cases), "suites": suite_scores(cases), "cases_total": len(cases),
            "cases_passed": sum(case.pass_rate == 1 for case in cases),
            "cost_usd": round(sum(trial.cost_usd for case in cases for trial in case.trials), 6),
            "judge": judge, "baseline_path": baseline_path, "gate": gate_result,
            "cases": [case.as_json() for case in cases]}


def baseline_document(results: dict[str, Any]) -> dict[str, Any]:
    return {"format_version": RESULTS_FORMAT, "mode": results["mode"], "model_ref": results["model_ref"],
            "git_sha": results["git_sha"], "created_at": results["finished_at"], "score": results["score"],
            "suites": results["suites"], "judge_model": (results.get("judge") or {}).get("models_seen"),
            "cases": {case["id"]: case["pass_rate"] for case in results["cases"]}}


def compare(first: dict[str, Any], second: dict[str, Any], *, max_gap: float) -> dict[str, Any]:
    """C1: hai lần chạy cùng bộ ca (thường OpenAI và Anthropic) chênh điểm chung không quá `max_gap`."""
    ids_first = {case["id"] for case in first["cases"]}
    ids_second = {case["id"] for case in second["cases"]}
    gap = round(abs(first["score"] - second["score"]), 2)
    suites = sorted(set(first["suites"]) | set(second["suites"]))
    reasons = []
    if ids_first != ids_second:
        reasons.append("hai lần chạy không cùng bộ ca")
    if gap > max_gap:
        reasons.append(f"chênh {gap:g} điểm, tối đa {max_gap:g}")
    return {"format_version": RESULTS_FORMAT, "max_gap": max_gap, "gap": gap, "passed": not reasons,
            "reasons": reasons,
            "runs": [{"model_ref": doc["model_ref"], "mode": doc["mode"], "score": doc["score"],
                      "started_at": doc["started_at"]} for doc in (first, second)],
            "suites": {name: [first["suites"].get(name), second["suites"].get(name)] for name in suites}}


def goal_report(entries: list[tuple[str, list[str], bool]]) -> dict[str, Any]:
    """Định dạng report của `backend/tests/goal_plugin.py` để `tools/goal/run.mjs --from-reports` gộp vào scorecard."""
    return {"tests": [{"nodeid": name, "checks": checks, "outcome": "passed" if ok else "failed", "when": "call"}
                      for name, checks, ok in entries]}


def write_json(path: Path, document: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def summary_lines(results: dict[str, Any]) -> list[str]:
    lines = [f"Eval {results['mode']}" + (f" (model {results['model_ref']})" if results["model_ref"] else "")
             + f": {results['score']:.1f} điểm, {results['cases_passed']}/{results['cases_total']} ca đạt, "
               f"chi phí ${results['cost_usd']:.4f}"]
    lines += [f"  {name}: {value:.1f}" for name, value in results["suites"].items()]
    for case in results["cases"]:
        if case["pass_rate"] < 1:
            failed = [grade for trial in case["trials"] for grade in trial["graders"] if grade["passed"] is False]
            errors = [trial["error"] for trial in case["trials"] if trial["error"]]
            detail = "; ".join([f"{grade['type']}: {grade['reason']}" for grade in failed[:3]] + errors[:1])
            lines.append(f"  ✗ {case['id']} ({case['pass_rate']:.0%}): {detail}")
    gate_result = results["gate"]
    lines.append("Cổng: đạt" if gate_result["passed"] else "Cổng: KHÔNG đạt — " + "; ".join(gate_result["reasons"]))
    return lines
