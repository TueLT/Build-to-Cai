# SPEC 038 — Tracing cây run lên LangSmith (PoC/demo)

- Trạng thái: **Draft** — chờ Project Lead duyệt.
- Quyết định của Project Lead:
  - Dùng **LangSmith cloud, region US** (`https://api.smith.langchain.com`) cho PoC/demo. Dữ liệu là mock tổng hợp. `production` vẫn tắt cho tới khi có chính sách dữ liệu.
  - Giữ nguyên mọi bản ghi sản phẩm/governance: `run_steps` (dòng hoạt động), checkpoint LangGraph, messages, `audit_events`, receipt, `sandbox_executions`. Đó là dữ liệu sản phẩm, không phải tracing.
  - Nhật ký gọi tool của MCP server fleet-db (`CAI_FLEET_DB_CALL_LOG`) **tự tắt khi bật tracing**, vẫn bật khi tracing tắt.
  - **Không thêm kho trace cục bộ nào**: prompt đầy đủ, response thô và payload chi tiết chỉ gửi tới LangSmith, không ghi vào Postgres hay file local.
- Nền: [Spec 013 §4](013-admin-dashboard.md) (chỗ nối tracing, link "Mở trace"), ADR 007 (cấu hình vận hành lấy từ environment), ADR 009 (LangSmith làm sau, cần spec riêng), [Spec 025](025-run-activity-timeline.md) (dòng hoạt động), [Spec 024](024-agent-code-sandbox.md) (sandbox).

## Mục tiêu

1. Bật `CAI_TRACING_ENABLED=true` ở `local`/`test`/`demo` để mỗi cây run (yêu cầu của người dùng và mọi agent con) thành **một trace** trên LangSmith. Trace gồm lượt model, lời gọi tool, lần chạy code, giao việc, lượt chờ người và quyết định duyệt.
2. Link "Mở trace" trên dashboard Quản trị (Spec 013) mở thẳng trace hoặc span của run.
3. Tracing không bao giờ làm hỏng hay làm chậm run. Secret không rời process.
4. Sau này đổi sang OpenTelemetry/Langfuse tự host chỉ cần thay một module exporter, không viết lại.

## Ngoài phạm vi

- Bật tracing ở `production` và chính sách dữ liệu/lưu giữ cho môi trường thật.
- Usage/cost trên dashboard cAI (LangSmith tự tính từ token usage), eval, dataset, prompt hub.
- Tracing tự động của LangChain/LangGraph theo từng node (xem §7 và Q38.1).
- Span cho process API (route, duyệt ghi DB). Trace chỉ phát từ worker, nơi graph chạy.
- Thay hay bớt bản ghi sản phẩm (`run_steps`, audit, checkpoint…).

## 1. Cấu hình (ADR 007, validate lúc khởi động)

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `CAI_TRACING_ENABLED` | `false` | `true` chỉ nhận ở `CAI_ENV` `local`/`test`/`demo`. Ở `production`, API và worker từ chối khởi động. Nhận `true\|false\|1\|0`, giá trị khác bị từ chối |
| `LANGSMITH_API_KEY` | — | Bắt buộc khi bật. Thiếu thì API và worker từ chối khởi động với lỗi rõ ràng. Không log, không đưa vào lỗi (`TracingSettings.api_key` có `repr=False`) |
| `LANGSMITH_ENDPOINT` | `https://api.smith.langchain.com` (US) | Phải là URL https. EU: `https://eu.api.smith.langchain.com` |
| `LANGSMITH_PROJECT` | `cai-<CAI_ENV>` | Project trên LangSmith, tối đa 200 ký tự |
| `LANGSMITH_WORKSPACE_ID` | rỗng | Chỉ cần khi key thuộc nhiều workspace |
| `CAI_TRACING_HIDE_INPUTS` / `CAI_TRACING_HIDE_OUTPUTS` | `false` | Ẩn toàn bộ input/output của mọi span (map sang `hide_inputs`/`hide_outputs` của LangSmith `Client`). Mặc định `false` cho PoC |
| `CAI_TRACE_URL_TEMPLATE` | rỗng | Link "Mở trace" (Spec 013). `{trace_id}` = id của run trong hệ tracing (§2) |

- Tên biến `LANGSMITH_*` theo tài liệu LangSmith [lg]. cAI đọc, validate và tự tạo `Client`.
- `apply_tracing_policy()` (API `create_app`, worker `runner.main`) validate các biến trên và **luôn** ép `LANGSMITH_TRACING`, `LANGSMITH_TRACING_V2`, `LANGCHAIN_TRACING_V2`, `LANGCHAIN_TRACING` về `false`, kể cả khi cAI bật tracing (lý do ở §7). Khi tắt, worker dùng `NOOP_TRACER`: không import SDK, không tạo client, không gửi gì.
- Dependency `langsmith==0.12.6` thành dependency trực tiếp trong `backend/pyproject.toml` (trước đây có sẵn qua dependency bắc cầu của LangGraph, cùng phiên bản trong `uv.lock`).

Giá trị `CAI_TRACE_URL_TEMPLATE` cho LangSmith US. Đây là dạng URL run của SDK (`Client._construct_run_url`). `<org-id>` và `<project-id>` chép từ URL của project trên giao diện LangSmith:

```
CAI_TRACE_URL_TEMPLATE=https://smith.langchain.com/o/<org-id>/projects/p/<project-id>/r/{trace_id}?poll=true
```

## 2. Một trace cho một cây run

**Id tất định** (`backend/observability/ids.py`):

- Run cAI có id dạng `run_<32 hex>`, nên id span của run chính là UUID đó (`trace_id_for(run_id)`). Id dạng khác dùng UUIDv5 trong namespace cố định của cAI.
- Run gốc: id span = **trace id** (LangSmith quy định run gốc có id bằng trace id).
- Dashboard Quản trị trả `trace_id = trace_id_for(run_id)`. Spec 013 trước đây trả `run_id`; Spec 038 đổi sang UUID này. Link `{trace_id}` của run gốc mở trace, của run con mở span của run con trong trace của run gốc.
- Span giao việc có id `uuid5(namespace, "assignment:<assignment_id>")`.

**Lồng qua process và lượt chờ người**:

- LangSmith nối span bằng `trace_id` + `dotted_order`, tức chuỗi `<thời điểm bắt đầu><id>` từ gốc tới span, nối bằng dấu chấm [lg][ingest].
- Run con chạy ở luồng dispatch hoặc worker khác, và có thể resume sau khi người duyệt ở process khác. Vì vậy vị trí của span run và span giao việc **tính lại được từ DB**, không lưu ngữ cảnh trace ở đâu:
  - `persistence/trace_lineage.py` dùng một CTE đệ quy, chỉ đọc metadata, lấy chuỗi run gốc → … → run (`runs.parent_run_id`) kèm assignment đã tạo ra mỗi run (`assignments.child_run_id`).
  - Thời điểm của từng đoạn là `created_at` của run/assignment. Giá trị này bất biến, nên mọi process tính ra cùng `dotted_order`. Cache theo process (tối đa 10 000 run).
  - Đoạn con luôn có thời điểm không sớm hơn đoạn cha (lấy max), để chênh đồng hồ DB/worker không làm sai thứ tự.
- Span run được **post khi run bắt đầu** (start time = `runs.created_at`, chưa có end time) và **patch khi run kết thúc**, có thể ở process khác, theo id + `dotted_order` tính lại. Span giao việc cũng vậy: post khi run con bắt đầu, patch khi run con kết thúc.
- Không dùng header phân tán `langsmith-trace` [dist]. Header đó cần ngữ cảnh của cha còn sống trong bộ nhớ hoặc được lưu ở đâu đó. Trong cAI, ngữ cảnh của cha đã nằm sẵn trong `runs`/`assignments`.
- Không thêm bảng, cột hay migration.

**Thread**: span run mang metadata `thread_id` = `conversation_id`, nên LangSmith gom các trace cùng hội thoại thành một thread. LangSmith nhận key `session_id` hoặc `thread_id` [threads].

## 3. Span

```
<agent gốc> (chain; = trace)
  ├─ graph:build (chain; lượt worker tiếp tục run có sẵn dựng lại graph)
  ├─ start | resume:approval | resume:reply | resume:children | resume   (mỗi lượt graph.invoke)
  │    ├─ context:build (chain; dựng context trước lời gọi provider, mỗi lượt model)
  │    ├─ openai.responses (llm)
  │    │    └─ code_sandbox (tool)
  │    ├─ tool:<tool_id> (tool)
  │    │    ├─ sandbox:prepare / sandbox:exec / sandbox:harvest (chain; `tool:code_sandbox` backend docker)
  │    │    └─ retrieval.rank (chain; `tool:retrieve_evidence`)
  │    ├─ effect:<tool_id> (tool)
  │    └─ human.wait
  └─ delegation:<delegation_key> (chain)
       └─ <agent con> (chain) …
```

| Span | Nội dung |
| --- | --- |
| Run (`<agent_id>`) | Input: objective, input_refs, số lượt history, `is_root`. Output khi kết thúc: `status`, `result` (summary, report…), `failure`; run `failed` có `error` = `<code>: <message>` |
| Lượt (`start`/`resume:*`) | Mỗi lần Coordinator gọi `graph.invoke`. `resume:approval`: quyết định duyệt (`choice`, `proposal_revision`, `comment`). `resume:reply`: người trả lời (`actor_id`, `text`, phân xử tranh luận nếu có). `resume:children`: trạng thái/summary/mã lỗi của từng kết quả con, không lặp lại evidence vì evidence đã nằm ở span của con. `resume`: chạy tiếp checkpoint. Output: trạng thái khi lượt dừng (`waiting_children` kèm danh sách giao việc, `waiting_human` kèm `wait_reason`, hoặc trạng thái cuối). Graph raise lỗi thì span lượt có `error`, run chưa bị đóng vì worker có thể thử lại |
| `human.wait` | Lượt dừng chờ người: `wait_reason` (approval/input/access), `wait_id`, `wait_revision`, câu hỏi; output là proposal đang chờ duyệt (bao gồm duyệt một bước, Phase H). Thời gian chờ là khoảng giữa span lượt này và span `resume:*` kế tiếp |
| `openai.responses` (llm) | Mỗi lời gọi Responses API (`parse` và `stream`), kể cả lần gọi lại khi model từ chối tham số `reasoning`. Input: `messages` (system = instructions, user = context JSON đã parse; ảnh đính kèm chỉ còn mime type), `model`, `reasoning`, tên tool hosted. Output: outcome đã parse, `status`, `reasoning_summary`, `usage_metadata` (`input_tokens`, `output_tokens`, `total_tokens`, `cache_read`, `reasoning`). Metadata `ls_provider=openai`, `ls_model_name`, `ls_max_tokens`, để LangSmith hiện token/cost |
| `code_sandbox` (tool) | Mỗi `code_interpreter_call` trong response: code và log output, cắt theo `MAX_EXCERPT_CHARS` (8000) của sandbox; số ảnh; `call_id` |
| `tool:<tool_id>` (tool) | Connector MCP (`call_tool`), `read_metrics`, `retrieve_evidence`, `read_file`, `code_sandbox` backend docker (Spec 031 §2) và `conversation_files` (`run` của port built-in, bọc bằng `wrap_tool_port(port, tool_id=…)`). Input: tool_id + args (hoặc query). Output: kết quả **như harness đã có**, tức đã cắt theo `CAI_MCP_MAX_OUTPUT_CHARS`/trần của tool; `duration_ms`, `call_id`. Kết quả `denied` chỉ gửi `{"status": "denied"}` (như harness không lưu payload bị từ chối). Kết quả `error` có `error` |
| `effect:<tool_id>` (tool) | Tool ghi của effect đã duyệt (Spec 022): tool_id, args, effect_key, kết quả gate |
| `context:build` (chain) | Mỗi lượt model: mọi Context Builder trước lời gọi provider (kiểm lại quyền của context, tool/corpus/effect/delegate/thành viên/file được phép, gán handle nguồn), là span anh em ngay trước `openai.responses`. Trước đây khoảng thời gian này không thấy trong trace. Output: `duration_ms`, `authorization_checks` (lần kiểm), `audit_rows` (dòng audit đã ghi), `policy_loads`, `audit_write_ms`, `reached_model` (false khi lượt dừng trước port, ví dụ chờ quyền). Phạm vi kiểm quyền của lượt: Spec 059 mục "Áp cho worker" |
| `sandbox:exec` / `sandbox:harvest` (chain) | Con của `tool:code_sandbox` (backend docker). `sandbox:exec`: `status`, `exit_code`, `duration_ms`, `output_chars`; code lỗi/timeout có `error`. `sandbox:harvest`: số file và byte code sinh ra đã lưu thành file của run. Lỗi hạ tầng Docker (`SandboxUnavailable`) nằm trong kết quả lỗi của span tool, kèm `returncode` của Docker CLI (stderr có thể rỗng) |
| `graph:build` (chain) | Lượt worker tiếp tục một run có sẵn (`coordinator_for_run`: duyệt, trả lời, kết quả con…) dựng lại graph + port của mọi agent trong Template đã pin: span dưới span run, input số agent, output `duration_ms`. Request mới dựng graph trước khi run tồn tại nên ghi thành metadata `graph_build_ms` của span run gốc |
| `delegation:<key>` | Input: assignment_id, delegation_key, agent nhận, objective. Output: trạng thái và summary của run con |

**Metadata** trên mọi span của một run: `cai_env`, `org_id`, `agent_ref`, `run_id`, `root_run_id`, `parent_run_id`, `conversation_id` và `thread_id` (cùng giá trị), `request_id` (của run gốc), `config_version`, `assignment_id`, `delegation_key`, `template_id`, `template_version`. Tag: `cai`, `env:<CAI_ENV>`, `agent:<agent_id>`.

Span run gốc (lúc mở) có thêm `queue_wait_ms` (request chờ trong hàng: `claimed_at − created_at` của `turn_requests`, đọc cùng lineage) và `graph_build_ms` (dựng graph của lượt worker tạo run), như `approval_mode`.

## 4. Che dữ liệu

Che trước khi span vào hàng đợi (`observability/masking.py`), luôn áp dụng, kể cả khi không ẩn input/output:

- Giá trị chuỗi dưới key nhạy cảm (`authorization`, `api_key`/`apikey`, `*_token`, `secret`, `password`, `cookie`, `credential`, `x-api-key`…) thành `[REDACTED]`; object dưới key đó bị thay cả cụm. Số đếm token của model (`input_tokens`, `input_token_details`) không bị che.
- Giá trị thật của mọi biến môi trường có tên kiểu secret (`KEY`/`TOKEN`/`SECRET`/`PASSWORD`/`CREDENTIAL`, từ 8 ký tự), ví dụ `OPENAI_API_KEY`, token chia sẻ MCP, `LANGSMITH_API_KEY`: chuỗi nào chứa giá trị đó (kể cả trong kết quả tool, trong lỗi) cũng bị thay.
- Data URL base64 (ảnh gửi model) bị bỏ nội dung. Chuỗi dài quá 100 000 ký tự bị cắt.

Ở exporter, dùng hook của SDK LangSmith [mask]:

- `Client(anonymizer=create_secret_anonymizer())` áp bộ luật secret mặc định của SDK (Bearer, header `Authorization`/`x-api-key`, key OpenAI/LangSmith/GitHub/Google/AWS/Slack, JWT, private key, credential trong URL) lên input, output, metadata và error. Header kết nối của cAI (MCP, Google) có dạng `Authorization: Bearer …`.
- `Client(hide_inputs=…, hide_outputs=…)` theo `CAI_TRACING_HIDE_INPUTS`/`_OUTPUTS`.
- Span không che được (masker lỗi) bị bỏ, không gửi bản chưa che.

## 5. Cô lập lỗi

- Mọi bước tracing (tìm vị trí, mở/đóng span, đọc response, che dữ liệu) bắt lỗi và log cảnh báo, mỗi loại lỗi tối đa 1 lần/60 giây. Run chạy tiếp như khi tracing tắt. Lỗi của chính graph, model hay tool vẫn được raise lại nguyên vẹn.
- Hàng đợi span có trần (`QUEUE_MAX_SPANS` = 2000). Hàng đợi đầy thì bỏ span, đếm và log; không bao giờ chờ.
- Một thread nền (daemon) gom tối đa 100 span hoặc 1 giây rồi gọi `Client.batch_ingest_runs` (`auto_batch_tracing=False`, timeout 5 s kết nối / 15 s đọc). Lỗi gửi chỉ log. Worker dừng thì flush tối đa 5 giây.
- Các hằng số trên là giới hạn an toàn của exporter, không phải thông số vận hành, nên không có biến môi trường.

## 6. Dữ liệu sản phẩm và trace

- Bản ghi sản phẩm/governance giữ nguyên: `run_steps`, checkpoint, messages, `audit_events`, receipt, `sandbox_executions`, `tool_call` audit. Tracing đọc thêm, không thay hay bớt bản ghi nào.
- Không có kho trace cục bộ mới. Prompt đầy đủ, response thô và payload tool chi tiết chỉ đi tới LangSmith, không vào Postgres hay file local. `trace_lineage` chỉ **đọc** metadata có sẵn.
- **Nhật ký gọi tool của fleet-db** (`tools/mcp_fleet_db/server.py`, `CAI_FLEET_DB_CALL_LOG`, mặc định `.local/observations/fleet_db_calls.jsonl`):
  - `CAI_TRACING_ENABLED=true`: tự tắt, kể cả khi đặt đường dẫn tường minh. Server in lý do lúc khởi động.
  - Tracing tắt: bật như trước. `CAI_FLEET_DB_CALL_LOG=off` vẫn tắt.
  - `npm run dev:all` chuyển `CAI_TRACING_ENABLED` (shell, không có thì `.env`) cho server qua `fleetEnv`.
  - `npm run fleet:db:observe` ghi rõ trong `trace.md` rằng nhật ký tắt vì tracing đang bật, kèm link trace LangSmith của run gốc khi có `CAI_TRACE_URL_TEMPLATE`.

## 7. Hook trong code; đổi backend

- `backend/observability/tracing.py` không phụ thuộc SDK: định nghĩa `Span`, `Tracer`/`NOOP_TRACER`, hàng đợi và các hook. Runner (`harness/coordination/runner.py`) bọc mỗi đối tượng một dòng:
  - graph đã compile (`wrap_graph`): span run/lượt/chờ người/giao việc;
  - client OpenAI của ModelPort (`wrap_openai`): span llm và sandbox;
  - port tool (`wrap_tool_port`; port built-in một tool khai `tool_id`);
  - chuỗi Context Builder (`ContextBuildModel`/`ContextBuildBoundary`, `trace=tracer.record_step`): span `context:build`; bước có thời lượng ghi bằng `record_step(..., started_at=…)`;
  - lời gọi tool ghi của effect (`wrap_effect_call`).
- Không sửa graph, orchestrator, ModelPort hay checkpoint. Coordinator vẫn gọi `invoke`/`get_state` như với graph gốc. Tracer tắt trả nguyên đối tượng.
- **Không dùng tracing tự động của LangGraph** (`LANGSMITH_TRACING=true`), vì:
  - mỗi lượt `invoke` thành một trace riêng với id ngẫu nhiên, không nối được cây run qua process và lượt chờ người;
  - nó gửi nguyên state graph;
  - nó đi qua client toàn cục, không có lớp che theo key và giá trị env của cAI.
- **Không dùng `langsmith.wrappers.wrap_openai`**: bản SDK đang pin (0.12.6) chỉ bọc `responses.create`/`parse`, không bọc `responses.stream` (run gốc stream câu trả lời và tóm tắt suy nghĩ), và cần run tree trong contextvar cộng tracing tự động bật. Wrapper của cAI theo cùng quy ước output (`usage_metadata`, `ls_provider`, `ls_model_name`) [lg].
- **Đổi sang OpenTelemetry → Langfuse tự host**: viết exporter mới cùng giao diện `SpanExporter.export(posts, patches)`, map `Span` sang span OTel theo GenAI semantic conventions [otel] (`gen_ai.request.model`, `gen_ai.usage.input_tokens`…; trace id = `trace_id`, parent = `parent_id`), rồi đổi `observability/factory.py`. Hook, id tất định và che dữ liệu giữ nguyên. LangSmith cũng nhận OTel nếu muốn đổi dần.

## 8. Vận hành

- Bật ở máy local: xem [development](../development.md#tracing-langsmith-spec-038).
- Khi bật, worker cần **outbound HTTPS (443)** tới endpoint LangSmith (`api.smith.langchain.com` cho US). Xem [vm_requirements](../deployment/vm_requirements.md).
- Process API chỉ validate cấu hình (cần cùng biến để khởi động), không gửi trace.

## Acceptance criteria

1. `CAI_TRACING_ENABLED=false` hoặc không đặt: không tạo client, không gửi gì; `LANGSMITH_TRACING`… bị ép `false`.
2. `true` ở `local`/`test`/`demo` mà có key thì chạy. Thiếu key, hoặc ở `production`, thì API và worker từ chối khởi động; lỗi không chứa giá trị key hay URL.
3. Một yêu cầu có giao việc lồng nhau và duyệt ở run con, chạy qua hai process, ra **một** trace:
   - run gốc có id = `trace_id_for(root_run_id)`;
   - run con nằm dưới `delegation:<key>` của run cha;
   - span run con mở ở process A và đóng ở process B với cùng id và `dotted_order`;
   - `human.wait` và `resume:approval` có trong trace.
4. Span llm có model, token usage, tóm tắt suy nghĩ; span sandbox có code và output; span tool có args và kết quả đã cắt; kết quả `denied` không gửi payload.
5. Secret theo key, giá trị env secret, Bearer token, key OpenAI/LangSmith/GitHub bị che. `CAI_TRACING_HIDE_INPUTS`/`_OUTPUTS` ẩn input/output.
6. Exporter lỗi hoặc chậm, lineage lỗi, masker lỗi, hàng đợi đầy: run vẫn xong với cùng kết quả, không chờ exporter.
7. Nhật ký gọi tool fleet-db tắt khi bật tracing, bật khi tracing tắt, `off` vẫn tắt.
8. Link "Mở trace" của dashboard dùng `trace_id_for(run_id)`.

## Kiểm chứng

- `backend/tests/unit/test_langsmith_tracing.py`:
  - ma trận cấu hình (CAI_ENV × bật/tắt × key, endpoint, hide);
  - id tất định;
  - cây span qua hai process + lượt duyệt, kiểm `dotted_order` bằng parser của SDK;
  - span model với client OpenAI giả (`parse` và `stream`), span tool, payload `denied`;
  - che dữ liệu;
  - exporter LangSmith với `langsmith.Client` thật nhưng chặn mọi request HTTP (kiểm `hide_*` và anonymizer);
  - cô lập lỗi (exporter lỗi/chậm, lineage lỗi, masker lỗi, hàng đợi đầy);
  - nhật ký fleet-db;
  - `context:build` là span anh em ngay trước `openai.responses`, kèm số lần kiểm quyền/dòng audit; `tool:code_sandbox` với con `sandbox:exec`/`sandbox:harvest` (port built-in khai `tool_id`).
- `backend/tests/unit/test_sandbox_exec.py`: `sandbox:exec` (exit code, trạng thái) và `sandbox:harvest`; container vừa chuẩn bị không kiểm lại; lỗi `docker ps` kèm `returncode` khi stderr rỗng.
- `backend/tests/integration/test_langsmith_tracing_flow.py`: runner thật (`build_worker(tracer=…)`) + PostgreSQL, cây K1 của `_sample`. Kiểm: một trace; run con dưới span giao việc; `PgTraceLineage` ở tracer mới cho cùng `dotted_order`; span `tool:read_metrics`; metadata Template/hội thoại; `context:build` mỗi lượt model; `graph:build` khi dựng lại graph cho run có sẵn; `queue_wait_ms`/`graph_build_ms` của run gốc.
- Test tracing của `test_admin_dashboard.py` (unit + integration) cập nhật theo §1–2.
- Không test nào gọi LangSmith thật. Chưa kiểm với tài khoản LangSmith thật: Project Lead tự tạo key và đặt vào `.env`.

## Câu hỏi mở

- **Q38.1:** Có cần thêm span theo từng node LangGraph (tracing tự động gắn vào trace của cAI) không? Hiện đang tắt, lý do ở §7.
- **Q38.2:** Span run có thể còn mở hoặc lệch trạng thái trong các trường hợp sau. Có chấp nhận cho PoC không?
  - run bị hủy từ ngoài harness (Spec 030 B1);
  - run bị dừng theo budget cây (`_stop_tree`);
  - Coordinator đổi trạng thái sau `invoke` (`delegation_not_allowed`, chờ quyền giao việc);
  - worker chết giữa lượt.
- **Q38.3:** Giao việc cho **người** (human task) chưa có span riêng; kết quả chỉ hiện trong `resume:children`. Có cần span cho task của người không?
- **Q38.4:** Model scripted (E2E) không qua client OpenAI nên không có span llm. Có cần không?
- **Q38.5:** Trước khi bật ở môi trường thật cần chốt: chính sách dữ liệu, thời gian giữ trên LangSmith, region, mặc định `CAI_TRACING_HIDE_*`, và ai được xem project.
- **Q38.6:** [Scope](../scope.md) F28 còn ghi "LangSmith làm sau". Project Lead cập nhật dòng này khi duyệt spec.

## Nguồn

- [lg] LangSmith — Trace with LangGraph: https://docs.langchain.com/langsmith/trace-with-langgraph
- [mask] LangSmith — Prevent logging of sensitive data in traces: https://docs.langchain.com/langsmith/mask-inputs-outputs
- [threads] LangSmith — Configure threads (`session_id`/`thread_id`): https://docs.langchain.com/langsmith/threads
- [dist] LangSmith — Distributed tracing: https://docs.langchain.com/langsmith/distributed-tracing
- [ingest] SDK `langsmith` 0.12.6: `Client.batch_ingest_runs` (bắt buộc `trace_id` + `dotted_order`), `run_trees._create_current_dotted_order`, `anonymizer.create_secret_anonymizer`, `wrappers._openai`
- [otel] OpenTelemetry — Semantic conventions for generative AI: https://opentelemetry.io/docs/specs/semconv/gen-ai/
