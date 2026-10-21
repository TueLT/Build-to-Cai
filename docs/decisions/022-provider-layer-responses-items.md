# ADR 022 — Lớp provider tự viết, định dạng nội bộ là item của OpenAI Responses

- Trạng thái: **Accepted** — quyết định dưới sự phê duyệt thường trực của owner ngày 21/10/2026
- Ngày soạn: 21/10/2026
- Decision owner: owner (Project Lead)
- Người/ngày phê duyệt: owner, phê duyệt thường trực 21/10/2026 ("Approve everything for me while executing the plan")
- Spec liên quan: [Spec 120](../specs/120-provider-layer-and-failover.md); nền cho Spec 121 (BYOK), 122 (metering),
  123 (eval)

## Bối cảnh

Owner (21/10/2026) chốt cho bản production: harness tự viết, không phụ thuộc model; chạy OpenAI và Anthropic ngay, model
mở tự host trên GPU AWS sau. Harness hiện viết thẳng trên OpenAI Responses API: transcript chỉ nối thêm dạng item
Responses (Spec 041), protocol native với `function_call`, sandbox hosted, rate limiter TPM theo header OpenAI, trace
`openai.responses`. Cần thêm provider mà không viết lại port, transcript, trace và test hiện có.

## Phương án

1. **Thư viện trung gian (LiteLLM, hoặc `LitellmModel` của OpenAI Agents SDK).** Một API cho hơn 100 provider, có sẵn
   router, retry, fallback, cooldown. Nhưng: định dạng chung là Chat Completions, mất item Responses (reasoning được mã
   hóa, sandbox hosted, `allowed_tools`); OpenAI Agents SDK ghi LiteLLM là "best-effort, beta"; thêm một lớp phụ thuộc
   lớn đúng vào đường nóng nhất; tính năng riêng của Anthropic (breakpoint cache, thinking binding, fallback từ chối phía
   server, effort) đến chậm hoặc qua tham số thô.
2. **Định dạng trung lập tự định nghĩa** (như AI SDK của Vercel). Sạch nhất về lý thuyết, nhưng phải viết lại transcript,
   port, trace, toàn bộ test và thêm một adapter cho cả OpenAI.
3. **Giữ item Responses làm định dạng nội bộ, viết adapter cho từng provider khác** (đã chọn). OpenAI đi thẳng như cũ;
   Anthropic và Chat Completions có facade cùng mặt `.responses.*`, trả response cùng hình dạng, kèm đoạn transcript
   native (`cai_replay`) để lượt sau gửi lại đúng byte provider đã thấy.

Nghiên cứu: OpenAI Agents SDK dùng đúng cách 3 cho provider không có Responses API (`OpenAIChatCompletionsModel`,
https://openai.github.io/openai-agents-python/models/); LiteLLM Router cho mẫu retry → fallback theo thứ tự → cooldown
theo deployment (https://docs.litellm.ai/docs/routing), được lấy làm mẫu cho circuit breaker của cAI.

## Quyết định

- Định dạng nội bộ là item của OpenAI Responses API. Provider mới là một facade trong
  `backend/harness/runtime/providers/` với `.responses.create/parse/stream` và `provider`.
- Transcript của run ghi model đang dùng; khi đổi model, transcript dựng lại cho model mới một lần rồi chỉ nối thêm.
- Dự phòng ở mức lượt trong model port (transcript và chỉ dẫn bước dựng theo model), ở mức lần gọi cho lời gọi phụ.
- Circuit breaker trong process theo `route_key@credential`.
- Tính năng một provider không có (sandbox hosted, protocol `decision`) giữ trên OpenAI; chuỗi dự phòng bỏ qua model
  không đáp ứng, không giả lập.
- ADR này không quyết định: nơi lưu khóa theo org (Spec 121), giá và hạn mức (Spec 122), model tự host (bước AWS).

## Lý do và hệ quả

- Không đổi hành vi của luồng OpenAI hiện có; test cũ chạy nguyên. Rủi ro dồn vào adapter, nên mỗi adapter được test
  bằng SDK thật trên mock transport với fixture SSE, và có script ghi fixture thật khi có khóa.
- Mỗi tính năng mới của provider khác cần sửa adapter (chi phí bảo trì của cách 3). Chấp nhận vì chỉ có hai wire format
  ngoài OpenAI (Messages, Chat Completions) và mọi model mở phục vụ qua Chat Completions.
- Circuit breaker trong process không chia sẻ giữa worker; chuyển sang Redis/Postgres khi chạy nhiều worker nếu đo thấy
  cần.
- Lý do do owner xác nhận: harness tự viết, model-agnostic, OpenAI + Anthropic ngay (21/10/2026). Phần còn lại là phân
  tích của thread, quyết định dưới phê duyệt thường trực.

## Quan hệ với quyết định khác

- Mở rộng ADR 005 (pin OpenAI snapshot): catalog model nay gồm nhiều provider; snapshot ghim cả model dự phòng.
- Không thay ADR nào.
