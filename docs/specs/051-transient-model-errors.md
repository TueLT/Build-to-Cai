# SPEC 051 — Lỗi tạm thời của provider model: retry, chờ rồi chạy tiếp cùng run, giới hạn TPM dùng chung

- Trạng thái: **Implemented — cài đặt theo yêu cầu Project Lead ngày 03/10/2026 (mọi câu hỏi mở đã chốt); chưa đo live
  (LangSmith, kịch bản GSM).**
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công.
- Người/ngày phê duyệt: chưa có.
- Nguồn: [review chất lượng câu trả lời 02/10/2026](../reviews/agent-answer-quality-2026-10-02.md) Q-02 (và phần làm lại
  của Q-04). Hướng đã chọn: phương án "3a" — phân loại lỗi tạm thời, retry theo Retry-After/backoff, hết retry thì **chờ**
  (không fail) và chạy tiếp **cùng run** từ checkpoint, thêm bộ giới hạn TPM dùng chung.
- Quyết định nền: [Spec 003](003-execution-state.md) §3 (resume cùng run), [Spec 029](029-parallel-workers-and-queue-status.md)
  (nhiều process worker), [Spec 036](036-run-budgets.md) (ngân sách, kết thúc mềm), [Spec 038](038-langsmith-tracing.md)
  (tracing), [Spec 044](044-lease-fencing.md) (fencing; §3 mục 8 = quyết định **Q5** 02/10/2026),
  [Spec 045](045-pause-and-redirect.md) (`wait_reason = paused`, resume cùng run), quyết định **Q1** 02/10/2026 trong
  [policy decisions](../decisions/policy-framework-decisions.md) (kết quả một phần thay cho `failed`).

## Hiện trạng

Đo 02/10/2026 trên trace LangSmith (Template demo, model `gpt-5.6-luna`, trần **500k token/phút**):

- 3 run con song song, mỗi request 50–60k token vào, chạm trần TPM. Run con kết thúc `model_call_failed` ở 4 kịch bản (S1:
  2 con, S9: 2, S8: 3, S11: 1). A01 giao lại từ đầu, mất các lời gọi tool đã xong. S1: run con fail tốn ~272k token vào
  (A03 lần 1 178k, A04 lần 1 94k) ≈ 14% yêu cầu; cộng lần giao kiểm lại (Q-01) ≈ 27% của 1,91M token vào là làm lại.
- S8: A01 fail `sandbox_unavailable` (APIConnectionError) ở bước tổng hợp **sau khi các con đã xong** → request `failed`,
  người dùng không nhận gì.
- Token đã cache vẫn tính đủ vào TPM, nên prompt cache (Spec 041/046) không giảm áp lực rate limit.

| Code | Hành vi |
| --- | --- |
| `backend/harness/coordination/runner.py:564` | Một client `OpenAI(api_key=OPENAI_API_KEY)` cho cả deployment, retry mặc định của SDK (2 lần, backoff ngắn). Tiền lệ tắt retry SDK: `backend/knowledge/retrieval.py:229` (`max_retries=0`). |
| `runner.py:260`, `runner.py:637`; `openai_model.py:417-423` | `CAI_MODEL_MAX_OUTPUT_TOKENS` (`.env.example:165` = 4000) gửi làm `max_output_tokens` mỗi request. |
| `backend/harness/runtime/openai_model.py:514-530` | **Mọi** exception provider → `FailureOutcome(code="model_call_failed", message=<tên class>)`. Gọi lại chỉ khi container sandbox hết hạn (một lần, `sandbox/runtime.py:135-140`) hoặc tham số `reasoning` bị từ chối (`_call`, `:352-376`). |
| `openai_model.py:393-400` | `sandbox.open` lỗi (gồm APIConnectionError khi tạo container/tải file) → `FailureOutcome("sandbox_unavailable")`, lượt không chạy. |
| `backend/harness/coordination/graphs.py:1812-1815` | Outcome `failure` (không phải lỗi output sửa được) → node `fail` → run `failed` với mã đó. |
| `orchestrator.py:764-765`, `:594` | Run con kết thúc → kết quả `failed` về run cha; run cha resume khi đủ kết quả và tự quyết (thường giao lại = run mới, làm lại từ đầu). |
| `orchestrator.py:668-690` | `_advance` chạy `graph.invoke(..., durability="sync")`; exception trên đường resume (`fail_on_error`) → `execution_failed` ngay (Q5). |
| `graphs.py:316-318`, `:453-460` | Ngân sách cây ghi nhận lượt ngay khi cho phép (trước lời gọi); lượt `finalize` lỗi → platform tự lập kết quả một phần (Spec 036 §3.3). |
| `worker.py:300-327` | Lượt lỗi/worker chết: nhả lease với `retry_after_seconds = retry_delay(attempts)` (`CAI_WORKER_RETRY_BACKOFF_SECONDS` 30/120/480), resume từ checkpoint (C-1); hết `CAI_WORKER_MAX_ATTEMPTS` → dead letter `failed`. |
| `worker.py:720-759`, `persistence/request_waits.py:257-278`, migration `0037_pause_and_redirect.py:23-24` | Spec 045: run `waiting_human/paused` được worker tiếp tục cùng run, dưới lease mới, kiểm lại `agent.execute`. `ck_runs_wait_reason`: `approval`, `access`, `input`, `paused`. |

## Ranh giới với Q5

Q5 (Spec 044 §3 mục 8): lỗi model/tool khi resume làm run `execution_failed` **ngay**, lỗi xác định không retry. Spec này
**không đổi Q5**; nó chỉ tách khỏi đường "fail ngay" các lỗi **tạm thời của provider** (lặp lại đúng request đó sau một lúc
sẽ thành công). Lỗi tạm thời được xử lý trong model port và thành một **wait** bình thường của graph, không bao giờ thành
exception tới `_advance`, nên nhánh `fail_on_error` giữ nguyên. Mọi lỗi khác vẫn fail ngay như hiện nay.

## Đề xuất

### 1. Phân loại lỗi ở ranh giới model port

Module mới `harness/runtime/provider_errors.py`, dùng cho lời gọi Responses **và** `sandbox.open`/`recover`:

| Lớp | Lỗi | Xử lý |
| --- | --- | --- |
| Tạm thời | 429 rate limit (trừ `insufficient_quota`); 500/502/503/504, 529/overloaded; timeout; `APIConnectionError` (kể cả khi tạo container/tải file sandbox) | §2–§4 |
| Xác định | 400 invalid request, 401/403, 404, 422, 429 `insufficient_quota`, context quá dài, lỗi schema, policy refusal, lỗi cấu hình | Fail ngay như hiện nay và Q5 (`model_call_failed`/`sandbox_unavailable`) |

`FailureOutcome.message` thêm HTTP status và mã lỗi provider (không kèm nội dung request/response). Lỗi không phân loại
được = xác định (fail closed).

### 2. Retry trong lượt

- Client model tạo với `max_retries=0`; port tự retry để tránh nhân retry (SDK × port) và để retry hiện trong trace.
- Chờ `retry-after-ms`/`retry-after` của provider (không có thì backoff mũ) **cộng jitter ngẫu nhiên**; dừng khi hết số lần
  hoặc tổng thời gian chờ của lượt. **Project Lead chốt 03/10/2026:** tối đa **3 lần gọi** mỗi lượt (tính cả lần đầu), tổng
  chờ trong lượt tối đa **60 giây**. Env (ADR 007, validate lúc khởi động, sai thì API/worker không chạy):
  `CAI_MODEL_TRANSIENT_MAX_ATTEMPTS=3` và `CAI_MODEL_TRANSIENT_MAX_WAIT_SECONDS=60` (≤ `CAI_RUN_TREE_MAX_SECONDS`). Retry-After
  lớn hơn phần chờ còn lại của lượt → không chờ trong lượt, đi thẳng §3.
- Thời gian chờ nằm trong khoảng `_advance` nên **tính vào thời gian cây** (Spec 036 §4); **không tính lượt model**: lượt
  retry thành công là một lượt. Usage chỉ ghi cho response thành công.
- Giữa hai lần thử: kiểm `PassFence.lost` (mất lease → `LeaseLost`, Spec 044 §3 mục 6) và cờ tạm dừng (có cờ → bỏ retry,
  node dừng `paused` như điểm an toàn trước lượt model của Spec 045).
- Stream (Spec 021): lần thử lỗi giữa stream phải báo sink bỏ phần đã phát trước khi gửi lại.

### 3. Hết retry trong lượt → run chờ provider, chạy tiếp cùng run

- Node model gọi `interrupt({"wait_reason": "provider_backoff", "retry_at": …})`; run thành `waiting_human` với
  `wait_reason = provider_backoff` (**Project Lead chốt 03/10/2026:** dùng lại `waiting_human`, không thêm trạng thái run),
  `wait_id = <run>:provider_backoff:<n>`, `runs.resume_after` (cột mới). Migration kế
  tiếp sau 0038 mở rộng `ck_runs_wait_reason` và thêm cột. `GRAPH_VERSION` giữ nguyên (không thêm node).
- `Worker.resume_backoff_runs` (như `resume_paused_runs`): run `provider_backoff` có `resume_after ≤ now()`, request gốc
  `active`, không cờ tạm dừng → `_in_pass` (lease + fencing token mới), kiểm lại `agent.execute`, `Coordinator.resume_backoff`
  (CAS `waiting_human/provider_backoff → running`, `Command(resume=…)` cùng thread). Node chạy lại từ đầu; checkpoint giữ
  mọi kết quả tool, transcript và kết quả con đã có → **không gọi lại tool đã xong, không giao lại**.
- `resume_after` = max(Retry-After cuối, phần tử thứ n của `CAI_MODEL_BACKOFF_SCHEDULE_SECONDS`) + jitter; số phần tử của
  lịch = số lần chờ tối đa. **Project Lead chốt 03/10/2026:** mặc định `CAI_MODEL_BACKOFF_SCHEDULE_SECONDS=30,30,30` (3 lần
  chờ, mỗi lần 30 giây). Hạn mức TPM của OpenAI tính theo cửa sổ một phút, nên chạy lại sau 30 giây vẫn có thể chạm trần
  lần nữa; thứ ngăn việc đó là bộ giới hạn §5 (lượt chạy lại chờ chỗ trong bucket trước khi gọi), không phải độ dài lịch.
  Run cha giữ `waiting_children` như với mọi run con chưa kết thúc. Cây ở điểm ổn định → lease
  nhả, request vẫn `active` và giữ slot hội thoại (như Spec 045). Thời gian chờ ngoài lượt **không** tính vào thời gian
  cây; lịch chờ là trần của nó.
- Lượt chạy lại **không được ghi nhận lượt cây lần hai** (lượt đã ghi ở `graphs.py:316-318` trước lời gọi lỗi): ghi
  idempotent theo (run, số lượt) hoặc hoàn lượt khi lời gọi lỗi tạm thời.
- Vì sao không dùng đường C-1 (exception → `_recover_locked` → `retry_from_checkpoint`): đường đó áp cả request (một con
  lỗi làm hỏng lượt của các nhánh khác), dùng lịch backoff của worker thay vì Retry-After, tính `attempts` tới dead letter
  (`failed` cả cây), và trên đường resume bị Q5 chặn. Interrupt + wait tái dùng cơ chế đã có của Spec 045.

### 4. Hết lịch chờ → kết thúc mềm nếu đã có gì, `failed` nếu chưa có gì

**Project Lead chốt 03/10/2026:** mã mới `provider_unavailable` được chấp nhận; đường kết quả một phần chỉ áp khi run **đã thu
được gì** (có ít nhất một kết quả tool, evidence hoặc kết quả con trong state).

- **Đã thu được gì** → thử **một lượt `finalize`** không tool, không sandbox (Spec 036 §3.2; vẫn qua bộ giới hạn §5). Lượt
  này thành công khi lỗi chỉ ở sandbox (trường hợp S8) → `finished_by = model`. Lượt này cũng lỗi → platform tự lập kết quả
  (§3.3, `finished_by = platform`: lý do + summary các nhánh con + số kết quả tool/nguồn đã có). Run `succeeded` +
  `partial.reason = provider_unavailable` (giá trị mới của `PartialResult.reason`/`RunPartialView`), limitation "Dịch vụ
  model tạm thời không phản hồi — đây là kết quả một phần." (Q1: kết quả một phần thay cho `failed`.)
- **Chưa thu được gì** (ví dụ run gốc lỗi ngay lượt đầu, chưa giao việc) → run `failed` với `failure.code =
  provider_unavailable` và message rõ ràng do platform sinh (catalog thông báo), ví dụ "Dịch vụ model không phản hồi sau
  nhiều lần thử; chưa có kết quả nào. Hãy gửi lại yêu cầu." Không gọi lượt `finalize` (không có gì để tổng hợp).
- Run con trả phần đã có về run cha như kết quả thường (Spec 036 §3.5); run con chưa có gì về cha như kết quả `failed` hiện
  nay (theo cùng quy tắc — xem câu hỏi mở 1). **Run gốc** (S8): kết quả con đã nằm trong checkpoint nên luôn đi đường kết
  quả một phần; request không kết thúc `failed` khi đã có kết quả con.

### 5. Bộ giới hạn TPM dùng chung

- **Project Lead chốt 03/10/2026:** một token bucket cho mỗi (API key, model), lưu ở **PostgreSQL**; **chưa chia phần theo
  org**. Hiện chỉ có một khóa deployment (`OPENAI_API_KEY`, `runner.py:564`) nên thực tế một bucket mỗi model. Bảng lưu ID
  cấu hình của khóa, không lưu khóa hay hash của khóa. PostgreSQL vì nhiều process worker (Spec 029) và nhiều thread
  dispatch trong một process (`CAI_DISPATCH_MAX_CONCURRENCY`); không thêm hạ tầng mới.
- Trước mỗi lời gọi: đặt chỗ `ước lượng token vào + max_output_tokens` bằng một `UPDATE … WHERE còn đủ … RETURNING` nguyên
  tử. Ước lượng token vào theo ký tự (Q-04 đo ~2,6 ký tự/token), làm tròn lên. Sau response: trả phần dư theo usage thật
  (token cache tính đủ). Lời gọi lỗi vẫn tính phần đã đặt (OpenAI tính cả request không thành công).
  *Cài đặt sau R-05 (04/10):* lời gọi sau của cùng transcript ước lượng từ `input_tokens` thật lần trước + phần mới; rerank,
  bộ duyệt tự động, bộ tóm tắt cũng đặt chỗ — xem `docs/implementation/platform-core.md` §44.
- Hiệu chỉnh từ header `x-ratelimit-limit-tokens`, `x-ratelimit-remaining-tokens`, `x-ratelimit-reset-tokens` của mọi
  response (cả 429): không bao giờ coi còn nhiều hơn provider báo. Trần từ env tùy chọn
  `CAI_MODEL_TPM_LIMITS` (`model=tokens`, validate): header chỉ hạ được trần này, không nâng quá — đặt thấp hơn trần thật
  để chừa chỗ cho token provider tự sinh trong một lượt (vòng lặp code interpreter) mà bước đặt chỗ không thấy trước;
  model không khai thì học từ header.
- Không đủ chỗ → **chờ** tới khi đủ (tính vào `CAI_MODEL_TRANSIENT_MAX_WAIT_SECONDS`, kiểm fence/cờ dừng khi chờ), quá hạn
  thì đi §3 như 429. Không fail vì thiếu chỗ.
- **Ưu tiên (Project Lead chốt 03/10/2026):** lượt tổng hợp của run gốc được ưu tiên hơn lời gọi của run con. Run gốc đang
  chờ chỗ thì ghi nhu cầu của nó vào bucket; đặt chỗ của run con chỉ được cấp từ phần còn lại sau khi trừ nhu cầu đó.
  Giữa các run con: thứ tự đến trước.
- `CAI_MODEL_MAX_OUTPUT_TOKENS` vào thẳng phần đặt chỗ: đặt lớn hơn nhu cầu thật làm giảm số lượt song song (cookbook
  OpenAI: hạ `max_tokens` về cỡ cần dùng). Báo cáo usage (Spec 036 §6) nên cho thấy output thật để chỉnh giá trị này.

### 6. Quan sát và giao diện

- LangSmith (Spec 038): mỗi lần thử là span con của lượt model (status, mã lỗi, Retry-After, thời gian chờ); chờ bucket là
  span `model.rate_wait`; chờ ngoài lượt là span `provider.wait` (như `human.wait`), lượt tiếp là segment
  `resume:provider_backoff`. Không lưu chi tiết debug ở DB (quy tắc không có trace store cục bộ).
- Bản ghi sản phẩm chỉ thêm con số: `run_usage.model_retries`, `run_usage.provider_wait_ms`; `failure`/`partial` như trên.
- API: `WaitReason` thêm `provider_backoff`; `RunView.resume_after`. OpenAPI/event schema/types FE sinh lại. Không thêm
  route, không thêm action quyền.
- Web (**Project Lead chốt 03/10/2026**): khi run đang chờ provider (`provider_backoff`) hoặc đang retry trong lượt, dòng
  trạng thái và timeline (Spec 025) hiện đúng chuỗi **"API status: down"** ở cả locale `vi` và `en` (không dịch). Giờ thử
  lại lấy từ field riêng `RunView.resume_after`, hiện cạnh chuỗi đó như phần tử riêng, không ghép vào chuỗi. Retry trong lượt
  (run vẫn `running`) cần event hoạt động mới (ví dụ `run.provider_retry`, bền qua outbox như Spec 025) để web biết.
  **Không** vào "Cần xử lý", không thông báo cho requester, không hiện nút Tiếp tục. Nơi đang coi mọi
  `waiting_human` là "chờ người" (Workspace, sidebar, lý do xếp hàng Spec 029 C) phải loại `provider_backoff`. Kết quả một
  phần có nhãn "Dừng sớm do dịch vụ model không phản hồi — kết quả một phần".

### 7. Tương tác với lease (Spec 044), tạm dừng (Spec 045), hủy

- Retry trong lượt giữ lease (heartbeat vẫn gia hạn); mất lease → `LeaseLost` ở lần kiểm kế tiếp, không thử thêm. Chờ
  ngoài lượt: lease đã nhả; worker resume dưới lượt mới với fencing token mới.
- Tạm dừng khi có run `provider_backoff`: run đó chuyển sang `paused` (CAS, tăng `wait_revision`) để nhận chỉ dẫn như mọi
  run dừng; tiếp tục thì lượt model chạy lại (vẫn qua §5). LangGraph khớp giá trị resume theo thứ tự `interrupt()` trong
  node: cài đặt phải bảo đảm nhánh `provider_backoff` và `paused` không nhận nhầm giá trị (như `configurable.pause_resume`).
- Hủy khi cây đang chờ provider (cây ổn định) → `cancel-waiting` hủy cả cây như Spec 030 B1.

## Chuẩn ngành (đã tra cứu)

- OpenAI [rate limits](https://developers.openai.com/api/docs/guides/rate-limits): gặp 429 chờ ít nhất Retry-After cộng
  độ trễ ngẫu nhiên nhỏ; header `x-ratelimit-remaining-tokens`, `x-ratelimit-reset-tokens`; TPM tính theo max(`max_tokens`,
  token ước lượng) nên `max_output_tokens` quá lớn đốt hạn mức; request không thành công vẫn tính vào hạn mức phút.
  [Cookbook](https://developers.openai.com/cookbook/examples/how_to_handle_rate_limits): chủ động điều tốc, hạ `max_tokens`.
- [openai-python](https://github.com/openai/openai-python): mặc định retry 2 lần, backoff mũ ngắn, retry 429/408/409/≥500/
  lỗi kết nối; `max_retries` cấu hình được. Anthropic [errors](https://platform.claude.com/docs/en/api/errors): SDK retry 2
  lần theo `retry-after`; 529 overloaded; tăng tải từ từ.
- LiteLLM [Router](https://docs.litellm.ai/docs/routing): định tuyến theo usage TPM/RPM, cooldown sau 429, số retry theo loại
  lỗi, fallback.
- Anthropic, hệ nghiên cứu nhiều agent (13/06/2025): "We can't just restart from the beginning… we built systems that can
  resume from where the agent was when the errors occurred"; retry + checkpoint định kỳ
  ([multi-agent research system](https://www.anthropic.com/engineering/multi-agent-research-system)).
- Temporal × OpenAI Agents SDK: lời gọi model là Activity, retry bền, không lặp lại khi replay
  ([announcement](https://temporal.io/blog/announcing-openai-agents-sdk-integration)).
- LangGraph durable execution: resume trên cùng thread; `RetryPolicy` có sẵn
  ([durable execution](https://docs.langchain.com/oss/python/langgraph/durable-execution),
  [fault tolerance](https://docs.langchain.com/oss/python/langgraph/fault-tolerance)). Không dùng `RetryPolicy` ở đây: port
  đã đổi exception thành outcome, và chạy lại node sẽ ghi nhận lượt cây lần hai; `retry_on` mặc định có bắt
  `openai.RateLimitError` không là điều **chưa kiểm**.

## Ngoài phạm vi

- Logic riêng của GSM hay Template nào (mọi thứ ở core, áp cho mọi agent); đổi Q5 hoặc đường C-1.
- Fallback sang model/provider khác; khóa API theo org (chưa có); chia phần bucket theo org (Project Lead chốt 03/10/2026:
  chưa làm); hủy lời gọi model đang chạy (Spec 045 câu hỏi mở 1).
- Giảm token vào (Q-04: metadata nguồn, corpus, thứ tự `STABLE_KEYS`) — hạng mục riêng.

## Phạm vi file/module

`backend/harness/runtime/{openai_model,provider_errors (mới),rate_limit (mới),budget,types}.py`,
`backend/harness/runtime/sandbox/runtime.py`, `backend/harness/coordination/{graphs,orchestrator,worker,runner}.py`,
`backend/persistence/{schema,request_waits,model_rate_limits (mới)}.py`, migration kế tiếp sau 0038,
`backend/observability/tracing.py`, `backend/api/{mappers.py,schemas/enums.py,schemas/views.py}`, catalog thông báo,
`contracts/`, `apps/web/src/{api,components/workspace,i18n}`, `.env.example`, `docs/implementation/platform-core.md`, test
liên quan.

## Acceptance criteria

1. Port, client giả ném 429 (Retry-After 2s) hai lần rồi thành công (lần gọi thứ 3): một outcome, chờ ≥ 2s + jitter mỗi lần
   (đồng hồ tiêm vào), usage ghi một lần, không tính thêm lượt model; client model có `max_retries=0`. Ném 3 lần → không gọi
   lần thứ 4, đi §3. Retry-After 90s → không chờ trong lượt (vượt 60 giây), đi §3 ngay.
2. 400, 401, 429 `insufficient_quota`, lỗi không phân loại: không retry, `model_call_failed` ngay; run con `failed` về run
   cha như hiện nay (Q5 không đổi).
3. PostgreSQL + model scripted ném lỗi tạm thời nhiều hơn số lần thử: run con `waiting_human/provider_backoff` có
   `resume_after` ≥ 30 giây sau (mặc định `30,30,30`); cây ổn định, lease NULL, run cha `waiting_children`. Sau
   `resume_after` worker tiếp tục **cùng `run_id`**; lời gọi tool trước lỗi **không** chạy lại (đếm lời gọi tool gateway),
   **không** có assignment mới, lượt cây không tính đôi. Tối đa 3 lần chờ.
4. Hết lịch chờ, run con đã có kết quả tool: `succeeded` + `partial.reason = provider_unavailable`; run cha chạy tiếp với kết
   quả đó. Run gốc chưa thu được gì (lỗi ngay lượt đầu): `failed`, `failure.code = provider_unavailable`, message của
   platform trong hội thoại; không gọi lượt `finalize`.
5. Kiểu S8: các con xong, `sandbox.open` của run gốc ném APIConnectionError liên tục → hết lịch → lượt `finalize` không
   sandbox trả lời (`finished_by = model`); model cũng lỗi → `finished_by = platform` có summary các con. Request **không**
   `failed`; hội thoại có message kèm nhãn kết quả một phần.
6. Bộ giới hạn: nhiều thread và hai process đặt chỗ trên một bucket trần L (đồng hồ giả): tổng đặt chỗ trong một cửa sổ
   ≤ L; bên thiếu chỗ chờ rồi chạy, không fail; header `remaining` thấp hơn sổ cục bộ thì sổ hạ theo. Run gốc và run con
   cùng chờ: run gốc được cấp chỗ trước dù đến sau.
7. Tạm dừng khi có run `provider_backoff` → run thành `paused`, tiếp tục kèm chỉ dẫn → chỉ dẫn có trong history; hủy khi
   cây chờ provider → cả cây `cancelled`.
   Mất lease khi đang chờ giữa hai lần thử → `LeaseLost`, không gửi lần thử kế tiếp.
8. Env thiếu → mặc định `3`, `60`, `30,30,30`; env sai (âm, không phải số, max wait > `CAI_RUN_TREE_MAX_SECONDS`, lịch
   rỗng, `CAI_MODEL_TPM_LIMITS` sai cú pháp) → không khởi động.
9. Web: run chờ provider hoặc đang retry trong lượt hiện đúng chuỗi "API status: down" ở cả `vi` và `en` (giờ thử lại từ
   `RunView.resume_after` là phần tử riêng); không có trong "Cần xử lý", không hiện nút Tiếp tục.

## Verification

**Dự kiến — chưa chạy test nào.**

- Unit: `backend/tests/unit/test_model_port.py` (phân loại, retry, Retry-After, `max_retries=0`),
  `test_answer_stream.py` (bỏ phần đã stream khi thử lại), `test_code_sandbox.py` (`sandbox.open` lỗi kết nối),
  `test_run_budgets.py` (`provider_unavailable`, lượt không tính đôi, thời gian), `test_pause_and_redirect.py`
  (`provider_backoff` → `paused`), `test_lease_fence.py` (mất lease giữa retry), `test_runtime_config.py` (env), test mới
  cho bộ giới hạn (đồng hồ giả).
- Integration (PostgreSQL): `test_worker_crash_resume.py`/`test_worker_hardening.py` (resume cùng run sau chờ, không dead
  letter), `test_pause_and_redirect_flow.py`, `test_run_budgets_flow.py` (kiểu S8), `test_parallel_workers_and_queue.py`
  (bucket qua nhiều process), `test_access_wait_on_postgres.py` (lỗi xác định vẫn `failed`), `test_migrations.py`.
- Web: `ConversationView.test.tsx`, `Sidebar.test.tsx`, `RunTimeline.test.tsx`. Lệnh: `npm run test:api`, `npm run db:up`
  + `npm run db:migrate` rồi `npm run test:db`, `npm test`, `npm run build`.
- Kiểm với model thật (cần Project Lead đồng ý vì tốn hạn mức): chạy lại S1/S8 và đối chiếu trace LangSmith — không còn
  `model_call_failed` do 429, không giao lại do rate limit.

## Câu hỏi mở

Không còn. Project Lead chốt 03/10/2026 (cùng tám câu của bản nháp, đã đưa vào §2–§6):

1. **Run con chưa thu được gì** khi hết lịch chờ: cùng quy tắc với run gốc — `failed`/`provider_unavailable` về run cha,
   cha tự quyết (có thể giao lại).
2. **"API status: down"** chỉ hiện khi run đã chuyển sang chờ (`provider_backoff`); retry trong lượt (tối đa 60 giây) không
   cần event hoạt động mới.

## Kết quả review

Chưa review.
