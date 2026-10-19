# Persistent memory của agent (F16)

Tài liệu mô tả cơ chế memory bền **đang chạy** trong harness: kho file ảo `/memories` theo (org, agent),
tool built-in `memory` với sáu lệnh, chỉ mục `MEMORY.md` nạp đầu run — clone cơ chế *memory tool + auto
memory* của Claude (Anthropic, tài liệu "Memory tool" và "How Claude remembers your project"). Trạng thái
scope: F16 trong `docs/scope.md` vẫn đang ở cột Legacy — việc đưa memory về platform capability **cần
Project Lead xác nhận lại**; doc này mô tả code đã có, không phải quyết định scope đã duyệt. (Số
"Spec 054" cũ trong commit/comment đã đổi thành F16 — 054 là spec approval modes đã duyệt.)

## 1. Bản đồ cơ chế Claude → cAI

| Claude | cAI |
|---|---|
| Thư mục `/memories` client-side per project | Bảng `memory_files` + `memory_file_revisions` per (org_id, agent_id, path), migration 0051 |
| Tool `memory` (view/create/str_replace/insert/delete/rename) | Built-in `memory` trong `BUILTIN_TOOL_DEFINITIONS` (`backend/agents/tool_catalog.py`), đi qua `tool_request` như `files_read` |
| Handler phía client | `backend/memory/` — `model.py` (lệnh + quy tắc path + trần), `store.py` (DB), `service.py` (ngữ nghĩa lệnh), `port.py` (gate quyền cho graph) |
| `MEMORY.md` 200 dòng / 25KB nạp đầu session; ghi vượt limit → lỗi ép viết lại | `INDEX_PATH` nạp qua `MemoryContextModel` vào message của yêu cầu, khóa `memory` (ổn định trong run; Spec 046 §7: không nằm trong system instructions dùng chung); ghi vượt trần → lệnh vẫn thành công, kết quả là lỗi kèm yêu cầu viết lại (test `test_index_over_limit_write_still_lands_but_returns_error`) |
| Protocol "view memory trước, giả định context bị reset" | `memory_prompt_block` (`backend/memory/service.py`), render kèm chỉ mục |
| Subagent không kế thừa memory chính | Kho theo agent: child run chỉ thấy memory của agent nó; `MemoryContextModel` chỉ nạp cho agent bind `memory` |
| Nhãn nguồn | Nguồn `memory:<path>@<revision>`, provider `memory` (`domain/sources.py`), nhãn = path (`source_handles.py`) |
| `/memory` cho người xem | Route `GET/PUT/DELETE /api/v1/agents/{agent_id}/memory*` + tab "Memory" trong hồ sơ agent (`AgentMemoryPanel.tsx`) |

Không clone trong bước này: semantic search trên memory (sẽ chạm baseline retrieval eval của ADR 010 §5),
lifecycle proposed/accepted/superseded + approval `ProposeMemory` (module-contracts để cho phase sau),
memory per-user, retention tự động (chưa có quyết định — không tự chọn).

## 2. Luồng một lệnh trong run

1. Model trả `tool_request tool=memory memory_query={command, path, …}` (protocol decision: `_Decision.memory_query`; protocol native: function `memory` trong `native_protocol.BUILTIN_FUNCTIONS`).
2. Graph kiểm binding (`builtin_tools()` trong `graphs.py` — port `memory` chỉ được inject khi Template bind `tools: [memory]` cho agent); `_run_tool` gọi `MemoryPort.run`.
3. `MemoryToolPort` (`backend/memory/port.py`): resolve org theo `execution_scope_ref` → `source.read` trên resource `memory` qua `PlatformServices.authorize` (requester ∩ agent ∩ scope, **có audit**; grant sinh từ binding ở `template/policy.py:agent_tool_resources`, DERIVATION_VERSION 11) → chạy lệnh qua `MemoryService`.
4. Kết quả `ToolCallResult` vào `tool_results`: đọc/ghi file kèm evidence của revision (cite được); listing/delete/rename trả văn bản qua `limitations`; lỗi lệnh là `status=error` có cấu trúc, run không chết; deny → `status=denied` (run chờ quyền).
5. `memory_file_revisions` ghi append-only mỗi lệnh (kể cả delete) — sổ lịch sử ngoài audit authorization.

## 3. Context đầu run

`runner.py` lắp `MemoryContextModel` (chuỗi Context Builder, trước `AuthorizedContextModel`): lần `decide`
đầu của mỗi agent trong run đọc phần đầu `MEMORY.md` đúng trần (env `CAI_MEMORY_INDEX_MAX_LINES` /
`CAI_MEMORY_INDEX_MAX_CHARS`, mặc định 200/25600) rồi cache theo agent — khối byte-stable trong run cho
prompt cache; model ghi giữa run không đổi khối này. Trần khác: `CAI_MEMORY_MAX_FILE_CHARS` (65536),
`CAI_MEMORY_MAX_TOTAL_CHARS` (1048576), `CAI_MEMORY_VIEW_MAX_CHARS` (16000). Memory là runtime data,
không nằm trong run snapshot; graph không thêm node nên không đổi `GRAPH_VERSION`.

## 4. Đường người xem (API/FE)

- RBAC (deny-by-default, grant do Template khai): nội dung memory cần `memory.read`/`memory.write` trên
  resource `agent:<agent_id>` trong `roles.yaml` — `_sample` cấp cả hai cho `org-admin` và `ops-manager`
  (người chat với agent). Trong run, quyền agent vẫn là `source.read` trên `memory` sinh từ binding — hai
  đường không trộn. Bind/unbind tool `memory` cho agent là cấu hình agent thường (`agent.configure` qua
  config editor); không có action "memory.configure" riêng.
- **Contract effect**: `memory.write` là action loại *effect* — evaluator bắt buộc `payload_digest`
  (`task_services/memory.py` tự tính `content_digest` theo operation/agent/path/content/requester; thiếu
  digest là deny `payload_digest_required`). Route-coverage chỉ chốt nhánh 403; nhánh cho phép được test ở
  `tests/unit/test_memory_rbac.py` (evaluator + policy thật của `_sample`: admin/manager allow, director
  và no-role deny, grant per-agent không lộ sang agent khác) và `tests/integration/test_agent_memory.py`
  (PUT/GET/DELETE qua HTTP, audit allow + deny, sổ revision).
- Route (`backend/api/v1.py`, service `backend/task_services/memory.py`): list, đọc nội dung, **ghi đè nguyên
  file** (tương đương lệnh `create`), xóa (thư mục ảo xóa cả nhánh). Mỗi route một decision được audit; entry
  route-coverage trong `backend/tests/route_authorization.py`.
- FE: tab "Memory" trong hồ sơ agent (`apps/web/src/components/workspace/AgentMemoryPanel.tsx`): **tạo file
  mới ngay trên UI** (input path — thiếu tiền tố tự thêm `/memories/…`; path đã có thì chỉ mở để sửa, không
  ghi đè), duyệt, sửa, xóa; 403 hiện thông báo lịch sự, không chặn tab khác.

## 5. Kiểm chứng đã chạy

- Unit: `backend/tests/unit/test_memory.py` (sáu lệnh + chuỗi trả về tham chiếu, path traversal, trần,
  index over-limit, cắt chỉ mục, isolation per agent, sổ revisions), `test_memory_port.py` (gate quyền,
  evidence, revoke không ghi revision), `test_memory_rbac.py` (nhánh cho phép của RBAC qua policy thật),
  `test_tool_catalog.py`, `test_template_policy.py`, `test_template_loader.py`.
- Integration (Postgres cục bộ, migration tới head hiện hành): toàn bộ `tests/integration` xanh, gồm
  `test_agent_memory.py` (positive-path PUT/GET/DELETE + audit + revision), route-coverage 403 cho 4 route
  và seed `_sample` với binding `memory`.
- FE: `npm run build`, `npm test` (gồm `AgentMemoryPanel.test.tsx`: tạo file mới, path đã có chỉ mở, xóa,
  403).
- Chưa chạy: `npm run test:e2e` (máy dev chưa cài browser Playwright).

## 6. Hai kho: chung của agent và riêng của requester (Spec 063 §3, C6)

Thay đổi so với các mục trên (mục trên mô tả bản F16 gốc):

| | Kho chung `/memories/shared/…` | Kho riêng `/memories/user/…` |
|---|---|---|
| Nội dung | Kiến thức làm việc của agent (ai dùng agent cũng thấy) | Sở thích của requester hiện tại |
| Cột `owner_id` | `''` | `principal_id` của requester |
| Trong run | Như cũ; evidence `memory:<path>@<revision>` cite được | Owner = `runs.initiator_id` (run con giữ requester của run gốc; run của routine = người tạo routine). Kết quả **không** thành evidence/nguồn (trả qua `limitations`) để không lộ qua nguồn của câu trả lời, kể cả trong phòng |
| Chỉ mục nạp đầu run | `/memories/shared/MEMORY.md` | `/memories/user/MEMORY.md` của requester |
| Người xem (API/FE) | `memory.read`/`memory.write` trên agent như cũ | Chỉ chính người đó, cần `agent.execute` trên agent; admin cũng không xem được kho riêng của người khác |

- Migration 0062: thêm `owner_id` (khóa chính gồm `owner_id`), mọi path cũ `/memories/<x>` → `/memories/shared/<x>`
  (cả lịch sử revision). Downgrade xóa kho riêng rồi trả path về như cũ.
- Path ngoài hai kho bị từ chối; `view /memories` liệt kê cả hai kho (kho riêng chỉ của requester); không đổi tên/chuyển
  file giữa hai kho; gốc `/memories`, `/memories/shared`, `/memories/user` không xóa/đổi tên được; trần tổng áp riêng từng kho.
- `memory_prompt_block` chỉ còn một dòng trung tính (có memory, hai kho, chỉ mục dưới đây, dùng tool `memory`, có skill
  hướng dẫn ghi memory thì đọc trước) + chỉ mục hai kho + trần. Quy tắc "khi nào ghi, ghi gì" chuyển ra skill của Template
  (`templates/green_sm_fleet/skills/remembering/SKILL.md`): kho chung = đặc điểm dữ liệu dễ sai, cách làm đã đúng, lỗi lặp
  lại; kho riêng = sở thích requester đã nói/lặp lại; không ghi số liệu thay đổi hằng ngày, dữ liệu cá nhân, nội dung file,
  tiến độ yêu cầu đang làm. Khối memory hiện có cả khi hai chỉ mục rỗng (agent bind `memory` biết hai kho).
- Tab Memory (`AgentMemoryPanel.tsx`): hai nhóm "Chung" / "Của riêng bạn"; path nhập thiếu tiền tố → `/memories/shared/…`,
  `user/…` → kho riêng.
- Green SM: `memory` bind cho A01–A04 cùng skill `remembering`.
- Kiểm chứng: `tests/unit/test_memory.py` (tách kho theo principal, path ngoài hai kho, đổi tên chéo kho, khối prompt),
  `tests/unit/test_memory_port.py` (kho riêng không thành evidence), `tests/integration/test_agent_routines_notify_memory.py`
  (API: người khác và admin nhận 404, danh sách không lộ; trong run: agent làm việc cho người khác không đọc được),
  `tests/integration/test_migrations.py` (0062 lên/xuống).
- Hạn chế: source id `memory:<path>@<revision>` cũ trong tin nhắn trước 0062 trỏ tới path đã đổi (`/memories/shared/…`);
  nguồn cũ có thể không mở lại được.
