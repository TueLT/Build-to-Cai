"""Lệnh vận hành web push (Spec 168 §4):

    python -m notify vapid-keys   # in một cặp khóa VAPID mới để đặt vào secret của deployment

Khóa bí mật chỉ in ra stdout một lần; không ghi file. Đổi khóa làm mọi thiết bị đã đăng ký phải đăng ký lại (trình duyệt
gắn subscription với khóa công khai cũ).
"""

from __future__ import annotations

import argparse
import sys

from notify.push import generate_vapid_keys
from runtime_config import (
    VAPID_PRIVATE_KEY_ENV,
    VAPID_PUBLIC_KEY_ENV,
    VAPID_SUBJECT_ENV,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m notify", description="Vận hành web push (Spec 168).")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("vapid-keys", help="tạo một cặp khóa VAPID mới")
    parser.parse_args(argv)
    public, private = generate_vapid_keys()
    sys.stdout.write(f"{VAPID_PUBLIC_KEY_ENV}={public}\n{VAPID_PRIVATE_KEY_ENV}={private}\n"
                     f"{VAPID_SUBJECT_ENV}=mailto:<email liên hệ của đội vận hành>\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
