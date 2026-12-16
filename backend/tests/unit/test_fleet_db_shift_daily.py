"""Cron dời ngày (`tools/fleet_db/shift_daily.py`, `npm run fleet:db:shift-cron`): giờ chạy mỗi ngày, lần ghé tới và
checklist Drive (ghi khi CSV dời khác bản gốc, xóa khi tổng dời = 0, bỏ qua khi chưa có CSV danh mục). Không đụng DB."""

import argparse
import importlib
import json
from datetime import date, datetime, time, timedelta, timezone

import pytest

from tests.fleet_support import load_fleet_db_tools

load_fleet_db_tools()  # đưa tools/fleet_db vào sys.path (shift_daily import shift_dates → load_postgres)
shift_daily = importlib.import_module("shift_daily")

VN = timezone(timedelta(hours=7))
CALENDAR = ("ngay,thu,loai_ngay,su_kien,thoi_tiet_xau\n"
            "2026-09-26,6,cuoi_tuan,,0\n"
            "2026-09-29,2,su_kien,\"Sự kiện, tổng hợp\",1\n")
ORIGIN = date(2026, 9, 29)


def test_parse_at():
    assert shift_daily.parse_at("03:30") == time(3, 30)
    assert shift_daily.parse_at(" 4:05 ") == time(4, 5)
    for bad in ("3h30", "24:00", "03:30:00", ""):
        with pytest.raises(argparse.ArgumentTypeError):
            shift_daily.parse_at(bad)


def test_at_from_env_overrides_default(monkeypatch):
    monkeypatch.delenv(shift_daily.AT_ENV, raising=False)
    assert shift_daily.at_from_env() == time(3, 30)
    monkeypatch.setenv(shift_daily.AT_ENV, "04:15")
    assert shift_daily.at_from_env() == time(4, 15)


def test_next_run_same_day_before_at_else_next_day():
    at = time(3, 30)
    assert shift_daily.next_run(datetime(2026, 10, 13, 1, 0, tzinfo=VN), at) == \
        datetime(2026, 10, 13, 3, 30, tzinfo=VN)
    # Đúng bằng giờ chạy hoặc đã qua → ghé kế tiếp là ngày mai.
    assert shift_daily.next_run(datetime(2026, 10, 13, 3, 30, tzinfo=VN), at) == \
        datetime(2026, 10, 14, 3, 30, tzinfo=VN)
    assert shift_daily.next_run(datetime(2026, 10, 13, 23, 59, tzinfo=VN), at) == \
        datetime(2026, 10, 14, 3, 30, tzinfo=VN)


def test_checklist_written_when_shifted_differs_and_cleared_at_origin(tmp_path):
    source, target = tmp_path / "reference", tmp_path / "shifted"
    checklist = tmp_path / "needs-drive-upload.json"
    source.mkdir()
    (source / "raw__calendar.csv").write_bytes(CALENDAR.encode("utf-8"))
    (source / "raw__geo.csv").write_bytes("diem_id,ten\nD01,Điểm 1\n".encode("utf-8"))
    lines: list[str] = []
    shift_daily.write_upload_checklist(7, origin=ORIGIN, source=source, target=target, checklist=checklist,
                                       log=lines.append)
    payload = json.loads(checklist.read_text(encoding="utf-8"))
    assert payload["scenario_day"] == "2026-10-06" and payload["shifted_days_total"] == 7
    # File không có cột ngày không vào checklist.
    assert payload["files"] == [{"name": "raw__calendar.csv", "columns": ["ngay", "thu"],
                                 "path": str(target / "raw__calendar.csv")}]
    assert any("raw__calendar.csv" in line for line in lines)
    # Tổng dời = 0: CSV dời trùng bản gốc → xóa checklist đang có.
    shift_daily.write_upload_checklist(0, origin=ORIGIN, source=source, target=target, checklist=checklist,
                                       log=lines.append)
    assert not checklist.exists()


def test_checklist_skipped_without_reference_dir(tmp_path):
    checklist = tmp_path / "needs-drive-upload.json"
    lines: list[str] = []
    shift_daily.write_upload_checklist(3, origin=ORIGIN, source=tmp_path / "khong-co", target=tmp_path / "shifted",
                                       checklist=checklist, log=lines.append)
    assert not checklist.exists()
    assert any("bỏ qua checklist" in line for line in lines)
