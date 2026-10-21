"""Nhịp sống của worker cho health check của ECS (Spec 103 §4).

Vòng worker ghi thời điểm vào `CAI_WORKER_HEARTBEAT_FILE` mỗi lượt; `python -m observability.heartbeat check` trả mã 0
khi file mới hơn `CAI_WORKER_HEARTBEAT_MAX_AGE_SECONDS` (mặc định 300 giây — một lượt agent dài vẫn ghi giữa các
bước), ngược lại 1 để ECS thay task treo. Không đặt biến thì không ghi gì (local).
"""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

FILE_ENV = "CAI_WORKER_HEARTBEAT_FILE"
MAX_AGE_ENV = "CAI_WORKER_HEARTBEAT_MAX_AGE_SECONDS"
DEFAULT_MAX_AGE = 300.0


def beat(environ=None) -> None:
    path = (environ or os.environ).get(FILE_ENV)
    if not path:
        return
    target = Path(path)
    temp = target.with_name(f".{target.name}.tmp")
    temp.write_text(f"{time.time():.3f}\n")
    os.replace(temp, target)


def is_fresh(environ=None, *, now: float | None = None) -> bool:
    source = environ or os.environ
    path = source.get(FILE_ENV)
    if not path:
        return False
    try:
        stamp = float(Path(path).read_text().strip())
        max_age = float(source.get(MAX_AGE_ENV, DEFAULT_MAX_AGE))
    except (OSError, ValueError):
        return False
    return (now if now is not None else time.time()) - stamp <= max_age


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args != ["check"]:
        print("cách dùng: python -m observability.heartbeat check", file=sys.stderr)
        return 2
    return 0 if is_fresh() else 1


if __name__ == "__main__":
    sys.exit(main())
