"""Bản dời của CSV danh mục ổn định (`tools/fleet_db/shift_dates.py`, `npm run fleet:db:shift-to-today`): ô ngày/giờ
dời đúng N ngày, `thu` của lịch tính lại theo ngày mới, `loai_ngay` và ô khác giữ nguyên, định dạng file (BOM, xuống
dòng, trích dẫn của csv.writer) như bộ sinh; N = 0 → nguyên byte."""

import importlib

from tests.fleet_support import load_fleet_db_tools

load_fleet_db_tools()  # đưa tools/fleet_db vào sys.path (shift_dates import load_postgres)
shift_dates = importlib.import_module("shift_dates")

CALENDAR = ("ngay,thu,loai_ngay,su_kien,thoi_tiet_xau\n"
            "2026-09-26,6,cuoi_tuan,,0\n"
            "2026-09-29,2,su_kien,\"Sự kiện, tổng hợp\",1\n")
LEGAL = ("vehicle_id,available_at,han_dang_kiem,so_phu_hieu,gsht_hoat_dong\n"
         "TX0001,2025-08-30 00:00:00,2026-08-25,PH0001,1\n")


def test_calendar_dates_move_and_weekday_is_recomputed():
    text, columns = shift_dates.shift_csv(CALENDAR, 7)
    assert columns == ["ngay", "thu"]
    assert text == ("ngay,thu,loai_ngay,su_kien,thoi_tiet_xau\n"
                    "2026-10-03,6,cuoi_tuan,,0\n"
                    "2026-10-06,2,su_kien,\"Sự kiện, tổng hợp\",1\n")
    # 2 ngày: thứ Bảy → thứ Hai (thu = 1), loai_ngay giữ giá trị bộ sinh.
    moved, _ = shift_dates.shift_csv(CALENDAR, 2)
    assert moved.splitlines()[1] == "2026-09-28,1,cuoi_tuan,,0"
    assert moved.splitlines()[2].startswith("2026-10-01,4,su_kien,")


def test_datetime_cells_keep_time_and_other_cells_stay():
    text, columns = shift_dates.shift_csv(LEGAL, -3)
    assert columns == ["available_at", "han_dang_kiem"]
    assert text.splitlines()[1] == "TX0001,2025-08-27 00:00:00,2026-08-22,PH0001,1"
    assert shift_dates.shift_cell("2026-02-30", 1) is None and shift_dates.shift_cell("29/09/2026", 1) is None


def test_reference_files_keep_bom_and_zero_shift_is_byte_identical(tmp_path):
    source, target = tmp_path / "reference", tmp_path / "shifted"
    source.mkdir()
    (source / "raw__calendar.csv").write_bytes(("﻿" + CALENDAR).encode("utf-8"))
    (source / "raw__geo.csv").write_bytes("﻿diem_id,ten\nD01,Điểm 1\n".encode("utf-8"))
    files = shift_dates.write_shifted_reference(source, target, 0)
    assert files == [("raw__calendar.csv", ["ngay", "thu"], False)]
    for name in ("raw__calendar.csv", "raw__geo.csv"):
        assert (target / name).read_bytes() == (source / name).read_bytes()
    files = shift_dates.write_shifted_reference(source, target, 7)
    assert files == [("raw__calendar.csv", ["ngay", "thu"], True)]
    assert (target / "raw__calendar.csv").read_bytes().startswith("﻿ngay,thu".encode("utf-8"))
    assert b"2026-10-06,2,su_kien" in (target / "raw__calendar.csv").read_bytes()
