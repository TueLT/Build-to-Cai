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
import hashlib
import io
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import copy
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sheet_layout import Cell, SheetGrid, column_index, column_letters, display_value, parse_bounded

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
# Trần số trang `files.list` khi liệt kê một thư mục (200 file/trang).
MAX_LIST_PAGES = 10

Opener = Callable[[urllib.request.Request, float], Any]


class BackendError(Exception):
    """Lỗi có cấu trúc: `code` ổn định theo Spec 130 §4 (`not_found`, `provider_error`, ...) hoặc riêng Google."""

    def __init__(self, code: str, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        # Dữ liệu nhỏ an toàn để trả về (ví dụ danh sách tài khoản khi `account_not_found`, Spec 130 §7).
        self.details = details or {}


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
                raise BackendError("provider_error", f"Google từ chối cấp token cho service account (HTTP {error.code})") from None
            except (urllib.error.URLError, OSError, ValueError):
                raise BackendError("provider_unavailable", "không gọi được Google token endpoint") from None
            token = payload.get("access_token")
            if not token:
                raise BackendError("provider_error", "Google không trả access_token")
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
            if error.code == 401:
                raise write_error(401, "") from None
            if error.code in (403, 404):
                raise BackendError("not_found", "không tìm thấy file, hoặc tài khoản Google đã kết nối không có quyền xem file") from None
            raise BackendError("provider_error", f"Google API trả HTTP {error.code}") from None
        except (urllib.error.URLError, OSError):
            raise BackendError("provider_unavailable", "không gọi được Google API") from None

    def _json(self, url: str) -> Any:
        try:
            return json.loads(self._get(url).decode("utf-8"))
        except ValueError:
            raise BackendError("provider_error", "Google API trả dữ liệu không phải JSON") from None

    def search(self, query: str, limit: int, *, parents: list[str] | None = None) -> list[dict[str, Any]]:
        """`parents` (Spec 032 §2): chỉ file có cha trực tiếp nằm trong danh sách (thư mục được phép + thư mục con)."""
        escaped = query.replace("\\", "\\\\").replace("'", "\\'")
        q = f"trashed = false and (name contains '{escaped}' or fullText contains '{escaped}')"
        if parents is not None:
            q += " and (" + " or ".join(f"'{check_file_id(parent)}' in parents" for parent in parents) + ")"
        params = {"q": q, "pageSize": str(limit), "fields": "files(id,name,mimeType,modifiedTime,webViewLink)",
                  "supportsAllDrives": "true", "includeItemsFromAllDrives": "true", "corpora": "allDrives"}
        payload = self._json(f"{DRIVE_FILES_URL}?{urllib.parse.urlencode(params)}")
        return [_file_view(item) for item in payload.get("files", [])[:limit]]

    def metadata(self, file_id: str) -> dict[str, Any]:
        params = {"fields": "id,name,mimeType,modifiedTime,webViewLink", "supportsAllDrives": "true"}
        return _file_view(self._json(f"{DRIVE_FILES_URL}/{urllib.parse.quote(file_id)}?{urllib.parse.urlencode(params)}"))

    def parents(self, file_id: str) -> list[str]:
        """Thư mục cha trực tiếp của file (Spec 032 §2: kiểm file nằm trong thư mục được phép)."""
        params = {"fields": "parents", "supportsAllDrives": "true"}
        payload = self._json(f"{DRIVE_FILES_URL}/{urllib.parse.quote(file_id)}?{urllib.parse.urlencode(params)}")
        return [str(parent) for parent in payload.get("parents", []) or []]

    def list_folder(self, folder_id: str) -> list[dict[str, Any]]:
        """Mọi file/thư mục con trực tiếp (chưa xóa) của thư mục, theo tên; có phân trang."""
        items: list[dict[str, Any]] = []
        page_token: str | None = None
        for _ in range(MAX_LIST_PAGES):
            params = {"q": f"'{check_file_id(folder_id)}' in parents and trashed = false", "pageSize": "200",
                      "fields": "nextPageToken,files(id,name,mimeType,modifiedTime,webViewLink)", "orderBy": "name",
                      "supportsAllDrives": "true", "includeItemsFromAllDrives": "true"}
            if page_token:
                params["pageToken"] = page_token
            payload = self._json(f"{DRIVE_FILES_URL}?{urllib.parse.urlencode(params)}")
            items += [_file_view(item) for item in payload.get("files", [])]
            page_token = payload.get("nextPageToken")
            if not page_token:
                return items
        raise BackendError("invalid_argument", "thư mục có quá nhiều file")

    def document_text(self, file_id: str, *, markdown: bool = False) -> str:
        """Google Docs → text; `markdown=True` thử export Markdown trước (giữ heading cho corpus), lỗi thì text/plain."""
        for mime in (("text/markdown", "text/plain") if markdown else ("text/plain",)):
            url = f"{DRIVE_FILES_URL}/{urllib.parse.quote(file_id)}/export?{urllib.parse.urlencode({'mimeType': mime})}"
            try:
                return self._get(url, max_bytes=MAX_DOWNLOAD_BYTES)[:MAX_DOWNLOAD_BYTES].decode("utf-8", errors="replace")
            except BackendError:
                if mime == "text/plain":
                    raise
        raise BackendError("provider_error", "không export được Google Docs")

    def file_text(self, file_id: str) -> str:
        url = f"{DRIVE_FILES_URL}/{urllib.parse.quote(file_id)}?alt=media&supportsAllDrives=true"
        return self._get(url, max_bytes=MAX_DOWNLOAD_BYTES)[:MAX_DOWNLOAD_BYTES].decode("utf-8", errors="replace")

    def sheet_titles(self, spreadsheet_id: str) -> list[str]:
        url = f"{SHEETS_URL}/{urllib.parse.quote(spreadsheet_id)}?fields=sheets.properties.title"
        payload = self._json(url)
        return [str(sheet["properties"]["title"]) for sheet in payload.get("sheets", [])]

    def sheet_properties(self, spreadsheet_id: str) -> list[dict[str, Any]]:
        """`sheet_id`, `title`, kích thước lưới của từng sheet (theo thứ tự tab)."""
        fields = "sheets.properties(sheetId,title,gridProperties(rowCount,columnCount))"
        payload = self._json(f"{SHEETS_URL}/{urllib.parse.quote(spreadsheet_id)}?fields={urllib.parse.quote(fields)}")
        return [_sheet_view(sheet.get("properties", {})) for sheet in payload.get("sheets", [])]

    def values(self, spreadsheet_id: str, a1_range: str, *, formulas: bool = False) -> list[list[Any]]:
        render = "FORMULA" if formulas else "FORMATTED_VALUE"
        url = (f"{SHEETS_URL}/{urllib.parse.quote(spreadsheet_id)}/values/{urllib.parse.quote(a1_range, safe='')}"
               f"?valueRenderOption={render}")
        return self._json(url).get("values", [])

    def grid(self, spreadsheet_id: str, title: str, cells: str | None = None) -> SheetGrid:
        """Lưới có định dạng của một vùng (`spreadsheets.get` + `includeGridData`), Spec 032 §3."""
        a1 = _quoted_title(title) + (f"!{cells}" if cells else "")
        params = {"ranges": a1, "includeGridData": "true", "fields": GRID_FIELDS}
        payload = self._json(f"{SHEETS_URL}/{urllib.parse.quote(spreadsheet_id)}?{urllib.parse.urlencode(params)}")
        sheets = payload.get("sheets", [])
        if not sheets:
            raise BackendError("invalid_argument", f"không có sheet '{title}'")
        return grid_from_api(sheets[0])

    def _batch_update(self, spreadsheet_id: str, requests: list[dict[str, Any]]) -> Any:
        url = f"{SHEETS_URL}/{urllib.parse.quote(spreadsheet_id)}:batchUpdate"
        return self._send("POST", url, json.dumps({"requests": requests}).encode("utf-8"), "application/json")

    def insert_rows(self, spreadsheet_id: str, sheet: dict[str, Any], start: int, count: int,
                    rows: list[list[Any]] | None, column: int = 0) -> dict[str, Any]:
        """Chèn `count` dòng trước dòng `start` (0-based), kế thừa định dạng dòng trên; `rows` ghi RAW từ cột `column`."""
        self._batch_update(spreadsheet_id, [{"insertDimension": {
            "range": {"sheetId": sheet["sheet_id"], "dimension": "ROWS", "startIndex": start, "endIndex": start + count},
            "inheritFromBefore": start > 0}}])
        if rows:
            width = max(len(row) for row in rows)
            target = (f"{_quoted_title(sheet['title'])}!{column_letters(column)}{start + 1}:"
                      f"{column_letters(column + width - 1)}{start + len(rows)}")
            self.update_values(spreadsheet_id, target, rows)
        return {"inserted_rows": count}

    def delete_rows(self, spreadsheet_id: str, sheet: dict[str, Any], start: int, count: int) -> dict[str, Any]:
        self._batch_update(spreadsheet_id, [{"deleteDimension": {"range": {
            "sheetId": sheet["sheet_id"], "dimension": "ROWS", "startIndex": start, "endIndex": start + count}}}])
        return {"deleted_rows": count}

    def format_range(self, spreadsheet_id: str, sheet: dict[str, Any], bounds: tuple[int, int, int, int], *,
                     background: str | None, bold: bool | None, number_format: str | None) -> dict[str, Any]:
        """`None` = giữ nguyên; `background=""` / `number_format=""` = xóa về mặc định."""
        fmt: dict[str, Any] = {}
        fields = []
        if background is not None:
            fmt["backgroundColor"] = _api_color(background or "#ffffff")
            fields.append("userEnteredFormat.backgroundColor")
        if bold is not None:
            fmt["textFormat"] = {"bold": bold}
            fields.append("userEnteredFormat.textFormat.bold")
        if number_format is not None:
            fmt["numberFormat"] = {"type": "NUMBER", "pattern": number_format} if number_format else {}
            fields.append("userEnteredFormat.numberFormat")
        r0, r1, c0, c1 = bounds
        self._batch_update(spreadsheet_id, [{"repeatCell": {
            "range": {"sheetId": sheet["sheet_id"], "startRowIndex": r0, "endRowIndex": r1, "startColumnIndex": c0,
                      "endColumnIndex": c1},
            "cell": {"userEnteredFormat": fmt}, "fields": ",".join(fields)}}])
        return {"formatted_cells": (r1 - r0) * (c1 - c0)}

    def set_note(self, spreadsheet_id: str, sheet: dict[str, Any], row: int, col: int, note: str) -> dict[str, Any]:
        self._batch_update(spreadsheet_id, [{"updateCells": {
            "range": {"sheetId": sheet["sheet_id"], "startRowIndex": row, "endRowIndex": row + 1,
                      "startColumnIndex": col, "endColumnIndex": col + 1},
            "rows": [{"values": [{"note": note}]}], "fields": "note"}}])
        return {"note_set": bool(note)}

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
            raise BackendError("provider_unavailable", "không gọi được Google API") from None
        try:
            return json.loads(raw.decode("utf-8")) if raw else {}
        except ValueError:
            raise BackendError("provider_error", "Google API trả dữ liệu không phải JSON") from None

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

    def calendar_insert(self, calendar_id: str, event: dict[str, Any], *,
                        send_updates: str | None = None) -> dict[str, Any]:
        """Spec 057: `send_updates="all"` → Google gửi email mời cho người được mời; body có `conferenceData`
        (`createRequest` Meet) → thêm `conferenceDataVersion=1` để Google tạo link Meet."""
        url = (f"{CALENDAR_URL}/calendars/{urllib.parse.quote(calendar_id)}/events"
               f"{_event_write_query(event, send_updates)}")
        payload = self._send("POST", url, json.dumps(event, ensure_ascii=False).encode("utf-8"), "application/json")
        return _event_view(payload if isinstance(payload, dict) else {})

    def calendar_patch(self, calendar_id: str, event_id: str, event: dict[str, Any], *,
                       send_updates: str | None = None) -> dict[str, Any]:
        url = (f"{CALENDAR_URL}/calendars/{urllib.parse.quote(calendar_id)}/events/{urllib.parse.quote(event_id)}"
               f"{_event_write_query(event, send_updates)}")
        payload = self._send("PATCH", url, json.dumps(event, ensure_ascii=False).encode("utf-8"), "application/json")
        return _event_view(payload if isinstance(payload, dict) else {})

    def calendar_delete(self, calendar_id: str, event_id: str, *, send_updates: str | None = None) -> None:
        self._send("DELETE", f"{CALENDAR_URL}/calendars/{urllib.parse.quote(calendar_id)}/events/"
                             f"{urllib.parse.quote(event_id)}{_event_write_query({}, send_updates)}",
                   b"", "application/json")

    def freebusy(self, time_min: str, time_max: str, timezone: str | None) -> list[dict[str, str]]:
        """Spec 057 §3: khối bận của lịch `primary` (FreeBusy API) — chỉ start/end, không tiêu đề/người/địa điểm."""
        body: dict[str, Any] = {"timeMin": time_min, "timeMax": time_max, "items": [{"id": "primary"}]}
        if timezone:
            body["timeZone"] = timezone
        payload = self._send("POST", f"{CALENDAR_URL}/freeBusy", json.dumps(body).encode("utf-8"),
                             "application/json")
        calendars = payload.get("calendars", {}) if isinstance(payload, dict) else {}
        primary = calendars.get("primary", {}) if isinstance(calendars, dict) else {}
        if not isinstance(primary, dict) or primary.get("errors"):
            raise BackendError("provider_error", "Google không trả khối bận của lịch chính")
        return [{"start": str(item.get("start", "")), "end": str(item.get("end", ""))}
                for item in primary.get("busy", []) or [] if isinstance(item, dict)]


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
        return BackendError("account_reauth_required", "Google từ chối access token; cần kết nối lại tài khoản ở trang "
                                                       "Kết nối")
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
    return BackendError("provider_error", f"Google API trả HTTP {status}")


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
    organizer = item.get("organizer") if isinstance(item.get("organizer"), dict) else {}
    return {"event_id": str(item.get("id", "")), "summary": str(item.get("summary", "")),
            "description": str(item.get("description", "")), "location": str(item.get("location", "")),
            "start": item.get("start") or {}, "end": item.get("end") or {},
            "attendees": [str(entry.get("email", "")) for entry in item.get("attendees", []) if isinstance(entry, dict)]
            if isinstance(item.get("attendees"), list) else [],
            "status": str(item.get("status", "confirmed")), "link": item.get("htmlLink"),
            # Spec 057: link Google Meet (nếu có) và tài khoản đang kết nối có phải người tổ chức không.
            "meet_link": item.get("hangoutLink"), "organizer_self": organizer.get("self") is True}


def _event_write_query(event: dict[str, Any], send_updates: str | None) -> str:
    """Query của lời gọi ghi sự kiện (Spec 057): `sendUpdates` + `conferenceDataVersion=1` khi body có conferenceData."""
    params: dict[str, str] = {}
    if send_updates:
        params["sendUpdates"] = send_updates
    if "conferenceData" in event:
        params["conferenceDataVersion"] = "1"
    return f"?{urllib.parse.urlencode(params)}" if params else ""


def _rfc3339(value: str, timezone: Any) -> datetime:
    """`dateTime` RFC3339 hoặc ngày `YYYY-MM-DD` (đầu ngày theo `timezone`) → datetime có múi giờ."""
    text = value.strip()
    if len(text) == 10 and "T" not in text:
        return datetime.fromisoformat(text).replace(tzinfo=timezone)
    parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone)


def _utc_text(value: datetime) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _zone(name: str | None) -> Any:
    if not name:
        return UTC
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise BackendError("invalid_argument", "timezone không phải IANA timezone hợp lệ") from None


def _sheet_view(properties: dict[str, Any]) -> dict[str, Any]:
    grid = properties.get("gridProperties", {}) or {}
    return {"sheet_id": int(properties.get("sheetId", 0)), "title": str(properties.get("title", "")),
            "row_count": int(grid.get("rowCount", 1000)), "column_count": int(grid.get("columnCount", 26))}


def _quoted_title(title: str) -> str:
    return "'" + title.replace("'", "''") + "'"


# Trường của `spreadsheets.get` + `includeGridData` cho `grid()` (Spec 032 §3): chỉ phần cần cho bố cục.
GRID_FIELDS = ("sheets(properties(sheetId,title,gridProperties(rowCount,columnCount)),merges,"
               "data(startRow,startColumn,rowMetadata(hiddenByUser,hiddenByFilter),columnMetadata(hiddenByUser),"
               "rowData(values(formattedValue,userEnteredValue,note,"
               "effectiveFormat(backgroundColor,numberFormat,textFormat(bold,italic,foregroundColor))))))")


def _hex_color(color: dict[str, Any] | None, default: str) -> str | None:
    """Màu API (`red/green/blue` 0..1, thiếu = 0) → `#rrggbb`; trùng màu mặc định → None."""
    if not isinstance(color, dict):
        return None
    value = "#" + "".join(f"{round(float(color.get(key, 0)) * 255):02x}" for key in ("red", "green", "blue"))
    return None if value == default else value


def _api_color(value: str) -> dict[str, float]:
    return {key: int(value[1 + 2 * index:3 + 2 * index], 16) / 255 for index, key in enumerate(("red", "green", "blue"))}


def grid_from_api(sheet: dict[str, Any]) -> SheetGrid:
    """Một phần tử `sheets[]` của `spreadsheets.get` (có grid data) → `SheetGrid`."""
    view = _sheet_view(sheet.get("properties", {}))
    data = (sheet.get("data") or [{}])[0]
    start_row, start_col = int(data.get("startRow", 0)), int(data.get("startColumn", 0))
    cells: list[list[Cell]] = []
    for row in data.get("rowData", []) or []:
        line = []
        for value in row.get("values", []) or []:
            entered = value.get("userEnteredValue") or {}
            fmt = value.get("effectiveFormat") or {}
            text = fmt.get("textFormat") or {}
            number = fmt.get("numberFormat") or {}
            raw = next((entered[key] for key in ("numberValue", "stringValue", "boolValue") if key in entered), None)
            line.append(Cell(value=value.get("formattedValue", ""), formula=entered.get("formulaValue"), raw=raw,
                             note=value.get("note"), bold=bool(text.get("bold")), italic=bool(text.get("italic")),
                             background=_hex_color(fmt.get("backgroundColor"), "#ffffff"),
                             color=_hex_color(text.get("foregroundColor"), "#000000"),
                             number_format=number.get("pattern") or None))
        cells.append(line)
    hidden_rows = {start_row + index for index, meta in enumerate(data.get("rowMetadata", []) or [])
                   if meta.get("hiddenByUser") or meta.get("hiddenByFilter")}
    hidden_cols = {start_col + index for index, meta in enumerate(data.get("columnMetadata", []) or [])
                   if meta.get("hiddenByUser")}
    merges = [(int(m.get("startRowIndex", 0)), int(m.get("endRowIndex", 0)), int(m.get("startColumnIndex", 0)),
               int(m.get("endColumnIndex", 0))) for m in sheet.get("merges", []) or []]
    return SheetGrid(title=view["title"], sheet_id=view["sheet_id"], row_count=view["row_count"],
                     column_count=view["column_count"], start_row=start_row, start_col=start_col, cells=cells,
                     merges=merges, hidden_rows=hidden_rows, hidden_cols=hidden_cols)


# --- Fake (dữ liệu tổng hợp) ---

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "drive.json"
CALENDAR_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "calendar.json"
_A1_CELL = re.compile(r"^([A-Za-z]{1,3})([0-9]{1,7})?$")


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
    return sheet.get("values", [])


def _bounds(ref: str) -> tuple[int, int, int, int]:
    try:
        return parse_bounded(ref)
    except ValueError as error:
        raise BackendError("invalid_argument", str(error)) from None


def _ensure(cells: list[list[Cell]], row: int, col: int) -> Cell:
    while len(cells) <= row:
        cells.append([])
    line = cells[row]
    while len(line) <= col:
        line.append(Cell())
    return line[col]


def load_fake_sheet(raw: dict[str, Any], index: int) -> dict[str, Any]:
    """Sheet của fixture → lưới ô có định dạng trong bộ nhớ.

    Fixture: `values` (hoặc `values_repeat`) là giá trị ô (số giữ kiểu số); tùy chọn `formulas` ({"E4": "=C4+D4"},
    giá trị hiển thị nằm trong `values`), `notes` ({"B4": "..."}), `formats` ([{"range", "bold", "italic",
    "background", "color"}]), `number_formats` ([{"range", "pattern"}]), `merges` (["A1:F1"]), `hidden_rows` ([6]),
    `hidden_columns` (["G"]), `sheet_id`, `grid_size` ({"rows", "columns"}).
    """
    cells = [[Cell(value=value) for value in row] for row in _sheet_grid(raw)]
    for ref, formula in (raw.get("formulas") or {}).items():
        row, col = parse_bounded(ref)[0], parse_bounded(ref)[2]
        _ensure(cells, row, col).formula = formula
    for ref, note in (raw.get("notes") or {}).items():
        row, col = parse_bounded(ref)[0], parse_bounded(ref)[2]
        _ensure(cells, row, col).note = note
    for spec in raw.get("formats") or []:
        r0, r1, c0, c1 = parse_bounded(spec["range"])
        for row in range(r0, r1):
            for col in range(c0, c1):
                cell = _ensure(cells, row, col)
                for key in ("bold", "italic", "background", "color"):
                    if key in spec:
                        setattr(cell, key, spec[key])
    for spec in raw.get("number_formats") or []:
        r0, r1, c0, c1 = parse_bounded(spec["range"])
        for row in range(r0, r1):
            for col in range(c0, c1):
                _ensure(cells, row, col).number_format = spec["pattern"]
    size = raw.get("grid_size") or {}
    return {"title": raw["title"], "sheet_id": int(raw.get("sheet_id", index)), "cells": cells,
            "merges": [(lambda b: (b[0], b[1], b[2], b[3]))(parse_bounded(ref)) for ref in raw.get("merges") or []],
            "hidden_rows": {int(row) - 1 for row in raw.get("hidden_rows") or []},
            "hidden_cols": {column_index(col) for col in raw.get("hidden_columns") or []},
            "row_count": int(size.get("rows", 1000)), "column_count": int(size.get("columns", 26))}


def _displayed(cell: Cell) -> Cell:
    """Bản sao ô với giá trị hiển thị theo định dạng số (như `formattedValue` của Sheets API)."""
    shown = copy.copy(cell)
    shown.value = display_value(cell.value, cell.number_format)
    shown.raw = cell.value
    return shown


def _shown(cell: Cell, formulas: bool) -> Any:
    """Như `valueRenderOption`: FORMULA → công thức hoặc giá trị gốc (số giữ kiểu số); còn lại → giá trị đã định dạng."""
    if formulas:
        return cell.formula or cell.value
    return display_value(cell.value, cell.number_format)


def _trim(rows: list[list[Any]]) -> list[list[Any]]:
    """Như Sheets API: bỏ ô trống cuối dòng và dòng trống cuối bảng."""
    trimmed = []
    for row in rows:
        line = list(row)
        while line and (line[-1] is None or line[-1] == ""):
            line.pop()
        trimmed.append(line)
    while trimmed and not trimmed[-1]:
        trimmed.pop()
    return trimmed


class FakeCalendars:
    """Calendar tổng hợp của một account (Spec 032): mỗi account (org hoặc user) một bản sao từ fixture.

    Sự kiện lưu ở dạng wire của Google API để dùng chung `_event_view`. Ghi chạy trên bản sao trong bộ nhớ;
    calendar khai `"access": "reader"` giả lập tài khoản chỉ xem (`permission_denied`). `writes` là nhật ký lời
    gọi ghi calendar cho test. Chỉ dùng qua `FakeBackend` (đã giữ khóa của backend).
    """

    def __init__(self, fixtures: Path = CALENDAR_FIXTURES) -> None:
        self._fixtures = fixtures
        self.writes: list[tuple[str, str]] = []  # (thao tác, calendar_id)
        # Spec 057: (thao tác, calendar_id, sendUpdates) của lời gọi ghi — test kiểm Google sẽ gửi email mời.
        self.notifications: list[tuple[str, str, str | None]] = []
        self.reset()

    def reset(self) -> None:
        data = json.loads(self._fixtures.read_text(encoding="utf-8"))
        self._calendars = {}
        for item in data.get("calendars", []):
            # Fixture dùng key `calendar_id`; normalize về dạng wire của Google Calendar API (`id`).
            item["id"] = str(item.get("id") or item.pop("calendar_id", ""))
            if item["id"] == "primary":
                item["primary"] = True
            for event in item.get("events", []):
                # Spec 057: fixture không khai người tổ chức = sự kiện do chính tài khoản tạo (như Google trả
                # `organizer.self: true`); khai `organizer` khác thì là sự kiện được mời.
                event.setdefault("organizer", {"self": True})
            self._calendars[item["id"]] = item
        self._created = 0
        self.writes.clear()
        self.notifications.clear()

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

    @staticmethod
    def _meet(event: dict[str, Any]) -> None:
        """Giả lập Google tạo link Meet khi body có `conferenceData.createRequest` (Spec 057)."""
        data = event.get("conferenceData")
        request = data.get("createRequest") if isinstance(data, dict) else None
        if not isinstance(request, dict) or event.get("hangoutLink"):
            return
        code = hashlib.sha256(str(request.get("requestId") or event.get("id", "")).encode("utf-8")).hexdigest()
        link = f"https://meet.example.invalid/{code[:3]}-{code[3:7]}-{code[7:10]}"
        event["hangoutLink"] = link
        event["conferenceData"] = {"conferenceSolution": {"key": {"type": "hangoutsMeet"}},
                                   "entryPoints": [{"entryPointType": "video", "uri": link}]}

    def insert(self, calendar_id: str, event: dict[str, Any], *, send_updates: str | None = None) -> dict[str, Any]:
        item = self._writable(calendar_id)
        self._created += 1
        stored = copy.deepcopy(event)
        stored["id"] = f"fake-evt-{self._created}"
        stored["status"] = "confirmed"
        stored["organizer"] = {"self": True}
        stored.setdefault("htmlLink", f"https://calendar.example.invalid/event/{stored['id']}")
        self._meet(stored)
        item.setdefault("events", []).append(stored)
        self.writes.append(("insert", calendar_id))
        self.notifications.append(("insert", calendar_id, send_updates))
        return _event_view(stored)

    def patch(self, calendar_id: str, event_id: str, fields: dict[str, Any], *,
              send_updates: str | None = None) -> dict[str, Any]:
        item = self._writable(calendar_id)
        for event in item.get("events", []):
            if event.get("id") == event_id:
                event.update({key: copy.deepcopy(value) for key, value in fields.items() if value is not None})
                self._meet(event)
                self.writes.append(("patch", calendar_id))
                self.notifications.append(("patch", calendar_id, send_updates))
                return _event_view(event)
        raise BackendError("not_found", "không tìm thấy sự kiện này trong calendar")

    def delete(self, calendar_id: str, event_id: str, *, send_updates: str | None = None) -> None:
        item = self._writable(calendar_id)
        events = item.get("events", [])
        for index, event in enumerate(events):
            if event.get("id") == event_id:
                events.pop(index)
                self.writes.append(("delete", calendar_id))
                self.notifications.append(("delete", calendar_id, send_updates))
                return
        raise BackendError("not_found", "không tìm thấy sự kiện này trong calendar")

    def add_event(self, calendar_id: str, event: dict[str, Any]) -> None:
        """Test: thêm sự kiện có sẵn (ví dụ được người khác mời: `organizer.self` false) vào calendar."""
        stored = copy.deepcopy(event)
        stored.setdefault("organizer", {"self": True})
        stored.setdefault("status", "confirmed")
        self._item(calendar_id).setdefault("events", []).append(stored)

    def busy(self, time_min: str, time_max: str, timezone: str | None) -> list[dict[str, str]]:
        """Khối bận của lịch chính trong khoảng (như FreeBusy API): sự kiện chưa hủy, không đánh dấu rảnh
        (`transparency: transparent`); chỉ start/end theo UTC, không tiêu đề/người/địa điểm."""
        zone = _zone(timezone)
        low, high = _rfc3339(time_min, zone), _rfc3339(time_max, zone)
        blocks = []
        for event in self._item("primary").get("events", []):
            if event.get("status") == "cancelled" or event.get("transparency") == "transparent":
                continue
            start = (event.get("start") or {}).get("dateTime") or (event.get("start") or {}).get("date")
            end = (event.get("end") or {}).get("dateTime") or (event.get("end") or {}).get("date")
            if not start or not end:
                continue
            begin, finish = _rfc3339(str(start), zone), _rfc3339(str(end), zone)
            if begin < high and finish > low:
                blocks.append((max(begin, low), min(finish, high)))
        return [{"start": _utc_text(begin), "end": _utc_text(finish)} for begin, finish in sorted(blocks)]


class FakeBackend:
    """Drive/Sheets/Calendar tổng hợp từ fixture; cùng giao diện `GoogleApiBackend`, không gọi mạng.

    Ghi (Spec 023) chạy trên bản sao trong bộ nhớ của fixture: file khai `"access": "reader"` giả lập tài khoản chỉ có
    quyền xem (`permission_denied`); thư mục khai `"app_access": false` giả lập thư mục mà scope `drive.file` không
    thấy (`folder_not_accessible`). `writes` là nhật ký lời gọi ghi cho test; `reset()` về dữ liệu ban đầu.

    Calendar (Spec 032) ủy quyền cho một `FakeCalendars` — mỗi account một instance (Spec 032): FakeWorkspace
    dựng một FakeBackend cho org account và một FakeBackend riêng cho mỗi user account, dữ liệu Drive/Sheets/Calendar
    giống fixture nhưng state ghi độc lập theo account.

    Spec 032: file khai `parents` (cây thư mục tổng hợp); sheet là lưới ô có định dạng (`load_fake_sheet`: ô gộp, màu,
    ghi chú, công thức, hàng/cột ẩn) để thử `sheets_describe`/`sheets_read_rendered` và tool ghi có cấu trúc.
    `lookups` đếm lời gọi `parents()` (test cache tổ tiên). `edit_content(file_id, text)` giả lập người sửa file.
    """

    def __init__(self, fixtures: Path = FIXTURES, calendars: FakeCalendars | None = None) -> None:
        self._fixtures = fixtures
        self._lock = threading.RLock()
        self._calendars = calendars or FakeCalendars()
        self.writes: list[tuple[str, str]] = []  # (thao tác, file_id)
        self.lookups = 0
        self.reset()

    def reset(self) -> None:
        data = json.loads(self._fixtures.read_text(encoding="utf-8"))
        with self._lock:
            self._files = {item["file_id"]: item for item in data["files"]}
            for item in self._files.values():
                if "sheets" in item:
                    item["sheets"] = [load_fake_sheet(sheet, index) for index, sheet in enumerate(item["sheets"])]
            self._created = 0
            self._clock = 0
            self.lookups = 0
            self.writes.clear()
            self._calendars.reset()

    def edit_content(self, file_id: str, text: str) -> None:
        """Giả lập người sửa nội dung Docs/text trên Drive (đổi `modified_time`)."""
        with self._lock:
            item = self._item(file_id)
            item["content"] = text
            item.pop("content_repeat", None)
            self._touch(item, "edit")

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

    def all_items(self) -> list[dict[str, Any]]:
        """Mọi file và thư mục của fixture (trang Picker giả, Spec 131 §5): thư mục trước, theo tên."""
        with self._lock:
            ordered = sorted(self._files.values(), key=lambda item: (item["mime_type"] != FOLDER_MIME, item["name"]))
            ids = [item["file_id"] for item in ordered]
        return [self.metadata(file_id) for file_id in ids]

    def search(self, query: str, limit: int, *, parents: list[str] | None = None) -> list[dict[str, Any]]:
        word = query.strip().casefold()
        with self._lock:
            found = [item for item in self._files.values()
                     if word and (word in item["name"].casefold() or word in self._text(item).casefold())
                     and (parents is None or set(self._parents_of(item)) & set(parents))]
        return [self.metadata(item["file_id"]) for item in sorted(found, key=lambda item: item["name"])[:limit]]

    @staticmethod
    def _parents_of(item: dict[str, Any]) -> list[str]:
        return list(item.get("parents") or ([item["parent"]] if item.get("parent") else []))

    def parents(self, file_id: str) -> list[str]:
        with self._lock:
            self.lookups += 1
            return self._parents_of(self._item(file_id))

    def list_folder(self, folder_id: str) -> list[dict[str, Any]]:
        with self._lock:
            folder = self._item(folder_id)
            if folder.get("mime_type") != FOLDER_MIME:
                raise BackendError("invalid_argument", f"{folder_id} không phải thư mục")
            children = [item for item in self._files.values() if folder_id in self._parents_of(item)]
            return [self.metadata(item["file_id"]) for item in sorted(children, key=lambda item: item["name"])]

    def metadata(self, file_id: str) -> dict[str, Any]:
        with self._lock:
            item = self._item(file_id)
            return {"file_id": item["file_id"], "name": item["name"], "mime_type": item["mime_type"],
                    "modified_time": item["modified_time"],
                    "link": f"https://drive.example.invalid/file/{item['file_id']}"}

    def document_text(self, file_id: str, *, markdown: bool = False) -> str:
        with self._lock:
            return self._text(self._item(file_id))

    def file_text(self, file_id: str) -> str:
        with self._lock:
            return self._text(self._item(file_id))

    def sheet_titles(self, spreadsheet_id: str) -> list[str]:
        with self._lock:
            return [sheet["title"] for sheet in self._item(spreadsheet_id).get("sheets", [])]

    def sheet_properties(self, spreadsheet_id: str) -> list[dict[str, Any]]:
        with self._lock:
            return [{"sheet_id": sheet["sheet_id"], "title": sheet["title"],
                     "row_count": max(sheet["row_count"], len(sheet["cells"])),
                     "column_count": max(sheet["column_count"], max((len(row) for row in sheet["cells"]), default=0))}
                    for sheet in self._item(spreadsheet_id).get("sheets", [])]

    def grid(self, spreadsheet_id: str, title: str, cells: str | None = None) -> SheetGrid:
        with self._lock:
            sheet = self._sheet_by_title(spreadsheet_id, title)
            height = len(sheet["cells"])
            width = max((len(row) for row in sheet["cells"]), default=0)
            if cells:
                r0, r1, c0, c1 = self._window(cells, height, width)
                # Như `rowData` của Sheets API: không trả dòng/cột trống sau vùng có dữ liệu.
                r1, c1 = min(r1, max(height, r0)), min(c1, max(width, c0))
            else:
                r0, r1, c0, c1 = 0, height, 0, width
            window = [[_displayed(sheet["cells"][row][col]) if row < height and col < len(sheet["cells"][row])
                       else Cell() for col in range(c0, c1)] for row in range(r0, r1)]
            merges = [m for m in sheet["merges"] if m[0] < r1 and m[1] > r0 and m[2] < c1 and m[3] > c0]
            return SheetGrid(title=sheet["title"], sheet_id=sheet["sheet_id"],
                             row_count=max(sheet["row_count"], height), column_count=max(sheet["column_count"], width),
                             start_row=r0, start_col=c0, cells=window, merges=merges,
                             hidden_rows={row for row in sheet["hidden_rows"] if r0 <= row < r1},
                             hidden_cols={col for col in sheet["hidden_cols"] if c0 <= col < c1})

    @staticmethod
    def _window(cells: str, height: int, width: int) -> tuple[int, int, int, int]:
        """Phần ô của A1 (`A1:C3`, `A:B`, `B2`) → vùng 0-based (cột/dòng mở thì theo kích thước dữ liệu)."""
        start_ref, _, end_ref = cells.partition(":")
        col0, row0 = _cell(start_ref)
        col1, row1 = _cell(end_ref) if end_ref else (col0, row0)
        row0 = row0 or 0
        row1 = max(height - 1, row0) if row1 is None else row1
        if col1 < col0 or row1 < row0:
            raise BackendError("invalid_argument", "range không đúng dạng A1")
        return row0, row1 + 1, col0, col1 + 1

    def _sheet_by_title(self, spreadsheet_id: str, title: str) -> dict[str, Any]:
        sheets = {sheet["title"]: sheet for sheet in self._item(spreadsheet_id).get("sheets", [])}
        if title not in sheets:
            raise BackendError("invalid_argument", f"không có sheet '{title}'")
        return sheets[title]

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
            grid = [[_shown(cell, formulas) for cell in row] for row in sheet["cells"]]
            return _trim(slice_a1(grid, cells) if cells.strip() else grid)

    # --- Ghi (Spec 023) ---

    def _writable(self, file_id: str) -> dict[str, Any]:
        item = self._item(file_id)
        if item.get("access", "writer") != "writer":
            raise BackendError("permission_denied", "tài khoản Google đã kết nối không có quyền sửa file này (cần quyền "
                                                    "Editor)")
        return item

    def _touch(self, item: dict[str, Any], operation: str) -> None:
        self.writes.append((operation, item["file_id"]))
        # Mốc sửa tăng dần kể cả khi hai lần sửa trong cùng một giây (source_id/snapshot phân biệt được phiên bản).
        self._clock += 1
        item["modified_time"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime()) + f".{self._clock % 1000:03d}Z"

    @staticmethod
    def _last_row(sheet: dict[str, Any]) -> int:
        """Số dòng tới dòng cuối có giá trị (như `values.append` của Sheets tìm cuối bảng)."""
        rows = [index for index, row in enumerate(sheet["cells"]) if any(not cell.empty for cell in row)]
        return rows[-1] + 1 if rows else 0

    def append_values(self, spreadsheet_id: str, a1_range: str, rows: list[list[Any]]) -> dict[str, Any]:
        with self._lock:
            item = self._writable(spreadsheet_id)
            sheet, _ = self._sheet(spreadsheet_id, a1_range)
            start = self._last_row(sheet)
            del sheet["cells"][start:]
            sheet["cells"].extend([[Cell(value="" if cell is None else cell) for cell in row] for row in rows])
            self._touch(item, "append")
            width = max((len(row) for row in rows), default=0)
            first = start + 1
            return {"updated_range": f"{sheet['title']}!A{first}:{column_letters(width - 1)}{first + len(rows) - 1}",
                    "updated_rows": len(rows), "updated_columns": width,
                    "updated_cells": sum(len(row) for row in rows)}

    def update_values(self, spreadsheet_id: str, a1_range: str, rows: list[list[Any]]) -> dict[str, Any]:
        with self._lock:
            item = self._writable(spreadsheet_id)
            sheet, cells = self._sheet(spreadsheet_id, a1_range)
            col0, row0 = _cell(cells.partition(":")[0])
            row0 = row0 or 0
            for offset, row in enumerate(rows):
                for index, value in enumerate(row):
                    cell = _ensure(sheet["cells"], row0 + offset, col0 + index)
                    cell.value, cell.formula = ("" if value is None else value), None
            self._touch(item, "update")
            width = max((len(row) for row in rows), default=0)
            return {"updated_range": f"{sheet['title']}!{cells}", "updated_rows": len(rows),
                    "updated_columns": width, "updated_cells": sum(len(row) for row in rows)}

    # --- Ghi có cấu trúc (Spec 032 §3) ---

    def insert_rows(self, spreadsheet_id: str, sheet_view: dict[str, Any], start: int, count: int,
                    rows: list[list[Any]] | None, column: int = 0) -> dict[str, Any]:
        with self._lock:
            item = self._writable(spreadsheet_id)
            sheet = self._sheet_by_title(spreadsheet_id, sheet_view["title"])
            cells = sheet["cells"]
            while len(cells) < start:
                cells.append([])
            above = cells[start - 1] if 0 < start <= len(cells) else []
            # Kế thừa định dạng dòng trên (như `inheritFromBefore`), không kế thừa giá trị/ghi chú/công thức.
            template = [Cell(bold=c.bold, italic=c.italic, background=c.background, color=c.color,
                             number_format=c.number_format) for c in above]
            new_rows = [[copy.copy(cell) for cell in template] for _ in range(count)]
            for offset, row in enumerate(rows or []):
                for index, value in enumerate(row):
                    _ensure(new_rows, offset, column + index).value = "" if value is None else value
            cells[start:start] = new_rows
            sheet["merges"] = [(r0 + count if r0 >= start else r0, r1 + count if r1 > start else r1, c0, c1)
                               for r0, r1, c0, c1 in sheet["merges"]]
            sheet["hidden_rows"] = {row + count if row >= start else row for row in sheet["hidden_rows"]}
            self._touch(item, "insert_rows")
            return {"inserted_rows": count}

    def delete_rows(self, spreadsheet_id: str, sheet_view: dict[str, Any], start: int, count: int) -> dict[str, Any]:
        with self._lock:
            item = self._writable(spreadsheet_id)
            sheet = self._sheet_by_title(spreadsheet_id, sheet_view["title"])
            end = start + count
            del sheet["cells"][start:end]

            def shrink(r0: int, r1: int) -> tuple[int, int]:
                keep0 = r0 if r0 < start else max(start, r0 - count)
                keep1 = r1 if r1 <= start else max(start, r1 - count)
                return keep0, keep1

            merges = []
            for r0, r1, c0, c1 in sheet["merges"]:
                n0, n1 = shrink(r0, r1)
                if n1 - n0 >= 1 and (n1 - n0) * (c1 - c0) > 1:
                    merges.append((n0, n1, c0, c1))
            sheet["merges"] = merges
            sheet["hidden_rows"] = {row - count if row >= end else row for row in sheet["hidden_rows"]
                                    if not start <= row < end}
            self._touch(item, "delete_rows")
            return {"deleted_rows": count}

    def format_range(self, spreadsheet_id: str, sheet_view: dict[str, Any], bounds: tuple[int, int, int, int], *,
                     background: str | None, bold: bool | None, number_format: str | None) -> dict[str, Any]:
        with self._lock:
            item = self._writable(spreadsheet_id)
            sheet = self._sheet_by_title(spreadsheet_id, sheet_view["title"])
            r0, r1, c0, c1 = bounds
            for row in range(r0, r1):
                for col in range(c0, c1):
                    cell = _ensure(sheet["cells"], row, col)
                    if background is not None:
                        cell.background = background or None
                    if bold is not None:
                        cell.bold = bold
                    if number_format is not None:
                        cell.number_format = number_format or None
            self._touch(item, "format")
            return {"formatted_cells": (r1 - r0) * (c1 - c0)}

    def set_note(self, spreadsheet_id: str, sheet_view: dict[str, Any], row: int, col: int, note: str) -> dict[str, Any]:
        with self._lock:
            item = self._writable(spreadsheet_id)
            sheet = self._sheet_by_title(spreadsheet_id, sheet_view["title"])
            _ensure(sheet["cells"], row, col).note = note or None
            self._touch(item, "note")
            return {"note_set": bool(note)}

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
            item: dict[str, Any] = {"file_id": file_id, "name": name, "mime_type": mime_type,
                                    "parents": [folder_id] if folder_id else [], "modified_time": ""}
            if mime_type == SHEET_MIME:
                item["sheets"] = [load_fake_sheet(
                    {"title": "Sheet1", "values": [list(row) for row in csv.reader(io.StringIO(text))]}, 0)]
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

    def calendar_insert(self, calendar_id: str, event: dict[str, Any], *,
                        send_updates: str | None = None) -> dict[str, Any]:
        with self._lock:
            return self._calendars.insert(calendar_id, event, send_updates=send_updates)

    def calendar_patch(self, calendar_id: str, event_id: str, event: dict[str, Any], *,
                       send_updates: str | None = None) -> dict[str, Any]:
        with self._lock:
            return self._calendars.patch(calendar_id, event_id, event, send_updates=send_updates)

    def calendar_delete(self, calendar_id: str, event_id: str, *, send_updates: str | None = None) -> None:
        with self._lock:
            self._calendars.delete(calendar_id, event_id, send_updates=send_updates)

    def freebusy(self, time_min: str, time_max: str, timezone: str | None) -> list[dict[str, str]]:
        with self._lock:
            return self._calendars.busy(time_min, time_max, timezone)

    @property
    def calendars(self) -> "FakeCalendars":
        """Calendar tổng hợp của account (test kiểm/chuẩn bị state)."""
        return self._calendars
