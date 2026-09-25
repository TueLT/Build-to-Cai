# Draft addendum — Policy framework cho tool ngoài (F21)

- Trạng thái: DRAFT — đi kèm [ADR 011](011-tool-platform-and-connector-framework.md) (Proposed). **Chưa hiệu lực**; không dùng làm cơ sở implementation trước khi Project Lead duyệt cả ADR 011 và addendum này.
- Ngày soạn: 24/09/2026
- Tiền đề: các quyết định gốc của [policy framework](policy-framework-decisions.md) giữ nguyên — quyền giới hạn bởi requester hiện tại, agent và task; delegation không tăng quyền; kiểm access trước context; chỉ human approve; approval không tự cấp quyền.

## P-A1. Action `tool.execute` (mới)

- Từ vựng action bổ sung: `tool.execute` với `resource_type` = tool family (ví dụ `web`, `code`, `doc`, `comms`) và `resource_id` = `tool_id`.
- Mọi call tool ngoài (qua MCP/OpenAPI gateway) phải qua `authorize()` với action này trước khi HTTP request rời hệ thống.
- Đánh giá theo công thức hiện hành: requester grants ∩ agent grants ∩ execution-scope entries. Delegation chỉ thu hẹp; child scope nhận tool grants của cha bị thu hẹp, không mở rộng.
- `tool.execute` cho phép **gọi**; quyền đọc dữ liệu vẫn do action dữ liệu quyết định (P-A2).

## P-A2. Action dữ liệu bên dưới không bị thay thế

- Tool trả dữ liệu vào context vẫn cần authorize action dữ liệu tương ứng: `sql_query` cần `source.read` trên datasource đích; `retrieve_evidence` giữ `knowledge.retrieve`; `hris_lookup` cần action đọc HRIS tương ứng.
- Invariant "kiểm access trước khi dữ liệu vào context" áp dụng cho kết quả tool ngoài như áp dụng cho retrieval hiện tại; re-check trước mỗi model call (`AuthorizedContextModel`) mở rộng phủ provenance của kết quả tool.

## P-A3. Gắn tool ≠ cấp quyền (giữ nguyên, nhấn mạnh cho tool ngoài)

- Gắn tool vào agent (config editor) chỉ mô tả khả năng; không tạo grant.
- Default-deny: tool chưa grant → deny có cấu trúc → run `waiting_human` `wait_reason="access"`; human reply không tự trở thành grant — nguyên văn cơ chế hiện có.

## P-A4. `web.read` (mới, tier RX)

- Action riêng cho đọc nội dung từ internet (`web_search`, `web_fetch`), tách khỏi `tool.execute` để policy có thể cấm/t cho từng agent độc lập với việc gọi tool.
- **Quy tắc provenance bắt buộc**: nội dung web là *untrusted input* — được gắn nhãn nguồn, không bao giờ được diễn giải là instruction (prompt injection); không được trộn provenance web vào evidence nội bộ khi trích dẫn.
- Đây là điều kiện để tier RX nằm trong rollout trước W/X.

## P-A5. Danh tính connector

- Hai chế độ: `service_account` (mặc định — tool hạ tầng: web, code sandbox, doc) và `oauth2_obo` (on-behalf-of theo requester).
- **Tool family mang dữ liệu nội bộ (HRIS, SQL, SharePoint/Drive) bắt buộc OBO** khi hệ thống đích hỗ trợ — defense-in-depth: hệ thống ngoài có quyền từ chối theo đúng người requester.
- Secrets chỉ qua `auth_ref` trỏ env/secret store; không lưu trong catalog DB, không hardcode (khớp ADR 007).
- Audit giữ actor = requester kể cả khi credential là service account.

## P-A6. Tier X — outward write là approval-default

- Tool tier X (send email ngoài org, `ticket_create`, calendar create): khi model chọn tool, run lập tức tạo proposal/wait cho human; chỉ sau khi human duyệt, gateway mới thực hiện `tools/call`; resume cùng run, không tạo turn mới.
- Human duyệt việc gửi không tự cấp quyền source cho các call khác.

## P-A7. Egress gateway

- Gateway chỉ gọi connector đã đăng ký trong registry; không nhận URL tự do từ model; chặn địa chỉ nội bộ (SSRF); bắt TLS.
- Schema drift: call được thực hiện dưới manifest đã pin trong run snapshot; lệch schema → fail closed, không âm thầm dùng schema mới.
- Connector không phản hồi → `tool_not_available`, degrade có kiểm soát; không fail toàn run.

## P-A8. Audit

- Giữ nguyên luồng `authorization:{action}` append-only cho mọi check.
- Bổ sung event **`tool_call`** riêng cho call tool ngoài: `tool_id`, connector, actor (requester), run/agent, args digest, duration, status — phục vụ điều tra sau sự cố; vẫn append-only.

## Phạm vi không đổi

- Không mở rộng role matrix hay edge case ngoài các mục trên; framework vẫn tập trung.
- Không áp dụng cho routine/schedule trong giai đoạn này.
- Quyết định demo về config agent (lưu trực tiếp, không draft/approval) không thay đổi; chỉ connector registration là hành vi admin tầng org riêng.
