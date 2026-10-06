# SPEC 060 — Chỉ báo "đang nhập" trong phòng

- Trạng thái: **Draft, chờ Project Lead duyệt**. Code đã implement kèm test, chỉ merge sau khi spec được duyệt. Spec này thêm một route và một frame SSE tạm mới (thay đổi contract API/event).
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công.
- Người/ngày phê duyệt: chưa có.
- Yêu cầu (07/10/2026): khi người khác đang gõ tin nhắn trong phòng (ví dụ quản lý hay trưởng xưởng), các thành viên còn lại thấy animation ba chấm kèm "<tên> đang nhập…" trước khi tin được gửi.
- Quyết định nền: [Spec 021](021-real-answer-streaming.md) (frame tạm qua LISTEN/NOTIFY, không outbox/replay), [Spec 055](055-rooms-and-agent-dialogue.md) (phòng, membership theo role).

## Mục tiêu

- Thành viên phòng thấy ai đang nhập tin ngay trên ô soạn, kèm animation ba chấm, mà không phải tải lại gì.
- Không lưu gì xuống DB, không lộ thông tin cho người không thuộc phòng, không gửi lại cho chính người đang gõ.

## Ngoài phạm vi

- Chỉ báo agent đang trả lời: đã có qua dòng hoạt động và `message.delta`.
- Hội thoại riêng với agent (`direct`): chỉ có một người dùng nên FE không bật.
- Hiển thị nội dung đang gõ (chỉ báo "ai đang nhập", không bao giờ gửi chữ).
- Chặn tần suất ở server (xem §5, hạn chế).

## Phạm vi file/module

- Backend: `backend/persistence/answer_stream.py`, `backend/api/stream.py`, `backend/api/schemas/{events,commands}.py`, `backend/api/v1.py`, `backend/task_services/{platform,stream}.py`; artifact `contracts/openapi.json`, `contracts/events/conversation.typing.schema.json` (sinh bằng `python -m api.export_contracts`).
- Frontend: `apps/web/src/api/{client,useWorkspaceStream,useTyping}.ts`, `apps/web/src/components/workspace/{ConversationView,TypingIndicator}.tsx`, `styles.css`, i18n vi/en, `schema.d.ts` (sinh bằng `npm run gen:types`).

## Dependency và contract

### 1. Route

`POST /api/v1/conversations/{conversation_id}/typing`, body `{ "typing": boolean }`, trả 204.

- Quyền: cùng điều kiện đọc hội thoại như `GET /conversations/{id}/messages` (thành viên hội thoại/phòng + `conversation.read`). Người ngoài phòng nhận 404 che sự tồn tại phòng như đường đọc; thiếu quyền nhận 403.
- Có header `Idempotency-Key` theo quy ước mọi mutation (Spec 004 §1) nhưng **không dedupe**: gọi lại chỉ làm mới chỉ báo.
- Không ghi bảng nào: chỉ `pg_notify` trên kênh `cai_answer_delta`. Lỗi NOTIFY chỉ log (mất một nhịp làm chỉ báo trễ, không ảnh hưởng tin nhắn).

### 2. Frame SSE `conversation.typing`

`{ conversation_id, user_id, typing }`. Frame tạm như `message.delta`: không có `id`, không vào cursor, không replay theo `Last-Event-ID`, không lưu outbox.

- Dùng chung kênh và hub LISTEN với Spec 021; hub nay luôn được mở (không còn phụ thuộc `CAI_ANSWER_STREAMING`/`CAI_REASONING_SUMMARY`), frame này không bị tắt bởi hai cờ đó.
- Quyền nhận: viewer phải là thành viên hội thoại (cùng `delta_visible` của Spec 021) và **không phải chính `user_id`**. Mất quyền → `reset_required` như các frame tạm khác.

### 3. Hành vi FE

- Người gõ: báo `typing: true` ngay khi bắt đầu gõ, lặp lại mỗi 3 giây khi còn gõ; báo `typing: false` khi ô trống, khi gửi tin hoặc khi rời hội thoại. Lỗi mạng bị bỏ qua (chỉ báo là tiện ích).
- Người xem: giữ danh sách người đang nhập; mỗi chỉ báo **tự hết hạn sau 6 giây** nếu không có nhịp mới, vì frame có thể mất; kết nối SSE mất thì xóa hết. Hiện "<A> đang nhập…", "<A> và <B> đang nhập…", "<A> và N người khác đang nhập…" trên ô soạn, `aria-live="polite"`; tắt animation khi `prefers-reduced-motion`.
- Chỉ bật trong phòng.

## Acceptance criteria

1. Thành viên phòng A gọi `POST …/typing {typing:true}` → thành viên B của phòng nhận frame `conversation.typing` (không có `id`); A không nhận lại frame của mình; người không thuộc phòng không nhận.
2. Người không thuộc phòng gọi route → 404; body sai → 422; thiếu `Idempotency-Key` → 422.
3. Frame không replay khi kết nối lại bằng cursor cũ; payload không có `org_id`.
4. FE: chỉ báo hiện khi có frame `typing:true` của người khác trong đúng hội thoại, mất khi `typing:false`, hết hạn sau 6 giây, bị xóa khi stream reset; người gõ báo đúng nhịp (ngay lập tức, tối đa mỗi 3 giây), báo thôi khi xóa chữ/gửi/rời.
5. Route có entry trong bảng phân quyền route (`tests/route_authorization.py`) và contract không drift.

## Verification

Đã chạy (07/10/2026):
- `npm run test:api` — 1913 passed (gồm kiểm drift contract, bảng phân quyền route, `parse_delta`/`publish_typing`).
- `tests/integration/test_rooms.py -k typing` — 2 passed, trên Postgres thật: NOTIFY tới hub LISTEN, `delta_visible` đúng cho thành viên/người gõ/người ngoài phòng, 404/422.
- `npx vitest run` — 463 passed (gồm `useTyping.test.tsx`: nhận/bỏ/hết hạn/reset chỉ báo, nhịp báo, báo thôi khi rời; `TypingIndicator`).

Chưa kiểm chứng: hành vi trên trình duyệt thật với hai người dùng (cần hai phiên đăng nhập trong cùng một phòng).

## Hạn chế đã biết

- Server không giới hạn tần suất gọi route (FE tự giới hạn 3 giây/lần). Mỗi lần gọi là một NOTIFY và một lần kiểm quyền có audit (`conversation.read`), nên audit có thể dày hơn bình thường khi nhiều người gõ cùng lúc; nếu thành vấn đề thì thêm giới hạn theo (người, hội thoại) hoặc đường kiểm quyền không audit.
- Frame tạm: người mở phòng giữa chừng không thấy chỉ báo cho tới nhịp kế tiếp (tối đa 3 giây).
- Nhiều process API: mỗi process có một kết nối LISTEN và tự nhận NOTIFY từ DB nên không cần broker, như Spec 021.

## Kết quả review

Chưa review.
