# SPEC 027 — Telegram gateway: truy cập platform qua Telegram Bot (DM / Group)

- Trạng thái: **Legacy, ngừng hoạt động (owner, 16/10/2026).** Telegram gateway đã tháo khỏi app: route `/api/v1/telegram/*` không gắn vào `api.main`, bỏ `npm run dev:telegram` và tiến trình Telegram trong `dev:all`, web không còn trang `/telegram` (panel liên kết đã xóa, xem git history). Code backend còn ở `backend/gateways/telegram/`, `backend/api/telegram.py`, `backend/task_services/telegram_identity.py` và bảng `channel_identities`; test của code đó tự gắn router. Principal `user-telegram-gateway-fleet` đã gỡ khỏi people file Green SM cùng hai test riêng của org-green-sm; principal `user-telegram-gateway` của fixture test vẫn giữ cho test legacy. Spec mới không làm gì cho Telegram.
- Trạng thái cũ: Draft — các decision kiến trúc đã chốt trong buổi grilling 29/09/2026 (xem [ADR 012](../decisions/012-telegram-gateway.md)); chờ review PR
- Issue/PR: PR nhánh `feat/telegram-gateway`
- Owner và nhóm phối hợp: BE (gateway + platform routes); FE hỗ trợ trang linking
- Người/ngày phê duyệt: chưa có — ADR 012 chờ Project Lead review

## Mục tiêu

Người dùng của một org truy cập platform qua Telegram Bot: nhắn tin trực tiếp (DM) hoặc mention bot trong group chat; mỗi lượt tương tác chạy đúng RBAC của tài khoản platform đã liên kết. Cụ thể:

1. Mỗi user **tự liên kết** telegram user id với tài khoản platform bằng code một-lần (tạo trên web, xác nhận qua `/start <code>` trong DM bot).
2. Tin nhắn Telegram đi vào platform đúng đường hiện có (`POST /conversations`, `POST /conversations/{id}/messages`) **như chính user được liên kết** — quyền run = requester ∩ agent ∩ task, mọi quyết định được ghi audit; unlinked user không chạy được gì.
3. Câu trả lời của agent đẩy về Telegram theo thời gian thực (SSE + `message.delta` progressive edit), fallback polling khi stream lỗi.
4. Run đỗ `waiting_human` reason `input|access` được relay câu hỏi qua Telegram và resume bằng reply của chính initiator; approval chỉ được **thông báo + hướng dẫn quyết định trên web**.
5. Group chat: thread riêng theo (chat, user) — bot chỉ phản ứng khi bị mention/reply; attribution bằng reply vào đúng tin nhắn trigger. Không đụng "group conversation" (bước 7 Scope §5).

## Ngoài phạm vi

- Production / SSO thật (T05): gateway dùng dev identity `X-Dev-User`, chỉ chạy `local`/`test`/`demo`.
- Thread group dùng chung, bảng participants (bước 7 Scope §5).
- Approve/reject/revise proposal qua Telegram (chỉ notify).
- Các kênh khác (Slack, Zalo — ADR 008 §7), MCP gateway/proxy (ADR 011 D14).
- Sửa logic conversation/run/effect hiện có; sửa Template (Template không chứa dữ liệu Telegram); sửa diagram.
- E2E Playwright cho Telegram; delivery guarantee ngoài "at-least-once có idempotency".

## Phạm vi file/module

- Docs: `docs/specs/027-telegram-gateway.md`, `docs/decisions/012-telegram-gateway.md`.
- Governance: `backend/governance/auth/actions.py`, `backend/governance/auth/owner.py`.
- Persistence: `backend/migrations/versions/0027_channel_identities.py`, `backend/persistence/channel_identities.py`, đăng ký store trong `backend/persistence/` (nơi khác đăng ký store hiện có).
- API: `backend/api/telegram.py` (router mới), mount trong `backend/api/main.py`; schema command/view trong `backend/api/schemas/`.
- Gateway: `backend/gateways/telegram/` (mới, theo layout `backend/gateways/<channel>/` trong `docs/repository-layout.md`).
- FE: `apps/web/src/api/telegram.ts`, `apps/web/src/components/workspace/TelegramLinkPanel.tsx` + điểm gắn vào workspace.
- Config: `.env.example`, `configs/environments/local/people.yaml`, `package.json`, `tools/dev/start-all.mjs`.
- Test: `backend/tests/unit/test_gateways_telegram_*.py`, `backend/tests/integration/test_telegram_gateway.py`, `backend/tests/route_authorization.py`, `backend/tests/unit/test_api_v1_routes.py`, `apps/web/src/components/workspace/TelegramLinkPanel.test.tsx`.

## Dependency và contract

- Dùng nguyên API v1 hiện có: `POST /conversations` (idempotent theo key), `POST /conversations/{id}/messages`, `GET /conversations/{id}/messages?after_sequence=`, `GET /runs/{id}`, `POST /runs/{id}/replies`, `GET /agents`, `GET /api/v1/stream` (SSE, `Last-Event-ID`, `reset_required`), `GET /notifications`. Gateway là **client** của Task Services; không ghi thẳng DB platform.
- Route mới (đều đi qua `PlatformServices.authorize`, có entry trong `backend/tests/route_authorization.py`):
  - `POST /api/v1/telegram/link-codes` — self, action `identity.link`, trả `{code, expires_at}` (200).
  - `GET /api/v1/telegram/links` — self, action `identity.read`, trả trạng thái liên kết của viewer.
  - `POST /api/v1/telegram/links` — xác nhận code: body `{code, channel, external_id, display_name}`; resolve code → **context của chủ code** → authorize `identity.link` (audit đúng chủ tài khoản); sai/hết hạn/đã dùng → 404 che tồn tại; trùng `external_id` đang liên kết account khác → 409 và **code không bị tiêu thụ** (tiêu thụ + ghi binding trong cùng một transaction — 29/09).
  - `DELETE /api/v1/telegram/links` — self, action `identity.link`, gỡ liên kết; **idempotent** (chưa liên kết → vẫn 200, không đổi gì) để expectation route-coverage không phụ thuộc dữ liệu.
  - `GET /api/v1/telegram/identities/{external_id}` — resolve binding cho gateway; yêu cầu `admin.view` trên org của caller (caller là principal gateway); chỉ tra trong org; không thấy → 404.
  - `DELETE /api/v1/telegram/identities/{external_id}` — gateway gỡ binding theo external id (lệnh `/unlink`); tra binding **toàn cục** và authorize `identity.link` dưới **context của principal đang giữ binding** (sở hữu tài khoản kênh = bằng chứng kiểm soát, cùng nền với confirm; bổ sung 29/09 — xem ADR 012). Binding unique toàn cục nên đây là lối thoát khi liên kết cũ do bot của org khác giữ; không có binding → 404.
- Action mới: `identity.read` (READ) và `identity.link` (EFFECT, bắt buộc payload digest) trên `ResourceType.IDENTITY` (`resource_id = principal_id` chủ sở hữu); thêm cả hai vào `OWNER_ACTIONS` (owner rule S2 — mọi principal tự quản liên kết của mình).
- Migration 0027: bảng `channel_identities` (`org_id`, `channel`, `external_id`, `principal_id`, `created_at`; unique `(channel, external_id)` toàn cục — **1 telegram user = 1 account = 1 org**; unique `(org_id, principal_id, channel)`) và `identity_link_codes` (`org_id`, `principal_id`, `code_hash`, `expires_at`, `consumed_at` nullable; code gốc không lưu DB).
- Gateway chỉ là process bổ sung; API/worker không đổi hành vi khi gateway vắng mặt.
- Nhiều org: **một bot một org** (ADR 012 D9) — resolve binding và authorize của gateway chạy trong org của `CAI_TELEGRAM_SERVICE_PRINCIPAL`. Bot cho org khác (vd. Green SM) là process gateway riêng, chỉ đổi env: `CAI_TELEGRAM_SERVICE_PRINCIPAL=user-telegram-gateway-fleet` + `CAI_TELEGRAM_DEFAULT_AGENT_ID=gsm-quan-ly-doi-xe` (principal khai trong people file, role `org-admin` của org đó); không sửa core.

## Acceptance criteria

1. Unlinked user nhắn bot (DM hoặc mention group) → bot trả lời hướng dẫn liên kết; **không** có request/conversation nào được tạo, không có audit run.
2. Flow linking: user tạo code trên web (TTL 10 phút) → `/start <code>` → bot xác nhận; `GET /api/v1/telegram/links` trả binding; dùng lại code → 404; telegram id đã liên kết account khác → 409 (code còn dùng lại được); `/unlink` gỡ được cả binding do bot org khác giữ; gỡ liên kết xong thì quyền qua telegram chấm dứt ngay.
3. DM: mỗi tin nhắn thường tạo/tiếp tục conversation của chính user với `target_agent_id` mặc định từ env; run có thiếu `agent.execute` → platform từ chối, bot báo lỗi rõ cho user.
4. Group: chỉ mention/reply-to-bot mới trigger; hai user khác nhau trong cùng group → hai conversation riêng; bot trả lời bằng reply vào tin nhắn trigger.
5. Output: `message.created` → tin nhắn Telegram; bật `CAI_ANSWER_STREAMING` thì `message.delta` edit progressive (throttle chống rate-limit), chunk > 4096 ký tự được tách; stream lỗi → fallback polling, không mất tin (at-least-once, trùng `update_id` không nhân bản).
6. Wait `input|access`: câu hỏi được relay; user trả lời → run resume với đúng `wait_id`/`wait_revision`; reply của người không phải initiator bị platform từ chối và bot báo lỗi. `wait_reason=approval` chỉ notify + link web.
7. Mọi route mới: không header → 401; member không role → 403 (trừ confirm-route 404 khi code sai — lý do ghi trong bảng coverage); quyết định authorize được ghi audit.
8. Gateway từ chối khởi động khi thiếu `CAI_TELEGRAM_BOT_TOKEN`, thiếu `CAI_TELEGRAM_DEFAULT_AGENT_ID`, `CAI_ENV=production`, hoặc dev identity tắt. Log gateway chỉ chứa metadata (chat id, message id, principal id), không log nội dung tin nhắn.
9. FE: panel hiển thị trạng thái liên kết, tạo code + countdown, nút gỡ; member không role vẫn thấy panel nhưng action fail 403 được hiển thị lịch sự.

## Verification

- Unit (đã chạy): `npm run test:api` — 1081 passed, 3 skipped; 1 fail có sẵn ngoài scope (`test_core_isolation` do thư mục `backend/integrations/sharepoint` legacy còn tồn tại untracked trên máy chạy, không nằm trong PR này).
- FE (đã chạy): `npm run build` ✓; `npm test` — 113 passed (1 test App.test flake về timing SSE, tái hiện 0/16 lần khi chạy riêng cả trên nhánh này lẫn main). Sau đó sửa test panel Telegram có fixture hardcode mốc thời gian tuyệt đối (vỡ khi đồng hồ máy đi qua `expires_at`) → fixture tính tương đối; nhóm test bị ảnh hưởng chạy lại: `identities.test.ts` + `TelegramLinkPanel.test.tsx` 9/9 pass.
- Integration (đã chạy, `npm run db:up` + `npm run test:db`): `tests/integration/test_telegram_gateway.py` 5/5 pass (link flow + conflict, unlinked bị chặn, DM → run → wait input relay → reply resume → answer relayed, group thread theo user + idempotency, thiếu quyền được báo lỗi); `test_route_authorization_coverage` pass với 5 entry telegram mới; toàn bộ suite 402 passed / 1 failed trước khi sửa — chạy lại sau sửa còn kiểm dưới.
- Route coverage: `tests/unit/test_route_authorization_table.py` + `tests/integration/test_route_authorization_coverage.py` pass.
- Bằng chứng RBAC thật (demo có bot token) nằm ngoài CI; spec này không khẳng định chạy được với Telegram thật cho đến khi có smoke thủ công và được ghi vào Kết quả review.

### Bổ sung 29/09: biến thể Green SM (org-green-sm)

- Backend (đã chạy): nhóm test ảnh hưởng bởi thêm principal gateway — `test_green_sm_template.py` + `test_template_loader.py` + `test_export_contracts.py` 111 pass; `tests/integration/test_telegram_gateway.py` **7/7 pass** gồm 2 test mới: `test_green_sm_link_message_and_relay` (link qua `user-telegram-gateway-fleet`, DM → run trên `gsm-quan-ly-doi-xe` với fleet MCP thật, answer relayed; bot của org-sample không tra được binding) và `test_green_sm_no_role_user_is_surfaced` (tài khoản không role tạo code được theo owner rule, chat bị platform từ chối).
- FE (đã chạy): `identities.test.ts` khớp people file sau khi thêm `user-telegram-gateway-fleet` (4/4).
- Browser thủ công (đã chạy trên stack local thật — api + worker + web + mcp:fleet + bot token): đăng nhập `user-fleet-manager` → trang Telegram → tạo code (countdown 599 giây chạy đúng); audit DB ghi `authorization:identity.link` + `identity.read` allow cho đúng principal; tài khoản GSM không role (nay đã bỏ khỏi people-green-sm.yaml; integration test dùng `user-sample-no-role` của fixture test) tự tạo code được (owner rule S2) — phần từ chối xảy ra ở bước chat, đã phủ bằng integration test. Smoke `/start <code>` với Telegram thật do người thực hiện demo tự chạy và ghi vào Kết quả review.

### Bổ sung 29/09 (chiều): sửa vòng lặp unlink + code bị đốt khi 409

Smoke Telegram thật với bot Green SM phát hiện hai lỗi ghép nhau: telegram account đã liên kết với org cũ (org-sample) thì `/start` báo 409 "đã liên kết account khác" còn `/unlink` của bot org mới báo "chưa liên kết" (resolve chỉ trong org, không thấy binding cũ) — vòng lặp không lối thoát; đồng thời xác nhận 409 đã **tiêu thụ code một lần** nên thử lại bằng chính code đó ra 404. Sửa (chi tiết quyết định trong [ADR 012 bổ sung](../decisions/012-telegram-gateway.md)):

- `confirm`: tiêu thụ code + ghi binding trong **cùng một transaction** (`redeem_link_code`) — xung đột 409 làm rollback, code còn dùng lại được.
- Route mới `DELETE /api/v1/telegram/identities/{external_id}`: gateway gỡ binding theo external id, tra toàn cục, authorize dưới context của principal đang giữ binding; `/unlink` của bot đi qua route này nên thoát được liên kết cũ ở org khác.
- Kiểm chứng (đã chạy): unit `test_api_v1_routes` + `test_route_authorization_table` + `test_gateways_telegram` + `test_green_sm_template` xanh; integration `test_telegram_gateway.py` **9/9 pass** gồm 2 test mới (`test_confirm_conflict_keeps_code_redeemable`, `test_gateway_unlink_frees_binding_held_by_another_org`); `contracts/openapi.json` đã export lại. Smoke `/unlink` → `/start <code>` với Telegram thật do người demo tự chạy.

## Kết quả review

- Đã kiểm chứng (điền khi PR): lệnh đã chạy, kết quả.
- Giới hạn: dev identity demo-only; approval không quyết được qua Telegram; một bot một org.
- Approval: chờ Project Lead + BE lead review PR.
