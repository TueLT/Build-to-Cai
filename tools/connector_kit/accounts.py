"""Tài khoản OAuth của connector (Spec 130 §1–§3, ADR 024 D2–D4): theo org hoặc theo người, nhiều tài khoản mỗi connector.

Một MCP server phục vụ một hoặc vài **product** (mỗi product = một mục danh mục connector của cAI, có bộ scope hẹp riêng,
ví dụ `meta-pages`, `instagram`, `meta-ads`). Mỗi product có `AccountManager` riêng trên cùng kho token (`vault`):

- **Đường dẫn trong kho** (`account_path`): `<product>/<org>[/u/<subject>]/a/<account_id>`; `.../default` giữ id tài khoản
  mặc định. `subject` (principal id của người dùng do cAI gửi) chỉ có ở tài khoản cá nhân. `account_id` là băm ổn định của
  danh tính phía nhà cung cấp: kết nối lại cùng tài khoản thì cập nhật đúng bản ghi cũ.
- **Nhiều tài khoản:** `start(..., account_id=None)` thêm tài khoản; `start(..., account_id=x)` kết nối lại đúng tài khoản x
  (nhà cung cấp chọn sẵn bằng `login_hint`; callback thấy tài khoản khác → thu hồi, không lưu, `account_mismatch`). Tool
  nhận `account` (id, nhãn hoặc id phía nhà cung cấp); bỏ trống = tài khoản mặc định.
- **Làm mới + hết hạn:** `access()` trả access token còn hạn (cache trong process), làm mới bằng credential trong kho;
  nhà cung cấp từ chối (`InvalidGrant`) hoặc credential quá hạn (`refresh_expires_at`) → bản ghi `reauth_required`,
  lỗi `account_reauth_required`. Thiếu scope bắt buộc → `insufficient_scope`; tool ghi thiếu scope ghi → `insufficient_scope`.
- **Sức khỏe** (`account_health`): `ok`, `reauth_required`, `missing_scopes`, `expiring` (credential hết hạn trong
  `expiring_days`), `rate_limited`, `degraded` (lỗi nhà cung cấp gần đây sau lần thành công cuối); kèm `action`
  (`reconnect` | `grant_write` | None) để trang Kết nối hiện nút đúng. Trạng thái lỗi/thành công chỉ ghi vào kho khi
  đổi trạng thái hoặc thưa (không ghi mỗi lời gọi).
- **Phiên đăng nhập** (`StateSealer`): `state` là JSON niêm phong (Fernet) mang product, org, subject, PKCE verifier,
  hạn dùng, nên callback tới replica nào cũng đọc được (nhiều replica trên ECS); mỗi state chỉ dùng một lần trong một
  replica, và code của nhà cung cấp vốn chỉ đổi được một lần.
"""

import base64
import hashlib
import json
import re
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, NamedTuple, Protocol

from connector_kit import errors
from connector_kit.errors import ConnectorError, InvalidGrant, OAuthFlowError
from connector_kit.vault import TokenVault

ORG_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
SUBJECT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,126}$")
ACCOUNT_ID_RE = re.compile(r"^[a-f0-9]{16}$")
PRODUCT_RE = re.compile(r"^[a-z][a-z0-9-]{0,40}$")
RETURN_HINT_RE = re.compile(r"^[a-z][a-z0-9-]{0,62}$")
# Nhãn là email (Google) hay tên/@username (Meta, TikTok): `@hoamai.shop` không phải email.
EMAIL_LABEL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_LABEL_CHARS = 320
MAX_RETURN_PATH_CHARS = 2048
MAX_ACCOUNT_ARG_CHARS = 320
STATE_TTL_SECONDS = 600
PURPOSE_LOGIN = "login"
TOKEN_SKEW_SECONDS = 120
# Ghi `last_ok_at` vào kho tối đa mỗi khoảng này (giây); đổi trạng thái lỗi ↔ thành công thì ghi ngay.
OK_PERSIST_SECONDS = 600
# Lỗi nhà cung cấp trong khoảng này sau lần thành công cuối → `degraded`.
RECENT_ERROR_SECONDS = 3600
STATUS_CONNECTED = "connected"
STATUS_REAUTH = "reauth_required"
STATUS_NOT_CONNECTED = "not_connected"


def check_org(value: str | None) -> str:
    if value is None or not ORG_ID_RE.match(value):
        raise ConnectorError(errors.NOT_CONNECTED, "thiếu hoặc sai org_id trong header của cAI")
    return value


def check_subject(value: str | None) -> str | None:
    """Subject hợp lệ hoặc None (sai định dạng coi như không có)."""
    if value is None or value == "":
        return None
    return value if SUBJECT_ID_RE.match(value) else None


def check_return_path(value: Any) -> str | None:
    """Đường dẫn tương đối (`/…`, không `//`, `\\`, ký tự điều khiển, fragment) hoặc None; sai → `ValueError`."""
    if value is None or value == "":
        return None
    if (not isinstance(value, str) or len(value) > MAX_RETURN_PATH_CHARS or not value.startswith("/")
            or value.startswith("//") or "\\" in value or "#" in value
            or any(ord(char) < 33 or ord(char) == 127 for char in value)):
        raise ValueError("return_path không hợp lệ")
    return value


def account_path(product: str, org: str, subject: str | None, account_id: str | None = None) -> str:
    base = f"{product}/{org}" + (f"/u/{subject}" if subject else "")
    return f"{base}/a/{account_id}" if account_id else base


def account_id_for(product: str, provider_user_id: str) -> str:
    return hashlib.sha256(f"{product}:{provider_user_id}".encode("utf-8")).hexdigest()[:16]


def pkce_pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode()
    return verifier, challenge


# --- Cấu hình product + nhà cung cấp ---


@dataclass(frozen=True)
class ProductConfig:
    """Một product = một mục danh mục connector của cAI (bộ scope hẹp riêng, Spec 130 §6)."""

    product_id: str
    title: str
    connector_ids: tuple[str, ...]
    required_scopes: tuple[str, ...] = ()
    write_scopes: tuple[str, ...] = ()
    optional_scopes: tuple[str, ...] = ()
    max_accounts: int = 10
    expiring_days: int = 7

    def __post_init__(self) -> None:
        if not PRODUCT_RE.match(self.product_id):
            raise ValueError(f"product_id '{self.product_id}' không hợp lệ")

    @property
    def scopes(self) -> tuple[str, ...]:
        return tuple(dict.fromkeys((*self.required_scopes, *self.write_scopes, *self.optional_scopes)))


@dataclass(frozen=True)
class Grant:
    """Kết quả đổi code / làm mới từ nhà cung cấp. `credentials` là dict mờ (chỉ adapter hiểu), lưu trong kho."""

    provider_user_id: str
    label: str
    scopes: tuple[str, ...]
    credentials: dict[str, Any]
    access_token: str | None = None
    access_expires_at: float | None = None
    # Lúc người dùng buộc phải kết nối lại (refresh token hết hạn, token dài hạn của Meta hết 60 ngày…); None = không biết.
    refresh_expires_at: float | None = None
    assets: list[dict[str, Any]] | None = None


class OAuthProvider(Protocol):
    """Adapter OAuth của một nhà cung cấp (Meta, TikTok, TikTok Business, Google)."""

    # Nhà cung cấp thu hồi theo token (Google, TikTok): kết nối lại thì thu hồi credential cũ. Meta thu hồi theo cặp
    # (người dùng, app) nên thu hồi token cũ sẽ xóa luôn quyền vừa cấp → False.
    revoke_on_replace: bool

    def authorization_url(self, *, state: str, challenge: str, scopes: tuple[str, ...],
                          login_hint: str | None) -> str: ...

    def exchange(self, *, code: str, verifier: str, scopes: tuple[str, ...]) -> Grant: ...

    def refresh(self, credentials: dict[str, Any]) -> Grant: ...

    def revoke(self, credentials: dict[str, Any]) -> bool: ...


# --- Phiên đăng nhập niêm phong ---


class PendingLogin(NamedTuple):
    product: str
    org_id: str
    subject: str | None
    verifier: str
    return_hint: str | None
    account_id: str | None = None
    expected_label: str | None = None
    return_path: str | None = None
    # Việc của state: `login` (callback OAuth) hoặc việc khác của server (vd. `picker` của Google, Spec 131 §5). Callback
    # chỉ nhận `login`, nên state của việc khác không đổi được thành một lần kết nối.
    purpose: str = PURPOSE_LOGIN


class StateSealer:
    """`state` = Fernet(JSON phiên + hạn). Khóa chung cho mọi replica (`CAI_CONNECTOR_STATE_KEY`); không có khóa → khóa
    ngẫu nhiên của process (chỉ đúng khi một replica). Mỗi state dùng một lần trong process."""

    def __init__(self, key: str | None = None, *, ttl_seconds: float = STATE_TTL_SECONDS,
                 clock: Callable[[], float] = time.time) -> None:
        from cryptography.fernet import Fernet, InvalidToken

        try:
            self._fernet = Fernet(key.encode("ascii") if key else Fernet.generate_key())
        except (ValueError, UnicodeEncodeError):
            raise OAuthFlowError("state_key_invalid") from None
        self._invalid = InvalidToken
        self._ttl = ttl_seconds
        self._clock = clock
        self._used: dict[str, float] = {}
        self._lock = threading.Lock()

    def seal(self, pending: PendingLogin) -> str:
        body = {"p": pending.product, "o": pending.org_id, "s": pending.subject, "v": pending.verifier,
                "h": pending.return_hint, "a": pending.account_id, "e": pending.expected_label,
                "r": pending.return_path, "x": self._clock() + self._ttl, "n": secrets.token_hex(8)}
        if pending.purpose != PURPOSE_LOGIN:
            body["u"] = pending.purpose
        return self._fernet.encrypt(json.dumps(body, separators=(",", ":")).encode("utf-8")).decode("ascii")

    def _open(self, state: str) -> tuple[PendingLogin, float] | None:
        if not state or len(state) > 4096:
            return None
        try:
            body = json.loads(self._fernet.decrypt(state.encode("ascii")).decode("utf-8"))
        except (self._invalid, ValueError, UnicodeEncodeError):
            return None
        if not isinstance(body, dict) or float(body.get("x", 0)) <= self._clock():
            return None
        pending = PendingLogin(str(body["p"]), str(body["o"]), body.get("s"), str(body["v"]), body.get("h"),
                               body.get("a"), body.get("e"), body.get("r"), str(body.get("u") or PURPOSE_LOGIN))
        return pending, float(body["x"])

    @property
    def ttl_seconds(self) -> float:
        return self._ttl

    def peek(self, state: str) -> PendingLogin | None:
        opened = self._open(state)
        if opened is None:
            return None
        with self._lock:
            if state in self._used:
                return None
        return opened[0]

    def consume(self, state: str) -> PendingLogin | None:
        opened = self._open(state)
        if opened is None:
            return None
        now = self._clock()
        with self._lock:
            self._used = {key: until for key, until in self._used.items() if until > now}
            if state in self._used:
                return None
            self._used[state] = opened[1]
        return opened[0]


# --- Sức khỏe ---


def account_health(record: dict[str, Any], product: ProductConfig, now: float) -> dict[str, Any]:
    """Trạng thái sức khỏe + vấn đề + hành động gợi ý của một tài khoản (Spec 130 §3)."""
    problems: list[str] = []
    granted = set(record.get("scopes") or ())
    missing = sorted(set(product.required_scopes) - granted)
    write_missing = sorted(set(product.write_scopes) - granted)
    expires = record.get("refresh_expires_at")
    if record.get("status") == STATUS_REAUTH or (isinstance(expires, (int, float)) and expires <= now):
        problems.append("reauth_required")
    if missing:
        problems.append("missing_scopes")
    if isinstance(expires, (int, float)) and now < expires <= now + product.expiring_days * 86400:
        problems.append("expiring")
    limited = record.get("rate_limited_until")
    if isinstance(limited, (int, float)) and limited > now:
        problems.append("rate_limited")
    error_at, ok_at = record.get("last_error_at"), record.get("last_ok_at") or 0
    if isinstance(error_at, (int, float)) and error_at > ok_at and now - error_at < RECENT_ERROR_SECONDS:
        problems.append("degraded")
    state = problems[0] if problems else "ok"
    if state in {"reauth_required", "missing_scopes", "expiring"}:
        action = "reconnect"
    elif write_missing:
        action = "grant_write"
    else:
        action = None
    return {"state": state, "problems": problems, "action": action, "missing_scopes": missing,
            "write_access": not write_missing and state != "reauth_required"}


# --- Quản lý tài khoản ---


@dataclass
class AccessSession:
    """Tài khoản đã chọn cho một lời gọi tool + access token còn hạn."""

    key: str
    account_id: str
    label: str
    token: str | None
    credentials: dict[str, Any]
    record: dict[str, Any] = field(repr=False)


class AccountManager:
    """`personal_product` (Spec 175 §7): bộ scope riêng cho tài khoản cá nhân (có subject), cùng `product_id`; None = như
    tài khoản của tổ chức."""

    def __init__(self, product: ProductConfig, provider: OAuthProvider, vault: TokenVault, sealer: StateSealer, *,
                 clock: Callable[[], float] = time.time, personal_product: ProductConfig | None = None) -> None:
        if personal_product is not None and personal_product.product_id != product.product_id:
            raise ValueError("personal_product phải cùng product_id")
        self.product = product
        self.personal_product = personal_product
        self.provider = provider
        self.vault = vault
        self.sealer = sealer
        self._clock = clock
        self._access: dict[str, tuple[str, str, float]] = {}  # key → (fingerprint credential, access token, hết hạn)
        self._lock = threading.Lock()

    def product_for(self, subject: str | None) -> ProductConfig:
        """Bộ scope của tài khoản: cá nhân (có subject) dùng `personal_product` nếu có."""
        return self.personal_product if subject and self.personal_product is not None else self.product

    def _product_of_key(self, key: str) -> ProductConfig:
        return self.product_for("personal" if "/u/" in key else None)

    # --- Đăng nhập ---

    def start(self, org_id: str, subject: str | None, *, return_hint: str | None, account_id: str | None = None,
              expected_label: str | None = None, return_path: str | None = None) -> str:
        org = check_org(org_id)
        login_hint = expected_label
        if account_id is not None:
            record = self.vault.get(account_path(self.product.product_id, org, subject, account_id))
            if record is None:
                raise ConnectorError(errors.ACCOUNT_NOT_FOUND, "không có tài khoản này để kết nối lại")
            login_hint = record.get("login_hint") or record.get("label")
        verifier, challenge = pkce_pair()
        state = self.sealer.seal(PendingLogin(self.product.product_id, org, subject, verifier, return_hint,
                                              account_id, expected_label, return_path))
        return self.provider.authorization_url(state=state, challenge=challenge, scopes=self.product_for(subject).scopes,
                                               login_hint=login_hint)

    def complete(self, pending: PendingLogin, code: str) -> dict[str, Any]:
        """Đổi code lấy credential, lưu tài khoản (thêm mới hoặc cập nhật cùng danh tính); trả view của tài khoản."""
        product = self.product_for(pending.subject)
        grant = self.provider.exchange(code=code, verifier=pending.verifier, scopes=product.scopes)
        account_id = account_id_for(self.product.product_id, grant.provider_user_id)

        def reject(reason: str) -> None:
            self.provider.revoke(grant.credentials)
            raise OAuthFlowError(reason)

        if not set(product.required_scopes) <= set(grant.scopes):
            reject("insufficient_scope")
        if pending.account_id is not None and pending.account_id != account_id:
            reject("account_mismatch")
        if pending.expected_label and grant.label.lower() != pending.expected_label.lower():
            reject("account_mismatch")
        key = account_path(self.product.product_id, pending.org_id, pending.subject, account_id)
        previous = self.vault.get(key)
        if previous is None and len(self._keys(pending.org_id, pending.subject)) >= self.product.max_accounts:
            reject("too_many_accounts")
        now = self._clock()
        record = {"account_id": account_id, "provider_user_id": grant.provider_user_id,
                  "label": grant.label[:MAX_LABEL_CHARS], "status": STATUS_CONNECTED, "scopes": sorted(grant.scopes),
                  "credentials": grant.credentials, "refresh_expires_at": grant.refresh_expires_at,
                  "connected_at": (previous or {}).get("connected_at") or now, "updated_at": now, "last_ok_at": now}
        if grant.assets is not None:
            record["assets"] = grant.assets
        self.vault.put(key, record)
        with self._lock:
            self._access.pop(key, None)
            if grant.access_token:
                self._access[key] = (_fingerprint(grant.credentials), grant.access_token,
                                     (grant.access_expires_at or now + 3600) - TOKEN_SKEW_SECONDS)
        if (previous and self.provider.revoke_on_replace and previous.get("credentials")
                and previous["credentials"] != grant.credentials):
            self.provider.revoke(previous["credentials"])
        if self._marked_default(pending.org_id, pending.subject) is None:
            self.set_default(pending.org_id, pending.subject, account_id)
        return self._view(record, default=self._default_id(pending.org_id, pending.subject) == account_id,
                          subject=pending.subject)

    # --- Đọc tài khoản ---

    def _keys(self, org_id: str, subject: str | None) -> list[str]:
        prefix = account_path(self.product.product_id, org_id, subject) + "/a/"
        return [key for key in self.vault.keys(prefix) if "/" not in key[len(prefix):]]

    def _marked_default(self, org_id: str, subject: str | None) -> str | None:
        marker = self.vault.get(account_path(self.product.product_id, org_id, subject) + "/default")
        account_id = (marker or {}).get("account_id")
        if isinstance(account_id, str) and self.vault.get(
                account_path(self.product.product_id, org_id, subject, account_id)) is not None:
            return account_id
        return None

    def _default_id(self, org_id: str, subject: str | None) -> str | None:
        """Tài khoản được đánh dấu mặc định; không có dấu (hoặc đã bị xóa) → tài khoản kết nối sớm nhất."""
        marked = self._marked_default(org_id, subject)
        if marked is not None:
            return marked
        records = self.records(org_id, subject)
        return records[0][1].get("account_id") if records else None

    def records(self, org_id: str, subject: str | None = None) -> list[tuple[str, dict[str, Any]]]:
        org = check_org(org_id)
        found = []
        for key in self._keys(org, subject):
            record = self.vault.get(key)
            if record is not None:
                found.append((key, record))
        return sorted(found, key=lambda item: (item[1].get("connected_at") or 0, item[0]))

    def _view(self, record: dict[str, Any], *, default: bool, subject: str | None = None) -> dict[str, Any]:
        health = account_health(record, self.product_for(subject), self._clock())
        return {"account_id": record.get("account_id"), "label": record.get("label"), "default": default,
                "status": STATUS_REAUTH if "reauth_required" in health["problems"] else STATUS_CONNECTED,
                "health": {key: health[key] for key in ("state", "problems", "action")},
                "scopes": record.get("scopes") or [], "missing_scopes": health["missing_scopes"],
                "write_access": health["write_access"], "connected_at": record.get("connected_at"),
                "last_ok_at": record.get("last_ok_at"), "last_error_code": record.get("last_error_code"),
                "last_error_at": record.get("last_error_at"), "expires_at": record.get("refresh_expires_at"),
                "rate_limited_until": record.get("rate_limited_until"),
                "assets_count": len(record["assets"]) if isinstance(record.get("assets"), list) else None}

    def accounts(self, org_id: str, subject: str | None = None) -> list[dict[str, Any]]:
        default = self._default_id(check_org(org_id), subject)
        return [self._view(record, default=record.get("account_id") == default, subject=subject)
                for _, record in self.records(org_id, subject)]

    def status(self, org_id: str, subject: str | None = None) -> dict[str, Any]:
        """Giao thức cũ (`/admin/oauth/status`): trạng thái tài khoản mặc định + số tài khoản."""
        views = self.accounts(org_id, subject)
        default = next((view for view in views if view["default"]), views[0] if views else None)
        if default is None:
            return {"status": STATUS_NOT_CONNECTED, "email": None, "label": None, "write_access": False, "accounts": 0}
        return {"status": default["status"], "email": default["label"] if EMAIL_LABEL_RE.match(default["label"] or "") else None,
                "label": default["label"], "write_access": default["write_access"], "accounts": len(views),
                "health": default["health"]["state"]}

    def subjects(self, org_id: str) -> list[str]:
        prefix = account_path(self.product.product_id, check_org(org_id), None) + "/u/"
        return sorted({key[len(prefix):].split("/", 1)[0] for key in self.vault.keys(prefix)})

    def resolve(self, org_id: str, subject: str | None, account: str | None) -> tuple[str, dict[str, Any]]:
        """Tài khoản cho lời gọi tool: `account` = id, nhãn (không phân biệt hoa thường) hoặc id phía nhà cung cấp;
        None/rỗng = tài khoản mặc định."""
        records = self.records(org_id, subject)
        if not records:
            who = "bạn" if subject else "tổ chức"
            raise ConnectorError(errors.NOT_CONNECTED, f"{who} chưa kết nối tài khoản {self.product.title} (trang Kết "
                                                       "nối của cAI)")
        wanted = (account or "").strip()[:MAX_ACCOUNT_ARG_CHARS]
        if not wanted:
            default = self._default_id(org_id, subject)
            return next(((key, record) for key, record in records if record.get("account_id") == default), records[0])
        lowered = wanted.lower()
        for key, record in records:
            if wanted in (record.get("account_id"), record.get("provider_user_id")) \
                    or str(record.get("label", "")).lower() == lowered:
                return key, record
        raise ConnectorError(errors.ACCOUNT_NOT_FOUND, f"không có tài khoản {self.product.title} '{wanted}' đã kết nối",
                             details={"accounts": [{"account_id": record.get("account_id"), "label": record.get("label")}
                                                   for _, record in records]})

    # --- Access token ---

    def access(self, org_id: str, subject: str | None, account: str | None, *, write: bool = False) -> AccessSession:
        key, record = self.resolve(org_id, subject, account)
        return self._session(key, record, write=write)

    def renew(self, session: AccessSession, *, write: bool = False) -> AccessSession:
        """Nhà cung cấp từ chối access token đang cache dù chưa hết hạn (bị thu hồi sớm, đổi khóa): bỏ cache rồi làm mới
        bằng credential **đã lưu** của đúng tài khoản đó (refresh token xoay vòng được lưu như `access`). Refresh token bị
        thu hồi → `reauth_required`. Dùng thay `verify` cho nhà cung cấp xoay refresh token (TikTok): `verify` không lưu
        refresh token mới nên token cũ sẽ hỏng."""
        self.forget_access(session.key)
        record = self.vault.get(session.key)
        if record is None:
            raise ConnectorError(errors.ACCOUNT_NOT_FOUND, "tài khoản vừa bị ngắt kết nối")
        return self._session(session.key, record, write=write)

    def _session(self, key: str, record: dict[str, Any], *, write: bool) -> AccessSession:
        now = self._clock()
        expires = record.get("refresh_expires_at")
        if record.get("status") == STATUS_REAUTH or (isinstance(expires, (int, float)) and expires <= now):
            if record.get("status") != STATUS_REAUTH:
                self._mark_reauth(key, record)
            raise ConnectorError(errors.REAUTH_REQUIRED, f"kết nối {self.product.title} ({record.get('label')}) đã hết "
                                                         "hạn hoặc bị thu hồi; cần kết nối lại ở trang Kết nối của cAI")
        granted = set(record.get("scopes") or ())
        product = self._product_of_key(key)
        if not set(product.required_scopes) <= granted:
            raise ConnectorError(errors.INSUFFICIENT_SCOPE, f"tài khoản {record.get('label')} chưa cấp đủ quyền đọc; "
                                                            "kết nối lại và cho phép các quyền được hỏi")
        if write and not set(product.write_scopes) <= granted:
            raise ConnectorError(errors.INSUFFICIENT_SCOPE, f"tài khoản {record.get('label')} chưa cấp quyền ghi; kết "
                                                            "nối lại ở trang Kết nối và cho phép quyền ghi")
        credentials = record.get("credentials") or {}
        fingerprint = _fingerprint(credentials)
        with self._lock:
            cached = self._access.get(key)
        if cached is not None and cached[0] == fingerprint and now < cached[2]:
            return AccessSession(key, record["account_id"], record.get("label", ""), cached[1], credentials, record)
        try:
            grant = self.provider.refresh(credentials)
        except InvalidGrant:
            self._mark_reauth(key, record)
            raise ConnectorError(errors.REAUTH_REQUIRED, f"kết nối {self.product.title} ({record.get('label')}) đã hết "
                                                         "hạn hoặc bị thu hồi; cần kết nối lại ở trang Kết nối của cAI") \
                from None
        if grant.credentials != credentials or grant.refresh_expires_at != record.get("refresh_expires_at"):
            # Nhà cung cấp xoay refresh token (TikTok) hoặc gia hạn: lưu credential mới trước khi dùng.
            record = record | {"credentials": grant.credentials, "refresh_expires_at": grant.refresh_expires_at,
                               "updated_at": now}
            self.vault.put(key, record)
        with self._lock:
            if grant.access_token:
                self._access[key] = (_fingerprint(grant.credentials), grant.access_token,
                                     (grant.access_expires_at or now + 3600) - TOKEN_SKEW_SECONDS)
        return AccessSession(key, record["account_id"], record.get("label", ""), grant.access_token,
                             grant.credentials, record)

    def clear_access_cache(self) -> None:
        """Bỏ mọi access token đã cache: lời gọi sau làm mới với nhà cung cấp (simulator thu hồi token, test)."""
        with self._lock:
            self._access.clear()

    def forget_access(self, key: str) -> None:
        """Bỏ access token đã cache của một tài khoản (nhà cung cấp trả 401): lời gọi sau làm mới; refresh token bị
        thu hồi thì lúc đó tài khoản thành `reauth_required`."""
        with self._lock:
            self._access.pop(key, None)

    def verify(self, key: str) -> bool:
        """Kiểm lại credential đã lưu với nhà cung cấp khi nhà cung cấp vừa từ chối access token (Meta mã 190): còn dùng
        được → True (lỗi là do quyền trên tài sản, không phải tài khoản); bị thu hồi/hết hạn → bản ghi
        `reauth_required` ngay (trang Kết nối hiện "Kết nối lại"), False."""
        record = self.vault.get(key)
        if record is None or not record.get("credentials"):
            return False
        try:
            self.provider.refresh(record["credentials"])
        except InvalidGrant:
            self._mark_reauth(key, record)
            return False
        return True

    def _mark_reauth(self, key: str, record: dict[str, Any]) -> None:
        # Bỏ credential (không dùng được nữa), giữ nhãn để trang Kết nối báo "cần kết nối lại" đúng tài khoản.
        self.vault.put(key, {name: value for name, value in record.items() if name != "credentials"}
                       | {"status": STATUS_REAUTH, "credentials": {}, "updated_at": self._clock()})
        with self._lock:
            self._access.pop(key, None)

    # --- Ghi nhận kết quả lời gọi (sức khỏe) ---

    def note_ok(self, key: str) -> None:
        now = self._clock()
        record = self.vault.get(key)
        if record is None:
            return
        stale = now - float(record.get("last_ok_at") or 0) > OK_PERSIST_SECONDS
        recovering = (record.get("last_error_at") or 0) > (record.get("last_ok_at") or 0)
        if stale or recovering or record.get("rate_limited_until"):
            record.pop("rate_limited_until", None)
            self.vault.put(key, record | {"last_ok_at": now})

    def note_error(self, key: str, code: str, *, retry_after: float | None = None) -> None:
        record = self.vault.get(key)
        if record is None:
            return
        now = self._clock()
        update: dict[str, Any] = {"last_error_code": code, "last_error_at": now}
        if code == errors.RATE_LIMITED and retry_after:
            update["rate_limited_until"] = now + retry_after
        if record.get("last_error_code") == code and now - float(record.get("last_error_at") or 0) < 60 \
                and "rate_limited_until" not in update:
            return
        self.vault.put(key, record | update)

    def update_assets(self, key: str, assets: list[dict[str, Any]]) -> None:
        record = self.vault.get(key)
        if record is not None and record.get("assets") != assets:
            self.vault.put(key, record | {"assets": assets})

    # --- Mặc định, ngắt kết nối ---

    def set_default(self, org_id: str, subject: str | None, account_id: str) -> None:
        org = check_org(org_id)
        if not ACCOUNT_ID_RE.match(account_id) or self.vault.get(
                account_path(self.product.product_id, org, subject, account_id)) is None:
            raise ConnectorError(errors.ACCOUNT_NOT_FOUND, "không có tài khoản này")
        self.vault.put(account_path(self.product.product_id, org, subject) + "/default", {"account_id": account_id})

    def disconnect(self, org_id: str, subject: str | None = None, account_id: str | None = None) -> dict[str, Any]:
        """Thu hồi với nhà cung cấp (nếu còn credential) rồi xóa; `account_id` None = mọi tài khoản của (org, subject)."""
        org = check_org(org_id)
        if account_id is not None and not ACCOUNT_ID_RE.match(account_id):
            raise ConnectorError(errors.ACCOUNT_NOT_FOUND, "account_id không hợp lệ")
        targets = [(key, record) for key, record in self.records(org, subject)
                   if account_id is None or record.get("account_id") == account_id]
        revoked = 0
        for key, record in targets:
            if record.get("credentials") and self.provider.revoke(record["credentials"]):
                revoked += 1
            self.vault.delete(key)
            with self._lock:
                self._access.pop(key, None)
        marker = account_path(self.product.product_id, org, subject) + "/default"
        if account_id is None or self._marked_default(org, subject) is None:
            self.vault.delete(marker)
        return {"had_account": bool(targets), "removed": len(targets), "revoked": revoked == len(targets) and
                bool(targets), "revoked_count": revoked}

    def forget_org(self, org_id: str) -> dict[str, Any]:
        """Xóa dữ liệu org (Spec 113 của bước 3): thu hồi + xóa mọi tài khoản org và cá nhân của org."""
        org = check_org(org_id)
        total = self.disconnect(org)
        removed, revoked = total["removed"], total["revoked_count"]
        for subject in self.subjects(org):
            result = self.disconnect(org, subject)
            removed += result["removed"]
            revoked += result["revoked_count"]
        for key in self.vault.keys(account_path(self.product.product_id, org, None) + "/"):
            self.vault.delete(key)
        return {"removed": removed, "revoked": revoked}


def _fingerprint(credentials: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(credentials, sort_keys=True).encode("utf-8")).hexdigest()
