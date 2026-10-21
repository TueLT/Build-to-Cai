"""Org mà request hoặc lượt worker đang làm việc (Spec 087 §7).

Một người có thể là thành viên nhiều org (org gốc và các space). `PlatformServices.viewer` đọc org ở đây để resolver chọn
org của người đó — chỉ trong các org người đó là thành viên active, không cấp thêm quyền:

- API: web gửi org đang chọn trong header `X-CAI-Org`; middleware `api.org_context` đặt giá trị cho cả request.
- Worker: lượt xử lý một request/run đặt org của run (`acting_in_org`), nên mọi lần dựng context của requester trong lượt
  (tool built-in, resume, kiểm quyền lại) ở đúng org của run chứ không về org gốc của người đó.

Không có giá trị (CLI, test in-process) thì viewer về org gốc của người đó.

`acting_in_org` cũng đặt phạm vi DB của khối (Spec 110, `persistence.tenancy.tenant_scope`): lượt worker của một run chỉ
thấy và ghi dữ liệu của cây tenant chứa org đó. Trong request API, phạm vi DB chỉ đến từ danh tính đã xác minh (header
không đổi được), nên ở đó khối này chỉ chọn org cho viewer.
"""

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar, Token

from persistence.tenancy import tenant_scope

ORG_HEADER = "X-CAI-Org"

_requested_org: ContextVar[str | None] = ContextVar("cai_requested_org", default=None)


def requested_org() -> str | None:
    return _requested_org.get()


def set_requested_org(value: str | None) -> Token:
    return _requested_org.set(value.strip() or None if value else None)


def reset_requested_org(token: Token) -> None:
    _requested_org.reset(token)


@contextmanager
def acting_in_org(org_id: str | None) -> Iterator[None]:
    """Khối làm việc trong org `org_id` (None = giữ giá trị hiện có)."""
    if org_id is None:
        yield
        return
    token = set_requested_org(org_id)
    try:
        with tenant_scope(org_id):
            yield
    finally:
        reset_requested_org(token)
