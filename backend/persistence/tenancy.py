"""Phạm vi tenant của mọi truy cập DB (Spec 110, ADR 020): row-level security của PostgreSQL theo org.

Mỗi transaction trên engine của app đặt hai biến cục bộ của transaction (`set_config(..., true)`) từ phạm vi hiện hành:

- `cai.org`: một org trong cây tenant đang làm việc. Policy của mọi bảng có `org_id` chỉ cho thấy và ghi dòng của org gốc
  của org đó cùng các space (org con) của nó (`cai_rls_tenant_orgs()` trong migration 0079).
- `cai.scope`: `system` khi khối code được phép đi qua mọi tenant (quét hàng đợi của worker, tra phiên đăng nhập trước khi
  biết org, tạo org mới). Mỗi chỗ dùng `system_scope` phải có trong `tests/rls_system_scopes.py` kèm lý do.

Không có phạm vi nào → không đặt gì → policy không cho thấy dòng nào và từ chối mọi lệnh ghi (đóng khi thiếu).

Nguồn của phạm vi:

- API: `api.org_context.OrgContextMiddleware` đặt một `RequestScope` rỗng cho mỗi request; `api.dev_identity` điền org của
  danh tính đã xác minh (phiên Google hoặc người mẫu) — không bao giờ từ header `X-CAI-Org` của client.
- Worker: lượt xử lý một request/run (`task_services.org_context.acting_in_org`) vào phạm vi của org của run; các vòng quét
  giữa các lượt chạy trong `system_scope`.
- Lệnh quản trị (`template.cli`, `scripts/*`): engine quản trị (`CAI_ADMIN_DATABASE_URL`) trong `system_scope`.

Đã ở phạm vi tenant thì `tenant_scope` không đổi sang tenant khác (một request không thể mở rộng sang tổ chức khác dù code
gọi nhầm org); chỉ phạm vi hệ thống hoặc chưa có phạm vi mới vào được một tenant.
"""

import contextvars
import functools
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, TypeVar

from sqlalchemy import Connection, Engine, event, text

ORG_SETTING = "cai.org"
SCOPE_SETTING = "cai.scope"
SYSTEM = "system"

_SET_SCOPE = text(f"SELECT set_config('{ORG_SETTING}', :org, true), set_config('{SCOPE_SETTING}', :scope, true)")
_INSTALLED_FLAG = "_cai_tenancy_installed"


@dataclass
class DbScope:
    """Phạm vi của một khối code. `org_id` = org trong cây tenant; `system` = lý do khi đi qua mọi tenant."""

    org_id: str | None = None
    system: str | None = None

    @property
    def is_tenant(self) -> bool:
        return self.system is None and self.org_id is not None


class RequestScope(DbScope):
    """Phạm vi đổi được của một request API: tạo rỗng ở middleware, điền org sau khi xác minh danh tính.

    Endpoint đồng bộ và dependency chạy trong threadpool với bản sao context, nên giá trị là một đối tượng dùng chung (sửa
    thuộc tính thay vì đặt lại ContextVar). Danh tính chưa biết org (người mẫu) gắn `resolver`: org được tra ở transaction
    đầu tiên của request, trên chính kết nối của transaction đó (request bị từ chối trước khi chạm DB thì không tra gì)."""

    resolver: Callable[[Connection], str | None] | None = None
    _lock: "threading.Lock | None" = None

    def resolve(self, conn: Connection) -> None:
        if self.org_id is not None or self.resolver is None:
            return
        lock = self._lock or threading.Lock()
        self._lock = lock
        with lock:
            resolver, self.resolver = self.resolver, None
            if resolver is not None and self.org_id is None:
                self.org_id = resolver(conn)


_scope: contextvars.ContextVar[DbScope | None] = contextvars.ContextVar("cai_db_scope", default=None)
T = TypeVar("T")


def current_scope() -> DbScope | None:
    return _scope.get()


def current_org() -> str | None:
    scope = _scope.get()
    return scope.org_id if scope is not None and scope.system is None else None


@contextmanager
def _pushed(scope: DbScope | None) -> Iterator[None]:
    token = _scope.set(scope)
    try:
        yield
    finally:
        _scope.reset(token)


@contextmanager
def tenant_scope(org_id: str | None) -> Iterator[None]:
    """Khối làm việc trong cây tenant của `org_id`. None, đã ở phạm vi tenant, hoặc đang trong request API (tenant chỉ
    đến từ danh tính đã xác minh) → giữ phạm vi hiện có."""
    scope = _scope.get()
    if org_id is None or isinstance(scope, RequestScope) or (scope is not None and scope.is_tenant):
        yield
        return
    with _pushed(DbScope(org_id=org_id)):
        yield


@contextmanager
def system_scope(reason: str) -> Iterator[None]:
    """Khối đi qua mọi tenant. Chỉ dùng ở chỗ đã khai trong `tests/rls_system_scopes.py`."""
    if not reason:
        raise ValueError("system_scope cần lý do")
    with _pushed(DbScope(system=reason)):
        yield


def system_entry(reason: str) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """Decorator cho điểm vào quét mọi tenant (vòng worker, scheduler): chạy trong `system_scope(reason)`; gọi từ phạm vi
    tenant (hoặc request) thì giữ phạm vi đó — không bao giờ mở rộng — và chỉ quét được tenant ấy."""

    def decorate(work: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(work)
        def run(*args: Any, **kwargs: Any) -> T:
            scope = _scope.get()
            if isinstance(scope, RequestScope) or (scope is not None and scope.is_tenant):
                return work(*args, **kwargs)
            with system_scope(reason):
                return work(*args, **kwargs)

        return run

    return decorate


@contextmanager
def no_scope() -> Iterator[None]:
    """Khối không có phạm vi (đóng khi thiếu): dùng trong test để kiểm code tự đặt phạm vi."""
    with _pushed(None):
        yield


@contextmanager
def request_scope() -> Iterator[RequestScope]:
    holder = RequestScope()
    with _pushed(holder):
        yield holder


def bind_request_org(org_id: str) -> None:
    """Điền org đã xác minh vào phạm vi của request hiện hành (gọi một lần sau khi xác minh danh tính)."""
    scope = _scope.get()
    if isinstance(scope, RequestScope) and scope.org_id is None:
        scope.org_id = org_id
        scope.resolver = None


def bind_request_resolver(resolver: Callable[[Connection], str | None]) -> None:
    """Gắn cách tra org của danh tính đã xác minh; chạy ở transaction đầu tiên của request (trong `system_scope` của
    chính `resolver`, đặt lên transaction bằng `apply_scope`).

    `resolver` nhận kết nối vừa mở transaction và chỉ tra trên kết nối đó: mượn thêm kết nối từ pool trong lúc request đang
    giữ một làm pool cạn dưới tải (mỗi request giữ một kết nối, chờ cái thứ hai, kiểm tải A7 của Spec 150)."""
    scope = _scope.get()
    if isinstance(scope, RequestScope) and scope.org_id is None:
        scope.resolver = resolver


def apply_scope(conn: Connection) -> None:
    """Đặt phạm vi hiện hành lên transaction đang mở của `conn` (đổi phạm vi giữa transaction, như bước tra org của request)."""
    conn.execute(_SET_SCOPE, scope_settings(_scope.get()))


def in_current_scope(work: Callable[..., T]) -> Callable[..., T]:
    """Bọc `work` để chạy ở phạm vi DB hiện hành khi gọi từ thread khác (thread mới không mang context)."""
    scope = _scope.get()

    def run(*args: Any, **kwargs: Any) -> T:
        with _pushed(scope):
            return work(*args, **kwargs)

    return run


def start_thread(target: Callable[[], Any], *, name: str, daemon: bool = True) -> threading.Thread:
    """`threading.Thread` mang phạm vi DB của nơi tạo thread."""
    thread = threading.Thread(target=in_current_scope(target), name=name, daemon=daemon)
    thread.start()
    return thread


def scope_settings(scope: DbScope | None) -> dict[str, str]:
    if scope is None:
        return {"org": "", "scope": ""}
    if scope.system is not None:
        return {"org": "", "scope": SYSTEM}
    return {"org": scope.org_id or "", "scope": ""}


def install(engine: Engine) -> Engine:
    """Gắn bước đặt phạm vi vào đầu mỗi transaction của engine (một lần cho mỗi engine)."""
    if getattr(engine, _INSTALLED_FLAG, False):
        return engine

    @event.listens_for(engine, "begin")
    def _set_scope(conn) -> None:
        scope = _scope.get()
        if isinstance(scope, RequestScope):
            scope.resolve(conn)
        conn.execute(_SET_SCOPE, scope_settings(scope))

    setattr(engine, _INSTALLED_FLAG, True)
    return engine


# --- Kiểm vai trò kết nối (Spec 110 §3) ---

def bypasses_rls(engine: Engine) -> str | None:
    """Lý do vai trò kết nối của engine đi qua RLS (superuser, BYPASSRLS, sở hữu bảng), None nếu RLS có hiệu lực."""
    with engine.connect() as conn:
        role = conn.execute(text(
            "SELECT current_user AS name, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")).one()
        if role.rolsuper:
            return f"vai trò {role.name} là superuser"
        if role.rolbypassrls:
            return f"vai trò {role.name} có BYPASSRLS"
        owned = conn.execute(text(
            "SELECT count(*) FROM pg_tables WHERE schemaname = 'public' AND tableowner = current_user")).scalar_one()
        if owned:
            return f"vai trò {role.name} sở hữu {owned} bảng (chủ bảng đi qua RLS)"
    return None
