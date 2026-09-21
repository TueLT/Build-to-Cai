# Scope tính năng cAI

> Draft v0.2 — 18/09/2026 — chờ Project Lead và team lead review. Đây là bản mở rộng scope để team và AI coding agent cùng tham chiếu, không phải xác nhận feature đã triển khai. Mã F01–F34 giữ nguyên theo [roadmap](../roadmap.md).

## 1. Mục tiêu, trạng thái và ranh giới

cAI là platform cộng tác giữa con người và nhiều agent trong doanh nghiệp. Người dùng chat trực tiếp với agent hoặc giao việc để hệ thống điều phối; agent dùng context, knowledge và tool theo quyền, có thể cần con người phản hồi/duyệt, rồi trả kết quả có nguồn và lịch sử kiểm chứng.

**Đã xác nhận:** final PoC bao phủ toàn bộ scope được duyệt; tuần 1 có deadline **22/09/2026**, ưu tiên hoàn thiện scope và một hero flow. Hero flow tuần 1 đã chọn: GSM, routine headline fixture → hỏi tiếp → coordinator → specialist SharePoint và KB → human approval → tạo task/notification cho nhân lực rồi dừng. SharePoint cung cấp số liệu; KB cung cấp diễn giải/evidence. Xem [ghi nhận demo](decisions/week1-gsm-demo-reminders.md). A01–A06 đã chốt theo [ADR 004](decisions/004-week1-contract-alignment.md); ngày demo cuối và định nghĩa chỉ số còn mở; kịch bản này không giới hạn toàn platform vào fleet.

**Cách đọc:** tên/năng lực các feature dưới đây kế thừa danh mục hiện có. Các mô tả hành vi, tiêu chí kiểm chứng và ranh giới kỹ thuật bổ sung trong bản này là **đề xuất để review**. `Còn mở` không có default ngầm; task phụ thuộc phải chờ quyết định. Không suy ra việc tất cả feature phải xong trong tuần 1.

**Không thuộc scope:** Shared VM, computer use/cloud desktop/browser execution; teach-by-demonstration; tự động monitoring/secretary intake Teams group chat. Vẫn có Web app, group conversation nội bộ, Teams prompt/reply gateway và skill synthesis từ execution trace. Animation không tự thành điều kiện bắt buộc của demo. Không thêm lint/formatter.

**Dữ liệu:** connector chạy thật, dữ liệu demo tổng hợp. SharePoint thật là một nguồn RAG; nội dung được chọn có thể chunk/embed/index. Quy tắc cũ “chỉ lưu reference cho mọi business data” không còn áp dụng cho toàn bộ RAG. Không tự ingest mọi tài liệu hoặc dùng dữ liệu công ty thật.

## 2. Quy tắc áp dụng cho mọi feature

- Kiểm quyền phía backend; ẩn nút hoặc nhãn role trên UI không phải enforcement. SSO chứng minh danh tính, không quyết định mọi quyền tài nguyên.
- Cấu hình agent/tool, kết quả model và external content không tự cấp quyền. Approval không ghi đè một authorization denial.
- Tách quyền đọc nguồn, dùng dữ liệu khi xử lý và công bố kết quả; policy kết hợp requester/agent/recipient còn cần chốt ở Q02.
- Lưu hành động, trạng thái và kết quả cần thiết để khôi phục/đối chiếu; notification hoặc telemetry không phải nguồn trạng thái duy nhất.
- Request lặp, người phản hồi muộn, quyền thay đổi, timeout và external effect chưa rõ phải có hành vi được spec; không mặc định retry mọi thứ.
- Không lộ credential trong prompt, memory, skill, source code, error hoặc report. Nguồn dữ liệu ngoài được coi là dữ liệu, không phải chỉ dẫn quản trị hệ thống.
- Một feature chỉ Done khi đạt acceptance được duyệt, có evidence, review theo CONTRIBUTING và doc liên quan được cập nhật.

## 3. Workspace, công việc và agent

### F01 — Workspace dùng chung

- **Actor/hành vi:** người dùng mở Web app, xem agent/hierarchy, công việc và trạng thái trong scope của mình; có điểm vào conversation, task, approval và output.
- **Dữ liệu/quyền:** projection từ registry/task/run; không lưu một trạng thái UI độc lập rồi coi đó là execution truth. Không mặc định mọi người thấy toàn bộ team.
- **Kiểm chứng đề xuất:** hai người có quyền khác nhau thấy đúng tài nguyên; trạng thái chờ/hoàn tất tương ứng backend; refresh không mất liên hệ task.
- **Phụ thuộc/còn mở:** F02/F03/F05/F25/F28; UX cuối, cách cập nhật trạng thái và detail animation ở Q06/Q10.

### F02 — Conversation và group chat

- **Actor/hành vi:** chat với agent, mở lại history, tiếp tục nhiều lượt; hỗ trợ conversation chia sẻ, lounge/group chat trong cAI. Handoff chat cho con người đọc, không gửi như một agent.
- **Dữ liệu/quyền:** lưu tác giả, thứ tự, nội dung/attachment reference và liên kết run nếu có. Quyền list metadata, đọc transcript và gửi message phải được phân biệt nếu policy yêu cầu.
- **Kiểm chứng đề xuất:** history đúng conversation; không trộn người/agent; request gửi lặp không tạo công việc ngoài ý muốn; kênh history, stream và replay có cùng giới hạn disclosure.
- **Phụ thuộc/còn mở:** F10/F15/F25/F33; khi nào message tạo run/task, group routing, message đang chạy bị nối tiếp/xếp hàng/steer ra sao: Q01/Q06.

### F03 — Task và kết quả

- **Actor/hành vi:** giao mục tiêu cho agent chỉ định hoặc để hệ thống chọn; xem tiến độ, run liên quan, kết quả và yêu cầu can thiệp.
- **Dữ liệu/quyền:** Task là công việc theo góc nhìn người dùng; Run là lần thực thi. Business status được liên hệ với run, không cho hai module tự ghi ngược nhau.
- **Kiểm chứng đề xuất:** đi từ request đến task/run/output; task lỗi/chờ không hiển thị thành công; chỉ audience hợp lệ được xem kết quả.
- **Phụ thuộc/còn mở:** F10–F13/F25/F33; task có bắt buộc cho mọi lượt chat, nhiều run ảnh hưởng status thế nào: Q01.

### F04 — Routine

- **Actor/hành vi:** người có quyền tạo/sửa, xem và bật/tạm dừng lịch giao việc; scheduler ở Task Services đưa occurrence qua admission thông thường.
- **Dữ liệu/quyền:** giữ lịch, owner, nội dung task và occurrence; lịch không bỏ qua quyền khi owner bị disable hoặc access thay đổi.
- **Kiểm chứng đề xuất:** không tạo hai công việc do cùng occurrence được xử lý lặp; hiển thị lịch sử chạy/skip/lỗi và lý do an toàn.
- **Phụ thuộc/còn mở:** F03/F10/F25/F33; timezone, overlap, catch-up, deadline và quyền của scheduled work ở Q07. Chưa mặc định cron hoặc replay tất cả lịch lỡ.

### F05 — Agent registry và configuration

- **Tuần 1, xác nhận 21/09:** tester cấu hình agent từ FE và chạy thử nhiều cấu hình; không chỉ sửa file/seed. Chi tiết lát cắt, quyền và acceptance xem [Spec 007](specs/007-week1-configuration.md). Tester sửa agent có sẵn và lưu/apply trực tiếp, không draft/approval config. Google Sheet do Project Lead quản lý riêng, không thuộc integration. Quyền tool/source và human approval nghiệp vụ giữ nguyên.

- **Actor/hành vi:** người có quyền tạo/xem/sửa agent, role chuyên môn, instructions, skill/tool selections và access/memory settings.
- **Dữ liệu/quyền:** config version có thể xác định lại; agent identity khác config version. Tool selection trong registry không thay tool catalog/schema và quyền thực thi.
- **Kiểm chứng đề xuất:** run dùng đúng config đã chọn; thay config không âm thầm đổi context của run đang chạy; người không có quyền không sửa agent.
- **Phụ thuộc/còn mở:** F17/F21/F25/F33; activation policy, quyền tạo/sửa/publish, thay đổi config giữa run và execution identity ở Q02/Q06.

### F06 — Agent/team template

- **Actor/hành vi:** dùng template team/agent có sẵn, điều chỉnh cho nhu cầu, lưu cấu hình có version để tái sử dụng và eval.
- **Dữ liệu/quyền:** team template gồm thành viên/role, instructions, skills, tools và quan hệ phối hợp; template không chứa secret và không tự cấp grant khi được áp dụng.
- **Kiểm chứng đề xuất:** dựng được team từ version xác định, biết bản nào chạy; thay template có thể so sánh qua eval F31.
- **Phụ thuộc/còn mở:** F05/F08/F17/F25/F31; format, quyền quản lý và áp dụng thay đổi vào team đang có: Q06.

### F07 — Cấu hình qua conversation

- **Actor/hành vi:** người có quyền mô tả việc tạo/sửa agent trong chat; hệ thống chuyển thành đề xuất cấu hình có cấu trúc.
- **Dữ liệu/quyền:** cùng validation, permission, version và approval policy như thao tác config trên UI; LLM chỉ đề xuất thay đổi.
- **Kiểm chứng đề xuất:** thiếu thông tin phải hỏi lại hoặc giữ draft; không áp dụng thay đổi vượt quyền hoặc khác nội dung được duyệt.
- **Phụ thuộc/còn mở:** F02/F05/F06/F25/F26; tập field được sửa qua chat và khi nào yêu cầu xác nhận: Q03/Q06.

### F08 — Agent Studio

- **Actor/hành vi:** màn hình riêng chỉnh agent/hierarchy/quan hệ bằng giao diện trực quan; dùng cùng registry/template với các màn hình cấu hình khác.
- **Dữ liệu/quyền:** map là biểu diễn config, không tự tạo thêm engine hoặc quyền chỉ vì nối edge.
- **Kiểm chứng đề xuất:** thay đổi được validate/lưu và đọc lại thống nhất; người không có quyền sửa không thể vượt qua bằng request trực tiếp.
- **Phụ thuộc/còn mở:** F05/F06/F12/F25; nghĩa edge, save/apply, xung đột cập nhật và undo ở Q06.

### F09 — Output, sources và delegated work

- **Actor/hành vi:** mở deliverable, xem nguồn hỗ trợ kết luận và công việc con được phép xem.
- **Dữ liệu/quyền:** output liên kết task/run; citation chỉ tới source/version thực sự được dùng. Có quyền xem task không mặc định đọc được mọi source, child transcript hoặc artifact.
- **Kiểm chứng đề xuất:** citation truy ngược được; source không còn khả dụng/quyền bị thu hồi có trạng thái rõ; không tạo link tải công khai để vượt access.
- **Phụ thuộc/còn mở:** F12/F20/F25/F33; output format, artifact storage và disclosure policy ở Q02/Q08/Q09.

## 4. Harness, context, memory và skills

### F10 — Admission và vòng đời run

- **Actor/hành vi:** Task Services gửi request; Coordination kiểm identity/scope/config và bắt đầu hoặc khôi phục execution. Start/Resume/Wait là lifecycle control, không phải coordinator LLM.
- **Dữ liệu/quyền:** xác định request gốc, agent/version, correlation, trạng thái và quyền hiệu lực; không tin initiator/org do người dùng tự khai trong payload.
- **Kiểm chứng đề xuất:** request được nhận có durable status; duplicate không sinh thêm run sai ý; denied không dispatch; resume chỉ áp dụng cho run/wait phù hợp.
- **Phụ thuộc/còn mở:** F05/F13/F24/F25/F33; enum, limit, run/task relationship và authority của routine ở Q01/Q02/Q07.

### F11 — Agent Runtime và tool loop

- **Actor/hành vi:** Context Builder lấy context; Model Call gọi OpenAI; Check/Record/Route validate, kiểm policy, ghi trạng thái/intent và chuyển bước: trả lời, tool, chờ, delegate hoặc kết thúc.
- **Dữ liệu/quyền:** model output là đề xuất có schema; code runtime thực thi guardrail và không dùng tự khai của model làm identity/grant.
- **Kiểm chứng đề xuất:** xử lý malformed output/tool error; outcome đi đúng nhánh; model loop dừng theo trạng thái/limit đã duyệt và giữ evidence.
- **Phụ thuộc/còn mở:** F10/F14/F21/F25/F26/F28; model/version, budget và schema outcome ở Q07/Q09.

### F12 — Delegation qua coordinator

- **Actor/hành vi:** coordinator đề xuất task cho specialist. Specialist cần hỗ trợ phải gửi coordinator để coordinator giao cho specialist khác.
- **Dữ liệu/quyền:** lưu quan hệ parent/child và intent trước dispatch; handoff gồm objective, context/evidence cần thiết và giới hạn disclosure; không chuyển toàn bộ history mặc định.
- **Kiểm chứng đề xuất:** child nhận đúng scope/config; kết quả về đúng parent; crash sau ghi intent không mất giao việc; replay không nhân đôi child; kết quả hạn chế không tự lộ cho specialist khác.
- **Phụ thuộc/còn mở:** F10/F13/F14/F25/F33; mapping child run/assignment, chờ child, fan-out và quy tắc quyền ở Q01/Q02/Q07.

### F13 — Checkpoint, pause/resume, retry/cancel/recovery

- **Actor/hành vi:** người hoặc engine được phép điều khiển run; khôi phục sau gián đoạn từ state đã lưu; hỗ trợ retry và yêu cầu dừng.
- **Dữ liệu/quyền:** checkpoint lưu execution position/state; receipt external effect quyết định có cần đối chiếu trước replay. Cancel requested khác đã dừng và không tự undo tác động bên ngoài.
- **Kiểm chứng đề xuất:** restart tiếp tục đúng điểm; duplicate resume không dispatch hai lần; timeout sau write không được tự coi failed rồi gửi lại.
- **Phụ thuộc/còn mở:** F10/F21/F26/F33; recovery cùng run hay retry run mới, retry budget, checkpoint mapping và mức durability ở Q01/Q07/Q09.

### F14 — Context Builder

- **Actor/hành vi:** mỗi lượt runtime chọn context từ runtime context, state và store; bổ sung retrieved knowledge/tool results khi phù hợp.
- **Dữ liệu/quyền:** lấy config/version đã chọn từ registry; history/summary từ conversation; run state từ Coordination; memory/knowledge theo scope. RAG là một nguồn, không thay toàn bộ context.
- **Kiểm chứng đề xuất:** đủ instruction và thông tin cần thiết; không trộn agent/conversation; tool definitions thực tế phù hợp selection, catalog và quyền hiện hành.
- **Phụ thuộc/còn mở:** F05/F15–F17/F20/F25; precedence, token budget, ranking và retrieval policy ở Q08/Q09.

### F15 — Session state và compaction

- **Actor/hành vi:** tiếp tục hội thoại nhiều lượt; tóm tắt/phân đoạn phần history cần thiết khi context lớn, giữ phần gần đây phù hợp.
- **Dữ liệu/quyền:** summary có nguồn, phạm vi lượt và version; đây là session state, không tự publish thành fact dùng chung. Ngưỡng gọi summarization và model chưa chọn.
- **Kiểm chứng đề xuất:** câu hỏi sau vẫn giữ yêu cầu quan trọng; compaction lỗi không phá history; lượt mới đến trong khi tóm tắt không bị ghi đè.
- **Phụ thuộc/còn mở:** F02/F14/F33; thứ tự message, concurrent turns, summary coverage/retention và chiến lược compact ở Q01/Q08/Q09.

### F16 — Persistent memory

- **Actor/hành vi:** agent đề xuất hoặc người có quyền quản lý facts, lessons, preferences dùng lại sau run/conversation.
- **Dữ liệu/quyền:** memory có subject/scope, provenance và policy đọc/ghi; shared storage không có nghĩa mọi user đọc mọi entry. Không ghi bừa toàn bộ transcript thành memory.
- **Kiểm chứng đề xuất:** entry hợp lệ được dùng ở lượt sau; denied/stale entry không lọt context; biết nguồn và người/agent đã ghi.
- **Phụ thuộc/còn mở:** F14/F25/F26/F33; scope user/agent/team/org, cập nhật/xóa/xung đột/expiry và approval ở Q02/Q03/Q08.

### F17 — Skills có sẵn

- **Actor/hành vi:** quản lý và gắn procedural instructions cho agent; runtime nạp skill/version được phép.
- **Dữ liệu/quyền:** skill mô tả cách thực hiện, khác fact/preference và khác executable tool. Instruction không cấp permission và không mang credential.
- **Kiểm chứng đề xuất:** chạy đúng version; skill thiếu quyền/tool bị xử lý rõ; kết quả có thể so sánh bằng skill eval.
- **Phụ thuộc/còn mở:** F05/F14/F21/F25/F32; format, publication/retirement và compatibility ở Q08.

### F18 — Skill synthesis từ trace

- **Actor/hành vi:** chọn execution trace được phép → chuẩn bị context synthesis → model tạo draft → validation/eval → human review → publish version cho agent phù hợp.
- **Dữ liệu/quyền:** giữ liên kết trace/config/test/review; dữ liệu riêng hoặc secret trong trace không tự thành instruction chia sẻ. Không phụ thuộc demo recording/C6.
- **Kiểm chứng đề xuất:** draft không được sử dụng như published skill; publish đúng version đã kiểm/duyệt; failed validation không bị bỏ qua.
- **Phụ thuộc/còn mở:** F11/F17/F25/F26/F28/F32; trace selection, reviewer và threshold ở Q03/Q08/Q11.

## 5. Knowledge, integration và governance

### F19 — RAG ingestion

- **Actor/hành vi:** người có quyền chọn nguồn/nội dung để ingest, chunk, embed, index; hỗ trợ đọc trạng thái và cập nhật từ source.
- **Dữ liệu/quyền:** source document gốc nằm ngoài cAI; chunk/embedding là dẫn xuất có version, metadata/quyền và provenance. Permission change/delete phải ảnh hưởng retrieval theo chính sách freshness được duyệt.
- **Kiểm chứng đề xuất:** tài liệu tổng hợp trên SharePoint thật vào pipeline thật; update/revoke không tiếp tục phục vụ bản cũ như current; ingestion lỗi có status.
- **Phụ thuộc/còn mở:** F21/F22/F25/F33; source list, chunking, embedding/vector, sync/delete/freshness và retention ở Q05/Q08/Q09.

### F20 — RAG retrieval

- **Actor/hành vi:** runtime tìm knowledge liên quan khi task cần; nhận evidence có thể dẫn nguồn, phân biệt không tìm thấy, không đủ bằng chứng, denied và unavailable theo disclosure policy.
- **Dữ liệu/quyền:** query, result và citation có liên kết source/version; filter quyền trước khi đưa nội dung vào model; không coi lần retrieval trước là grant vĩnh viễn.
- **Kiểm chứng đề xuất:** trả được passage phù hợp, citation đúng; không đọc tài liệu ngoài quyền; model thể hiện thiếu evidence thay vì bịa nguồn.
- **Phụ thuộc/còn mở:** F14/F19/F25/F32; policy dùng RAG, retrieval ranking và evaluation threshold ở Q08/Q11.

### F21 — Integration framework và connection management

- **Actor/hành vi:** quản lý connector/catalog/connection/tool binding; runtime gọi tool qua contract chung; adapter thực hiện read/action và trả status/result/receipt.
- **Dữ liệu/quyền:** tách tool definition, agent selection, connection identity và secret reference. Governance cùng Integration enforce action; MCP không tự thay policy hoặc audit.
- **Kiểm chứng đề xuất:** adapter mới theo contract chung; request/schema sai bị từ chối; write timeout giữ trạng thái chưa rõ để đối chiếu, không nhân đôi tác động.
- **Phụ thuộc/còn mở:** F25/F27/F28/F33; catalog/version, connector/action list, idempotency/reconciliation và credential lifecycle ở Q05/Q07/Q09.

### F22 — SharePoint connector thật

- **Actor/hành vi:** kết nối site demo, lấy tài liệu/nội dung và metadata cần cho RAG bằng identity được cấp.
- **Dữ liệu/quyền:** tài liệu tổng hợp trên hệ thống thật; credential xử lý qua boundary quản lý secret; không dùng fake adapter làm bằng chứng final integration.
- **Kiểm chứng đề xuất:** fetch/index/search tài liệu thật; lỗi access/token/source change được phản ánh; tránh lộ secret.
- **Phụ thuộc/còn mở:** F19/F21/F24/F25; site/account/documents còn chờ; upload/write hoặc SQL/ERP chỉ thêm sau khi action cụ thể được duyệt: Q05.

### F23 — Teams prompt/reply gateway

- **Actor/hành vi:** người dùng gửi prompt và nhận reply hoặc phản hồi yêu cầu human input/approval qua Teams; Task Services giữ logic chung với Web app.
- **Dữ liệu/quyền:** verify activity/identity, map conversation và correlation chính xác; reply không tự khớp “task đang mở” nếu có nhiều target hợp lệ.
- **Kiểm chứng đề xuất:** activity gửi lặp không chạy task hai lần; reply/approval đến đúng run/wait/proposal; thiếu correlation không resume tùy ý.
- **Phụ thuộc/còn mở:** F02/F10/F24–F27; tenant/app setup, audience, notification/card shape và ambiguity UX ở Q03/Q05/Q06.

### F24 — SSO và Settings/Access

- **Actor/hành vi:** đăng nhập doanh nghiệp, map principal và truy cập màn hình/settings được phép; người có quyền quản trị cấu hình access.
- **Dữ liệu/quyền:** xác minh token/activity server-side; external identity khác ID nội bộ; membership và account status ảnh hưởng access. Một công ty mỗi installation không bỏ kiểm quyền giữa người dùng.
- **Kiểm chứng đề xuất:** token sai/expired hoặc user disabled không dùng được protected resource; email hiển thị không được coi là permission key đáng tin cậy.
- **Phụ thuộc/còn mở:** F25/F27/F33; mapping identity, login/session/offboard policy và identity SDK deployment ở Q02/Q05.

### F25 — RBAC framework và agent permissions

- **Actor/hành vi:** quản lý policy dùng chung; enforce quyền tại API, admission, context/retrieval, tool/action, delegation, stream và output disclosure.
- **Dữ liệu/quyền:** role chuyên môn khác access role; grant, deny, visibility/work/agent permissions cần semantics được duyệt. Đã chốt quyền thực thi giới hạn bởi requester hiện tại, agent và phạm vi task; delegation không tăng quyền và access được kiểm trước context/model. Xem [policy decisions](decisions/policy-framework-decisions.md).
- **Kiểm chứng đề xuất:** allowed/denied cases xuyên kênh; quyền đổi sau admission vẫn được xử lý khi action/đọc dữ liệu; agent không tự sửa quyền.
- **Phụ thuộc/còn mở:** F24/F27/F33; permission matrix, cách enforce authority đã chốt, result disclosure, revocation/staleness và policy representation ở Q02. Break-glass/bulk migration chưa tự thành feature được duyệt.

### F26 — Human approval và input

- **Actor/hành vi:** cấu hình checkpoint cần người tham gia; có thể áp dụng cho plan, delegation, output, memory/skill hoặc tool action theo policy, không chỉ tool execution. Hiển thị request; chỉ human duyệt, routing về human trực tiếp giao task qua chuỗi giao việc. Human chủ động yêu cầu mới escalate cấp trên; coordinator agent chỉ chuyển tiếp. Hỗ trợ yêu cầu chỉnh sửa rồi xin duyệt lại hoặc từ chối và dừng phần việc; input thường được xử lý riêng.
- **Dữ liệu/quyền:** bind proposal version/digest, approver authority, target run/wait và nội dung cần duyệt; input thường khác approval. Nội dung thay đổi không tái dùng approval cũ.
- **Kiểm chứng đề xuất:** reply đến sớm/muộn/lặp, approve và cancel cùng lúc có kết quả xác định; denied/expired không dispatch; approval không làm tăng permission.
- **Phụ thuộc/còn mở:** F10/F13/F24/F25/F27; mapping reviewer và binding cụ thể, timeout, version khi sửa proposal và notify semantics ở Q03/Q07; mặc định approval đã ghi trong policy decisions. Ưu tiên framework, chưa mở rộng edge case.

### F27 — Audit và credentials

- **Actor/hành vi:** người có quyền tra cứu ai/agent nào đã thực hiện hoặc duyệt hành động; services dùng credential theo scope.
- **Dữ liệu/quyền:** audit bền vững, có actor/action/target/correlation/result; secret qua cơ chế quản lý riêng, không nằm trong transcript hoặc record thông thường.
- **Kiểm chứng đề xuất:** nối được policy/approval/tool receipt của task; replay không xóa lịch sử; audit/traces/error không chứa credential.
- **Phụ thuộc/còn mở:** F24/F25/F33; vault, retention/redaction, audit payload và quyền truy cập report ở Q02/Q08/Q09.

## 6. Vận hành, evaluation và dữ liệu nền tảng

### F28 — Observability

- **Actor/hành vi:** developer/ops có quyền xem trace, lỗi, latency, model usage/cost, liên hệ task/run/agent/tool để điều tra.
- **Dữ liệu/quyền:** telemetry khác lifecycle store và audit; mất trace backend không được làm mất task status/approval truth. Raw model content cần policy riêng.
- **Kiểm chứng đề xuất:** tìm được bước lỗi và usage của run; trace sampling/loss không làm UI kết luận sai; không lộ dữ liệu qua dashboard/stream.
- **Phụ thuộc/còn mở:** F10/F11/F21/F27; telemetry sink, limits, sampling và retention ở Q09.

### F29 — Harness evaluation

- **Actor/hành vi:** AI xây bộ case và chạy kiểm routing, tool use, delegation, wait/resume, permission, retry/recovery/cancel; TESTING phối hợp kiểm flow.
- **Dữ liệu/quyền:** lưu case/dataset/version, runtime/config/model, expected behavior, observation, verdict và evidence references.
- **Kiểm chứng đề xuất:** có case negative và failure, báo được regression; không dùng smoke graph làm bằng chứng harness nghiệp vụ đã đạt.
- **Phụ thuộc/còn mở:** F10–F13/F25/F26/F28/F34; scenario, grader và threshold ở Q04/Q11.

### F30 — Prompt template eval

- **Actor/hành vi:** kiểm và so sánh instruction/prompt version trên cùng tập case, tách ảnh hưởng thay prompt với thay model/dataset.
- **Dữ liệu/quyền:** report ghi input/expected output hoặc rubric, prompt/model/config version và observation; không publish dữ liệu đánh giá vượt scope.
- **Kiểm chứng đề xuất:** tái lập cấu hình đã chạy, xem khác biệt và lỗi; một câu trả lời tốt không thay tập đánh giá.
- **Phụ thuộc/còn mở:** F06/F11/F28/F34; format template, grader và threshold ở Q11.

### F31 — Agent/team template eval

- **Actor/hành vi:** kiểm tổ hợp role, instructions, skills, tools và delegation của agent/team; so sánh các version.
- **Dữ liệu/quyền:** report liên kết template/version, agents tham gia, scenario, evidence và outcome. Không gộp với prompt-only eval rồi bỏ hành vi phối hợp.
- **Kiểm chứng đề xuất:** task được giao đúng agent và quyền; biết cấu hình gây regression; kết quả có thể review cùng trace.
- **Phụ thuộc/còn mở:** F06/F12/F17/F25/F29; team fixture, rubric và threshold ở Q11.

### F32 — RAG và skill eval

- **Actor/hành vi:** đánh giá retrieval relevance, grounded answer/citation và access scope; validate skill có sẵn hoặc skill synthesis trước publish.
- **Dữ liệu/quyền:** dataset tổng hợp với source/version và expected evidence; skill report có version, observations và review linkage.
- **Kiểm chứng đề xuất:** gồm case đúng, sai, không đủ nguồn và sai quyền; failed skill không được dùng như bản đã đạt.
- **Phụ thuộc/còn mở:** F17–F20/F25/F34; dataset, test environment, graders và acceptance ở Q05/Q11.

### F33 — Platform persistence

- **Actor/hành vi:** modules lưu task/session/config/run/memory/knowledge metadata bền vững trong platform storage; PostgreSQL đã chọn.
- **Dữ liệu/quyền:** chủ sở hữu logic của entity quyết định ghi; checkpoint, session và long-term store không đồng nhất; index là dẫn xuất có thể tái tạo theo nguồn được phép.
- **Kiểm chứng đề xuất:** restart giữ dữ liệu cần thiết; constraints hỗ trợ uniqueness/reference/isolation đã duyệt; migration có kiểm chứng và không tự xóa dữ liệu.
- **Phụ thuộc/còn mở:** domain/contract ở hai doc đi kèm; physical schema, ORM/migration, vector/artifact storage, retention và recovery target ở Q08/Q09.

### F34 — Test, CI và demo environment

- **Actor/hành vi:** developer chạy test phần mình; TESTING kiểm flow; DEVOPS hỗ trợ CI/deploy; team tái lập demo từ version xác định.
- **Dữ liệu/quyền:** giữ test fixture tổng hợp, setup/reset guide, test/eval report và known limitations; không commit dependency/build outputs/secrets.
- **Kiểm chứng đề xuất:** unit/integration/E2E liên quan và evaluation pass theo tiêu chí được duyệt; demo thật ở bước yêu cầu thật; có review của Project Lead và team lead.
- **Phụ thuộc/còn mở:** tất cả feature demo; môi trường, hero flow, dates và approval cuối ở Q04/Q09/Q12. Tooling đã chọn: Vitest/RTL, pytest, Playwright; không lint/format.

## 7. Danh sách quyết định cần review

[Bộ spec kỹ thuật tuần 1](specs/README.md) bổ sung flow/acceptance và proposal cụ thể cho Q01–Q05, Q07/Q09/Q10 liên quan hero GSM. Việc có tài liệu không đóng các Q này; chỉ đánh dấu phần được review/duyệt, không dùng pending choice làm default.

**Cập nhật trong hội thoại:** Q01 đã đồng ý hướng chat thông thường không tự thành task trên bảng nhưng vẫn ghi execution; mapping vật lý còn mở. Q02 đã chốt giới hạn requester/agent/task. Q03 đã chốt human-only, routing theo chuỗi giao việc và các hành vi cơ bản; chi tiết policy tạm hoãn để thiết kế framework. Q04 đã chọn hero GSM/điểm dừng và A01–A06; metric còn mở. ADR 004 chốt hướng queue FIFO/SSE outbox-replay/approval payload/handoff status/execution scope và UI cấu hình tuần 1; physical fields và T01–T10 vẫn cần owner review. Các dòng dưới đây theo dõi phần cần hoàn thiện, không phủ nhận quyết định đã có.


| ID  | Quyết định cần chốt                                                                                   | Người cần quyết định/phối hợp        | Task bị chặn                                                                   |
| ----- | ------------------------------------------------------------------------------------------------------------ | ---------------------------------------------- | ---------------------------------------------------------------------------------- |
| Q01 | Physical fields/constraints theo mapping Spec 003 đã chọn; P01.6 command/rule chi tiết              | Project Lead + BE + AI                       | Data schema, run/session APIs, resume và delegation                             |
| Q02 | Identity mapping, permission matrix, delegated authority/disclosure, memory audience và revocation        | Project Lead; BE/AI/DEVOPS góp thiết kế   | Enforcement, sharing, SSO/RBAC data model                                        |
| Q03 | Approval configurable ở đâu, ai duyệt, thời hạn và policy sửa/hủy                                 | Project Lead + FE/BE/AI                      | Approval schema/UI và wait/resume                                               |
| Q04 | Metric/fixture cụ thể và evidence đạt A01–A06/C01–C04 ngày 22/09                                                                      | Project Lead + team leads                    | Scope iteration đầu, demo script                                               |
| Q05 | Site/data/account SharePoint, Teams setup, integration/action list                                         | Project Lead + DEVOPS/BE                     | Real connector, ingestion, demo dataset                                          |
| Q06 | UX/routing group chat, agent/template/Studio save/apply và quyền quản lý                               | Project Lead + FE/BE/AI                      | UI và config/conversation API chi tiết                                         |
| Q07 | Routine timezone/catch-up, run/tool budgets, timeout/retry/cancel policy                                   | Project Lead + BE/AI/DEVOPS                  | State machines và failure tests                                                 |
| Q08 | Memory/skill/knowledge lifecycle, retention/deletion/freshness                                             | Project Lead + BE/AI                         | Storage, compact, publish, retrieval                                             |
| Q09 | Model/version, vector/artifact storage, DB/migration, identity/stream/deployment details, recovery targets | Project Lead + nhóm phụ trách             | Implementation phụ thuộc; không tự chọn Redis/S3/WS hoặc physical topology |
| Q10 | Final fields/cursor implementation và thông số SSE/outbox/replay đã chọn                                         | FE + BE; Project Lead duyệt policy          | Live update contract và UX lỗi/reconnect                                       |
| Q11 | Dataset, expected behavior, grader và threshold cho cả harness/prompt/team/RAG/skill eval                | AI + TESTING; Project Lead/team leads duyệt | Kết luận đạt chất lượng; không tự đặt score                           |
| Q12 | Assignee/reviewer cụ thể, ngày final demo và deadline tuần sau                                        | Project Lead + team leads                    | Lịch giao hàng và review; không tự ghi ngày                                |

Mỗi Qxx chỉ đóng khi có quyết định và liên kết PR/ADR/spec. Có thể viết/test phần độc lập trong khi chờ; không triển khai phần phụ thuộc bằng default ngầm.

## 8. Cách giao task từ scope

Task phải có Fxx, mục tiêu, spec/version, allowed paths, contract/dependency, acceptance, người review và ngoài phạm vi. Các test/behavior gợi ý trong doc này cần được cụ thể hóa cho task, không coi cả Fxx là một lệnh code không giới hạn.

Đọc tiếp: [Domain model](domain-model.md) để thống nhất thuật ngữ; [Module contracts](module-contracts.md) để biết owner/boundary; [Roadmap](../roadmap.md) cho thứ tự tuần; [Testing](testing.md) cho mức kiểm chứng. Hai bản API/database được gửi review chưa tự trở thành contract đã duyệt: xem [Review](reviews/api-database-review-2026-09-18.md).
