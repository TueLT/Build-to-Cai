# Fixture provider (Spec 120 §8)

Response SSE theo đúng định dạng wire đã công bố của từng provider, dùng cho test adapter với SDK thật qua mock
transport (không gọi mạng). Dữ liệu là FIXTURE tổng hợp, không có nội dung khách hàng.

- `anthropic_*.sse`: Messages API streaming (`message_start`, `content_block_*`, `message_delta`, `message_stop`,
  `error`), theo https://platform.claude.com/docs/en/build-with-claude/streaming (tra 21/10/2026).
- `chat_*.sse`: Chat Completions streaming (`data: {chunk}` … `data: [DONE]`, chunk usage cuối khi có
  `stream_options.include_usage`), theo https://platform.openai.com/docs/api-reference/chat-streaming.

Bản hiện tại viết tay theo tài liệu (chưa có khóa thật trong cloud). Vòng 2, khi owner cấp khóa, chạy
`uv run python -m scripts.record_provider_fixtures` để ghi lại từ API thật (xem owner-actions step 4) và so khớp test.
