"""Plan B7: log của process API không chứa secret (Spec 103 §1) — chạy app thật dưới uvicorn thật, cấu hình log như
production (`CAI_LOG_FORMAT=json`, `configure_logging("api")` trong `create_app`), gửi request HTTP thật rồi đọc từng dòng
log đã ghi ra stderr.

Request mang đúng những thứ hay lọt vào log: callback đăng nhập Google (`?state=…&code=…` nằm nguyên trong log truy cập
của uvicorn), tham số `token` trong URL, giá trị của biến môi trường secret trong đường dẫn, header Authorization và cookie
phiên. Ở mức DEBUG, mọi logger của app và thư viện đi qua cùng bộ che. Giá trị tổng hợp, sinh ngẫu nhiên mỗi lần chạy.
"""

import io
import json
import logging
import secrets
import sys
import threading
import time
from urllib.parse import quote

import httpx2
import pytest
import uvicorn

from api.main import create_app
from task_services.platform import PlatformServices
from template.repository import policy_repository
from test_effect_routing import CONFIG

pytestmark = pytest.mark.goal("B7")


@pytest.fixture
def served(engine, monkeypatch):
    """API thật trên cổng ngẫu nhiên; stderr của process là bộ đệm (nơi `configure_logging` ghi)."""
    values = {
        "OPENAI_API_KEY": f"sk-proj-{secrets.token_urlsafe(24)}",
        "CAI_WEB_MCP_SHARED_TOKEN": secrets.token_urlsafe(24),
        "CAI_META_MCP_SHARED_TOKEN": secrets.token_urlsafe(24),
    }
    for name, value in {"CAI_DEV_IDENTITY": "1", "CAI_ENV": "test", "CAI_CONFIG_DIR": str(CONFIG),
                        "CAI_LOG_FORMAT": "json", "CAI_LOG_LEVEL": "DEBUG", **values}.items():
        monkeypatch.setenv(name, value)
    stderr = io.StringIO()
    monkeypatch.setattr(sys, "stderr", stderr)
    app = create_app()
    app.state.services = PlatformServices(engine, policies=policy_repository(engine))
    # log_config=None: uvicorn không dựng lại logging (production: uvicorn dựng trước, `create_app` thay sau).
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_config=None, access_log=True,
                                           lifespan="on"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started:
        assert time.monotonic() < deadline, "uvicorn không khởi động"
        time.sleep(0.05)
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}", values, stderr
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        root = logging.getLogger()
        for handler in list(root.handlers):
            root.removeHandler(handler)


def test_api_logs_are_json_and_never_carry_secrets(served):
    base, values, stderr = served
    code, state, link_token = (f"4/0A{secrets.token_urlsafe(20)}", secrets.token_urlsafe(16),
                               secrets.token_urlsafe(16))
    session = secrets.token_urlsafe(24)
    with httpx2.Client(base_url=base, timeout=10, cookies={"cai_session": session}) as http:
        http.get("/api/v1/auth/google/callback", params={"state": state, "code": code})
        http.get("/api/v1/me", params={"token": link_token}, headers={"X-Dev-User": "user-b-desk-head"})
        http.get(f"/api/v1/agents/{values['CAI_WEB_MCP_SHARED_TOKEN']}",
                 headers={"X-Dev-User": "user-b-desk-head", "Authorization": f"Bearer {values['OPENAI_API_KEY']}"})
    time.sleep(0.2)  # log truy cập ghi sau khi response đã gửi

    lines = [line for line in stderr.getvalue().splitlines() if line.strip()]
    records = [json.loads(line) for line in lines]  # mọi dòng là JSON
    access = [record["message"] for record in records if record["logger"] == "uvicorn.access"]
    assert len(access) >= 3, lines
    callback = next(message for message in access if "/api/v1/auth/google/callback" in message)
    assert "state=[REDACTED]" in callback and "code=[REDACTED]" in callback
    assert any("token=[REDACTED]" in message for message in access)
    assert all(record["service"] == "api" for record in records)
    output = stderr.getvalue()
    for leaked in (code, quote(code, safe=""), state, link_token, session, *values.values()):
        assert leaked not in output
