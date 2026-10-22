# SPEC 125 — Run dài: stream mọi lượt, output bị cắt, timeout và failover, resume sau crash, ngân sách

- Trạng thái: **Approved** — quyết định dưới sự phê duyệt thường trực của owner ngày 21/10/2026 ("Approve everything for
  me while executing the plan"); đã viết code.
- Issue/PR: PR của nhánh `claude/project-thread-jwvgsh` (bước 4 vòng 1, PR 6)
- Owner và nhóm phối hợp: AI/BE (model port, harness), DEVOPS (Terraform), TESTING
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026
- Bước trong kế hoạch: bước 4 "Models and agent runtime" của `/mnt/project-files/plans/cai-production-plan.md`, mục 7
  "Long runs: queue retries, idempotent resume, timeouts; kiểm lại các trần hiện tại (16 lượt model mỗi run, 48 mỗi cây,
  ngân sách token và thời gian) còn hợp lý với hai provider".
- Nền: [Spec 036](036-run-budgets.md) (ngân sách), [Spec 044](044-lease-fencing.md) (lease, fencing),
  [Spec 046](046-append-only-model-input.md) (transcript chỉ nối thêm), [Spec 051](051-transient-model-errors.md) (lỗi
  tạm thời), [Spec 120](120-provider-layer-and-failover.md) §6 (failover).

Đường dẫn code tính từ gốc repo.

## Mục tiêu

1. Lượt model dài (output dài, suy nghĩ lâu) không chết vì hết thời gian của một request.
2. Output chạm trần token của lượt: model biết đúng lý do và viết ngắn lại; lời gọi dở dang không bao giờ chạy.
3. Provider im lặng: lượt chuyển sang model dự phòng ngay, không đốt thời gian của cây vào các lần chờ vô ích.
4. Worker chết giữa chừng sau khi run đã chuyển provider: cùng run chạy tiếp từ checkpoint trên model đang dùng, effect
   không chạy hai lần.
5. Deployment AWS khởi động được api và worker (thông số bắt buộc có giá trị).
6. Kiểm lại các trần ngân sách khi có hai provider.

## Ngoài phạm vi

- Background mode của OpenAI Responses (gửi request rồi poll): chỉ cần khi một lượt dài hơn nhiều phút; stream đã đủ
  cho lượt hiện nay (§2). Xem "Còn mở".
- Ngân sách theo agent cho agent computer: bước 5 (Spec 170 §13, PR #272), xem §6.
- Nhiều hơn một lần sửa cho output bị cắt (vẫn một lần sửa như mọi output sai, Spec 009).

## Hiện trạng trước Spec 125

Phần bền của run dài đã có và không đổi:

- Hàng đợi: lease có fencing token (Spec 044), `attempts` với backoff, dead letter sau `max_attempts`; reclaim lease hết
  hạn hẹn resume cùng run (`resume_from_checkpoint`), `Worker.resume_interrupted_runs` chạy tiếp từ checkpoint.
- Effect có `effect_key`: effect đang `executing` khi tiến trình chết thành `unconfirmed` lúc resume, không gọi lại.
- Lỗi tạm thời trong lượt (Spec 051): tối đa 3 lần gọi, tổng chờ 60 giây, rồi chờ ngoài lượt 30, 30, 30 giây.
- Failover (Spec 120 §6): hết retry hoặc khóa/model không dùng được → model kế tiếp của chuỗi; transcript ghi `model`
  nên lượt sau của run ở lại model dự phòng.

Các lỗ hổng tìm thấy khi rà (22/10/2026):

| # | Lỗ hổng | Hệ quả |
| --- | --- | --- |
| a | Terraform không đặt 5 thông số bắt buộc của api/worker (`positive_number` không có mặc định) | worker và api không khởi động trên AWS |
| b | Lượt OpenAI không có sink/tóm tắt suy nghĩ gọi `responses.create` không stream; `CAI_MODEL_TIMEOUT_SECONDS=120` là tổng thời gian của request | output dài hoặc suy nghĩ lâu hơn 120 giây luôn lỗi timeout |
| c | Output chạm `max_output_tokens` (4000, tính cả token suy nghĩ) không được nhận ra; với stream, SDK OpenAI còn raise `RuntimeError` vì không có `response.completed` | model nhận lỗi "arguments không phải JSON" hoặc "không có lời gọi function", sửa bằng cách lặp lại đúng lời gọi dài đó |
| d | Model chính im lặng: thử lại cùng model 3 lần × timeout trước khi chuyển | tới 6 phút của trần 15 phút mỗi cây cho một lượt |
| e | Chưa có test resume sau crash khi run đã ở model dự phòng | — |

## Kiến trúc

```mermaid
flowchart TB
  W[Worker: lượt model của run] --> R{Chuỗi model}
  R -->|model chính| O[OpenAI Responses, luôn stream]
  O -->|event tới đều| OK[Response]
  O -->|im lặng quá timeout| T[APITimeoutError]
  T -->|còn model dự phòng| C[Claude, Messages stream]
  T -->|không còn| RT[Thử lại, rồi chờ ngoài lượt]
  C --> OK
  OK --> X{Bị cắt ở trần token}
  X -->|có| F[Failure: output bị cắt, nói rõ trần]
  F --> G[Graph: một lần sửa, model viết ngắn lại]
  X -->|không| P[Parse lời gọi function]
  P --> CP[Checkpoint, transcript ghi model đang dùng]
  CP -.->|tiến trình chết| L[Lease hết hạn, reclaim]
  L --> RS[Resume cùng run từ checkpoint]
  RS -->|transcript ghi Claude| C
```

## §1. Thông số bắt buộc trên AWS

`infra/terraform/modules/platform/services.tf` (`app_environment`, dùng cho api, worker và task admin) đặt:

| Biến | Giá trị | Lý do |
| --- | --- | --- |
| `CAI_WORKER_POLL_SECONDS` | 1 | như `.env.example` |
| `CAI_MODEL_TIMEOUT_SECONDS` | 120 | từ Spec 125 là thời gian im lặng tối đa giữa hai event của stream (§2) |
| `CAI_MODEL_MAX_OUTPUT_TOKENS` | 25000 | OpenAI khuyên dành ít nhất 25.000 token cho suy nghĩ và output khi bắt đầu với model suy nghĩ; 4000 dễ bị cắt (§3) |
| `CAI_APPROVAL_TTL_HOURS` | 24 | như `.env.example` |
| `CAI_OUTBOX_DISPATCH_BATCH` | 100 | như `.env.example` |

`var.app_environment` của môi trường vẫn ghi đè được. `.env.example` và `docker-compose.container-local.yml` đổi trần
output từ 4000 lên 25000 cho cùng lý do; `.env` của máy đang chạy không đổi. Trần output vẫn là phần đặt chỗ trong bucket
TPM mỗi lời gọi (Spec 051 §5): đặt chỗ lớn hơn chỉ giảm số lượt song song khi gần trần TPM, tiền tính theo usage thật.

Test `backend/tests/unit/test_aws_runtime_settings.py` đọc mọi `positive_number("X")` không có `default` trong code
backend và kiểm X có trong `common_environment` hoặc `app_environment` của Terraform, nên thông số bắt buộc mới không
lọt khỏi deployment.

## §2. Mọi lượt OpenAI đều stream

`OpenAIModelPort._invoke` luôn gọi `responses.stream` (trước đây chỉ stream khi có sink câu trả lời hoặc tóm tắt suy
nghĩ). Timeout của SDK (`timeout=CAI_MODEL_TIMEOUT_SECONDS`) với stream là thời gian chờ mỗi lần đọc, nên một lượt chạy
bao lâu cũng được miễn là provider còn gửi event. Đây cũng là khuyến nghị của Anthropic cho request dài (adapter Claude
đã luôn stream từ Spec 120). Kết quả trả về vẫn là response cuối như `responses.create`/`parse`.

Lời gọi phụ (bộ duyệt tự động, tóm tắt hội thoại, rerank) giữ nguyên: request ngắn, timeout là tổng thời gian.

## §3. Output bị cắt

- Nhận ra: Responses API `status = incomplete` với `incomplete_details.reason = max_output_tokens`; adapter Claude và
  Chat Completions `stop_reason` `max_tokens`/`length` (`output_truncated` trong `backend/harness/runtime/openai_model.py`).
- Stream kết thúc bằng `response.incomplete` (không có `response.completed`): `_stream` trả response của event đó thay
  vì gọi `get_final_response` (SDK raise `RuntimeError`).
- Lượt bị cắt mà không parse được lời gọi → `failure/model_output_invalid` với câu `model.output_truncated` (nêu trần
  token của lượt, gợi ý chia việc, lưu nội dung dài thành file nếu agent có tool lưu file, hoặc tóm tắt). Graph trả câu
  này cho model sửa một lần như mọi output sai (tính vào ngân sách). Lời gọi dở dang vẫn nằm trong transcript và nhận
  `not_executed` ở lượt sau; không có lời gọi nào chạy. Log worker ghi `output_truncated`.
- Lượt bị cắt mà các lời gọi đã đủ (ví dụ cắt sau lời gọi cuối) vẫn chạy như thường.

## §4. Timeout → failover ngay

Lần thử trên model còn model dự phòng mà lỗi là `APITimeoutError` (provider im lặng quá `CAI_MODEL_TIMEOUT_SECONDS`) →
chuyển model ngay (`ProviderUnavailable`, trace `model.failover`), không thử lại cùng model. Lỗi kết nối, 429 và 5xx vẫn
thử lại trong lượt như Spec 051 (thường hết nhanh); model cuối của chuỗi vẫn thử lại rồi chờ ngoài lượt. Timeout hoặc
hết retry có thể đến giữa stream, nên khi chuyển model vì hai lỗi này, sink câu trả lời bỏ phần model trước đã phát để
model dự phòng stream lại từ đầu. Khóa/model không dùng được lỗi ngay ở request, chưa phát gì, nên không đụng tới sink.

Mạch (circuit breaker) vẫn ghi lỗi tạm thời này; với timeout 120 giây, mạch 4 lỗi trong 60 giây (Spec 120) gần như không
mở vì timeout, nên chuyển ngay theo từng lượt là cách chặn thời gian chờ.

## §5. Resume sau crash trên model dự phòng

Không đổi code: transcript trong checkpoint ghi `model`, `_routes` đưa model đó lên đầu chuỗi. Test DB
`backend/tests/integration/test_failover_resume_flow.py` chạy port thật trên router thật (OpenAI giả luôn timeout, SDK
`anthropic` thật trên SSE dựng theo wire format): agent đề xuất effect ghi trên Claude, người duyệt, effect chạy, tiến
trình chết khi lượt kế tiếp đang gọi Claude; lease hết hạn, reclaim, resume. Kết quả:

- lượt chạy lại trên Claude ngay, không gọi lại OpenAI; request giống hệt request bị gián đoạn trừ dòng ngân sách cây;
  input chỉ nối thêm so với lượt trước (prompt cache, chữ ký thinking còn hiệu lực);
- tool ghi chạy đúng một lần, run `succeeded`, request một run.

Lượt bị gián đoạn vẫn tính một lượt vào ngân sách cây (bền trên PostgreSQL; provider có thể đã tính tiền) dù checkpoint
của run chưa ghi lượt đó; thời gian từ lúc chết tới lúc resume cũng tính vào trần thời gian của cây (Spec 036 §4: đếm dư,
không đếm thiếu).

## §6. Ngân sách với hai provider

| Trần | Giá trị | Kết luận |
| --- | --- | --- |
| Lượt model mỗi run | 16 | Giữ. Failover và retry nằm trong một lượt, không tốn thêm lượt; OpenAI Agents SDK mặc định 10 lượt, LangGraph 25 bước |
| Lượt model mỗi cây | 48 | Giữ (run gốc + vài run con) |
| Token mỗi run / cây | 400.000 / 1.200.000 | Giữ; Claude và OpenAI đếm token gần nhau, giá khác nhau đã có trần chi tiêu tháng (Spec 122) |
| Thời gian mỗi cây | 900 giây | Giữ; §4 bỏ phần chờ vô ích lớn nhất (tới 6 phút cho một lượt khi model chính im lặng) |
| Output mỗi lượt | 4000 → 25000 | Nâng (§1, §3) |

Các trần này hợp với agent chat và agent marketing hiện nay. Agent computer (bước 5) thì không: mỗi
hành động trên trình duyệt thường là một lượt model, bước 5 đặt trần 300 hành động mỗi run, benchmark OSWorld cần 30 tới
vài trăm bước cho một việc. Với 16 lượt mỗi run và 48 mỗi cây, agent computer dừng sau khoảng 16 hành động.

Bước 5 làm phần này trong PR #272 (Spec 170 §13, chưa merge): agent có tool
`browser`/`computer` mặc định 80 lượt, 2.000.000 token một run; `budget` của agent trong Template nâng hoặc hạ trần
một run tới trần platform 120 lượt, 3.000.000 token (`CAI_AGENT_MAX_MODEL_STEPS_CEILING`,
`CAI_AGENT_MAX_TOKENS_CEILING`); cây run nới theo agent rộng nhất, tối đa 3600 giây
(`CAI_AGENT_MAX_SECONDS_CEILING`). Agent khác giữ trần ở bảng trên. PR này không đổi trần lượt, token, thời gian.

## Quyết định (dưới phê duyệt thường trực 21/10/2026)

1. Stream mọi lượt OpenAI; timeout model là thời gian im lặng tối đa của stream.
2. Output bị cắt đi đường sửa một lần với câu nói rõ trần token; không thêm lần sửa.
3. Timeout trên model còn dự phòng → chuyển ngay; lỗi tạm thời khác giữ Spec 051.
4. Trần output mặc định 25000 (theo khuyến nghị của OpenAI cho model suy nghĩ) ở AWS và `.env.example`.
5. Giữ trần lượt, token, thời gian; ngân sách theo agent cho agent computer thuộc bước 5 (Spec 170 §13).

## Tiêu chí chấp nhận

1. Lượt OpenAI không có sink vẫn gọi `responses.stream` với timeout của port.
2. Stream kết thúc bằng `response.incomplete` (SDK `openai` thật trên fixture SSE) → failure nêu trần token, log
   `output_truncated`, lời gọi dở dang không được đánh dấu đã xử lý.
3. Claude dừng với `stop_reason: max_tokens` → cùng failure.
4. Model chính timeout, còn Claude → một lần gọi OpenAI rồi chuyển; không còn dự phòng → 3 lần thử rồi chờ ngoài lượt.
5. Terraform đặt mọi thông số bắt buộc của backend.
6. Test DB §5 xanh.

## Verification

- `uv run --directory backend pytest tests/unit/test_long_runs.py tests/unit/test_aws_runtime_settings.py`
- `uv run --directory backend pytest tests/integration/test_failover_resume_flow.py` (PostgreSQL)
- Bộ suite đầy đủ trước merge trên máy của owner (luật 22/10/2026: không chạy GitHub Actions).
- Chưa kiểm được với provider thật: stream dài thật, `response.incomplete` thật và timeout thật cần khóa của owner (owner
  actions bước 4, mục 7).

## Còn mở

- Background mode của OpenAI cho lượt dài nhiều phút (poll `responses.retrieve`), nếu đo thấy stream bị ngắt.
- Đo tỉ lệ lượt bị cắt (`output_truncated`) và output thật mỗi lượt từ báo cáo usage để chỉnh trần 25000.

## Nguồn

- OpenAI, Reasoning models (tra 22/10/2026): `max_output_tokens` tính cả token suy nghĩ; chạm trần → `status:
  incomplete`, `incomplete_details.reason: max_output_tokens`, có thể trước mọi output thấy được; khuyên dành ít nhất
  25.000 token khi bắt đầu. https://developers.openai.com/api/docs/guides/reasoning
- OpenAI, Background mode: request dài chạy nền rồi poll. https://developers.openai.com/api/docs/guides/background
- Anthropic, Errors: dùng streaming Messages API hoặc Message Batches cho request dài, nhất là trên 10 phút.
  https://platform.claude.com/docs/en/api/errors
- OpenAI Agents SDK, `DEFAULT_MAX_TURNS = 10`.
  https://github.com/openai/openai-agents-python/blob/main/src/agents/run_config.py
- LangGraph, giới hạn đệ quy mặc định 25 bước. https://docs.langchain.com/oss/python/langgraph/GRAPH_RECURSION_LIMIT
- OSWorld: khoảng 30 bước mỗi việc ở bản 1.0, 300–500 bước ở bản 2.0 (Snorkel AI, 2026).
- Anthropic Engineering, "Effective harnesses for long-running agents": chia việc dài thành nhiều phiên có trạng thái
  bền. https://www.anthropic.com/engineering/effective-harnesses-for-long-running-agents
- SDK `openai` 3.14.1 (`lib/streaming/responses/_responses.py`): `get_final_response` chỉ có khi nhận
  `response.completed`.
