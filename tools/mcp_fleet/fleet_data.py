"""Đọc mock data Green SM (CSV/Markdown theo layout của `npm run fleet:sync`) cho MCP server fleet và job KPI.

- Thư mục dữ liệu: `CAI_FLEET_DATA_DIR` (tương đối tính từ gốc repo), mặc định `.local/fleet_data`. Thiếu thư mục hoặc
  thiếu file bắt buộc → dùng bản seed đóng băng `tools/mcp_fleet/fixtures/seed` (ghi rõ nguồn đã dùng).
- Chế độ `drive` (đọc thẳng Drive, `drive_source.py`) dựng `Dataset` từ cùng nội dung file bằng `dataset_from_files`:
  cùng cách parse, cùng cách tính `version` (cùng nội dung → cùng version với bản đồng bộ).
- Thời gian trong dữ liệu là ISO 8601 không kèm múi giờ, mặc định giờ Việt Nam (UTC+7): đọc thành `datetime` naive,
  xuất ra kèm `+07:00`.
- Số: nhận cả dấu phẩy thập phân (`1,25`) do locale Sheets; ô không đọc được ghi vào `issues` (không đoán).
- Cột `lat`/`lon` của seed bị lỗi locale (mất dấu chấm thập phân, ví dụ `210.368`); không tool nào dùng tọa độ nên
  không sửa, chỉ báo trong `limitations` khi cần.

Module không import backend cAI và không gọi mạng.
"""

import csv
import hashlib
import io
import os
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
DATA_DIR_ENV = "CAI_FLEET_DATA_DIR"
DEFAULT_DATA_DIR = REPO_ROOT / ".local" / "fleet_data"
FIXTURE_DIR = HERE / "fixtures" / "seed"
TZ_SUFFIX = "+07:00"

# Tên bảng → đường dẫn tương đối (theo layout Drive: folder/<tên sheet>.csv).
TABLES = {
    "geo": "00_shared/geo.csv",
    "calendar": "00_shared/calendar.csv",
    "kpi_snapshot": "00_shared/kpi_snapshot.csv",
    "vehicle_master": "tinh_trang_xe/vehicle_master.csv",
    "thong_so_model": "tinh_trang_xe/thong_so_model.csv",
    "vehicle_status_log": "tinh_trang_xe/vehicle_status_log.csv",
    "vehicle_live_snapshot": "tinh_trang_xe/vehicle_live_snapshot.csv",
    "loi_ky_thuat": "tinh_trang_xe/loi_ky_thuat.csv",
    "bien_ban_giao_nhan": "tinh_trang_xe/bien_ban_giao_nhan.csv",
    "rules_lich_bao_duong": "tinh_trang_xe/rules_lich_bao_duong.csv",
    "lenh_sua_chua": "tinh_trang_xe/lenh_sua_chua.csv",
    "nang_luc_xuong": "tinh_trang_xe/nang_luc_xuong.csv",
    "ton_kho_phu_tung": "tinh_trang_xe/ton_kho_phu_tung.csv",
    "ho_so_phap_ly": "tinh_trang_xe/ho_so_phap_ly.csv",
    "suc_khoe_pin": "tinh_trang_xe/suc_khoe_pin.csv",
    "tram_sac": "ha_tang_sac/tram_sac.csv",
    "cong_sac": "ha_tang_sac/cong_sac.csv",
    "cong_sac_status_log": "ha_tang_sac/cong_sac_status_log.csv",
    "phien_sac": "ha_tang_sac/phien_sac.csv",
    "summary_tram_theo_gio": "ha_tang_sac/summary_tram_theo_gio.csv",
    "nhu_cau_theo_gio": "nhu_cau_khu_vuc/nhu_cau_theo_gio.csv",
    "tai_xe_san_sang": "nhu_cau_khu_vuc/tai_xe_san_sang.csv",
    "ke_hoach_phan_bo": "nhu_cau_khu_vuc/ke_hoach_phan_bo.csv",
    "rules_he_so_nhu_cau": "nhu_cau_khu_vuc/rules_he_so_nhu_cau.csv",
    "summary_cung_cau_ngay": "nhu_cau_khu_vuc/summary_cung_cau_ngay.csv",
    "quy_tac_canh_bao": "noti_bot/quy_tac_canh_bao.csv",
    "sim_tieu_chi_danh_gia": "orchestrator/sim_tieu_chi_danh_gia.csv",
}
DOCS = {
    "sim_tham_so_mo_phong": "orchestrator/sim_tham_so_mo_phong.md",
}
REQUIRED = tuple(TABLES.values()) + tuple(DOCS.values())

# Ca làm việc (spec v3 §5.2, definitions_kpi): sáng 06–14, chiều 14–22, đêm 22–06 (sang ngày sau).
SHIFTS = (("sang", 6), ("chieu", 14), ("dem", 22))
SHIFT_START = dict(SHIFTS)
SHIFT_ORDER = {name: index for index, (name, _) in enumerate(SHIFTS)}


class DataError(Exception):
    """Dữ liệu không đọc được (thiếu file, thiếu cột): lỗi kỹ thuật, tool trả status FAILED."""


# --- Parse giá trị ---

_TS_FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M")


def parse_ts(value: str) -> datetime | None:
    text = (value or "").strip()
    if not text:
        return None
    text = re.sub(r"(Z|[+-]\d{2}:?\d{2})$", "", text)  # dữ liệu mặc định UTC+7; bỏ hậu tố nếu có
    for fmt in _TS_FORMATS:
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f"thời điểm không hợp lệ: {value!r}")


def parse_date(value: str) -> date | None:
    text = (value or "").strip()
    if not text:
        return None
    return date.fromisoformat(text[:10])


def parse_num(value: str) -> float | None:
    """Số từ Sheets: nhận `1.25` và `1,25` (locale VN); rỗng → None; sai → ValueError."""
    text = (value or "").strip().replace(" ", "")
    if not text:
        return None
    if "," in text and "." not in text:
        text = text.replace(",", ".")
    return float(text)


def parse_bool(value: str) -> bool | None:
    text = (value or "").strip().lower()
    if not text:
        return None
    if text in {"true", "1", "yes", "x"}:
        return True
    if text in {"false", "0", "no"}:
        return False
    raise ValueError(f"giá trị bool không hợp lệ: {value!r}")


def iso(value: datetime | None) -> str | None:
    return None if value is None else value.strftime("%Y-%m-%dT%H:%M:%S") + TZ_SUFFIX


def round_half_up(value: float, digits: int = 0) -> float:
    quantum = Decimal(1).scaleb(-digits)
    result = Decimal(str(value)).quantize(quantum, rounding=ROUND_HALF_UP)
    return int(result) if digits == 0 else float(result)


def pct(numerator: float, denominator: float, digits: int = 1) -> float | None:
    return None if not denominator else round_half_up(100 * numerator / denominator, digits)


def split_pct(counts: list[int], digits: int = 1) -> list[float]:
    """Tỷ trọng % theo phương pháp phần dư lớn nhất: tổng luôn đúng 100 (khi tổng số > 0)."""
    total = sum(counts)
    if total == 0:
        return [0.0 for _ in counts]
    unit = 10 ** digits
    raw = [Decimal(count) * 100 * unit / total for count in counts]
    floors = [int(value) for value in raw]
    remaining = 100 * unit - sum(floors)
    order = sorted(range(len(counts)), key=lambda i: (-(raw[i] - floors[i]), i))
    for index in order[:remaining]:
        floors[index] += 1
    return [value / unit for value in floors]


def shift_of(moment: datetime) -> tuple[date, str]:
    """(ngày của ca, tên ca) chứa thời điểm: 00–06 thuộc ca đêm của ngày hôm trước."""
    if moment.hour < 6:
        return (moment - timedelta(days=1)).date(), "dem"
    return moment.date(), "sang" if moment.hour < 14 else "chieu" if moment.hour < 22 else "dem"


def shift_range(day: date, shift: str) -> tuple[datetime, datetime]:
    start = datetime.combine(day, datetime.min.time()).replace(hour=SHIFT_START[shift])
    return start, start + timedelta(hours=8)


def shift_hours(shift: str) -> list[int]:
    start = SHIFT_START[shift]
    return [(start + offset) % 24 for offset in range(8)]


def unescape_markdown(text: str) -> str:
    """Google Docs export Markdown thoát ký tự (`\\_`, `\\-`...); bỏ để đọc lại được."""
    return re.sub(r"\\([\\`*_{}\[\]()#+\-.!|<>=~])", r"\1", text)


# --- Dataset ---


@dataclass
class Dataset:
    """Một bộ dữ liệu cố định: tool tính trên đúng một Dataset suốt lượt gọi, không đổi sau khi tạo.

    `fetched_at` (chế độ drive): lần cuối đọc Drive thành công. `stale_note`: lần làm mới gần nhất lỗi, đang dùng bản
    cũ → contract thêm `limitations` và `quality_flag` ≥ `stale`."""
    root: Path | str
    source: str  # "sync" | "fixture" | "drive"
    version: str
    tables: dict[str, list[dict[str, str]]]
    docs: dict[str, str]
    notes: list[str] = field(default_factory=list)
    fetched_at: str | None = None
    stale_note: str | None = None
    _cache: dict[str, Any] = field(default_factory=dict, repr=False)

    def rows(self, name: str) -> list[dict[str, str]]:
        return self.tables[name]

    def cached(self, key: str, build):
        if key not in self._cache:
            self._cache[key] = build()
        return self._cache[key]


def _missing(root: Path) -> list[str]:
    return [rel for rel in REQUIRED if not (root / rel).is_file()]


def resolve_data_dir(explicit: str | Path | None = None) -> tuple[Path, str, list[str]]:
    """(thư mục, nguồn, ghi chú). `explicit` > env > `.local/fleet_data`; thiếu file → fixture seed."""
    notes: list[str] = []
    raw = str(explicit) if explicit else os.environ.get(DATA_DIR_ENV, "").strip()
    path = Path(raw) if raw else DEFAULT_DATA_DIR
    if not path.is_absolute():
        # Tương đối: theo thư mục người gọi lệnh (npm đặt INIT_CWD vì `uv --directory` đổi cwd), rồi theo gốc repo.
        bases = [Path(os.environ["INIT_CWD"])] if os.environ.get("INIT_CWD") else []
        path = next((base / path for base in [*bases, Path.cwd()] if (base / path).is_dir()), REPO_ROOT / path)
    if path.resolve() == FIXTURE_DIR.resolve():
        return FIXTURE_DIR, "fixture", notes
    if path.is_dir():
        missing = _missing(path)
        if not missing:
            return path, "sync", notes
        notes.append(f"{path} thiếu {len(missing)} file (ví dụ {missing[0]}); dùng bản seed đóng băng")
    else:
        notes.append(f"không có thư mục dữ liệu {path}; dùng bản seed đóng băng (chạy npm run fleet:sync)")
    return FIXTURE_DIR, "fixture", notes


def _parse_csv(rel: str, raw: bytes) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
    if reader.fieldnames is None:
        raise DataError(f"{rel}: file rỗng")
    return [{(key or "").strip(): (value or "").strip() for key, value in row.items() if key is not None}
            for row in reader if any((value or "").strip() for value in row.values() if isinstance(value, str))]


def signature(root: Path) -> tuple:
    items = []
    for rel in REQUIRED:
        stat = (root / rel).stat()
        items.append((rel, stat.st_mtime_ns, stat.st_size))
    return tuple(items)


def load_dataset(root: Path, source: str, notes: list[str] | None = None) -> Dataset:
    missing = _missing(root)
    if missing:
        raise DataError(f"thiếu file dữ liệu: {', '.join(missing)}")
    return dataset_from_files({rel: (root / rel).read_bytes() for rel in REQUIRED}, root, source, notes)


def dataset_from_files(files: dict[str, bytes], root: Path | str, source: str, notes: list[str] | None = None,
                       fetched_at: str | None = None) -> Dataset:
    """Dataset từ nội dung file theo đường dẫn tương đối (layout đồng bộ). Thiếu file / file không đọc được →
    DataError. `version` = hash nội dung các file bắt buộc: cùng nội dung → cùng version ở mọi nguồn."""
    missing = [rel for rel in REQUIRED if rel not in files]
    if missing:
        raise DataError(f"thiếu {len(missing)} file dữ liệu: {', '.join(missing[:3])}" + (" …" if len(missing) > 3 else ""))
    digest = hashlib.sha256()
    tables, docs = {}, {}
    try:
        for name, rel in sorted(TABLES.items()):
            digest.update(rel.encode() + b"\0" + files[rel])
            tables[name] = _parse_csv(rel, files[rel])
        for name, rel in sorted(DOCS.items()):
            digest.update(rel.encode() + b"\0" + files[rel])
            docs[name] = unescape_markdown(files[rel].decode("utf-8-sig"))
    except (UnicodeDecodeError, csv.Error) as error:
        raise DataError(f"không đọc được file dữ liệu: {error}") from None
    return Dataset(root=root, source=source, version=digest.hexdigest()[:12], tables=tables, docs=docs,
                   notes=list(notes or []), fetched_at=fetched_at)


class DatasetProvider:
    """Nạp lại dataset khi file đổi (sau `fleet:sync`) — kiểm bằng mtime/kích thước mỗi lần gọi."""

    def __init__(self, explicit: str | Path | None = None) -> None:
        self._explicit = explicit
        self._dataset: Dataset | None = None
        self._signature: tuple | None = None

    def get(self) -> Dataset:
        root, source, notes = resolve_data_dir(self._explicit)
        current = (str(root), signature(root))
        if self._dataset is None or current != self._signature:
            self._dataset = load_dataset(root, source, notes)
            self._signature = current
        return self._dataset


# --- Tra cứu dùng chung ---


def geo(ds: Dataset) -> dict[str, dict[str, str]]:
    return ds.cached("geo", lambda: {row["diem_id"]: row for row in ds.rows("geo")})


def diems_of_area(ds: Dataset) -> dict[str, list[str]]:
    def build():
        areas: dict[str, list[str]] = {}
        for diem_id, row in sorted(geo(ds).items()):
            areas.setdefault(row["khu_vuc_id"], []).append(diem_id)
        return areas
    return ds.cached("areas", build)


def vehicles(ds: Dataset) -> dict[str, dict[str, str]]:
    return ds.cached("vehicles", lambda: {row["vehicle_id"]: row for row in ds.rows("vehicle_master")})


def models(ds: Dataset) -> dict[str, dict[str, str]]:
    return ds.cached("models", lambda: {row["model"]: row for row in ds.rows("thong_so_model")})


def calendar(ds: Dataset) -> dict[date, dict[str, str]]:
    return ds.cached("calendar", lambda: {parse_date(row["ngay"]): row for row in ds.rows("calendar")})


@dataclass
class Scope:
    diems: list[str]
    label: str
    errors: list[dict[str, str]]


def resolve_scope(ds: Dataset, value: str) -> Scope:
    """`ALL`/rỗng → mọi điểm; `KVxx` → các điểm của khu vực; `Dxx` → điểm; nhiều mục cách nhau dấu phẩy."""
    tokens = [token.strip().upper() for token in re.split(r"[,;\s]+", value or "") if token.strip()]
    if not tokens or tokens == ["ALL"]:
        return Scope(sorted(geo(ds)), "ALL", [])
    areas, points = diems_of_area(ds), geo(ds)
    chosen: list[str] = []
    errors = []
    for token in tokens:
        if token in areas:
            chosen += areas[token]
        elif token in points:
            chosen.append(token)
        else:
            errors.append({"code": "unknown_scope", "value": token,
                           "message": f"không có khu vực/điểm {token}; dùng ALL, {', '.join(sorted(areas))} "
                                      f"hoặc mã điểm {', '.join(sorted(points))}"})
    return Scope(sorted(set(chosen)), ",".join(tokens), errors)


@dataclass
class Window:
    start: datetime
    end: datetime  # không gồm
    label: str

    def dates(self) -> list[date]:
        last = (self.end - timedelta(microseconds=1)).date()
        days, current = [], self.start.date()
        while current <= last:
            days.append(current)
            current += timedelta(days=1)
        return days

    def shifts(self) -> list[tuple[date, str]]:
        """Các (ngày, ca) giao với cửa sổ, theo thứ tự thời gian. Cửa sổ theo ngày (bắt đầu 00:00) không kéo theo ca
        đêm của hôm trước."""
        found = []
        day = self.start.date() - timedelta(days=1)
        midnight = self.start.time() == datetime.min.time()
        while day <= self.end.date():
            for shift, _ in SHIFTS:
                start, end = shift_range(day, shift)
                if start < self.end and end > self.start and not (midnight and start < self.start):
                    found.append((day, shift))
            day += timedelta(days=1)
        return found


_DATE = r"\d{4}-\d{2}-\d{2}"
_DT = rf"{_DATE}[T ]\d{{2}}:\d{{2}}"


def parse_window(value: str) -> Window:
    """`YYYY-MM-DD` (cả ngày) · `YYYY-MM-DD/YYYY-MM-DD` (gồm hai đầu) · `<datetime>/<datetime>` (ISO, giờ VN)
    · `YYYY-MM-DD sang|chieu|dem` (một ca). Sai dạng → ValueError có hướng dẫn."""
    text = (value or "").strip()
    match = re.fullmatch(rf"({_DATE})[ T:_-]*(sang|chieu|dem)", text)
    if match:
        start, end = shift_range(date.fromisoformat(match.group(1)), match.group(2))
        return Window(start, end, f"{match.group(1)} {match.group(2)}")
    if re.fullmatch(_DATE, text):
        start = datetime.combine(date.fromisoformat(text), datetime.min.time())
        return Window(start, start + timedelta(days=1), text)
    match = re.fullmatch(rf"({_DATE})\s*/\s*({_DATE})", text)
    if match:
        first, last = date.fromisoformat(match.group(1)), date.fromisoformat(match.group(2))
        if last < first:
            raise ValueError("ngày cuối trước ngày đầu")
        start = datetime.combine(first, datetime.min.time())
        return Window(start, datetime.combine(last + timedelta(days=1), datetime.min.time()), f"{first}/{last}")
    match = re.fullmatch(rf"({_DT}(?::\d{{2}})?)\s*/\s*({_DT}(?::\d{{2}})?)", text)
    if match:
        start, end = parse_ts(match.group(1)), parse_ts(match.group(2))
        if end <= start:
            raise ValueError("thời điểm kết thúc phải sau thời điểm bắt đầu")
        return Window(start, end, f"{iso(start)}/{iso(end)}")
    raise ValueError("window phải có dạng YYYY-MM-DD, YYYY-MM-DD/YYYY-MM-DD, "
                     "YYYY-MM-DDTHH:MM/YYYY-MM-DDTHH:MM hoặc 'YYYY-MM-DD sang|chieu|dem'")


def demand_factor(ds: Dataset, day: date, hours: list[int], day_type: str | None = None) -> tuple[float, str]:
    """Hệ số nhu cầu (rules_he_so_nhu_cau) cho một ngày và các giờ: lấy hệ số LỚN NHẤT trong các dòng áp dụng.

    Dòng `loai_ngay = su_kien` áp cho ngày có cột `su_kien` trong calendar, chỉ trong `khung_gio`. Dòng khác khớp
    `loai_ngay` + `thoi_tiet_xau`. Không có ngày trong calendar → ValueError.
    """
    row = calendar(ds).get(day)
    if row is None and day_type is None:
        raise ValueError(f"calendar không có ngày {day}")
    kind = day_type or row["loai_ngay"]
    bad_weather = bool(parse_bool(row["thoi_tiet_xau"])) if row else False
    has_event = bool(row and row.get("su_kien")) or day_type == "su_kien"
    best, basis = None, ""
    for rule in ds.rows("rules_he_so_nhu_cau"):
        factor = parse_num(rule["he_so"])
        if factor is None:
            continue
        window = rule["khung_gio"].strip()
        if window and window != "tat_ca":
            low, high = (int(part) for part in window.split("-"))
            applies_hours = any(low <= hour <= high for hour in hours)
        else:
            applies_hours = True
        if rule["loai_ngay"] == "su_kien":
            applies = has_event and applies_hours
        else:
            applies = (rule["loai_ngay"] == kind and bool(parse_bool(rule["thoi_tiet_xau"])) == bad_weather
                       and applies_hours)
        if applies and (best is None or factor > best):
            best, basis = factor, f"{rule['loai_ngay']}/thoi_tiet_xau={rule['thoi_tiet_xau']}/{window or 'tat_ca'}"
    if best is None:
        return 1.0, "không có dòng hệ số khớp → 1.0"
    return best, basis
