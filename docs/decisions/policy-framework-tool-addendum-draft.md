# Addendum — Policy framework cho tool connector (F21)

- Trạng thái: **một phần đã chốt** — P-A1, P-A3, P-A5, P-A6 theo quyết định Project Lead ngày 25/09/2026 ([ADR 011](011-tool-platform-and-connector-framework.md) D3, D5, D7, D8); P-A2, P-A4, P-A7, P-A8 vẫn **DRAFT**, chưa hiệu lực.
- Ngày soạn: 24/09/2026; sửa theo platform ngày 25/09/2026
- Tiền đề: các quyết định gốc của [policy framework](policy-framework-decisions.md) giữ nguyên — quyền giới hạn bởi requester hiện tại, agent và task; delegation không tăng quyền; kiểm access trước context; chỉ con người phê duyệt; approval không tự cấp quyền. Grant sinh từ Template theo [platform core §3](../implementation/platform-core.md#3-policy-sinh-từ-template).
- Tên file giữ nguyên để không gãy liên kết.

## P-A1. Action `tool.execute` — đã chốt 25/09/2026

- Từ vựng: action `tool.execute`, resource `tool:<tool_id>` (một tool, không phải tool family).
- Grant của agent sinh từ binding tool trong Template (như `read_metrics` → `source.read` hiện nay); grant của requester khai trong `roles.yaml` với resource `tool:<tool_id>`. Quyền hiệu lực = requester ∩ agent ∩ execution scope; delegation chỉ thu hẹp.
- Mọi lần gọi tool connector phải qua `authorize()` với action này trước khi request rời hệ thống.
- `tool.execute` cho phép **gọi**; quyền đọc dữ liệu trả về do action dữ liệu quyết định (P-A2).
- Chưa thêm vào `ACTION_REGISTRY`; thêm cùng tool connector đầu tiên (ADR 011 M1).

## P-A2. Action dữ liệu bên dưới không bị thay thế — DRAFT

- Tool trả dữ liệu vào context vẫn cần authorize action dữ liệu tương ứng: `read_metrics` giữ `source.read`; `retrieve_evidence` giữ `knowledge.retrieve` + `source.read` trên corpus; tool connector trả dữ liệu nội bộ cần `source.read` trên nguồn tương ứng. `ToolDefinition.required_actions` (`backend/agents/tool_catalog.py`) khai các action này.
- Invariant "kiểm access trước khi dữ liệu vào context" áp dụng cho kết quả tool connector như cho retrieval hiện tại; kiểm lại trước mỗi lượt model (`AuthorizedContextModel`) mở rộng phủ provenance của kết quả tool.

## P-A3. Binding sinh grant agent, không sinh grant requester — đã chốt 25/09/2026

- Bind tool vào agent trong Template sinh grant cho **agent**; requester vẫn cần grant riêng từ role. Thiếu một phía → deny có cấu trúc → run `waiting_human` `wait_reason="access"`; câu trả lời của con người không tự thành grant — cơ chế hiện có.
- Config editor chỉ chọn trong tool đã bind của Template version; không tạo tool hay grant mới.

## P-A4. `web.read` (tier RX) — DRAFT

- Action riêng cho đọc nội dung từ internet (tìm web, đọc URL), tách khỏi `tool.execute` để policy có thể cấm/cho từng agent độc lập với việc gọi tool.
- **Quy tắc provenance bắt buộc:** nội dung web là *untrusted input* — gắn nhãn nguồn, không bao giờ được diễn giải là chỉ dẫn (prompt injection); không trộn provenance web vào evidence nội bộ khi trích dẫn.
- Là điều kiện trước khi mở family RX (ADR 011 D10, sau M1).

## P-A5. Danh tính connector — đã chốt 25/09/2026

- Hiện một bộ credential cho mỗi deployment; Template chỉ tham chiếu `env:NAME` trong tham số binding, secret scan áp dụng. Không lưu credential trong Template, DB hay định nghĩa tool.
- OBO (on-behalf-of requester) hoãn tới khi có SSO. Trước đó, kiểm soát theo người chỉ nằm ở gateway (requester ∩ agent ∩ scope).
- Audit giữ actor = requester kể cả khi credential là của deployment.

## P-A6. Ghi ra hệ thống ngoài = effect — đã chốt 25/09/2026

- Không có đường duyệt tier X riêng. Ghi ra ngoài là effect type trong `effects.yaml`; con người duyệt proposal, sau đó effect được thực thi bởi connector qua cơ chế effect hiện có (gate, idempotent theo `effect_key`, event). Receipt tổng quát hóa sau.
- Risk tier do connector type khai; Template chỉ được siết thêm.
- Người duyệt việc ghi không tự được cấp quyền nguồn cho call khác.

## P-A7. Egress gateway — DRAFT

- Gateway chỉ gọi connector đã bind trong Template version run đã pin; không nhận URL tự do từ model; chặn địa chỉ nội bộ (SSRF); bắt TLS.
- Schema drift: call chạy dưới manifest đã pin trong Template version; lệch schema → fail closed, không âm thầm dùng schema mới.
- Connector không phản hồi → kết quả lỗi có cấu trúc (`status: error`), degrade có kiểm soát; không fail toàn run.

## P-A8. Audit — DRAFT

- Giữ nguyên luồng `authorization:{action}` append-only cho mọi check.
- Bổ sung event **`tool_call`** cho call tool connector: `tool_id`, connector type, actor (requester), run/agent, args digest, duration, status — phục vụ điều tra sau sự cố; append-only.

## Phạm vi không đổi

- Không mở rộng role matrix hay edge case ngoài các mục trên.
- Routine/trigger chưa có quyết định riêng cho tool connector; hiện trigger chạy bằng quyền hiện hành của creator ([platform core §6](../implementation/platform-core.md#6-assignment-delegation-human-task-dispatch-cổng-budget)).
- Quyết định về config agent (lưu trực tiếp, không draft/approval) không đổi. Thêm connector type là thay đổi code qua PR; bind tool là thay đổi Template.
