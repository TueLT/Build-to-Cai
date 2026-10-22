"""Lịch của routine (Spec 165 §1): bốn dạng, cùng múi giờ IANA của routine. Module thuần (không DB).

- `daily`: một hoặc nhiều giờ trong ngày (`schedule` "08:00" hoặc "08:00,12:00,17:00", tối đa `MAX_TIMES_PER_DAY`), lọc
  theo `weekdays` (ISO 1 = thứ Hai … 7 = Chủ nhật; None = mọi ngày).
- `hourly`: mỗi `every_hours` giờ (1–12) từ `schedule` (giờ bắt đầu) tới `until_time` (giờ cuối, None = hết ngày), lọc theo
  `weekdays`. Đếm lại từ giờ bắt đầu mỗi ngày (như cron `0 8-18/2 * * *`); không có dạng dưới một giờ.
- `monthly`: ngày `month_day` (1–31) lúc `schedule`; tháng ngắn hơn chạy ngày cuối tháng.
- `once`: một lần vào ngày `run_on` lúc `schedule`.

Dạng lặp có thể có `ends_on` (ngày cuối, theo múi giờ của routine). `next_after` trả None khi không còn lần chạy nào: routine
thành Đã xong (`completed`). Giờ không tồn tại vì đổi giờ mùa hè được `zoneinfo` dời theo quy tắc PEP 495 (fold=0).
"""

import calendar
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

Frequency = Literal["daily", "hourly", "monthly", "once"]
FREQUENCIES: tuple[Frequency, ...] = ("daily", "hourly", "monthly", "once")
MAX_TIMES_PER_DAY = 6
MAX_EVERY_HOURS = 12
# Ngày xa nhất `next_after` dò (monthly cần tối đa ~62 ngày; trần để vòng lặp luôn dừng).
_HORIZON_DAYS = 400
_TIME = re.compile(r"([01]\d|2[0-3]):[0-5]\d")
_CRON_DAILY = re.compile(r"(\d{1,2}) (\d{1,2}) \* \* \*")
WEEKDAY_NAMES_VI = {1: "Thứ 2", 2: "Thứ 3", 3: "Thứ 4", 4: "Thứ 5", 5: "Thứ 6", 6: "Thứ 7", 7: "Chủ nhật"}


class ScheduleError(ValueError):
    """Lịch không hợp lệ; thông điệp là câu tiếng Việt cho người dùng (và cho model khi agent đề xuất)."""


def _one_time(value: str) -> str:
    value = value.strip()
    if _TIME.fullmatch(value):
        return value
    cron = _CRON_DAILY.fullmatch(value)
    if cron and int(cron[1]) < 60 and int(cron[2]) < 24:
        return f"{int(cron[2]):02d}:{int(cron[1]):02d}"
    raise ScheduleError(f"Giờ '{value}' không hợp lệ: dùng HH:MM (24 giờ), nhiều giờ cách nhau bằng dấu phẩy.")


def normalize_times(value: str) -> str:
    """"08:00" | "17:00, 08:00" | cron "0 9 * * *" → giờ HH:MM tăng dần, không trùng, nối bằng dấu phẩy."""
    parts = [part for part in str(value).split(",") if part.strip()]
    if not parts:
        raise ScheduleError("Cần ít nhất một giờ chạy (HH:MM).")
    times = sorted({_one_time(part) for part in parts})
    if len(times) > MAX_TIMES_PER_DAY:
        raise ScheduleError(f"Tối đa {MAX_TIMES_PER_DAY} giờ chạy trong một ngày.")
    return ",".join(times)


def _clock(value: str) -> time:
    hour, minute = map(int, value.split(":"))
    return time(hour, minute)


def check_timezone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError):
        raise ScheduleError(f"Múi giờ '{value}' không phải tên IANA (vd Asia/Ho_Chi_Minh).") from None
    return value


@dataclass(frozen=True)
class Schedule:
    frequency: Frequency
    schedule: str
    timezone: str
    weekdays: tuple[int, ...] | None = None
    every_hours: int | None = None
    until_time: str | None = None
    month_day: int | None = None
    run_on: date | None = None
    ends_on: date | None = None

    @classmethod
    def build(cls, *, frequency: str | None = "daily", schedule: str, timezone: str, weekdays: Any = None,
              every_hours: int | None = None, until_time: str | None = None, month_day: int | None = None,
              run_on: date | str | None = None, ends_on: date | str | None = None) -> "Schedule":
        """Chuẩn hóa và kiểm tra; field không thuộc dạng lịch phải trống (ScheduleError nói rõ field nào)."""
        frequency = frequency or "daily"
        if frequency not in FREQUENCIES:
            raise ScheduleError(f"Dạng lịch '{frequency}' không hỗ trợ: dùng {', '.join(FREQUENCIES)}.")
        times = normalize_times(schedule)
        if frequency != "daily" and "," in times:
            raise ScheduleError("Chỉ lịch hằng ngày (daily) có nhiều giờ trong ngày.")
        days = tuple(sorted({int(day) for day in weekdays})) if weekdays else None
        if days is not None and (any(day < 1 or day > 7 for day in days)):
            raise ScheduleError("Ngày trong tuần là 1 (thứ Hai) … 7 (Chủ nhật).")
        if days is not None and len(days) == 7:
            days = None
        if days is not None and frequency not in ("daily", "hourly"):
            raise ScheduleError("Ngày trong tuần chỉ dùng cho lịch hằng ngày hoặc theo giờ.")
        if (every_hours is not None) != (frequency == "hourly"):
            raise ScheduleError("every_hours (1–12) bắt buộc với lịch theo giờ và chỉ dùng cho lịch đó.")
        if every_hours is not None and not 1 <= every_hours <= MAX_EVERY_HOURS:
            raise ScheduleError(f"Lịch theo giờ chạy mỗi 1–{MAX_EVERY_HOURS} giờ (không có dạng dưới một giờ).")
        if until_time is not None:
            if frequency != "hourly":
                raise ScheduleError("Giờ kết thúc trong ngày (until_time) chỉ dùng cho lịch theo giờ.")
            until_time = _one_time(until_time)
            if until_time < times:
                raise ScheduleError("Giờ kết thúc trong ngày phải sau giờ bắt đầu.")
        if (month_day is not None) != (frequency == "monthly"):
            raise ScheduleError("month_day (1–31) bắt buộc với lịch hằng tháng và chỉ dùng cho lịch đó.")
        if month_day is not None and not 1 <= month_day <= 31:
            raise ScheduleError("Ngày trong tháng là 1–31 (tháng ngắn hơn chạy ngày cuối tháng).")
        run_on = date.fromisoformat(run_on) if isinstance(run_on, str) else run_on
        ends_on = date.fromisoformat(ends_on) if isinstance(ends_on, str) else ends_on
        if (run_on is not None) != (frequency == "once"):
            raise ScheduleError("run_on (ngày chạy) bắt buộc với lịch một lần và chỉ dùng cho lịch đó.")
        if ends_on is not None and frequency == "once":
            raise ScheduleError("Lịch một lần không có ngày kết thúc.")
        return cls(frequency=frequency, schedule=times, timezone=check_timezone(timezone), weekdays=days,
                   every_hours=every_hours, until_time=until_time, month_day=month_day, run_on=run_on,
                   ends_on=ends_on)

    @classmethod
    def from_row(cls, row: Mapping[str, Any]) -> "Schedule":
        """Dòng `routines` (hoặc dict cùng tên cột). Dòng trước Spec 165 không có `frequency` = daily."""
        return cls.build(frequency=row.get("frequency") or "daily", schedule=row["schedule"], timezone=row["timezone"],
                         weekdays=row.get("weekdays") or None, every_hours=row.get("every_hours"),
                         until_time=row.get("until_time"), month_day=row.get("month_day"), run_on=row.get("run_on"),
                         ends_on=row.get("ends_on"))

    def _times_on(self, day: date) -> list[time]:
        """Giờ chạy trong một ngày địa phương (đã lọc ngày)."""
        if self.ends_on is not None and day > self.ends_on:
            return []
        if self.weekdays and day.isoweekday() not in self.weekdays:
            return []
        start = _clock(self.schedule.split(",")[0])
        if self.frequency == "daily":
            return [_clock(item) for item in self.schedule.split(",")]
        if self.frequency == "hourly":
            last = _clock(self.until_time) if self.until_time else time(23, 59)
            minutes, step, end = start.hour * 60 + start.minute, (self.every_hours or 1) * 60, last.hour * 60 + last.minute
            return [time(value // 60, value % 60) for value in range(minutes, end + 1, step)]
        if self.frequency == "monthly":
            last_day = calendar.monthrange(day.year, day.month)[1]
            return [start] if day.day == min(self.month_day or 1, last_day) else []
        return [start] if day == self.run_on else []

    def next_after(self, after: datetime) -> datetime | None:
        """Lần chạy kế tiếp STRICTLY sau `after` (aware, trả UTC); None = không còn lần nào (Đã xong)."""
        if after.tzinfo is None:
            raise ValueError("Scheduler cần aware timestamp")
        zone = ZoneInfo(self.timezone)
        local = after.astimezone(zone)
        day = local.date()
        if self.frequency == "once":
            day = max(day, self.run_on) if self.run_on else day
        for offset in range(_HORIZON_DAYS):
            current = day + timedelta(days=offset)
            if self.ends_on is not None and current > self.ends_on:
                return None
            if self.frequency == "once" and self.run_on is not None and current > self.run_on:
                return None
            for at in self._times_on(current):
                # So sánh theo UTC: hai datetime cùng tzinfo được so theo giờ tường (PEP 495), sai ở giờ lặp khi lùi giờ.
                candidate = datetime.combine(current, at, tzinfo=zone).astimezone(UTC)
                if candidate > after:
                    return candidate
        return None

    def describe_vi(self, *, with_timezone: bool = True) -> str:
        """Lịch bằng lời (thẻ duyệt, kết quả tool cho model)."""
        days = describe_days(self.weekdays)
        if self.frequency == "daily":
            text = f"hằng ngày lúc {', '.join(self.schedule.split(','))}" if not self.weekdays else \
                f"{days} lúc {', '.join(self.schedule.split(','))}"
        elif self.frequency == "hourly":
            window = f"từ {self.schedule} tới {self.until_time}" if self.until_time else f"từ {self.schedule}"
            text = f"mỗi {self.every_hours} giờ {window}" + (f", {days}" if self.weekdays else "")
        elif self.frequency == "monthly":
            text = f"ngày {self.month_day} hằng tháng lúc {self.schedule}" + (
                " (tháng ngắn hơn: ngày cuối tháng)" if (self.month_day or 0) > 28 else "")
        else:
            text = f"một lần ngày {self.run_on:%d/%m/%Y} lúc {self.schedule}" if self.run_on else "một lần"
        if self.ends_on is not None:
            text += f", tới hết ngày {self.ends_on:%d/%m/%Y}"
        return f"{text} ({self.timezone})" if with_timezone else text


def describe_days(days: tuple[int, ...] | list[int] | None) -> str:
    if not days:
        return "mọi ngày"
    if list(days) == [1, 2, 3, 4, 5]:
        return "Thứ 2–Thứ 6"
    return ", ".join(WEEKDAY_NAMES_VI[day] for day in days)


def format_local(moment: datetime, timezone: str) -> str:
    """Thời điểm UTC → "08:00 thứ Hai 26/10/2026" theo múi giờ của routine."""
    local = moment.astimezone(ZoneInfo(timezone))
    return f"{local:%H:%M} {WEEKDAY_NAMES_VI[local.isoweekday()]} {local:%d/%m/%Y}"
