"""CLI của eval (Spec 123 §7). Từ root:

    npm run eval                                   # mọi bộ, model scripted, stack eval riêng; cổng: mọi ca phải đạt
    npm run eval -- --suite approvals --case approvals/close-ticket-vi
    npm run eval -- --live --provider anthropic    # model thật (cần khóa trong env), mọi agent của org eval dùng Claude
    npm run eval -- --live --provider openai --update-baseline
    npm run eval:compare -- .local/evals/latest-live-model-specialist.json .local/evals/latest-live-model-claude-sonnet.json
    npm run eval -- validate                       # chỉ kiểm định dạng bộ ca và cấu hình

Exit 0 = cổng đạt, 1 = regression hoặc ca không đạt, 2 = lỗi cấu hình/dùng sai.
"""

import argparse
import json
import os
import subprocess
import sys
import time
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from evals.client import EvalApi, TrialRunner
from evals.dataset import EVALS_DIR, REPO_ROOT, Case, Suite, load_config, load_suites, script_document, select_cases
from evals.graders import grade
from evals.judge import OpenAIJudge
from evals.report import (
    CaseResult, TrialResult, baseline_document, compare, gate, goal_report, results_document, summary_lines, write_json,
)
from evals.stack import STATE_DIR, EvalStack
from evals.usage import UsageReader

COMMANDS = ("run", "compare", "validate")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="npm run eval --", description="Eval của platform (Spec 123).")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="chạy bộ ca (mặc định)")
    run.add_argument("--suite", action="append", help="chỉ chạy bộ này (lặp được)")
    run.add_argument("--case", action="append", help="chỉ chạy ca này (lặp được)")
    run.add_argument("--live", action="store_true", help="model thật thay cho model scripted (cần khóa provider)")
    target = run.add_mutually_exclusive_group()
    target.add_argument("--model", help="model_ref của catalog đặt cho mọi agent của org eval (chỉ với --live)")
    target.add_argument("--provider", help="tên trong provider_models của evals/config.json (chỉ với --live)")
    run.add_argument("--trials", type=int, help="số lần chạy mỗi ca (mặc định theo config)")
    judge = run.add_mutually_exclusive_group()
    judge.add_argument("--judge", action="store_true", help="bật judge cho rubric (mặc định bật khi --live)")
    judge.add_argument("--no-judge", action="store_true", help="tắt judge (rubric bị bỏ qua)")
    run.add_argument("--baseline", type=Path, help="baseline để so (mặc định evals/baselines/live-<model>.json)")
    run.add_argument("--update-baseline", action="store_true", help="ghi baseline từ lần chạy này (chỉ --live)")
    run.add_argument("--api-url", help="dùng stack đang chạy thay cho stack eval riêng (kịch bản scripted phải khớp)")
    run.add_argument("--database-url", help="DB của stack eval (mặc định CAI_EVAL_DATABASE_URL hoặc cai_eval_e2e)")
    run.add_argument("--out", type=Path, help="file kết quả (mặc định .local/evals/results/<giờ>-<chế độ>.json)")
    run.add_argument("--goal-report", type=Path, help="ghi report cho scorecard (`tools/goal/run.mjs --from-reports`)")
    cmp = sub.add_parser("compare", help="so hai file kết quả (C1: chênh điểm tối đa --max-gap)")
    cmp.add_argument("first", type=Path)
    cmp.add_argument("second", type=Path)
    cmp.add_argument("--max-gap", type=float, default=5.0)
    cmp.add_argument("--goal-report", type=Path)
    sub.add_parser("validate", help="kiểm định dạng bộ ca và cấu hình")
    return parser


def _user_path(path: Path | None) -> Path | None:
    """Đường dẫn tương đối tính từ thư mục người gọi `npm run` (`INIT_CWD`), không phải `backend/` của `uv --directory`."""
    if path is None or path.is_absolute():
        return path
    return Path(os.environ.get("INIT_CWD") or os.getcwd()) / path


def _git_sha() -> str | None:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT, capture_output=True, text=True,
                              check=True).stdout.strip() or None
    except (OSError, subprocess.CalledProcessError):
        return None


def _model_ref(args: argparse.Namespace, provider_models: dict[str, str]) -> str | None:
    if args.provider:
        if args.provider not in provider_models:
            raise SystemExit(f"--provider phải là một trong: {', '.join(sorted(provider_models))}")
        return provider_models[args.provider]
    return args.model


def _apply_model(api: EvalApi, suites: list[Suite], cases: list[Case], model_ref: str) -> None:
    """Đặt model của org (Spec 033 `PUT /settings/model`) cho mọi org có ca được chọn, bằng admin của bộ."""
    admins = {suite.org: suite.org_admin for suite in suites}
    for org in sorted({case.org for case in cases}):
        admin = admins.get(org)
        if not admin:
            raise SystemExit(f"bộ eval của org {org} chưa khai org_admin, không đặt được --model")
        current = api.call("GET", "/settings/model", user=admin)
        fields = {key: current.get(key) for key in ("max_output_tokens", "max_model_steps", "tree_max_model_steps",
                                                     "reasoning_summary", "max_tokens", "tree_max_tokens",
                                                     "tree_max_seconds")}
        api.call("PUT", "/settings/model", user=admin,
                 json={**fields, "expected_version": current["version"], "model_ref": model_ref,
                       "auto_mode_disabled": bool(current.get("auto_mode_disabled")),
                       "compaction_soft_pct": current.get("compaction_soft_pct") or 50,
                       "compaction_hard_pct": current.get("compaction_hard_pct") or 75})


def _run(args: argparse.Namespace) -> int:
    config = load_config()
    suites = load_suites()
    cases = select_cases(suites, suite_names=args.suite, case_ids=args.case)
    mode = "live" if args.live else "scripted"
    if not args.live and (args.model or args.provider or args.update_baseline):
        print("--model, --provider và --update-baseline chỉ dùng với --live", file=sys.stderr)
        return 2
    if args.live and not (os.environ.get("OPENAI_API_KEY") or os.environ.get("ANTHROPIC_API_KEY")):
        print("--live cần OPENAI_API_KEY hoặc ANTHROPIC_API_KEY trong môi trường", file=sys.stderr)
        return 2
    model_ref = _model_ref(args, config.provider_models)
    judge = None
    if args.judge or (args.live and not args.no_judge):
        if os.environ.get("OPENAI_API_KEY"):
            from openai import OpenAI

            judge = OpenAIJudge(OpenAI(api_key=os.environ["OPENAI_API_KEY"]), config.judge)
        elif args.judge:
            print("--judge cần OPENAI_API_KEY (judge ghim trên OpenAI)", file=sys.stderr)
            return 2
        else:
            print("Không có OPENAI_API_KEY: bỏ qua grader rubric (judge)", file=sys.stderr)
    started = datetime.now(UTC)
    database_url = args.database_url or os.environ.get("CAI_EVAL_DATABASE_URL")
    results: list[CaseResult] = []
    models: list[dict[str, Any]] = []
    with ExitStack() as stack:
        if args.api_url:
            base_url = args.api_url
        else:
            eval_stack = stack.enter_context(EvalStack(script=script_document(cases), live=args.live,
                                                       database_url=database_url))
            base_url = eval_stack.base_url
            database_url = database_url or "postgresql://cai:cai-local-only@127.0.0.1:5433/cai_eval_e2e"
        api = EvalApi(base_url)
        stack.callback(api.close)
        usage = UsageReader(database_url) if database_url else None
        if usage is not None:
            stack.callback(usage.close)
        if model_ref:
            _apply_model(api, suites, cases, model_ref)
        runner = TrialRunner(api, step_timeout=config.step_timeout_seconds[mode])
        for case in cases:
            trials = []
            for _ in range(args.trials or case.trials or config.trials[mode]):
                began = time.monotonic()
                trace = runner.run(case)
                grades = [grade(item, trace, case, mode=mode, judge=judge) for item in case.graders]
                cost = usage.run_cost_usd(case.org, trace.run_ids) if usage is not None else 0.0
                trials.append(TrialResult(trace, grades, int((time.monotonic() - began) * 1000), cost))
            result = CaseResult(case, trials)
            results.append(result)
            mark = "✓" if result.pass_rate == 1 else "✗"
            print(f"{mark} {case.id} ({sum(t.passed for t in trials)}/{len(trials)})", flush=True)
        if usage is not None:
            models = usage.models([case.org for case in cases])
    baseline_path = args.baseline or (EVALS_DIR / "baselines" / f"live-{model_ref or 'default'}.json" if args.live
                                      else None)
    baseline = (json.loads(baseline_path.read_text(encoding="utf-8"))
                if baseline_path is not None and baseline_path.exists() and not args.update_baseline else None)
    gate_result = gate(mode, results, baseline, config.live_tolerance_points)
    document = results_document(mode=mode, model_ref=model_ref, cases=results, started_at=started, git_sha=_git_sha(),
                                judge=judge.summary() if judge else None, gate_result=gate_result,
                                baseline_path=str(baseline_path) if baseline is not None else None)
    document["models"] = models
    stamp = started.strftime("%Y%m%dT%H%M%SZ")
    suffix = mode + (f"-{model_ref}" if model_ref else "")
    out = args.out or STATE_DIR / "results" / f"{stamp}-{suffix}.json"
    write_json(out, document)
    write_json(STATE_DIR / f"latest-{suffix}.json", document)
    if args.update_baseline and baseline_path is not None:
        write_json(baseline_path, baseline_document(document))
        print(f"Đã ghi baseline: {baseline_path}")
    if args.goal_report:
        write_json(args.goal_report, goal_report([(f"evals::{suffix}::gate", ["C6"], gate_result["passed"])]))
    print("\n".join(summary_lines(document)))
    print(f"Kết quả: {out}")
    return 0 if gate_result["passed"] else 1


def _compare(args: argparse.Namespace) -> int:
    first, second = (json.loads(path.read_text(encoding="utf-8")) for path in (args.first, args.second))
    result = compare(first, second, max_gap=args.max_gap)
    write_json(STATE_DIR / "compare-latest.json", result)
    if args.goal_report:
        write_json(args.goal_report, goal_report([("evals::compare::provider-gap", ["C1"], result["passed"])]))
    runs = " vs ".join(f"{run['model_ref'] or run['mode']} {run['score']:.1f}" for run in result["runs"])
    print(f"{runs}: chênh {result['gap']:g} điểm (tối đa {args.max_gap:g}) — {'đạt' if result['passed'] else 'KHÔNG đạt'}")
    for reason in result["reasons"]:
        print(f"  {reason}")
    return 0 if result["passed"] else 1


def _validate() -> int:
    load_config()
    suites = load_suites()
    for suite in suites:
        langs = sorted({case.lang for case in suite.cases})
        print(f"{suite.suite}: {len(suite.cases)} ca ({', '.join(langs)})")
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] not in COMMANDS and argv[0] not in ("-h", "--help"):
        argv.insert(0, "run")
    args = _parser().parse_args(argv)
    for name in ("out", "baseline", "goal_report", "first", "second"):
        if hasattr(args, name):
            setattr(args, name, _user_path(getattr(args, name)))
    if args.command == "compare":
        return _compare(args)
    if args.command == "validate":
        return _validate()
    return _run(args)


if __name__ == "__main__":
    sys.exit(main())
