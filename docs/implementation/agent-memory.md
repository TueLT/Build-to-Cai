# Persistent memory của agent (F16)

Tài liệu mô tả cơ chế memory bền **đang chạy** trong harness: mỗi agent có **đúng một file memory**
`/memories/MEMORY.md` (path hằng `MEMORY_PATH`), **tự tạo** khi lần đầu cần — người dùng không phải
tạo. Mục đích của memory là nơi lưu **thông tin quan trọng và chỉ dẫn mà người dùng yêu cầu lưu**
giữa các run; agent tự ghi qua tool built-in `memory` (ba lệnh không cần path: `view`/`append`/
`replace`). `memory` là **binding mặc định của platform cho mọi agent** — Template không cần khai
`tools: [memory]` (khai thừa vẫn hợp lệ).

Trạng thái scope: F16 trong `docs/scope.md` vẫn đang ở cột Legacy — việc đưa memory về platform
capability **cần Project Lead xác nhận lại**; doc này mô tả code đã có, không phải quyết định scope
đã duyệt. (Số "Spec 054" cũ trong commit/comment đã đổi thành F16 — 054 là spec approval modes đã
duyệt.)

## 1. Mô hình dữ liệu và lệnh

- Bảng `memory_files` + `memory_file_revisions` per (org_id, agent_id, path) — migration 0051;
  migration 0052 dọn dữ liệu kho ảo cũ (chỉ giữ path `MEMORY.md`). Cột `path` giữ nguyên để revision
  citable và sổ lịch sử không đổi hình dạng; không file thứ hai, không thư mục ảo.
- Tự tạo: `MemoryService.ensure_memory` tạo file với stub khi thiếu — gọi ở đầu run
  (`memory_content`) và ở đường người xem (`read_memory`). Ghi đè lên file chưa có (API PUT) cũng tạo
  mới được (upsert), không cần ensure trước.
- Lệnh (schema `MemoryCommand` trong `backend/memory/model.py`, không có `path`):
  - `view` — đọc với số dòng, trần `CAI_MEMORY_VIEW_MAX_CHARS`, hỗ trợ `view_range`;
  - `append` — nối `text` vào cuối (luồng chính "lưu giúp tôi điều này"); ghi sổ operation `insert`;
  - `replace` — `old_str` → `new_str` unique-match (sửa/xóa entry cũ); ghi sổ `str_replace`.
- Trần `MemorySettings` (env): `CAI_MEMORY_MAX_FILE_CHARS` (65536), `CAI_MEMORY_MAX_LINES` (200),
  `CAI_MEMORY_MAX_CHARS` (25600) — trần đọc khối nạp vào instructions, `CAI_MEMORY_VIEW_MAX_CHARS`
  (16000). Ghi làm vượt trần đọc → lệnh vẫn thành công, kết quả là lỗi kèm yêu cầu gọn memory.

## 2. Luồng một lệnh trong run

1. Model trả `tool_request tool=memory memory_query={command, …}` (protocol decision:
   `_Decision.memory_query`; protocol native: function `memory` trong
   `native_protocol.BUILTIN_FUNCTIONS`).
2. Graph kiểm binding (`builtin_tools()` trong `graphs.py`); `memory` luôn có mặt vì
   `effective_tools` (`backend/agents/catalog.py`) gắn mặc định cho mọi agent.
3. `MemoryToolPort` (`backend/memory/port.py`): resolve org theo `execution_scope_ref` → `source.read`
   trên resource `memory` qua `PlatformServices.authorize` (requester ∩ agent ∩ scope, **có audit**;
   grant sinh cho mọi agent ở `template/policy.py:agent_tool_resources`, DERIVATION_VERSION 13) →
   chạy lệnh qua `MemoryService`.
4. Kết quả `ToolCallResult` vào `tool_results`: lệnh đọc/ghi kèm evidence của revision (nguồn
   `memory:<path>@<revision>`, cite được); lỗi lệnh là `status=error` có cấu trúc, run không chết;
   deny → `status=denied` (run chờ quyền).
5. `memory_file_revisions` ghi append-only mỗi lệnh (kể cả delete khi reset) — sổ lịch sử ngoài audit
   authorization.

## 3. Context đầu run

`runner.py` lắp `MemoryContextModel` (chuỗi Context Builder, trước `AuthorizedContextModel`): lần
`decide` đầu của mỗi agent trong run gọi `memory_service.memory_content` (tự tạo nếu thiếu, đọc phần
đầu đúng trần dòng/ký tự) rồi cache theo agent — khối byte-stable trong run cho prompt cache; model
ghi giữa run không đổi khối này. `memory_prompt_block` (`backend/memory/service.py`) render protocol
theo mục đích mới: *ghi ngay khi người dùng yêu cầu nhớ/lưu (append/replace); nội dung đã lưu thì tôn
trọng và áp dụng; giữ gọn*. Memory là runtime data, không nằm trong run snapshot; graph không thêm
node nên không đổi `GRAPH_VERSION`.

## 4. Đường người xem (API/FE)

- RBAC (deny-by-default, grant do Template khai): nội dung memory cần `memory.read`/`memory.write` trên
  resource `agent:<agent_id>` trong `roles.yaml` — `_sample` cấp cả hai cho `org-admin` và `ops-manager`
  (người chat với agent). Trong run, quyền agent vẫn là `source.read` trên `memory` sinh từ binding
  mặc định — hai đường không trộn.
- **Contract effect**: `memory.write` là action loại *effect* — evaluator bắt buộc `payload_digest`
  (`task_services/memory.py` tự tính `content_digest` theo operation/agent/content/requester; thiếu
  digest là deny `payload_digest_required`). Route-coverage chỉ chốt nhánh 403; nhánh cho phép được
  test ở `tests/unit/test_memory_rbac.py` (evaluator + policy thật của `_sample`) và
  `tests/integration/test_agent_memory.py` (GET tự tạo, PUT ghi đè, DELETE reset qua HTTP, audit
  allow + deny, sổ revision).
- Route (`backend/api/v1.py`, service `backend/task_services/memory.py`): `GET .../memory` (view một
  file, tự tạo nếu thiếu), `GET .../memory/content`, **`PUT .../memory/content`** (ghi đè nguyên file,
  body chỉ có `content` — path do platform quản), **`DELETE .../memory/content`** (reset: xóa rồi tự
  tạo lại stub — file không bao giờ biến mất). Mỗi route một decision được audit; entry route-coverage
  trong `backend/tests/route_authorization.py`.
- FE: tab "Memory" trong hồ sơ agent (`apps/web/src/components/workspace/AgentMemoryPanel.tsx`) là
  editor single-file: nạp sẵn nội dung, sửa + Lưu, Reset; 403 hiện thông báo lịch sự, không chặn tab
  khác.

## 5. Kiểm chứng đã chạy

- Unit: `backend/tests/unit/test_memory.py` (tự tạo, ba lệnh, trần, over-limit vẫn ghi, cắt khối,
  isolation per agent, sổ revisions, reset), `test_memory_port.py` (gate quyền, evidence, lỗi có cấu
  trúc), `test_memory_rbac.py` (nhánh cho phép của RBAC qua policy thật), `test_tool_catalog.py`,
  `test_template_policy.py` (grant `memory` cho mọi agent), `test_native_protocol.py`. Toàn bộ
  `tests/unit` xanh sau thay đổi (1797 passed, 3 skipped).
- Integration (Postgres cục bộ, migration tới head 0052): `tests/integration/test_agent_memory.py`
  xanh (4 test: tự tạo, RBAC, reset + audit, revision history).
- FE: `tsc --noEmit` xanh; `AgentMemoryPanel.test.tsx` xanh (4 test: nạp sẵn, PUT chỉ có content,
  reset, 403).
- Chưa chạy lại: full `npm test` (FE) và `npm run test:e2e` sau thay đổi này.
