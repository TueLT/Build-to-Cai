# SPEC 120 — Lớp provider model: OpenAI, Anthropic, endpoint tương thích OpenAI, dự phòng và circuit breaker

- Trạng thái: **Approved** — quyết định dưới sự phê duyệt thường trực của owner ngày 21/10/2026 ("Approve everything for
  me while executing the plan"); đã viết code.
- Issue/PR: PR của nhánh `claude/project-thread-jwvgsh` (bước 4 vòng 1, PR 1)
- Owner và nhóm phối hợp: AI/BE (model port, worker); FE chỉ thêm mã lỗi hiển thị
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026
- Bước trong kế hoạch: bước 4 "Models and agent runtime" của `/mnt/project-files/plans/cai-production-plan.md`, check C1,
  C2 (và nền cho C5). Quyết định kiến trúc: [ADR 022](../decisions/022-provider-layer-responses-items.md).
- Quyết định nền: [Spec 041](041-context-efficiency.md) (transcript chỉ nối thêm, prompt cache),
  [Spec 051](051-transient-model-errors.md) (lỗi tạm thời: thử lại trong lượt, `PROVIDER_BACKOFF`).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `11c58ca`.

## Mục tiêu

1. Mọi agent chạy được trên OpenAI (Responses API), Anthropic (Messages API) hoặc một endpoint tương thích OpenAI (Chat
   Completions: vLLM, SGLang, TGI, Ollama, LM Studio) chỉ bằng cấu hình `configs/models.json`, không đổi code agent.
2. Khi provider chính lỗi kéo dài (hết retry trong lượt), khóa không dùng được (401/402/403, hết quota, model không tồn
   tại) hoặc circuit breaker đang mở, lượt chạy tiếp trên model dự phòng đã khai, trong cùng lượt.
3. Lớp provider không làm mất gì của luồng OpenAI hiện có: protocol native, transcript chỉ nối thêm, prompt cache,
   sandbox hosted, trace, rate limiter TPM dùng chung.

## Ngoài phạm vi

- Khóa riêng của từng org (BYOK) và model khả dụng theo org: Spec 121.
- Đo token/chi phí theo provider, giới hạn chi phí: Spec 122.
- Bộ eval chặn merge và so điểm giữa provider (C1 "điểm lệch ≤ 5"): Spec 123.
- Rerank của `knowledge_search` vẫn chỉ dùng OpenAI (khi lỗi đã tự rơi về thứ tự RRF).
- Model tự host trên GPU AWS: endpoint tương thích đã sẵn; dựng hạ tầng thuộc bước AWS.
- Computer use: bước 5 dùng `ModelBinding.computer_tool` và `register_tool_mapper` của spec này để map tool của mình.

## Thiết kế

```mermaid
flowchart LR
    port[OpenAIModelPort] --> chain[Chuỗi model: chính + dự phòng]
    chain --> breaker{Circuit breaker theo route và khóa}
    breaker --> router[ProviderRouter]
    router --> oa[OpenAI Responses SDK]
    router --> an[AnthropicMessagesClient]
    router --> cc[OpenAIChatClient]
    an --> anapi[(Anthropic Messages API)]
    cc --> ccapi[(Endpoint Chat Completions)]
    oa --> oaapi[(OpenAI Responses API)]
    an -. ProviderResponse dạng Responses .-> port
    cc -. ProviderResponse dạng Responses .-> port
    oa -. Response .-> port
```

### §1 Định dạng nội bộ

Định dạng nội bộ vẫn là item của OpenAI Responses API (input, output, tool, `tool_choice`, usage). Mỗi provider khác có
một facade cùng mặt `.responses.create/parse/stream` và thuộc tính `provider`, trả `ProviderResponse` cùng hình dạng
(`backend/harness/runtime/providers/shapes.py`): output không có id, usage có input gồm cả token cache đọc/ghi,
`output_text`, `output_parsed` và `cai_replay` (đoạn transcript dạng native của provider). Lý do chọn: ADR 022.

### §2 Catalog model (`configs/models.json`)

- `provider`: `openai | anthropic | openai_compatible`.
- `endpoint`: tên một mục trong `endpoints` (bắt buộc khi và chỉ khi `openai_compatible`). Mỗi endpoint có `base_url`
  (`http(s)://`), `api` (`chat_completions`), `api_key_env` (tên biến môi trường, không chứa khóa) và `note`.
- `fallbacks`: danh sách tham chiếu model theo thứ tự thử; không trùng, không trỏ chính nó, phải tồn tại
  (`load_catalog` kiểm khi nạp).
- `computer_tool`: `native | functions` cho bước 5.
- Field mới bị bỏ khỏi bản serialize khi trống, nên digest của snapshot đã ghim không đổi. Snapshot ghim cả model dự
  phòng (`backend/agents/snapshot.py`).
- Catalog hiện có: `model-claude-opus` (`claude-opus-5-5`), `model-claude-sonnet` (`claude-sonnet-5-5`),
  `model-claude-haiku` (`claude-haiku-5-5`), mỗi model 1M token context, input tối đa 872k. Mặc định: model `luna` dự
  phòng sang Sonnet, model `terra` dự phòng sang Opus.

### §3 Adapter Anthropic (`providers/anthropic_messages.py`)

- Luôn stream (`client.beta.messages.stream`), kể cả `create`, để tránh timeout của request dài.
- `instructions` thành `system` có `cache_control`; tối đa 2 breakpoint trong message lấy từ breakpoint của transcript
  (Spec 041), cộng `cache_control` tự động ở top level.
- Chỉ dẫn bước (`developer`) thành message `system` giữa hội thoại ở chỗ API nhận (sau lượt user, cuối hoặc trước
  assistant); chỗ khác thành text `<system-reminder>` trong lượt user.
- `function_call`/`function_call_output` thành `tool_use`/`tool_result` theo cặp; kết quả mồ côi thành text. Ảnh thành
  base64 (jpeg, png, gif, webp).
- Thinking `adaptive` (hiển thị tóm tắt hoặc ẩn), `block_binding.prefix_mismatch_behavior: drop_block` (beta
  `thinking-binding-controls-2026-08-01`) để khối thinking cũ không làm hỏng request khi Spec 041 viết lại transcript.
  Chữ ký thinking không hợp lệ: bỏ toàn bộ thinking cũ và gửi lại đúng một lần.
- Từ chối an toàn được fallback phía server (`fallbacks: "default"`, beta `server-side-fallback-2026-07-01`); nếu vẫn
  từ chối, adapter ném `ModelRefused(category)` và port trả `FailureOutcome("model_refused")`.
- `reasoning.effort` thành `output_config.effort` (`minimal` → `low`). `tool_choice` luôn là `auto` vì Opus/Sonnet 5.5
  trả 400 khi ép tool; port ghi ràng buộc vào chỉ dẫn bước (§6).
- Structured output: `output_config.format` json_schema từ `anthropic.transform_schema`, parse dung sai; model không
  nhận thì chuyển sang schema trong prompt.
- Tính năng bị từ chối (400 nêu rõ field) được tắt theo model và gửi lại: `system_role`, `eager_streaming`, `strict`,
  `binding`, `fallbacks`, `effort`, `thinking`, `auto_cache`, `format`.
- `stop_reason: max_tokens` bỏ `tool_use` bị cắt dở.
- Tool hosted (code interpreter, computer…) cần một mapper đăng ký qua `register_tool_mapper`; không có thì
  `ProviderCapabilityError`.

### §4 Adapter Chat Completions (`providers/openai_chat.py`)

- System đầu tiên; chỉ dẫn bước thành `<system-reminder>` trong lượt user (chat template của model mở chỉ nhận system ở
  đầu); `tool_calls` và message `tool`; gộp lượt user liền nhau; `stream_options.include_usage`.
- `allowed_tools` thành `required` (tập con ghi vào chỉ dẫn bước); `finish_reason: length` bỏ tool call dở.
- Tham số server không nhận được tắt theo model và gửi lại: `stream_options`, `strict`, `tool_choice`,
  `parallel_tool_calls`, `reasoning_effort`, `response_format`, ảnh.
- Reasoning của model mở (`reasoning_content` hoặc `reasoning`) thành item reasoning tóm tắt.

### §5 Router và lời gọi phụ (`providers/router.py`, `harness/coordination/runner.py`)

- `ProviderRouter` giữ một facade cho mỗi (provider, endpoint, ảnh), bọc trace (span `anthropic.responses`,
  `openai_compatible.responses`; OpenAI giữ `openai.responses`).
- Worker bật Anthropic chỉ khi có `ANTHROPIC_API_KEY`; endpoint lấy khóa từ biến môi trường đã khai. Model không có
  provider trên worker thì không nằm trong chuỗi.
- Bộ duyệt tự động (approval classifier) và bộ tóm tắt lịch sử dùng `FailoverClient`: dự phòng theo từng lần gọi.

### §6 Dự phòng trong lượt (`backend/harness/runtime/openai_model.py`)

- Chuỗi = `[model chính, *fallbacks]`, lọc theo `router.available`. Protocol `decision` và lượt có sandbox hosted chỉ
  chạy OpenAI; không có OpenAI thì `FailureOutcome("model_unavailable")` nêu rõ lý do.
- Chuyển sang model kế khi gặp `ProviderUnavailable` (hết retry của Spec 051, hoặc mạch mở giữa lượt) hoặc
  `ProviderUnusable` (401/402/403, quota, model không tồn tại) và còn model dự phòng. Lỗi request xác định (400 khác)
  không chuyển. Model cuối luôn được gọi kể cả khi mạch mở.
- Từ chối của model không chuyển provider (chuyển chỉ để lách từ chối là sai mục đích an toàn).
- Run ở lại model đã chuyển: transcript ghi `model` (OpenAI giữ tên model như cũ, provider khác ghi `route_key`) và lượt
  sau đưa model đó lên đầu, nên input chỉ nối thêm và prompt cache, chữ ký thinking của lượt trước còn hiệu lực.
- Provider không ép được `tool_choice` nhận thêm một câu ràng buộc trong chỉ dẫn bước.
- Trace bước `model.failover` với `from`, `error`, `to`.

### §7 Circuit breaker (`providers/circuit.py`)

- Khóa mạch: `route_key@credential` (`openai/gpt-5.6-luna@deployment`); BYOK của Spec 121 dùng credential riêng.
- 4 lỗi tạm thời trong 60 giây mở mạch 30 giây; lỗi không dùng được mở 300 giây. Nửa mở cho đúng một lần thử; thử lỗi
  thì thời gian mở gấp đôi, trần 300 giây. Port luôn giải phóng lượt thử (`release`) trong `finally`.
- Trạng thái trong process (mỗi worker một bản). Đủ cho một worker; khi chạy nhiều worker, mỗi worker tự mở mạch sau 4
  lỗi, chấp nhận được vì lượt thử thêm chỉ là vài request.

### §8 Header rate limit và fixture

- Header `anthropic-ratelimit-tokens-*` (reset dạng RFC 3339) nạp vào bucket TPM dùng chung như header OpenAI.
- Test dùng SDK thật trên mock transport với fixture SSE viết tay theo tài liệu wire format
  (`backend/tests/fixtures/providers/`). `scripts.record_provider_fixtures` ghi lại fixture từ API thật khi có khóa;
  `tests/unit/test_provider_recorded.py` kiểm hợp đồng trên mọi file đã ghi.

## Mã lỗi mới

| Mã | Khi nào | Hiển thị |
|---|---|---|
| `model_refused` | Model từ chối vì an toàn sau fallback phía server | i18n `failureCode.model_refused` |
| `model_unavailable` | Model chính không có provider trên worker, hoặc lượt cần OpenAI mà không có | i18n `failureCode.model_unavailable` |

## Acceptance criteria

1. Một agent khai model Claude chạy lượt native (tool batch, final answer) qua SDK `anthropic` thật trên fixture.
2. OpenAI lỗi kết nối hết 3 lần thử → lượt hoàn tất trên Claude; transcript ghi `anthropic/claude-sonnet-5-5`; lượt sau
   chỉ nối thêm vào request trước.
3. Khóa OpenAI sai (401) → chuyển ngay, không thử lại, mạch của khóa đó mở.
4. Mạch mở (do run khác) → lượt bỏ qua model chính hoặc chuyển trước khi hết retry.
5. Không có model dự phòng dùng được → `PROVIDER_BACKOFF` như Spec 051.
6. Protocol `decision` không chuyển sang Claude. Từ chối của Claude là kết quả của lượt.
7. Endpoint Chat Completions: tool call, stream, usage, tham số không nhận được tắt theo model.
8. Snapshot cũ không đổi digest; catalog từ chối tham chiếu treo.

## Verification

Đã chạy trong cloud (không có khóa thật):

- `uv run pytest tests/unit/test_provider_anthropic.py tests/unit/test_provider_chat.py tests/unit/test_provider_router.py
  tests/unit/test_model_failover.py tests/unit/test_provider_recorded.py` — xanh (tiêu chí 1–8).
- Diễn tập trên trình duyệt: `npm run test:e2e:failover` (`tests/e2e-failover/provider-failover.spec.ts`, provider giả
  `tools/e2e/fake_providers.py`): OpenAI từ chối khóa → một request OpenAI, Claude trả lời, người dùng thấy câu trả lời;
  tin nhắn sau trong cùng hội thoại không gọi lại OpenAI (mạch mở). Xanh 21/10/2026.
- Bộ đầy đủ trước merge: `npm run build`, `npm test` (912), `npm run test:api` (2582), `npm run test:db` — xanh trừ
  `test_queue.py::test_parallel_claims_never_exceed_cap` và `test_debate_flow.py::test_tree_budget_mid_debate…`, cùng
  lỗi trên `main` (đã kiểm trên worktree `main`).

Chờ khóa (owner-actions bước 4): ghi fixture thật bằng `uv run --env-file ../.env --directory backend python -m
scripts.record_provider_fixtures --provider anthropic`, chạy một run thật trên Claude và một lần diễn tập dự phòng.

## Nguồn

- Anthropic Messages streaming: https://platform.claude.com/docs/en/build-with-claude/streaming (tra 21/10/2026).
- Anthropic rate limit và header `anthropic-ratelimit-*`: https://platform.claude.com/docs/en/api/rate-limits.
- Anthropic models (Opus/Sonnet/Haiku 5.5, context 1M): https://platform.claude.com/docs/en/about-claude/models/overview.
- OpenAI Chat Completions streaming: https://platform.openai.com/docs/api-reference/chat-streaming.
- OpenAI Agents SDK, model không phải OpenAI qua `OpenAIChatCompletionsModel` "because many LLM providers still do not
  support the Responses API": https://openai.github.io/openai-agents-python/models/.
- LiteLLM Router: retry rồi fallback theo thứ tự, cooldown theo deployment sau `allowed_fails`, cooldown ngay với
  401/404: https://docs.litellm.ai/docs/routing.
- Circuit breaker: https://martinfowler.com/bliki/CircuitBreaker.html.

## Kết quả review

Điền khi merge.
