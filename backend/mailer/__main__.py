"""Lệnh vận hành email (Spec 102 §6), chạy trong task `admin` hoặc local:

    python -m mailer send-test --to <địa chỉ> [--locale vi|en]   # gửi thẳng qua backend đang cấu hình, không qua outbox
    python -m mailer stats                                        # số email theo trạng thái
    python -m mailer requeue-dead [--org ORG] [--since-hours N]   # đưa email hỏng về hàng đợi sau khi sửa nguyên nhân

Không in thân email hay địa chỉ người nhận của outbox.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import uuid
from datetime import timedelta

from mailer.backends import EmailError, OutgoingEmail, backend_from_env
from mailer.outbox import check_address, requeue_dead, status_counts
from mailer.templates import render
from persistence.tenancy import system_entry


def _engine():
    # Spec 110: lệnh vận hành đọc/sửa outbox của mọi org bằng vai trò quản trị (`CAI_ADMIN_DATABASE_URL`).
    from persistence.db import create_admin_engine_from_env

    return create_admin_engine_from_env()


@system_entry("cli: outbox email của mọi org")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m mailer", description="Vận hành email (Spec 102).")
    commands = parser.add_subparsers(dest="command", required=True)
    test_cmd = commands.add_parser("send-test", help="gửi email thử qua backend đang cấu hình")
    test_cmd.add_argument("--to", required=True)
    test_cmd.add_argument("--locale", choices=["vi", "en"], default="vi")
    commands.add_parser("stats", help="số email theo trạng thái")
    requeue_cmd = commands.add_parser("requeue-dead", help="đưa email hỏng về hàng đợi")
    requeue_cmd.add_argument("--org")
    requeue_cmd.add_argument("--since-hours", type=float)
    args = parser.parse_args(argv)

    if args.command == "send-test":
        backend = backend_from_env()
        environment = os.environ.get("CAI_DEPLOYMENT_NAME") or "local"
        rendered = render("test_message", args.locale, {"environment": environment})
        email = OutgoingEmail(email_id=f"eml_test_{uuid.uuid4().hex}", to=check_address(args.to),
                              subject=rendered.subject, text=rendered.text, html=rendered.html, template="test_message")
        try:
            provider_id = backend.send(email)
        except EmailError as error:
            print(json.dumps({"ok": False, "backend": backend.name, "error": error.code}))
            return 1
        print(json.dumps({"ok": True, "backend": backend.name, "provider_message_id": provider_id}))
        return 0

    engine = _engine()
    try:
        if args.command == "stats":
            with engine.connect() as conn:
                print(json.dumps(status_counts(conn), sort_keys=True))
            return 0
        since = timedelta(hours=args.since_hours) if args.since_hours else None
        with engine.begin() as conn:
            count = requeue_dead(conn, org_id=args.org, since=since)
        print(json.dumps({"requeued": count}))
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    sys.exit(main())
