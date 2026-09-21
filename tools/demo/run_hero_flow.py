"""Chạy thử hero flow GSM qua HTTP (rehearse trước buổi demo tuần 1).

Script này **không** thay buổi demo trên Web UI: nó đi đúng các route mà UI gọi để xác nhận
API + worker + policy + PostgreSQL còn chạy, và in ra ID để đối chiếu khi demo live.

Chạy (cần PostgreSQL, API và worker đang chạy, đã `npm run seed:demo`):

    npm run demo:rehearse                      # chạy flow qua HTTP
    npm run demo:rehearse -- --choice reject
    npm run demo:rehearse -- --trace           # chạy xong in luôn chuỗi message
    npm run demo:rehearse -- --trace-run run_abc123   # chỉ in lại chuỗi của run cũ

Phần gọi API chỉ dùng stdlib. Phần `--trace` đọc thẳng PostgreSQL vì **API không trả objective và
kết quả của child run**: `RunView` chỉ có status/agent_ref/child_refs, nên nội dung coordinator gửi
specialist và kết quả specialist trả về chỉ xem được trong bảng `assignments`.

Danh tính đi qua header `X-Dev-User` nên script chỉ chạy được khi `CAI_DEV_IDENTITY=1` và
`CAI_ENV=local|test` (SSO còn chờ T05).

Giới hạn cần nhớ khi đọc output: số liệu và tài liệu đến từ `configs/fixtures/`
(`provider="fixture"`, `synthetic=true`), **không phải SharePoint/RAG thật**, nên một lần chạy xanh
ở đây không chứng minh acceptance A03 của [Spec 002](../../docs/specs/002-gsm-week1.md).
"""

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path
from typing import Any

# Console Windows mặc định cp1252, không in được tiếng Việt.
for _stream in (sys.stdout, sys.stderr):
    _reconfigure = getattr(_stream, "reconfigure", None)
    if _reconfigure is not None:
        _reconfigure(encoding="utf-8")

DEFAULT_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_TEXT = "Điều tương tự có xảy ra với GSM không?"
TERMINAL_RUN_STATES = {"succeeded", "failed", "cancelled"}


class DemoError(RuntimeError):
    """Lỗi đủ để dừng rehearse; message phải nói được người chạy cần sửa gì."""


def call(
    base_url: str,
    method: str,
    path: str,
    *,
    user: str,
    body: dict[str, Any] | None = None,
    query: dict[str, Any] | None = None,
) -> tuple[int, Any]:
    """Gọi API, trả (status, payload). Không raise theo status: caller tự quyết định."""
    url = f"{base_url}/api/v1{path}"
    if query:
        url = f"{url}?{urllib.parse.urlencode(query)}"
    headers = {"Accept": "application/json", "X-Dev-User": user}
    data = None
    if method != "GET":
        # Mọi mutation bắt buộc có Idempotency-Key (Spec 004 §1).
        headers["Idempotency-Key"] = str(uuid.uuid4())
        headers["Content-Type"] = "application/json"
        data = json.dumps(body or {}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(request) as response:
            raw = response.read().decode("utf-8")
            return response.status, json.loads(raw) if raw else None
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8")
        try:
            return exc.code, json.loads(raw) if raw else None
        except json.JSONDecodeError:
            return exc.code, {"message": raw}
    except urllib.error.URLError as exc:
        raise DemoError(f"Không gọi được {url}: {exc.reason}. API đã chạy chưa (npm run dev:api)?") from exc


def expect(status: int, expected: int, what: str, payload: Any) -> Any:
    if status != expected:
        raise DemoError(f"{what}: mong đợi HTTP {expected}, nhận {status} — {json.dumps(payload, ensure_ascii=False)}")
    return payload


def poll(what: str, timeout: float, interval: float, probe) -> Any:
    """Gọi `probe()` tới khi nó trả giá trị khác None; hết hạn thì báo rõ đang chờ cái gì."""
    deadline = time.monotonic() + timeout
    last: Any = None
    while time.monotonic() < deadline:
        result, last = probe()
        if result is not None:
            return result
        time.sleep(interval)
    raise DemoError(
        f"Quá {timeout:.0f}s vẫn chưa {what}. Trạng thái cuối: {json.dumps(last, ensure_ascii=False)}. "
        "Kiểm tra worker (npm run dev:worker) và OPENAI_API_KEY trong .env."
    )


def step(index: int, text: str) -> None:
    print(f"\n[{index}] {text}", flush=True)


def _wait_for_run_id(base: str, args, conversation_id: str, request_id: str) -> str:
    """Request vào queue trước, run sinh sau: đợi tới khi request có run_id."""

    def probe():
        _, page = call(base, "GET", f"/conversations/{conversation_id}/requests", user=args.requester)
        row = next(
            (item for item in (page or {}).get("items", []) if item["request_id"] == request_id), None
        )
        return (row or {}).get("run_id"), row

    return poll("có run_id cho request", args.timeout, args.interval, probe)


def _get_run(base: str, args, run_id: str) -> dict[str, Any]:
    status, view = call(base, "GET", f"/runs/{run_id}", user=args.requester)
    return expect(status, 200, f"GET /runs/{run_id}", view)


def _find_approval_run(base: str, args, run_id: str, depth: int = 0) -> dict[str, Any] | None:
    """Đi xuống cây run tìm run đang chờ approval.

    Flow routine có hai tầng (headline → coordinator) nên proposal nằm ở run con,
    không nằm ở run gốc; quy ước `<run_id>:proposal` của flow trực tiếp không đủ.
    """
    if depth > 4:  # chặn vòng lặp nếu dữ liệu lỗi; cây thật chỉ sâu 2 tầng
        return None
    run = _get_run(base, args, run_id)
    if run["status"] == "waiting_human" and run.get("wait_reason") == "approval":
        return run
    for child_id in run.get("child_refs", []):
        found = _find_approval_run(base, args, child_id, depth + 1)
        if found is not None:
            return found
    return None


def _start_via_routine(base: str, args) -> tuple[str, str]:
    """Tạo routine, chạy thử, rồi hỏi tiếp trong cùng conversation. Trả (conversation_id, run_id)."""
    step(1, "Tạo routine cho agent theo dõi tin tức")
    status, payload = call(
        base,
        "POST",
        "/routines",
        user=args.requester,
        body={
            "agent_id": args.routine_agent,
            "task_content": args.routine_task,
            "schedule": args.schedule,
            "timezone": args.timezone,
            "enabled": True,
        },
    )
    routine = expect(status, 201, "POST /routines", payload)
    print(f"    routine_id = {routine['routine_id']} · {routine['schedule']} {routine['timezone']}")
    print(f"    next_scheduled_at = {routine.get('next_scheduled_at')}")

    step(2, "Chạy thử routine (rehearsal 'manual', KHÔNG giả là lịch đến hạn)")
    status, payload = call(
        base, "POST", f"/routines/{routine['routine_id']}/trigger", user=args.requester
    )
    receipt = expect(status, 202, "POST /routines/{id}/trigger", payload)
    conversation_id = receipt.get("conversation_id") or routine.get("conversation_id")
    if not conversation_id:
        raise DemoError(f"Trigger không trả conversation_id: {json.dumps(receipt, ensure_ascii=False)}")
    print(f"    trigger_id = {receipt['trigger_id']} · conversation_id = {conversation_id}")

    step(3, "Chờ run alert chạy xong và ghi thông báo")
    alert_run_id = _wait_for_run_id(base, args, conversation_id, receipt["request_id"])

    def probe_alert():
        view = _get_run(base, args, alert_run_id)
        return (view, view) if view["status"] in TERMINAL_RUN_STATES else (None, view)

    alert = poll("run alert kết thúc", args.timeout, args.interval, probe_alert)
    if alert["status"] != "succeeded":
        raise DemoError(f"Run alert {alert['status']}: {json.dumps(alert, ensure_ascii=False)}")
    print(f"    alert run = {alert_run_id} · status = {alert['status']}")
    _, notifications = call(base, "GET", "/notifications", user=args.requester)
    kinds = [item["kind"] for item in (notifications or {}).get("items", [])]
    print(f"    notification của vận hành: {kinds}")

    step(4, "Hỏi tiếp trong ĐÚNG conversation đó (follow-up)")
    status, payload = call(
        base,
        "POST",
        f"/conversations/{conversation_id}/messages",
        user=args.requester,
        body={"text": args.text, "target_agent_id": args.routine_agent},
    )
    accepted = expect(status, 202, "POST /messages", payload)
    print(f"    request_id = {accepted['request_id']} · status = {accepted['status']}")
    return conversation_id, _wait_for_run_id(base, args, conversation_id, accepted["request_id"])


def _approve(base: str, args, proposal_id: str, revision: int) -> None:
    step(9, "Chờ worker resume và commit effect")

    def probe_handoff():
        code, view = call(
            base,
            "GET",
            f"/approvals/{proposal_id}/handoff",
            user=args.requester,
            query={"revision": revision},
        )
        if code == 200 and view and view["status"] in {"succeeded", "failed"}:
            return view, view
        return None, {"http": code, "body": view}

    handoff = poll("handoff có trạng thái cuối", args.timeout, args.interval, probe_handoff)
    if handoff["status"] != "succeeded":
        raise DemoError(f"Handoff {handoff['status']}: {handoff.get('reason')}")
    task_ref = handoff["task_ref"]
    print(f"    handoff = succeeded · task_ref = {task_ref}")

    step(10, "Nhân lực đọc task và notification")
    status, task = call(base, "GET", f"/tasks/{task_ref}", user=args.recipient)
    task = expect(status, 200, f"GET /tasks/{task_ref} (nhân lực)", task)
    print(f"    task.status = {task['status']} · assignee = {task['assignee_ref']} (demo dừng khi task còn open)")
    status, notifications = call(base, "GET", "/notifications", user=args.recipient)
    notifications = expect(status, 200, "GET /notifications", notifications)
    targets = [item["target_ref"] for item in notifications["items"]]
    print(f"    notification.target_ref = {targets}")
    if task_ref not in targets:
        raise DemoError("Notification của nhân lực không trỏ tới task vừa tạo")
    status, _ = call(base, "GET", f"/tasks/{task_ref}", user=args.requester)
    print(f"    vận hành đọc task nhân lực: HTTP {status} (mong đợi 403)")


def _reject(base: str, args, proposal_id: str, revision: int, run_id: str) -> None:
    step(9, "Chờ run kết thúc; không được tạo task/notification")

    def probe_terminal():
        _, view = call(base, "GET", f"/runs/{run_id}", user=args.requester)
        if view and view["status"] in TERMINAL_RUN_STATES:
            return view, view
        return None, view

    run = poll("run kết thúc sau reject", args.timeout, args.interval, probe_terminal)
    print(f"    run.status = {run['status']}")
    code, _ = call(
        base, "GET", f"/approvals/{proposal_id}/handoff", user=args.requester, query={"revision": revision}
    )
    print(f"    GET handoff: HTTP {code} (mong đợi 404 — không có effect nào được tạo)")
    _, notifications = call(base, "GET", "/notifications", user=args.recipient)
    count = len((notifications or {}).get("items", []))
    print(f"    notification của nhân lực: {count} (không được tăng vì lần chạy này bị từ chối)")


def _revise(base: str, args, proposal_id: str, revision: int) -> None:
    step(9, "Chờ coordinator sửa và xin duyệt lại (revision mới)")

    def probe_revision():
        _, view = call(base, "GET", f"/approvals/{proposal_id}", user=args.requester)
        if view and view.get("revision", 0) > revision:
            return view, view
        return None, view

    revised = poll("có revision mới", args.timeout, args.interval, probe_revision)
    print(f"    revision mới = r{revised['revision']} · status = {revised['status']}")
    print(f"    content_digest = {revised['content_digest'][:16]}… (approval cũ không áp dụng cho nội dung mới)")


# --- Trace: chuỗi message đọc thẳng từ PostgreSQL ---

REPO_ROOT = Path(__file__).resolve().parents[2]


def _persistence():
    """Import module backend; chỉ gọi khi trace để chế độ HTTP giữ nguyên stdlib-only."""
    sys.path.insert(0, str(REPO_ROOT / "backend"))
    try:
        from persistence import schema
        from persistence.db import create_engine_from_env
    except ImportError as exc:
        raise DemoError(
            "Không import được module backend. Chạy qua: uv run --env-file ../.env --directory backend "
            "python ../tools/demo/run_hero_flow.py --trace"
        ) from exc
    try:
        return create_engine_from_env(), schema
    except Exception as exc:
        raise DemoError(f"Không kết nối được database ({exc}). Thiếu CAI_DATABASE_URL trong .env?") from exc


def _clip(text: str | None, full: bool, limit: int = 240) -> str:
    if text is None:
        return "(trống)"
    if full or len(text) <= limit:
        return text
    return f"{text[:limit]}…"


def _print_child_result(result: dict[str, Any], *, parent_agent: str, target_agent: str, full: bool) -> None:
    print(f"    [{target_agent} → {parent_agent}] ChildResult · status = {result.get('status')}")
    print(f"        summary: {_clip(result.get('summary'), full)}")
    for metrics in result.get("metrics_results", []):
        window = metrics["window"]
        print(
            f"        MetricsResult: status={metrics['status']} · metric={metrics['metric_id']} · "
            f"value={metrics.get('value')} {metrics['unit']}"
        )
        print(
            f"            window={window['start']}→{window['end']} · regions={metrics['region_ids']} · "
            f"baseline={metrics.get('baseline_value')} · delta={metrics.get('delta')}"
        )
        print(f"            formula_ref={metrics['formula_ref']} · row_refs={metrics.get('row_refs')}")
        for source in metrics.get("source_refs", []):
            print(
                f"            source={source['source_id']} v{source['source_version']} · "
                f"provider={source['provider']} · synthetic={source['synthetic']}"
            )
        for limitation in metrics.get("limitations", []):
            print(f"            limitation: {limitation}")
    for knowledge in result.get("knowledge_results", []):
        print(
            f"        KnowledgeResult: status={knowledge['status']} · query_id={knowledge.get('query_id')} · "
            f"index={knowledge.get('index_generation')}"
        )
        for evidence in knowledge.get("evidence", []):
            source = evidence["source_ref"]
            print(
                f"            evidence={evidence['evidence_id']} · locator={evidence['passage_locator']} · "
                f"source={source['source_id']} v{source['source_version']} (synthetic={source['synthetic']})"
            )
            print(f"            excerpt: {_clip(evidence['excerpt'], full)}")
        for limitation in knowledge.get("limitations", []):
            print(f"            limitation: {limitation}")
    if result.get("failure"):
        print(f"        failure: {result['failure']}")
    if result.get("support_request"):
        print(f"        support_request (specialist nhờ coordinator điều phối tiếp): {result['support_request']}")


def _print_proposal(payload: dict[str, Any], full: bool) -> None:
    print(f"    title: {_clip(payload.get('title'), full)}")
    print(f"    summary: {_clip(payload.get('summary'), full)}")
    for observation in payload.get("observations", []):
        print(f"    observation: {_clip(observation['statement'], full)}")
        print(f"                 source_refs={observation.get('source_refs')} · metric={observation.get('metric_id')}")
    for hypothesis in payload.get("hypotheses", []):
        print(f"    hypothesis:  {_clip(hypothesis['statement'], full)}")
        print(f"                 basis: {_clip(hypothesis['basis'], full)}")
        print(f"                 cần xác minh: {_clip(hypothesis['needs_verification'], full)}")
    for limitation in payload.get("limitations", []):
        print(f"    limitation:  {limitation}")
    print(f"    requested_followup: {_clip(payload.get('requested_followup'), full)}")
    print(f"    source_refs={payload.get('source_refs')} · assignee_user_id={payload.get('assignee_user_id')}")


def trace_run(run_id: str, *, full: bool = False) -> None:
    """In toàn bộ chuỗi message của một run: human → coordinator → specialist → human → effect."""
    from sqlalchemy import select

    engine, schema = _persistence()
    with engine.connect() as conn:
        run = conn.execute(select(schema.runs).where(schema.runs.c.run_id == run_id)).first()
        if run is None:
            raise DemoError(f"Không có run {run_id} trong database")

        print(f"\n=== TRACE {run_id} ===")
        if run.conversation_id:
            rows = conn.execute(
                select(schema.messages)
                .where(schema.messages.c.conversation_id == run.conversation_id)
                .order_by(schema.messages.c.sequence)
            ).all()
            for message in rows:
                print(
                    f"\n[message] {message.message_id} · seq {message.sequence} · "
                    f"author={message.author_ref} · run={message.run_id}"
                )
                print(f"    text: {_clip(message.text, full)}")

        print(f"\n[run] {run.run_id} · agent={run.agent_id} · status={run.status} · scope={run.execution_scope_ref}")
        print(f"    objective (nguyên văn harness nhận): {_clip(run.objective, full)}")
        if run.wait_reason:
            print(f"    đang chờ: wait_reason={run.wait_reason} · wait_id={run.wait_id} r{run.wait_revision}")

        # Flow routine có hai tầng (headline → coordinator → specialist): phải đi hết cây run,
        # nếu không thì assignment và proposal của tầng dưới không hiện ra.
        tree_ids = [run_id]
        agent_of = {run.run_id: run.agent_id}
        frontier = [run_id]
        for _ in range(4):
            if not frontier:
                break
            children = conn.execute(
                select(schema.runs).where(schema.runs.c.parent_run_id.in_(frontier))
            ).all()
            frontier = []
            for child in children:
                if child.run_id in agent_of:
                    continue
                tree_ids.append(child.run_id)
                agent_of[child.run_id] = child.agent_id
                frontier.append(child.run_id)

        assignments = conn.execute(
            select(schema.assignments)
            .where(schema.assignments.c.parent_run_id.in_(tree_ids))
            .order_by(schema.assignments.c.created_at)
        ).all()
        if not assignments:
            print("\n    (Coordinator chưa giao việc cho specialist nào.)")
        for item in assignments:
            parent_agent = agent_of.get(item.parent_run_id, item.parent_run_id)
            print(
                f"\n[{parent_agent} → {item.target_agent_id}] assignment {item.assignment_id} · "
                f"delegation_key={item.delegation_key} · status={item.status}"
            )
            print(f"    objective: {_clip(item.objective, full)}")
            print(f"    input_refs={item.input_refs} · allowed_scope_ref={item.allowed_scope_ref}")
            child = conn.execute(select(schema.runs).where(schema.runs.c.run_id == item.child_run_id)).first()
            if child is not None:
                print(f"    [child run] {child.run_id} · status={child.status} · scope={child.execution_scope_ref}")
            if item.result is None:
                print("    (chưa có kết quả trả về)")
                continue
            _print_child_result(item.result, parent_agent=parent_agent, target_agent=item.target_agent_id, full=full)

        proposals = conn.execute(
            select(schema.proposals)
            .where(schema.proposals.c.run_id.in_(tree_ids))
            .order_by(schema.proposals.c.revision)
        ).all()
        for proposal in proposals:
            print(
                f"\n[{agent_of.get(proposal.run_id, proposal.run_id)} → human] "
                f"proposal {proposal.proposal_id} r{proposal.revision} · "
                f"action={proposal.action} · status={proposal.status}"
            )
            print(
                f"    approver={proposal.approver_ref} · recipient={proposal.recipient_ref} · "
                f"digest={proposal.content_digest[:16]}… · expires_at={proposal.expires_at}"
            )
            _print_proposal(proposal.payload, full)
            decisions = conn.execute(
                select(schema.decisions).where(
                    schema.decisions.c.proposal_id == proposal.proposal_id,
                    schema.decisions.c.revision == proposal.revision,
                )
            ).all()
            for decision in decisions:
                print(
                    f"\n[human → {agent_of.get(proposal.run_id, '?')}] decision {decision.choice} · "
                    f"bởi {decision.actor_id} · lúc {decision.created_at}"
                )
                if decision.comment:
                    print(f"    comment: {_clip(decision.comment, full)}")
            receipt = conn.execute(
                select(schema.receipts).where(
                    schema.receipts.c.proposal_id == proposal.proposal_id,
                    schema.receipts.c.proposal_revision == proposal.revision,
                )
            ).first()
            if receipt is None:
                print("\n    (Chưa có effect nào được commit cho revision này.)")
                continue
            task = conn.execute(select(schema.tasks).where(schema.tasks.c.task_id == receipt.task_id)).first()
            notification = conn.execute(
                select(schema.notifications).where(
                    schema.notifications.c.notification_id == receipt.notification_id
                )
            ).first()
            if task is not None:
                print(f"\n[effect] task {task.task_id} · status={task.status} · assignee={task.assignee_ref}")
                print(f"    objective (= payload.title): {_clip(task.objective, full)}")
                print(f"    requester={task.requester_id} · source_task_id={task.source_task_id}")
                if full:
                    print(f"    result_payload: {json.dumps(task.result_payload, ensure_ascii=False, indent=2)}")
            if notification is not None:
                print(
                    f"\n[effect] notification {notification.notification_id} · kind={notification.kind} · "
                    f"recipient={notification.recipient_id} · seq={notification.sequence}"
                )
                print(f"    summary (= payload.title): {_clip(notification.summary, full)}")
                print(f"    target_ref={notification.target_ref} · read_at={notification.read_at}")

        if run.output:
            print(f"\n[run output] {json.dumps(run.output, ensure_ascii=False)}")
        if run.failure:
            print(f"\n[run failure] {json.dumps(run.failure, ensure_ascii=False)}")
    engine.dispose()


def main() -> int:
    parser = argparse.ArgumentParser(description="Rehearse hero flow GSM qua HTTP.")
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL)
    parser.add_argument("--requester", default="user-van-hanh", help="Người hỏi và người duyệt.")
    parser.add_argument("--recipient", default="user-nhan-luc", help="Người nhận task/notification.")
    parser.add_argument("--agent", default="agent-coordinator", help="Agent đích của mode direct.")
    parser.add_argument("--text", default=DEFAULT_TEXT)
    parser.add_argument(
        "--mode",
        default="direct",
        choices=("direct", "routine"),
        help="direct: nhắn thẳng coordinator (bước 3 trở đi của Spec 002). "
        "routine: tạo routine → chạy thử → alert → hỏi tiếp, tức từ bước 1.",
    )
    parser.add_argument("--routine-agent", default="agent-headline", help="Agent của routine.")
    parser.add_argument(
        "--routine-task", default="Theo dõi headline và báo bất thường.", help="task_content của routine."
    )
    parser.add_argument("--schedule", default="09:00")
    parser.add_argument("--timezone", default="Asia/Ho_Chi_Minh")
    parser.add_argument("--choice", default="approve", choices=("approve", "reject", "revise"))
    parser.add_argument("--comment", default=None, help="Bắt buộc khi --choice revise.")
    parser.add_argument("--timeout", type=float, default=300.0, help="Hạn chờ mỗi lần poll (giây).")
    parser.add_argument("--interval", type=float, default=2.0)
    parser.add_argument(
        "--trace",
        action="store_true",
        help="Chạy xong thì đọc PostgreSQL và in chuỗi message giữa người, coordinator và specialist.",
    )
    parser.add_argument(
        "--trace-run",
        metavar="RUN_ID",
        help="Chỉ in lại chuỗi message của một run đã có; không chạy flow mới.",
    )
    parser.add_argument("--full", action="store_true", help="In payload đầy đủ thay vì bản rút gọn.")
    args = parser.parse_args()

    if args.trace_run:
        trace_run(args.trace_run, full=args.full)
        return 0

    if args.choice == "revise" and not (args.comment or "").strip():
        parser.error("--choice revise cần --comment làm feedback")

    base = args.base_url.rstrip("/")
    started = time.monotonic()

    if args.mode == "routine":
        conversation_id, top_run_id = _start_via_routine(base, args)
    else:
        step(1, "Vận hành mở conversation")
        status, payload = call(
            base, "POST", "/conversations", user=args.requester, body={"target_agent_id": args.agent}
        )
        conversation = expect(status, 201, "POST /conversations", payload)
        conversation_id = conversation["conversation_id"]
        print(f"    conversation_id = {conversation_id}")

        step(2, "Gửi câu hỏi điều tra (202 accepted: mới nhận request, chưa có kết quả)")
        status, payload = call(
            base,
            "POST",
            f"/conversations/{conversation_id}/messages",
            user=args.requester,
            body={"text": args.text, "target_agent_id": args.agent},
        )
        accepted = expect(status, 202, "POST /messages", payload)
        print(f"    request_id = {accepted['request_id']} · status = {accepted['status']}")

        step(3, "Chờ worker nhận request và tạo run")
        top_run_id = _wait_for_run_id(base, args, conversation_id, accepted["request_id"])

    print(f"    run gốc = {top_run_id}")

    step(5, "Chờ có run dừng ở waiting_human (coordinator đã giao việc hai specialist)")

    def probe_waiting():
        found = _find_approval_run(base, args, top_run_id)
        if found is not None:
            return found, found
        top = _get_run(base, args, top_run_id)
        if top["status"] in TERMINAL_RUN_STATES:
            raise DemoError(f"Run gốc kết thúc mà không xin approval: {json.dumps(top, ensure_ascii=False)}")
        return None, top

    run = poll("có run chờ approval", args.timeout, args.interval, probe_waiting)
    run_id = run["run_id"]
    if run_id != top_run_id:
        print(f"    approval nằm ở run con {run_id} (run gốc {top_run_id} đang chờ con)")
    print(f"    status = {run['status']} · wait_reason = {run['wait_reason']} · child_refs = {run['child_refs']}")
    if len(run["child_refs"]) != 2:
        print(f"    CẢNH BÁO: mong đợi 2 child run (số liệu + KB), thấy {len(run['child_refs'])}")

    step(6, "Đọc approval: nội dung sẽ được thực hiện, không phải summary")
    # RunView trả proposal_id từ khi có config editor; quy ước cũ chỉ là fallback.
    proposal_id = run.get("proposal_id") or f"{run_id}:proposal"
    status, approval = call(base, "GET", f"/approvals/{proposal_id}", user=args.requester)
    approval = expect(status, 200, "GET /approvals", approval)
    revision = approval["revision"]
    print(f"    revision = r{revision} · status = {approval['status']} · recipient = {approval['recipient_ref']}")
    print(f"    content_digest = {approval['content_digest'][:16]}…")
    print(f"    source_refs = {[source['source_id'] for source in approval['source_refs']]}")
    payload_text = json.dumps(approval["canonical_payload"], ensure_ascii=False, indent=2 if args.full else None)
    print(f"    payload = {payload_text if args.full else _clip(payload_text, False, 400)}")

    step(7, "Người nhận (nhân lực) chưa được đọc approval của người khác")
    status, denied = call(base, "GET", f"/approvals/{proposal_id}", user=args.recipient)
    if status != 403:
        raise DemoError(f"Mong đợi 403 cho {args.recipient}, nhận {status}: {json.dumps(denied, ensure_ascii=False)}")
    print("    403 như mong đợi (A02/A05)")

    step(8, f"Ghi quyết định: {args.choice}")
    body: dict[str, Any] = {
        "proposal_revision": revision,
        "expected_version": approval["version"],
        "choice": args.choice,
    }
    if args.comment:
        body["comment"] = args.comment
    status, receipt = call(base, "POST", f"/approvals/{proposal_id}/decisions", user=args.requester, body=body)
    receipt = expect(status, 202, "POST /decisions", receipt)
    print(f"    processing_status = {receipt['processing_status']} (accepted ≠ đã chuyển việc xong)")

    if args.choice == "approve":
        _approve(base, args, proposal_id, revision)
    elif args.choice == "reject":
        _reject(base, args, proposal_id, revision, run_id)
    else:
        _revise(base, args, proposal_id, revision)

    print(f"\nHoàn tất sau {time.monotonic() - started:.0f}s.")
    print("Nhắc khi trình bày: số liệu và tài liệu là fixture tổng hợp, chưa phải SharePoint/RAG thật (A03 chưa đạt).")
    if args.trace:
        trace_run(run_id, full=args.full)
    else:
        print(f"Xem chuỗi message đầy đủ: npm run demo:rehearse -- --trace-run {run_id} --full")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except DemoError as error:
        print(f"\nLỖI: {error}", file=sys.stderr)
        raise SystemExit(1) from error
