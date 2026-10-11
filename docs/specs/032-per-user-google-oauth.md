# SPEC 032 — Google OAuth theo từng người dùng (OBO) và tool Google Calendar

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): tool_id `personal_calendar_*` → `calendar_*` (tên ở server giữ `personal_calendar_*`).

- Trạng thái: **Proposed** — chờ Project Lead review. Thiết kế đã thống nhất với người thực hiện trong trao đổi 30/09/2026 (grilling Q1–Q8); **chưa phải quyết định đã duyệt**.
- Nhánh: `f032/per-user-google-oauth`
- Quyết định nền bị ảnh hưởng: **đảo một phần [ADR 011](../decisions/011-tool-platform-and-connector-framework.md) D3** — "credential một bộ env mỗi deployment, OBO hoãn tới khi có SSO" — và **mở mục "OAuth theo từng người dùng"** mà [Spec 016](016-google-workspace-mcp-and-connector-directory.md) ghi ngoài phạm vi. Việc đảo quyết định cần Project Lead phê duyệt; đến khi được duyệt, mọi nội dung trong spec này là đề xuất.
- Liên quan: [Spec 018](018-google-connector-org-oauth.md) (org OAuth — giữ nguyên), [Spec 022](022-mcp-write-tools-and-connector-limits.md) (tool ghi qua effect), [Spec 023](023-google-workspace-write-tools.md) (tool ghi Google), [Spec 027](027-telegram-gateway.md) (owner rule S2), [policy framework](../decisions/policy-framework-decisions.md) (quyền tool = `agent.execute`)

## Mục tiêu

Kịch bản gốc: một org có **Google Calendar của org** (dùng chung, user có quyền mới sửa được) và **Google Calendar cá nhân** của từng user. Một user có thể yêu cầu agent tác động vào cả hai. Cần trả lời:

1. Với nhiều user, agent biết ghi vào lịch Google của ai? → **agent không cần biết**: token được resolve phía platform theo requester của run, model không truyền và không thấy user_id/token.
2. User không có quyền edit org GC bị chặn ở layer nào? → **tách agent trong Template**: agent org bind tool org, agent cá nhân bind tool `personal_*`; member thường chỉ có `agent.execute` trên agent cá nhân. Gate `tool.execute` vẫn fail closed nếu model cố gọi tool không bind.

Và mở rộng theo yêu cầu: per-user credential áp cho **toàn bộ tool Google** (Drive, Sheets, Calendar), không chỉ Calendar; user tự kết nối account Google của mình trong **tab Connector**.

## Ngoài phạm vi

- Sửa ADR 011 / AGENTS.md / `policy-framework-decisions.md` (chỉ làm sau khi Lead duyệt spec này).
- Sửa Template mẫu `_sample` / `_sample_b` (mẫu config hai agent chỉ là hướng dẫn trong spec này).
- SSO thật (T05); dev identity vẫn là `X-Dev-User`. OBO cho connector khác ngoài Google.
- Domain-wide delegation, Google Picker, đọc PDF/ảnh/Office nhị phân.
- Bật ở `production` (mục danh mục mới chỉ ở `local`/`test`/`demo` như Spec 016 Q9f).

## Quyết định (trao đổi 30/09/2026)

| # | Quyết định |
| --- | --- |
| Q1 | Quy trình: spec này viết trước, code theo trên task branch; spec Proposed chờ Lead review; code không tự merge. |
| Q2 | **2 mục connector — 1 server process.** Danh mục có `google-workspace` (`org_oauth: true`, giữ nguyên Spec 018) và `google-personal` (`user_oauth: true` — flag mới). Tool gia đình cá nhân có **prefix `personal_`** (bắt buộc: `tool_id` phải unique trong Template khi bật cả hai connector). cAI gửi thêm header **`X-Cai-Subject-Id`** = initiator của run; server trữ token theo key `(org, subject)`. Thiếu account cá nhân → lỗi có cấu trúc `user_account_not_connected`, **không fallback** sang org token. |
| Q3 | **Tách agent trong Template** để phân quyền org vs cá nhân (agent org ↔ tool org, agent cá nhân ↔ `personal_*`). Quyền dùng tool không đổi: `agent.execute` trên agent của run (Spec 016 Q9e). Template mẫu không sửa. |
| Q4 | **Tool Calendar đủ CRUD, cả hai họ** (5 tool × 2 = 10 tool mới): `calendar_list_calendars`, `calendar_list_events` (R); `calendar_create_event` (W, qua effect); `calendar_update_event` (X, trả `previous_values`); `calendar_delete_event` (X). Drive/Sheets cũng mirror họ `personal_*` đủ 7 tool hiện có → server có 24 tool. |
| Q5 | **Scope:** `calendar.readonly` vào nhóm **bắt buộc** (link account phải cấp; từ chối → linking fail như Drive hiện nay); `calendar.events` vào nhóm **tùy chọn** (chỉ người muốn ghi mới cấp). Org account phải "Kết nối lại" một lần để nhận scope mới. |
| Q6 | **UI:** mở trang `/connectors` cho **mọi member** — phần "Tài khoản Google của bạn" (self-service) + phần quản trị hiện tại chỉ hiện khi có `connector.manage`. |
| Q7 | **Authorization route mới tái dùng `identity.link` / `identity.read`** trên principal của chính caller (owner rule S2, pattern Telegram Spec 027). Không thêm action mới. |
| Q8 | **Vòng đời:** bật `google-personal` không yêu cầu ai đã link account (admin không thể link hộ user); **tắt connector = thu hồi + xóa token của mọi user đã link** (audit `connector.account_unlinked` từng user; hộp thoại xác nhận nói rõ ảnh hưởng N user). |

## Thiết kế

### 1. MCP Google server (`tools/mcp_google/`)

**Account key và token store (`oauth.py`).** Key mở rộng thành `org:<org>` hoặc `user:<org>/<subject>` (subject None = org account; bản ghi org hiện có đọc lại được). `OrgAccounts` đổi chữ ký các method nhận `(org_id, subject: str | None)`; `LoginSessions` pending tuple thêm subject; validate subject theo pattern mới `SUBJECT_ID_RE`. `TokenStore` protocol (get/put/delete theo key string) và hai implementation giữ nguyên interface.

**Subject header (`server.py`).** `SUBJECT_HEADER = "X-Cai-Subject-Id"`; `BearerGuard` validate format khi header có mặt (không bắt buộc). Helper `subject_of(ctx)`. Họ tool quyết định ngữ nghĩa:

- Họ **org** (`drive_read`, `sheets_read`, `calendar_*`…): bỏ qua subject, dùng org account như hiện nay.
- Họ **personal** (`personal_*`): **bắt buộc** subject; thiếu → lỗi có cấu trúc `subject_missing`. Không có subject nào được map ngược sang org token.

**`backend_for(org, subject, write)`.** Với subject: tra token `(org, subject)`; chưa link → `user_account_not_connected`; `write=True` kiểm scope của **chính subject** (`require_write` per subject). `WriteLedger` slot thành `(org, subject, key)` — hai user dùng cùng `effect_key` không xung đột.

**24 tool.** 12 tool hiện có giữ nguyên; thêm 12 bản `personal_` (7 Drive/Sheets + 5 Calendar) bọc handler dùng chung, tham số hóa account ref. Annotation đọc/ghi như họ org. Version server 1.3.0 → 1.4.0.

**Calendar (`google_backend.py`).** `GoogleApiBackend` thêm method Calendar API v3 (listCalendars, events.list, events.insert, events.patch, events.delete) qua cùng token source; cap kích thước kết quả như Drive/Sheets. `FakeBackend` thêm calendar in-memory CRUD, ghi log writes cho test. Scopes: `SCOPES` += `calendar.readonly`; `WRITE_SCOPES` += `calendar.events`; `OAUTH_SCOPES` cập nhật theo (service account không đổi).

**Fixtures.** `fixtures/calendar.json` — events mẫu. Fake mode per-subject: mỗi subject được seed lịch riêng (cách ly giữa user trong test); Drive/Sheets giữ dữ liệu dùng chung. `fake-consent` per subject.

**Admin protocol (bearer + org header, thêm subject).**

| Endpoint | Thay đổi |
| --- | --- |
| `GET /admin/oauth/status` | tham số `subject` tùy chọn → trạng thái của `(org, subject)` |
| `POST /admin/oauth/start` | body thêm `subject` tùy chọn; state binding (org, subject) |
| `POST /admin/oauth/disconnect` | body thêm `subject` tùy chọn |
| `GET /admin/oauth/subjects` | **mới**: danh sách subject đã link của org (phục vụ tắt connector) |

Callback không đổi (state đã mang subject).

### 2. cAI backend

**Danh mục (`mcp_directory.py`).** `DirectoryEntry.user_oauth: bool = False`; validator: `user_oauth: true` cần `auth_ref` và không được đồng thời `org_oauth`.

**Binding (`template/connectors.py`).** `McpParams` thêm `account: Literal["org", "user"] = "org"`, ghi vào binding lúc enable theo flag của mục danh mục. Grant sinh từ binding không đổi (tool id cùng hình dạng `^[a-z][a-z0-9_]{0,62}$`); `personal_` không nằm trong reserved. Kiểm `DERIVATION_VERSION` bằng test đối chiếu grant.

**MCP client (`mcp_client.py`).** `resolve_server(..., subject_id=None)` → header `X-Cai-Subject-Id`. `mcp_account.py`: `account_status/start_link/unlink` thêm tham số subject; hàm mới `list_subjects`.

**Gateway (`mcp_gateway.py`).** `call_tool/call_write_tool/_invoke` thêm `subject_id: str | None`; khi `params.account == "user"` mà thiếu subject → fail closed `subject_missing` + audit deny. Caller cung cấp subject:

- Graph node `run_connector_tool` (`harness/coordination/graphs.py`): resolve initiator từ run (pattern `resolve_run_context` như `CurrentToolAccess.permits` ở `runner.py`) và truyền vào gateway.
- Effect path: `ToolEffectCall` (`persistence/effect.py`) thêm field subject = `run.initiator_id` (apply đã load run row).

Subject = `runs.initiator_id` của run (delegation giữ initiator qua `narrow_child_scope` → child run vẫn dùng account của người giao việc, không mở rộng quyền). **Model không có cách truyền user_id** — token không bao giờ vào context.

**Connector service (`task_services/connectors.py`).**

- Enable mục `user_oauth`: bỏ điều kiện account connected; validate **family**: tool `personal_*` chỉ bind được từ mục `user_oauth`, tool thường chỉ bind được từ mục `org_oauth`/thường (vi phạm → 422). Audit `connector.enabled` như cũ.
- Xem trước (`GET /connectors/{id}/tools`) chỉ liệt kê tool cùng family với mục (sửa 02/10/2026: trước đó liệt kê cả family kia là "bind được", lựa chọn mặc định của hộp thoại bật luôn bị 422). `manifest_digest` vẫn tính trên toàn bộ tool của server.
- `_account_view` mục `user_oauth`: `{linked_accounts: N}` từ `list_subjects` thay vì account đơn.
- Disable mục `user_oauth`: gọi disconnect cho **từng subject** (revoke + xóa), audit `connector.account_unlinked` từng user, receipt tổng hợp `account_unlinked` (true/false/null như org), rồi gỡ binding như hiện nay.

**Routes mới (`api/connectors.py`)** — mọi route qua `PlatformServices.authorize`, có dòng trong `backend/tests/route_authorization.py`:

| Route | Authorization | Hành vi |
| --- | --- | --- |
| `GET /api/v1/connectors/my` | `identity.read` trên principal của caller | mục `user_oauth` + trạng thái account của chính caller (hỏi server mỗi lần, không cache) |
| `POST /api/v1/connectors/{id}/my-account/link` | `identity.link` (EFFECT → payload digest) | `start_link` với subject = caller; trả `authorization_url`; FE chuyển trình duyệt |
| `DELETE /api/v1/connectors/{id}/my-account` | `identity.link` | disconnect `(org, caller)`; 404 nếu chưa link |

Cờ `demo_features_allowed()` áp dụng như các route connector hiện có (local/test/demo).

**Migration 0028.** `tool_call_audit.subject_id` nullable; `ToolCallAudit` ghi subject khi có — phục vụ audit "ai là chủ thể token của lần gọi này".

### 3. FE (`apps/web/`)

- `api/client.ts`: `listMyConnectors` (GET `/connectors/my`), `startMyAccountLink`, `deleteMyAccount`.
- `ConnectionsView.tsx`: hai phần — **"Tài khoản Google của bạn"** (luôn render cho member; card per connector `user_oauth`: trạng thái `connected as <email>` / chưa kết nối / cần kết nối lại / server không truy cập được; Kết nối → gọi `my-account/link` rồi `window.location.assign(authorization_url)`; Ngắt kết nối → dialog xác nhận) và **phần quản trị hiện tại** (ẩn khi probe `GET /connectors` 403 như cũ). Dùng chung handler return `?connector=&oauth=` — return nối với section cá nhân khi connector là `user_oauth`.
- `App.tsx`: nav `/connections` hiện cho mọi member (bỏ probe chặn nav; probe 403 chỉ ẩn phần quản trị trong trang).
- i18n vi/en: `connections.my.*`.

### 4. Mẫu phân quyền hai agent (hướng dẫn, không seed)

```yaml
# templates/<name>/ — chỉ khi use case cần; Template là dữ liệu
agents:
  - org_ops_agent:        tools: [drive_read, sheets_read, calendar_create_event, ...]
  - personal_assistant:   tools: [personal_calendar_list_events, personal_calendar_create_event, personal_drive_read]
roles:
  member:       { agent.execute: personal_assistant }
  org-operator: { agent.execute: [org_ops_agent, personal_assistant] }
```

User không có quyền org chỉ chạy được agent cá nhân → gate `tool.execute` chặn tool org ngay cả khi model "tưởng tượng" ra lệnh gọi.

## Phạm vi file/module

- `tools/mcp_google/` (`server.py`, `oauth.py`, `google_backend.py`, `fixtures/calendar.json` mới)
- `backend/integrations/` (`mcp_directory.py`, `mcp_client.py`, `mcp_account.py`, `mcp_gateway.py`)
- `backend/template/connectors.py`, `backend/template/validate.py` (nếu cần)
- `backend/harness/coordination/` (`graphs.py`, `runner.py`), `backend/persistence/` (`effect.py`, `audit.py`, migration 0028)
- `backend/task_services/connectors.py`, `backend/api/connectors.py`, `backend/api/schemas/connectors.py`
- `backend/tests/route_authorization.py` + test mới
- `apps/web/` (`ConnectionsView.tsx`, `client.ts`, `App.tsx`, i18n vi/en)
- `configs/environments/local/mcp-directory.yaml`, `.env.example`
- `docs/` (spec này, `implementation/platform-core.md` §mới, `guides/google-drive-mcp-setup.md`)

## Acceptance criteria

1. Server fake: 24 tool; họ `personal_*` không có subject → `subject_missing`; subject chưa link → `user_account_not_connected`; hai subject cách ly lịch và WriteLedger; tool org bỏ qua subject.
2. Admin bật `google-personal` **không cần** ai link; bật tool family sai → 422; user không có `connector.manage` → 403 như cũ.
3. Member thường: thấy trang `/connectors` với phần cá nhân; tự link được account Google (fake) của mình; không link thì tool personal của run trả `user_account_not_connected` có cấu trúc, run không chết; **không fallback** org token.
4. Link account dùng `identity.link` trên principal của chính mình; user A không link/unlink được cho user B (403); route-coverage có dòng mới.
5. Run gọi tool personal kèm subject = initiator (cả đường trực tiếp lẫn effect); audit `tool_call` ghi subject.
6. Tool Calendar: list/create/update/delete cả hai họ; W/X qua effect + duyệt payload; `calendar_update_event` trả `previous_values`; thiếu scope `calendar.events` → `insufficient_scope` nhưng đọc vẫn chạy.
7. Tắt `google-personal`: token của mọi user bị thu hồi + xóa, audit `connector.account_unlinked` từng user, binding gỡ ở version mới, run đang chạy xong bình thường.
8. Org account: hành vi Spec 018 không đổi (trừ phải Kết nối lại một lần để nhận `calendar.readonly`).
9. Toàn bộ unit, integration, web, E2E, route-coverage xanh.

## Verification

- Dự kiến: `npm run db:migrate`, `npm run test:api`, `npm run test:db`, `npm test`, `npm run build`, `npm run test:e2e`; test riêng server fake per-subject và calendar.
- Kết quả: ghi tại đây khi chạy.

## Kết quả review

Chưa có — chờ Project Lead.
