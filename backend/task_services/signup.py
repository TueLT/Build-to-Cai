"""Tự đăng ký org cho admin mới, giới hạn mỗi ngày (Spec 098 §2–§3).

- Danh tính là cookie `cai_signup` do callback đăng nhập Google cấp (`task_services.auth.issue_signup_ticket`): tài khoản
  Google đã xác minh, chưa liên kết với ai. Chưa có phiên hay org nào để kiểm grant; sau khi org tồn tại, mọi quyền của
  admin sinh từ Template khởi đầu như org tạo bằng `npm run org:create`.
- `view`: email, tên từ Google, còn suất hôm nay không, và Template của danh mục dùng được khi đăng ký (Spec 162).
- `create_org`: dưới một khóa advisory của cả deployment, đếm org gốc `created_by = 'self-signup'` tạo từ đầu ngày hiện
  tại theo giờ Việt Nam; đủ `CAI_SIGNUP_DAILY_LIMIT` → `SignupLimitReached` (429). Email/`sub` đã thuộc người khác →
  `SignupEmailTaken` (409). Còn lại: `org-<slug tên org>` (thêm `-2`, `-3`… khi trùng), admin `user-<slug>-admin` (duy
  nhất trên cả deployment vì người mẫu/`viewer` tìm org theo principal), seed Template đã chọn (mục danh mục `signup`,
  mặc định `starter`; Spec 162) với `template_defs.source` của mục đó, admin giữ `org-admin`,
  liên kết email và `sub` trong cùng transaction, audit `org.self_signup`; rồi phiên `cai_session` và `next` như một lần
  đăng nhập đầu (mời kết nối Calendar nếu org bật tài khoản cá nhân, không thì `/overview`).
- Org tạo bằng lệnh không tính vào giới hạn (`created_by` khác).
- Spec 112 §7: thêm trần theo IP rút gọn, `CAI_SIGNUP_PER_IP_PER_DAY` org mỗi ngày (giờ Việt Nam) trên bộ đếm bền
  `rate_limit_windows`; chỉ lần tạo thành công được đếm (đếm sau khi seed xong, dưới cùng khóa advisory) → hết suất thì
  `SignupRateLimited` (429 `signup_rate_limited`, `Retry-After` tới nửa đêm giờ Việt Nam).
"""

import re
import secrets
import unicodedata
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from sqlalchemy import Connection, func, or_, select, text
from sqlalchemy.exc import IntegrityError

from persistence.audit import UNKNOWN_ORG_ID, append_audit
from persistence.google_identities import normalize_email
from persistence.rate_limits import VIETNAM_OFFSET_SECONDS, FixedWindow
from persistence.schema import google_identities, orgs, principals
from runtime_config import google_signin_settings, session_secret, signup_daily_limit, signup_per_ip_limit
from task_services.auth import (
    CALENDAR_RETURN_PATH, AuthServices, Device, SignupTicket, mask_email, read_signup_ticket,
)
from task_services.connectors import ConnectorServices
from task_services.platform import PlatformServices, utcnow
from template.catalog import CatalogEntry, get_entry, load_catalog, load_full
from template.org_create import ADMIN_ROLE, ORG_PREFIX, link_google_identity, render_for_org
from template.people import PeopleFile, Person, bind_people
from template.store import TemplateStore
from persistence.tenancy import bind_request_org, system_scope

SELF_SIGNUP = "self-signup"
SIGNUP_TIMEZONE = ZoneInfo("Asia/Ho_Chi_Minh")
NEXT_PATH = "/overview"
MAX_SLUG_CHARS = 40
_LOCK_KEY = "signup:self-serve"
# Org tự đăng ký theo IP rút gọn mỗi ngày giờ Việt Nam (Spec 112 §7); không có IP thì gom chung một khóa.
SIGNUP_IP_WINDOW = FixedWindow("signup-org", 86400, offset=VIETNAM_OFFSET_SECONDS)
UNKNOWN_IP = "unknown"


class SignupDisabled(Exception):
    """Tự đăng ký tắt (`CAI_SIGNUP_DAILY_LIMIT=0`) hoặc chưa cấu hình đăng nhập Google → 404."""


class SignupTicketInvalid(Exception):
    """Thiếu cookie `cai_signup`, sai chữ ký hoặc hết hạn → 401."""


class SignupLimitReached(Exception):
    """Hôm nay (giờ Việt Nam) đã đủ số org tự đăng ký → 429."""


class SignupRateLimited(Exception):
    """IP rút gọn này hôm nay (giờ Việt Nam) đã tạo đủ `CAI_SIGNUP_PER_IP_PER_DAY` org → 429 `signup_rate_limited`."""

    def __init__(self, retry_after: float) -> None:
        super().__init__("signup_rate_limited")
        self.retry_after = retry_after


class SignupEmailTaken(Exception):
    """Email/tài khoản Google đã liên kết với một người → 409."""


class SignupTemplateUnavailable(Exception):
    """Template chọn không có trong danh mục hoặc không dùng được khi đăng ký (Spec 162) → 422."""


DEFAULT_TEMPLATE = "starter"


def signup_templates() -> list[CatalogEntry]:
    """Mục danh mục dùng được khi tự đăng ký, theo thứ tự của danh mục."""
    return [entry for entry in load_catalog() if entry.meta.signup]


def _template_card(entry: CatalogEntry) -> dict[str, Any]:
    content = entry.definition.content
    return {"entry_id": entry.entry_id, "title": entry.meta.title.model_dump(),
            "summary": entry.meta.summary.model_dump(), "category": entry.meta.category,
            "agents": len(content.get("agents", [])), "skills": len(content.get("skills", []))}


@dataclass(frozen=True)
class SignupCreated:
    org_id: str
    next: str
    session_token: str


def org_slug(name: str) -> str:
    """Tên org → slug ASCII (bỏ dấu tiếng Việt, `đ` → `d`), chỉ `a-z0-9-`, tối đa 40 ký tự; có thể rỗng."""
    folded = unicodedata.normalize("NFKD", name.replace("đ", "d").replace("Đ", "D"))
    ascii_name = folded.encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", "-", ascii_name).strip("-")[:MAX_SLUG_CHARS].strip("-")


def day_start(now: datetime) -> datetime:
    """Đầu ngày hiện tại theo giờ Việt Nam (mốc đếm suất tự đăng ký)."""
    return now.astimezone(SIGNUP_TIMEZONE).replace(hour=0, minute=0, second=0, microsecond=0)


def _created_today(conn: Connection, now: datetime) -> int:
    return conn.execute(select(func.count()).select_from(orgs).where(
        orgs.c.created_by == SELF_SIGNUP, orgs.c.parent_org_id.is_(None), orgs.c.created_at >= day_start(now),
    )).scalar_one()


def _free_ids(conn: Connection, slug: str) -> tuple[str, str]:
    """(org_id, principal_id của admin) chưa ai dùng: org mới, và principal không trùng ở org nào."""
    for n in range(1, 100):
        suffix = "" if n == 1 else f"-{n}"
        org_id, admin_id = f"{ORG_PREFIX}{slug}{suffix}", f"user-{slug}{suffix}-admin"
        taken = conn.execute(select(orgs.c.org_id).where(orgs.c.org_id == org_id).union_all(
            select(principals.c.principal_id).where(principals.c.principal_id == admin_id)).limit(1)).first()
        if taken is None:
            return org_id, admin_id
    return _free_ids(conn, secrets.token_hex(4))


class SignupServices:
    def __init__(self, services: PlatformServices, *, device: Device | None = None) -> None:
        self.services = services
        self.engine = services.engine
        self._device = device

    @staticmethod
    def _enabled() -> int:
        limit = signup_daily_limit()
        if limit == 0 or google_signin_settings() is None:
            raise SignupDisabled()
        return limit

    @staticmethod
    def _ticket(token: str | None) -> SignupTicket:
        ticket = read_signup_ticket(session_secret(), token, now=utcnow().timestamp())
        if ticket is None:
            raise SignupTicketInvalid()
        return ticket

    def _ip_key(self) -> str:
        return (self._device.ip_hint if self._device is not None else None) or UNKNOWN_IP

    def _ip_full(self, conn: Connection, now: datetime) -> bool:
        per_ip = signup_per_ip_limit()
        return bool(per_ip) and SIGNUP_IP_WINDOW.hits(conn, self._ip_key(), now) >= per_ip

    def view(self, token: str | None) -> dict[str, Any]:
        """Màn `/signup`: email Google, tên gợi ý, còn suất hôm nay không (cả deployment và IP rút gọn; đọc không khóa)."""
        limit = self._enabled()
        ticket = self._ticket(token)
        now = utcnow()
        with system_scope("signup: đếm org tự đăng ký hôm nay (mọi tenant)"), self.engine.connect() as conn:
            available = _created_today(conn, now) < limit and not self._ip_full(conn, now)
        return {"email": ticket.email, "display_name": ticket.name or ticket.email.partition("@")[0],
                "available": available, "templates": [_template_card(entry) for entry in signup_templates()]}

    def create_org(self, token: str | None, *, org_name: str, display_name: str,
                   template: str | None = None) -> SignupCreated:
        limit = self._enabled()
        ticket = self._ticket(token)
        email = normalize_email(ticket.email)
        entry = get_entry(template or DEFAULT_TEMPLATE)
        if entry is None or not entry.meta.signup:
            raise SignupTemplateUnavailable()
        # Discover tool MCP của Template đã chọn (mạng) trước khi khóa.
        starter = load_full(entry)
        refused: str | None = None
        now = utcnow()
        try:
            # Khóa giữ tới hết transaction này, tức tới khi org mới đã commit: yêu cầu sau đếm thấy nó. Đếm org tạo hôm
            # nay và tạo tenant mới đi qua mọi tenant (Spec 110).
            with system_scope("signup: đếm org tự đăng ký hôm nay và tạo tenant mới"), self.engine.begin() as lock:
                lock.execute(text("SELECT pg_advisory_xact_lock(hashtext(:key))"), {"key": _LOCK_KEY})
                if _created_today(lock, now) >= limit:
                    refused = "signup_limit_reached"
                elif self._ip_full(lock, now):
                    refused = "signup_rate_limited"
                else:
                    org_id, admin_id = self._create(lock, starter, entry, ticket, email, org_name, display_name)
                    if signup_per_ip_limit():
                        SIGNUP_IP_WINDOW.hit(lock, self._ip_key(), now)
        except IntegrityError:
            # Email/`sub` vừa được liên kết ở chỗ khác giữa lúc kiểm và lúc ghi: transaction seed đã rollback.
            raise SignupEmailTaken() from None
        if refused is not None:
            with system_scope("signup: audit từ chối khi hết suất (org _unknown)"), self.engine.begin() as conn:
                append_audit(conn, org_id=UNKNOWN_ORG_ID, actor_id="anonymous", event="org.self_signup",
                             resource_type="google_account", resource_id=mask_email(email), decision="deny",
                             reason_code=refused)
            if refused == "signup_rate_limited":
                raise SignupRateLimited(SIGNUP_IP_WINDOW.retry_after(now))
            raise SignupLimitReached()
        bind_request_org(org_id)
        session_token = AuthServices(self.services, device=self._device).new_session(org_id, admin_id)
        # Như lần đăng nhập đầu (Spec 057, sửa 06/10/2026): mời kết nối Calendar bằng cùng tài khoản.
        chained = ConnectorServices(self.services).chain_link_after_signin(
            admin_id, expected_email=email, return_path=f"{CALENDAR_RETURN_PATH}?{urlencode({'next': NEXT_PATH})}")
        return SignupCreated(org_id=org_id, next=chained or NEXT_PATH, session_token=session_token)

    def _create(self, conn: Connection, starter, entry: CatalogEntry, ticket: SignupTicket, email: str, org_name: str,
                display_name: str) -> tuple[str, str]:
        taken = conn.execute(select(google_identities.c.principal_id).where(
            or_(google_identities.c.email == email, google_identities.c.sub == ticket.sub))).first()
        if taken is not None:
            raise SignupEmailTaken()
        org_id, admin_id = _free_ids(conn, org_slug(org_name) or secrets.token_hex(4))
        definition, template = render_for_org(starter, org_id, name=org_name, label=entry.directory)
        people = PeopleFile(people=(Person(principal_id=admin_id, display_name=display_name, org_id=org_id,
                                           role_ids=(ADMIN_ROLE,)),))
        profiles = bind_people(people, template, label="signup")

        def link(seed_conn: Connection) -> None:
            link_google_identity(seed_conn, org_id=org_id, principal_id=admin_id, email=email, sub=ticket.sub,
                                 actor=admin_id)
            append_audit(seed_conn, org_id=org_id, actor_id=admin_id, event="org.self_signup",
                         resource_type="google_account", resource_id=mask_email(email), decision="allow",
                         reason_code="org_created")

        TemplateStore(self.engine).seed(template, profiles, created_by=SELF_SIGNUP, definition=definition,
                                        slot_values={}, in_transaction=link, source=entry.source)
        return org_id, admin_id
