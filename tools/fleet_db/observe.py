"""Công cụ quan sát một lần chạy Template green_sm_fleet (vòng đầu: hiểu và tinh chỉnh hành vi agent).

Gửi một yêu cầu qua API platform bằng danh tính dev (`X-Dev-User`, chỉ ở `CAI_ENV` local/test/demo), hoặc kích hoạt
routine của A05, chờ cây run tới khi kết thúc hoặc dừng chờ người (phê duyệt/trả lời), rồi ghi trace dễ đọc vào
`.local/observations/<thời điểm>-<nhãn>/` (gitignored; trace KHÔNG được đưa vào repo):

- `trace.md`: yêu cầu, cây run (agent, trạng thái, thời lượng), giao việc (objective, tóm tắt kết quả con, citation), lời
  gọi tool fleet-db (args, số dòng/byte, truncated, sim_now, thời lượng), lần chạy code trong sandbox (code, output), câu
  trả lời cuối, proposal/approval và effect, budget lượt model của cả cây.
- `trace.json`: dữ liệu thô tương ứng.

Nguồn: API (`/conversations`, `/runs/{id}` theo `child_refs`, `/approvals/{id}`, `/routines/{id}/trigger`); đọc thêm DB
chỉ đọc (`CAI_DATABASE_URL`: assignments, run_tree_budgets, audit tool_call, sandbox_executions) và nhật ký gọi tool của
MCP server fleet-db (`CAI_FLEET_DB_CALL_LOG`, mặc định `.local/observations/fleet_db_calls.jsonl`) để có args và kích
thước kết quả — API không trả các chi tiết này. Khi `CAI_TRACING_ENABLED=true` (Spec 038) server tắt nhật ký này: trace.md
ghi rõ lý do và link trace LangSmith (`CAI_TRACE_URL_TEMPLATE`) để xem args/kết quả tool. Không gọi model; model do worker đang chạy quyết định (thật hoặc scripted).
Nên đóng băng đồng hồ mô phỏng trước (`npm run fleet:clock -- --freeze "…"`) để câu hỏi và dữ liệu cùng một mốc.

Ví dụ:
  npm run fleet:db:observe -- --persona user-fleet-manager --prompt "Tỷ lệ sẵn sàng đầu ca sáng nay ở Hà Đông thấp, vì sao?"
  npm run fleet:db:observe -- --trigger canh-bao-dau-ca-sang
  npm run fleet:db:observe -- --api http://127.0.0.1:8100 --persona user-fleet-manager --prompt-file prompt.txt --label k2
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_API = "http://127.0.0.1:8000"
DEFAULT_AGENT = "gsm-quan-ly-doi-xe"
DEFAULT_ORG = "org-green-sm"
DEFAULT_OUT = REPO_ROOT / ".local" / "observations"
DEFAULT_CALL_LOG = DEFAULT_OUT / "fleet_db_calls.jsonl"
TERMINAL = {"succeeded", "failed", "cancelled"}
WAITING = {"waiting_human"}
REQUEST_TERMINAL = {"succeeded", "failed", "cancelled", "completed"}


class Api:
    def __init__(self, base: str, persona: str, timeout: float = 30.0) -> None:
        self.base = base.rstrip("/")
        self.persona = persona
        self.timeout = timeout

    def call(self, method: str, path: str, body: dict[str, Any] | None = None, *, idempotent: bool = False) -> Any:
        headers = {"X-Dev-User": self.persona, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        if idempotent:
            headers["Idempotency-Key"] = uuid.uuid4().hex
        request = urllib.request.Request(f"{self.base}/api/v1{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310 — URL do người chạy đặt
                raw = response.read()
        except urllib.error.HTTPError as error:
            detail = error.read().decode("utf-8", "replace")[:500]
            raise SystemExit(f"[observe] {method} {path} → HTTP {error.code}: {detail}") from None
        return json.loads(raw) if raw else None


def _now() -> datetime:
    return datetime.now().astimezone()


def start_chat(api: Api, agent: str, prompt: str) -> tuple[str, str]:
    conversation = api.call("POST", "/conversations", {"target_agent_id": agent}, idempotent=True)
    conversation_id = conversation["conversation_id"]
    posted = api.call("POST", f"/conversations/{conversation_id}/messages",
                      {"target_agent_id": agent, "text": prompt}, idempotent=True)
    return conversation_id, posted.get("request_id") or posted.get("request", {}).get("request_id", "")


def trigger_routine(api: Api, org: str, trigger: str) -> tuple[str, str | None, str | None]:
    routine_id = trigger if trigger.startswith("routine_") else f"routine_tpl_{org}__{trigger}"
    receipt = api.call("POST", f"/routines/{routine_id}/trigger", idempotent=True)
    return receipt["conversation_id"], receipt.get("request_id"), receipt.get("run_id")


def find_run(api: Api, conversation_id: str, request_id: str | None, deadline: float) -> str:
    while time.monotonic() < deadline:
        page = api.call("GET", f"/conversations/{conversation_id}/requests")
        items = page.get("items", []) if isinstance(page, dict) else page
        for item in items:
            if (not request_id or item["request_id"] == request_id) and item.get("run_id"):
                return item["run_id"]
            if request_id and item["request_id"] == request_id and item["status"] == "failed":
                raise SystemExit(f"[observe] request {request_id} failed: {item.get('failure_code')}")
        time.sleep(1.0)
    raise SystemExit("[observe] hết thời gian chờ worker nhận request (worker có đang chạy?)")


def run_tree(api: Api, run_id: str) -> list[dict[str, Any]]:
    """Mọi run trong cây (duyệt theo child_refs), cha trước con."""
    seen, order, stack = set(), [], [run_id]
    while stack:
        current = stack.pop(0)
        if current in seen:
            continue
        seen.add(current)
        view = api.call("GET", f"/runs/{current}")
        order.append(view)
        stack += list(view.get("child_refs") or [])
    return order


def settled(tree: list[dict[str, Any]]) -> bool:
    root = tree[0]
    if root["status"] in TERMINAL:
        return True
    return root["status"] in WAITING and not any(run["status"] in {"queued", "running"} for run in tree)


def wait_tree(api: Api, run_id: str, deadline: float, poll: float) -> list[dict[str, Any]]:
    tree = run_tree(api, run_id)
    while not settled(tree) and time.monotonic() < deadline:
        time.sleep(poll)
        tree = run_tree(api, run_id)
    return tree


def db_details(run_ids: list[str], root_id: str, since: datetime) -> dict[str, Any]:
    """Chi tiết chỉ có trong DB (đọc, không ghi). Thiếu CAI_DATABASE_URL hoặc lỗi → trả ghi chú. Đọc nhiều org nên dùng vai
    trò quản trị (`CAI_ADMIN_DATABASE_URL`) khi có: vai trò app chỉ thấy dữ liệu dưới phạm vi tenant (Spec 110)."""
    url = (os.environ.get("CAI_ADMIN_DATABASE_URL", "") or os.environ.get("CAI_DATABASE_URL", "")).strip()
    if not url:
        return {"note": "không có CAI_DATABASE_URL: bỏ qua chi tiết DB"}
    try:
        from sqlalchemy import create_engine, text
    except ImportError:
        return {"note": "không có sqlalchemy: bỏ qua chi tiết DB"}
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    engine = create_engine(url)
    try:
        with engine.connect() as conn:
            runs = [dict(row) for row in conn.execute(text(
                "select run_id, parent_run_id, agent_id, status, wait_reason, objective, failure, output, created_at, "
                "updated_at from runs where run_id = any(:ids)"), {"ids": run_ids}).mappings()]
            assignments = [dict(row) for row in conn.execute(text(
                "select assignment_id, parent_run_id, child_run_id, delegation_key, target_agent_id, objective, status, "
                "result, created_at, updated_at from assignments where parent_run_id = any(:ids) order by created_seq"),
                {"ids": run_ids}).mappings()]
            budget = conn.execute(text("select model_steps from run_tree_budgets where root_run_id = :root"),
                                  {"root": root_id}).scalar()
            audits = [dict(row) for row in conn.execute(text(
                "select run_id, agent_id, resource_id, reason_code, decision, duration_ms, call_id, created_at "
                "from audit_events where event = 'tool_call' and run_id = any(:ids) order by created_seq"),
                {"ids": run_ids}).mappings()]
            proposals = [dict(row) for row in conn.execute(text(
                "select proposal_id, revision, run_id, action, recipient_ref, approver_ref, status, payload, created_at "
                "from proposals where run_id = any(:ids) order by created_seq"), {"ids": run_ids}).mappings()]
            sandbox = [dict(row) for row in conn.execute(text(
                "select run_id, agent_id, call_id, status, code, outputs, files, duration_ms "
                "from sandbox_executions where run_id = any(:ids) order by created_seq"), {"ids": run_ids}).mappings()]
    except Exception as error:  # noqa: BLE001 — công cụ quan sát: lỗi DB chỉ ghi chú
        return {"note": f"lỗi đọc DB: {type(error).__name__}: {str(error)[:200]}"}
    finally:
        engine.dispose()
    return {"runs": runs, "assignments": assignments, "tree_model_steps": budget, "tool_audit": audits,
            "proposals": proposals, "sandbox": sandbox}


def tracing_on() -> bool:
    """`CAI_TRACING_ENABLED=true` (Spec 038): MCP server fleet-db tắt nhật ký gọi tool, chi tiết nằm ở LangSmith."""
    return os.environ.get("CAI_TRACING_ENABLED", "").strip().lower() in {"true", "1"}


CALL_LOG_OFF_FOR_TRACING = ("Nhật ký gọi tool của MCP server fleet-db đang TẮT vì CAI_TRACING_ENABLED=true (Spec 038): "
                            "args và kết quả tool xem trong trace LangSmith của run.")


def langsmith_link(run_id: str | None) -> str | None:
    """Link trace của run gốc theo `CAI_TRACE_URL_TEMPLATE` (None khi chưa cấu hình hoặc template sai)."""
    if not run_id:
        return None
    backend = str(REPO_ROOT / "backend")
    if backend not in sys.path:
        sys.path.insert(0, backend)
    try:
        from observability.ids import trace_id_for
        from runtime_config import trace_url
        return trace_url(trace_id_for(run_id))
    except Exception:  # noqa: BLE001 — công cụ quan sát: thiếu link chỉ bỏ qua
        return None


def fleet_calls(since: datetime, until: datetime) -> list[dict[str, Any]]:
    if tracing_on():
        return []  # nhật ký đã tắt; không đọc bản cũ còn sót trong file
    raw = os.environ.get("CAI_FLEET_DB_CALL_LOG", "").strip()
    path = Path(raw) if raw and raw.lower() not in {"off", "0", "false", "none"} else DEFAULT_CALL_LOG
    path = path if path.is_absolute() else REPO_ROOT / path
    if not path.is_file():
        return []
    calls = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            record = json.loads(line)
            stamp = datetime.fromisoformat(record["ts"])
        except (ValueError, KeyError):
            continue
        if since <= stamp <= until:
            calls.append(record)
    return calls


def _short(value: Any, limit: int = 400) -> str:
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= limit else text[:limit] + "…"


def _seconds(start: Any, end: Any) -> str:
    try:
        return f"{(end - start).total_seconds():.1f}s"
    except TypeError:
        return "?"


def render(data: dict[str, Any]) -> str:
    lines = [f"# Quan sát {data['label']}", "", f"- Bắt đầu: {data['started_at']} · kết thúc: {data['finished_at']} "
             f"· thời lượng {data['elapsed_seconds']:.1f}s",
             f"- Persona: `{data['persona']}` · agent đích: `{data['agent']}` · API: {data['api']}",
             f"- Root run: `{data['root_run_id']}` · trạng thái: **{data['tree'][0]['status']}**"
             + (f" (chờ {data['tree'][0].get('wait_reason')})" if data['tree'][0].get('wait_reason') else ""), ""]
    if data.get("prompt"):
        lines += ["## Yêu cầu", "", "> " + data["prompt"].replace("\n", "\n> "), ""]
    db = data.get("db", {})
    runs = {row["run_id"]: row for row in db.get("runs", [])}
    lines += ["## Cây run", "", "| Run | Agent | Cha | Trạng thái | Thời lượng | Lỗi |", "| --- | --- | --- | --- | --- | --- |"]
    for view in data["tree"]:
        row = runs.get(view["run_id"], {})
        failure = row.get("failure") or {}
        lines.append(f"| `{view['run_id'][-12:]}` | {view['agent_ref']} | `{(row.get('parent_run_id') or '-')[-12:]}` | "
                     f"{view['status']}{'/' + view['wait_reason'] if view.get('wait_reason') else ''} | "
                     f"{_seconds(row.get('created_at'), row.get('updated_at'))} | "
                     f"{failure.get('code', '') if isinstance(failure, dict) else ''} |")
    lines += ["", f"Budget lượt model cả cây (run_tree_budgets.model_steps): **{db.get('tree_model_steps', '?')}**", ""]
    if db.get("assignments"):
        lines += ["## Giao việc", ""]
        for item in db["assignments"]:
            result = item.get("result") or {}
            lines += [f"### {item['delegation_key']} → {item['target_agent_id']} ({item['status']})",
                      f"- Objective: {_short(item['objective'], 800)}",
                      f"- Tóm tắt kết quả: {_short(result.get('summary'), 1200)}",
                      f"- Citation: {', '.join(result.get('citations') or []) or '—'}"]
            for tool in result.get("tool_results") or []:
                sizes = [len(e.get("excerpt") or "") for e in tool.get("evidence") or []]
                lines.append(f"- Tool {tool.get('tool_id')} [{tool.get('status')}] call {tool.get('call_id')} · evidence "
                             f"{sizes} ký tự · truncated={tool.get('truncated')}"
                             + (f" · lỗi {tool['error']}" if tool.get("error") else ""))
            if result.get("failure"):
                lines.append(f"- Failure: {_short(result['failure'])}")
            for tool in result.get("tool_results") or []:
                for evidence in tool.get("evidence") or []:
                    lines += ["", f"<details><summary>Payload {tool.get('tool_id')} ({len(evidence.get('excerpt') or '')} "
                              "ký tự)</summary>", "", "```json", evidence.get("excerpt") or "", "```", "", "</details>"]
            lines.append("")
    if data.get("tracing"):
        link = data["tracing"].get("trace_url")
        lines += ["## Lời gọi tool fleet-db", "", data["tracing"]["note"],
                  "", f"Trace: {link}" if link else "Trace: chưa cấu hình CAI_TRACE_URL_TEMPLATE.", ""]
    if data.get("fleet_calls"):
        lines += ["## Lời gọi tool fleet-db (nhật ký MCP server)", "",
                  "| Thời điểm | Tool | Args | Status | Dòng | Ký tự | truncated | sim_now | ms |",
                  "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
        for call in data["fleet_calls"]:
            status = call.get("status") if call.get("status") == "ok" else f"{call.get('status')} {call.get('error', '')}"
            lines.append(f"| {call['ts'][11:23]} | {call['tool']} | `{_short(call.get('args'), 300)}` | {status} | "
                         f"{call.get('rows')} | {call.get('chars')} | {call.get('truncated')} | {call.get('sim_now')} | "
                         f"{call.get('duration_ms')} |")
        lines.append("")
    if db.get("sandbox"):
        lines += ["## Lần chạy code trong sandbox", ""]
        for row in db["sandbox"]:
            files = ", ".join(item.get("name", "") for item in row.get("files") or []) or "—"
            lines += [f"### {row['agent_id']} · `{row['call_id']}` · {row['status']} · file: {files}", "", "```python",
                      row.get("code") or "", "```", "", "<details><summary>Output</summary>", "", "```",
                      _short(row.get("outputs"), 3000), "```", "", "</details>", ""]
    if db.get("tool_audit"):
        lines += ["## Audit tool_call của platform", "", "| Run | Agent | Tool | Kết quả | ms |", "| --- | --- | --- | --- | --- |"]
        for row in db["tool_audit"]:
            lines.append(f"| `{row['run_id'][-12:]}` | {row['agent_id']} | {row['resource_id']} | {row['reason_code']} | "
                         f"{row['duration_ms']} |")
        lines.append("")
    if db.get("proposals"):
        lines += ["## Proposal / phê duyệt", ""]
        for row in db["proposals"]:
            lines += [f"- `{row['proposal_id']}` r{row['revision']} · {row['action']} → {row['recipient_ref']} · "
                      f"người duyệt {row['approver_ref']} · {row['status']}",
                      f"  - Payload: {_short(row.get('payload'), 1500)}"]
        lines.append("")
    if data.get("approvals"):
        lines += ["## Approval (API)", ""]
        for view in data["approvals"]:
            lines.append(f"- `{view.get('proposal_id')}` {view.get('kind')} · {view.get('status')} · effect "
                         f"{_short(view.get('effect_ref'), 200)}")
        lines.append("")
    lines += ["## Tin nhắn trong hội thoại", ""]
    for message in data.get("messages", []):
        refs = [ref.get("source_id") for ref in message.get("source_refs") or []]
        lines += [f"**{message.get('author_ref')}** ({message.get('created_at')}):", "",
                  (message.get("text") or "").strip(), "", f"_Nguồn: {', '.join(refs) or '—'}_", ""]
    if db.get("note"):
        lines += [f"_Ghi chú DB: {db['note']}_", ""]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Quan sát một lần chạy Template green_sm_fleet qua API platform")
    parser.add_argument("--api", default=os.environ.get("CAI_OBSERVE_API", DEFAULT_API))
    parser.add_argument("--persona", default="user-fleet-manager", help="principal dev (X-Dev-User)")
    parser.add_argument("--agent", default=DEFAULT_AGENT, help="agent đích khi gửi --prompt")
    parser.add_argument("--org", default=DEFAULT_ORG)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--prompt", help="nội dung yêu cầu gửi agent")
    source.add_argument("--prompt-file", help="file chứa nội dung yêu cầu")
    source.add_argument("--trigger", help="trigger_id của routine (ví dụ canh-bao-dau-ca-sang) hoặc routine_id")
    parser.add_argument("--label", default="", help="nhãn thư mục trace")
    parser.add_argument("--timeout", type=float, default=900.0, help="giây chờ cây run dừng")
    parser.add_argument("--poll", type=float, default=3.0)
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    args = parser.parse_args(argv)
    api = Api(args.api, args.persona)
    started = _now()
    deadline = time.monotonic() + args.timeout
    prompt = Path(args.prompt_file).read_text(encoding="utf-8") if args.prompt_file else args.prompt
    if args.trigger:
        conversation_id, request_id, run_id = trigger_routine(api, args.org, args.trigger)
        agent = "(routine)"
    else:
        conversation_id, request_id = start_chat(api, args.agent, prompt)
        run_id, agent = None, args.agent
    print(f"[observe] conversation {conversation_id}, request {request_id}; chờ worker…", file=sys.stderr)
    if tracing_on():
        print(f"[observe] {CALL_LOG_OFF_FOR_TRACING}", file=sys.stderr)
    run_id = run_id or find_run(api, conversation_id, request_id, deadline)
    tree = wait_tree(api, run_id, deadline, args.poll)
    finished = _now()
    run_ids = [view["run_id"] for view in tree]
    messages = api.call("GET", f"/conversations/{conversation_id}/messages")
    messages = messages.get("items", []) if isinstance(messages, dict) else messages
    approvals = []
    for view in tree:
        if view.get("proposal_id"):
            approvals.append(api.call("GET", f"/approvals/{view['proposal_id']}"))
    data = {
        "label": args.label or (args.trigger or "chat"), "api": args.api, "persona": args.persona,
        "agent": agent if not args.trigger else tree[0]["agent_ref"], "prompt": prompt,
        "conversation_id": conversation_id, "request_id": request_id, "root_run_id": run_id,
        "started_at": started.isoformat(timespec="seconds"), "finished_at": finished.isoformat(timespec="seconds"),
        "elapsed_seconds": (finished - started).total_seconds(), "tree": tree, "messages": messages,
        "approvals": approvals, "db": db_details(run_ids, run_id, started),
        "fleet_calls": fleet_calls(started, finished),
    }
    if tracing_on():
        data["tracing"] = {"note": CALL_LOG_OFF_FOR_TRACING, "trace_url": langsmith_link(run_id)}
    slug = re.sub(r"[^a-z0-9-]+", "-", data["label"].lower()).strip("-") or "run"
    out = Path(args.out)
    out = (out if out.is_absolute() else REPO_ROOT / out) / f"{started:%Y%m%d-%H%M%S}-{slug}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "trace.json").write_text(json.dumps(data, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    (out / "trace.md").write_text(render(data), encoding="utf-8")
    print(f"[observe] root run {tree[0]['status']}"
          + (f" (chờ {tree[0].get('wait_reason')})" if tree[0].get("wait_reason") else "")
          + f"; {len(tree)} run; trace: {out}", file=sys.stderr)
    return 0 if tree[0]["status"] in TERMINAL | WAITING else 1


if __name__ == "__main__":
    raise SystemExit(main())
