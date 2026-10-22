"""Giới hạn tần suất bền và giới hạn request theo tenant (Spec 112 §7, B7).

- `FixedWindow`: đếm theo cửa sổ cố định trên `rate_limit_windows`, dùng chung mọi instance API (một câu
  `INSERT … ON CONFLICT DO UPDATE … RETURNING`). Bucket là HMAC-SHA256 (khóa `CAI_SESSION_SECRET`) của `"<tên>:<khóa>"`:
  không lưu IP thô. Bảng không có cột org nên không thuộc RLS (khai trong `RLS_EXEMPT_TABLES`); dòng cũ hơn 2 ngày bị
  xóa khi ghi (xác suất 1/100), không cần job riêng.
- `reserve_org_requests`: tenant (org gốc + các space) đã tạo đủ `CAI_ORG_REQUESTS_PER_HOUR` request trong 60 phút gần
  nhất → `RateLimited("org_request_limit_reached")`. Đếm thẳng trên `turn_requests` dưới khóa advisory của tenant, trong
  transaction của caller: hai lần gửi đồng thời không cùng lọt. Mọi đường tạo request khóa tenant trước khi khóa
  conversation (`lock_org_requests`), nên hai đường không khóa chéo nhau.
"""

import hashlib
import hmac
import math
import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import Connection, delete, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert

from persistence.orgs import root_org
from persistence.schema import orgs, rate_limit_windows
from runtime_config import org_requests_per_hour, session_secret

# Dòng cửa sổ cũ hơn ngần này bị xóa (cửa sổ dài nhất là một ngày).
RETENTION = timedelta(days=2)
PURGE_PROBABILITY = 0.01
ORG_REQUEST_WINDOW = timedelta(hours=1)
# Ngày theo giờ Việt Nam (như trần tự đăng ký của Spec 098).
VIETNAM_OFFSET_SECONDS = 7 * 3600


class RateLimited(Exception):
    """Vượt giới hạn: API trả 429 `code`, `retryable: true`, header `Retry-After` = `retry_after` giây."""

    def __init__(self, code: str, retry_after: float) -> None:
        super().__init__(code)
        self.code = code
        self.retry_after = max(1, math.ceil(retry_after))


@dataclass(frozen=True)
class FixedWindow:
    """Cửa sổ `seconds` giây, mốc lệch `offset` giây so với UTC (cửa sổ một ngày giờ Việt Nam: offset 7 giờ)."""

    name: str
    seconds: int
    offset: int = 0

    def bucket(self, key: str) -> str:
        secret = (session_secret() or "").encode()
        return hmac.new(secret, f"{self.name}:{key}".encode(), hashlib.sha256).hexdigest()

    def start(self, now: datetime) -> datetime:
        shifted = math.floor(now.timestamp()) + self.offset
        return datetime.fromtimestamp(shifted - shifted % self.seconds - self.offset, tz=UTC)

    def retry_after(self, now: datetime) -> float:
        return (self.start(now) + timedelta(seconds=self.seconds) - now).total_seconds()

    def hits(self, conn: Connection, key: str, now: datetime) -> int:
        """Số lần đã đếm trong cửa sổ hiện tại (không đếm thêm)."""
        return conn.execute(select(rate_limit_windows.c.hits).where(
            rate_limit_windows.c.bucket == self.bucket(key),
            rate_limit_windows.c.window_start == self.start(now))).scalar_one_or_none() or 0

    def hit(self, conn: Connection, key: str, now: datetime) -> int:
        """Đếm thêm một lần; trả số lần trong cửa sổ hiện tại, kể cả lần này."""
        statement = pg_insert(rate_limit_windows).values(bucket=self.bucket(key), window_start=self.start(now), hits=1)
        hits = conn.execute(statement.on_conflict_do_update(
            index_elements=[rate_limit_windows.c.bucket, rate_limit_windows.c.window_start],
            set_={"hits": rate_limit_windows.c.hits + 1},
        ).returning(rate_limit_windows.c.hits)).scalar_one()
        if random.random() < PURGE_PROBABILITY:
            purge_windows(conn, now)
        return hits

    def consume(self, conn: Connection, key: str, now: datetime, *, limit: int, code: str) -> None:
        """Đếm một lần; quá `limit` → `RateLimited(code)` (0 = tắt, không đếm)."""
        if limit and self.hit(conn, key, now) > limit:
            raise RateLimited(code, self.retry_after(now))


def purge_windows(conn: Connection, now: datetime) -> int:
    return conn.execute(delete(rate_limit_windows).where(rate_limit_windows.c.window_start < now - RETENTION)).rowcount


def lock_org_requests(conn: Connection, org_id: str) -> str:
    """Khóa advisory của tenant tới hết transaction (gọi lại trong cùng transaction không chờ); trả org gốc."""
    root = root_org(conn, org_id)
    conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": f"org-requests:{root}"})
    return root


_ORG_REQUESTS = text("""
    SELECT count(*) FROM turn_requests
    WHERE org_id = ANY(:tenant) AND created_at > now() - make_interval(secs => :window)
""")
# Giây tới khi request thứ `:nth` (cũ nhất trước) trong cửa sổ ra khỏi cửa sổ.
_NTH_EXPIRY = text("""
    SELECT EXTRACT(EPOCH FROM (created_at + make_interval(secs => :window) - now())) FROM turn_requests
    WHERE org_id = ANY(:tenant) AND created_at > now() - make_interval(secs => :window)
    ORDER BY created_at, created_seq OFFSET :nth - 1 LIMIT 1
""")


def reserve_org_requests(conn: Connection, org_id: str, count: int) -> None:
    """Cho phép tạo thêm `count` request của tenant chứa `org_id`, hoặc `RateLimited("org_request_limit_reached")` với
    `Retry-After` = giây tới khi đủ request cũ ra khỏi cửa sổ. Khóa tenant giữ tới hết transaction của caller, nên request
    vừa thêm được lần sau đếm thấy. `CAI_ORG_REQUESTS_PER_HOUR=0` → không khóa, không đếm."""
    limit = org_requests_per_hour()
    if not limit or count <= 0:
        return
    root = lock_org_requests(conn, org_id)
    tenant = [root, *conn.execute(select(orgs.c.org_id).where(orgs.c.parent_org_id == root)).scalars()]
    window = ORG_REQUEST_WINDOW.total_seconds()
    used = conn.execute(_ORG_REQUESTS, {"tenant": tenant, "window": window}).scalar_one()
    over = used + count - limit
    if over <= 0:
        return
    retry = window if over > used else conn.execute(
        _NTH_EXPIRY, {"tenant": tenant, "window": window, "nth": over}).scalar_one()
    raise RateLimited("org_request_limit_reached", float(retry))
