"""MCP server Google Drive/Sheets/Calendar cho cAI (Spec 016 §1, Spec 018, Spec 023, Spec 032), Streamable HTTP
trên loopback, theo chuẩn connector (Spec 130, Spec 131): tài khoản, token, state OAuth, sổ chống trùng và endpoint quản
trị dùng chung `tools/connector_kit`.

Tool tên thường dùng tài khoản theo **chế độ** cAI gửi trong header `X-Cai-Account-Mode` (Spec 175 §4): `shared` (hoặc
thiếu header, cAI cũ) → account Google của org (Spec 018); `personal` → account Google cá nhân của requester (cAI gửi
principal trong header `X-Cai-Subject-Id`; không có subject → lỗi `subject_missing`, subject chưa link →
`account_not_connected`; không bao giờ fallback sang org token). Họ `personal_*` (Spec 032) giữ làm bí danh của tool tên
thường ở chế độ `personal`, cho Template version cũ; tool mới không thêm bí danh. Mỗi org/người có thể nối nhiều tài khoản Google có
nhãn (Spec 130 §3): tool dùng tài khoản mặc định, hoặc tài khoản `account_id` do cAI gửi trong header `X-Cai-Account-Id`.

Tool đọc (`readOnlyHint: true`):

- `drive_search(query, max_results)`: file khớp tên/nội dung → tên, mime type, `file_id`, `modified_time`, link.
- `drive_read(file_id)`: Google Docs → text; Google Sheets → giá trị các sheet; file text/markdown/csv →
  nội dung; loại khác → lỗi có cấu trúc `unsupported_file_type`.
- `sheets_read(spreadsheet_id, range)`: giá trị ô theo A1 (`Sheet1!A1:C10`).
- `sheets_export(spreadsheet_id, sheet)`: toàn bộ một sheet thành CSV đầy đủ (không cắt 500 ô; trần riêng
  `MAX_EXPORT_BYTES`), trả nguyên văn CSV (không bọc JSON) để cAI lưu thành file của run khi binding khai
  `result: file` (Spec 024 §2); `sheet` rỗng = sheet đầu tiên.
- `calendar_list_calendars()`: danh sách calendar của account.
- `calendar_list_events(calendar_id, time_min, time_max, max_results)`: sự kiện trong khoảng thời gian
  (RFC3339); `calendar_id` rỗng = `primary`.

Tool ghi (Spec 023/032, `readOnlyHint: false`; cAI chỉ gọi qua effect `kind: tool` đã được con người duyệt,
Spec 022):

- `sheets_append_rows(spreadsheet_id, range, values)`: thêm dòng vào cuối bảng (tier W).
- `sheets_update_cells(spreadsheet_id, range, values)`: ghi đè ô trong range có giới hạn (`destructiveHint: true`,
  tier X); kết quả kèm `previous_values` (giá trị/công thức cũ của cả range) để con người khôi phục.
- `drive_create_file(name, folder_id, content, kind)`: tạo Google Docs / Google Sheets / file text mới (tier W);
  `folder_id` rỗng = My Drive.
- `calendar_create_event(calendar_id, summary, description, start, end, attendees, timezone, add_meet_link)`: tạo sự
  kiện (tier W); start/end là RFC3339 dateTime hoặc ngày (`YYYY-MM-DD`, sự kiện cả ngày). Spec 057: `add_meet_link`
  (mặc định true) → Google tạo link Meet (`conferenceData` `hangoutsMeet`); mọi lời gọi ghi sự kiện gửi
  `sendUpdates=all` (Google gửi email mời/cập nhật/hủy cho người được mời).
- `calendar_update_event(calendar_id, event_id, ..., add_meet_link)`: sửa sự kiện (`destructiveHint: true`, tier X);
  kết quả kèm `previous_values` (sự kiện trước khi sửa) để khôi phục; `add_meet_link` thêm Meet khi sự kiện chưa có.
- `calendar_delete_event(calendar_id, event_id)`: xóa sự kiện (tier X); kèm `previous_values`.
- Họ cá nhân (Spec 057): `personal_calendar_update_event` / `personal_calendar_delete_event` chỉ chạy khi tài khoản
  của requester là người tổ chức sự kiện (`organizer.self`); sự kiện được người khác mời → lỗi `not_organizer`.

Spec 032 (Sheet "làm cho người đọc", corpus Drive, giới hạn thư mục — áp dụng cho cả hai họ tool):

- Đọc: `drive_list(folder_id, recursive)`, `drive_export_text(file_id)` (toàn văn cho corpus: Docs → Markdown,
  Sheets → bảng Markdown), `sheets_describe(spreadsheet_id)` (khối bảng, header nhiều dòng, ô gộp, hàng/cột ẩn — heuristic
  ở `sheet_layout.py`), `sheets_read_rendered(spreadsheet_id, range)` (bảng HTML giữ bố cục), `sheets_preview_write(tool,
  args)` (bản xem trước/diff của tool ghi, không ghi — cAI gọi lúc tạo đề xuất).
- Ghi: `sheets_insert_rows`, `sheets_delete_rows` (destructive), `sheets_format_cells`, `sheets_set_note`; ô công thức không
  bị ghi đè/xóa trừ khi `allow_formula_overwrite: true` (`formula_protected`); kết quả kèm dữ liệu hoàn tác. Kế hoạch
  ghi + diff dùng chung cho xem trước và ghi thật (`sheet_writes.py`).
- Header `X-Cai-Allowed-Folders` (cAI đặt theo binding, model không sửa được): chỉ file nằm trong cây thư mục đó
  (`folders.py`), vi phạm → `folder_not_allowed`. Không có header = không giới hạn.

`values` (và `content` của spreadsheet, `attendees`) là **chuỗi JSON** mảng hai chiều / mảng email vì cAI chỉ nhận
inputSchema phẳng gồm scalar. Giá trị ghi `RAW` (chuỗi "=..." không thành công thức). Vượt trần (dòng, ô, ký tự,
sự kiện) → lỗi `invalid_argument`, không ghi. Chống trùng: khóa `cai/idempotency_key` trong `_meta` của request
(effect_key của cAI) — cùng account + khóa + đối số → trả lại kết quả đã ghi (`replayed: true`), không ghi lần hai;
cùng khóa khác đối số → `idempotency_conflict`. Sổ khóa là ledger của kit (`connector_kit.ledger`: Postgres khi đặt
`CAI_CONNECTOR_LEDGER_DSN`, nếu không thì bộ nhớ process) và phân biệt tài khoản; lỗi chắc chắn không ghi được không lưu
vào sổ. Tài khoản chưa cấp scope ghi → `insufficient_scope` (kết nối lại); tài khoản chỉ có quyền xem →
`permission_denied`. Mã lỗi chung theo Spec 130 §4: `account_not_connected`, `account_reauth_required` (Google thu hồi
hoặc refresh token hết hạn), `account_not_found`, `provider_error`, `provider_unavailable`.

Mọi kết quả là JSON có `source_id` ổn định (`gdrive:<file_id>@<modified_time>`, Sheets thêm `#<range>`, Calendar
`gcal:<calendar_id>@<event_id>`) để evidence/citation dùng được; vượt trần (ký tự, ô, số kết quả) thì cắt và báo
`truncated: true`. Lỗi trả `isError` với JSON `{"error": {"code", "message"}}`.

Chế độ xác thực với Google (`--auth` hoặc `CAI_GOOGLE_MCP_AUTH`, Spec 018 §4):

- `oauth` (mặc định): mỗi org (header `X-Cai-Org-Id` do cAI gửi) kết nối tài khoản Google của org, và mỗi user
  (header `X-Cai-Subject-Id`) tự kết nối tài khoản cá nhân (Spec 032) qua OAuth (`google_accounts.py` trên
  `connector_kit`); refresh token nằm trong vault của kit phía server (`CAI_CONNECTOR_VAULT=file|aws`; file mặc định
  `CAI_GOOGLE_MCP_ACCOUNTS_FILE`, khóa `CAI_GOOGLE_MCP_STORE_KEY`), không đi qua cAI. File token cũ
  (`CAI_GOOGLE_MCP_STORE_FILE`) được nhập một lần lúc khởi động rồi đổi tên thành `.imported`. Phạm vi Drive theo
  ADR 025 (`CAI_GOOGLE_DRIVE_SCOPE=full|picked`). Cần OAuth client loại Web application (`CAI_GOOGLE_MCP_CLIENT_ID`,
  `CAI_GOOGLE_MCP_CLIENT_SECRET`, redirect URI `CAI_GOOGLE_MCP_REDIRECT_URI`) và khóa state `CAI_CONNECTOR_STATE_KEY`
  (bắt buộc khi `CAI_ENV=production`).
- `service_account`: như Spec 016 (`CAI_GOOGLE_SA_KEY_FILE`), một service account cho mọi org (bỏ qua subject).
  Chọn tự động khi chỉ đặt `CAI_GOOGLE_SA_KEY_FILE` mà không đặt `CAI_GOOGLE_MCP_AUTH` (giữ hành vi Spec 016).
- `fake` (`--fake` hoặc `CAI_GOOGLE_MCP_FAKE=1`): dữ liệu tổng hợp `fixtures/drive.json` +
  `fixtures/calendar.json` và luồng OAuth giả (trang đồng ý giả của kit, mỗi tài khoản giả một dòng "Cho phép bằng
  <email>"), không gọi Google — cho test, E2E, dev không có Google; bị chặn khi `CAI_ENV=production`. Org account dùng chung dữ liệu Drive/Sheets như trước; mỗi user account có bản sao
  dữ liệu riêng (ghi độc lập).

Xác thực cAI → server: mọi request (MCP và endpoint quản trị) phải có `Authorization: Bearer <token chia sẻ>`
(`CAI_GOOGLE_MCP_SHARED_TOKEN`, cùng giá trị với biến mà danh mục connector của cAI khai `auth_ref`); thiếu/sai
→ 401. Ngoại lệ: `/oauth/callback` (Google gọi qua trình duyệt, chỉ nhận `state` còn hiệu lực, dùng một lần) và
`/oauth/fake-consent` (chỉ chế độ fake).

Endpoint quản trị: chuẩn của kit (Spec 130 §5; bearer + `X-Cai-Org-Id`, `subject` tùy chọn cho tài khoản cá nhân):
`/admin/oauth/status|start|disconnect|subjects`, `/admin/accounts`, `/admin/accounts/default`, `/admin/oauth/forget-org`.
Callback xong thì chuyển trình duyệt về trang Kết nối của cAI (`CAI_GOOGLE_MCP_RETURN_URL`) kèm
`connector=<gợi ý>&oauth=connected|denied|error[&reason=<mã>]&account=<account_id>`. Spec 057: `start` nhận
`expected_email` (`login_hint`; tài khoản khác → thu hồi token vừa nhận, `reason=account_mismatch`) và `return_path`.
`POST /admin/calendar/freebusy` (Spec 057, không phải tool của model) `{subjects, time_min, time_max, timezone}` → mỗi
subject `{subject, status: ok, busy: [{start, end}]}` lấy bằng token của **chính** subject trên lịch `primary`
(FreeBusy API), hoặc `{subject, status: not_connected | error}`; không trả gì ngoài khối bận.

Biến của server đọc từ môi trường của shell, rồi từ file env riêng của server (mặc định
`.local/mcp_google/server.env`, gitignored; đổi bằng `--env-file` hoặc `CAI_GOOGLE_MCP_ENV_FILE`) cho biến shell chưa
đặt. Server không đọc `.env` của cAI: client secret và khóa mã hóa không đi qua API/worker.

Chạy: `npm run mcp:google` (= `uv run --directory backend python ../tools/mcp_google/server.py --port 8766`),
endpoint `http://127.0.0.1:8766/mcp`. Test gọi `start_in_thread()` / `stop()`.
"""

import argparse
import csv
import dataclasses
import io
import json
import os
import secrets
import sys
import threading
import time
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import anyio
import uvicorn
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

sys.path.insert(0, str(Path(__file__).resolve().parent))

# `google_accounts` thêm thư mục tools/ vào sys.path nên import kit được ngay sau nó (tên module có tiền tố để không
# trùng `accounts` của connector khác khi test nạp nhiều server trong một process).
from google_accounts import (  # noqa: E402 — module cùng thư mục
    DEFAULT_PROFILE, FAKE_ACCOUNT_EMAIL, PRODUCT_ID, GoogleOAuthProvider, GoogleOAuthSim, KitOpener, StaticToken,
    backend_error, import_legacy_store, oauth_config, personal_scope_profile, product_config, provider_client,
    scope_profile,
)
from connector_kit import errors  # noqa: E402
from connector_kit.accounts import (  # noqa: E402
    ORG_ID_RE, SUBJECT_ID_RE, AccessSession, AccountManager, ProductConfig, StateSealer, check_org, check_subject,
)
from connector_kit.app import (  # noqa: E402
    ACCOUNT_MODE_HEADER, AccountArg, BearerGuard, CallContext, ConnectorApp, check_bind_host, check_runtime, load_env_file, required_env,
    sealer_from_env,
)
from connector_kit.errors import ConnectorError  # noqa: E402
from connector_kit.http import ProviderClient  # noqa: E402
from connector_kit.ledger import MemoryLedger, WriteLedger, fingerprint, ledger_from_env  # noqa: E402
from connector_kit.simulator import SimConsent  # noqa: E402
from connector_kit.vault import MemoryVault, vault_from_env  # noqa: E402
from google_backend import (  # noqa: E402 — module cùng thư mục
    DOC_MIME, FOLDER_MIME, MAX_SHEETS_PER_FILE, SHEET_MIME, TEXT_MIME_PREFIX, BackendError, FakeBackend,
    GoogleApiBackend, ServiceAccountToken, check_calendar_id, check_event_id, check_file_id, column_letters,
)
from folders import ALLOWED_FOLDERS_HEADER, AncestryCache, FolderScope, parse_allowed_folders  # noqa: E402
from google_picker import (  # noqa: E402
    PickedView, PickerKeys, keys_from_env, origin_of, picked_assets, picked_of, register_picker)
from sheet_layout import LEGEND, header_rows_at, outline, render_html  # noqa: E402
from sheet_writes import (  # noqa: E402
    MAX_APPEND_ROWS, MAX_DELETE_ROWS, MAX_FORMAT_CELLS, MAX_INSERT_ROWS, MAX_NOTE_CHARS, MAX_UPDATE_CELLS,
    MAX_VALUES_CHARS, MAX_WRITE_CELLS, PLANNERS, PREVIEW_ARGS, parse_grid, preview_args,
)

MCP_PATH = "/mcp"
DEFAULT_PORT = 8766
REPO_ROOT = Path(__file__).resolve().parents[2]
KEY_FILE_ENV = "CAI_GOOGLE_SA_KEY_FILE"
FAKE_ENV = "CAI_GOOGLE_MCP_FAKE"
AUTH_ENV = "CAI_GOOGLE_MCP_AUTH"
SHARED_TOKEN_ENV = "CAI_GOOGLE_MCP_SHARED_TOKEN"
CLIENT_ID_ENV = "CAI_GOOGLE_MCP_CLIENT_ID"
CLIENT_SECRET_ENV = "CAI_GOOGLE_MCP_CLIENT_SECRET"
REDIRECT_URI_ENV = "CAI_GOOGLE_MCP_REDIRECT_URI"
RETURN_URL_ENV = "CAI_GOOGLE_MCP_RETURN_URL"
STORE_FILE_ENV = "CAI_GOOGLE_MCP_STORE_FILE"
STORE_KEY_ENV = "CAI_GOOGLE_MCP_STORE_KEY"
ENV_FILE_ENV = "CAI_GOOGLE_MCP_ENV_FILE"
DEFAULT_ENV_FILE = REPO_ROOT / ".local" / "mcp_google" / "server.env"
DEFAULT_REDIRECT_URI = f"http://127.0.0.1:{DEFAULT_PORT}/oauth/callback"
DEFAULT_RETURN_URL = "http://localhost:5173/connections"
DEFAULT_STORE_FILE = REPO_ROOT / ".local" / "mcp_google" / "tokens.enc"
# Spec 131: kho tài khoản của kit ở máy dev (production: `CAI_CONNECTOR_VAULT=secretsmanager`).
ACCOUNTS_FILE_ENV = "CAI_GOOGLE_MCP_ACCOUNTS_FILE"
DEFAULT_ACCOUNTS_FILE = REPO_ROOT / ".local" / "mcp_google" / "accounts.enc"
ORG_HEADER = "x-cai-org-id"
# Spec 032: subject (principal id của requester) do cAI gửi khi gọi tool họ `personal_*`.
SUBJECT_HEADER = "x-cai-subject-id"
MODES = ("oauth", "service_account", "fake")
# Trần kết quả (hằng số, đề xuất khởi điểm): giữ JSON trả về dưới trần CAI_MCP_MAX_OUTPUT_CHARS (8000) của cAI.
MAX_SEARCH_RESULTS = 25
MAX_TEXT_CHARS = 6000
MAX_CELLS = 500
MAX_ADMIN_BODY_BYTES = 4096
# Trần CSV của `sheets_export` (hằng số, đề xuất khởi điểm, Spec 024): khớp trần mặc định CAI_SANDBOX_MAX_FILE_BYTES.
MAX_EXPORT_BYTES = 5_000_000
# Trần tool ghi (hằng số, đề xuất khởi điểm, Spec 023/032) nằm ở `sheet_writes`; tạo file:
MAX_CREATE_CHARS = 20_000
# Spec 032 §3: trần ô của `sheets_read_rendered`, vùng quét của `sheets_describe` (dòng × cột), trần nội dung
# `drive_export_text` (nạp corpus), số file tối đa của `drive_list`.
MAX_RENDER_CELLS = 2000
MAX_OUTLINE_ROWS = 1000
MAX_OUTLINE_COLUMNS = 52
MAX_LIST_FILES = 500
MAX_LIST_DEPTH = 5
MAX_EXPORT_ROWS = 5000  # số dòng tối đa mỗi sheet khi xuất Markdown cho corpus
MAX_NAME_CHARS = 200
# Trần tool Calendar (hằng số, đề xuất khởi điểm, Spec 032).
MAX_CALENDAR_RESULTS = 25
MAX_EVENT_SUMMARY_CHARS = 500
MAX_EVENT_TEXT_CHARS = 4000
MAX_EVENT_TIME_CHARS = 64
MAX_ATTENDEES = 50
MAX_ATTENDEE_CHARS = 200
MAX_EVENT_ID_CHARS = 200
# Sổ khóa chống trùng: tối đa số mục, giữ trong bao lâu (giây).
IDEMPOTENCY_MAX_ENTRIES = 1000
IDEMPOTENCY_TTL_SECONDS = 24 * 3600
IDEMPOTENCY_META_KEY = "cai/idempotency_key"
# Spec 057: lời gọi ghi sự kiện luôn để Google gửi email mời/cập nhật/hủy cho người được mời.
SEND_UPDATES = "all"
# Spec 057 §3: trần của endpoint khối bận (số subject mỗi lời gọi, độ dài khoảng thời gian).
MAX_FREEBUSY_SUBJECTS = 20
MAX_FREEBUSY_DAYS = 62

READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
# Tool ghi: thêm dòng / tạo file (hoàn tác được bằng tay) và ghi đè ô (mất giá trị cũ nếu không khôi phục).
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False)
OVERWRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=False)
# Xóa dòng (Spec 032): mất dữ liệu nếu không hoàn tác; không idempotent (xóa lần hai xóa dòng khác).
DELETE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False)
# Ghi sự kiện lịch (Spec 091 §6): Google gửi email mời/cập nhật/hủy cho người được mời → chạm người ngoài lời gọi.
INVITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True)
INVITE_OVERWRITE = ToolAnnotations(read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=True)
CREATE_KINDS = {  # kind → (mime type của file trên Drive, mime type nội dung upload)
    "document": (DOC_MIME, "text/plain; charset=UTF-8"),
    "spreadsheet": (SHEET_MIME, "text/csv; charset=UTF-8"),
    "text": ("text/plain", "text/plain; charset=UTF-8"),
}


def source_id(file_id: str, modified_time: str, a1_range: str | None = None) -> str:
    base = f"gdrive:{file_id}@{modified_time}" if a1_range is None else f"gsheets:{file_id}@{modified_time}"
    return base if a1_range is None else f"{base}#{a1_range}"


def _ok(payload: dict[str, Any]) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))])


def _error(code: str, message: str, details: dict[str, Any] | None = None) -> CallToolResult:
    body: dict[str, Any] = {"error": {"code": code, "message": message}}
    if details:
        body["error"]["details"] = details
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(body, ensure_ascii=False))],
                          is_error=True)


def _failed(error: BackendError) -> CallToolResult:
    return _error(error.code, error.message, error.details)


def _cap_text(text: str) -> tuple[str, bool]:
    return (text[:MAX_TEXT_CHARS], True) if len(text) > MAX_TEXT_CHARS else (text, False)


def _cap_grid(grid: list[list[Any]], budget: int) -> tuple[list[list[Any]], int, bool]:
    """Giữ tối đa `budget` ô (theo dòng); trả lưới đã cắt, số ô đã dùng, có cắt không."""
    kept: list[list[Any]] = []
    used = 0
    for row in grid:
        if used + len(row) > budget:
            if budget - used > 0:
                kept.append(row[:budget - used])
                used = budget
            return kept, used, True
        kept.append(row)
        used += len(row)
    return kept, used, False


# --- Chế độ xác thực với Google ---


class Workspace:
    """Nguồn dữ liệu theo org, theo subject (Spec 032) và theo tài khoản (Spec 131)."""

    mode = "oauth"

    def backend_for(self, org_id: str | None, subject: str | None = None, *, write: bool = False,
                    account: str | None = None) -> Any:
        """Backend của tài khoản; `write=True` (tool ghi) còn kiểm tài khoản đã cấp scope ghi (Spec 023/032)."""
        raise NotImplementedError

    def status(self, org_id: str, subject: str | None = None) -> dict[str, Any]:
        raise NotImplementedError


class KitWorkspace(Workspace):
    """Tài khoản OAuth trên connector kit (Spec 131): nhiều tài khoản mỗi org/người, kho token theo
    `CAI_CONNECTOR_VAULT`, sức khỏe ghi theo từng lời gọi Google API."""

    mode = "oauth"

    def __init__(self, manager: AccountManager, client: ProviderClient, *, profile: str = DEFAULT_PROFILE,
                 picker: PickerKeys | None = None, personal_profile: str | None = None) -> None:
        self.manager = manager
        self.client = client
        self.profile = profile
        # Spec 175 §7: hồ sơ scope của kết nối cá nhân (None = như của tổ chức).
        self.personal_profile = personal_profile or profile
        self.picker_keys = picker

    @property
    def fake_consent(self) -> SimConsent | None:
        return None

    def session(self, org_id: str | None, subject: str | None = None, *, write: bool = False,
                account: str | None = None) -> AccessSession:
        try:
            return self.manager.access(check_org(org_id), subject, account or None, write=write)
        except ConnectorError as error:
            raise backend_error(error) from None

    def backend(self, session: AccessSession, org_id: str, subject: str | None) -> Any:
        manager = self.manager

        def on_error(code: str, retry_after: float | None) -> None:
            if code == errors.REAUTH_REQUIRED:
                manager.forget_access(session.key)  # 401: lần sau làm mới token, bị thu hồi thì thành reauth_required
            manager.note_error(session.key, code, retry_after=retry_after)

        opener = KitOpener(self.client, on_ok=lambda: manager.note_ok(session.key), on_error=on_error)
        return GoogleApiBackend(StaticToken(session.token or ""), opener=opener)

    def picker_source(self, session: AccessSession, org_id: str, subject: str | None) -> Any:
        """Backend kiểm mục vừa chọn bằng Google Picker: chế độ thật = backend của tài khoản (Google đã cấp file cho
        app khi người dùng chọn)."""
        return self.backend(session, org_id, subject)

    def backend_for(self, org_id: str | None, subject: str | None = None, *, write: bool = False,
                    account: str | None = None) -> Any:
        session = self.session(org_id, subject, write=write, account=account)
        return self.backend(session, check_org(org_id), subject)

    def status(self, org_id: str, subject: str | None = None) -> dict[str, Any]:
        return self.manager.status(org_id, subject)


class FakeWorkspace(KitWorkspace):
    """Dữ liệu tổng hợp + Google giả: tài khoản phải "kết nối" (màn đồng ý giả của kit) trước khi tool trả dữ liệu,
    như chế độ oauth; adapter OAuth, kho token, sức khỏe là code thật.

    Tài khoản org dùng chung một FakeBackend (như Spec 016/018); mỗi người (Spec 032) có FakeBackend riêng (dữ liệu
    giống fixture nhưng state ghi độc lập).
    """

    mode = "fake"

    def __init__(self, public_origin: str = f"http://127.0.0.1:{DEFAULT_PORT}", *, profile: str = DEFAULT_PROFILE,
                 personal_profile: str | None = None) -> None:
        self.sim = GoogleOAuthSim()
        client = provider_client(self.sim)
        product, personal = scope_products(profile, personal_profile)
        self.provider = GoogleOAuthProvider(oauth_config("fake-client", "fake-secret", f"{public_origin}/oauth/callback",
                                                         authorize_url=f"{public_origin}/oauth/fake-consent"),
                                            client, product, personal_product=personal)
        super().__init__(AccountManager(product, self.provider, MemoryVault(), StateSealer(), personal_product=personal),
                         client, profile=profile, personal_profile=personal_profile)
        self.data = FakeBackend()
        self._user_data: dict[tuple[str, str], FakeBackend] = {}
        self._created: dict[str, set[str]] = {}  # hồ sơ `picked`: file cAI tạo, theo tài khoản
        self._lock = threading.Lock()

    @property
    def fake_consent(self) -> SimConsent:
        return SimConsent(self.sim)

    def set_origin(self, origin: str) -> None:
        """Origin thật của server (cổng chọn lúc chạy): màn đồng ý giả nằm trên chính server."""
        self.provider.config = dataclasses.replace(self.provider.config, authorize_url=f"{origin}/oauth/fake-consent",
                                                   redirect_uri=f"{origin}/oauth/callback")

    def picker_source(self, session: AccessSession, org_id: str, subject: str | None) -> Any:
        """Picker giả: mục vừa chọn chưa nằm trong `picked`, nên kiểm trên dữ liệu đầy đủ của tài khoản."""
        if subject is None:
            return self.data
        with self._lock:
            return self._user_data.setdefault((org_id, subject), FakeBackend())

    def backend(self, session: AccessSession, org_id: str, subject: str | None) -> Any:
        self.manager.note_ok(session.key)
        data = self.picker_source(session, org_id, subject)
        if (self.personal_profile if subject else self.profile) != "picked":
            return data
        # `drive.file` giả: chỉ thấy mục đã chọn bằng Picker và file cAI tạo (Google tự giới hạn ở chế độ thật).
        with self._lock:
            created = self._created.setdefault(session.key, set())
        return PickedView(data, picked_of(self.manager.vault.get(session.key)), created)

    def revoke_all(self) -> None:
        """Google giả thu hồi mọi token (người dùng đổi mật khẩu, gỡ quyền app): lời gọi sau gặp `invalid_grant`."""
        self.sim.expire_all()
        self.manager.clear_access_cache()

    def restore_all(self) -> None:
        self.sim.restore_all()

    def user_data(self, org_id: str, subject: str) -> FakeBackend | None:
        """Backend fake của một người (test dùng để kiểm state ghi theo subject)."""
        return self._user_data.get((check_org(org_id), subject))

    def code_for(self, email_address: str | None = None, *, write: bool = True, subject: str | None = None) -> str:
        """Code của màn đồng ý giả cho `email_address` (mặc định tài khoản demo); `write=False` = người dùng bỏ chọn
        quyền ghi; `subject` = kết nối cá nhân (bộ scope cá nhân, Spec 175 §7)."""
        product = self.manager.product_for(subject)
        scopes = product.scopes if write else tuple(scope for scope in product.scopes
                                                    if scope not in product.write_scopes)
        identity = self.sim.identity_for(email_address or FAKE_ACCOUNT_EMAIL)
        return self.sim.issue_code(product.product_id, identity, scopes)


def scope_products(profile: str, personal_profile: str | None) -> tuple[ProductConfig, ProductConfig | None]:
    """(bộ scope của tổ chức, bộ scope cá nhân hoặc None khi hai hồ sơ như nhau), Spec 175 §7."""
    personal = personal_profile or profile
    return product_config(profile), (product_config(personal) if personal != profile else None)


class ServiceAccountWorkspace(Workspace):
    """Spec 016 (cách cũ, giữ nguyên): một service account cho mọi org; không có luồng OAuth; bỏ qua subject."""

    mode = "service_account"

    def __init__(self, backend: Any, email: str) -> None:
        self._backend = backend
        self.email = email

    def backend_for(self, org_id: str | None, subject: str | None = None, *, write: bool = False,
                    account: str | None = None) -> Any:
        return self._backend

    def status(self, org_id: str, subject: str | None = None) -> dict[str, Any]:
        # Scope ghi luôn có trong token service account; ghi được hay không tùy file có chia sẻ quyền Editor.
        return {"status": "connected", "email": self.email, "write_access": True}


# --- Tool ghi: chống trùng (Spec 023, Spec 130 §6); kiểm đối số + diff nằm ở `sheet_writes` ---


def idempotency_key(ctx: Context | None) -> str | None:
    """effect_key của cAI trong `_meta` của request `tools/call` (Spec 022); None nếu không có."""
    meta = getattr(ctx.request_context, "meta", None) if ctx is not None else None
    value = meta.get(IDEMPOTENCY_META_KEY) if isinstance(meta, dict) else None
    return value if isinstance(value, str) and 0 < len(value) <= 200 else None


def _csv(grid: list[list[Any]]) -> bytes:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(
        [["" if cell is None else ("TRUE" if cell else "FALSE") if isinstance(cell, bool) else cell for cell in row]
         for row in grid])
    return buffer.getvalue().encode("utf-8")


# --- MCP tools ---


def _ledger_run(ledger: WriteLedger, slot: tuple[str, str, str] | None, tool: str, args: dict[str, Any],
                action: Callable[[], dict[str, Any]]) -> CallToolResult:
    """Lệnh ghi qua sổ chống trùng của kit; lỗi của action (`BackendError`) thành lỗi có cấu trúc, không ghi một phần.

    Lỗi chắc chắn (kiểm đối số, Google từ chối) xóa slot để chạy lại được; `outcome_unknown` giữ slot (Spec 130 §6)."""
    def run() -> dict[str, Any]:
        try:
            return action()
        except BackendError as error:
            raise ConnectorError(error.code, error.message, details=error.details) from None

    try:
        if slot is None:
            return _ok(run())
        payload, replayed = ledger.run(slot, fingerprint(tool, args), run)
    except ConnectorError as error:
        return _failed(BackendError(error.code, error.message, details=error.details))
    return _ok(payload | ({"replayed": True} if replayed else {}))


def register_tools(server: MCPServer, fetch: "FetchFn", scope: "ScopeFn", write: "WriteFn") -> None:
    register_drive_search(server, fetch, scope)
    register_drive_read(server, fetch, scope)
    register_sheets_read(server, fetch, scope)
    register_sheets_export(server, fetch, scope)
    register_drive_list_folder(server, fetch, scope)
    register_drive_export_text(server, fetch, scope)
    register_sheets_outline(server, fetch, scope)
    register_sheets_read_rendered(server, fetch, scope)
    register_calendar_list_calendars(server, fetch)
    register_calendar_list_events(server, fetch)
    register_sheets_append_values(server, fetch, write)
    register_sheets_update_values(server, fetch, write)
    register_sheets_insert_rows(server, fetch, write)
    register_sheets_delete_rows(server, fetch, write)
    register_sheets_format_range(server, fetch, write)
    register_sheets_set_note(server, fetch, write)
    register_sheets_preview_write(server, fetch, scope)
    register_drive_create_file(server, fetch, write)
    register_calendar_create_event(server, fetch, write)
    register_calendar_update_event(server, fetch, write)
    register_calendar_delete_event(server, fetch, write)


def build_connector(workspace: KitWorkspace, token: str, *, return_url: str = DEFAULT_RETURN_URL,
                    ledger: WriteLedger | None = None, cache: AncestryCache | None = None) -> ConnectorApp:
    """Server Google trên connector kit (Spec 131): giao thức quản trị v2, callback `/oauth/google/callback` (và
    `/oauth/callback` cho redirect URI đã đăng ký), màn đồng ý giả ở chế độ fake, sổ chống trùng dùng chung."""
    connector = ConnectorApp(name="cai-google-workspace", version="2.0.0", products={PRODUCT_ID: workspace.manager},
                             token=token, return_url=return_url, fake=workspace.fake_consent,
                             ledger=ledger or ledger_from_env(), slug="google", log_prefix="[mcp-google]",
                             assets={PRODUCT_ID: picked_assets(workspace.manager)})
    cache = cache or AncestryCache()

    def call_of(ctx: Context, personal: bool) -> CallContext:
        try:
            return connector.call_context(ctx, personal=personal)
        except ConnectorError as error:
            raise backend_error(error) from None

    def fetch(ctx: Context, *, personal: bool = False, write: bool = False, account: str = "") -> Any:
        """Backend của tài khoản cho lời gọi tool (Spec 032): họ personal bắt buộc subject — requester của run do cAI
        gửi qua `X-Cai-Subject-Id`; họ org bỏ qua subject. `account` trống = tài khoản mặc định (Spec 130 §1)."""
        call = call_of(ctx, personal)
        return workspace.backend_for(call.org_id, call.subject, write=write, account=account or None)

    def scope(ctx: Context, source: Any) -> FolderScope:
        """Thư mục được phép của binding (Spec 032 §2): header do cAI đặt, model không sửa được."""
        allowed = parse_allowed_folders((ctx.headers or {}).get(ALLOWED_FOLDERS_HEADER))
        return FolderScope(allowed, source, cache, (ctx.headers or {}).get(ORG_HEADER) or "")

    def write(ctx: Context, tool: str, args: dict[str, Any], action: Callable[[Any, FolderScope], dict[str, Any]],
              *, personal: bool, account: str = "") -> CallToolResult:
        """Tool ghi: tài khoản có scope ghi + giới hạn thư mục của binding + sổ chống trùng theo idempotency key (slot
        phân biệt tài khoản)."""
        try:
            call = call_of(ctx, personal)
            session = workspace.session(call.org_id, call.subject, write=True, account=account or None)
            source = workspace.backend(session, call.org_id, call.subject)
            folders = scope(ctx, source)
        except BackendError as error:
            return _failed(error)
        key = idempotency_key(ctx)
        return _ledger_run(connector.ledger, (PRODUCT_ID, session.key, key) if key else None, tool, args,
                           lambda: action(source, folders))

    register_tools(connector.server, fetch, scope, write)
    # Spec 130 §3: model xem tài khoản đã kết nối (nhãn, mặc định, sức khỏe) rồi chọn bằng đối số `account`.
    connector.register_list_accounts("google_list_accounts", PRODUCT_ID)
    connector.register_list_accounts("personal_google_list_accounts", PRODUCT_ID, personal=True)
    _freebusy_route(connector.server, workspace)
    # Spec 131 §5: trang Google Picker trên chính server (đường `/oauth/google/*` công khai như callback).
    config = lambda: workspace.manager.provider.config  # noqa: E731 — chế độ fake đổi origin lúc chạy (set_origin)
    register_picker(connector, workspace, workspace.picker_keys,
                    fake_files=workspace.data.all_items if isinstance(workspace, FakeWorkspace) else None,
                    client_id=lambda: config().client_id, origin=lambda: origin_of(config().redirect_uri))
    return connector


def build_server(workspace: Workspace, *, return_url: str = DEFAULT_RETURN_URL,
                 ledger: WriteLedger | None = None, cache: AncestryCache | None = None) -> MCPServer:
    """Chế độ service account (Spec 016, cách cũ): không có tài khoản OAuth; giao thức quản trị chỉ có trạng thái."""
    server = MCPServer(name="cai-google-workspace", version="2.0.0", log_level="WARNING")
    ledger = ledger or MemoryLedger()
    cache = cache or AncestryCache()

    def org_of(ctx: Context) -> str | None:
        return (ctx.headers or {}).get(ORG_HEADER)

    def fetch(ctx: Context, *, personal: bool = False, write: bool = False, account: str = "") -> Any:
        personal = personal or (ctx.headers or {}).get(ACCOUNT_MODE_HEADER) == "personal"  # Spec 175 §4
        if personal and check_subject((ctx.headers or {}).get(SUBJECT_HEADER)) is None:
            raise BackendError("subject_missing", "tool Google cá nhân cần người dùng đã kết nối tài khoản của mình; "
                                                  "cAI phải gửi header X-Cai-Subject-Id")
        return workspace.backend_for(org_of(ctx), None, write=write)

    def scope(ctx: Context, source: Any) -> FolderScope:
        allowed = parse_allowed_folders((ctx.headers or {}).get(ALLOWED_FOLDERS_HEADER))
        return FolderScope(allowed, source, cache, org_of(ctx) or "")

    def write(ctx: Context, tool: str, args: dict[str, Any], action: Callable[[Any, FolderScope], dict[str, Any]],
              *, personal: bool, account: str = "") -> CallToolResult:
        try:
            source = fetch(ctx, personal=personal, write=True)
            folders = scope(ctx, source)
        except BackendError as error:
            return _failed(error)
        key = idempotency_key(ctx)
        return _ledger_run(ledger, (PRODUCT_ID, f"service-account/{org_of(ctx) or ''}", key) if key else None, tool,
                           args, lambda: action(source, folders))

    register_tools(server, fetch, scope, write)
    _service_account_routes(server, workspace)
    _flatten_schemas(server)
    return server

# --- Đăng ký tool: tên thường (tài khoản theo chế độ, Spec 175) và bí danh cá nhân personal_* (Spec 032) ---

FetchFn = Callable[..., Any]
WriteFn = Callable[..., CallToolResult]
ScopeFn = Callable[[Context, Any], FolderScope]


def _tool_name(base: str, personal: bool) -> str:
    return f"personal_{base}" if personal else base


def planned(tool: str, args: dict[str, Any]) -> Any:
    """Action ghi Sheets theo planner chung với bản xem trước: kiểm thư mục, dựng kế hoạch, chặn/ghi."""
    def action(source: Any, folders: FolderScope) -> dict[str, Any]:
        folders.check(check_file_id(args["spreadsheet_id"]))
        return PLANNERS[tool](source, args).run()
    return action


def register_drive_search(server: MCPServer, fetch: FetchFn, scope: ScopeFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"

        @server.tool(name=_tool_name("drive_search", personal),
                     description=f"Tìm file trên Google Drive {where} mà tài khoản Google xem được, theo tên hoặc "
                                  "nội dung. Trả tên, mime type, file_id, modified_time, link và source_id. Tool bị "
                                  "giới hạn thư mục chỉ tìm trong các thư mục được phép (kể cả thư mục con). Tài "
                                  "khoản chỉ cấp quyền theo file (drive.file) chỉ thấy file và thư mục đã chọn cho cAI "
                                  "cùng file cAI tạo: không thấy file thì có thể file chưa được chọn (người dùng bấm "
                                  "Chọn file cho cAI ở trang Kết nối).",
                     annotations=READ_ONLY)
        def impl(
            query: Annotated[str, Field(min_length=1, max_length=200, description="Từ khóa tìm trong tên/nội dung file")],
            max_results: Annotated[int, Field(ge=1, le=MAX_SEARCH_RESULTS, description="Số file tối đa trả về")],
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            try:
                source = fetch(ctx, personal=personal, account=account)
                folders = scope(ctx, source)
                if not folders.limited:
                    files = source.search(query, max_results + 1)
                else:
                    parents = folders.search_parents()
                    # Cây thư mục quá lớn để lọc trong truy vấn: tìm rộng hơn rồi lọc từng kết quả theo tổ tiên.
                    want = max_results + 1 if parents is not None else min(4 * max_results, 100)
                    found = source.search(query, want, parents=parents) if parents is not None \
                        else source.search(query, want)
                    files = [item for item in found if folders.contains(item["file_id"])]
            except BackendError as error:
                return _failed(error)
            truncated = len(files) > max_results
            items = [item | {"source_id": source_id(item["file_id"], item["modified_time"])} for item in files[:max_results]]
            return _ok({"query": query, "files": items, "truncated": truncated})

    make(False)
    make(True)


def register_drive_read(server: MCPServer, fetch: FetchFn, scope: ScopeFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"

        @server.tool(name=_tool_name("drive_read", personal),
                     description=f"Đọc nội dung một file Drive {where} theo file_id: Google Docs thành text, Google "
                                 "Sheets thành giá trị các sheet, file text/markdown/csv thành nội dung. Loại khác "
                                 "báo unsupported_file_type.",
                     annotations=READ_ONLY)
        def impl(
            file_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id lấy từ drive_search")],
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            try:
                source = fetch(ctx, personal=personal, account=account)
                scope(ctx, source).check(check_file_id(file_id))
                meta = source.metadata(check_file_id(file_id))
                mime = meta["mime_type"]
                base = meta | {"source_id": source_id(meta["file_id"], meta["modified_time"])}
                if mime == DOC_MIME or mime.startswith(TEXT_MIME_PREFIX):
                    text = source.document_text(meta["file_id"]) if mime == DOC_MIME else source.file_text(meta["file_id"])
                    content, truncated = _cap_text(text)
                    return _ok(base | {"kind": "document" if mime == DOC_MIME else "text", "content": content,
                                       "truncated": truncated})
                if mime == SHEET_MIME:
                    titles = source.sheet_titles(meta["file_id"])
                    sheets, used, truncated = [], 0, len(titles) > MAX_SHEETS_PER_FILE
                    for title in titles[:MAX_SHEETS_PER_FILE]:
                        grid, cells, cut = _cap_grid(source.values(meta["file_id"], _quoted(title)), MAX_CELLS - used)
                        used += cells
                        sheets.append({"title": title, "values": grid})
                        if cut:
                            truncated = True
                            break
                    return _ok(base | {"kind": "spreadsheet", "sheets": sheets, "truncated": truncated})
                return _error("unsupported_file_type", f"không đọc được loại file {mime}: chỉ hỗ trợ Google Docs, "
                                                       "Google Sheets và file text/markdown/csv")
            except BackendError as error:
                return _failed(error)

    make(False)
    make(True)


def register_sheets_read(server: MCPServer, fetch: FetchFn, scope: ScopeFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"

        @server.tool(name=_tool_name("sheets_read", personal),
                     description=f"Đọc giá trị ô của một Google Sheets {where} theo range A1 (ví dụ "
                                 "'Sheet1!A1:D20' hoặc tên sheet).",
                     annotations=READ_ONLY)
        def impl(
            spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
            range: Annotated[str, Field(min_length=1, max_length=200, description="Range A1, ví dụ Sheet1!A1:D20")],  # noqa: A002
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            try:
                source = fetch(ctx, personal=personal, account=account)
                scope(ctx, source).check(check_file_id(spreadsheet_id))
                meta = source.metadata(check_file_id(spreadsheet_id))
                if meta["mime_type"] != SHEET_MIME:
                    return _error("unsupported_file_type", f"file {meta['file_id']} không phải Google Sheets")
                grid, _, truncated = _cap_grid(source.values(meta["file_id"], range), MAX_CELLS)
            except BackendError as error:
                return _failed(error)
            return _ok({"spreadsheet_id": meta["file_id"], "name": meta["name"], "range": range,
                        "modified_time": meta["modified_time"], "link": meta["link"],
                        "source_id": source_id(meta["file_id"], meta["modified_time"], range),
                        "values": grid, "truncated": truncated})

    make(False)
    make(True)


def register_sheets_export(server: MCPServer, fetch: FetchFn, scope: ScopeFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"

        @server.tool(name=_tool_name("sheets_export", personal),
                     description=f"Xuất toàn bộ một sheet của Google Sheets {where} thành CSV đầy đủ (không cắt theo "
                                 f"số ô), trả nguyên văn CSV (dòng đầu là dòng đầu của sheet). sheet là tên sheet; "
                                 f"chuỗi rỗng = sheet đầu tiên. Tối đa {MAX_EXPORT_BYTES} byte. Dùng cho phân tích "
                                 "trong sandbox (cAI lưu kết quả thành file của run).",
                     annotations=READ_ONLY)
        def impl(
            spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
            sheet: Annotated[str, Field(max_length=200, description="Tên sheet; chuỗi rỗng = sheet đầu tiên")],
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            try:
                source = fetch(ctx, personal=personal, account=account)
                scope(ctx, source).check(check_file_id(spreadsheet_id))
                meta = spreadsheet(source, spreadsheet_id)
                titles = source.sheet_titles(meta["file_id"])
                if not titles:
                    return _error("invalid_argument", "spreadsheet không có sheet nào")
                title = sheet.strip() or titles[0]
                if title not in titles:
                    return _error("invalid_argument", f"không có sheet '{title}'")
                data = _csv(source.values(meta["file_id"], _quoted(title)))
            except BackendError as error:
                return _failed(error)
            if len(data) > MAX_EXPORT_BYTES:
                return _error("export_too_large", f"sheet '{title}' xuất ra {len(data)} byte, vượt trần {MAX_EXPORT_BYTES}")
            return CallToolResult(content=[TextContent(type="text", text=data.decode("utf-8"))])

    make(False)
    make(True)


def register_drive_list_folder(server: MCPServer, fetch: FetchFn, scope: ScopeFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"

        @server.tool(name=_tool_name("drive_list", personal),
                     description=f"Liệt kê file và thư mục con trong một thư mục Drive {where} (tên, mime type, "
                                 "file_id, modified_time, đường dẫn tương đối). recursive = true thì đi cả thư mục "
                                 f"con (tối đa {MAX_LIST_DEPTH} cấp, {MAX_LIST_FILES} mục).",
                     annotations=READ_ONLY)
        def impl(
            folder_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của thư mục")],
            ctx: Context,
            recursive: Annotated[bool, Field(description="Tùy chọn: true = đi cả thư mục con")] = False,
            account: AccountArg = "",
        ) -> CallToolResult:
            try:
                source = fetch(ctx, personal=personal, account=account)
                folders = scope(ctx, source)
                root = check_file_id(folder_id)
                folders.check_target_folder(root)
                meta = source.metadata(root)
                if meta["mime_type"] != FOLDER_MIME:
                    return _error("invalid_argument", f"{root} không phải thư mục")
                items, truncated = [], False
                queue: list[tuple[str, str, int]] = [(root, "", 0)]
                while queue and not truncated:
                    folder, path, depth = queue.pop(0)
                    for item in source.list_folder(folder):
                        if len(items) >= MAX_LIST_FILES:
                            truncated = True
                            break
                        items.append(item | {"path": f"{path}{item['name']}",
                                             "source_id": source_id(item["file_id"], item["modified_time"])})
                        if recursive and item["mime_type"] == FOLDER_MIME and depth + 1 < MAX_LIST_DEPTH:
                            queue.append((item["file_id"], f"{path}{item['name']}/", depth + 1))
            except BackendError as error:
                return _failed(error)
            return _ok({"folder_id": root, "name": meta["name"], "recursive": recursive, "files": items,
                        "truncated": truncated})

    make(False)
    make(True)


def register_drive_export_text(server: MCPServer, fetch: FetchFn, scope: ScopeFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"

        @server.tool(name=_tool_name("drive_export_text", personal),
                     description=f"Toàn văn một file Drive {where} để nạp corpus (không cắt theo 6000 ký tự như "
                                 f"drive_read; trần {MAX_EXPORT_BYTES} ký tự): Google Docs → Markdown/text, Google "
                                 "Sheets → bảng Markdown theo sheet (hàng ẩn đánh dấu), file text/markdown/csv → "
                                 "nội dung.",
                     annotations=READ_ONLY)
        def impl(
            file_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của file")],
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            try:
                source = fetch(ctx, personal=personal, account=account)
                scope(ctx, source).check(check_file_id(file_id))
                meta = source.metadata(check_file_id(file_id))
                mime = meta["mime_type"]
                if mime == DOC_MIME:
                    kind, text = "document", source.document_text(meta["file_id"], markdown=True)
                elif mime.startswith(TEXT_MIME_PREFIX):
                    kind, text = "text", source.file_text(meta["file_id"])
                elif mime == SHEET_MIME:
                    kind, text = "spreadsheet", _sheets_markdown(source, meta)
                else:
                    return _error("unsupported_file_type", f"không xuất được loại file {mime}: chỉ hỗ trợ Google "
                                                           "Docs, Google Sheets và file text/markdown/csv")
            except BackendError as error:
                return _failed(error)
            truncated = len(text) > MAX_EXPORT_BYTES
            return _ok(meta | {"source_id": source_id(meta["file_id"], meta["modified_time"]), "kind": kind,
                               "content": text[:MAX_EXPORT_BYTES], "truncated": truncated})

    make(False)
    make(True)


def register_sheets_outline(server: MCPServer, fetch: FetchFn, scope: ScopeFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"

        @server.tool(name=_tool_name("sheets_describe", personal),
                     description=f"Bố cục của một Google Sheets {where} làm cho người đọc: mỗi tab có vùng đã dùng, "
                                 "các khối bảng phát hiện được (vùng, tiêu đề, số dòng header, tên cột ghép từ header "
                                 "nhiều dòng, dòng tổng), vùng gộp, hàng/cột ẩn, có màu/ghi chú/công thức không. "
                                 "Dùng trước sheets_read_rendered để chọn range.",
                     annotations=READ_ONLY)
        def impl(
            spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            try:
                source = fetch(ctx, personal=personal, account=account)
                scope(ctx, source).check(check_file_id(spreadsheet_id))
                meta = spreadsheet(source, spreadsheet_id)
                sheets_meta = source.sheet_properties(meta["file_id"])
                tabs = []
                for view in sheets_meta[:MAX_SHEETS_PER_FILE]:
                    rows = min(view["row_count"], MAX_OUTLINE_ROWS)
                    cols = min(view["column_count"], MAX_OUTLINE_COLUMNS)
                    grid = source.grid(meta["file_id"], view["title"], f"A1:{column_letters(cols - 1)}{rows}")
                    tabs.append(outline(grid, scanned_truncated=rows < view["row_count"] or cols < view["column_count"]))
            except BackendError as error:
                return _failed(error)
            return _ok({"spreadsheet_id": meta["file_id"], "name": meta["name"], "link": meta["link"],
                        "modified_time": meta["modified_time"],
                        "source_id": source_id(meta["file_id"], meta["modified_time"]), "sheets": tabs,
                        "truncated": len(sheets_meta) > MAX_SHEETS_PER_FILE or any(tab["truncated"] for tab in tabs)})

    make(False)
    make(True)


def register_sheets_read_rendered(server: MCPServer, fetch: FetchFn, scope: ScopeFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"

        @server.tool(name=_tool_name("sheets_read_rendered", personal),
                     description=f"Đọc một range của Google Sheets {where} thành bảng HTML giữ bố cục: "
                                 "rowspan/colspan cho ô gộp, <th> cho dòng header, style đậm/nghiêng/màu, "
                                 "data-formula (kèm giá trị hiển thị), data-note (ghi chú), data-hidden cho hàng/cột "
                                 "ẩn, giá trị giữ định dạng số. range như 'Tuần 40'!A1:G12 hoặc tên sheet; tối đa "
                                 f"{MAX_RENDER_CELLS} ô (truncated).",
                     annotations=READ_ONLY)
        def impl(
            spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
            range: Annotated[str, Field(min_length=1, max_length=200, description="Range A1 kèm tên sheet, hoặc tên sheet")],  # noqa: A002
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            try:
                source = fetch(ctx, personal=personal, account=account)
                scope(ctx, source).check(check_file_id(spreadsheet_id))
                meta = spreadsheet(source, spreadsheet_id)
                title, cells = _sheet_and_cells(source, meta["file_id"], range)
                grid = source.grid(meta["file_id"], title, cells or None)
                # Header nhận theo khối của cả sheet (range có thể cắt giữa bảng).
                view = next(item for item in source.sheet_properties(meta["file_id"]) if item["title"] == title)
                last_col = column_letters(min(view["column_count"], MAX_OUTLINE_COLUMNS) - 1)
                whole = source.grid(meta["file_id"], title, f"A1:{last_col}{min(view['row_count'], MAX_OUTLINE_ROWS)}")
                markup, count, truncated = render_html(grid, max_cells=MAX_RENDER_CELLS,
                                                       header_rows=header_rows_at(whole))
            except BackendError as error:
                return _failed(error)
            shown = f"{_quoted(title)}!{cells}" if cells else _quoted(title)
            return _ok({"spreadsheet_id": meta["file_id"], "name": meta["name"], "sheet": title, "range": shown,
                        "modified_time": meta["modified_time"], "link": meta["link"],
                        "source_id": source_id(meta["file_id"], meta["modified_time"], shown), "legend": LEGEND,
                        "html": markup, "cells": count, "truncated": truncated})

    make(False)
    make(True)


def register_calendar_list_calendars(server: MCPServer, fetch: FetchFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"

        @server.tool(name=_tool_name("calendar_list_calendars", personal),
                     description=f"Liệt kê các Google Calendar {where} mà tài khoản Google thấy được (kèm "
                                 "calendar_id và quyền truy cập) để dùng với calendar_list_events.",
                     annotations=READ_ONLY)
        def impl(ctx: Context, account: AccountArg = "") -> CallToolResult:
            try:
                items = fetch(ctx, personal=personal, account=account).calendar_list()
            except BackendError as error:
                return _failed(error)
            truncated = len(items) > MAX_CALENDAR_RESULTS
            return _ok({"calendars": items[:MAX_CALENDAR_RESULTS], "truncated": truncated})

    make(False)
    make(True)


def register_calendar_list_events(server: MCPServer, fetch: FetchFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"

        @server.tool(name=_tool_name("calendar_list_events", personal),
                     description=f"Liệt kê sự kiện của một Google Calendar {where} trong khoảng thời gian "
                                 "(RFC3339, ví dụ 2026-10-01T00:00:00+07:00; cả ngày là YYYY-MM-DD).",
                     annotations=READ_ONLY)
        def impl(
            calendar_id: Annotated[str, Field(max_length=200,
                                              description="calendar_id từ calendar_list_calendars; chuỗi rỗng = "
                                                          "lịch chính (primary)")],
            time_min: Annotated[str, Field(max_length=MAX_EVENT_TIME_CHARS,
                                           description="Đầu khoảng (RFC3339); chuỗi rỗng = không giới hạn")],
            time_max: Annotated[str, Field(max_length=MAX_EVENT_TIME_CHARS,
                                           description="Cuối khoảng (RFC3339); chuỗi rỗng = không giới hạn")],
            max_results: Annotated[int, Field(ge=1, le=MAX_CALENDAR_RESULTS, description="Số sự kiện tối đa")],
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            try:
                source = fetch(ctx, personal=personal, account=account)
                cal = check_calendar_id(calendar_id)
                events = source.calendar_events(cal, time_min.strip() or None, time_max.strip() or None,
                                                max_results + 1)
            except BackendError as error:
                return _failed(error)
            truncated = len(events) > max_results
            items = [item | {"source_id": f"gcal:{cal}@{item['event_id']}"} for item in events[:max_results]]
            return _ok({"calendar_id": cal, "events": items, "truncated": truncated})

    make(False)
    make(True)


def spreadsheet(source: Any, spreadsheet_id: str) -> dict[str, Any]:
    meta = source.metadata(check_file_id(spreadsheet_id))
    if meta["mime_type"] != SHEET_MIME:
        raise BackendError("unsupported_file_type", f"file {meta['file_id']} không phải Google Sheets")
    return meta


def _flatten_schemas(server: MCPServer) -> None:
    """Bỏ `default` khỏi inputSchema (cAI chỉ nhận tập con không `default`); tham số tùy chọn vẫn không
    nằm trong `required`."""
    for tool in server._tool_manager.list_tools():  # noqa: SLF001 — SDK không có API công khai để sửa schema
        for spec in tool.parameters.get("properties", {}).values():
            spec.pop("default", None)


def _quoted(title: str) -> str:
    return "'" + title.replace("'", "''") + "'"


def register_sheets_append_values(server: MCPServer, fetch: FetchFn, write_fn: WriteFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"
        name = _tool_name("sheets_append_rows", personal)

        @server.tool(name=name,
                     description=f"Thêm dòng vào cuối bảng của một Google Sheets {where} (tool ghi). values là chuỗi "
                                 f"JSON mảng hai chiều, ví dụ [[\"TCK-1002\", \"da_dong\"]]; tối đa {MAX_APPEND_ROWS} "
                                 "dòng, tối đa ô theo trần hệ thống. Giá trị ghi nguyên văn (không thành công thức).",
                     annotations=WRITE)
        def impl(
            spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
            range: Annotated[str, Field(min_length=1, max_length=200, description="Bảng cần thêm dòng, ví dụ Sheet1!A:D")],  # noqa: A002
            values: Annotated[str, Field(min_length=2, max_length=MAX_VALUES_CHARS,
                                         description="Chuỗi JSON mảng hai chiều: các dòng cần thêm")],
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            args = {"spreadsheet_id": spreadsheet_id, "range": range, "values": values}
            return write_fn(ctx, name, args, planned("sheets_append_rows", args), personal=personal, account=account)

    make(False)
    make(True)


def register_sheets_update_values(server: MCPServer, fetch: FetchFn, write_fn: WriteFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"
        name = _tool_name("sheets_update_cells", personal)

        @server.tool(name=name,
                     description=f"Ghi đè giá trị ô trong một range có giới hạn của Google Sheets {where} (tool ghi, "
                                 "mất giá trị cũ). range có ô cụ thể (Sheet1!B2:D5, hoặc ô neo Sheet1!B2); values "
                                 f"là chuỗi JSON mảng hai chiều nằm trong range; tối đa {MAX_UPDATE_CELLS} ô. Ô đang "
                                 "có công thức bị từ chối (formula_protected) trừ khi allow_formula_overwrite = "
                                 "true. Kết quả có previous_values (giá trị/công thức cũ của cả range) để khôi phục.",
                     annotations=OVERWRITE)
        def impl(
            spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
            range: Annotated[str, Field(min_length=1, max_length=200, description="Range A1 có ô cụ thể, ví dụ Sheet1!B2:D5")],  # noqa: A002
            values: Annotated[str, Field(min_length=2, max_length=MAX_VALUES_CHARS,
                                         description="Chuỗi JSON mảng hai chiều: giá trị mới của các ô")],
            ctx: Context,
            allow_formula_overwrite: Annotated[bool, Field(description=(
                "Tùy chọn: true = cho ghi đè ô đang có công thức (mặc định false: từ chối)"))] = False,
            account: AccountArg = "",
        ) -> CallToolResult:
            args = {"spreadsheet_id": spreadsheet_id, "range": range, "values": values}
            if allow_formula_overwrite:
                args["allow_formula_overwrite"] = True
            return write_fn(ctx, name, args, planned("sheets_update_cells", args), personal=personal, account=account)

    make(False)
    make(True)


def register_sheets_insert_rows(server: MCPServer, fetch: FetchFn, write_fn: WriteFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"
        name = _tool_name("sheets_insert_rows", personal)

        @server.tool(name=name,
                     description=f"Chèn dòng trống vào Google Sheets {where} trước dòng before_row (tool ghi; tối đa "
                                 f"{MAX_INSERT_ROWS} dòng), kế thừa định dạng dòng trên; dòng bên dưới dịch xuống, "
                                 "công thức tham chiếu được Google tự dời. values (tùy chọn) là chuỗi JSON mảng hai "
                                 "chiều ghi vào các dòng mới từ cột column (mặc định A). Kết quả có undo.",
                     annotations=WRITE)
        def impl(
            spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
            sheet: Annotated[str, Field(min_length=1, max_length=200, description="Tên sheet (tab)")],
            before_row: Annotated[int, Field(ge=1, le=1_000_000, description="Chèn trước dòng này (số dòng trên Sheet)")],
            count: Annotated[int, Field(ge=1, le=MAX_INSERT_ROWS, description="Số dòng chèn")],
            ctx: Context,
            values: Annotated[str, Field(max_length=MAX_VALUES_CHARS, description=(
                "Tùy chọn: chuỗi JSON mảng hai chiều giá trị các dòng mới; rỗng = dòng trống"))] = "",
            column: Annotated[str, Field(max_length=3, description="Tùy chọn: cột bắt đầu ghi values (mặc định A)")] = "A",
            account: AccountArg = "",
        ) -> CallToolResult:
            args: dict[str, Any] = {"spreadsheet_id": spreadsheet_id, "sheet": sheet, "before_row": before_row,
                                    "count": count}
            args |= {key: value for key, value in (("values", values), ("column", column))
                     if value and not (key == "column" and value == "A")}
            return write_fn(ctx, name, args, planned("sheets_insert_rows", args), personal=personal, account=account)

    make(False)
    make(True)


def register_sheets_delete_rows(server: MCPServer, fetch: FetchFn, write_fn: WriteFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"
        name = _tool_name("sheets_delete_rows", personal)

        @server.tool(name=name,
                     description=f"Xóa dòng của Google Sheets {where} (tool ghi, mất dữ liệu nếu không hoàn tác; "
                                 f"tối đa {MAX_DELETE_ROWS} dòng); dòng bên dưới dịch lên. Dòng có ô công thức bị từ "
                                 "chối (formula_protected) trừ khi allow_formula_overwrite = true. Kết quả có "
                                 "deleted_rows, previous_notes, previous_formats và undo.",
                     annotations=DELETE)
        def impl(
            spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
            sheet: Annotated[str, Field(min_length=1, max_length=200, description="Tên sheet (tab)")],
            start_row: Annotated[int, Field(ge=1, le=1_000_000, description="Dòng đầu tiên cần xóa (số dòng trên Sheet)")],
            count: Annotated[int, Field(ge=1, le=MAX_DELETE_ROWS, description="Số dòng xóa")],
            ctx: Context,
            allow_formula_overwrite: Annotated[bool, Field(description=(
                "Tùy chọn: true = cho xóa dòng có ô công thức (mặc định false: từ chối)"))] = False,
            account: AccountArg = "",
        ) -> CallToolResult:
            args: dict[str, Any] = {"spreadsheet_id": spreadsheet_id, "sheet": sheet, "start_row": start_row,
                                    "count": count}
            if allow_formula_overwrite:
                args["allow_formula_overwrite"] = True
            return write_fn(ctx, name, args, planned("sheets_delete_rows", args), personal=personal, account=account)

    make(False)
    make(True)


def register_sheets_format_range(server: MCPServer, fetch: FetchFn, write_fn: WriteFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"
        name = _tool_name("sheets_format_cells", personal)

        @server.tool(name=name,
                     description=f"Đổi định dạng một range có giới hạn của Google Sheets {where} (tool ghi; tối đa "
                                 f"{MAX_FORMAT_CELLS} ô): background (#RRGGBB, 'none' = xóa màu, rỗng = giữ), bold "
                                 "(keep | on | off), number_format (mẫu định dạng số như #,##0.0 hoặc 0.0%, 'none' = "
                                 "xóa, rỗng = giữ). Không đổi giá trị. Kết quả có previous_formats để hoàn tác.",
                     annotations=WRITE)
        def impl(
            spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
            range: Annotated[str, Field(min_length=1, max_length=200, description="Range A1 có ô cụ thể, ví dụ Sheet1!B2:D5")],  # noqa: A002
            ctx: Context,
            background: Annotated[str, Field(max_length=7, description="Tùy chọn: #RRGGBB, none hoặc rỗng")] = "",
            bold: Annotated[Literal["keep", "on", "off"], Field(description="Tùy chọn: keep (mặc định), on, off")] = "keep",
            number_format: Annotated[str, Field(max_length=50, description="Tùy chọn: mẫu định dạng số, none hoặc rỗng")] = "",
            account: AccountArg = "",
        ) -> CallToolResult:
            args: dict[str, Any] = {"spreadsheet_id": spreadsheet_id, "range": range}
            args |= {key: value for key, value in (("background", background), ("number_format", number_format)) if value}
            if bold != "keep":
                args["bold"] = bold
            return write_fn(ctx, name, args, planned("sheets_format_cells", args), personal=personal, account=account)

    make(False)
    make(True)


def register_sheets_set_note(server: MCPServer, fetch: FetchFn, write_fn: WriteFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"
        name = _tool_name("sheets_set_note", personal)

        @server.tool(name=name,
                     description=f"Đặt hoặc xóa ghi chú (note) của một ô Google Sheets {where} (tool ghi; note tối "
                                 f"đa {MAX_NOTE_CHARS} ký tự, chuỗi rỗng = xóa). cell là ô A1 kèm tên sheet, ví dụ "
                                 "'Tuần 40'!C2. Kết quả có previous_note và undo.",
                     annotations=WRITE)
        def impl(
            spreadsheet_id: Annotated[str, Field(min_length=1, max_length=200, description="file_id của spreadsheet")],
            cell: Annotated[str, Field(min_length=2, max_length=200, description="Ô A1 kèm tên sheet, ví dụ Sheet1!B3")],
            note: Annotated[str, Field(max_length=MAX_NOTE_CHARS, description="Nội dung ghi chú; rỗng = xóa")],
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            args = {"spreadsheet_id": spreadsheet_id, "cell": cell, "note": note}
            return write_fn(ctx, name, args, planned("sheets_set_note", args), personal=personal, account=account)

    make(False)
    make(True)


def register_sheets_preview_write(server: MCPServer, fetch: FetchFn, scope: ScopeFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"

        @server.tool(name=_tool_name("sheets_preview_write", personal),
                     description=f"Xem trước (dry-run, không ghi) một lời gọi tool ghi Google Sheets {where}: trả "
                                 "diff theo ô (trước → sau), cảnh báo và lý do bị chặn (ví dụ formula_protected). "
                                 f"tool là tên tool ghi ({', '.join(sorted(PREVIEW_ARGS))}); args là chuỗi JSON "
                                 "object đối số của tool đó. cAI gọi lúc tạo đề xuất để hiện trên thẻ duyệt.",
                     annotations=READ_ONLY)
        def impl(
            tool: Annotated[str, Field(min_length=1, max_length=64, description="Tên tool ghi cần xem trước")],
            args: Annotated[str, Field(min_length=2, max_length=MAX_VALUES_CHARS + 2000,
                                       description="Chuỗi JSON object: đối số của tool ghi")],
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            try:
                parsed = preview_args(tool, args)
                # Tài khoản của lời gọi ghi cần xem trước (đối số `account` của tool ghi), không phải của tool xem trước.
                source = fetch(ctx, personal=personal, account=str(parsed.get("account") or account))
                scope(ctx, source).check(check_file_id(parsed["spreadsheet_id"]))
                return _ok(PLANNERS[tool](source, parsed).preview())
            except BackendError as error:
                return _failed(error)

    make(False)
    make(True)


def register_drive_create_file(server: MCPServer, fetch: FetchFn, write_fn: WriteFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"
        tool_name = _tool_name("drive_create_file", personal)

        @server.tool(name=tool_name,
                     description=f"Tạo file mới trên Google Drive {where} (tool ghi): kind document = Google Docs từ "
                                 "content là text; spreadsheet = Google Sheets từ content là chuỗi JSON mảng hai "
                                 "chiều; text = file text. folder_id rỗng = My Drive; thư mục phải được kết nối "
                                 "Google truy cập và có quyền Editor.",
                     annotations=WRITE)
        def impl(
            name: Annotated[str, Field(min_length=1, max_length=MAX_NAME_CHARS, description="Tên file mới")],
            folder_id: Annotated[str, Field(max_length=200, description="file_id của thư mục đích; chuỗi rỗng = My Drive")],
            content: Annotated[str, Field(max_length=MAX_CREATE_CHARS, description="Nội dung file")],
            kind: Annotated[Literal["document", "spreadsheet", "text"], Field(description="Loại file cần tạo")],
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            def action(source: Any, folders: FolderScope) -> dict[str, Any]:
                if not name.strip() or any(ord(char) < 32 for char in name):
                    raise BackendError("invalid_argument", "tên file không hợp lệ")
                folder = check_file_id(folder_id) if folder_id.strip() else None
                folders.check_target_folder(folder)
                mime_type, upload_mime = CREATE_KINDS[kind]
                if kind == "spreadsheet":
                    body = _csv(parse_grid(content, max_rows=MAX_WRITE_CELLS, max_cells=MAX_WRITE_CELLS, name="content"))
                else:
                    body = content.encode("utf-8")
                created = source.create_file(name.strip(), mime_type, upload_mime, body, folder)
                return created | {"kind": kind, "folder_id": folder}

            return write_fn(ctx, tool_name, {"name": name, "folder_id": folder_id, "content": content, "kind": kind},
                            action, personal=personal, account=account)

    make(False)
    make(True)


def _event_when(value: str, name: str) -> dict[str, str]:
    value = value.strip()
    if not value or len(value) > MAX_EVENT_TIME_CHARS:
        raise BackendError("invalid_argument", f"{name} phải là RFC3339 dateTime (2026-10-05T09:00:00+07:00) hoặc "
                                               "ngày cả ngày (YYYY-MM-DD)")
    if len(value) == 10 and "T" not in value and value.count("-") == 2:
        return {"date": value}
    return {"dateTime": value}


def _event_body(*, summary: str = "", description: str = "", location: str = "", start: str = "", end: str = "",
                attendees_text: str = "", timezone: str = "") -> dict[str, Any]:
    """Body sự kiện cho Calendar API từ các tham số phẳng của tool; trường rỗng = bỏ qua."""
    body: dict[str, Any] = {}
    if summary.strip():
        body["summary"] = summary.strip()
    if description.strip():
        body["description"] = description
    if location.strip():
        body["location"] = location
    if start.strip() or end.strip():
        start_obj, end_obj = _event_when(start, "start"), _event_when(end, "end")
        if timezone.strip():
            start_obj["timeZone"] = timezone.strip()
            end_obj["timeZone"] = timezone.strip()
        body["start"], body["end"] = start_obj, end_obj
    if attendees_text.strip():
        body["attendees"] = parse_attendees(attendees_text)
    return body


def parse_attendees(text: str) -> list[dict[str, Any]]:
    """Chuỗi JSON mảng email → attendees của Calendar API; sai dạng hoặc vượt trần → `invalid_argument`."""
    try:
        parsed = json.loads(text)
    except ValueError:
        raise BackendError("invalid_argument", 'attendees phải là chuỗi JSON mảng email, ví dụ ["an@example.test"]') from None
    if not isinstance(parsed, list) or len(parsed) > MAX_ATTENDEES:
        raise BackendError("invalid_argument", f"attendees phải là mảng tối đa {MAX_ATTENDEES} email")
    for value in parsed:
        if not isinstance(value, str) or "@" not in value or not value.strip() or len(value) > MAX_ATTENDEE_CHARS:
            raise BackendError("invalid_argument", f"mỗi attendee phải là email (chuỗi có @) tối đa "
                                                   f"{MAX_ATTENDEE_CHARS} ký tự")
    return [{"email": value.strip()} for value in parsed]


def _meet_request() -> dict[str, Any]:
    """`conferenceData` xin Google tạo link Meet (Spec 057); `requestId` mới mỗi lời gọi (lời gọi trùng đã được sổ
    idempotency chặn trước)."""
    return {"createRequest": {"requestId": secrets.token_hex(12), "conferenceSolutionKey": {"type": "hangoutsMeet"}}}


def _require_organizer(event: dict[str, Any]) -> None:
    """Spec 057 Q13: họ cá nhân chỉ dời/hủy sự kiện do chính tài khoản của requester tổ chức."""
    if not event.get("organizer_self"):
        raise BackendError("not_organizer", "chỉ dời/hủy được sự kiện do chính bạn tổ chức; sự kiện này do người "
                                            "khác tổ chức (bạn là người được mời)")


def register_calendar_create_event(server: MCPServer, fetch: FetchFn, write_fn: WriteFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"
        name = _tool_name("calendar_create_event", personal)

        @server.tool(name=name,
                     description=f"Tạo sự kiện trên một Google Calendar {where} (tool ghi). start/end là RFC3339 "
                                 "dateTime hoặc ngày YYYY-MM-DD (sự kiện cả ngày); attendees là chuỗi JSON mảng "
                                 "email; calendar_id rỗng = lịch chính (primary).",
                     annotations=INVITE)
        def impl(
            summary: Annotated[str, Field(min_length=1, max_length=MAX_EVENT_SUMMARY_CHARS, description="Tiêu đề sự kiện")],
            start: Annotated[str, Field(min_length=1, max_length=MAX_EVENT_TIME_CHARS, description="Bắt đầu: RFC3339 "
                                                                                                "dateTime hoặc YYYY-MM-DD")],
            end: Annotated[str, Field(min_length=1, max_length=MAX_EVENT_TIME_CHARS, description="Kết thúc: RFC3339 "
                                                                                              "dateTime hoặc YYYY-MM-DD")],
            calendar_id: Annotated[str, Field(max_length=200, description="calendar_id; chuỗi rỗng = lịch chính")],
            description: Annotated[str, Field(max_length=MAX_EVENT_TEXT_CHARS, description="Mô tả; chuỗi rỗng = không có")],
            location: Annotated[str, Field(max_length=MAX_EVENT_TEXT_CHARS, description="Địa điểm; chuỗi rỗng = không có")],
            attendees: Annotated[str, Field(max_length=MAX_EVENT_TEXT_CHARS,
                                            description='Chuỗi JSON mảng email, vd ["an@example.test"]; chuỗi rỗng = '
                                                        "không mời ai")],
            timezone: Annotated[str, Field(max_length=64, description="IANA timezone (vd Asia/Ho_Chi_Minh); chuỗi "
                                                                     "rỗng = theo mặc định của calendar")],
            ctx: Context,
            add_meet_link: Annotated[bool, Field(description="Tùy chọn: true (mặc định) = Google tạo link Google Meet "
                                                             "cho sự kiện; false = không có Meet")] = True,
            account: AccountArg = "",
        ) -> CallToolResult:
            def action(source: Any, folders: FolderScope) -> dict[str, Any]:
                cal = check_calendar_id(calendar_id)
                body = _event_body(summary=summary, description=description, location=location, start=start, end=end,
                                   attendees_text=attendees, timezone=timezone)
                if add_meet_link:
                    body["conferenceData"] = _meet_request()
                created = source.calendar_insert(cal, body, send_updates=SEND_UPDATES)
                return {"calendar_id": cal, **created, "source_id": f"gcal:{cal}@{created['event_id']}"}

            args = {"summary": summary, "start": start, "end": end, "calendar_id": calendar_id,
                    "description": description, "location": location, "attendees": attendees, "timezone": timezone}
            if not add_meet_link:
                args["add_meet_link"] = False
            return write_fn(ctx, name, args, action, personal=personal, account=account)

    make(False)
    make(True)


def register_calendar_update_event(server: MCPServer, fetch: FetchFn, write_fn: WriteFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"
        name = _tool_name("calendar_update_event", personal)

        @server.tool(name=name,
                     description=f"Sửa sự kiện trên một Google Calendar {where} (tool ghi, mất dữ liệu cũ). Chỉ các "
                                 "trường truyền khác rỗng được sửa; kết quả kèm previous_values (sự kiện trước khi "
                                 "sửa) để khôi phục.",
                     annotations=INVITE_OVERWRITE)
        def impl(
            event_id: Annotated[str, Field(min_length=1, max_length=MAX_EVENT_ID_CHARS, description="event_id lấy từ "
                                                                                                   "calendar_list_events")],
            calendar_id: Annotated[str, Field(max_length=200, description="calendar_id; chuỗi rỗng = lịch chính")],
            summary: Annotated[str, Field(max_length=MAX_EVENT_SUMMARY_CHARS, description="Tiêu đề mới; chuỗi rỗng = giữ nguyên")],
            start: Annotated[str, Field(max_length=MAX_EVENT_TIME_CHARS, description="Bắt đầu mới; chuỗi rỗng = giữ nguyên")],
            end: Annotated[str, Field(max_length=MAX_EVENT_TIME_CHARS, description="Kết thúc mới; chuỗi rỗng = giữ nguyên")],
            description: Annotated[str, Field(max_length=MAX_EVENT_TEXT_CHARS, description="Mô tả mới; chuỗi rỗng = giữ nguyên")],
            location: Annotated[str, Field(max_length=MAX_EVENT_TEXT_CHARS, description="Địa điểm mới; chuỗi rỗng = giữ nguyên")],
            attendees: Annotated[str, Field(max_length=MAX_EVENT_TEXT_CHARS,
                                            description="Chuỗi JSON mảng email mới; chuỗi rỗng = giữ nguyên")],
            timezone: Annotated[str, Field(max_length=64, description="IANA timezone; chuỗi rỗng = giữ nguyên")],
            ctx: Context,
            add_meet_link: Annotated[bool, Field(description="Tùy chọn: true (mặc định) = thêm link Google Meet khi "
                                                             "sự kiện chưa có; false = không thêm")] = True,
            account: AccountArg = "",
        ) -> CallToolResult:
            def action(source: Any, folders: FolderScope) -> dict[str, Any]:
                cal = check_calendar_id(calendar_id)
                eid = check_event_id(event_id)
                fields = _event_body(summary=summary, description=description, location=location, start=start,
                                     end=end, attendees_text=attendees, timezone=timezone)
                if not fields:
                    raise BackendError("invalid_argument", "cần ít nhất một trường cần sửa (summary, description, "
                                                           "location, start, end, attendees)")
                previous = source.calendar_get(cal, eid)
                if personal:
                    _require_organizer(previous)
                if add_meet_link and not previous.get("meet_link"):
                    fields["conferenceData"] = _meet_request()
                updated = source.calendar_patch(cal, eid, fields, send_updates=SEND_UPDATES)
                return {"calendar_id": cal, **updated, "source_id": f"gcal:{cal}@{eid}", "previous_values": previous,
                        "restore_hint": "gọi calendar_update_event với các trường lấy từ previous_values để khôi phục"}

            args = {"event_id": event_id, "calendar_id": calendar_id, "summary": summary, "start": start, "end": end,
                    "description": description, "location": location, "attendees": attendees, "timezone": timezone}
            if not add_meet_link:
                args["add_meet_link"] = False
            return write_fn(ctx, name, args, action, personal=personal, account=account)

    make(False)
    make(True)


def register_calendar_delete_event(server: MCPServer, fetch: FetchFn, write_fn: WriteFn) -> None:
    def make(personal: bool) -> None:
        where = "cá nhân của người dùng" if personal else "của org"
        name = _tool_name("calendar_delete_event", personal)

        @server.tool(name=name,
                     description=f"Xóa sự kiện trên một Google Calendar {where} (tool ghi, không hoàn tác bằng tool — "
                                 "kết quả kèm previous_values để tạo lại sự kiện nếu cần).",
                     annotations=INVITE_OVERWRITE)
        def impl(
            event_id: Annotated[str, Field(min_length=1, max_length=MAX_EVENT_ID_CHARS, description="event_id lấy từ "
                                                                                                   "calendar_list_events")],
            calendar_id: Annotated[str, Field(max_length=200, description="calendar_id; chuỗi rỗng = lịch chính")],
            ctx: Context,
            account: AccountArg = "",
        ) -> CallToolResult:
            def action(source: Any, folders: FolderScope) -> dict[str, Any]:
                cal = check_calendar_id(calendar_id)
                eid = check_event_id(event_id)
                previous = source.calendar_get(cal, eid)
                if personal:
                    _require_organizer(previous)
                source.calendar_delete(cal, eid, send_updates=SEND_UPDATES)
                return {"calendar_id": cal, "event_id": eid, "deleted": True, "previous_values": previous,
                        "restore_hint": "gọi calendar_create_event với summary/start/end của previous_values "
                                        "(kèm description, attendees nếu có) để tạo lại sự kiện"}

            return write_fn(ctx, name, {"event_id": event_id, "calendar_id": calendar_id}, action,
                            personal=personal, account=account)

    make(False)
    make(True)
def _sheet_and_cells(source: Any, file_id: str, a1_text: str) -> tuple[str, str]:
    """`'Tuần 40'!A1:C3` / `Tuần 40` / `A1:C3` → (tên sheet có thật, phần ô); không tên sheet → sheet đầu."""
    titles = source.sheet_titles(file_id)
    if not titles:
        raise BackendError("invalid_argument", "spreadsheet không có sheet nào")
    title, bang, cells = a1_text.rpartition("!")
    if bang:
        title = title.strip()
        if len(title) >= 2 and title[0] == title[-1] == "'":
            title = title[1:-1].replace("''", "'")
    elif a1_text.strip() in titles:
        title, cells = a1_text.strip(), ""
    else:
        title, cells = titles[0], a1_text.strip()
    if title not in titles:
        raise BackendError("invalid_argument", f"không có sheet '{title}'")
    return title, cells.strip()


def _sheets_markdown(source: Any, meta: dict[str, Any]) -> str:
    """Spreadsheet → Markdown cho corpus: mỗi sheet một heading + bảng (giá trị hiển thị; hàng ẩn ghi chú)."""
    parts = [f"# {meta['name']}"]
    for view in source.sheet_properties(meta["file_id"])[:MAX_SHEETS_PER_FILE]:
        cols = column_letters(min(view["column_count"], MAX_OUTLINE_COLUMNS) - 1)
        grid = source.grid(meta["file_id"], view["title"], f"A1:{cols}{min(view['row_count'], MAX_EXPORT_ROWS)}")
        parts.append(f"\n## {view['title']}\n")
        rows = [[cell.text.replace("|", "\\|").replace("\n", " ") for cell in line] for line in grid.cells]
        width = max((len(row) for row in rows), default=0)
        if not width:
            parts.append("(sheet trống)")
            continue
        for index, row in enumerate(rows):
            hidden = " (hàng ẩn)" if grid.start_row + index in grid.hidden_rows else ""
            parts.append("| " + " | ".join(row + [""] * (width - len(row))) + f" |{hidden}")
            if index == 0:
                parts.append("|" + " --- |" * width)
    return "\n".join(parts) + "\n"


# --- Endpoint quản trị + callback OAuth ---


def _admin_error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


async def _json_body(request: Request) -> Any:
    raw = await request.body()
    if len(raw) > MAX_ADMIN_BODY_BYTES:
        return _admin_error(413, "body_too_large", "body quá lớn")
    try:
        return json.loads(raw or b"{}")
    except ValueError:
        return _admin_error(400, "invalid_body", "body không phải JSON")


def _org_of(request: Request) -> str | None:
    value = request.headers.get(ORG_HEADER)
    return value if value is not None and ORG_ID_RE.match(value) else None


# Lỗi của token subject = chưa kết nối / cần kết nối lại (Spec 032, mã của kit Spec 130 §7): khối bận chưa biết,
# không phải lỗi server.
NOT_CONNECTED_CODES = frozenset({errors.NOT_CONNECTED, errors.REAUTH_REQUIRED, errors.INSUFFICIENT_SCOPE})


def _freebusy_route(server: MCPServer, workspace: Workspace) -> None:
    @server.custom_route("/admin/calendar/freebusy", methods=["POST"], include_in_schema=False)
    async def freebusy(request: Request) -> Response:
        """Spec 057 §3: khối bận của lịch `primary` từng subject, bằng tài khoản mặc định của **chính** subject (không
        phải tool của model). Chỉ trả start/end; subject chưa kết nối → `not_connected`, lỗi khác → `error`."""
        org = _org_of(request)
        if org is None:
            return _admin_error(400, "invalid_org", f"thiếu hoặc sai header {ORG_HEADER}")
        body = await _json_body(request)
        if isinstance(body, Response):
            return body
        parsed = _freebusy_body(body)
        if isinstance(parsed, str):
            return _admin_error(400, "invalid_body", parsed)
        subjects, time_min, time_max, timezone = parsed

        def collect() -> list[dict[str, Any]]:
            results = []
            for subject in subjects:
                try:
                    busy = workspace.backend_for(org, subject).freebusy(time_min, time_max, timezone)
                except BackendError as error:
                    status = "not_connected" if error.code in NOT_CONNECTED_CODES else "error"
                    results.append({"subject": subject, "status": status})
                    continue
                results.append({"subject": subject, "status": "ok", "busy": busy})
            return results

        return JSONResponse({"mode": workspace.mode, "subjects": await anyio.to_thread.run_sync(collect)})


def _service_account_routes(server: MCPServer, workspace: Workspace) -> None:
    """Giao thức quản trị của chế độ service account: trạng thái (luôn kết nối), không có luồng OAuth."""

    @server.custom_route("/admin/oauth/status", methods=["GET"], include_in_schema=False)
    async def status(request: Request) -> Response:
        org = _org_of(request)
        if org is None:
            return _admin_error(400, "invalid_org", f"thiếu hoặc sai header {ORG_HEADER}")
        return JSONResponse({"mode": workspace.mode, **workspace.status(org)})

    @server.custom_route("/admin/oauth/subjects", methods=["GET"], include_in_schema=False)
    async def subjects(request: Request) -> Response:
        return _admin_error(409, "oauth_not_enabled", "server chạy chế độ service account, không có luồng OAuth")

    for path in ("/admin/oauth/start", "/admin/oauth/disconnect", "/admin/calendar/freebusy"):
        @server.custom_route(path, methods=["POST"], include_in_schema=False)
        async def no_oauth(request: Request) -> Response:
            return _admin_error(409, "oauth_not_enabled", "server chạy chế độ service account, không có luồng OAuth")

    @server.custom_route("/healthz", methods=["GET"], include_in_schema=False)
    async def healthz(request: Request) -> Response:
        return JSONResponse({"status": "ok"})


def _freebusy_body(body: Any) -> tuple[list[str], str, str, str | None] | str:
    """Body `/admin/calendar/freebusy` hợp lệ → (subjects, time_min, time_max, timezone); sai → thông điệp lỗi."""
    if not isinstance(body, dict):
        return "body phải là JSON object"
    subjects = body.get("subjects")
    if (not isinstance(subjects, list) or not subjects or len(subjects) > MAX_FREEBUSY_SUBJECTS
            or not all(isinstance(item, str) and SUBJECT_ID_RE.match(item) for item in subjects)):
        return f"subjects phải là 1–{MAX_FREEBUSY_SUBJECTS} subject hợp lệ"
    timezone = body.get("timezone") or None
    if timezone is not None:
        try:
            ZoneInfo(str(timezone))
        except (ZoneInfoNotFoundError, ValueError):
            return "timezone không phải IANA timezone hợp lệ"
    bounds = []
    for key in ("time_min", "time_max"):
        value = body.get(key)
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError:
            return f"{key} phải là RFC3339 có múi giờ"
        if parsed.tzinfo is None:
            return f"{key} phải là RFC3339 có múi giờ"
        bounds.append(parsed)
    if not bounds[0] < bounds[1] or bounds[1] - bounds[0] > timedelta(days=MAX_FREEBUSY_DAYS):
        return f"time_min phải trước time_max, khoảng tối đa {MAX_FREEBUSY_DAYS} ngày"
    return list(dict.fromkeys(subjects)), str(body["time_min"]), str(body["time_max"]), timezone


def build_app(workspace: Workspace, token: str, *, return_url: str = DEFAULT_RETURN_URL,
              ledger: WriteLedger | None = None) -> Any:
    """ASGI app: connector kit (oauth, fake) hoặc server service account (Spec 016); stateless + JSON response."""
    if isinstance(workspace, KitWorkspace):
        return build_connector(workspace, token, return_url=return_url, ledger=ledger).asgi()
    app = build_server(workspace, return_url=return_url, ledger=ledger).streamable_http_app(
        streamable_http_path=MCP_PATH, stateless_http=True, json_response=True, host="127.0.0.1")
    return BearerGuard(app, token, public_paths=frozenset({"/healthz"}))


# --- Cấu hình từ env ---


def resolve_mode(*, auth: str | None = None, fake: bool = False, key_file: str | None = None) -> str:
    """`--auth`/`CAI_GOOGLE_MCP_AUTH` nếu có; `--fake`/`CAI_GOOGLE_MCP_FAKE=1` → fake; chỉ có key file → service
    account (hành vi Spec 016); còn lại → oauth."""
    explicit = (auth or os.environ.get(AUTH_ENV, "")).strip().lower()
    if explicit:
        if explicit not in MODES:
            raise SystemExit(f"{AUTH_ENV} phải là một trong {', '.join(MODES)}")
        return explicit
    if fake or os.environ.get(FAKE_ENV, "").strip().lower() in {"1", "true"}:
        return "fake"
    if key_file or os.environ.get(KEY_FILE_ENV, "").strip():
        return "service_account"
    return "oauth"


def _required(name: str) -> str:
    return required_env(name, "Xem docs/guides/google-drive-mcp-setup.md")


def _repo_path(raw: str, default: Path) -> Path:
    path = Path(raw) if raw else default
    return path if path.is_absolute() else REPO_ROOT / path


def workspace_from_env(mode: str, *, port: int = DEFAULT_PORT, key_file: str | None = None) -> Workspace:
    picker = keys_from_env() if mode == "oauth" else None
    # ADR 025: có Google Picker thì mặc định `picked` (chỉ `drive.file`); chưa có thì `full` như phần 1. Spec 175 §7: kết
    # nối cá nhân xin `full` trừ khi biến ép `picked`.
    profile = scope_profile(picker=picker is not None)
    personal_profile = personal_scope_profile()
    if mode == "fake":
        return FakeWorkspace(f"http://127.0.0.1:{port}", profile=profile, personal_profile=personal_profile)
    if mode == "service_account":
        path = key_file or _required(KEY_FILE_ENV)
        try:
            token = ServiceAccountToken.from_file(Path(path))
        except BackendError as error:
            raise SystemExit(f"{KEY_FILE_ENV}: {error.message}") from None
        print(f"[mcp-google] service account: {token.client_email}", file=sys.stderr)
        return ServiceAccountWorkspace(GoogleApiBackend(token), token.client_email)
    client = provider_client()
    product, personal = scope_products(profile, personal_profile)
    provider = GoogleOAuthProvider(oauth_config(_required(CLIENT_ID_ENV), _required(CLIENT_SECRET_ENV),
                                                os.environ.get(REDIRECT_URI_ENV, "").strip() or DEFAULT_REDIRECT_URI),
                                   client, product, personal_product=personal)
    vault = vault_from_env(PRODUCT_ID, file_env=ACCOUNTS_FILE_ENV, key_env=STORE_KEY_ENV,
                           default_file=DEFAULT_ACCOUNTS_FILE, repo_root=REPO_ROOT)
    manager = AccountManager(product, provider, vault, sealer_from_env(), personal_product=personal)
    legacy = _repo_path(os.environ.get(STORE_FILE_ENV, "").strip(), DEFAULT_STORE_FILE)
    if legacy.is_file():
        import_legacy_store(legacy, _required(STORE_KEY_ENV), manager)
    return KitWorkspace(manager, client, profile=profile, picker=picker, personal_profile=personal_profile)


def backend_from_env(*, fake: bool = False, key_file: str | None = None) -> Any:
    """Tương thích Spec 016: backend fake hoặc service account (không dùng cho chế độ oauth)."""
    mode = resolve_mode(fake=fake, key_file=key_file)
    if mode == "fake":
        return FakeBackend()
    if mode != "service_account":
        raise SystemExit(f"Thiếu {KEY_FILE_ENV} (đường dẫn file key service account); hoặc chạy --fake. "
                         "Xem docs/guides/google-drive-mcp-setup.md")
    return workspace_from_env("service_account", key_file=key_file).backend_for(None)


class GoogleServer:
    """Chạy server trong thread (test); `url` là endpoint MCP. Mặc định chế độ fake.

    `token` mặc định lấy `CAI_GOOGLE_MCP_SHARED_TOKEN` của môi trường (test đặt một giá trị tổng hợp).
    """

    def __init__(self, workspace: Workspace | None = None, port: int = 0, *, token: str | None = None,
                 return_url: str = DEFAULT_RETURN_URL, ledger: WriteLedger | None = None) -> None:
        self.workspace = workspace or FakeWorkspace()
        self.token = token or os.environ.get(SHARED_TOKEN_ENV, "").strip()
        if not self.token:
            raise RuntimeError(f"cần token chia sẻ ({SHARED_TOKEN_ENV})")
        # Chế độ fake trong test: sổ chống trùng riêng mỗi server (không đọc DSN của môi trường).
        app = build_app(self.workspace, self.token, return_url=return_url, ledger=ledger or MemoryLedger())
        self._config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="on")
        self._server = uvicorn.Server(self._config)
        self._thread: threading.Thread | None = None

    @property
    def manager(self) -> AccountManager | None:
        return self.workspace.manager if isinstance(self.workspace, KitWorkspace) else None

    @property
    def port(self) -> int:
        return self._server.servers[0].sockets[0].getsockname()[1]

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def url(self) -> str:
        return f"{self.origin}{MCP_PATH}"

    def start(self, timeout: float = 15.0) -> "GoogleServer":
        self._thread = threading.Thread(target=self._server.run, name="mcp-google", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if time.monotonic() > deadline or not self._thread.is_alive():
                raise RuntimeError("MCP server Google không khởi động được")
            time.sleep(0.02)
        if isinstance(self.workspace, FakeWorkspace):
            self.workspace.set_origin(self.origin)
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)


def start_in_thread(workspace: Workspace | None = None, port: int = 0, **kwargs: Any) -> GoogleServer:
    return GoogleServer(workspace, port, **kwargs).start()


def main() -> None:
    parser = argparse.ArgumentParser(description="MCP server Google Drive/Sheets/Calendar cho cAI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--auth", choices=MODES, help=f"chế độ xác thực với Google (mặc định {AUTH_ENV} hoặc oauth)")
    parser.add_argument("--fake", action="store_true", help=f"= --auth fake (hoặc {FAKE_ENV}=1): dữ liệu tổng hợp, "
                                                            "OAuth giả, không gọi Google")
    parser.add_argument("--key-file", help=f"file key service account (mặc định {KEY_FILE_ENV})")
    parser.add_argument("--env-file", help=f"file env riêng của server (mặc định {ENV_FILE_ENV} hoặc "
                                           ".local/mcp_google/server.env nếu có)")
    args = parser.parse_args()
    check_bind_host(args.host)
    env_file = args.env_file or os.environ.get(ENV_FILE_ENV, "").strip()
    env_path = _repo_path(env_file, DEFAULT_ENV_FILE)
    if env_file and not env_path.is_file():
        raise SystemExit(f"không có file env {env_path}")
    if env_path.is_file():
        names = load_env_file(env_path)
        print(f"[mcp-google] đọc {len(names)} biến từ {env_path.name}", file=sys.stderr)
    token = _required(SHARED_TOKEN_ENV)
    mode = resolve_mode(auth=args.auth, fake=args.fake, key_file=args.key_file)
    check_runtime(fake=mode == "fake")
    workspace = workspace_from_env(mode, port=args.port, key_file=args.key_file)
    return_url = os.environ.get(RETURN_URL_ENV, "").strip() or DEFAULT_RETURN_URL
    if mode == "fake":
        print("[mcp-google] chế độ fake: dữ liệu tổng hợp + OAuth giả, không gọi Google", file=sys.stderr)
    else:
        profile = workspace.profile if isinstance(workspace, KitWorkspace) else scope_profile()
        picker = "có" if isinstance(workspace, KitWorkspace) and workspace.picker_keys else "chưa cấu hình"
        print(f"[mcp-google] chế độ {mode}; hồ sơ scope Drive {profile}; Google Picker {picker}; trang trả về sau khi "
              f"kết nối: {return_url}", file=sys.stderr)
    uvicorn.run(build_app(workspace, token, return_url=return_url), host=args.host, port=args.port,
                log_level="warning")


if __name__ == "__main__":
    main()
