# HR task evidence và cập nhật workspace

> **Legacy / tham khảo GSM v0.** Tài liệu này mô tả flow giai đoạn GSM v0 (trước Spec 009). Nội dung GSM (agent, policy, fixture trong `configs/`, headline, handoff HR, luật T10, đường cấu hình file-based) đã bị gỡ khỏi `main` ở Spec 009 Phase F và còn ở nhánh `legacy/full-scope`. Tên file, lệnh và ID nêu dưới đây có thể không còn tồn tại. Cơ chế hiện hành: [platform-core.md](platform-core.md).

## Task và evidence

- `GET /tasks/{task_id}/detail` đọc bản payload đã được human duyệt, bind với effect/receipt; trả observations, hypotheses, limitations, follow-up và SourceRef đầy đủ. SourceRef lấy từ kết quả tool của assignment, không lấy locator do model tự khai.
- Mọi lần đọc kiểm membership + task.read + source.read hiện hành cho toàn bộ nguồn. Thiếu một quyền thì deny toàn bộ detail, kể cả title/summary. Danh sách task và notification task.assigned cũng lọc theo quyền nguồn.
- `GET /sources/{source_id}?expected_hash=...` chỉ phục vụ hai file fixture cố định metrics/knowledge. ID không trở thành file path. Không khớp hash trả 409; FE còn đối chiếu source version. Đây là dữ liệu mô phỏng, chưa phải real SharePoint/RAG.
- Giới hạn preview: file 2 MB, 2.000 dòng, lineage 256 run. Hash metrics hiện tại chỉ bao phủ rows; viewer không gắn các definitions ngoài hash vào citation cũ. Nếu fixture đổi, cần dữ liệu/version lưu trữ lâu dài ở task nguồn riêng; không tự hiển thị phiên bản mới thay thế.

## Quyền khi đọc lại

History có message từ nguồn bị thu hồi được thay bằng “Nội dung này không còn khả dụng với quyền truy cập hiện tại.”; xóa source/content/attachment refs, giữ sequence và IDs phục vụ resume. Phiếu approval thiếu một quyền nguồn thì deny toàn bộ canonical payload. Gate HR kiểm hợp các citation ở top level, observations và hypotheses. GET run chỉ trả status và IDs theo contract, không trả report/summary nội bộ.

## SSE FE

- Một fetch stream `/api/v1/stream` cho mỗi identity workspace; header `X-Dev-User`, reconnect gửi `Last-Event-ID`. Đổi identity hủy stream và cursor cũ.
- `ready`, `reset_required` và event mới chỉ làm invalidation, sau đó đọc GET theo quyền. Không render payload event. GET sau ready khép khoảng trống bootstrap; event trùng bị bỏ qua, snapshot cũ bị bỏ khi đổi conversation hoặc có mutation mới.
- Chat, task, notification, routine dùng invalidation khi stream hoạt động. HTTP 404/501/503 hoặc hết lượt reconnect chuyển sang polling có banner; 401/403 dừng và đọc lại quyền, không polling để vượt deny. Nút kết nối lại tạo stream mới.
- Config FE: `VITE_CAI_STREAM_RECONNECT_BASE_MS` (1.000), `VITE_CAI_STREAM_RECONNECT_MAX_MS` (15.000), `VITE_CAI_STREAM_RECONNECT_ATTEMPTS` (5), `VITE_CAI_STREAM_IDLE_TIMEOUT_MS` (45.000). Idle timeout cần lớn hơn heartbeat backend/proxy. Poll fallback giữ config T08 hiện có.
- API cần outbox dispatcher hoạt động để SSE nhận event bền. Bounded polling sau khi quyết định approval vẫn giữ trong ApprovalPanel; không tuyên bố loại bỏ toàn bộ polling.

## Kiểm chứng

Unit/API tests kiểm lineage, source hash, quyền hiện hành/revocation và bản payload duyệt. FE tests kiểm canonical task, source preview, đổi identity, parser chunk/UTF-8, cursor reconnect/reset/dedupe, giới hạn retry và chat không polling khi SSE live. Browser smoke do task tích hợp chạy với API/worker/outbox thật và model scripted; không chứng minh chất lượng dữ liệu nghiệp vụ.

Tham chiếu format SSE: [MDN — Using server-sent events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events).
