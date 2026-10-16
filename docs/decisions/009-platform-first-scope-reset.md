# ADR 009 — Reset scope: platform trước, Template theo use case, agent là đồng nghiệp

- Trạng thái: Accepted — Project Lead chốt trong trao đổi ngày 24/09/2026. **Sửa đổi 02/10/2026** (hai lớp duyệt: agent
  chỉ xin duyệt bước rủi ro) — xem [sửa đổi](#sửa-đổi-02102026--agent-chỉ-xin-duyệt-bước-rủi-ro). **Mục "Một cấp" ở §2
  bị thay bởi [ADR 016](016-template-definitions-and-child-orgs.md)** (Project Lead duyệt 16/10/2026).
- Ngày soạn: 24/09/2026
- Decision owner: Project Lead
- Người/ngày phê duyệt: Project Lead, 24/09/2026 (trong trao đổi); văn bản chờ Project Lead review khi mở PR
- Spec liên quan: [Scope v1.0](../scope.md), [ADR 010 — Knowledge](010-knowledge-retrieval-strategies.md), spec bước 4 (chưa viết)

## Bối cảnh

Đã xác nhận (kiểm trên `main` tại 41d2993, 24/09/2026):

- Scope v0.2 có 34 feature (F01–F34). Theo code: 9 đã chạy thật, 14 một phần, 2 chỉ là màn mock, 9 chưa có. Nhiều màn FE dùng dữ liệu mock.
- Core bị gắn chặt vào kịch bản GSM. 13 file backend (ngoài test) chứa logic riêng của GSM/HR: handoff HR trong `governance/approvals/handoff_gates.py` và `persistence/handoff.py`, agent headline trong `harness/coordination/graphs.py` và `runner.py:181`, route `api/headline.py`. 37 trên khoảng 50 file test dùng kịch bản hero; FE cũng có danh sách agent và chữ GSM hardcode.
- Project Lead xác định **nguyên nhân gốc**: core được xây quanh một kịch bản trước khi có platform tổng quát. Đáng lẽ phải hoàn thiện chức năng platform trước, rồi mới xây theo chiều dọc cho từng use case.
- Scope v0.2 §1 cam kết "final PoC bao phủ toàn bộ scope được duyệt"; roadmap bác bỏ "hero flow only = PoC done". ADR này thay các cam kết đó.
- Sự kiện ngày **19/10/2026** dành cho lãnh đạo (đối tượng chính) và người dùng nghiệp vụ. Các mốc khác do Project Lead quản lý và điều chỉnh theo tốc độ team; tài liệu không tự đặt lịch.

## Phương án đã xem xét

Các phương án dưới đây được đưa ra và chọn trong trao đổi ngày 24/09/2026:

| Câu hỏi | Phương án | Chọn |
| --- | --- | --- |
| Hình dạng sản phẩm | Giải pháp một vertical; platform thu hẹp; showcase; giữ nguyên scope | Platform thu hẹp, tập trung một vertical |
| Vertical | Đổi sang domain khác; giữ GSM | Giữ GSM. Phương án domain mới đã cân nhắc rồi bỏ |
| GSM trong giai đoạn platform | Giữ làm Template v0 trong `main`; chuyển sang legacy | Chuyển legacy; GSM v1 xây lại thành Template ở giai đoạn vertical |
| Tầng Template | Blueprint + profile (2 cấp); tách org profile và use case; một cấp | Một cấp (thay bởi ADR 016, 16/10/2026) |
| Template là gì | Dữ liệu; thư mục có thể chứa code adapter | Chỉ dữ liệu |
| Feature bị cắt | Xóa; đóng băng; ẩn sau flag | Xóa khỏi `main`, giữ ở nhánh legacy |

## Quyết định

### 1. Nguyên tắc

1. **Product principle — agent là đồng nghiệp** (khớp khẩu hiệu "Agents as Coworkers" của charter). Con người và agent dùng chung một mô hình thành viên, một sơ đồ tổ chức, một cơ chế giao việc và các bề mặt workspace.
2. **Platform principle.** cAI là platform linh hoạt, áp dụng được bất kỳ use case nào mà không sửa core. Làm platform trước, vertical sau.
3. **Isolation rule.** Thêm một use case mới chỉ cần thêm file trong `templates/<name>/`, không sửa `backend/`, `apps/web/src` hay migration. Ngoại lệ duy nhất: use case cần một **loại connector mới**. Quy tắc được chứng minh bằng hai Template chỉ dùng cho test, `_sample` và `_sample_b`, cố ý khác nhau về số agent, dạng delegation, role nhận việc và corpus.

### 2. Template

- **Định nghĩa:** Template là profile của một tổ chức hoặc một use case. Mỗi use case/org có một Template. Template gồm:
  - thành viên: agent và *profile theo role* của con người;
  - binding tới tool và nguồn dữ liệu;
  - role, quyền và business rule;
  - luồng phê duyệt và effect;
  - trigger;
  - knowledge và fixture;
  - eval.
- **Chỉ là dữ liệu** (JSON/YAML). Connector là code của platform nằm trong connector library; Template chỉ *binding* tới connector.
- ~~**Một cấp.** Mỗi Template thuộc đúng một org (`org_id`). Tái sử dụng cho org khác bằng cách copy (export/import thành version mới).~~ **Superseded** bởi [ADR 016](016-template-definitions-and-child-orgs.md) (16/10/2026): Template là định nghĩa có version thuộc org gốc, không có `org_id`; org gốc dùng chính nó, org con ghim version và điền slot.
- **Khai báo role, không cấp quyền cho người cụ thể.** Người thật được gắn vào role lúc chạy: hiện bằng seed file theo môi trường, sau này bằng màn admin khi có SSO. Người thật không bao giờ nằm trong git; git chỉ chứa người demo tổng hợp.
- **Nguồn sự thật.** Template được viết thành file trong `templates/<name>/` và seed vào DB. Sau lần seed đầu, **DB là nguồn sự thật**; có lệnh export để ghi Template đã tinh chỉnh ngược ra file cho git. Config editor tinh chỉnh agent lúc chạy. Tạo Template không cần code (qua UI hoặc chat) để sau.
- **Không thuộc Template:** code, màn UI, migration DB, secret/credential (Template chỉ tham chiếu connection; credential nằm trong môi trường), và grant cho người cụ thể.

### 3. Thành viên, giao việc, routing, visibility

- **Một loại member profile** cho cả con người và agent: vị trí, trách nhiệm, tuyến báo cáo, role. Agent có thêm instructions, model và tools. Nền dữ liệu đã có: bảng `principals` dùng chung (`kind` = `user | agent | service`).
- **Một sơ đồ tổ chức.** Mỗi agent có một người giám sát là con người, sở hữu cấu hình của agent và là điểm escalate. Agent có thể dẫn agent khác. Con người không báo cáo cho agent. Người giám sát tự động có quyền cấu hình agent của mình; quyền này cũng có thể cấp cho role khác (ví dụ tester).
- **Giao việc (assignment) là cơ chế chung.** Con người và agent đều giao và nhận việc. Chờ input, phê duyệt và handoff là các *loại* assignment. Giao việc cho người ngoài chuỗi của requester phải qua phê duyệt. Con người hoàn thành việc agent giao trong tab Tasks: ghi kết quả, đánh dấu *xong* hoặc *không làm được*. Kết quả đánh thức run đang chờ như kết quả của một specialist.
- **Routing theo role.** Agent đề xuất người nhận, con người xác nhận trong phê duyệt. Thành viên không khả dụng bị loại khỏi danh sách ứng viên. Có 0 hoặc từ 2 ứng viên trở lên thì agent hỏi requester, không đoán. Escalate theo tuyến báo cáo chỉ khi con người yêu cầu. Scope (vùng/khu vực phụ trách) chưa làm.
- **Visibility.** Agent thấy thành viên đúng như requester thấy, thu hẹp thêm bởi grant của agent. Danh bạ (tên, vị trí, team, role, tuyến báo cáo) hiển thị cho cả org. Cấu hình đầy đủ của agent cần quyền xem (`agent.read`).
- **Các quy tắc giữ bất đối xứng** (không đổi so với [policy decisions](policy-framework-decisions.md)):
  - chỉ con người phê duyệt;
  - quyền của agent ≤ requester ∩ agent ∩ task, và delegation không tăng quyền;
  - agent không tự escalate;
  - con người chịu trách nhiệm cho mọi effect.

### 4. Phạm vi

- **Giữ trong core:** các feature đã chạy hoặc chạy một phần mà tổng quát cho mọi use case. F06 quay lại dưới dạng Template.
- **Chuyển sang legacy:** F07, F08, F16–F18 (F17 quay lại core dưới dạng skill trong Template, xem [bổ sung 25/09/2026](#bổ-sung-25092026--skill-thuộc-template)), SharePoint scaffold (F22), F23, Settings mock (F24), F28, F30–F32, các màn mock và toàn bộ nội dung GSM v0.
- **Giai đoạn vertical:** nội dung GSM Template v1, gồm căn chỉnh với charter (charter script do team của Project Lead đang thảo luận), Policy/Notification agent, trigger theo ngưỡng metric, policy corpus, T01/T02.
- **Eval runner** không thuộc scope platform; team AI xây như một luồng việc riêng.
- Chi tiết từng feature: [Scope v1.0 §4](../scope.md).

### 5. Legacy

Nhánh `legacy/full-scope` đã được tạo và push ngày 24/09/2026 từ `main` tại `0e33a68`. Commit này đã gồm `dev_fe` (PR #51, merge 24/09, Project Lead approve). Code bị cắt vẫn khôi phục được từ nhánh này và từ lịch sử git. Chỉ mang một phần về `main` khi Template thực sự cần.

PR #51 đã xóa 11 file test FE (commit `01ba308`). Project Lead quyết định không khôi phục các file này; E2E và test backend là lớp kiểm chứng cho flow thật.

### 6. Thứ tự công việc (không kèm lịch)

1. Ghi quyết định: ADR 009/010, scope v1.0, domain model, AGENTS.md, đánh dấu superseded cho roadmap/todo/spec.
2. Tạo nhánh legacy.
3. Cắt feature và chuyển nội dung GSM v0 sang legacy.
4. Core: tách GSM khỏi core; định dạng và loader Template; mô hình member thống nhất và sơ đồ tổ chức; assignment làm cơ chế duy nhất cùng routing theo role; `_sample` và `_sample_b`. **Cần spec riêng trước khi code.**
5. Hardening: gồm governance gaps, xem Scope v1.0 §5.
6. Bề mặt workspace và FE: chờ mockup UI của Project Lead.
7. Group conversation.

**Cổng kết thúc giai đoạn platform (bắt đầu GSM v1 khi đạt đủ):**

- Không còn code GSM hay code riêng kịch bản trong core.
- `_sample` và `_sample_b` chạy end-to-end; toàn bộ test và E2E pass với cả hai.
- Governance gaps đã đóng; route-coverage test xanh.
- Member, assignment và routing theo role hoạt động trong cả hai Template mẫu.

### 7. Không đổi

- [Policy framework decisions](policy-framework-decisions.md) và evaluator: fail-closed, requester ∩ agent, delegation chỉ thu hẹp.
- Contract nền tảng của [ADR 004](004-week1-contract-alignment.md): queue FIFO, SSE/outbox/replay, approval payload, handoff status, execution scope. Phần gắn với GSM trong ADR 004 và Spec 002/006 thành tài liệu tham khảo cho GSM v1.
- ADR 005 (persistence/RAG stack), ADR 006 (UI stack), ADR 007 (runtime config) và ADR 008 (Google làm nguồn demo).
- Không đầu tư CI. CD không phải trọng tâm lúc này; site `cai.hcao.site` tạm dừng.

## Lý do và hệ quả

**Lý do do Project Lead xác nhận:**

- Vấn đề chính là scope quá rộng.
- Core gắn với một kịch bản thì không mở rộng được.
- Cấu hình Template sẽ dễ hơn nhiều khi đã có platform.
- Muốn xây một platform để "áp dụng bất kỳ use case cụ thể nào một cách liền mạch", trong đó con người và agent được đối xử như đồng nghiệp.

**Phân tích để review:**

- Bước 4 là thay đổi lớn nhất: đổi handoff HR thành effect/assignment tổng quát và viết lại khoảng 37 file test sang Template mẫu. Rủi ro cao nhất nằm ở đây, nên cần spec trước khi code.
- Khi GSM chuyển sang legacy, `main` không còn flow demo nghiệp vụ cho tới khi có GSM v1. `_sample` chạy được ở local cho dev/E2E nhưng không đem đi trình diễn.
- Sự kiện 19/10 phụ thuộc việc qua cổng platform rồi xây GSM v1. Phương án dự phòng về nội dung demo do Project Lead quyết.
- Bỏ màn mock làm FE team mất phần việc cũ. Việc mới: bề mặt thật và sửa lỗi FE, chờ mockup UI.
- Chữ "template" trong F30 (prompt template eval, đã sang legacy) không còn dùng. Từ nay **Template** chỉ mang nghĩa trong ADR này.

## Bổ sung 25/09/2026 — skill thuộc Template

- Trạng thái: Accepted — Project Lead chốt trong trao đổi ngày 25/09/2026.
- **Skill là một phần của Template.** Template khai skill trong `skills/<skill_id>.md` (front matter + hướng dẫn Markdown) và agent member bind skill bằng `skills: [skill_id]`. Skill được lưu trong nội dung Template version, tính vào digest, export/seed lại được như mọi phần khác.
- **F17 (skill có sẵn) quay lại scope platform** dưới dạng skill trong Template. **F18 (skill synthesis từ trace) vẫn là legacy.**
- Nguyên tắc cũ của [ADR 003](003-templates-and-skills.md) vẫn áp dụng: skill là hướng dẫn quy trình, không phải tool; không cấp quyền, không mang credential; có version (chính là Template version chứa skill).
- Định dạng, luật validate và hành vi runtime: [Spec 009 §1](../specs/009-platform-core.md#skill-trong-template-bổ-sung-25092026), [platform core §1](../implementation/platform-core.md#skill).

## Bổ sung 25/09/2026 — hai lớp duyệt

- Trạng thái: Accepted — Project Lead chốt trong trao đổi ngày 25/09/2026.
- **Hai lớp, một chiều.** Approval rule của platform/Template là sàn mà agent không bỏ qua được. ~~Agent được thêm điểm duyệt cho bước nó thấy rủi ro hoặc chưa rõ~~ *(bị thay bởi [sửa đổi 02/10/2026](#sửa-đổi-02102026--agent-chỉ-xin-duyệt-bước-rủi-ro))*, không bao giờ bỏ điểm duyệt bắt buộc.
- **Agent xin duyệt một bước.** Agent có thêm outcome "xin duyệt bước này", kèm mô tả rõ bước và lý do. Run dừng ở wait approval; proposal được tạo (digest theo nội dung, có audit, người duyệt là requester theo [policy decisions](policy-framework-decisions.md)). Duyệt → run làm tiếp đúng bước như đã mô tả. Từ chối hoặc yêu cầu sửa → run nhận quyết định (ghi chú khi yêu cầu sửa là input) và không được làm bước đó. Duyệt không cấp quyền mà run chưa có.
- **Approval rule của Template, v1 đúng hai loại:**
  - *Corpus nhạy cảm:* truy xuất corpus được đánh dấu cần duyệt dừng chờ duyệt trước khi chạy; đã duyệt thì giữ cho tới hết run (theo run + corpus).
  - *Giao việc cho role:* mọi human task (và effect) giao cho role được khai cần duyệt phải được duyệt, kể cả khi người nhận nằm trong chuỗi của requester.
- Cú pháp, cách thực thi và hành vi: [platform core §12](../implementation/platform-core.md#12-lớp-duyệt-approval-rule-của-template-agent-xin-duyệt-backoff-phase-h).

## Sửa đổi 02/10/2026 — agent chỉ xin duyệt bước rủi ro

- Trạng thái: Accepted — Project Lead chốt trong trao đổi ngày 02/10/2026 (Q2). Sửa câu "Agent được thêm điểm duyệt cho bước
  nó thấy rủi ro hoặc chưa rõ" của [bổ sung 25/09/2026 — hai lớp duyệt](#bổ-sung-25092026--hai-lớp-duyệt); câu cũ giữ lại,
  gạch bỏ.
- **Agent chỉ được thêm điểm duyệt cho bước** thay đổi dữ liệu hoặc hệ thống, không đảo ngược được, hoặc vượt phạm vi việc
  được giao.
- **Không xin duyệt bước chỉ đọc.** Platform trả yêu cầu đó lại cho model (không tạo phiếu duyệt, không hiện thẻ duyệt).
- **"Chưa rõ" thì hỏi requester** (`human_request` wait `input`), không dùng điểm duyệt.
- Không đổi phần còn lại: approval rule của platform/Template vẫn là sàn agent không bỏ được; duyệt không cấp quyền.
- Đã cài đặt (prompt + kiểm ở graph): [platform core §38](../implementation/platform-core.md#xin-duyệt-chỉ-cho-bước-rủi-ro-tool-không-bind-ab-04-ab-21-ab-31).

## Bổ sung 26/09/2026 — F28 quay lại dưới dạng dashboard chỉ đọc

- Trạng thái: Accepted — Project Lead duyệt [Spec 013](../specs/013-admin-dashboard.md) ngày 26/09/2026.
- **F28 (observability) quay lại scope platform** dưới dạng dashboard quản trị **chỉ đọc** theo org: quyền `admin.view` trên org, cấp qua role trong `roles.yaml`; chỉ metadata (ID, trạng thái, thời gian, người, lý do, mã lỗi); không có thao tác quản trị.
- **LangSmith làm sau.** Spec 013 chỉ chuẩn bị chỗ nối: `trace_id` ổn định (= `run_id`), link trace theo `CAI_TRACE_URL_TEMPLATE`, `CAI_TRACING_ENABLED` mặc định tắt. Bật gửi trace ra ngoài và đo usage/cost cần spec và chính sách dữ liệu riêng.
- Cài đặt: [platform core §15](../implementation/platform-core.md#15-dashboard-quản-trị-chỉ-đọc-spec-013).

## Ghi chú 29/09/2026 — sandbox chạy code không phải Shared VM / computer use

- Trạng thái: ghi chú kèm [Spec 024](../specs/024-agent-code-sandbox.md) (Project Lead duyệt thiết kế 29/09/2026); không đổi quyết định bỏ Shared VM, computer use, teach-by-demo.
- Tool built-in `code_sandbox` chạy code của model trong OpenAI Code Interpreter: không desktop, không phiên người dùng, không mạng, không credential, vòng đời theo cây run, dữ liệu vào chỉ là file của run mà run được phép thấy. Không điều khiển ứng dụng hay máy của người dùng, không ghi ra hệ thống ngoài (ghi vẫn chỉ qua effect).
- Agent nào có sandbox do Template quyết định (không mặc định); mọi lần chạy code được audit và cite như nguồn. Cài đặt: [platform core §24](../implementation/platform-core.md#24-sandbox-chạy-code-cho-agent-spec-024).

## Quan hệ với quyết định khác

- **Thay thế:** [Scope v0.2](../scope.md) (được viết lại thành v1.0); [roadmap](../../roadmap.md) và [todo](../../todo.md) như kế hoạch hiện hành; phần "team template" và skill synthesis của [ADR 003](003-templates-and-skills.md).
- **Chuyển thành tài liệu tham khảo cho GSM v1:** [Spec 002](../specs/002-gsm-week1.md), [Spec 006](../specs/006-demo-data.md), [lưu ý demo GSM](week1-gsm-demo-reminders.md).
- **Liên quan:** [ADR 010](010-knowledge-retrieval-strategies.md) (knowledge). Integrations có một thành viên team đang làm; sẽ quyết định riêng.
