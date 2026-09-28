# SPEC 020 — Tiêu đề hội thoại từ tin nhắn đầu tiên

- Trạng thái: **Approved** — đã implement trên nhánh `feat/conversation-title` (chưa review PR)
- Issue/PR: bổ sung liên kết
- Owner và nhóm phối hợp: FE (đề xuất) + BE (contract `ConversationView`, query danh sách)
- Người/ngày phê duyệt: minhoangg0712 xác nhận đã duyệt trong trao đổi, 28/09/2026

## Mục tiêu

Sidebar "Tác tử & hội thoại" hiện mỗi hội thoại bằng một tiêu đề đọc được — nội dung tin nhắn đầu tiên
người dùng gửi, cắt ngắn — thay cho `conversation_id` và ngày giờ (hiện FE tạm hiện "Hội thoại n").
Danh sách vẫn chỉ tốn một request `GET /conversations`, không gọi `/messages` cho từng hội thoại.

## Ngoài phạm vi

- AI tự tóm tắt thành tiêu đề (gọi model sau lượt đầu): cần quyết định riêng về model, nơi chạy, chi phí
  và audit; spec sau có thể thay nguồn của trường `title` mà không đổi contract này.
- Người dùng đổi tên hội thoại.
- Tìm kiếm hội thoại theo tiêu đề.
- Đổi quyền đọc hội thoại hoặc membership.

## Phạm vi file/module

- `backend/api/schemas/views.py` — thêm field `title` vào `ConversationView`.
- `backend/api/mappers.py` — `conversation_view` map field mới.
- `backend/task_services/platform.py` — `list_conversations` (và các chỗ trả `ConversationView` như
  `create_conversation`) lấy thêm tiêu đề.
- `contracts/openapi.json`, `apps/web/src/api/schema.d.ts` — sinh lại từ backend.
- `apps/web/src/components/workspace/Sidebar.tsx` và nơi khác đang hiện hội thoại (Workspace "Hội thoại
  gần đây") — dùng `title`, fallback "Hội thoại n".
- Test: `backend/tests/` (unit + integration `test:db`), `apps/web/src/**/*.test.tsx`.

## Dependency và contract

**Contract (thêm field, tương thích ngược):**

```text
ConversationView
  conversation_id: OpaqueId
  target_agent_id: OpaqueId
  created_at: UtcDatetime
  version: Version
+ title: str | None   # tối đa 80 ký tự; None khi chưa có tin nhắn văn bản của người tạo
```

Client cũ bỏ qua field mới; không đổi route, không đổi version API.

**Cách tính (đề xuất, không cần migration):**

- `title` = `text` của tin nhắn có `sequence` nhỏ nhất trong hội thoại mà `author_ref = conversations.created_by`.
- Chuẩn hóa: gộp khoảng trắng/xuống dòng thành một dấu cách, trim, cắt tối đa 80 ký tự (cắt theo ký tự
  Unicode, thêm `…` khi bị cắt).
- Tin nhắn chỉ có `content_ref` (không có `text`) → bỏ qua, xét tin kế tiếp của người tạo; không có → `None`.
- Tính trong query danh sách bằng subquery/`LATERAL` trên `messages`, dùng unique index sẵn có
  `(org_id, conversation_id, sequence)`; không thêm cột, không backfill — hội thoại cũ có tiêu đề ngay.
- `POST /conversations` trả `title = None` (hội thoại vừa tạo chưa có tin nhắn).

**Phương án thay thế (nếu BE muốn tránh subquery):** thêm cột `conversations.title` (migration mới),
ghi khi insert tin nhắn đầu của người tạo trong `post_message`, backfill hội thoại cũ trong migration.
Nhanh hơn khi đọc nhưng thêm migration và điểm ghi.

**Quyền và dữ liệu:**

- Membership hiện là `created_by` (`list_conversations` chỉ trả hội thoại viewer tạo), nên `title` chỉ
  lộ nội dung chính người xem đã gửi; không mở rộng ai đọc được gì.
- Vẫn đi qua `authorize(CONVERSATION_READ)` như hiện tại; không thêm route nên không đổi
  `backend/tests/route_authorization.py`.
- Khi sau này có participant (người khác cùng hội thoại), phải xét lại: `title` chỉ được trả cho người
  có quyền đọc message của hội thoại.

## Acceptance criteria

1. `GET /conversations` trả `title` là tin nhắn đầu tiên của người tạo, đã chuẩn hóa khoảng trắng, ≤ 80
   ký tự, có `…` khi bị cắt.
2. Hội thoại chưa có tin nhắn, hoặc chỉ có tin nhắn `content_ref` / của agent → `title` là `null`.
3. Tin nhắn thứ hai trở đi không làm đổi `title`.
4. Hội thoại tạo trước khi triển khai có `title` mà không cần chạy script/backfill.
5. Viewer không thấy hội thoại (và do đó tiêu đề) của người khác — giữ hành vi hiện tại.
6. Phân trang, thứ tự "mới nhất trước" và giới hạn 50/100 không đổi.
7. FE: sidebar và "Hội thoại gần đây" hiện `title` (cắt bằng ellipsis theo độ rộng); `title = null` →
   "Hội thoại n"; không hiện `conversation_id` hay ngày giờ.
8. Hội thoại mới: sau khi gửi tin đầu, tiêu đề xuất hiện khi danh sách hội thoại được tải lại (theo SSE
   revision / polling fallback hiện có), không cần F5.

## Verification

Dự kiến (chưa chạy):

- `npm run test:api` — unit cho chuẩn hóa/cắt tiêu đề và `conversation_view`.
- `npm run db:up` rồi `npm run test:db` — integration: danh sách có `title` đúng với các trường hợp ở
  Acceptance 1–6, gồm hội thoại rỗng, tin `content_ref`, tin dài > 80 ký tự, tin có xuống dòng.
- Sinh lại `contracts/openapi.json` và `apps/web/src/api/schema.d.ts`; `npm run build` qua.
- `npm test` — Sidebar hiện `title`, fallback "Hội thoại n".
- `npm run test:e2e` — luồng chat hiện có vẫn qua; thêm kiểm tra tiêu đề xuất hiện ở sidebar sau tin đầu.

## Quyết định (đóng câu hỏi mở)

1. Tính trong query danh sách (subquery), không thêm cột/migration.
2. BE cắt tối đa 80 ký tự kèm `…`; FE cắt thêm bằng ellipsis theo độ rộng.
3. Hội thoại do routine tạo: `task_services/routines.py` ghi tin nhắn đầu với `author_ref` = người tạo
   routine và `text` = nội dung routine, nên tiêu đề là nội dung routine — không cần xử lý riêng.

## Kết quả review

Đã chạy trên nhánh `feat/conversation-title`:

- `npm run test:db` — 369 passed (gồm 4 test mới trong `test_api_conversations_and_replies.py`:
  tin đầu của người tạo, bỏ qua tin agent/`content_ref`, cắt 80 ký tự, `POST` trả `title = null`).
- `npm run test:api` — 861 passed, 3 skipped (gồm `tests/unit/test_conversation_title.py` và
  `test_export_contracts` sau khi sinh lại `contracts/openapi.json`).
- `npm test` — 82 passed (thêm `Sidebar.test.tsx`); `npm run build` qua.
- Kiểm tra tay trên API local: hội thoại có tin "xin chào" trả `title = "xin chào"`, hội thoại rỗng trả `null`.

Chưa chạy: `npm run test:e2e` (cổng 8000/5173 đang dùng cho dev server). Chưa có review của team BE.
