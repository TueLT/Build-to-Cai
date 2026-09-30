"""Đồng hồ mô phỏng của DB mock đội xe (Spec 028 §2): `npm run fleet:clock -- <lệnh>`.

- `--real`                         chạy theo giờ thật.
- `--freeze "2026-09-29 06:00"`    đóng băng ở một mốc (giờ Việt Nam).
- `--speed 60 [--from "…"]`        tua nhanh: 1 giây thật = 60 giây mô phỏng, bắt đầu từ `--from` (giờ VN) hoặc từ giờ
                                   mô phỏng hiện tại.
- `--status`                       in trạng thái (mặc định khi không có lệnh).

Giờ nhập ở CLI là giờ Việt Nam, lưu `timestamptz`. Mốc không được vượt hết dữ liệu (D+92, `sim.clock_control.data_end`);
khi real/tua nhanh chạy quá mốc đó, đồng hồ dừng ở `data_end` và `--status`/tool fleet-db báo đã chạm trần.
Kết nối bằng user `fleet_login_test` (role `fleet_test`, được sửa đồng hồ) trong `.local/fleet_db/credentials.env`
do `npm run fleet:db:setup` sinh. Đổi đồng hồ cũng xóa `sim.sim_clock.frozen_at` (mốc test của team AI) để không có hai
nguồn đồng hồ cùng lúc.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from load_postgres import (  # noqa: E402 — module cùng thư mục
    LOGINS, FleetDbError, clock_line, connect, credentials_path, read_env_file,
)

VN = timezone(timedelta(hours=7))
MAX_SPEED = 3600.0


def parse_vn(value: str) -> datetime:
    """`YYYY-MM-DD HH:MM[:SS]` hoặc `YYYY-MM-DDTHH:MM` (giờ Việt Nam) → datetime có múi giờ."""
    text = value.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).replace(tzinfo=VN)
        except ValueError:
            continue
    raise FleetDbError(f"mốc thời gian phải dạng 'YYYY-MM-DD HH:MM' (giờ VN), nhận {value!r}")


def test_url() -> str:
    env_name = LOGINS["fleet_test"][1]
    url = read_env_file(credentials_path()).get(env_name)
    if not url:
        raise FleetDbError(f"không có {env_name} trong {credentials_path()}: chạy `npm run fleet:db:setup` trước")
    return url


def data_end(conn) -> datetime | None:
    return conn.execute("SELECT data_end FROM sim.clock_control WHERE id").fetchone()[0]


def check_within(conn, moment: datetime) -> None:
    end = data_end(conn)
    if end is not None and moment > end:
        raise FleetDbError(f"mốc {moment.astimezone(VN):%Y-%m-%d %H:%M} vượt hết dữ liệu "
                           f"({end.astimezone(VN):%Y-%m-%d %H:%M} giờ VN, D+92)")


def apply(conn, args: argparse.Namespace) -> None:
    if args.real:
        conn.execute("UPDATE sim.clock_control SET mode = 'real', frozen_at = NULL, anchor_sim = NULL, "
                     "anchor_wall = NULL, speed = NULL, updated_at = now() WHERE id")
    elif args.freeze:
        moment = parse_vn(args.freeze)
        check_within(conn, moment)
        conn.execute("UPDATE sim.clock_control SET mode = 'frozen', frozen_at = %s, anchor_sim = NULL, "
                     "anchor_wall = NULL, speed = NULL, updated_at = now() WHERE id", (moment,))
    elif args.speed is not None:
        if not 0 < args.speed <= MAX_SPEED:
            raise FleetDbError(f"--speed phải trong (0, {MAX_SPEED:g}]")
        start = parse_vn(args.start) if args.start else conn.execute("SELECT sim.sim_now()").fetchone()[0]
        check_within(conn, start)
        conn.execute("UPDATE sim.clock_control SET mode = 'accelerated', frozen_at = NULL, anchor_sim = %s, "
                     "anchor_wall = now(), speed = %s, updated_at = now() WHERE id", (start, args.speed))
    else:
        return
    conn.execute("UPDATE sim.sim_clock SET frozen_at = NULL, updated_at = now() WHERE id AND frozen_at IS NOT NULL")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Đồng hồ mô phỏng của DB mock đội xe (giờ Việt Nam)")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--real", action="store_true", help="chạy theo giờ thật")
    mode.add_argument("--freeze", metavar="MỐC", help='đóng băng ở mốc "YYYY-MM-DD HH:MM" (giờ VN)')
    mode.add_argument("--speed", type=float, metavar="N", help="tua nhanh N lần")
    mode.add_argument("--status", action="store_true", help="in trạng thái đồng hồ")
    parser.add_argument("--from", dest="start", metavar="MỐC", help="mốc bắt đầu khi tua nhanh (giờ VN)")
    args = parser.parse_args(argv)
    if args.start and args.speed is None:
        parser.error("--from chỉ dùng cùng --speed")
    try:
        with connect(test_url()) as conn:
            apply(conn, args)
            conn.commit()
            print(f"[fleet-clock] {clock_line(conn)}")
    except FleetDbError as error:
        print(f"[fleet-clock] LỖI: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
