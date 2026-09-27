# SPEC 018 — Kết nối Google bằng OAuth của org (một click)

- Trạng thái: **Approved (thiết kế)** — 27/09/2026. Project Lead chốt Q1–Q6 trong trao đổi; văn bản chờ Project Lead review khi mở PR.
- Nhánh: `feat/google-org-oauth`
- Thực hiện: đã implement (chưa review; chưa thử Google thật); chi tiết và giới hạn ở platform core §18 (phần Spec 018).
- Quyết định nền: [Spec 016](016-google-workspace-mcp-and-connector-directory.md), [Spec 012](012-mcp-m1.md), [ADR 011](../decisions/011-tool-platform-and-connector-framework.md) (D14)

## Mục tiêu

- Admin org kết nối Google như Claude/Codex: trang Kết nối → **Kết nối** → màn đăng nhập Google → **Cho phép** → xong. Không phải tạo service account, tải key, đặt env.
- Cả org dùng **một** tài khoản Google (khuyến nghị tài khoản riêng cho agent). Quyền trong cAI giữ nguyên: `agent.execute` quyết định ai dùng tool (Spec 016).
- cAI không giữ credential Google.

## Ngoài phạm vi

- OAuth theo từng người dùng (mỗi người kết nối Drive của mình).
- Tool ghi; Google verification cho app External ở production.
- MCP auth (OAuth) phía MCP client của cAI.

## Quyết định (trao đổi 27/09/2026)

| # | Quyết định |
| --- | --- |
| Q1 | **MCP server Google giữ token.** Refresh token lưu phía server (file mã hóa, ngoài git). cAI chỉ hiển thị trạng thái và tài khoản đã kết nối. |
| Q2 | Giữ service account làm lựa chọn thứ hai; OAuth là mặc định trên trang Kết nối. |
| Q3 | Khuyến nghị tài khoản Google riêng cho agent; trang Kết nối hiển thị cảnh báo: agent thấy toàn bộ những gì tài khoản đó thấy, và mọi người dùng agent có tool đều thấy. |
| Q4 | App OAuth loại **External, chế độ Testing** (Project Lead không có Google Workspace): refresh token hết hạn sau 7 ngày, phải thêm test user. Hết hạn → báo cần kết nối lại, không làm chết run. |
| Q5 | Ngắt kết nối = gỡ binding (như Spec 016) + **revoke** token với Google + xóa token phía server. |
| Q6 | Làm bằng subagent trong worktree. |

## 1. Luồng kết nối

1. Admin (`connector.manage`) bấm **Kết nối** ở connector Google.
2. cAI backend (sau `PlatformServices.authorize`) gọi endpoint quản trị của MCP server Google để tạo phiên đăng nhập cho `org_id` → server trả authorization URL (có `state` dùng một lần, PKCE).
3. FE chuyển trình duyệt tới URL đó → Google hiển thị màn đồng ý → Google redirect về callback của **server** (`http://127.0.0.1:8766/oauth/callback` ở local).
4. Server đổi code lấy token, lưu refresh token theo `org_id`, lấy email tài khoản (scope `openid email`), rồi redirect trình duyệt về trang Kết nối của cAI với kết quả.
5. cAI hoàn tất như Spec 016: discover tool → xác nhận → Template version mới có binding, audit `connector.enabled` (kèm email tài khoản, không kèm token).

Scope: `openid`, `email`, `https://www.googleapis.com/auth/drive.readonly`, `https://www.googleapis.com/auth/spreadsheets.readonly`.

## 2. Xác thực giữa cAI và MCP server

- Server Google **bắt buộc** bearer token cho mọi request (cả MCP và endpoint quản trị): token chia sẻ đặt ở env của server và của cAI, danh mục khai `auth_ref: env:<TEN_BIEN>` (Spec 016 đã hỗ trợ). Đóng hạn chế "server không kiểm token" của Spec 016.
- cAI gửi `org_id` trong header ở mỗi lời gọi; server chọn token Google theo `org_id`. Org chưa kết nối → lỗi có cấu trúc `google_not_connected`.
- Endpoint callback OAuth không cần bearer (Google gọi qua trình duyệt) nhưng chỉ nhận `state` còn hiệu lực, dùng một lần, hết hạn ngắn.

## 3. Lưu token

- File mã hóa phía server (ví dụ `.local/mcp_google/tokens.enc`, gitignored), khóa mã hóa qua env của server. Không log token.
- Access token tự làm mới từ refresh token. Google trả `invalid_grant` (hết 7 ngày ở chế độ Testing, bị thu hồi) → xóa token của org, tool trả lỗi có cấu trúc `google_reauth_required`, trang Kết nối hiện "Cần kết nối lại".

## 4. Chế độ xác thực của server

- `oauth` (mặc định): như trên. Cần OAuth client (Web application) — client ID/secret ở env của server.
- `service_account`: như Spec 016.
- `fake`: cho test/E2E, có luồng OAuth giả (không gọi Google), để E2E đi đủ: bấm Kết nối → "đồng ý" giả → quay về → trạng thái đã kết nối.

## 5. Trang Kết nối (FE)

- Connector Google hiển thị: chưa kết nối / đã kết nối với `<email>` / cần kết nối lại / server không truy cập được.
- Cảnh báo tài khoản dùng chung (Q3) trước khi bấm Kết nối.
- Ngắt kết nối: xác nhận → gỡ binding + revoke + xóa token (Q5).
- i18n vi/en.

## 6. Tài liệu

- Hướng dẫn tạo OAuth client: bật Drive API + Sheets API; OAuth consent screen External, Testing, thêm test user (tài khoản agent); tạo OAuth client loại Web application với redirect URI của server; đặt env của server; lưu ý hết hạn 7 ngày.
- Cập nhật `docs/guides/google-drive-mcp-setup.md` (OAuth là cách chính, service account là cách phụ), `platform-core.md`, `.env.example`, `docs/development.md`.

## Phạm vi file/module

- `tools/mcp_google/` (OAuth, lưu token, bearer, chế độ fake OAuth)
- `backend/integrations/mcp_*` (gửi `org_id`, gọi endpoint quản trị server), `backend/task_services/connectors.py`, `backend/api/connectors.py`, `backend/tests/route_authorization.py`
- `apps/web/` trang Kết nối
- `configs/environments/local/mcp-directory.yaml`, `tools/dev/start-all.mjs`, `package.json`
- `.env.example`, `docs/`

## Acceptance criteria

1. Chế độ fake: admin bấm Kết nối → đồng ý giả → quay về trang Kết nối, trạng thái "đã kết nối với <email>", tool được bind (Template version mới, audit không chứa token).
2. Không có `connector.manage` → 403; `state` sai/hết hạn/dùng lại → callback từ chối.
3. Request tới server thiếu/sai bearer → 401; org chưa kết nối → `google_not_connected`.
4. Token giả hết hạn (`invalid_grant`) → tool trả `google_reauth_required`, run không chết, trang hiện "Cần kết nối lại".
5. Ngắt kết nối → binding bị gỡ, revoke được gọi (kiểm bằng HTTP giả), token bị xóa.
6. Hai org khác nhau giữ token riêng; org này không dùng được token org kia.
7. Token không xuất hiện trong log, audit, DB cAI, repo.
8. Service account vẫn chạy như Spec 016.
9. Toàn bộ unit, integration, web, E2E, route-coverage xanh.
10. Thử thủ công với Google thật (External/Testing, tài khoản agent riêng) được ghi lại riêng.

## Verification

- Dự kiến: `npm run test:api`, `npm run test:db`, `npm test`, `npm run build`, `npm run test:e2e`; test riêng cho server (fake OAuth, HTTP giả cho token/revoke).
- Chưa chạy gì cho spec này.

## Kết quả review

Chưa có.
