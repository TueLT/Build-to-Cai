# SPEC 016 — Google Drive/Sheets qua MCP và danh mục connector

- Trạng thái: **Approved (thiết kế)** — 27/09/2026. Project Lead chốt Q1–Q9f trong trao đổi; văn bản chờ Project Lead review khi mở PR.
- Nhánh: chung một nhánh với Spec 014–017 (tên nhánh do Project Lead đặt khi push)
- Thực hiện: đã implement (commit trên nhánh Spec 015, chưa review); chi tiết, tên file/biến đã chốt và giới hạn ở [platform core §18](../implementation/platform-core.md#18-google-drivesheets-qua-mcp-và-danh-mục-connector-spec-016). Danh mục: `CAI_MCP_DIRECTORY_FILE` (local `configs/environments/local/mcp-directory.yaml`); binding `server_ref: directory:<connector_id>`.
- Quyết định sau implement (Project Lead, 27/09/2026): (a) role nhận task giữ `source.read` trên tool để đọc số liệu được trích (quyền đọc phía người nhận, không phải quyền dùng tool); (b) editor agent gắn được mọi tool trong `tools.yaml`, người sửa agent chịu trách nhiệm; (c) ngắt connector có hiệu lực ngay, kể cả run đang chạy; (d) citation cho tool do run gốc gọi trực tiếp: spec nhỏ sau; (e) bật lại connector đang bật trả 409, `risk_tier` mặc định `RX`.
- Quyết định nền: [ADR 011](../decisions/011-tool-platform-and-connector-framework.md) (D14), [ADR 010](../decisions/010-knowledge-retrieval-strategies.md) (chiến lược `live`), [Spec 012](012-mcp-m1.md), [Spec 014](014-agent-create-disable.md), [Spec 015](015-unified-agent-graph.md)
- Owner integrations: AGENTS.md ghi integrations do một thành viên team phụ trách; Project Lead quyết định tiến hành spec này.

## Mục tiêu

- Agent đọc được Google Drive và Google Sheets của org lúc chạy (chiến lược `live`), qua MCP, không sửa core.
- Admin org bật/tắt connector từ UI theo kiểu "Kết nối" của các agent platform, chọn trong danh mục do deployment cung cấp.
- Kết nối bền: bật một lần, còn hiệu lực qua các phiên và lần khởi động lại.

## Ngoài phạm vi

- Ghi vào Drive/Sheets (tạo file, thêm dòng): spec sau, đi qua effect có phê duyệt.
- OAuth theo từng người dùng, domain-wide delegation, OBO.
- Thêm server bằng URL tự nhập (chỉ chọn trong danh mục).
- Đọc PDF, ảnh, file Office nhị phân.
- Corpus `indexed` từ Drive (ingest) giữ nguyên, tách khỏi spec này.
- Bật ở `production`.

## Quyết định (trao đổi 27/09/2026)

| # | Quyết định |
| --- | --- |
| Q1 | Một **service account** cho cả org. Agent thấy đúng những gì được share cho service account; ACL Drive không được kiểm theo từng người, quyền cAI là cổng duy nhất. Chỉ share cho service account các folder/sheet dành cho agent, tách theo audience. |
| Q2/Q9a | Dùng MCP, qua connector `mcp` sẵn có. Tự viết MCP server Google trong repo: server chính thức của Google chỉ nhận OAuth theo người dùng; server cộng đồng chỉ hỗ trợ service account qua impersonation và có hơn 120 tool. |
| Q3 | Mốc đầu chỉ đọc: `drive_search`, `drive_read`, `sheets_read`. |
| Q5 | Tool live tách khỏi corpus `indexed`. |
| Q7 | App Google Cloud ở chế độ Testing chấp nhận được cho local/demo (service account không bị hạn 7 ngày). |
| Q9b | UI chỉ bật được server có trong **danh mục** do deployment cấu hình. |
| Q9c | Action mới `connector.manage` trên `org:<org_id>`; Template mẫu cấp cho `org-admin`. |
| Q9d | Bật = discover + ghi binding vào Template version mới; tắt = gỡ binding ở version mới. Run đang chạy giữ version đã pin. |
| Q9e | Tool gắn với agent. Quyền dùng tool = `agent.execute` trên agent đó; bỏ grant tool theo role phía requester. |
| Q9e' | Áp cho **mọi** tool (connector và built-in như `read_metrics`). Corpus giữ `readers` / `knowledge.retrieve` theo ADR 010. |
| Q9e'' | Spec 014: người tạo agent chỉ gắn được tool mà mình đã `agent.execute` được trên ít nhất một agent đang có tool đó. Chỉ `connector.manage` đưa tool mới vào org. |
| Q9f | Chỉ ở `local`/`test`/`demo` (`demo_configuration_only`). |

## 1. MCP server Google (`tools/mcp_google/`)

- Streamable HTTP, bind `127.0.0.1`, cổng mặc định 8766; dùng MCP Python SDK như fixture. Thêm script `npm run mcp:google` và đưa vào `npm run dev:all` (bỏ qua bằng `--no-google`, tự bỏ qua kèm cảnh báo khi thiếu key).
- Credential: đường dẫn file key service account qua env của **server** (ví dụ `CAI_GOOGLE_SA_KEY_FILE`), nằm ngoài repo, không bao giờ đi qua cAI. Scope `drive.readonly`, `spreadsheets.readonly`.
- Tool (chỉ đọc):
  - `drive_search(query, max_results)`: tên, mime type, `file_id`, `modified_time`, link.
  - `drive_read(file_id)`: Google Docs → text, Google Sheets → giá trị các sheet, file text/markdown → nội dung; loại khác → lỗi có cấu trúc `unsupported_file_type`.
  - `sheets_read(spreadsheet_id, range)`: giá trị ô.
- Mọi kết quả mang source ID ổn định (`file_id` + `modified_time`, kèm range với Sheets) để evidence/citation dùng được; có cap kích thước, vượt cap thì cắt và báo `truncated`.
- Tái sử dụng logic gọi API trong `backend/integrations/google_*.py` khi hợp lý, không để server import toàn bộ backend.
- Chế độ fake (dữ liệu tổng hợp trong `tools/mcp_google/fixtures/`) cho test và E2E; không gọi Google trong CI/test.

## 2. Danh mục connector

- Deployment khai danh mục (tên, mô tả, URL server) trong file theo môi trường, ví dụ `configs/environments/<env>/mcp-directory.yaml`, đường dẫn qua env. Danh mục thay `CAI_MCP_ALLOWED_SERVERS` làm allowlist; egress guard của Spec 012 §4 giữ nguyên. Tên file/biến cuối cùng do implementation chốt, ghi contract.
- Local: danh mục có fixture service desk (8765) và Google (8766).

## 3. Bật / tắt connector

- Route chỉ admin (`connector.manage`), mọi route qua `PlatformServices.authorize`, có dòng trong `route_authorization.py`:
  - xem danh mục + trạng thái (đã bật chưa, truy cập được không);
  - bật: `initialize` + `tools/list` qua egress guard → trả danh sách tool để admin xác nhận → ghi binding + digest manifest vào `tools.yaml` ở Template version mới, audit `connector.enabled`;
  - tắt: gỡ binding khỏi Template version mới, audit `connector.disabled`; agent đang bind tool của connector bị gỡ tool đó trong cùng version (validator phải pass).
- Idempotency và kiểm tranh chấp version như config editor.
- Gắn tool vào agent qua editor agent hiện có (`tool_options`) và form tạo agent (Spec 014).

## 4. Quyền dùng tool (thay đổi governance)

- Bỏ yêu cầu grant tool phía requester (`source.read`/`tool.execute` trên `tool:*` trong `roles.yaml`). Gate `tool.execute` vẫn chạy mỗi lần gọi: kiểm requester có `agent.execute` trên agent của run (và chuỗi delegate), tool có bind cho agent, egress, drift, audit `tool_call`.
- Migrate `_sample`, `_sample_b`: bỏ grant tool khỏi role.
- Cập nhật `docs/decisions/policy-framework-decisions.md`, AGENTS.md (mục Governance) và `platform-core.md` cho quy tắc mới.
- Spec 014: đổi luật kiểm "không tăng quyền" cho tool theo Q9e''.

## 5. FE

- Trang "Kết nối" (`/connections`), chỉ hiện khi có `connector.manage`: danh mục, trạng thái, nút Kết nối (xem trước tool rồi xác nhận) / Ngắt kết nối. i18n vi/en.

## 6. Tài liệu vận hành

- Hướng dẫn: tạo service account, bật Drive API + Sheets API, tạo key, share folder/sheet với email service account, đặt env của server, bật connector trong UI. Nhắc: service account thấy gì thì mọi người dùng agent có tool đó thấy nấy.

## Phạm vi file/module

- `tools/mcp_google/` (mới), `package.json`, `tools/dev/start-all.mjs`
- `backend/integrations/mcp_*` (danh mục thay allowlist), `backend/governance/` (action, luật tool), `backend/template/` (policy, validate), `backend/task_services/` + `backend/api/` (route connector), `backend/tests/route_authorization.py`
- `apps/web/` (trang Kết nối, editor/form tạo agent nếu cần)
- `templates/_sample`, `templates/_sample_b`, `configs/environments/local/`
- `.env.example`, `docs/` (guide, platform-core, policy decisions), AGENTS.md mục Governance

## Acceptance criteria

1. Server Google chế độ fake: ba tool trả đúng dữ liệu, có source ID, cap và lỗi `unsupported_file_type`; không có tool ghi.
2. `org-admin` bật connector Google từ UI → Template version mới có binding + digest, audit `connector.enabled`; user không có `connector.manage` → 403; server ngoài danh mục không bật được.
3. Kết nối còn hiệu lực sau khi khởi động lại API/worker.
4. Agent được gắn `drive_search`: requester có `agent.execute` dùng được; requester không có → bị chặn; không còn grant tool nào trong `roles.yaml` mẫu.
5. Server tắt → tool trả lỗi có cấu trúc, run không chết; trang Kết nối báo "không truy cập được".
6. Tắt connector → version mới gỡ binding và tool khỏi agent; run đang chạy xong bình thường.
7. Spec 014: người tạo không gắn được tool chưa từng dùng được qua agent nào.
8. E2E: admin bật Google (fake) → gắn tool cho agent → chat → agent trả kết quả có citation.
9. Toàn bộ unit, integration, web, E2E, route-coverage xanh; tài liệu cập nhật.
10. Thử thủ công với Google thật (service account + folder test tổng hợp) được ghi lại riêng, không nằm trong test tự động.

## Verification

- Dự kiến: `npm run test:api`, `npm run test:db`, `npm test`, `npm run build`, `npm run test:e2e`; test riêng cho server fake.
- Đã chạy trong worktree (model scripted, MCP server Google chế độ fake, không gọi Google): `npm run test:api` 790 passed / 3 skipped (skip có sẵn), `npm run test:db` 347 passed, `npm test` 68 passed, `npm run build` xanh, `npm run test:e2e` 11 passed, `export_contracts --check` khớp. Acceptance 10 (Google thật) chưa làm.

## Kết quả review

Chưa có.
