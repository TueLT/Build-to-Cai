# Scope tính năng cAI

> v1.0 — 24/09/2026. Thay Draft v0.2 (18/09/2026). Hướng đã được Project Lead chốt trong trao đổi: xem [ADR 009](decisions/009-platform-first-scope-reset.md) (reset scope) và [ADR 010](decisions/010-knowledge-retrieval-strategies.md) (knowledge). Đây là scope để làm việc, không phải bằng chứng đã triển khai. Mô tả hành vi và tiêu chí kiểm chứng chi tiết của từng F trong v0.2 vẫn dùng làm tham khảo cho các F được giữ, cho tới khi spec bước 4 thay thế; xem bằng `git show 41d2993:docs/scope.md`.

## 1. Định hướng

**Product principle:** con người và agent là đồng nghiệp. Hai bên dùng chung một mô hình thành viên, một sơ đồ tổ chức, một cơ chế giao việc và các bề mặt workspace.

**Platform principle:** cAI là platform linh hoạt, áp dụng được bất kỳ use case nào mà không sửa core. Làm platform trước, vertical sau. Mỗi use case hoặc org là một **Template**.

**Isolation rule:** use case mới chỉ thêm file trong `templates/<name>/`. Ngoại lệ duy nhất là cần một loại connector mới. Hai Template chỉ dùng cho test, `_sample` và `_sample_b`, chứng minh quy tắc này.

**Trạng thái hiện tại:**

- GSM là vertical đầu tiên. GSM v0 (hero flow tuần 1) chuyển sang nhánh legacy. GSM Template v1 được xây ở giai đoạn vertical, sau khi qua cổng platform (§5).
- Sự kiện 19/10/2026 dành cho lãnh đạo (chính) và người dùng nghiệp vụ. Nội dung: GSM v1 kèm màn cấu hình lại agent trực tiếp.
- [Spec 178](specs/178-delete-gsm-template.md): demo xong, Template GSM đã xóa; repo tập trung vào nền tảng chung.
- Lịch do Project Lead quản lý; tài liệu không tự đặt ngày.

**Không thuộc scope:**

- Shared VM, computer use/cloud desktop/browser execution, teach-by-demonstration.
- Tự động monitoring hoặc secretary intake Teams group chat.
- Không thêm lint/formatter; không đầu tư CI.
- CD và deploy tạm dừng; site `cai.hcao.site` tắt.

**Dữ liệu:** connector chạy thật, dữ liệu demo tổng hợp. Không dùng dữ liệu công ty thật trong repo.

## 2. Khái niệm cốt lõi

| Khái niệm | Tóm tắt | Nguồn |
| --- | --- | --- |
| **Template** | Profile của một org hoặc use case. Gồm member (agent + profile theo role của con người), binding tool/nguồn, skill (hướng dẫn quy trình bind cho agent, không cấp quyền), role và business rule, luồng phê duyệt và effect, trigger, knowledge/fixture, eval. Chỉ là dữ liệu. Định nghĩa có version thuộc org gốc, không có `org_id`; org dùng nó ghim version và điền slot (org gốc tự dùng, org con do org gốc mở). Khai báo role, không grant cho người cụ thể. Sau lần seed đầu, DB là nguồn sự thật; có lệnh export ra file. | ADR 009 §2, ADR 016 |
| **Member** | Một loại profile cho con người và agent: vị trí, trách nhiệm, tuyến báo cáo, role. Agent có thêm instructions/model/tools và có người giám sát là con người. Con người không báo cáo cho agent. | ADR 009 §3 |
| **Assignment** | Cơ chế giao việc duy nhất, hai chiều giữa con người và agent. Chờ input, phê duyệt và handoff là các loại assignment. Routing theo role: agent đề xuất người nhận, con người xác nhận. | ADR 009 §3 |
| **Corpus + chiến lược** | Knowledge được phục vụ theo `full_context`, `indexed` hoặc `live` (làm sau), do Template chọn cho từng corpus. Quyền cấp theo corpus. Số liệu đi qua tool. | ADR 010 |
| **Connector** | Code platform trong connector library; Template chỉ binding. | ADR 009 §2 |

## 3. Quy tắc áp dụng cho mọi feature

- Kiểm quyền ở backend. Ẩn nút hay hiện nhãn role trên UI không phải là enforcement. SSO chứng minh danh tính, không quyết định mọi quyền trên tài nguyên.
- Cấu hình agent/tool, output của model và nội dung từ bên ngoài không tự cấp quyền. Approval không ghi đè một quyết định từ chối của authorization.
- Tách quyền đọc nguồn, quyền dùng dữ liệu khi xử lý và quyền công bố kết quả. Quyền của một run = requester ∩ agent ∩ task; delegation chỉ thu hẹp.
- Chỉ con người phê duyệt. Agent không tự escalate. Con người chịu trách nhiệm cho mọi effect.
- Mọi route API phải gọi authorization. Route-coverage test enforce điều này (§5).
- Lưu hành động, trạng thái và kết quả đủ để khôi phục và đối chiếu. Notification hay telemetry không phải nguồn trạng thái duy nhất.
- Request lặp, phản hồi muộn, quyền thay đổi, timeout và external effect chưa rõ đều phải có hành vi được spec; không mặc định retry mọi thứ.
- Không để lộ credential trong prompt, source code, error hay report. Nội dung từ nguồn ngoài là dữ liệu, không phải chỉ dẫn cho hệ thống.
- Core không chứa code riêng của một kịch bản; mọi thứ riêng của use case nằm trong Template.
- Một feature chỉ Done khi đạt acceptance đã duyệt, có evidence, được review theo CONTRIBUTING và tài liệu liên quan đã cập nhật.

## 4. Trạng thái F01–F34

Trạng thái "Code 24/09" là kết quả kiểm code tại 41d2993.

| F | Tên | Code 24/09 | Quyết định | Ghi chú |
| --- | --- | --- | --- | --- |
| F01 | Workspace dùng chung | Một phần | **Core** | Bỏ widget mock. Thêm danh bạ member và danh sách task chung cho người và agent. Danh sách màn chờ mockup UI |
| F02 | Conversation / group chat | Một phần | **Core** | Chat 1:1 đã có. Group conversation là bước 7 |
| F03 | Task và kết quả | Đã chạy | **Core** | Người nhận việc có thể là người hoặc agent; con người hoàn thành việc trong tab Tasks |
| F04 | Routine | Đã chạy | **Core** | Tách khỏi agent headline; thành trigger lịch tổng quát |
| F05 | Agent registry/config | Đã chạy | **Core** | Thêm kiểm `agent.configure`/`agent.read`. Người giám sát tự có quyền đọc agent; lưu cấu hình trực tiếp chỉ role khai `agent.configure` (admin), người giám sát gửi yêu cầu duyệt (Spec 058 §12) |
| F06 | Template | Chưa có | **Core (định nghĩa lại)** | Theo ADR 009 §2; không còn là "team template" |
| F07 | Cấu hình qua conversation | Chưa có | Legacy | Tạo Template không cần code để sau |
| F08 | Agent Studio | Mock | Legacy | |
| F09 | Output, sources, delegated work | Đã chạy | **Core** | |
| F10 | Admission và vòng đời run | Đã chạy | **Core** | Thêm lease/reclaim cho request bị kẹt (B3) |
| F11 | Agent runtime + tool loop | Đã chạy | **Core** | Thêm loop budget (B4) |
| F12 | Delegation qua coordinator | Đã chạy | **Core** | Thêm dispatch song song |
| F13 | Checkpoint / cancel / recovery | Một phần | **Core** (phần đã có) | Chưa thêm pause/retry |
| F14 | Context Builder | Một phần | **Core** | Thêm member profile theo quy tắc visibility |
| F15 | Session state | Một phần | **Core** (phần đã có) | Chưa làm compaction |
| F16 | Persistent memory | Chưa có | Legacy | |
| F17 | Skills có sẵn | Một phần (catalog trống) | **Core (skill trong Template, 25/09)** | Project Lead chốt 25/09/2026: skill là một phần của Template (`skills/`), bind cho agent, pin theo Template version; xem [ADR 009 — bổ sung 25/09](decisions/009-platform-first-scope-reset.md#bổ-sung-25092026--skill-thuộc-template) |
| F18 | Skill synthesis | Chưa có | Legacy | Vẫn legacy sau bổ sung 25/09 |
| F19 | RAG ingestion | Một phần | **Core** | Theo ADR 010. Ingest thủ công; sửa B6; thêm `org_id` |
| F20 | RAG retrieval | Một phần | **Core** | Chiến lược theo corpus, nhiều corpus, luật evidence |
| F21 | Integration framework | Một phần | **Core** | Connector library + port. Hướng đã quyết 25/09/2026: [ADR 011](decisions/011-tool-platform-and-connector-framework.md), [Spec 010](specs/010-f21-tool-catalog.md) |
| F22 | SharePoint connector | Scaffold | Legacy | Google (ADR 008) giữ trong core |
| F23 | Teams gateway | Chưa có | Legacy | |
| F24 | SSO và Settings | Mock | Hoãn | Giữ login demo tới khi có SSO; Settings mock sang legacy. Một phần SSO đưa vào làm qua [Spec 057](specs/057-google-sign-in-and-meetings.md): đăng nhập bằng tài khoản Google cho từng người (song song bộ chọn người mẫu ở local/test/demo); SSO doanh nghiệp khác và Settings vẫn hoãn |
| F25 | RBAC framework | Một phần | **Core** | Grant theo role từ Template; đóng governance gaps |
| F26 | Human approval và input | Đã chạy | **Core** | Thành các loại assignment |
| F27 | Audit và credentials | Một phần | **Core** (audit) | Chưa làm vault |
| F28 | Observability | Một phần (dashboard quản trị chỉ đọc) | **Core (dashboard chỉ đọc, 26/09)** | Quay lại dưới dạng dashboard quản trị chỉ đọc theo org ([Spec 013](specs/013-admin-dashboard.md)): run/hàng đợi, phê duyệt, kết nối MCP, audit, lịch sử Template; chỉ metadata. LangSmith làm sau (spec riêng): hiện chỉ có `trace_id` = `run_id` và link theo `CAI_TRACE_URL_TEMPLATE`, tracing tắt mặc định. Usage/cost chưa có |
| F29 | Harness evaluation | Tối thiểu | Ngoài scope platform | Team AI xây eval runner riêng; dataset GSM sang legacy |
| F30 | Prompt template eval | Chưa có | Legacy | |
| F31 | Agent/team template eval | Chưa có | Legacy | Eval Template thuộc luồng việc của team AI |
| F32 | RAG và skill eval | Chưa có | Legacy | Retrieval eval: ADR 010 §5 |
| F33 | Platform persistence | Đã chạy | **Core** | |
| F34 | Test, CI, demo environment | Một phần | **Core** (test/E2E) | CD/deploy tạm dừng |

## 5. Giai đoạn platform

Thứ tự công việc (không kèm lịch):

1. **Tài liệu:** ADR 009/010, scope v1.0, domain model, AGENTS.md, đánh dấu superseded.
2. **Legacy:** ✅ nhánh `legacy/full-scope` tại `0e33a68` (24/09/2026).
3. **Cắt:** xóa các feature legacy, các màn mock, thư mục chỉ có `.gitkeep`, nội dung GSM v0 (corpus, fixture, headline, prompt, eval dataset, script demo, policy demo).
   - Trạng thái 25/09/2026: ✅ phần backend, cấu hình, tool, eval và tài liệu demo đã gỡ trên nhánh `feat/platform-core` (Spec 009 Phase F), **chờ merge**. Màn mock FE chưa cắt: FE chỉ giữ build/test pass, chờ mockup UI (bước 6).
4. **Core (cần spec trước):**
   - Trạng thái 25/09/2026: ✅ [Spec 009](specs/009-platform-core.md) phase A–F đã làm trên nhánh `feat/platform-core`, **chờ merge**. Còn mở: FE chưa nối (chữ theo kịch bản và persona GSM cũ vẫn nằm trong FE), E2E Playwright chưa cập nhật theo Template mẫu.
   - Tách GSM khỏi core: handoff HR → effect/assignment tổng quát; bỏ agent ID hardcode; chữ theo kịch bản trên FE lấy từ config.
   - Định dạng và loader Template; seed và export; hai Template `_sample` và `_sample_b`.
   - Member thống nhất, sơ đồ tổ chức, người giám sát agent.
   - Assignment hai chiều; routing theo role; human hoàn thành task trong tab Tasks.
   - Cơ chế chung: dispatch song song; nhiều corpus kèm chiến lược theo corpus; trigger lịch; cổng "có điều tra không?" trước orchestration; effect tổng quát tới một role.
   - Grant theo role; gắn người vào role bằng seed file theo môi trường.
5. **Hardening:**
   - **Governance gaps** (làm trước): kiểm quyền cho config editor; kiểm quyền cho cancel/notification; đưa audit vào routine và worker; tôn trọng approval rule; `CAI_ENV` bắt buộc; route-coverage test (gọi mọi route bằng tài khoản không quyền, mong đợi 403).
   - Idempotency (B2), lease/reclaim request (B3), loop budget (B4), độ bền của worker (B5), event bị rơi (B7), effect theo revision (B8), chunk ID trùng (B6), E2E cập nhật.
     - Trạng thái 25/09/2026: B2, B3, B4, B5, B7, B8 đã làm trên nhánh `feat/platform-core` (migration 0017, [platform core §11](implementation/platform-core.md#11-hardening-bước-5-b2-b3-b5-b7-b8)), **chờ merge**. Còn B6 và E2E.
     - Trạng thái 25/09/2026 (Phase H): approval rule trong Template (corpus nhạy cảm, giao việc cho role), agent xin duyệt một bước, backoff giữa các lượt thử của worker đã làm trên nhánh `feat/platform-core` (migration 0018, [platform core §12](implementation/platform-core.md#12-lớp-duyệt-approval-rule-của-template-agent-xin-duyệt-backoff-phase-h)), **chờ merge**; FE chưa hiển thị loại approval mới.
   - Bỏ khỏi đợt này: CD/VPS/`.env`, performance (B12), downgrade migration.
6. **Bề mặt và FE:** tab Tasks chung, danh bạ member, notification; sửa lỗi FE (`dev_fe` đã vào `main` qua PR #51; 11 test FE bị xóa không khôi phục). Danh sách màn chờ mockup UI.
7. **Group conversation.**

**Cổng kết thúc giai đoạn platform:**

- Không còn code GSM hay code riêng kịch bản trong core.
- `_sample` và `_sample_b` chạy end-to-end; toàn bộ test và E2E pass với cả hai.
- Governance gaps đã đóng; route-coverage test xanh.
- Member, assignment và routing theo role hoạt động trong cả hai Template mẫu.

## 6. Để sau, có chủ đích

- **Giai đoạn vertical (GSM v1):** căn chỉnh với charter, Policy/Notification agent, trigger theo ngưỡng metric, policy corpus, T01/T02.
- **Knowledge:** sync incremental theo lịch, kiểm ACL của nguồn, chiến lược `live`. Hybrid/rerank và so sánh embedding làm sau khi có retrieval eval.
- **Member:** scope (vùng phụ trách), sở thích và chuyên môn, người nhận thay thế.
- **Khác:** tạo Template không cần code, màn admin gắn người vào role (khi có SSO), eval runner (team AI), observability.

## 7. Câu hỏi mở

| # | Câu hỏi | Chặn |
| --- | --- | --- |
| O1 | Schema file của Template | Spec bước 4 |
| O2 | **Đã quyết 25/09/2026** — [ADR 011](decisions/011-tool-platform-and-connector-framework.md): connector type là code platform, Template chỉ binding (không catalog DB); credential một bộ `env:` mỗi deployment, OBO sau SSO; MCP sau cổng platform, bắt đầu một family chỉ đọc; ghi ra ngoài qua effect; `tool.execute` trên `tool:<tool_id>`. Còn mở: D9–D13 của ADR 011, tổng quát hóa `read_metrics` | Spec M1 (sau cổng platform) |
| O3 | Danh sách màn hình | Bước 6, chờ mockup UI |
| O4 | Thiết kế group conversation | Bước 7 |
| O5 | Quy tắc "owner luôn truy cập item của chính mình" để giảm số grant | Spec bước 4 (đề xuất, chưa chốt) |
| O6 | Q01/Q07/Q09/Q10 cũ: physical fields, budget/timeout, deployment, thông số SSE | Task liên quan |

Q02/Q03 cũ đã có hướng trong ADR 009 §3 và policy decisions. Q04/Q05 cũ chuyển sang giai đoạn vertical, hoặc bị thay bởi ADR 008. Q06 cũ được thay bởi O1/O3/O4. Q08 cũ: phần knowledge chốt ở ADR 010, phần memory và skill synthesis sang legacy; skill có sẵn thành skill trong Template (25/09/2026). Q11 cũ thuộc team AI. Q12 cũ: lịch do Project Lead quản lý.

## 8. Cách giao task

Mỗi task phải có Fxx hoặc bước, mục tiêu, spec/version, allowed paths, contract/dependency, acceptance, người review và phần ngoài phạm vi. Không coi cả một Fxx là lệnh code không giới hạn. Task thuộc bước 4 cần spec đã duyệt.

Đọc tiếp: [Domain model](domain-model.md), [Module contracts](module-contracts.md), [Testing](testing.md), [policy decisions](decisions/policy-framework-decisions.md).
