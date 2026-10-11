# SPEC 024 — Sandbox chạy code cho agent (OpenAI Code Interpreter)

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): `code_sandbox` → `sandbox_run`.

- Trạng thái: **Approved (thiết kế)** — 29/09/2026. Project Lead đã chọn (29/09/2026): agent có sandbox; **OpenAI Code Interpreter là sandbox chính**; dữ liệu vào sandbox chỉ là dữ liệu run đã được phép thấy; không làm metric chạy code của Template (`run_metric`).
- Nhánh: chưa tạo
- Quyết định nền: [ADR 009](../decisions/009-platform-first-scope-reset.md) (bỏ Shared VM / computer use), [ADR 010](../decisions/010-knowledge-retrieval-strategies.md) (số liệu qua tool), [ADR 011](../decisions/011-tool-platform-and-connector-framework.md), [Spec 015](015-unified-agent-graph.md), [Spec 016](016-google-workspace-mcp-and-connector-directory.md), [Spec 022](022-mcp-write-tools-and-connector-limits.md)
- Bối cảnh: Template Green SM cần trả lời câu hỏi ngoài 9 tool fleet; mô hình phổ biến (ChatGPT, Claude, Grok) là tool lấy dữ liệu → code trong sandbox để lọc/tính.

## Mục tiêu

1. Agent được Template bind tool `code_sandbox` chạy Python (pandas…) trên dữ liệu run đã được phép thấy, để phân tích ngoài các tool có sẵn.
2. Dữ liệu lớn (cả Sheet, cả bảng) vào sandbox **dưới dạng file**, không đi qua context của model.
3. Mọi lần chạy code được ghi audit (code, kết quả, file dùng) và cite được như nguồn.
4. Code sandbox gói sau một interface nhỏ của platform để thay provider sau này không phải đổi Template; hiện chỉ có một backend là OpenAI Code Interpreter.

## Ngoài phạm vi

- **Metric chạy code của Template (`run_metric`):** bỏ. OpenAI Code Interpreter chỉ chạy code khi *model* gọi, platform không tự chạy được code cố định nên không bảo đảm tất định. Chỉ số chính thức vẫn đi qua tool tất định (ví dụ MCP server fleet).
- Backend sandbox khác (Docker, Modal…).
- Sandbox có mạng, credential, hay tự gọi API/Drive.
- Sandbox ghi ngược ra hệ thống ngoài (ghi vẫn chỉ qua effect, Spec 022).
- Hiển thị biểu đồ/ảnh sandbox sinh ra trên UI (chỉ lưu file, hiển thị sau).
- Provider model khác OpenAI.

## Ghi chú với ADR 009

Sandbox chạy code **không** phải Shared VM hay computer use: không desktop, không phiên người dùng, không mạng, không credential, vòng đời theo cây run. Cần một ghi chú bổ sung ADR 009 khi spec được duyệt.

## 1. Tool `code_sandbox`

- Tool built-in mới, Template bind như tool khác (`tools.yaml`: `tool_id: code_sandbox`, `kind: builtin`); agent khai trong `tools`. Quyền dùng như Spec 016: requester có `agent.execute` trên agent + tool bind cho agent.
- Chỉ agent dùng model provider `openai` được bind (validator từ chối nếu khác).
- Khi agent có tool này, request Responses API của agent thêm tool hosted `code_interpreter` với container của cây run (§3). Model tự gọi code bao nhiêu lần trong một lượt; mỗi lượt vẫn tính **một** bước model cho budget (Spec 015).
- Prompt platform thêm cho agent có sandbox: danh sách file có sẵn (tên, loại, số dòng, cột), "số liệu tính trong sandbox là phân tích thăm dò; chỉ số chính thức lấy từ tool được chỉ định".

## 2. Dữ liệu vào sandbox = file của run

- **File của cây run** (`run_files`): bảng mới, thuộc root run, gồm `file_id`, nguồn (`tool_call` / attachment), tên, mime, kích thước, digest, số dòng/cột nếu là bảng. Nội dung lưu trong blob store của platform, không đưa vào context.
- **Tool xuất file:** binding tool MCP nhận tùy chọn `result: file` (mặc định `context`). Kết quả tool loại này được lưu thành file của run; model chỉ thấy tóm tắt (tên, schema, số dòng) và `file_id`. Áp mọi gate hiện có (`tool.execute`, egress, audit `tool_call`); giới hạn kích thước riêng (`CAI_SANDBOX_MAX_FILE_BYTES`, trần theo ADR 007).
- **Google:** thêm tool đọc `sheets_export(spreadsheet_id, sheet?)` → CSV đầy đủ (không cắt 500 ô) trong `tools/mcp_google`, dùng với `result: file`. Fleet: tool xuất bảng tương tự (hoặc Drive export) — Template chọn.
- **Chỉ file của cây run hiện tại** được đưa vào container; attachment của hội thoại chỉ khi run đã được phép đọc (giữ quyền = requester ∩ agent ∩ task). Child run thấy file do chính nó tạo; file của con trả về cha theo kết quả giao việc (như citation, Spec 015).

## 3. Container

- Một container OpenAI cho mỗi cây run (tạo khi agent đầu tiên cần), upload file của run qua Files API rồi gắn vào container. Container hết hạn (idle ~20 phút) → tạo lại và upload lại lúc resume.
- Không mạng, không credential (mặc định của Code Interpreter). File upload giữ trên OpenAI `CAI_SANDBOX_FILE_RETENTION_HOURS` giờ sau khi cây run kết thúc (0 = xóa ngay; mặc định 0), để câu hỏi tiếp trong cùng hội thoại dùng lại được; job dọn dẹp xóa khi hết hạn, lỗi dọn dẹp ghi audit.
- Không cần con người duyệt trước khi upload file của run lên OpenAI (Q3); quyền đã kiểm ở tool tạo file.
- Cấu hình (ADR 007): `CAI_SANDBOX_BACKEND=openai_code_interpreter|off` (mặc định `off` ngoài `local`), `CAI_SANDBOX_MAX_FILE_BYTES`, `CAI_SANDBOX_MAX_FILES_PER_RUN`, `CAI_SANDBOX_FILE_RETENTION_HOURS`.

## 4. Audit và nguồn

- Mỗi `code_interpreter_call` trong response → audit `sandbox.exec`: run, agent, container, code (đầy đủ), output text (request thêm `include: ["code_interpreter_call.outputs"]`), file đã gắn (id + digest), thời lượng. File sandbox sinh ra (CSV, ảnh) tải về lưu thành `run_files`.
- Mỗi lần chạy có source id `sandbox:<call_id>`; model cite được trong observation. Evidence rule áp như nguồn tool.
- Trace/admin hiển thị code + output theo run (UI tối thiểu: khối code thu gọn).

## 5. Interface

`SandboxBackend` trong platform: `prepare(run_tree, files) -> handle`, `request_tools(handle) -> list` (tool thêm vào request model), `collect(response) -> list[SandboxExecution]`, `cleanup(handle)`. Chỉ cài `OpenAICodeInterpreterBackend`; interface chỉ để giữ code OpenAI ở một chỗ.

## 6. Template Green SM (theo quyết định Project Lead)

- Giữ 9 tool fleet cho chỉ số chính thức K1–K4 và cảnh báo.
- Sandbox là **tùy chọn theo agent** (Q2): Template quyết định agent nào có `code_sandbox` qua `tools` của agent; không agent nào có mặc định. Template Green SM để team AI chọn (ví dụ A01, hoặc A02–A04 trên bảng của mình), kèm tool xuất bảng có `result: file` cho agent sở hữu dữ liệu tương ứng (giữ nguyên tắc cô lập §1.2 của spec v3).
- Prompt: phân biệt "chỉ số chính thức (tool fleet)" và "phân tích thăm dò (sandbox)".

## Phạm vi file/module (dự kiến)

`backend/harness/runtime/openai_model.py` (tool hosted, include outputs, thu thập call), `backend/harness/runtime/sandbox/` (interface + backend OpenAI), `backend/persistence/` + migration (`run_files`, audit), `backend/template/` (model/validate: builtin `code_sandbox`, `result: file`), `backend/integrations/mcp_gateway.py` (lưu kết quả thành file), `tools/mcp_google/` (`sheets_export`), `apps/web/` (hiển thị code/output tối thiểu), `templates/_sample*` (ví dụ + test), `.env.example`, `docs/` (platform-core, template-guide, ghi chú ADR 009/011).

## Acceptance criteria

1. Validator: `code_sandbox` chỉ bind được cho agent model OpenAI; `result: file` chỉ cho tool đọc.
2. Luồng mẫu: tool xuất CSV (`result: file`) → model thấy tóm tắt, không thấy nội dung → gọi sandbox tính → trả kết quả cite `sandbox:<call_id>`.
3. Audit có code, output, file digest cho mỗi lần chạy; file được dọn khỏi OpenAI sau khi cây run xong.
4. Run không có quyền đọc một file thì file đó không vào container; child/cha theo quy tắc §2.
5. Container hết hạn giữa chừng → tạo lại, run vẫn chạy.
6. `CAI_SANDBOX_BACKEND=off` → Template bind `code_sandbox` bị từ chối lúc seed (không lặng lẽ bỏ qua).
7. Test tự động dùng backend giả (không gọi OpenAI); một lần smoke thật có ghi kết quả trong verification.

## Prototype đã chạy (29/09/2026, mock data)

Responses API + `code_interpreter` (container auto, 1 CSV `vehicle_status_log`) + `text_format` schema kiểu `_Decision`: `gpt-5.6-luna` 9,1 giây, `gpt-5.6-terra` 6,9 giây; cả hai gọi code 2 lần (đọc file → tính) rồi trả structured output hợp lệ, cùng kết quả; code trả trong `code_interpreter_call`. Output của lần chạy cần `include` mới có.

## Quyết định cho câu hỏi mở (Project Lead, 29/09/2026)

- Q1. Thời gian giữ file trên OpenAI: cấu hình được qua `CAI_SANDBOX_FILE_RETENTION_HOURS` (0 = xóa ngay khi cây run xong).
- Q2. Agent nào có sandbox: tùy chọn theo agent trong Template, không mặc định.
- Q3. Duyệt trước khi upload: không.

## Ghi chú thực hiện (29/09/2026)

Cài đặt chi tiết: [platform core §24](../implementation/platform-core.md#24-sandbox-chạy-code-cho-agent-spec-024). Các điểm spec để ngỏ hoặc phải chọn khi làm:

- **Container theo run, không theo cả cây.** §3 viết "một container cho mỗi cây run", nhưng container thấy mọi file đã gắn: dùng chung cho cả cây thì run con/anh em thấy file của nhau, trái §2 và acceptance 4. Bản cài đặt dùng một container cho **mỗi run dùng sandbox** trong cây; vòng đời, retention và dọn vẫn tính theo cây run. Container đang gắn file mà run không còn được phép thấy (quyền đổi giữa run) → bỏ container đó, tạo container mới.
- **Built-in không khai `kind: builtin`.** `code_sandbox` là built-in như `retrieve_evidence` (nhận ra qua `tool_id`, không có connector/params); Template chỉ khai `- tool_id: code_sandbox`. Không thêm field `kind`.
- **Cite trong cùng lượt.** Model chưa biết `call_id` của lần chạy trong lượt đang chạy, nên cite lần chạy thứ n của lượt bằng `sandbox:turn-<n>`; port quy đổi sang `sandbox:<call_id>` trước khi validate. Lượt sau cite ID thật.
- **Audit.** `sandbox.exec` là một dòng trong `audit_events` (ID, digest code, trạng thái, thời lượng); code và output đầy đủ, file đã gắn (id + digest) nằm ở bảng `sandbox_executions` ghi cùng transaction (bảng audit giữ nguyên nguyên tắc không chứa nội dung). Thời lượng là của cả lượt model (provider không báo từng lần chạy).
- **`CAI_SANDBOX_MAX_FILES_PER_RUN`** tính trên cả cây run (file tool + file sandbox sinh ra).
- **Blob store** = cột `run_files.content` (BYTEA) trong PostgreSQL; chưa có kho blob riêng.
- **Attachment của hội thoại:** platform chưa có upload (`attachment_refs` chỉ là chỗ giữ, không endpoint, không lưu trữ, không UI). Spec này không làm gì cho attachment; file của run chỉ đến từ tool `result: file` và file sandbox sinh ra. Attachment chờ spec riêng; `run_files.origin` có giá trị `attachment` để dành cho luồng upload sau dùng lại bảng.
- **Tool xuất bảng của Fleet** chưa làm (Template Green SM để team AI chọn, §6); `templates/green_sm_fleet` không đổi binding.
- **Template ví dụ** là Template test riêng `templates/_sample_sandbox`, không sửa `_sample_b`: seed Template bind `code_sandbox` bị từ chối khi sandbox tắt (mặc định ở `CAI_ENV=test`), nên thêm vào `_sample_b` sẽ làm hỏng mọi test/E2E đang seed `_sample_b`.

## Kiểm chứng (29/09/2026, worktree, chưa merge)

| Lệnh | Kết quả |
| --- | --- |
| `npm run test:api` | 1103 passed, 3 skipped |
| `npm run test:db` (DB riêng `cai_wt_sbx`) | lần đầu 388 passed, 4 failed (kỳ vọng cũ: danh sách tool Google chưa có `sheets_export`; chữ ký `OpenAIModelPort` thêm `sandbox=None`) → sửa, chạy lại 3 file liên quan (`test_connectors.py`, `test_run_config_pinning.py`, `test_code_sandbox_flow.py`): 19 passed. Chưa chạy lại toàn bộ `test:db` sau lần sửa đó |
| `npm test` | 115 passed (một lần chạy có `App.test.tsx` "nút +" fail do thời gian dưới tải; chạy riêng và chạy lại toàn bộ đều pass) |
| `npm run build` | build xong |
| `python -m api.export_contracts --check` | khớp |
| `npm run test:e2e` (cổng 8431/5431/8432/8433, DB `cai_wt_sbx_e2e`) | 13 passed, 2 failed: `configuration-skill.spec.ts` và `connections.spec.ts` không tìm thấy checkbox trong form "Sửa cấu hình agent" — form đã đổi sang dropdown/chip ở commit `bdf9a6a` trên main, không liên quan Spec 024 (không sửa `AgentsView`). Không có E2E cho sandbox (model scripted không chạy sandbox) |

**Smoke thật (một lần, OpenAI thật, dữ liệu tổng hợp):** Template `_sample_sandbox`, requester hỏi `ticket-analyst` "thời gian xử lý trung bình của ticket đã đóng theo category, category nào cao nhất". Run `succeeded` sau 30,7 giây (2 lượt model: `ticket_export` → file 48 dòng; lượt thứ hai 12,8 giây gồm 3 lần chạy code). Kết quả đúng với dữ liệu (33 ticket đóng; mang 18,50 giờ cao nhất; tai-khoan 17,67; may-in 16,50; wifi 14,25 — đối chiếu bằng tính tay trên fixture). Report cite `sandbox:<call_id>` của lần chạy tính toán. `sandbox_executions` và audit `sandbox.exec` có đủ 3 dòng (code, output, file đã gắn, digest code, thời lượng). Dọn (retention 0): xóa 1 container + 1 file, kiểm lại trên Files API không còn file nào. Phát hiện: provider thêm tiền tố vào tên file trong container (`/mnt/data/file-<id>-<tên>`), lần chạy đầu đọc sai đường dẫn rồi model tự tìm bằng glob; prompt đã sửa để hướng dẫn `glob('/mnt/data/*<tên>')` (sửa sau smoke, chưa smoke lại). Model khai kết quả sandbox là `claim_type: metric` kèm `metric_id` tự đặt: quy tắc "phân tích thăm dò" hiện chỉ nằm trong prompt và ghi chú của kết quả, Template muốn chặn thì cần evidence rule.
