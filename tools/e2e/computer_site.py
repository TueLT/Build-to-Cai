"""Site fixture của máy tính agent cho E2E (Spec 170–172, journey J8): cùng site tổng hợp mà pytest dùng
(`backend/tests/computer_support.py`: đăng nhập có cookie, form liên hệ, trang tấn công), chạy trên loopback ở cổng cố
định để kịch bản model (`tests/e2e/model-scripts/computer.json`) mở được địa chỉ của nó.

Gọi từ `tools/e2e/start-backend.mjs`: `uv run --directory backend python ../tools/e2e/computer_site.py --port 8779`.
Test đọc nhật ký request qua `GET /_requests` và làm hết hạn phiên đăng nhập của site qua `POST /_expire`.
"""

import argparse
import signal
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))

from tests.computer_support import start_site  # noqa: E402 — phải chèn backend vào sys.path trước


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8779)
    args = parser.parse_args()
    site = start_site(args.port)
    print(f"site fixture máy tính agent: {site.url}", flush=True)
    stop = threading.Event()
    for name in ("SIGINT", "SIGTERM"):
        signal.signal(getattr(signal, name), lambda *_: stop.set())
    stop.wait()
    site.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
