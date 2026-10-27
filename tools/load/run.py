"""Kiểm tải A7 (Spec 150) trên stack local: N org hoạt động, R run cùng lúc, p95 của API không chờ model.

`npm run test:load -- [--orgs 100] [--runs 20] [--duration 300] [--warmup 60] [--turn-seconds 4] [--workers <R>]
[--worker-processes 8] [--api-processes 2] [--skip-prepare] [--serve]` (= `uv run --directory backend python ../tools/load/run.py`). Cần PostgreSQL (mặc
định cluster local cổng 5433, DB `cai_load`; đổi bằng `CAI_LOAD_DATABASE_URL`). Không gọi model hay dịch vụ ngoài.

1. Dựng DB (tools/load/prepare_db.py: migrate head, seed N org từ Template fixture `_sample`) trừ khi `--skip-prepare`.
2. Chạy API (uvicorn, `--api-processes` process, cổng `--api-port`) và worker như production (Spec 104 §7): `--workers`
   runner chia thành task, mỗi task một `python -m harness.coordination.supervisor` với tối đa `--worker-processes` runner
   (`CAI_WORKER_PROCESSES`, production 8). CAI_ENV=test, danh tính tạm X-Dev-User, nhịp poll như `.env.example`, và
   model scripted `tools/load/model-scripts` (mỗi lượt giữ runner `--turn-seconds` giây như model thật).
3. Tải: mỗi org một người đang mở app (một kết nối SSE và các trang mở theo nhịp nghĩ `--think` giây), cộng R vòng gửi yêu
   cầu cho agent điều phối (giao việc cho agent con, gọi tool, stream câu trả lời); mỗi vòng theo dõi như web app (mở
   SSE, đọc lại các GET đang mở mỗi lô event) tới khi request xong, rồi gửi yêu cầu kế ở org kế, nên lúc nào cũng có R
   yêu cầu đang chờ. Lời gọi của một trang hay một lượt gửi song song như trình duyệt.
4. Đo sau `--warmup` giây: thời gian mọi lời gọi API (trừ SSE, mở lâu có chủ đích), metric hàng đợi mà autoscaling của
   worker dùng và số kết nối PostgreSQL (đọc DB mỗi giây), thời gian từ lúc gửi tới khi có kết quả, và độ trễ vòng sự kiện
   của chính client tải (cao thì số đo API bị client đội lên).
5. Ghi `.local/load/report.json` và `report.md`; exit 1 khi p95 vượt `--p95-ms`, lỗi (5xx, mạng) vượt `--max-error-rate`,
   có run hỏng, hoặc request chờ runner quá `--max-queue-wait` giây (p95 của request chờ lâu nhất).

Log API/worker ở `.local/load/*.log`. `--serve` chỉ làm bước 1–2 rồi giữ stack tới Ctrl-C, để ghi lại lời gọi của web app
bằng `tools/load/record-pages.mjs` (docs/development.md).
"""

import argparse
import asyncio
import json
import math
import os
import random
import re
import signal
import subprocess
import sys
import time
import uuid
from collections import Counter
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from prepare_db import requester_id  # noqa: E402 — prepare_db chèn backend vào sys.path

from observability.worker_vitals import queue_metrics  # noqa: E402
from persistence.db import normalize_url  # noqa: E402

DEFAULT_DATABASE_URL = "postgresql://cai:cai-local-only@127.0.0.1:5433/cai_load"
# Vai trò app của API/worker dưới row-level security (Spec 110), như production; prepare_db tạo nếu chưa có.
APP_ROLE, APP_PASSWORD = "cai_app_load", "cai-app-load-only"
OUT_DIR = REPO_ROOT / ".local" / "load"
AGENT = "sample-orchestrator"
RESULT_MARK = "Kết luận kiểm tải"
RUN_TIMEOUT_SECONDS = 180
DONE = {"finished", "failed", "cancelled"}

# Lời gọi API của bản build production của web app, ghi bằng trình duyệt với trưởng vận hành của `_sample` (ghi lại
# 22/10/2026 sau khi các view cùng key dùng chung request và sau Spec 140 §6, Spec 113, Spec 150 §7): trình duyệt gửi song
# song các lời gọi của một lượt (tối đa `BROWSER_CONNECTIONS` một lúc như HTTP/1.1). Gồm cả lời gọi dò quyền mà người
# thường nhận 403 (Quản trị, Tickets, model, khóa riêng, usage, xuất dữ liệu): đó là tải thật. `reload`: tải lại trang (khung app đọc lại hết; `ready` của SSE đọc lại các GET đang
# mở thêm một lượt); các trang khác chuyển trong app (dữ liệu khung còn trong bộ nhớ). `{conversation}` là hội thoại gần
# nhất của người đó; trang cần nó được bỏ qua khi người đó chưa có hội thoại.
_AGENTS = ("sample-orchestrator", "stock-analyst", "policy-reader")


def _agent_configs(times: int) -> tuple[tuple[str, str], ...]:
    return tuple(("GET", f"/api/v1/agents/{agent}/configuration") for agent in _AGENTS for _ in range(times))


_UNREAD = (("GET", "/api/v1/notifications?unread=true"), ("GET", "/api/v1/notifications/unread-count"))
PAGES: dict[str, tuple[tuple[str, str], ...]] = {
    "reload": (
        ("GET", "/api/v1/auth/me"), ("GET", "/api/v1/auth/memberships"), ("GET", "/api/v1/me/workspace"),
        ("GET", "/api/v1/members"), ("GET", "/api/v1/agents"), ("GET", "/api/v1/agent-pins"),
        ("GET", "/api/v1/me/preferences"), ("GET", "/api/v1/rooms"), ("GET", "/api/v1/notifications"), *_UNREAD, *_UNREAD,
        ("GET", "/api/v1/conversations"), ("GET", "/api/v1/conversations"), ("GET", "/api/v1/tasks"),
        ("GET", "/api/v1/tasks"), *(("GET", "/api/v1/agent-activity"),) * 2, ("GET", "/api/v1/admin/overview"),
        ("GET", "/api/v1/tickets"), ("GET", "/api/v1/connectors/my"),
        ("GET", "/api/v1/settings/model"), ("GET", "/api/v1/settings/provider-keys"), ("GET", "/api/v1/settings/usage"),
        ("GET", "/api/v1/org/exports"), ("GET", "/api/v1/hidden-agents"), *_agent_configs(1),
    ),
    # Sơ đồ agent của trang chính mount ở hai lượt khác nhau nên đọc cấu hình hai lần.
    "workspace": (("GET", "/api/v1/me/workspace"), ("GET", "/api/v1/connectors/my"), ("GET", "/api/v1/agent-activity"),
                  *_agent_configs(2)),
    # Mở hội thoại chưa có trong bộ nhớ (từ thanh bên), rồi báo đã đọc (`mark_read`); hội thoại vừa xem chỉ đọc lại
    # `summaries`.
    "conversation": (
        ("GET", "/api/v1/conversations/{conversation}/messages"),
        ("GET", "/api/v1/conversations/{conversation}/requests"),
        ("GET", "/api/v1/conversations/{conversation}/threads"),
        ("GET", "/api/v1/conversations/{conversation}/summaries"),
    ),
    # Danh sách công việc đã có trong bộ nhớ khung app (trình duyệt không gọi thêm); giữ một lời gọi cho chắc.
    "tasks": (("GET", "/api/v1/tasks"),),
    "members": (("GET", "/api/v1/members"), ("GET", "/api/v1/agents/creation-options"), ("GET", "/api/v1/admin/roles")),
    "connections": (("GET", "/api/v1/connectors/my"), ("GET", "/api/v1/connectors"), ("GET", "/api/v1/settings/model"),
                    ("GET", "/api/v1/settings/provider-keys"), ("GET", "/api/v1/settings/usage"),
                    ("GET", "/api/v1/org/exports")),
}
PAGE_WEIGHTS = {"reload": 1, "workspace": 2, "conversation": 4, "tasks": 2, "members": 1, "connections": 1}
BROWSER_CONNECTIONS = 6
KEEPALIVE_SECONDS = 4.0
# Trong lúc yêu cầu của người đó chạy, web app theo SSE (apps/web/src/api/useWorkspaceStream.ts): mỗi lô event bền (và
# `ready` lúc nối) làm nó đọc lại các GET đang mở (`WATCH`, ghi bằng trình duyệt); event dòng hoạt động chỉ đọc lại hoạt
# động của run, gom trong `ACTIVITY_DEBOUNCE` giây; frame tạm (chữ đang sinh, đang nhập) không đọc gì.
WATCH = ("/api/v1/conversations", "/api/v1/conversations/{conversation}/requests",
         "/api/v1/conversations/{conversation}/threads", "/api/v1/conversations/{conversation}/messages",
         "/api/v1/conversations/{conversation}/summaries", "/api/v1/notifications?unread=true",
         "/api/v1/notifications/unread-count", "/api/v1/runs/{run}", "/api/v1/tasks")
ACTIVITY = "/api/v1/runs/{run}/activity"
ACTIVITY_EVENTS = frozenset({"run.step_started", "run.step_finished", "tool.call_started", "tool.call_finished",
                             "sandbox.exec", "assignment.dispatched"})
EPHEMERAL_FRAMES = frozenset({"message.delta", "run.reasoning_delta", "conversation.typing", "plan.drafting"})
ACTIVITY_DEBOUNCE = 0.2
# Không có event nào trong từng ấy giây (stream nối lại) thì vẫn đọc lại một lượt, để vòng không treo.
WATCH_FALLBACK_SECONDS = 10
# Lời gọi web app gửi khi yêu cầu chạy xong (ghi bằng trình duyệt).
AFTER_RUN = ("/api/v1/conversations", "/api/v1/conversations", "/api/v1/conversations/{conversation}/messages",
             "/api/v1/conversations/{conversation}/requests", "/api/v1/conversations/{conversation}/summaries",
             "/api/v1/conversations/{conversation}/threads", "/api/v1/conversations/{conversation}/threads",
             "/api/v1/notifications", *(path for _, path in _UNREAD * 2), "/api/v1/runs/{run}",
             *("/api/v1/runs/{run}/activity",) * 2, "/api/v1/tasks", "/api/v1/tasks")


@dataclass
class Call:
    route: str
    ms: float
    status: int  # 0 = lỗi mạng hoặc hết giờ
    at: float  # giây tính từ lúc bắt đầu tải
    error: str = ""  # tên lỗi httpx khi status 0


@dataclass
class Run:
    org: int
    seconds: float
    status: str
    ok: bool
    at: float


@dataclass
class Totals:
    calls: list[Call] = field(default_factory=list)
    runs: list[Run] = field(default_factory=list)
    samples: list[dict] = field(default_factory=list)
    lags: list[tuple[float, float]] = field(default_factory=list)  # (ms, at) của vòng sự kiện client
    streams_opened: int = 0
    stream_errors: int = 0


def route_of(path: str) -> str:
    path = re.sub(r"/conversations/[^/]+/", "/conversations/{id}/", path)
    path = re.sub(r"/agents/(?!creation-options)[^/]+/configuration", "/agents/{id}/configuration", path)
    return re.sub(r"/runs/[^/]+", "/runs/{id}", path)


def env_example() -> dict[str, str]:
    values = {}
    for line in (REPO_ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^([A-Z0-9_]+)=(.*)$", line.strip())
        if match and match.group(2) != "":
            values[match.group(1)] = match.group(2)
    return values


def app_database_url(database_url: str) -> str:
    return make_url(database_url).set(username=APP_ROLE, password=APP_PASSWORD).render_as_string(hide_password=False)


def model_scripts(turn_seconds: float) -> Path:
    """Bản kịch bản model của kiểm tải với độ trễ mỗi lượt `turn_seconds` (model thật mất vài giây mỗi lượt)."""
    target = OUT_DIR / "model-scripts"
    target.mkdir(parents=True, exist_ok=True)
    for path in (REPO_ROOT / "tools" / "load" / "model-scripts").glob("*.json"):
        script = json.loads(path.read_text(encoding="utf-8"))
        for rule in script["rules"]:
            rule["latency_ms"] = round(turn_seconds * 1000)
        (target / path.name).write_text(json.dumps(script, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return target


def stack_env(database_url: str, scripts: Path) -> dict[str, str]:
    env = {
        **os.environ,
        **env_example(),
        "CAI_ENV": "test",
        "CAI_DEV_IDENTITY": "1",
        "CAI_DATABASE_URL": app_database_url(database_url),
        "CAI_ADMIN_DATABASE_URL": database_url,
        "CAI_MODEL_PROVIDER": "scripted",
        "CAI_MODEL_SCRIPT": str(scripts),
        "CAI_PEOPLE_FILE": str(OUT_DIR / "people.yaml"),
        # Spec 177: mặc định chỉ bật ở local; kiểm tải đo cả frame delta như trước.
        "CAI_ANSWER_STREAMING": "true",
        "CAI_MCP_DIRECTORY_FILE": "",
        "PYTHONUNBUFFERED": "1",
        "PYTHONIOENCODING": "utf-8",
    }
    for name in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL", "VIRTUAL_ENV",
                 "CAI_MCP_ALLOWED_SERVERS", "CAI_GOOGLE_SA_KEY_FILE"):
        env.pop(name, None)
    return env


class Stack:
    """API và worker của kiểm tải; mỗi process một nhóm riêng để dừng cả cây."""

    def __init__(self, env: dict[str, str]) -> None:
        self._env = env
        self._children: list[tuple[str, subprocess.Popen]] = []

    def start(self, name: str, args: list[str], env: dict[str, str] | None = None) -> None:
        log = (OUT_DIR / f"{name}.log").open("w", encoding="utf-8")
        child = subprocess.Popen([sys.executable, *args], cwd=REPO_ROOT / "backend", env={**self._env, **(env or {})},
                                 stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        self._children.append((name, child))

    def dead(self) -> list[str]:
        return [name for name, child in self._children if child.poll() is not None]

    def stop(self) -> None:
        for _, child in self._children:
            if child.poll() is None:
                os.killpg(child.pid, signal.SIGTERM)
        deadline = time.monotonic() + 30
        for _, child in self._children:
            try:
                child.wait(timeout=max(0.1, deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)


def user_client(base_url: str) -> httpx.AsyncClient:
    """Mỗi người một client như mỗi người một trình duyệt: tối đa `BROWSER_CONNECTIONS` lời gọi cùng lúc cộng kết nối SSE.

    Không dùng một client chung cho cả tải: pool của httpx duyệt mọi kết nối mỗi lần gửi và trả kết nối, nên với hàng trăm
    kết nối chính client tải ngốn CPU và vòng sự kiện trễ hàng giây, số đo đội lên trong khi API còn rảnh (lần chạy 21/10).
    """
    connections = BROWSER_CONNECTIONS + 1
    # Bỏ kết nối rảnh trước khi uvicorn đóng nó (keep-alive 5 s): không thì lời gọi gửi đúng lúc server đóng kết nối báo
    # lỗi mạng mà trình duyệt vốn tự gửi lại.
    return httpx.AsyncClient(base_url=base_url, timeout=httpx.Timeout(30, connect=10),
                             limits=httpx.Limits(max_connections=connections, max_keepalive_connections=connections,
                                                 keepalive_expiry=KEEPALIVE_SECONDS))


async def call(client: httpx.AsyncClient, totals: Totals, t0: float, method: str, path: str, user: str,
               body: dict | None = None) -> httpx.Response | None:
    headers = {"X-Dev-User": user}
    if method != "GET":
        headers["Idempotency-Key"] = uuid.uuid4().hex
    started = time.perf_counter()
    try:
        response = await client.request(method, path, headers=headers, json=body)
    except httpx.HTTPError as exc:
        totals.calls.append(Call(f"{method} {route_of(path)}", (time.perf_counter() - started) * 1000, 0, started - t0,
                                 type(exc).__name__))
        return None
    totals.calls.append(Call(f"{method} {route_of(path)}", (time.perf_counter() - started) * 1000,
                             response.status_code, started - t0))
    return response


async def browse(client: httpx.AsyncClient, totals: Totals, t0: float, user: str, gate: asyncio.Semaphore,
                 paths: Iterable[str], **values: str | None) -> list[tuple[str, httpx.Response | None]]:
    """Một lượt GET của trình duyệt: gửi song song, tối đa `BROWSER_CONNECTIONS` lời gọi một lúc mỗi người (`gate`). Path
    cần giá trị chưa có (`{conversation}`, `{run}`) bị bỏ."""
    wanted = [path for path in paths if all(values.get(name) for name in re.findall(r"{(\w+)}", path))]

    async def one(path: str) -> tuple[str, httpx.Response | None]:
        async with gate:
            return path, await call(client, totals, t0, "GET", path.format(**values), user)

    return list(await asyncio.gather(*(one(path) for path in wanted)))


async def mark_read(client: httpx.AsyncClient, totals: Totals, t0: float, user: str, conversation: str,
                    responses: list[tuple[str, httpx.Response | None]], marked: int) -> int:
    """Như web app khi đang xem hội thoại (Spec 140 §6, apps/web/src/api/useMarkConversationRead.ts): lượt đọc có tin mới
    hơn mốc đã báo thì báo đã đọc tới tin cuối, rồi đọc lại danh sách hội thoại nếu danh sách cùng lượt còn ghi hội thoại
    này chưa đọc. Trả mốc mới (lỗi thì giữ mốc cũ: web app gửi lại ở lần có tin mới)."""
    found = dict(responses)
    messages = found.get("/api/v1/conversations/{conversation}/messages")
    if messages is None or messages.status_code != 200:
        return marked
    through = max((item["sequence"] for item in messages.json()["items"]), default=-1)
    if through <= marked:
        return marked
    read = await call(client, totals, t0, "POST", f"/api/v1/conversations/{conversation}/read", user,
                      {"through_sequence": through})
    if read is None or read.status_code != 200:
        return marked
    listed = found.get("/api/v1/conversations")
    if listed is not None and listed.status_code == 200 and any(
            item["conversation_id"] == conversation and item.get("unread") for item in listed.json()["items"]):
        await call(client, totals, t0, "GET", "/api/v1/conversations", user)
    return through


async def stream(client: httpx.AsyncClient, totals: Totals, user: str, stop: asyncio.Event) -> None:
    """Kết nối SSE như web app (một kết nối mỗi người đang mở app); đọc và bỏ frame."""
    while not stop.is_set():
        try:
            async with client.stream("GET", "/api/v1/stream", headers={"X-Dev-User": user},
                                     timeout=httpx.Timeout(None, connect=10)) as response:
                totals.streams_opened += 1
                async for _ in response.aiter_lines():
                    if stop.is_set():
                        return
        except httpx.HTTPError:
            totals.stream_errors += 1
            await asyncio.sleep(1)


async def viewer(base_url: str, totals: Totals, t0: float, index: int, think: float,
                 stop: asyncio.Event, latest: dict[int, str]) -> None:
    user, gate = requester_id(index), asyncio.Semaphore(BROWSER_CONNECTIONS)
    names, weights = list(PAGE_WEIGHTS), list(PAGE_WEIGHTS.values())
    async with user_client(base_url) as client:
        sse = asyncio.create_task(stream(client, totals, user, stop))
        try:
            await asyncio.sleep(random.uniform(0, think))
            while not stop.is_set():
                page, conversation = random.choices(names, weights)[0], latest.get(index)
                responses = await browse(client, totals, t0, user, gate, (path for _, path in PAGES[page]),
                                         conversation=conversation)
                if page == "conversation" and conversation:
                    await mark_read(client, totals, t0, user, conversation, responses, -1)
                await asyncio.sleep(random.expovariate(1 / think))
        finally:
            sse.cancel()


async def follow(client: httpx.AsyncClient, totals: Totals, user: str, signals: asyncio.Queue) -> None:
    """SSE của tab đang xem run: `revision` cho lô event bền và `ready`, `activity` cho event dòng hoạt động."""
    try:
        async with client.stream("GET", "/api/v1/stream", headers={"X-Dev-User": user},
                                 timeout=httpx.Timeout(None, connect=10)) as response:
            totals.streams_opened += 1
            event = None
            async for line in response.aiter_lines():
                if line.startswith("event:"):
                    event = line[6:].strip()
                elif not line and event is not None:
                    if event in ACTIVITY_EVENTS:
                        signals.put_nowait("activity")
                    elif event not in EPHEMERAL_FRAMES:
                        signals.put_nowait("revision")
                    event = None
    except httpx.HTTPError:
        totals.stream_errors += 1


async def runner(base_url: str, totals: Totals, t0: float, first: int, step: int, orgs: int,
                 stop: asyncio.Event, latest: dict[int, str]) -> None:
    """Vòng gửi yêu cầu: org `first`, `first + step`, …; theo dõi như web app tới khi xong rồi gửi tiếp (luôn một yêu cầu
    đang chờ). Mỗi yêu cầu là một tab mới của người gửi (client riêng)."""
    position = first
    while not stop.is_set():
        org = position % orgs + 1
        position += step
        async with user_client(base_url) as client:
            run = await one_request(client, totals, t0, org, stop, latest)
        if run is None:
            return  # run dở lúc dừng: không tính
        totals.runs.append(run)
        if not run.ok and run.status in {"create_failed", "send_failed"}:
            await asyncio.sleep(1)


async def one_request(client: httpx.AsyncClient, totals: Totals, t0: float, org: int, stop: asyncio.Event,
                      latest: dict[int, str]) -> Run | None:
    """Một yêu cầu của người gửi ở org `org`, từ lúc tạo hội thoại tới khi đọc kết quả; None khi tải dừng giữa chừng."""
    user, gate = requester_id(org), asyncio.Semaphore(BROWSER_CONNECTIONS)
    started = time.perf_counter()
    signals: asyncio.Queue[str] = asyncio.Queue()
    watcher = asyncio.create_task(follow(client, totals, user, signals))
    try:
        created = await call(client, totals, t0, "POST", "/api/v1/conversations", user, {"target_agent_id": AGENT})
        if created is None or created.status_code != 201:
            return Run(org, time.perf_counter() - started, "create_failed", False, started - t0)
        conversation = created.json()["conversation_id"]
        latest[org] = conversation
        sent = await call(client, totals, t0, "POST", f"/api/v1/conversations/{conversation}/messages", user,
                          {"text": f"LOAD-A7: tổng hợp đơn xuất trễ kho-a ({uuid.uuid4().hex[:8]})",
                           "target_agent_id": AGENT})
        if sent is None or sent.status_code != 202:
            return Run(org, time.perf_counter() - started, "send_failed", False, started - t0)
        request_id, status, run_id = sent.json()["request_id"], "timeout", None
        # Web app mở hội thoại vừa tạo, rồi đọc lại theo SSE tới khi request xong (báo đã đọc mỗi khi có tin mới).
        opened = await browse(client, totals, t0, user, gate, (path for _, path in PAGES["conversation"]),
                              conversation=conversation)
        marked = await mark_read(client, totals, t0, user, conversation, opened, -1)
        while status == "timeout" and time.perf_counter() - started < RUN_TIMEOUT_SECONDS:
            try:
                pending = {await asyncio.wait_for(signals.get(), WATCH_FALLBACK_SECONDS)}
            except TimeoutError:
                pending = {"revision"}
            if "activity" in pending and "revision" not in pending:
                await asyncio.sleep(ACTIVITY_DEBOUNCE)
            while not signals.empty():
                pending.add(signals.get_nowait())
            if stop.is_set():
                return None
            paths = (WATCH if "revision" in pending else ()) + ((ACTIVITY,) if "activity" in pending else ())
            responses = await browse(client, totals, t0, user, gate, paths, conversation=conversation, run=run_id)
            for path, polled in responses:
                if path.endswith("/requests") and polled is not None and polled.status_code == 200:
                    item = next((row for row in polled.json()["items"] if row["request_id"] == request_id), None)
                    run_id = (item or {}).get("run_id") or run_id
                    if item and item["status"] in DONE:
                        status = item["status"]
            marked = await mark_read(client, totals, t0, user, conversation, responses, marked)
    finally:
        watcher.cancel()
    after = await browse(client, totals, t0, user, gate, AFTER_RUN, conversation=conversation, run=run_id)
    await mark_read(client, totals, t0, user, conversation, after, marked)
    messages = next((response for path, response in after if path.endswith("/messages")), None)
    ok = status == "finished" and messages is not None and messages.status_code == 200 and any(
        item.get("kind") == "result" and RESULT_MARK in (item.get("text") or "") for item in messages.json()["items"])
    return Run(org, time.perf_counter() - started, status, ok, started - t0)


def sample_queue(engine) -> dict:
    """Một mẫu mỗi giây: metric hàng đợi của worker leader (cùng SQL autoscaling dùng, Spec 104 §7) và số kết nối DB."""
    with engine.connect() as conn:
        metrics = queue_metrics(conn)
        connections = conn.execute(text(
            "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()")).scalar_one()
    return {"active": int(metrics["ActiveRequests"]), "claimable": int(metrics["ClaimableRequests"]),
            "queued": int(metrics["QueuedRequests"]), "oldest_queued_seconds": metrics["OldestQueuedRequestAgeSeconds"],
            "connections": connections}


async def sampler(engine, totals: Totals, t0: float, stop: asyncio.Event) -> None:
    while not stop.is_set():
        row = await asyncio.to_thread(sample_queue, engine)
        totals.samples.append({**row, "at": time.perf_counter() - t0})
        await asyncio.sleep(1)


async def loop_lag(totals: Totals, t0: float, stop: asyncio.Event) -> None:
    """Độ trễ vòng sự kiện của client tải: một nhịp ngủ 0,1 s dậy muộn bao nhiêu ms."""
    while not stop.is_set():
        started = time.perf_counter()
        await asyncio.sleep(0.1)
        totals.lags.append(((time.perf_counter() - started - 0.1) * 1000, started - t0))


def percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[max(1, math.ceil(p / 100 * len(ordered))) - 1]


def summarize(totals: Totals, args, measured: float) -> dict:
    calls = [c for c in totals.calls if c.at >= args.warmup]
    errors = [c for c in calls if c.status == 0 or c.status >= 500]
    client_errors = [c for c in calls if 400 <= c.status < 500]
    routes = {}
    for route in sorted({c.route for c in calls}):
        ms = [c.ms for c in calls if c.route == route]
        routes[route] = {"count": len(ms), "p50": round(percentile(ms, 50), 1), "p95": round(percentile(ms, 95), 1),
                         "p99": round(percentile(ms, 99), 1), "max": round(max(ms), 1),
                         "errors": sum(1 for c in calls if c.route == route and (c.status == 0 or c.status >= 500)),
                         "client_errors": sum(1 for c in calls if c.route == route and 400 <= c.status < 500)}
    all_ms = [c.ms for c in calls]
    runs = [r for r in totals.runs if r.at >= args.warmup]
    samples = [s for s in totals.samples if s["at"] >= args.warmup]
    active = [s["active"] for s in samples]
    waits = [s["oldest_queued_seconds"] for s in samples]
    result = {
        "api": {"calls": len(calls), "per_second": round(len(calls) / measured, 1) if measured else 0,
                "p50": round(percentile(all_ms, 50), 1), "p95": round(percentile(all_ms, 95), 1),
                "p99": round(percentile(all_ms, 99), 1), "max": round(max(all_ms), 1) if all_ms else 0,
                "errors": len(errors), "error_rate": round(len(errors) / len(calls), 4) if calls else 0,
                "error_kinds": dict(sorted(Counter(c.error or f"HTTP {c.status}" for c in errors).items())),
                "client_errors": len(client_errors), "routes": routes},
        "runs": {"finished": sum(1 for r in runs if r.ok), "failed": sum(1 for r in runs if not r.ok),
                 "failures": sorted({r.status for r in runs if not r.ok}),
                 "per_minute": round(sum(1 for r in runs if r.ok) / measured * 60, 1) if measured else 0,
                 "seconds_p50": round(percentile([r.seconds for r in runs if r.ok], 50), 1),
                 "seconds_p95": round(percentile([r.seconds for r in runs if r.ok], 95), 1)},
        # Request đang chạy (ActiveRequests) và tuổi request chờ lâu nhất (OldestQueuedRequestAgeSeconds): runner theo
        # kịp thì yêu cầu mới được claim sau một nhịp poll, thiếu runner thì tuổi này tăng theo hàng đợi.
        "queue": {"active_max": max(active, default=0),
                  "active_avg": round(sum(active) / len(active), 1) if active else 0,
                  "claimable_max": max((s["claimable"] for s in samples), default=0),
                  "queued_max": max((s["queued"] for s in samples), default=0),
                  "wait_p50": round(percentile(waits, 50), 2), "wait_p95": round(percentile(waits, 95), 2),
                  "wait_max": round(max(waits, default=0), 2),
                  # Kết nối PostgreSQL tới DB kiểm tải (API, runner, SSE): căn cứ cho pool/RDS Proxy (Spec 104 §7).
                  "db_connections_max": max((s["connections"] for s in samples), default=0)},
        "streams": {"opened": totals.streams_opened, "errors": totals.stream_errors},
        "client": {"loop_lag_p95_ms": round(percentile([ms for ms, at in totals.lags if at >= args.warmup], 95), 1),
                   "loop_lag_max_ms": round(max((ms for ms, at in totals.lags if at >= args.warmup), default=0), 1)},
    }
    result["checks"] = {
        "p95": result["api"]["p95"] <= args.p95_ms,
        "errors": result["api"]["error_rate"] <= args.max_error_rate,
        "runs_ok": result["runs"]["failed"] == 0 and result["runs"]["finished"] > 0,
        "concurrency": result["queue"]["wait_p95"] <= args.max_queue_wait,
        # Vòng sự kiện của client tải trễ thì mọi số đo bị đội lên: kết quả không dùng được (không phải API chậm).
        "client_lag": result["client"]["loop_lag_p95_ms"] <= args.max_client_lag_ms,
    }
    return result


def markdown(report: dict) -> str:
    cfg, api, runs, queue = report["config"], report["result"]["api"], report["result"]["runs"], report["result"]["queue"]
    client = report["result"]["client"]
    checks = report["result"]["checks"]
    mark = lambda ok: "đạt" if ok else "KHÔNG ĐẠT"  # noqa: E731
    lines = [
        f"# Kiểm tải A7 ({report['finished_at']})", "",
        f"Stack local: {cfg['orgs']} org, {cfg['runs']} vòng gửi yêu cầu, {cfg['workers']} runner worker "
        f"(tối đa {cfg['worker_processes']} mỗi task), "
        f"{cfg['api_processes']} process API, {cfg['cpus']} CPU, đo {cfg['duration'] - cfg['warmup']} s sau "
        f"{cfg['warmup']} s khởi động. Commit `{cfg['commit']}`.", "",
        "| Tiêu chí | Kết quả | |", "|---|---|---|",
        f"| p95 API không chờ model ≤ {cfg['p95_ms']} ms | {api['p95']} ms (p50 {api['p50']}, p99 {api['p99']}) | "
        f"{mark(checks['p95'])} |",
        f"| Lỗi 5xx/mạng ≤ {cfg['max_error_rate']:.1%} | {api['errors']} / {api['calls']} ({api['error_rate']:.2%})"
        f"{': ' + ', '.join(f'{kind} {count}' for kind, count in api['error_kinds'].items()) if api['errors'] else ''} | "
        f"{mark(checks['errors'])} |",
        f"| Run xong đúng kết quả, không run hỏng | {runs['finished']} xong, {runs['failed']} hỏng "
        f"{', '.join(runs['failures'])} | {mark(checks['runs_ok'])} |",
        f"| Worker theo kịp {cfg['runs']} run cùng lúc: request chờ lâu nhất p95 ≤ {cfg['max_queue_wait']} s | "
        f"p95 {queue['wait_p95']} s (p50 {queue['wait_p50']}, max {queue['wait_max']}); request đang chạy cao nhất "
        f"{queue['active_max']}, trung bình {queue['active_avg']}; claim được ngay cao nhất {queue['claimable_max']} | "
        f"{mark(checks['concurrency'])} |",
        f"| Kết nối PostgreSQL (thông tin) | cao nhất {queue['db_connections_max']} | |",
        f"| Số đo tin được: vòng sự kiện của client tải trễ p95 ≤ {cfg['max_client_lag_ms']} ms | p95 "
        f"{client['loop_lag_p95_ms']} ms, max {client['loop_lag_max_ms']} ms | {mark(checks['client_lag'])} |",
        "", f"{api['calls']} lời gọi API ({api['per_second']}/s), {runs['per_minute']} run/phút, thời gian một run "
        f"p50 {runs['seconds_p50']} s, p95 {runs['seconds_p95']} s (model giả {cfg['turn_seconds']} s mỗi lượt, bốn lượt mỗi "
        "run).", "",
        "| Route | Số lời gọi | p50 ms | p95 ms | p99 ms | max ms | 5xx/mạng | 4xx |", "|---|---|---|---|---|---|---|---|",
    ]
    for route, row in sorted(api["routes"].items(), key=lambda item: -item[1]["count"]):
        lines.append(f"| `{route}` | {row['count']} | {row['p50']} | {row['p95']} | {row['p99']} | {row['max']} | "
                     f"{row['errors']} | {row['client_errors']} |")
    return "\n".join(lines) + "\n"


async def load(args, database_url: str) -> Totals:
    totals, stop, latest = Totals(), asyncio.Event(), {}
    engine = create_engine(normalize_url(database_url))  # driver psycopg 3 như app (ADR 005)
    base_url = f"http://127.0.0.1:{args.api_port}"
    t0 = time.perf_counter()
    tasks = [asyncio.create_task(viewer(base_url, totals, t0, index, args.think, stop, latest))
             for index in range(1, args.orgs + 1)]
    tasks += [asyncio.create_task(runner(base_url, totals, t0, k, args.runs, args.orgs, stop, latest))
              for k in range(args.runs)]
    tasks.append(asyncio.create_task(sampler(engine, totals, t0, stop)))
    tasks.append(asyncio.create_task(loop_lag(totals, t0, stop)))
    await asyncio.sleep(args.duration)
    stop.set()
    await asyncio.wait(tasks, timeout=10)
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)
    engine.dispose()
    return totals


def worker_tasks(workers: int, per_task: int) -> list[int]:
    """Số runner của từng task worker: task đầy `per_task`, task cuối nhận phần còn lại (như ECS chạy N task giống nhau)."""
    return [min(per_task, workers - start) for start in range(0, workers, per_task)]


def wait_ready(port: int, stack: Stack, timeout: float = 90) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if stack.dead():
            raise RuntimeError(f"process dừng khi khởi động: {', '.join(stack.dead())} (log ở {OUT_DIR})")
        try:
            if httpx.get(f"http://127.0.0.1:{port}/api/health/ready", timeout=2).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"API không sẵn sàng sau {timeout:.0f} s (log ở {OUT_DIR / 'api.log'})")


def serve(stack: Stack, port: int) -> int:
    """Giữ stack chạy tới Ctrl-C (hoặc SIGTERM) hay tới khi một process dừng; `main` dừng stack sau đó."""
    def interrupt(*_: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, interrupt)
    print(f"[load] stack sẵn sàng ở http://127.0.0.1:{port} (người mẫu user-load-NNN-manager); Ctrl-C để dừng", flush=True)
    try:
        while not stack.dead():
            time.sleep(1)
    except KeyboardInterrupt:
        return 0
    print(f"[load] process dừng: {', '.join(stack.dead())}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--orgs", type=int, default=100)
    parser.add_argument("--runs", type=int, default=20, help="số yêu cầu gửi song song (luôn có từng ấy đang chờ)")
    parser.add_argument("--workers", type=int, help="tổng số runner worker (mặc định bằng --runs)")
    parser.add_argument("--worker-processes", type=int, default=8, help="runner mỗi task worker (CAI_WORKER_PROCESSES)")
    parser.add_argument("--api-processes", type=int, default=2)
    parser.add_argument("--api-port", type=int, default=8100)
    parser.add_argument("--duration", type=int, default=300, help="giây tải, gồm cả --warmup")
    parser.add_argument("--warmup", type=int, default=60)
    parser.add_argument("--think", type=float, default=10.0, help="giây nghĩ trung bình giữa hai trang của một người")
    parser.add_argument("--turn-seconds", type=float, default=4.0,
                        help="giây model giả giữ runner mỗi lượt (bốn lượt mỗi run; model thật mất vài giây mỗi lượt)")
    parser.add_argument("--p95-ms", type=float, default=500.0)
    parser.add_argument("--max-error-rate", type=float, default=0.005)
    parser.add_argument("--max-queue-wait", type=float, default=2.0,
                        help="giây; p95 tuổi request chờ lâu nhất trong hàng (runner theo kịp tải)")
    parser.add_argument("--max-client-lag-ms", type=float, default=50.0,
                        help="ms; p95 độ trễ vòng sự kiện của client tải, vượt thì số đo không tin được")
    parser.add_argument("--skip-prepare", action="store_true", help="dùng lại DB đã seed từ lần trước")
    parser.add_argument("--serve", action="store_true",
                        help="chỉ dựng DB và chạy stack tới Ctrl-C (ghi lời gọi của web app, tools/load/record-pages.mjs)")
    args = parser.parse_args(argv)
    args.workers = args.workers or args.runs
    if args.warmup >= args.duration:
        parser.error("--warmup phải nhỏ hơn --duration")
    if not 1 <= args.worker_processes <= 64:
        parser.error("--worker-processes phải từ 1 tới 64 (giới hạn của supervisor)")
    for stream_ in (sys.stdout, sys.stderr):
        if hasattr(stream_, "reconfigure"):
            stream_.reconfigure(encoding="utf-8")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    database_url = os.environ.get("CAI_LOAD_DATABASE_URL", DEFAULT_DATABASE_URL)
    env = stack_env(database_url, model_scripts(args.turn_seconds))
    if not args.skip_prepare:
        prepared = subprocess.run([sys.executable, str(REPO_ROOT / "tools" / "load" / "prepare_db.py"),
                                   "--orgs", str(args.orgs)], cwd=REPO_ROOT / "backend", env=env)
        if prepared.returncode:
            return prepared.returncode
    stack = Stack(env)
    try:
        stack.start("api", ["-m", "uvicorn", "--factory", "api.main:create_app", "--host", "127.0.0.1",
                            "--port", str(args.api_port), "--workers", str(args.api_processes), "--no-access-log"])
        for task, count in enumerate(worker_tasks(args.workers, args.worker_processes), start=1):
            stack.start(f"worker-{task}", ["-m", "harness.coordination.supervisor"],
                        {"CAI_WORKER_PROCESSES": str(count),
                         "CAI_WORKER_HEARTBEAT_FILE": str(OUT_DIR / f"worker-{task}.heartbeat")})
        wait_ready(args.api_port, stack)
        if args.serve:
            return serve(stack, args.api_port)
        print(f"[load] stack sẵn sàng: API :{args.api_port} ({args.api_processes} process), {args.workers} runner trong "
              f"{len(worker_tasks(args.workers, args.worker_processes))} task worker; tải {args.duration} s với "
              f"{args.orgs} org và {args.runs} yêu cầu song song")
        totals = asyncio.run(load(args, database_url))
        if stack.dead():
            print(f"[load] process dừng giữa chừng: {', '.join(stack.dead())}", file=sys.stderr)
    finally:
        stack.stop()
    commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=REPO_ROOT, capture_output=True,
                            text=True).stdout.strip()
    config = {**{key: value for key, value in vars(args).items() if key not in {"skip_prepare", "serve"}},
              "cpus": os.cpu_count(), "commit": commit}
    report = {"finished_at": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"), "config": config,
              "result": summarize(totals, args, args.duration - args.warmup),
              "runs": [asdict(run) for run in totals.runs]}
    (OUT_DIR / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (OUT_DIR / "report.md").write_text(markdown(report), encoding="utf-8")
    checks = report["result"]["checks"]
    print(markdown(report))
    print(f"[load] báo cáo: {OUT_DIR / 'report.md'}")
    return 0 if all(checks.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
