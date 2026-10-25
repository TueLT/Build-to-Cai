"""Stack của eval (Spec 123 §2): cùng backend với E2E (`tools/e2e/start-backend.mjs`), DB và cổng riêng.

DB mặc định `cai_eval_e2e` (tên phải kết thúc bằng `_e2e`: bước dựng DB xóa sạch schema, từ chối DB khác), cổng API 8100,
fixture MCP 8865, MCP Google giả 8866, log ở `.local/evals/stack/backend.log`, nên chạy được song song với `npm run
test:e2e`. Model scripted đọc kịch bản gộp từ các ca; live (`CAI_E2E_LIVE_MODELS=1`) để worker dùng khóa provider của
tiến trình gọi.
"""

import json
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx

from evals.dataset import REPO_ROOT

DEFAULT_DATABASE_URL = "postgresql://cai:cai-local-only@127.0.0.1:5433/cai_eval_e2e"
STATE_DIR = REPO_ROOT / ".local" / "evals"
READY_TIMEOUT_SECONDS = 240


class StackError(RuntimeError):
    pass


class EvalStack:
    def __init__(self, *, script: dict[str, Any], live: bool, database_url: str | None = None, api_port: int = 8100,
                 mcp_port: int = 8865, google_port: int = 8866, state_dir: Path = STATE_DIR) -> None:
        self.api_port = api_port
        self._script = script
        self._live = live
        self._database_url = database_url or os.environ.get("CAI_EVAL_DATABASE_URL") or DEFAULT_DATABASE_URL
        self._mcp_port = mcp_port
        self._google_port = google_port
        self._state_dir = state_dir
        self._process: subprocess.Popen[bytes] | None = None

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.api_port}"

    @property
    def log_path(self) -> Path:
        return self._state_dir / "stack" / "backend.log"

    def __enter__(self) -> "EvalStack":
        script_dir = self._state_dir / "model-scripts"
        script_dir.mkdir(parents=True, exist_ok=True)
        for old in script_dir.glob("*.json"):
            old.unlink()
        (script_dir / "eval.json").write_text(json.dumps(self._script, ensure_ascii=False, indent=1), encoding="utf-8")
        env = {**os.environ,
               "CAI_E2E_DATABASE_URL": self._database_url,
               "CAI_E2E_API_PORT": str(self.api_port),
               "CAI_E2E_MCP_PORT": str(self._mcp_port),
               "CAI_E2E_GOOGLE_PORT": str(self._google_port),
               # Các server phụ còn lại cũng lệch 100 so với E2E (8768, 8770, 8767, 8771, 8772, 8779) để hai stack chạy
               # cùng lúc.
               "CAI_E2E_SIGNIN_PORT": str(self._google_port + 2),
               "CAI_E2E_META_PORT": str(self._google_port + 4),
               "CAI_E2E_PROVIDER_PORT": str(self._google_port + 1),
               "CAI_E2E_WEB_MCP_PORT": str(self._google_port + 7),
               "CAI_E2E_TIKTOK_PORT": str(self._google_port + 5),
               "CAI_E2E_GOOGLE_MARKETING_PORT": str(self._google_port + 6),
               "CAI_E2E_COMPUTER_SITE_PORT": str(self._google_port + 13),
               "CAI_E2E_MODEL_SCRIPT": str(script_dir),
               "CAI_E2E_STATE_DIR": str(self._state_dir / "stack"),
               "CAI_E2E_LIVE_MODELS": "1" if self._live else "0"}
        output = self._state_dir / "stack" / "start.log"
        output.parent.mkdir(parents=True, exist_ok=True)
        # Nhóm tiến trình riêng để dừng cả cây (node → uv → API, worker, fixture); Windows dùng taskkill /T.
        group = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt"
                 else {"start_new_session": True})
        with output.open("wb") as sink:
            self._process = subprocess.Popen(["node", str(REPO_ROOT / "tools" / "e2e" / "start-backend.mjs")],
                                             cwd=REPO_ROOT, env=env, stdout=sink, stderr=subprocess.STDOUT, **group)
        try:
            self._wait_ready(output)
        except BaseException:
            self.__exit__(None, None, None)
            raise
        return self

    def _wait_ready(self, output: Path) -> None:
        deadline = time.monotonic() + READY_TIMEOUT_SECONDS
        url = f"{self.base_url}/api/health"
        while time.monotonic() < deadline:
            if self._process is not None and self._process.poll() is not None:
                tail = output.read_text(encoding="utf-8", errors="replace")[-3000:]
                raise StackError(f"stack eval dừng khi khởi động (exit {self._process.returncode}):\n{tail}")
            try:
                if httpx.get(url, timeout=2).status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            time.sleep(0.5)
        raise StackError(f"stack eval không sẵn sàng sau {READY_TIMEOUT_SECONDS} giây (log: {self.log_path})")

    def __exit__(self, *_: Any) -> None:
        process, self._process = self._process, None
        if process is None or process.poll() is not None:
            return
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
            process.wait(timeout=20)
            return
        os.killpg(process.pid, signal.SIGTERM)
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=10)
