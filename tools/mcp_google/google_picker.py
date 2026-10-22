"""Chọn file và thư mục Drive cho cAI bằng Google Picker (Spec 131 §5, ADR 025).

Hồ sơ `picked` chỉ xin `drive.file`: cAI đọc được file người dùng chọn cho cAI và file cAI tạo. Trang chọn file nằm
trên chính server Google (đường `/oauth/google/*` công khai như callback OAuth):

1. cAI gọi `POST /admin/picker/start` (bearer + `X-Cai-Org-Id`; body `{account_id, subject?, return_hint?,
   return_path?}`) → `{picker_url, expires_in}`. URL mang state niêm phong của kit (`purpose: picker`, org, người,
   tài khoản, email, hạn 10 phút); callback OAuth không nhận state này.
2. Trình duyệt mở `GET /oauth/google/picker?state=`. Chế độ thật: Google Identity Services (token client, `drive.file`,
   `login_hint` = email tài khoản) lấy access token **trong trình duyệt**, Google Picker cho chọn nhiều file và thư mục
   (API key giới hạn referrer, app id = số project). Token của server không xuống trình duyệt, token của trình duyệt
   không lên server (không thu hồi token trình duyệt: thu hồi là thu hồi cả quyền của app với tài khoản đó). Chế độ
   fake: danh sách file của fixture, chọn bằng ô đánh dấu.
3. Trang gửi `POST /oauth/google/picker/picked` `{state, items: [{id, name?, mimeType?}]}` (JSON, hoặc form ở trang
   fake). Server dùng state một lần, kiểm từng mục bằng token **của server** (`files.get`; mục tài khoản không đọc được
   bị bỏ qua, ví dụ chọn bằng tài khoản Google khác), thư mục thì thử liệt kê con: thấy con → `contents: listed`, không
   thấy → `picked_only` (chỉ thư mục, chọn từng file bên trong). Mục đã chọn lưu vào bản ghi tài khoản (`picked`, tối đa
   500, mới nhất trước) và thành tài sản của tài khoản (`/admin/assets`: `drive_file` / `drive_folder`). Xong thì chuyển
   về trang Kết nối của cAI `?connector=<gợi ý>&picker=picked&count=<n>&account=<id>`.

`PickedView` (chỉ chế độ fake, hồ sơ `picked`): FakeBackend nhìn như `drive.file`, chỉ thấy mục đã chọn, con của thư
mục đã chọn và file do cAI tạo; chế độ thật thì Google tự giới hạn.
"""

import html
import json
import os
import re
import secrets
import sys
import threading
import time
import urllib.parse
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # thư mục tools/

import anyio  # noqa: E402
from starlette.requests import Request  # noqa: E402
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response  # noqa: E402

from connector_kit import errors  # noqa: E402
from connector_kit.accounts import (  # noqa: E402
    ACCOUNT_ID_RE, RETURN_HINT_RE, AccountManager, PendingLogin, check_org, check_return_path, check_subject,
)
from connector_kit.app import ORG_HEADER, ConnectorApp, admin_error, page, return_base  # noqa: E402
from connector_kit.errors import ConnectorError  # noqa: E402

from google_backend import FOLDER_MIME, BackendError, check_file_id  # noqa: E402

PICKER_PATH = "/oauth/google/picker"
PICKED_PATH = "/oauth/google/picker/picked"
START_PATH = "/admin/picker/start"
PURPOSE = "picker"
API_KEY_ENV = "CAI_GOOGLE_PICKER_API_KEY"
APP_ID_ENV = "CAI_GOOGLE_PICKER_APP_ID"
DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file"
MAX_PER_PICK = 50
MAX_PICKED = 500
MAX_BODY_BYTES = 64_000
KIND_FILE, KIND_FOLDER = "drive_file", "drive_folder"
CONTENTS_LISTED, CONTENTS_PICKED_ONLY = "listed", "picked_only"
APP_ID_RE = re.compile(r"^[0-9]{1,20}$")
API_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{20,100}$")


@dataclass(frozen=True)
class PickerKeys:
    """API key của Picker (giới hạn theo HTTP referrer và Picker API) và số project Google Cloud (app id)."""

    api_key: str
    app_id: str


def keys_from_env() -> PickerKeys | None:
    """Cả hai biến có mặt và đúng dạng → `PickerKeys`; thiếu cả hai → None (chưa cấu hình); thiếu một hoặc sai dạng
    → dừng khởi động (cấu hình sai, không âm thầm tắt)."""
    api_key = os.environ.get(API_KEY_ENV, "").strip()
    app_id = os.environ.get(APP_ID_ENV, "").strip()
    if not api_key and not app_id:
        return None
    if not API_KEY_RE.match(api_key) or not APP_ID_RE.match(app_id):
        raise SystemExit(f"{API_KEY_ENV} và {APP_ID_ENV} phải cùng có (API key của Picker và số project Google Cloud)")
    return PickerKeys(api_key, app_id)


def picked_of(record: dict[str, Any] | None) -> list[dict[str, Any]]:
    value = (record or {}).get("picked")
    return [item for item in value if isinstance(item, dict) and item.get("id")] if isinstance(value, list) else []


def asset_view(item: dict[str, Any]) -> dict[str, Any]:
    """Tài sản của tài khoản (Spec 130 §8): `status` của thư mục là `listed` / `picked_only`."""
    view = {"id": str(item["id"]), "name": str(item.get("name") or item["id"]), "kind": item.get("kind") or KIND_FILE}
    if item.get("kind") == KIND_FOLDER and item.get("contents"):
        view["status"] = str(item["contents"])
    if item.get("url"):
        view["url"] = str(item["url"])
    return view


def picked_assets(manager: AccountManager) -> Callable[[Any, str | None], list[dict[str, Any]]]:
    """Lister tài sản cho `ConnectorApp(assets=...)`: mục đã chọn của tài khoản, lọc theo `kind`."""
    def lister(session: Any, kind: str | None) -> list[dict[str, Any]]:
        items = [asset_view(item) for item in picked_of(manager.vault.get(session.key))]
        return [item for item in items if kind is None or item["kind"] == kind]

    return lister


class PickedStore:
    """Ghi mục đã chọn vào bản ghi tài khoản trong vault (khóa trong process: hai lần chọn cùng lúc không mất mục)."""

    def __init__(self, manager: AccountManager, *, clock: Callable[[], float] = time.time) -> None:
        self.manager = manager
        self._clock = clock
        self._lock = threading.Lock()

    def add(self, key: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        with self._lock:
            record = self.manager.vault.get(key)
            if record is None:
                raise ConnectorError(errors.ACCOUNT_NOT_FOUND, "tài khoản đã bị ngắt trong lúc chọn file")
            now = self._clock()
            fresh = {item["id"]: item | {"picked_at": now} for item in items}
            kept = [item for item in picked_of(record) if item["id"] not in fresh]
            merged = (list(fresh.values()) + kept)[:MAX_PICKED]
            self.manager.vault.put(key, record | {"picked": merged, "assets": [asset_view(item) for item in merged]})
            return merged


class PickedView:
    """FakeBackend nhìn qua `drive.file` (hồ sơ `picked`, chế độ fake): chỉ mục đã chọn, con cháu của thư mục đã chọn
    có `contents: listed`, file do cAI tạo. Mục khác như không tồn tại (`not_found`), giống Google."""

    _BY_ID = frozenset({"metadata", "parents", "document_text", "file_text", "sheet_titles", "sheet_properties",
                        "values", "grid", "append_values", "update_values", "insert_rows", "delete_rows",
                        "format_range", "set_note"})

    def __init__(self, backend: Any, picked: list[dict[str, Any]], created: set[str]) -> None:
        self._backend = backend
        self._files = {item["id"] for item in picked if item.get("kind") != KIND_FOLDER}
        self._folders = {item["id"] for item in picked if item.get("kind") == KIND_FOLDER
                         and item.get("contents") == CONTENTS_LISTED}
        self._picked_folders = {item["id"] for item in picked if item.get("kind") == KIND_FOLDER}
        self._created = created

    def visible(self, file_id: str) -> bool:
        if file_id in self._files or file_id in self._picked_folders or file_id in self._created:
            return True
        seen: set[str] = set()
        frontier = [file_id]
        while frontier:
            current = frontier.pop()
            if current in seen:
                continue
            seen.add(current)
            try:
                parents = self._backend.parents(current)
            except BackendError:
                return False
            if set(parents) & self._folders:
                return True
            frontier.extend(parents)
        return False

    def _check(self, file_id: str) -> None:
        if not self.visible(file_id):
            raise BackendError("not_found", "không tìm thấy file, hoặc file chưa được chọn cho cAI (hồ sơ drive.file: "
                                            "chọn file ở trang Kết nối › Chọn file cho cAI)")

    def __getattr__(self, name: str) -> Any:
        attr = getattr(self._backend, name)
        if name not in self._BY_ID or not callable(attr):
            return attr

        def guarded(file_id: str, *args: Any, **kwargs: Any) -> Any:
            self._check(file_id)
            return attr(file_id, *args, **kwargs)

        return guarded

    def search(self, query: str, limit: int, *, parents: list[str] | None = None) -> list[dict[str, Any]]:
        found = self._backend.search(query, 10_000, parents=parents)
        return [item for item in found if self.visible(item["file_id"])][:limit]

    def list_folder(self, folder_id: str) -> list[dict[str, Any]]:
        self._check(folder_id)
        return [item for item in self._backend.list_folder(folder_id) if self.visible(item["file_id"])]

    def create_file(self, name: str, mime_type: str, upload_mime: str, content: bytes,
                    folder_id: str | None) -> dict[str, Any]:
        if folder_id:
            self._check(folder_id)  # tạo trong thư mục cần thấy thư mục đó
        result = self._backend.create_file(name, mime_type, upload_mime, content, folder_id)
        self._created.add(result["file_id"])
        return result


def _state_body(raw: Any) -> str:
    return raw if isinstance(raw, str) and 0 < len(raw) <= 4096 else ""


def _items_of(raw: Any) -> list[dict[str, str]] | None:
    """Mục do trang gửi: id đúng dạng, tối đa `MAX_PER_PICK`, bỏ trùng; tên và mime chỉ để hiển thị khi server không đọc
    được (server luôn lấy lại tên và mime bằng `files.get`)."""
    if not isinstance(raw, list) or not raw or len(raw) > MAX_PER_PICK:
        return None
    items: dict[str, dict[str, str]] = {}
    for entry in raw:
        if not isinstance(entry, dict):
            return None
        try:
            file_id = check_file_id(str(entry.get("id") or ""))
        except BackendError:
            return None
        items.setdefault(file_id, {"id": file_id, "name": str(entry.get("name") or "")[:300]})
    return list(items.values())


def register_picker(connector: ConnectorApp, workspace: Any, keys: PickerKeys | None, *,
                    fake_files: Callable[[], list[dict[str, Any]]] | None = None,
                    client_id: Callable[[], str] = lambda: "", origin: Callable[[], str]) -> PickedStore:
    """Route Picker trên server Google. `origin()` = origin công khai của server (theo redirect URI OAuth);
    `fake_files()` = danh sách file của chế độ fake (None = chế độ thật)."""
    manager: AccountManager = workspace.manager
    store = PickedStore(manager)
    sealer = manager.sealer
    connector.public_paths |= {PICKER_PATH, PICKED_PATH}
    server = connector.server

    @server.custom_route(START_PATH, methods=["POST"], include_in_schema=False)
    async def start(request: Request) -> Response:
        try:
            org = check_org(request.headers.get(ORG_HEADER))
        except ConnectorError:
            return admin_error(400, "invalid_org", f"thiếu hoặc sai header {ORG_HEADER}")
        raw = await request.body()
        try:
            body = json.loads(raw or b"{}") if len(raw) <= MAX_BODY_BYTES else None
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return admin_error(400, "invalid_body", "body phải là JSON object")
        account_id = body.get("account_id")
        hint = body.get("return_hint")
        raw_subject = body.get("subject")
        subject = check_subject(raw_subject) if raw_subject is None or isinstance(raw_subject, str) else None
        if raw_subject not in (None, "") and subject is None:
            return admin_error(400, "invalid_subject", "subject không hợp lệ")
        try:
            return_path = check_return_path(body.get("return_path"))
        except ValueError as invalid:
            return admin_error(400, "invalid_body", str(invalid))
        if not isinstance(account_id, str) or not ACCOUNT_ID_RE.match(account_id):
            return admin_error(400, "invalid_account", "thiếu hoặc sai account_id")
        if hint is not None and (not isinstance(hint, str) or not RETURN_HINT_RE.match(hint)):
            return admin_error(400, "invalid_return_hint", "sai return_hint")
        if fake_files is None and keys is None:
            return admin_error(409, "picker_not_configured", f"Google Picker chưa cấu hình ({API_KEY_ENV}, {APP_ID_ENV})")

        def seal() -> dict[str, Any]:
            key, record = manager.resolve(org, subject, account_id)
            if record.get("status") != "connected":
                raise ConnectorError(errors.REAUTH_REQUIRED, "tài khoản cần kết nối lại trước khi chọn file")
            state = sealer.seal(PendingLogin(manager.product.product_id, org, subject, secrets.token_urlsafe(16), hint,
                                             account_id, str(record.get("label") or ""), return_path, purpose=PURPOSE))
            return {"picker_url": f"{origin()}{PICKER_PATH}?{urllib.parse.urlencode({'state': state})}",
                    "expires_in": int(sealer.ttl_seconds)}

        try:
            return JSONResponse(await anyio.to_thread.run_sync(seal))
        except ConnectorError as error:
            status = 404 if error.code in {errors.ACCOUNT_NOT_FOUND, errors.NOT_CONNECTED} else 409
            return admin_error(status, error.code, error.message)

    def pending_of(state: str, *, consume: bool) -> PendingLogin | None:
        pending = sealer.consume(state) if consume else sealer.peek(state)
        if pending is None or pending.purpose != PURPOSE or pending.product != manager.product.product_id:
            return None
        return pending

    def invalid() -> Response:
        back = html.escape(connector.return_url, quote=True)
        return page("Phiên chọn file không hợp lệ",
                    "<p>Phiên chọn file đã hết hạn hoặc đã dùng. Quay lại trang Kết nối của cAI và bấm "
                    f'<strong>Chọn file cho cAI</strong> lần nữa.</p><p><a href="{back}">Về trang Kết nối</a></p>', 400)

    @server.custom_route(PICKER_PATH, methods=["GET"], include_in_schema=False)
    async def picker_page(request: Request) -> Response:
        state = _state_body(request.query_params.get("state"))
        pending = pending_of(state, consume=False) if state else None
        if pending is None:
            return invalid()
        if fake_files is not None:
            return fake_page(state, pending, fake_files(), return_origin=origin_of(connector.return_url))
        if keys is None:
            return page("Google Picker chưa cấu hình",
                        "<p>Quản trị viên cần đặt API key của Google Picker cho server Google của cAI.</p>", 503)
        return real_page(state, pending, keys, client_id())

    @server.custom_route(PICKED_PATH, methods=["POST"], include_in_schema=False)
    async def picked(request: Request) -> Response:
        raw = await request.body()
        is_json = request.headers.get("content-type", "").split(";")[0].strip() == "application/json"
        if len(raw) > MAX_BODY_BYTES:
            return JSONResponse({"error": {"code": "invalid_body", "message": "body quá lớn"}}, status_code=413)
        if is_json:
            try:
                body = json.loads(raw or b"{}")
            except ValueError:
                body = None
        else:
            form = urllib.parse.parse_qs(raw.decode("utf-8", "replace"), max_num_fields=MAX_PER_PICK + 2)
            names = json.loads(form.get("names", ["{}"])[0] or "{}") if form.get("names") else {}
            body = {"state": (form.get("state") or [""])[0],
                    "items": [{"id": value, "name": (names or {}).get(value, "")} for value in form.get("item", [])]}
        if not isinstance(body, dict):
            return JSONResponse({"error": {"code": "invalid_body", "message": "body phải là JSON object"}},
                                status_code=400)
        state = _state_body(body.get("state"))
        items = _items_of(body.get("items"))
        if items is None:
            message = f"chọn từ 1 đến {MAX_PER_PICK} mục"
            if not is_json:
                return page("Chưa chọn mục nào", f"<p>Hãy {message} rồi bấm Chọn.</p>", 400)
            return JSONResponse({"error": {"code": "invalid_items", "message": message}}, status_code=400)
        pending = pending_of(state, consume=True) if state else None
        if pending is None:
            return invalid() if not is_json else JSONResponse(
                {"error": {"code": "invalid_state", "message": "phiên chọn file không hợp lệ hoặc đã dùng"}},
                status_code=400)

        def save() -> dict[str, Any]:
            session = manager.access(pending.org_id, pending.subject, pending.account_id)
            source = workspace.picker_source(session, pending.org_id, pending.subject)
            checked, skipped = [], []
            for item in items:
                try:
                    meta = source.metadata(item["id"])
                except BackendError as error:
                    skipped.append({"id": item["id"], "name": item["name"], "code": error.code})
                    continue
                entry = {"id": meta["file_id"], "name": meta["name"], "mime_type": meta["mime_type"],
                         "kind": KIND_FOLDER if meta["mime_type"] == FOLDER_MIME else KIND_FILE,
                         "url": meta.get("link")}
                if entry["kind"] == KIND_FOLDER:
                    try:
                        children = source.list_folder(meta["file_id"])
                    except BackendError:
                        children = []
                    entry["contents"] = CONTENTS_LISTED if children else CONTENTS_PICKED_ONLY
                checked.append(entry)
            if checked:
                store.add(session.key, checked)
                manager.note_ok(session.key)
            return {"account_id": session.account_id, "added": len(checked), "skipped": skipped}

        try:
            result = await anyio.to_thread.run_sync(save)
        except ConnectorError as error:
            if not is_json:
                return page("Chưa lưu được mục đã chọn", f"<p>{html.escape(error.message)}</p>", 409)
            return JSONResponse(error.body(), status_code=409)
        query = {key: value for key, value in (("connector", pending.return_hint), ("picker", "picked"),
                                               ("count", str(result["added"])), ("skipped", str(len(result["skipped"]))),
                                               ("account", result["account_id"])) if value}
        base = return_base(connector.return_url, pending.return_path)
        back = f"{base}{'&' if urllib.parse.urlsplit(base).query else '?'}{urllib.parse.urlencode(query)}"
        print(f"{connector.log_prefix} org {pending.org_id}: chọn {result['added']} mục Drive cho tài khoản "
              f"{result['account_id']} (bỏ qua {len(result['skipped'])})", file=sys.stderr)
        if not is_json:
            return RedirectResponse(back, status_code=303)
        return JSONResponse(result | {"return_url": back})

    return store


def _headers(csp: str) -> dict[str, str]:
    return {"Cache-Control": "no-store", "Content-Security-Policy": csp, "X-Frame-Options": "DENY",
            "Referrer-Policy": "strict-origin-when-cross-origin", "X-Content-Type-Options": "nosniff"}


_STYLE = ("body{font-family:system-ui,sans-serif;max-width:40rem;margin:2rem auto;padding:0 1rem;line-height:1.5}"
          "button{font:inherit;padding:.5rem 1rem;border-radius:.5rem;border:1px solid #888;cursor:pointer}"
          "button.primary{background:#111;color:#fff;border-color:#111}ul{list-style:none;padding:0}"
          "li{padding:.25rem 0}.muted{color:#555;font-size:.9rem}")


def origin_of(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}"


def fake_page(state: str, pending: PendingLogin, files: list[dict[str, Any]], *, return_origin: str) -> HTMLResponse:
    """Picker giả (chế độ fake): form thường, không JavaScript. `form-action` của CSP áp cả cho chuyển hướng sau khi
    gửi form, nên phải cho phép origin trang Kết nối của cAI (server trả 303 về đó)."""
    rows = "".join(
        f'<li><label><input type="checkbox" name="item" value="{html.escape(item["file_id"], quote=True)}"> '
        f'{html.escape(item["name"])} <span class="muted">'
        f'({"thư mục" if item["mime_type"] == FOLDER_MIME else "file"})</span></label></li>' for item in files)
    names = html.escape(json.dumps({item["file_id"]: item["name"] for item in files}, ensure_ascii=False), quote=True)
    body = (f"<p><strong>Chế độ fake: không gọi Google.</strong> Tài khoản: {html.escape(pending.expected_label or '')}"
            "</p><p>Chọn file và thư mục cho cAI đọc (như Google Picker).</p>"
            f'<form method="post" action="{PICKED_PATH}"><input type="hidden" name="state" '
            f'value="{html.escape(state, quote=True)}"><input type="hidden" name="names" value="{names}">'
            f'<ul aria-label="File trong Google Drive (giả lập)">{rows}</ul>'
            '<button class="primary" type="submit">Chọn</button></form>')
    return HTMLResponse(
        f'<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" '
        f'content="width=device-width, initial-scale=1"><title>Chọn file cho cAI (giả lập)</title>'
        f"<style>{_STYLE}</style></head><body><h1>Chọn file cho cAI (giả lập)</h1>{body}</body></html>",
        headers=_headers(f"default-src 'none'; style-src 'unsafe-inline'; form-action 'self' {return_origin}"))


_REAL_SCRIPT = """
const cfg = JSON.parse(document.getElementById('cai-picker').textContent);
const button = document.getElementById('open');
const status = document.getElementById('status');
let tokenClient = null, pickerReady = false;
function say(text) { status.textContent = text; }
function ready() { if (tokenClient && pickerReady) { button.disabled = false; say(''); } }
window.caiGapiLoaded = () => gapi.load('picker', () => { pickerReady = true; ready(); });
window.caiGisLoaded = () => {
  tokenClient = google.accounts.oauth2.initTokenClient({
    client_id: cfg.clientId, scope: cfg.scope, login_hint: cfg.loginHint, prompt: '',
    callback: (response) => {
      if (response.error) { say('Google từ chối cấp quyền (' + response.error + '). Thử lại.'); return; }
      showPicker(response.access_token);
    },
    error_callback: () => say('Cửa sổ đăng nhập Google bị đóng hoặc bị chặn. Bấm lại nút bên dưới.'),
  });
  ready();
};
button.addEventListener('click', () => tokenClient.requestAccessToken({ prompt: '', login_hint: cfg.loginHint }));
function showPicker(token) {
  const view = new google.picker.DocsView(google.picker.ViewId.DOCS).setIncludeFolders(true).setSelectFolderEnabled(true);
  new google.picker.PickerBuilder()
    .setDeveloperKey(cfg.apiKey).setAppId(cfg.appId).setOAuthToken(token).setLocale(cfg.locale)
    .setOrigin(window.location.origin).addView(view)
    .enableFeature(google.picker.Feature.MULTISELECT_ENABLED).enableFeature(google.picker.Feature.SUPPORT_DRIVES)
    .setMaxItems(cfg.maxItems).setCallback(picked).build().setVisible(true);
}
async function picked(data) {
  const action = data[google.picker.Response.ACTION];
  if (action === google.picker.Action.CANCEL) { say('Chưa chọn gì. Bấm nút bên dưới để chọn lại.'); return; }
  if (action !== google.picker.Action.PICKED) return;
  const items = data[google.picker.Response.DOCUMENTS].map((doc) => ({
    id: doc[google.picker.Document.ID], name: doc[google.picker.Document.NAME],
    mimeType: doc[google.picker.Document.MIME_TYPE] }));
  say('Đang lưu ' + items.length + ' mục…');
  button.disabled = true;
  try {
    const response = await fetch(cfg.pickedPath, { method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ state: cfg.state, items }) });
    const body = await response.json();
    if (!response.ok) { say((body.error && body.error.message) || 'Không lưu được mục đã chọn.'); return; }
    window.location.assign(body.return_url);
  } catch (error) { say('Không gửi được mục đã chọn về cAI. Thử lại.'); button.disabled = false; }
}
"""


def real_page(state: str, pending: PendingLogin, keys: PickerKeys, client_id: str) -> HTMLResponse:
    nonce = secrets.token_urlsafe(16)
    config = {"state": state, "pickedPath": PICKED_PATH, "apiKey": keys.api_key, "appId": keys.app_id,
              "clientId": client_id, "scope": DRIVE_FILE_SCOPE, "loginHint": pending.expected_label or "",
              "locale": "vi", "maxItems": MAX_PER_PICK}
    # `</` trong JSON không đóng được thẻ script.
    data = json.dumps(config, ensure_ascii=False).replace("</", "<\\/")
    label = html.escape(pending.expected_label or "tài khoản Google đã kết nối")
    body = (f"<p>Chọn file và thư mục trong Google Drive của <strong>{label}</strong> cho cAI đọc. cAI chỉ thấy những "
            "gì bạn chọn ở đây và file cAI tự tạo.</p>"
            '<p><button id="open" class="primary" type="button" disabled>Chọn file trong Google Drive</button></p>'
            '<p id="status" class="muted" role="status">Đang tải Google Picker…</p>'
            '<p class="muted">Chọn thư mục: nếu Google cho cAI đọc các file bên trong, cAI đọc cả thư mục; nếu không, '
            "trang Kết nối sẽ nhắc bạn chọn từng file.</p>")
    script = (f'<script id="cai-picker" type="application/json" nonce="{nonce}">{data}</script>'
              f'<script nonce="{nonce}">{_REAL_SCRIPT}</script>'
              f'<script nonce="{nonce}" async defer src="https://apis.google.com/js/api.js?onload=caiGapiLoaded">'
              "</script>"
              f'<script nonce="{nonce}" async defer src="https://accounts.google.com/gsi/client" '
              'onload="caiGisLoaded()"></script>')
    csp = (f"default-src 'none'; script-src 'nonce-{nonce}' 'strict-dynamic' https://apis.google.com "
           "https://accounts.google.com; style-src 'unsafe-inline' https://accounts.google.com; "
           "img-src https: data:; connect-src 'self' https://accounts.google.com https://www.googleapis.com "
           "https://content.googleapis.com; frame-src https://docs.google.com https://accounts.google.com "
           "https://content.googleapis.com https://drive.google.com; form-action 'self'; base-uri 'none'")
    return HTMLResponse(
        f'<!doctype html><html lang="vi"><head><meta charset="utf-8"><meta name="viewport" '
        f'content="width=device-width, initial-scale=1"><title>Chọn file cho cAI</title><style>{_STYLE}</style>'
        f"</head><body><h1>Chọn file cho cAI</h1>{body}{script}</body></html>", headers=_headers(csp))
