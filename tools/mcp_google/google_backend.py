"""Nguồn dữ liệu của MCP server Google (Spec 016 §1, Spec 018): Google API thật hoặc fake tổng hợp.

Hai backend cùng giao diện, trả dict thuần để `server.py` đóng gói thành kết quả tool:

- `GoogleApiBackend`: gọi Drive v3 / Sheets v4 bằng `urllib` (stdlib, như `backend/integrations/google_*`) với
  access token từ một nguồn có `.get()`: OAuth của org (`oauth.OrgAccessToken`, Spec 018, mặc định) hoặc service
  account (`ServiceAccountToken`: JWT RS256 → access token). Scope chỉ đọc `drive.readonly` + `spreadsheets.readonly`.
  Ký JWT dùng `pyjwt[crypto]` có sẵn trong môi trường backend qua dependency của MCP SDK (không thêm
  dependency mới). Key đọc từ file ngoài repo (`CAI_GOOGLE_SA_KEY_FILE`); token chỉ nằm trong bộ nhớ process,
  không log, không vào kết quả hay lỗi.
- `FakeBackend`: dữ liệu tổng hợp trong `fixtures/drive.json`, không gọi mạng (test, E2E, dev không có key).

Không import code của backend cAI (server chạy tách biệt, chỉ nói chuyện với cAI qua MCP). Logic gọi API
viết lại gọn ở đây vì `backend/integrations/google_*` dùng OAuth refresh token của tài khoản ingestion và
kéo theo kiểu dữ liệu của harness/knowledge.
"""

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

SCOPES = ("https://www.googleapis.com/auth/drive.readonly", "https://www.googleapis.com/auth/spreadsheets.readonly")
DOC_MIME = "application/vnd.google-apps.document"
SHEET_MIME = "application/vnd.google-apps.spreadsheet"
# File văn bản đọc được nguyên văn (text/plain, text/markdown, text/csv...).
TEXT_MIME_PREFIX = "text/"
DRIVE_FILES_URL = "https://www.googleapis.com/drive/v3/files"
SHEETS_URL = "https://sheets.googleapis.com/v4/spreadsheets"
HTTP_TIMEOUT_SECONDS = 20
# Trần byte đọc một file text từ Drive trước khi cắt theo ký tự (tránh tải file lớn vào bộ nhớ).
MAX_DOWNLOAD_BYTES = 512_000
# Số sheet tối đa đọc trong `drive_read` của một spreadsheet.
MAX_SHEETS_PER_FILE = 10
FILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,200}$")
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
        claims = {"iss": self._key["client_email"], "scope": " ".join(SCOPES), "aud": self._key["token_uri"],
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

    def values(self, spreadsheet_id: str, a1_range: str) -> list[list[Any]]:
        url = (f"{SHEETS_URL}/{urllib.parse.quote(spreadsheet_id)}/values/{urllib.parse.quote(a1_range, safe='')}"
               "?valueRenderOption=FORMATTED_VALUE")
        return self._json(url).get("values", [])


def _file_view(item: dict[str, Any]) -> dict[str, Any]:
    return {"file_id": str(item.get("id", "")), "name": str(item.get("name", "")),
            "mime_type": str(item.get("mimeType", "")), "modified_time": str(item.get("modifiedTime", "")),
            "link": item.get("webViewLink")}


# --- Fake (dữ liệu tổng hợp) ---

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "drive.json"
_A1_CELL = re.compile(r"^([A-Za-z]{1,3})([0-9]{1,7})?$")


def _column_index(letters: str) -> int:
    index = 0
    for char in letters.upper():
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def _cell(ref: str) -> tuple[int, int | None]:
    match = _A1_CELL.match(ref.strip())
    if not match:
        raise BackendError("invalid_argument", "range không đúng dạng A1")
    return _column_index(match.group(1)), (int(match.group(2)) - 1 if match.group(2) else None)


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


class FakeBackend:
    """Drive/Sheets tổng hợp từ fixture; cùng giao diện `GoogleApiBackend`, không gọi mạng."""

    def __init__(self, fixtures: Path = FIXTURES) -> None:
        data = json.loads(fixtures.read_text(encoding="utf-8"))
        self._files = {item["file_id"]: item for item in data["files"]}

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
        found = [item for item in self._files.values()
                 if word and (word in item["name"].casefold() or word in self._text(item).casefold())]
        return [self.metadata(item["file_id"]) for item in sorted(found, key=lambda item: item["name"])[:limit]]

    def metadata(self, file_id: str) -> dict[str, Any]:
        item = self._item(file_id)
        return {"file_id": item["file_id"], "name": item["name"], "mime_type": item["mime_type"],
                "modified_time": item["modified_time"],
                "link": f"https://drive.example.invalid/file/{item['file_id']}"}

    def document_text(self, file_id: str) -> str:
        return self._text(self._item(file_id))

    def file_text(self, file_id: str) -> str:
        return self._text(self._item(file_id))

    def sheet_titles(self, spreadsheet_id: str) -> list[str]:
        return [sheet["title"] for sheet in self._item(spreadsheet_id).get("sheets", [])]

    def values(self, spreadsheet_id: str, a1_range: str) -> list[list[Any]]:
        title, bang, cells = a1_range.partition("!")
        sheets = {sheet["title"]: _sheet_grid(sheet) for sheet in self._item(spreadsheet_id).get("sheets", [])}
        title = title.strip().strip("'")
        if title not in sheets:
            if bang:
                raise BackendError("invalid_argument", f"không có sheet '{title}'")
            # Không có tên sheet: toàn bộ phần là ô của sheet đầu (như Sheets API).
            cells, title = a1_range, next(iter(sheets), "")
        grid = sheets.get(title, [])
        return slice_a1(grid, cells) if cells.strip() else grid
