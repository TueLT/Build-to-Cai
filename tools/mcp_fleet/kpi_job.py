"""Job tính KPI đầu ca (spec v3 §1.4, §5.2): đọc log trạng thái xe + cung–cầu tổng hợp, tính `kpi_snapshot`.

Code tất định, không agent nào ghi `kpi_snapshot`. Trạng thái xe tại đầu ca lấy theo thứ tự ưu tiên §5.1 từ
`vehicle_status_log` + hồ sơ pháp lý (như định nghĩa KPI: "sinh ra từ vehicle_status_log và summary cung–cầu"); job
KHÔNG dùng snapshot telematics nên xe có dữ liệu live cũ vẫn tính theo log (khác `get_vehicle_snapshot`, nơi xe đó là
CHUA_RO). `ty_le_dap_ung_nhu_cau` lấy từ `summary_cung_cau_ngay` của cùng điểm × ngày × ca.

Mặc định chỉ KIỂM (`--check`): tính lại tại các mốc đã có trong `kpi_snapshot` và in chênh lệch, không ghi gì. `--write`
ghi `00_shared/kpi_snapshot.csv` mới vào thư mục dữ liệu đồng bộ (từ chối ghi vào bản seed đóng băng).

Job luôn đọc thư mục local (bản đồng bộ, hoặc seed), kể cả khi server chạy nguồn `drive` (`CAI_FLEET_DATA_SOURCE`):
ở chế độ đó server đọc `kpi_snapshot` từ sheet trên Drive, nên kiểm với bản Drive hiện tại bằng `npm run fleet:sync`
rồi `npm run fleet:kpi`; `--write` chỉ ghi file local, muốn server thấy thì cập nhật sheet `kpi_snapshot` trên Drive.

Chạy: `npm run fleet:kpi [-- --write] [--at 2026-12-28T06:00 ...] [--data-dir <dir>]`.
"""

import argparse
import csv
import io
import os
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fleet_data import (  # noqa: E402
    FIXTURE_DIR, SHIFT_START, DataError, Dataset, load_dataset, parse_date, parse_num, parse_ts, resolve_data_dir,
    round_half_up, shift_of, vehicles,
)
from fleet_rules import vehicle_state  # noqa: E402

KPIS = ("ty_le_san_sang", "so_xe_san_sang", "so_xe_sua_chua", "so_xe_cho_phu_tung", "so_xe_bao_duong",
        "so_xe_cho_sac", "so_xe_khoa_phap_ly", "ty_le_dap_ung_nhu_cau")
KPI_FILE = "00_shared/kpi_snapshot.csv"


def compute(ds: Dataset, moments: list[datetime]) -> list[dict[str, str]]:
    """Dòng kpi_snapshot (ts, diem_id, ca, kpi, gia_tri) cho từng mốc × điểm; gia_tri tỷ lệ làm tròn nửa lên (%)."""
    summary = {(row["diem_id"], parse_date(row["ngay"]), row["ca"]): row for row in ds.rows("summary_cung_cau_ngay")}
    fleet = vehicles(ds)
    points = sorted({row["diem_id"] for row in ds.rows("geo")})
    rows = []
    for moment in sorted(moments):
        day, shift = shift_of(moment)
        states = [vehicle_state(ds, vid, moment, use_telematics=False) for vid in sorted(fleet)]
        for diem in points:
            members = [s for s in states if s.diem_goc == diem]
            counted = [s for s in members if not s.excluded]
            values: dict[str, float | None] = {
                "ty_le_san_sang": (round_half_up(100 * sum(s.ready for s in counted) / len(counted)) if counted else None),
                "so_xe_san_sang": sum(s.state in {"SAN_SANG", "DANG_CHAY"} for s in members),
                "so_xe_sua_chua": sum(s.state == "SUA_CHUA" for s in members),
                "so_xe_cho_phu_tung": sum(s.state == "SUA_CHUA" and s.sub_state == "cho_phu_tung" for s in members),
                "so_xe_bao_duong": sum(s.state == "BAO_DUONG" for s in members),
                "so_xe_cho_sac": sum(s.state == "CHO_SAC" for s in members),
                "so_xe_khoa_phap_ly": sum(s.state == "KHOA_PHAP_LY" for s in members),
                "ty_le_dap_ung_nhu_cau": None,
            }
            record = summary.get((diem, day, shift))
            if record is not None:
                trips = parse_num(record["so_chuyen"]) or 0
                fails = parse_num(record["so_yeu_cau_that_bai"]) or 0
                if trips + fails:
                    values["ty_le_dap_ung_nhu_cau"] = round_half_up(100 * trips / (trips + fails))
            for kpi in KPIS:
                if values[kpi] is None:
                    continue
                rows.append({"ts": moment.strftime("%Y-%m-%d %H:%M"), "diem_id": diem, "ca": shift, "kpi": kpi,
                             "gia_tri": str(int(values[kpi]))})
    return rows


def default_moments(ds: Dataset) -> list[datetime]:
    """Mốc đã có trong kpi_snapshot; không có thì đầu mọi ca của các ngày trong summary_cung_cau_ngay."""
    existing = sorted({parse_ts(row["ts"]) for row in ds.rows("kpi_snapshot")})
    if existing:
        return existing
    days = sorted({parse_date(row["ngay"]) for row in ds.rows("summary_cung_cau_ngay")})
    return [datetime.combine(day, datetime.min.time()).replace(hour=hour) for day in days
            for hour in SHIFT_START.values()]


def compare(ds: Dataset, computed: list[dict[str, str]]) -> dict[str, list]:
    """So với kpi_snapshot hiện có: khớp, lệch, chỉ có ở một bên (theo khóa ts|diem|kpi)."""
    def key(row):
        return f"{parse_ts(row['ts']):%Y-%m-%d %H:%M}|{row['diem_id']}|{row['kpi']}"
    existing = {key(row): row for row in ds.rows("kpi_snapshot")}
    fresh = {key(row): row for row in computed}
    matched, differ, missing, extra = [], [], [], []
    for name, row in sorted(existing.items()):
        if name not in fresh:
            missing.append(name)
            continue
        old, new = parse_num(row["gia_tri"]), parse_num(fresh[name]["gia_tri"])
        (matched if old == new else differ).append((name, old, new))
    extra = sorted(set(fresh) - set(existing))
    return {"matched": matched, "differ": differ, "missing_in_job": missing, "only_in_job": extra}


def to_csv(rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=["ts", "diem_id", "ca", "kpi", "gia_tri"], lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Tính kpi_snapshot từ log trạng thái + cung–cầu (mặc định chỉ kiểm)")
    parser.add_argument("--data-dir", help="thư mục dữ liệu (mặc định CAI_FLEET_DATA_DIR hoặc .local/fleet_data)")
    parser.add_argument("--at", action="append", default=[], help="mốc đầu ca ISO giờ VN (lặp được); mặc định = mốc "
                                                                   "đang có trong kpi_snapshot")
    parser.add_argument("--write", action="store_true", help="ghi 00_shared/kpi_snapshot.csv mới vào thư mục dữ liệu")
    args = parser.parse_args(argv)
    root, source, notes = resolve_data_dir(args.data_dir)
    if os.environ.get("CAI_FLEET_DATA_SOURCE", "").strip().lower() == "drive":
        notes.append("CAI_FLEET_DATA_SOURCE=drive: job đọc thư mục local, không đọc Drive (chạy npm run fleet:sync trước "
                     "để kiểm bản Drive hiện tại); --write không đổi dữ liệu server drive đang đọc")
    for note in notes:
        print(f"[fleet-kpi] {note}", file=sys.stderr)
    try:
        ds = load_dataset(root, source, notes)
    except DataError as error:
        print(f"[fleet-kpi] lỗi: {error}", file=sys.stderr)
        return 1
    moments = [parse_ts(value) for value in args.at] or default_moments(ds)
    rows = compute(ds, moments)
    report = compare(ds, rows)
    print(f"[fleet-kpi] dữ liệu {source} ({root}), {len(moments)} mốc, {len(rows)} dòng KPI tính được")
    print(f"[fleet-kpi] so với kpi_snapshot hiện có: khớp {len(report['matched'])}, lệch {len(report['differ'])}, "
          f"thiếu trong job {len(report['missing_in_job'])}, KPI job có mà snapshot không có {len(report['only_in_job'])}")
    for name, old, new in report["differ"]:
        print(f"  LỆCH {name}: snapshot={old} job={new}")
    for name in report["missing_in_job"]:
        print(f"  THIẾU {name}")
    if args.write:
        if root.resolve() == FIXTURE_DIR.resolve():
            print("[fleet-kpi] từ chối ghi vào bản seed đóng băng; chạy npm run fleet:sync trước", file=sys.stderr)
            return 1
        (root / KPI_FILE).write_text(to_csv(rows), encoding="utf-8")
        print(f"[fleet-kpi] đã ghi {root / KPI_FILE}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
