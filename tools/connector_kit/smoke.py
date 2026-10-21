"""Smoke test sống theo connector (Spec 130 §5, check D5): một lời gọi đọc + một lời gọi ghi an toàn trên tài sản test.

Mỗi connector khai kế hoạch `SmokePlan` (file `smoke.py` của server): danh sách bước, mỗi bước gọi một tool qua MCP như
cAI gọi (bearer chia sẻ + `X-Cai-Org-Id` của org canary), bước sau dùng kết quả bước trước (id Page, ad account…). Bước
ghi luôn là thao tác an toàn: tạo rồi xóa bài chưa đăng, `validate_only`, sửa mô tả video riêng tư, bản nháp vào hộp thư
của chính tài khoản test — và gửi idempotency key riêng mỗi lần chạy.

Chạy sống (round 2, sau khi owner kết nối tài khoản canary): `npm run connectors:smoke -- --connector meta-pages` đọc
`CAI_SMOKE_URL_<CONNECTOR>` (endpoint MCP), `CAI_SMOKE_TOKEN_<CONNECTOR>` (bearer) và `CAI_SMOKE_ORG` (org canary).
Thiếu biến → `skipped` (exit 0, không phải lỗi). Kết quả JSON (từng bước, thời lượng, mã lỗi; không có dữ liệu trả về)
in ra stdout và ghi `--report` nếu có, để scorecard đọc. Test đơn vị chạy cùng kế hoạch trên server fake (simulator).
"""

import argparse
import json
import os
import sys
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import anyio
import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

TIMEOUT_SECONDS = 120.0


class SmokeFailure(Exception):
    def __init__(self, step: str, code: str) -> None:
        super().__init__(f"{step}: {code}")
        self.step = step
        self.code = code


@dataclass
class SmokeContext:
    """Truyền giữa các bước: `call(tool, args, write=...)` trả JSON kết quả (lỗi → `SmokeFailure`)."""

    caller: Callable[[str, dict[str, Any], dict[str, Any] | None], dict[str, Any]]
    values: dict[str, Any] = field(default_factory=dict)
    current: str = ""

    def call(self, tool: str, args: dict[str, Any], *, write: bool = False) -> dict[str, Any]:
        meta = {"cai/idempotency_key": f"smoke-{uuid.uuid4().hex}"} if write else None
        return self.caller(tool, args, meta)


@dataclass(frozen=True)
class SmokeStep:
    name: str
    run: Callable[[SmokeContext], None]
    write: bool = False


@dataclass(frozen=True)
class SmokePlan:
    connector_id: str
    steps: tuple[SmokeStep, ...]


def mcp_caller(url: str, headers: dict[str, str]) -> Callable[[str, dict[str, Any], dict[str, Any] | None],
                                                              dict[str, Any]]:
    def call(tool: str, args: dict[str, Any], meta: dict[str, Any] | None) -> dict[str, Any]:
        async def work() -> Any:
            async with httpx2.AsyncClient(headers=headers, follow_redirects=False,
                                          timeout=httpx2.Timeout(TIMEOUT_SECONDS)) as http:
                async with Client(streamable_http_client(url, http_client=http), mode="legacy", cache=None,
                                  read_timeout_seconds=TIMEOUT_SECONDS) as client:
                    return await client.call_tool(tool, args, read_timeout_seconds=TIMEOUT_SECONDS, meta=meta)

        result = anyio.run(work)
        text = "".join(block.text for block in result.content if getattr(block, "type", None) == "text")
        try:
            body = json.loads(text) if text else {}
        except ValueError:
            body = {"error": {"code": "protocol_error"}}
        if result.is_error:
            code = (body.get("error") or {}).get("code") if isinstance(body, dict) else None
            raise SmokeFailure(tool, str(code or "tool_error"))
        return body

    return call


def run_plan(plan: SmokePlan, caller: Callable[[str, dict[str, Any], dict[str, Any] | None], dict[str, Any]], *,
             clock: Callable[[], float] = time.monotonic) -> dict[str, Any]:
    context = SmokeContext(caller)
    steps = []
    status = "green"
    for step in plan.steps:
        started = clock()
        context.current = step.name
        try:
            step.run(context)
            outcome = {"step": step.name, "write": step.write, "status": "ok"}
        except SmokeFailure as failure:
            outcome = {"step": step.name, "write": step.write, "status": "failed", "code": failure.code}
            status = "red"
        except Exception as error:  # noqa: BLE001 — một bước hỏng không làm mất báo cáo
            outcome = {"step": step.name, "write": step.write, "status": "failed", "code": type(error).__name__}
            status = "red"
        outcome["duration_ms"] = int((clock() - started) * 1000)
        steps.append(outcome)
        if status == "red":
            break
    return {"connector": plan.connector_id, "status": status, "steps": steps,
            "has_read": any(not step.write for step in plan.steps), "has_write": any(step.write for step in plan.steps)}


def env_name(connector_id: str) -> str:
    return connector_id.upper().replace("-", "_")


def main(plans: dict[str, SmokePlan]) -> None:
    parser = argparse.ArgumentParser(description="Smoke test sống của connector (D5)")
    parser.add_argument("--connector", required=True, choices=sorted(plans))
    parser.add_argument("--report", help="ghi báo cáo JSON vào file này")
    args = parser.parse_args()
    name = env_name(args.connector)
    url = os.environ.get(f"CAI_SMOKE_URL_{name}", "").strip()
    token = os.environ.get(f"CAI_SMOKE_TOKEN_{name}", "").strip()
    org = os.environ.get("CAI_SMOKE_ORG", "").strip()
    if not (url and token and org):
        report = {"connector": args.connector, "status": "skipped",
                  "reason": f"thiếu CAI_SMOKE_URL_{name}, CAI_SMOKE_TOKEN_{name} hoặc CAI_SMOKE_ORG"}
    else:
        caller = mcp_caller(url, {"Authorization": f"Bearer {token}", "X-Cai-Org-Id": org,
                                  "X-Cai-Connector-Id": args.connector})
        report = run_plan(plans[args.connector], caller)
    report["ran_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.report:
        Path(args.report).write_text(text + "\n", encoding="utf-8")
    sys.exit(1 if report["status"] == "red" else 0)
