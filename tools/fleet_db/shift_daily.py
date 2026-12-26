"""Cron dời ngày DB mock đội xe: `npm run fleet:db:shift-cron` — mỗi ngày tự đưa ngày tình huống về hôm nay.

- Chạy dài (mặc định): đến giờ cấu hình (`--at HH:MM` hoặc `CAI_FLEET_DB_SHIFT_AT`, mặc định 03:30 giờ Việt Nam) gọi
  `shift_dates` ở chế độ `--yes` (ngày tình huống = hôm nay; đã ở hôm nay thì không đổi gì — xem `shift_dates.py`).
  Đặt giờ ngoài khung demo: dời cần khóa ACCESS EXCLUSIVE (~4 s slice, bộ đủ ước 1–1,5 phút), lời gọi tool fleet-db
  trong lúc dời có thể lỗi.
- `--once`: chạy một lần rồi thoát, cho crontab/systemd timer.
- Lỗi tạm thời (mất khóa, mất kết nối) thử lại tối đa `--retries` lần, cách nhau `--retry-delay` giây; hết lượt thì
  chờ ghé kế tiếp (`--once`: thoát mã 1).
- Sau mỗi lượt dời thành công: ghi checklist các CSV cần tải đè lên Google Sheet cùng tên trên Drive vào
  `CAI_FLEET_DB_UPLOAD_CHECKLIST_FILE` (mặc định `.local/fleet_db/needs-drive-upload.json`; cron không tự upload
  Drive). Tổng dời = 0 (dữ liệu ở ngày gốc, CSV dời trùng bản gốc) → xóa checklist nếu có.

Biến môi trường như `shift_dates.py` (`CAI_FLEET_DB_ADMIN_URL`, `CAI_FLEET_DB_NAME`…); npm script nạp `.env`
(`--env-file`) nên chạy nền được mà không cần export tay.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import shift_dates  # noqa: E402 — module cùng thư mục
from load_postgres import (  # noqa: E402 — module cùng thư mục
    REPO_ROOT, FleetDbError, _resolve, admin_url, connect, db_name, reference_path, with_database,
)

VN = timezone(timedelta(hours=7))
DEFAULT_AT = "03:30"
AT_ENV = "CAI_FLEET_DB_SHIFT_AT"
CHECKLIST_ENV = "CAI_FLEET_DB_UPLOAD_CHECKLIST_FILE"
DEFAULT_CHECKLIST = REPO_ROOT / ".local" / "fleet_db" / "needs-drive-upload.json"
AT_CELL = re.compile(r"^(\d{1,2}):(\d{2})$")


def parse_at(value: str) -> time:
    """`HH:MM` (1–2 chữ số giờ) → giờ chạy mỗi ngày."""
    match = AT_CELL.match(value.strip())
    if not match:
        raise argparse.ArgumentTypeError(f"giờ phải dạng HH:MM (00:00–23:59), nhận {value!r}")
    try:
        return time(int(match.group(1)), int(match.group(2)))
    except ValueError:
        raise argparse.ArgumentTypeError(f"giờ phải dạng HH:MM (00:00–23:59), nhận {value!r}") from None


def at_from_env() -> time:
    return parse_at(os.environ.get(AT_ENV, "").strip() or DEFAULT_AT)


def checklist_path() -> Path:
    raw = os.environ.get(CHECKLIST_ENV, "").strip()
    return _resolve(raw) if raw else DEFAULT_CHECKLIST


def next_run(now: datetime, at: time) -> datetime:
    """Lần ghé tiếp theo của giờ `at` (giờ VN) sau `now`; đúng bằng `at` thì ghé kế tiếp là ngày mai."""
    candidate = now.replace(hour=at.hour, minute=at.minute, second=0, microsecond=0)
    return candidate + timedelta(days=1) if candidate <= now else candidate


def current_total() -> int:
    """Tổng số ngày dữ liệu đang dời so với bộ sinh (đọc `sim.dataset_shift`)."""
    with connect(with_database(admin_url(), db_name())) as conn:
        _, total = shift_dates.shift_state(conn, shift_dates.origin_day())
    return total


def _display(path: Path) -> Path:
    try:
        return path.relative_to(REPO_ROOT)
    except ValueError:
        return path


def write_upload_checklist(total: int, *, origin: date, source: Path, target: Path, checklist: Path,
                           log=print) -> None:
    """Checklist CSV cần tải đè lên Drive (nội dung dời khác bản gốc); tổng dời = 0 → xóa checklist nếu có."""
    if not source.is_dir():
        log(f"không có {source}: bỏ qua checklist Drive (chạy setup bộ đủ để có CSV)")
        return
    files = shift_dates.write_shifted_reference(source, target, total, write=False)
    pending = [{"name": name, "columns": list(columns), "path": str(_display(target / name))}
               for name, columns, changed in files if changed]
    if not pending:
        if checklist.is_file():
            checklist.unlink()
            log(f"dữ liệu ở ngày gốc, CSV dời trùng bản gốc: đã xóa checklist {checklist}")
        else:
            log("không có CSV nào khác bản gốc: không cần tải đè lên Drive")
        return
    payload = {
        "updated_at": datetime.now(VN).isoformat(timespec="seconds"),
        "scenario_day": (origin + timedelta(days=total)).isoformat(),
        "shifted_days_total": total,
        "files": pending,
        "note": "Tải đè từng file lên Google Sheet cùng tên trên Drive của org (File › Nhập › Thay thế trang tính); "
                "xóa file checklist này sau khi tải xong. Cron dời ngày không tự upload Drive.",
    }
    checklist.parent.mkdir(parents=True, exist_ok=True)
    checklist.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    log(f"đã ghi checklist {checklist}: {len(pending)} file cần tải đè lên Drive "
        f"({', '.join(item['name'] for item in pending)})")


def shift_now(lock_timeout: float, retries: int, retry_delay: float, log=print) -> bool:
    """Chạy `shift-to-today --yes`, thử lại khi lỗi; True nếu thành công (kể cả đã ở hôm nay)."""
    attempts = 1 + max(retries, 0)
    for attempt in range(1, attempts + 1):
        if attempt > 1:
            log(f"thử lại lần {attempt}/{attempts} sau {retry_delay:g} s")
            time.sleep(retry_delay)
        if shift_dates.main(["--yes", "--lock-timeout", str(lock_timeout)]) == 0:
            return True
        log("dời ngày thất bại")
    return False


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Cron dời ngày DB mock đội xe: ngày tình huống = hôm nay mỗi ngày")
    parser.add_argument("--once", action="store_true", help="chạy một lần rồi thoát (cho crontab/systemd timer)")
    parser.add_argument("--at", type=parse_at, default=None, metavar="GIỜ",
                        help=f"giờ chạy mỗi ngày giờ VN (mặc định {DEFAULT_AT} hoặc biến {AT_ENV})")
    parser.add_argument("--retries", type=int, default=2, metavar="N", help="số lần thử lại khi lỗi (mặc định 2)")
    parser.add_argument("--retry-delay", type=float, default=300.0, metavar="GIÂY",
                        help="nghỉ giữa hai lần thử (mặc định 300 s)")
    parser.add_argument("--lock-timeout", type=float, default=10.0, metavar="GIÂY",
                        help="chờ khóa bảng tối đa mỗi lần dời (mặc định 10 s, như shift-to-today)")
    args = parser.parse_args(argv)
    at = args.at or at_from_env()
    checklist = checklist_path()
    log = lambda message: print(f"[fleet-cron] {message}", flush=True)  # noqa: E731 — log một dòng có tiền tố

    def after_shift() -> None:
        try:
            write_upload_checklist(current_total(), origin=shift_dates.origin_day(), source=reference_path(),
                                   target=shift_dates.shifted_reference_path(), checklist=checklist, log=log)
        except FleetDbError as error:
            log(f"không ghi được checklist Drive: {error}")

    if args.once:
        log("dời ngày một lần (ngày tình huống → hôm nay, giờ VN)")
        if not shift_now(args.lock_timeout, args.retries, args.retry_delay, log):
            return 1
        after_shift()
        return 0
    log(f"cron dời ngày mỗi ngày lúc {at:%H:%M} giờ VN; tắt bằng Ctrl+C")
    try:
        while True:
            moment = next_run(datetime.now(VN), at)
            log(f"lần dời tới: {moment:%d/%m/%Y %H:%M} giờ VN")
            time.sleep(max((moment - datetime.now(VN)).total_seconds(), 0.0))
            if shift_now(args.lock_timeout, args.retries, args.retry_delay, log):
                after_shift()
    except KeyboardInterrupt:
        log("dừng cron")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
