"""Nguồn dữ liệu của MCP server Google (Spec 016 §1, Spec 018): Google API thật hoặc fake tổng hợp.

Hai backend cùng giao diện, trả dict thuần để `server.py` đóng gói thành kết quả tool:

- `GoogleApiBackend`: gọi Drive v3 / Sheets v4 / Calendar v3 bằng `urllib` (stdlib, như `backend/integrations/google_*`)
  với access token từ một nguồn có `.get()`: OAuth của org hoặc của người dùng (`oauth.OrgAccessToken`, Spec 018/032,
  mặc định) hoặc service account (`ServiceAccountToken`: JWT RS256 → access token). Scope đọc `drive.readonly` +
  `spreadsheets.readonly` + `calendar.readonly`; tool ghi (Spec 023/032) cần thêm `WRITE_SCOPES` (OAuth:
  `spreadsheets` + `drive.file` + `calendar.events`) hoặc `SERVICE_ACCOUNT_SCOPES` (service account: `drive` +
  `spreadsheets`, bị giới hạn bởi file/thư mục được chia sẻ cho service account).
  Ký JWT dùng `pyjwt[crypto]` có sẵn trong môi trường backend qua dependency của MCP SDK (không thêm
  dependency mới). Key đọc từ file ngoài repo (`CAI_GOOGLE_SA_KEY_FILE`); token chỉ nằm trong bộ nhớ process,
  không log, không vào kết quả hay lỗi.
- `FakeBackend`: dữ liệu tổng hợp trong `fixtures/drive.json` và `fixtures/calendar.json` (Spec 032, mỗi account
  một instance), không gọi mạng (test, E2E, dev không có key).

Không import code của backend cAI (server chạy tách biệt, chỉ nói chuyện với cAI qua MCP). Logic gọi API
viết lại gọn ở đây vì `backend/integrations/google_*` dùng OAuth refresh token của tài khoản ingestion và
kéo theo kiểu dữ liệu của harness/knowledge.
"""

import csv
import io
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

# Scope đọc (Spec 016/018/032): bắt buộc khi kết nối OAuth. `calendar.readonly` thêm từ Spec 032 — account kết
# nối trước Spec 032 phải kết nối lại một lần để nhận scope này.
SCOPES = ("https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/spreadsheets.readonly",
          "https://www.googleapis.com/auth/calendar.readonly")
# Scope ghi (Spec 023, Spec 032) của OAuth: `spreadsheets` (sửa Sheets có sẵn mà tài khoản có quyền Editor) +
# `drive.file` (chỉ file app tạo/được mở bằng app: tạo Docs/Sheets/text mới) + `calendar.events` (tạo/sửa/xóa sự
# kiện). Account kết nối trước không có các scope này.
WRITE_SCOPES = ("https://www.googleapis.com/auth/spreadsheets", "https://www.googleapis.com/auth/drive.file",
                "https://www.googleapis.com/auth/calendar.events")
# Service account không có màn đồng ý; nó chỉ thấy file/thư mục được chia sẻ cho chính nó, nên `drive` bị giới hạn bởi
# việc chia sẻ (ghi được khi được chia sẻ quyền Editor, kể cả tạo file trong thư mục chia sẻ — `drive.file` không cho).
SERVICE_ACCOUNT_SCOPES = ("https://www.googleapis.com/auth/drive", "https://www.googleapis.com/auth/spreadsheets")
FOLDER_MIME = "application/vnd.google-apps.folder"
DOC_MIME = "application/vnd.google-apps.document"
SHEET_MIME = "application/vnd.google-apps.spreadsheet"
# File văn bản đọc được nguyên văn (text/plain, text/markdown, text/csv...).
TEXT_MIME_PREFIX = "text/"
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
DRIVE_UPLOAD_URL = "https://www.googleapis.com/upload/drive/v3/files"
SHEETS_URL = "https://sheets.googleapis.com/v4/spreadsheets"
CALENDAR_URL = "https://www.googleapis.com/calendar/v3"
HTTP_TIMEOUT_SECONDS = 20
# Trần byte đọc một file text từ Drive trước khi cắt theo ký tự (tránh tải file lớn vào bộ nhớ).
MAX_DOWNLOAD_BYTES = 512_000
# Số sheet tối đa đọc trong `drive_read` của một spreadsheet.
MAX_SHEETS_PER_FILE = 10
FILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,200}$")
# calendar_id: "primary", id của calendar, hoặc id nhóm (vd `en.vietnam#holiday@group.v.calendar.google.com`).
CALENDAR_ID_RE = re.compile(r"^[A-Za-z0-9_.@#-]{1,200}$")
TOKEN_SKEW_SECONDS = 120

Opener = Callable[[urllib.request.Request, float], Any]


class BackendError(Exception):
    """Lỗi có cấu trúc: `code` ổn định (`not_found`, `unsupported_file_type`, `google_error`, ...)."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def check_file_id(value: str) -> str:
    value = value.strip()
    if not FILE_ID_RE.match(value):
        raise BackendError("invalid_argument", "file_id không hợp lệ")
    return value


def check_calendar_id(value: str) -> str:
    value = value.strip() or "primary"
    if not CALENDAR_ID_RE.match(value):
        raise BackendError("invalid_argument", "calendar_id không hợp lệ")
    return value


def check_event_id(value: str) -> str:
    value = value.strip()
    if not FILE_ID_RE.match(value):
        raise BackendError("invalid_argument", "event_id không hợp lệ")
    return value


def default_opener(request: urllib.request.Request, timeout: float) -> Any:
    return urllib.request.urlopen(request, timeout=timeout)  # noqa: S310 — URL cố định của Google


class ServiceAccountToken:
    """Access token của service account; làm mới trước khi hết hạn."""

    def __init__(self, key: dict[str, Any], *, opener: Opener = default_opener,
                 clock: Callable[[], float] = time.time) -> None:
        missing = [name for name in ("client_email", "private_key", "token_uri") if not key.get(name)]
        if missing or key.get("type") != "service_account":
            raise BackendError("not_configured", "file key không phải service account hợp lệ")
        self._key = key
        self._opener = opener
        self._clock = clock
        self._token: str | None = None
        self._expires_at = 0.0
        self._lock = threading.Lock()

    @classmethod
    def from_file(cls, path: Path, **kwargs: Any) -> "ServiceAccountToken":
        try:
            key = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise BackendError("not_configured", "không đọc được file key service account") from None
        return cls(key, **kwargs)

    @property
    def client_email(self) -> str:
        return str(self._key["client_email"])

    def assertion(self) -> str:
        import jwt  # pyjwt[crypto], có trong môi trường backend qua MCP SDK

        now = int(self._clock())
        claims = {"iss": self._key["client_email"], "scope": " ".join(SERVICE_ACCOUNT_SCOPES), "aud": self._key["token_uri"],
                  "iat": now, "exp": now + 3600}
        headers = {"kid": self._key["private_key_id"]} if self._key.get("private_key_id") else None
        return jwt.encode(claims, self._key["private_key"], algorithm="RS256", headers=headers)

    def get(self) -> str:
        with self._lock:
            if self._token is not None and self._clock() < self._expires_at:
                return self._token
            body = urllib.parse.urlencode({"grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                                           "assertion": self.assertion()}).encode("utf-8")
            request = urllib.request.Request(str(self._key["token_uri"]), data=body, method="POST",
                                             headers={"Content-Type": "application/x-www-form-urlencoded"})
            try:
                with self._opener(request, HTTP_TIMEOUT_SECONDS) as response:
                    payload = json.loads(response.read().decode("utf-8"))
            except urllib.error.HTTPError as error:
                raise BackendError("google_error", f"Google từ chối cấp token cho service account (HTTP {error.code})") from None
            except (urllib.error.URLError, OSError, ValueError):
                raise BackendError("google_error", "không gọi được Google token endpoint") from None
            token = payload.get("access_token")
            if not token:
                raise BackendError("google_error", "Google không trả access_token")
            self._token = str(token)
            self._expires_at = self._clock() + float(payload.get("expires_in", 3600)) - TOKEN_SKEW_SECONDS
            return self._token


class GoogleApiBackend:
    """Drive v3 + Sheets v4 chỉ đọc; `token.get()` trả access token (service account hoặc OAuth của org)."""

    def __init__(self, token: Any, *, opener: Opener = default_opener) -> None:
        self._token = token
        self._opener = opener

    def _get(self, url: str, *, max_bytes: int | None = None) -> bytes:
        request = urllib.request.Request(url, headers={"Authorization": "Bearer " + self._token.get()})
        try:
            with self._opener(request, HTTP_TIMEOUT_SECONDS) as response:
                return response.read(max_bytes + 1) if max_bytes is not None else response.read()
        except urllib.error.HTTPError as error:
            if error.code in (403, 404):
                raise BackendError("not_found", "không tìm thấy file, hoặc tài khoản Google đã kết nối không có quyền xem file") from None
            raise BackendError("google_error", f"Google API trả HTTP {error.code}") from None
        except (urllib.error.URLError, OSError):
            raise BackendError("google_error", "không gọi được Google API") from None

    def _json(self, url: str) -> Any:
        try:
            return json.loads(self._get(url).decode("utf-8"))
        except ValueError:
            raise BackendError("google_error", "Google API trả dữ liệu không phải JSON") from None

    def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        escaped = query.replace("\\", "\\\\").replace("'", "\\'")
        q = f"trashed = false and (name contains '{escaped}' or fullText contains '{escaped}')"
        params = {"q": q, "pageSize": str(limit), "fields": "files(id,name,mimeType,modifiedTime,webViewLink)",
                  "supportsAllDrives": "true", "includeItemsFromAllDrives": "true", "corpora": "allDrives"}
        payload = self._json(f"{DRIVE_FILES_URL}?{urllib.parse.urlencode(params)}")
        return [_file_view(item) for item in payload.get("files", [])[:limit]]

    def metadata(self, file_id: str) -> dict[str, Any]:
        params = {"fields": "id,name,mimeType,modifiedTime,webViewLink", "supportsAllDrives": "true"}
        return _file_view(self._json(f"{DRIVE_FILES_URL}/{urllib.parse.quote(file_id)}?{urllib.parse.urlencode(params)}"))

    def document_text(self, file_id: str) -> str:
        url = f"{DRIVE_FILES_URL}/{urllib.parse.quote(file_id)}/export?{urllib.parse.urlencode({'mimeType': 'text/plain'})}"
        return self._get(url, max_bytes=MAX_DOWNLOAD_BYTES)[:MAX_DOWNLOAD_BYTES].decode("utf-8", errors="replace")

    def file_text(self, file_id: str) -> str:
        url = f"{DRIVE_FILES_URL}/{urllib.parse.quote(file_id)}?alt=media&supportsAllDrives=true"
        return self._get(url, max_bytes=MAX_DOWNLOAD_BYTES)[:MAX_DOWNLOAD_BYTES].decode("utf-8", errors="replace")

    def sheet_titles(self, spreadsheet_id: str) -> list[str]:
        url = f"{SHEETS_URL}/{urllib.parse.quote(spreadsheet_id)}?fields=sheets.properties.title"
        payload = self._json(url)
        return [str(sheet["properties"]["title"]) for sheet in payload.get("sheets", [])]

    def values(self, spreadsheet_id: str, a1_range: str, *, formulas: bool = False) -> list[list[Any]]:
        render = "FORMULA" if formulas else "FORMATTED_VALUE"
        url = (f"{SHEETS_URL}/{urllib.parse.quote(spreadsheet_id)}/values/{urllib.parse.quote(a1_range, safe='')}"
               f"?valueRenderOption={render}")
        return self._json(url).get("values", [])

    # --- Ghi (Spec 023) ---

    def _send(self, method: str, url: str, body: bytes, content_type: str, *, folder_id: str | None = None) -> Any:
        """Request ghi; lỗi HTTP → `BackendError` theo `write_error` (không lộ token hay nội dung Google)."""
        request = urllib.request.Request(url, data=body, method=method, headers={
            "Authorization": "Bearer " + self._token.get(), "Content-Type": content_type})
        try:
            with self._opener(request, HTTP_TIMEOUT_SECONDS) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            raise write_error(error.code, _error_body(error), folder_id=folder_id) from None
        except (urllib.error.URLError, OSError):
            raise BackendError("google_error", "không gọi được Google API") from None
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            raise BackendError("google_error", "Google API trả dữ liệu không phải JSON") from None

    def _values_url(self, spreadsheet_id: str, a1_range: str, suffix: str = "") -> str:
        return (f"{SHEETS_URL}/{urllib.parse.quote(spreadsheet_id)}/values/"
                f"{urllib.parse.quote(a1_range, safe='')}{suffix}")

    def append_values(self, spreadsheet_id: str, a1_range: str, rows: list[list[Any]]) -> dict[str, Any]:
        # RAW: giá trị ghi nguyên văn, chuỗi bắt đầu bằng "=" không thành công thức (chặn công thức do model sinh).
        params = {"valueInputOption": "RAW", "insertDataOption": "INSERT_ROWS"}
        url = self._values_url(spreadsheet_id, a1_range, ":append?" + urllib.parse.urlencode(params))
        payload = self._send("POST", url, json.dumps({"values": rows}).encode("utf-8"), "application/json")
        updates = payload.get("updates", {}) if isinstance(payload, dict) else {}
        return _update_view(updates)

    def update_values(self, spreadsheet_id: str, a1_range: str, rows: list[list[Any]]) -> dict[str, Any]:
        url = self._values_url(spreadsheet_id, a1_range, "?" + urllib.parse.urlencode({"valueInputOption": "RAW"}))
        body = json.dumps({"range": a1_range, "majorDimension": "ROWS", "values": rows}).encode("utf-8")
        return _update_view(self._send("PUT", url, body, "application/json"))

    def create_file(self, name: str, mime_type: str, upload_mime: str, content: bytes,
                    folder_id: str | None) -> dict[str, Any]:
        """Tạo file mới (multipart upload); Docs/Sheets do Google chuyển đổi từ text/CSV."""
        metadata: dict[str, Any] = {"name": name, "mimeType": mime_type}
        if folder_id:
            metadata["parents"] = [folder_id]
        boundary = f"cai-{int(time.time() * 1000)}"
        body = (f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n"
                f"{json.dumps(metadata, ensure_ascii=False)}\r\n--{boundary}\r\nContent-Type: {upload_mime}\r\n\r\n"
                ).encode("utf-8") + content + f"\r\n--{boundary}--\r\n".encode("utf-8")
        params = {"uploadType": "multipart", "supportsAllDrives": "true",
                  "fields": "id,name,mimeType,modifiedTime,webViewLink"}
        payload = self._send("POST", f"{DRIVE_UPLOAD_URL}?{urllib.parse.urlencode(params)}", body,
                             f"multipart/related; boundary={boundary}", folder_id=folder_id)
        return _file_view(payload if isinstance(payload, dict) else {})

    # --- Calendar (Spec 032) ---

    def calendar_list(self) -> list[dict[str, Any]]:
        payload = self._json(f"{CALENDAR_URL}/users/me/calendarList?{urllib.parse.urlencode({'maxResults': 100})}")
        items = payload.get("items", []) if isinstance(payload, dict) else []
        return [_calendar_view(item if isinstance(item, dict) else {}) for item in items]

    def calendar_events(self, calendar_id: str, time_min: str | None, time_max: str | None,
                        limit: int) -> list[dict[str, Any]]:
        params: dict[str, str] = {"maxResults": str(limit), "singleEvents": "true", "orderBy": "startTime"}
        if time_min:
            params["timeMin"] = time_min
        if time_max:
            params["timeMax"] = time_max
        payload = self._json(f"{CALENDAR_URL}/calendars/{urllib.parse.quote(calendar_id)}/events?"
                             f"{urllib.parse.urlencode(params)}")
        items = payload.get("items", []) if isinstance(payload, dict) else []
        return [_event_view(item if isinstance(item, dict) else {}) for item in items]

    def calendar_get(self, calendar_id: str, event_id: str) -> dict[str, Any]:
        return _event_view(self._json(f"{CALENDAR_URL}/calendars/{urllib.parse.quote(calendar_id)}/events/"
                                      f"{urllib.parse.quote(event_id)}"))

    def calendar_insert(self, calendar_id: str, event: dict[str, Any]) -> dict[str, Any]:
        payload = self._send("POST", f"{CALENDAR_URL}/calendars/{urllib.parse.quote(calendar_id)}/events",
                             json.dumps(event, ensure_ascii=False).encode("utf-8"), "application/json")
        return _event_view(payload if isinstance(payload, dict) else {})

    def calendar_patch(self, calendar_id: str, event_id: str, event: dict[str, Any]) -> dict[str, Any]:
        payload = self._send("PATCH", f"{CALENDAR_URL}/calendars/{urllib.parse.quote(calendar_id)}/events/"
                                      f"{urllib.parse.quote(event_id)}",
                             json.dumps(event, ensure_ascii=False).encode("utf-8"), "application/json")
        return _event_view(payload if isinstance(payload, dict) else {})

    def calendar_delete(self, calendar_id: str, event_id: str) -> None:
        self._send("DELETE", f"{CALENDAR_URL}/calendars/{urllib.parse.quote(calendar_id)}/events/"
                             f"{urllib.parse.quote(event_id)}", b"", "application/json")


def _error_body(error: urllib.error.HTTPError) -> str:
    try:
        return error.read(16_000).decode("utf-8", errors="replace")
    except (OSError, AttributeError, TypeError):
        return ""


def write_error(status: int, body: str, *, folder_id: str | None = None) -> BackendError:
    """Mã lỗi ổn định cho lời gọi ghi của Google (chỉ dùng mã/trạng thái, không trả nội dung lỗi của Google).

    403 thiếu scope (`ACCESS_TOKEN_SCOPE_INSUFFICIENT`) → `insufficient_scope`; 403 khác (tài khoản chỉ có quyền xem)
    → `permission_denied`; 404 khi tạo file trong thư mục → `folder_not_accessible` (với `drive.file` Google trả 404
    cho thư mục app không được mở/tạo).
    """
    if status == 401:
        return BackendError("google_reauth_required", "Google từ chối access token; admin cần kết nối lại ở trang Kết nối")
    if status == 403 and ("ACCESS_TOKEN_SCOPE_INSUFFICIENT" in body or "insufficient authentication scopes" in body):
        return BackendError("insufficient_scope", "kết nối Google của org chưa có quyền ghi; admin cần kết nối lại ở "
                                                  "trang Kết nối của cAI để cấp quyền ghi")
    if status == 403 and ("RATE_LIMIT" in body.upper() or "rateLimitExceeded" in body):
        return BackendError("rate_limited", "Google giới hạn tần suất gọi; thử lại sau")
    if status == 403:
        return BackendError("permission_denied", "tài khoản Google đã kết nối không có quyền sửa file này (cần quyền "
                                                 "Editor)")
    if status == 404 and folder_id:
        return BackendError("folder_not_accessible", "không tạo được file trong thư mục này: thư mục không tồn tại hoặc "
                                                     "kết nối Google không được truy cập (scope drive.file chỉ thấy thư "
                                                     "mục do app tạo); để trống folder_id để tạo ở My Drive")
    if status == 404:
        return BackendError("not_found", "không tìm thấy file, hoặc tài khoản Google đã kết nối không có quyền xem file")
    if status == 400:
        return BackendError("invalid_argument", "Google từ chối yêu cầu: range hoặc dữ liệu không hợp lệ")
    if status == 429:
        return BackendError("rate_limited", "Google giới hạn tần suất gọi; thử lại sau")
    return BackendError("google_error", f"Google API trả HTTP {status}")


def _update_view(updates: dict[str, Any]) -> dict[str, Any]:
    return {"updated_range": str(updates.get("updatedRange", "")), "updated_rows": int(updates.get("updatedRows", 0)),
            "updated_columns": int(updates.get("updatedColumns", 0)),
            "updated_cells": int(updates.get("updatedCells", 0))}


def _file_view(item: dict[str, Any]) -> dict[str, Any]:
    return {"file_id": str(item.get("id", "")), "name": str(item.get("name", "")),
            "mime_type": str(item.get("mimeType", "")), "modified_time": str(item.get("modifiedTime", "")),
            "link": item.get("webViewLink")}


def _calendar_view(item: dict[str, Any]) -> dict[str, Any]:
    return {"calendar_id": str(item.get("id", "")), "summary": str(item.get("summary", "")),
            "primary": bool(item.get("primary", False)), "access_role": str(item.get("accessRole", "reader"))}


def _event_view(item: dict[str, Any]) -> dict[str, Any]:
    return {"event_id": str(item.get("id", "")), "summary": str(item.get("summary", "")),
            "description": str(item.get("description", "")), "location": str(item.get("location", "")),
            "start": item.get("start") or {}, "end": item.get("end") or {},
            "attendees": [str(entry.get("email", "")) for entry in item.get("attendees", []) if isinstance(entry, dict)]
            if isinstance(item.get("attendees"), list) else [],
            "status": str(item.get("status", "confirmed")), "link": item.get("htmlLink")}


# --- Fake (dữ liệu tổng hợp) ---

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "drive.json"
CALENDAR_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "calendar.json"
_A1_CELL = re.compile(r"^([A-Za-z]{1,3})([0-9]{1,7})?$")


def column_index(letters: str) -> int:
    index = 0
    for char in letters.upper():
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def _cell(ref: str) -> tuple[int, int | None]:
    match = _A1_CELL.match(ref.strip())
    if not match:
        raise BackendError("invalid_argument", "range không đúng dạng A1")
    return column_index(match.group(1)), (int(match.group(2)) - 1 if match.group(2) else None)


def slice_a1(grid: list[list[Any]], cells: str) -> list[list[Any]]:
    """Cắt lưới theo phần ô của A1 (`A1:C3`, `A:B`, `B2`); không hỗ trợ named range."""
    start_ref, _, end_ref = cells.partition(":")
    col0, row0 = _cell(start_ref)
    col1, row1 = _cell(end_ref) if end_ref else (col0, row0)
    row0 = row0 or 0
    row1 = len(grid) - 1 if row1 is None else row1
    if col1 < col0 or row1 < row0:
        raise BackendError("invalid_argument", "range không đúng dạng A1")
    return [row[col0:col1 + 1] for row in grid[row0:row1 + 1]]


def _sheet_grid(sheet: dict[str, Any]) -> list[list[Any]]:
    repeat = sheet.get("values_repeat")
    if repeat:
        return [[f"{cell}{index}" for cell in repeat["row"]] for index in range(int(repeat["times"]))]
    return sheet["values"]


class FakeCalendars:
    """Calendar tổng hợp của một account (Spec 032): mỗi account (org hoặc user) một bản sao từ fixture.

    Sự kiện lưu ở dạng wire của Google API để dùng chung `_event_view`. Ghi chạy trên bản sao trong bộ nhớ;
    calendar khai `"access": "reader"` giả lập tài khoản chỉ xem (`permission_denied`). `writes` là nhật ký lời
    gọi ghi calendar cho test. Chỉ dùng qua `FakeBackend` (đã giữ khóa của backend).
    """

    def __init__(self, fixtures: Path = CALENDAR_FIXTURES) -> None:
        self._fixtures = fixtures
        self.writes: list[tuple[str, str]] = []  # (thao tác, calendar_id)
        self.reset()

    def reset(self) -> None:
        data = json.loads(self._fixtures.read_text(encoding="utf-8"))
        self._calendars = {}
        for item in data.get("calendars", []):
            # Fixture dùng key `calendar_id`; normalize về dạng wire của Google Calendar API (`id`).
            item["id"] = str(item.get("id") or item.pop("calendar_id", ""))
            if item["id"] == "primary":
                item["primary"] = True
            self._calendars[item["id"]] = item
        self._created = 0
        self.writes.clear()

    def _item(self, calendar_id: str) -> dict[str, Any]:
        item = self._calendars.get(calendar_id)
        if item is None:
            raise BackendError("not_found", "không tìm thấy calendar, hoặc tài khoản Google đã kết nối không thấy "
                                            "calendar này")
        return item

    def _writable(self, calendar_id: str) -> dict[str, Any]:
        item = self._item(calendar_id)
        if item.get("access", "writer") != "writer":
            raise BackendError("permission_denied", "tài khoản Google đã kết nối không có quyền sửa calendar này "
                                                    "(cần quyền Editor)")
        return item

    @staticmethod
    def _start_key(event: dict[str, Any]) -> str:
        start = event.get("start") or {}
        return str(start.get("dateTime") or start.get("date") or "")

    def list_calendars(self) -> list[dict[str, Any]]:
        return [_calendar_view(item) for item in self._calendars.values()]

    def events(self, calendar_id: str, time_min: str | None, time_max: str | None, limit: int) -> list[dict[str, Any]]:
        found = [event for event in self._item(calendar_id).get("events", [])
                 if (not time_min or self._start_key(event) >= time_min)
                 and (not time_max or self._start_key(event) <= time_max)]
        found.sort(key=self._start_key)
        return [_event_view(event) for event in found[:limit]]

    def get(self, calendar_id: str, event_id: str) -> dict[str, Any]:
        for event in self._item(calendar_id).get("events", []):
            if event.get("id") == event_id:
                return _event_view(event)
        raise BackendError("not_found", "không tìm thấy sự kiện này trong calendar")

    def insert(self, calendar_id: str, event: dict[str, Any]) -> dict[str, Any]:
        item = self._writable(calendar_id)
        self._created += 1
        stored = dict(event)
        stored["id"] = f"fake-evt-{self._created}"
        stored["status"] = "confirmed"
        stored.setdefault("htmlLink", f"https://calendar.example.invalid/event/{stored['id']}")
        item.setdefault("events", []).append(stored)
        self.writes.append(("insert", calendar_id))
        return _event_view(stored)

    def patch(self, calendar_id: str, event_id: str, fields: dict[str, Any]) -> dict[str, Any]:
        item = self._writable(calendar_id)
        for event in item.get("events", []):
            if event.get("id") == event_id:
                event.update({key: value for key, value in fields.items() if value is not None})
                self.writes.append(("patch", calendar_id))
                return _event_view(event)
        raise BackendError("not_found", "không tìm thấy sự kiện này trong calendar")

    def delete(self, calendar_id: str, event_id: str) -> None:
        item = self._writable(calendar_id)
        events = item.get("events", [])
        for index, event in enumerate(events):
            if event.get("id") == event_id:
                events.pop(index)
                self.writes.append(("delete", calendar_id))
                return
        raise BackendError("not_found", "không tìm thấy sự kiện này trong calendar")


class FakeBackend:
    """Drive/Sheets/Calendar tổng hợp từ fixture; cùng giao diện `GoogleApiBackend`, không gọi mạng.

    Ghi (Spec 023) chạy trên bản sao trong bộ nhớ của fixture: file khai `"access": "reader"` giả lập tài khoản chỉ có
    quyền xem (`permission_denied`); thư mục khai `"app_access": false` giả lập thư mục mà scope `drive.file` không
    thấy (`folder_not_accessible`). `writes` là nhật ký lời gọi ghi cho test; `reset()` về dữ liệu ban đầu.

    Calendar (Spec 032) ủy quyền cho một `FakeCalendars` — mỗi account một instance (Spec 032): FakeWorkspace
    dựng một FakeBackend cho org account và một FakeBackend riêng cho mỗi user account, dữ liệu Drive/Sheets/Calendar
    giống fixture nhưng state ghi độc lập theo account.
    """

    def __init__(self, fixtures: Path = FIXTURES, calendars: FakeCalendars | None = None) -> None:
        self._fixtures = fixtures
        self._lock = threading.RLock()
        self._calendars = calendars or FakeCalendars()
        self.writes: list[tuple[str, str]] = []  # (thao tác, file_id)
        self.reset()

    def reset(self) -> None:
        data = json.loads(self._fixtures.read_text(encoding="utf-8"))
        with self._lock:
            self._files = {item["file_id"]: item for item in data["files"]}
            self._created = 0
            self.writes.clear()
            self._calendars.reset()

    def write_count(self, file_id: str | None = None) -> int:
        with self._lock:
            return sum(1 for _, target in self.writes if file_id is None or target == file_id)

    def _item(self, file_id: str) -> dict[str, Any]:
        item = self._files.get(file_id)
        if item is None:
            raise BackendError("not_found", "không tìm thấy file, hoặc tài khoản Google đã kết nối không có quyền xem file")
        return item

    @staticmethod
    def _text(item: dict[str, Any]) -> str:
        repeat = item.get("content_repeat")
        if repeat:
            return str(repeat["text"]) * int(repeat["times"])
        return str(item.get("content", ""))

    def search(self, query: str, limit: int) -> list[dict[str, Any]]:
        word = query.strip().casefold()
        with self._lock:
            found = [item for item in self._files.values()
                     if word and (word in item["name"].casefold() or word in self._text(item).casefold())]
        return [self.metadata(item["file_id"]) for item in sorted(found, key=lambda item: item["name"])[:limit]]

    def metadata(self, file_id: str) -> dict[str, Any]:
        with self._lock:
            item = self._item(file_id)
            return {"file_id": item["file_id"], "name": item["name"], "mime_type": item["mime_type"],
                    "modified_time": item["modified_time"],
                    "link": f"https://drive.example.invalid/file/{item['file_id']}"}

    def document_text(self, file_id: str) -> str:
        with self._lock:
            return self._text(self._item(file_id))

    def file_text(self, file_id: str) -> str:
        with self._lock:
            return self._text(self._item(file_id))

    def sheet_titles(self, spreadsheet_id: str) -> list[str]:
        with self._lock:
            return [sheet["title"] for sheet in self._item(spreadsheet_id).get("sheets", [])]

    def _sheet(self, spreadsheet_id: str, a1_range: str) -> tuple[dict[str, Any], str]:
        """(sheet, phần ô của range); không có tên sheet → toàn bộ là ô của sheet đầu (như Sheets API)."""
        title, bang, cells = a1_range.partition("!")
        sheets = {sheet["title"]: sheet for sheet in self._item(spreadsheet_id).get("sheets", [])}
        title = title.strip().strip("'")
        if title not in sheets:
            if bang:
                raise BackendError("invalid_argument", f"không có sheet '{title}'")
            cells, title = a1_range, next(iter(sheets), "")
        if title not in sheets:
            raise BackendError("invalid_argument", "spreadsheet không có sheet nào")
        return sheets[title], cells

    def values(self, spreadsheet_id: str, a1_range: str, *, formulas: bool = False) -> list[list[Any]]:
        with self._lock:
            sheet, cells = self._sheet(spreadsheet_id, a1_range)
            grid = _sheet_grid(sheet)
            return slice_a1(grid, cells) if cells.strip() else [list(row) for row in grid]

    # --- Ghi (Spec 023) ---

    def _writable(self, file_id: str) -> dict[str, Any]:
        item = self._item(file_id)
        if item.get("access", "writer") != "writer":
            raise BackendError("permission_denied", "tài khoản Google đã kết nối không có quyền sửa file này (cần quyền "
                                                    "Editor)")
        return item

    def _touch(self, item: dict[str, Any], operation: str) -> None:
        self.writes.append((operation, item["file_id"]))
        item["modified_time"] = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())

    def append_values(self, spreadsheet_id: str, a1_range: str, rows: list[list[Any]]) -> dict[str, Any]:
        with self._lock:
            item = self._writable(spreadsheet_id)
            sheet, _ = self._sheet(spreadsheet_id, a1_range)
            grid = sheet.setdefault("values", [])
            first = len(grid) + 1
            grid.extend([["" if cell is None else cell for cell in row] for row in rows])
            self._touch(item, "append")
            width = max((len(row) for row in rows), default=0)
            return {"updated_range": f"{sheet['title']}!A{first}:{column_letters(width - 1)}{first + len(rows) - 1}",
                    "updated_rows": len(rows), "updated_columns": width,
                    "updated_cells": sum(len(row) for row in rows)}

    def update_values(self, spreadsheet_id: str, a1_range: str, rows: list[list[Any]]) -> dict[str, Any]:
        with self._lock:
            item = self._writable(spreadsheet_id)
            sheet, cells = self._sheet(spreadsheet_id, a1_range)
            col0, row0 = _cell(cells.partition(":")[0])
            row0 = row0 or 0
            grid = sheet.setdefault("values", [])
            for offset, row in enumerate(rows):
                while len(grid) <= row0 + offset:
                    grid.append([])
                target = grid[row0 + offset]
                while len(target) < col0 + len(row):
                    target.append("")
                target[col0:col0 + len(row)] = ["" if cell is None else cell for cell in row]
            self._touch(item, "update")
            width = max((len(row) for row in rows), default=0)
            return {"updated_range": f"{sheet['title']}!{cells}", "updated_rows": len(rows),
                    "updated_columns": width, "updated_cells": sum(len(row) for row in rows)}

    def create_file(self, name: str, mime_type: str, upload_mime: str, content: bytes,
                    folder_id: str | None) -> dict[str, Any]:
        with self._lock:
            if folder_id:
                folder = self._files.get(folder_id)
                if folder is None or folder.get("mime_type") != FOLDER_MIME or folder.get("app_access") is False:
                    raise BackendError("folder_not_accessible", "không tạo được file trong thư mục này: thư mục không "
                                                                "tồn tại hoặc kết nối Google không được truy cập")
                if folder.get("access", "writer") != "writer":
                    raise BackendError("permission_denied", "tài khoản Google đã kết nối không có quyền thêm file vào "
                                                            "thư mục này (cần quyền Editor)")
            self._created += 1
            file_id = f"fake-new-{self._created}"
            text = content.decode("utf-8")
            item: dict[str, Any] = {"file_id": file_id, "name": name, "mime_type": mime_type, "parent": folder_id,
                                    "modified_time": ""}
            if mime_type == SHEET_MIME:
                item["sheets"] = [{"title": "Sheet1", "values": [list(row) for row in csv.reader(io.StringIO(text))]}]
            else:
                item["content"] = text
            self._files[file_id] = item
            self._touch(item, "create")
            return self.metadata(file_id)

    # --- Calendar (Spec 032) — ủy quyền cho FakeCalendars của account ---

    def calendar_list(self) -> list[dict[str, Any]]:
        with self._lock:
            return self._calendars.list_calendars()

    def calendar_events(self, calendar_id: str, time_min: str | None, time_max: str | None,
                        limit: int) -> list[dict[str, Any]]:
        with self._lock:
            return self._calendars.events(calendar_id, time_min, time_max, limit)

    def calendar_get(self, calendar_id: str, event_id: str) -> dict[str, Any]:
        with self._lock:
            return self._calendars.get(calendar_id, event_id)

    def calendar_insert(self, calendar_id: str, event: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            return self._calendars.insert(calendar_id, event)

    def calendar_patch(self, calendar_id: str, event_id: str, event: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            return self._calendars.patch(calendar_id, event_id, event)

    def calendar_delete(self, calendar_id: str, event_id: str) -> None:
        with self._lock:
            self._calendars.delete(calendar_id, event_id)


def column_letters(index: int) -> str:
    letters = ""
    index = max(index, 0) + 1
    while index:
        index, rest = divmod(index - 1, 26)
        letters = chr(ord("A") + rest) + letters
    return letters
