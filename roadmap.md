# Roadmap cAI — Từ hiện tại đến demo cuối

> **Superseded 24/09/2026** bởi [ADR 009](docs/decisions/009-platform-first-scope-reset.md) và [Scope v1.0](docs/scope.md). Giữ lại làm lịch sử; không dùng làm kế hoạch hiện hành.

> Cập nhật 19/09/2026. Tuần 1 deadline **22/09/2026**, hero GSM/A01–A06 và hướng kỹ thuật/cấu hình đã duyệt theo [ADR 004](docs/decisions/004-week1-contract-alignment.md). Lịch tuần sau và phần scope ngoài quyết định này vẫn để review; không khẳng định implementation đã hoàn thành.

## 1. Tuần 1 — Deadline 22/09/2026

**Bổ sung xác nhận 21/09:** config agent từ FE để tester chạy với nhiều cấu hình là deliverable tuần 1. Xem [Spec 007](docs/specs/007-week1-configuration.md): sửa agent có sẵn, không cần clone; instructions, model, role/delegation, skills và tools trong catalog được phép. Tester lưu/apply trực tiếp, không draft/approval config. Project Lead quản lý cấu hình trên Google Sheet riêng, chưa yêu cầu đồng bộ. Giữ version thực tế của run, validation/audit và quyền thực thi tool/source.

**Ưu tiên số 1: hoàn thiện scope toàn bộ tính năng của dự án.** Mỗi thành viên và AI coding agent phải biết cần xây gì, không xây gì, phụ thuộc ai và điều gì còn chờ quyết định. Hero flow chỉ quyết định thứ tự triển khai; không thay thế scope toàn platform.

| Ưu tiên | Công việc | Deliverable để review |
| --- | --- | --- |
| 1 | Hoàn thiện và duyệt scope đầy đủ | Danh mục F01–F34 bên dưới được đối chiếu; `docs/scope.md` mô tả rõ hành vi, giới hạn và câu hỏi mở của từng feature; không còn feature chỉ được biết qua lịch sử chat. |
| 2 | Chốt hero flow cho iteration đầu | Một spec có actor, input, bước xử lý, source, output, permission/approval và acceptance; xác định các mã feature tham gia. **Đã chọn kịch bản GSM**: headline fixture → SharePoint + KB qua coordinator → approval → task/notification nhân lực; [chi tiết và phần còn mở](docs/decisions/week1-gsm-demo-reminders.md). Đã có [Spec 002–006](docs/specs/README.md) cho flow/acceptance và contract để review; chỉ số nghiệp vụ, P01.6 chi tiết và thông số T01–T10 còn phải chốt trước code phụ thuộc; P01–P06 đã có hướng duyệt theo ADR 004. |
| 2b | Làm UI/API cấu hình phục vụ showcase | [Spec 007](docs/specs/007-week1-configuration.md): agent/delegation/routine và version; config agent lưu trực tiếp, không approval config; seed không thay UI. C01–C04 kiểm trước review. |
| 3 | Chia task và contract cho các nhóm | Owner cụ thể, dependency, API/event/tool contract cần thiết, allowed paths và expected result cho từng task của hero flow. |
| 4 | Làm một flow end-to-end có thể review | FE → Task Services → Harness → nguồn/tool cần thiết → kết quả. Dùng model/connector thật ở những bước spec yêu cầu; dữ liệu demo tổng hợp. Hero GSM đã gồm delegation qua coordinator, RAG và human approval; tạo task/notification nhân lực sau approve rồi dừng. Không mở rộng sang nhân lực xử lý tiếp hoặc thêm crawler chưa chốt. |
| 5 | Bắt đầu harness và template eval cùng implementation | Case, input, expected behavior, version prompt/config và báo cáo baseline. Bao gồm cả prompt template và agent/team template; ngưỡng đạt chờ duyệt. |
| 6 | Chuẩn bị bản review đầu | Hướng dẫn chạy, dữ liệu demo, kết quả test/eval, limitation và danh sách việc còn thiếu. Không trình bày scaffold/placeholder như feature đã chạy. |

**Điều kiện review tuần 1:** scope không thiếu nhóm tính năng; hero flow đã được duyệt và có bản chạy cùng evidence; các task đang triển khai truy ngược được về feature/spec. Nếu chi tiết spec/acceptance hoặc dependency chưa chốt kịp, ghi rõ phần bị chặn và tác động đến 22/09, không tự chọn một nghiệp vụ khác.

## 2. Mục tiêu và cách sử dụng tài liệu

Final PoC phải bao phủ **toàn bộ phạm vi platform được duyệt**, không chỉ hero flow. Harness và evaluation là ưu tiên xuyên suốt. Kế hoạch ba tuần kế thừa định hướng đã trao đổi; **ngày demo cuối và deadline tuần 2–3 chưa được xác nhận**, không suy ra tự động từ 22/09.

Tài liệu này là danh mục feature và thứ tự giao hàng để review. Một dòng feature không đủ để giao AI agent tự triển khai mọi chi tiết. Trước khi code, task cần spec được duyệt với behavior, boundary, contract và cách kiểm chứng.

| Nguồn | Trách nhiệm |
| --- | --- |
| `roadmap.md` | Mã feature, phạm vi giao hàng, ưu tiên theo tuần và điểm còn mở. |
| [Scope](docs/scope.md) | Quy tắc sản phẩm và hành vi của từng feature; tham chiếu mã Fxx, không đặt lịch riêng. Đây là doc cần hoàn thiện trước tiên. |
| [Architecture](docs/architecture.md) và [folder map](docs/repository-layout.md) | Module, flow và vị trí code; không tự mở rộng feature. |
| [Specs](docs/specs/template.md) | Chi tiết task được giao, contract, acceptance và evidence. |
| [Teams](docs/teams.md), [CONTRIBUTING](CONTRIBUTING.md), [AGENTS](AGENTS.md) | Ownership, review và cách cộng tác. |
| [ADR](docs/decisions/README.md) | Quyết định kỹ thuật cùng trạng thái phê duyệt. |

Khi hai tài liệu mâu thuẫn, báo Project Lead để cập nhật nguồn đúng; không chọn bản thuận tiện hơn hoặc coi mockup/HTML cũ là yêu cầu mới. Bản roadmap này không tự đánh dấu các tài liệu khác là Superseded hay Accepted.

## 3. Danh mục feature đến demo cuối

F01–F34 phân rã các nhóm đã trao đổi và ghi trong scope hiện có; **mã số và tiêu chí kiểm chứng là cấu trúc đề xuất để review**. Các dòng dưới đây mô tả đích cần đạt, không khẳng định đã triển khai. Việc chưa chọn chi tiết không loại feature khỏi scope, nhưng chặn task phụ thuộc vào chi tiết đó.

### 3.1. Workspace, công việc và agent

| ID | Feature và ranh giới cần làm | Bằng chứng hoàn thành đề xuất |
| --- | --- | --- |
| F01 | **Workspace dùng chung:** danh sách/hierarchy agent, trạng thái làm việc và nội dung theo quyền người đang xem; UI/UX thuộc FE. Animation không phải điều kiện hoàn thành mặc định. | Hai người có scope khác nhau chỉ thấy phần được phép; trạng thái phản ánh run thực tế. |
| F02 | **Conversation:** chat với agent, lưu/đọc history theo quyền; conversation chia sẻ và lounge/group chat nội bộ; handoff chat chỉ đọc cho con người. | Tiếp tục conversation đúng ngữ cảnh; kiểm chứng cả được phép và bị từ chối truy cập/gửi tin. Routing trong group chat cần spec riêng. |
| F03 | **Task và kết quả:** giao task trực tiếp cho agent hoặc để hệ thống chọn agent; mục tiêu, tiến độ, trạng thái, output và lịch sử liên quan. | Theo dõi được request → task → run → kết quả; không nhầm một task với một model call. |
| F04 | **Routine:** cấu hình, hiển thị và kích hoạt công việc theo lịch; scheduler thuộc Task Services. | Routine tạo đúng công việc theo cấu hình và quyền; cadence/timezone, lặp trùng và hành vi lỗi được chốt trong spec. |
| F05 | **Agent registry/configuration:** tạo, xem và sửa role, instructions, skills, tools, visibility/work/agent permissions và memory/context settings. | Config được lưu, kiểm tra quyền sửa và áp dụng đúng phiên bản; role chuyên môn không tự cấp quyền truy cập. |
| F06 | **Agent/team template:** dùng template có sẵn, tạo/điều chỉnh agent và team cho nhu cầu khác; lưu phiên bản phục vụ tái lập/eval. | Chạy được team từ template; biết phiên bản nào được dùng; quyền tạo/sửa/publish cần duyệt. |
| F07 | **Cấu hình qua conversation:** người có quyền yêu cầu tạo/sửa agent bằng chat. | Chuyển yêu cầu thành thay đổi config đã validate và kiểm quyền; không cho LLM ghi config tùy ý. |
| F08 | **Agent Studio:** màn hình riêng chỉnh agent, hierarchy và quan hệ trực quan; giữ đồng bộ với cấu hình agent/template. | Chỉnh và lưu được quan hệ đã định nghĩa; ý nghĩa edge, save/apply và quyền sửa phải được spec rõ. |
| F09 | **Output, source và delegated work:** xem kết quả, nguồn thực sự dùng và công việc được giao cho agent khác theo quyền. | Đi từ kết luận tới source/evidence được phép xem; không hiển thị nguồn giả hoặc dữ liệu bị hạn chế. |

### 3.2. Harness, context, memory và skills

| ID | Feature và ranh giới cần làm | Bằng chứng hoàn thành đề xuất |
| --- | --- | --- |
| F10 | **Admission và vòng đời run:** xác thực/authorize request; start, wait, resume và kết thúc; điều phối execution bằng LangGraph. | Request hợp lệ chạy được; request sai quyền bị chặn; trạng thái và transition kiểm chứng được. |
| F11 | **Agent Runtime:** Context Builder → Model Call → Check/Record/Route Output; chạy coordinator và specialist với tool loop. | Gọi OpenAI thật trong flow cần model; validate output/action, lưu kết quả và chọn đúng bước tiếp theo. |
| F12 | **Delegation:** coordinator → specialist; specialist A → coordinator → specialist B; chuyển context cần thiết trong scope. | Lưu parent/child và pending intent trước dispatch; nhận kết quả về đúng nơi; không hợp nhất quyền hoặc sao chép toàn bộ history mặc định. |
| F13 | **Checkpoint và điều khiển run:** lưu state bền vững; pause/resume, retry, cancel/stop và recovery sau gián đoạn. | Khôi phục đúng bước, biết action nào đã thực hiện; không replay side effect một cách mù quáng. Chính sách retry/cancel phải được duyệt. |
| F14 | **Context Builder:** tập hợp runtime context (config/skills/tools), state (task/session/tool/human response), store (facts/lessons/preferences) và knowledge được truy xuất. | Chọn context phù hợp và được phép cho mỗi lượt; phân biệt rõ nguồn, phạm vi và phiên bản. |
| F15 | **Conversation/session state và compaction:** lưu lượt chat, tool result và summary; rút gọn context khi cần. | Tiếp tục hội thoại sau nhiều lượt hoặc restart; giữ instruction/thông tin cần thiết; summary không tự trở thành persistent fact. |
| F16 | **Persistent memory:** đọc/ghi facts, lessons và preferences có scope, nguồn và kiểm quyền. | Ghi memory hợp lệ rồi dùng ở lượt sau; không rò giữa user/agent/team có scope khác; policy scope/retention cần chốt. |
| F17 | **Skills có sẵn:** lưu, quản lý, gắn skill cho agent và nạp instruction phù hợp khi chạy. | Agent dùng đúng skill/version được phép; không coi skill text là quyền vượt governance. |
| F18 | **Skill synthesis từ trace:** chọn trace, sinh draft skill, validate và human review trước publish. | Skill draft chưa được dùng như bản đã duyệt; có nguồn trace, kết quả kiểm chứng và quyết định review. Không gồm teach-by-demo. |

### 3.3. Knowledge, integration và governance

| ID | Feature và ranh giới cần làm | Bằng chứng hoàn thành đề xuất |
| --- | --- | --- |
| F19 | **RAG ingestion:** lấy nội dung được chọn từ SharePoint thật, chunk, embed và index kèm source/metadata/quyền. SharePoint là một demo source, không đóng thiết kế với nguồn khác. | Ingest tài liệu tổng hợp thật; truy ngược chunk tới source; quy tắc cập nhật/xóa và thay đổi quyền được spec, kiểm thử. |
| F20 | **RAG retrieval:** semantic search khi task cần knowledge; đưa nội dung liên quan vào context, có source và kiểm quyền. | Tìm đúng nội dung được phép, dẫn nguồn và xử lý không đủ bằng chứng; không mặc định RAG ở mọi lượt. |
| F21 | **Integration framework và quản lý kết nối:** catalog tool/connector, schema, adapter, credentials và permitted read/action; có đường mở rộng thêm connector. | Thêm adapter qua contract chung; tool call có validation, permission và lỗi rõ. Danh sách action ngoài SharePoint còn mở. |
| F22 | **SharePoint connector thật:** kết nối site demo và đọc nội dung phục vụ F19; dữ liệu tổng hợp, không fake connector trong demo. | Fetch nội dung từ site thật theo quyền. Upload/write hoặc nguồn SQL/ERP chỉ triển khai khi action cụ thể được duyệt. |
| F23 | **Teams gateway:** gửi prompt và nhận phản hồi qua Microsoft Teams vào cùng Task Services/harness. | Liên hệ được danh tính, conversation và task; kiểm quyền tương ứng. Không bao gồm monitoring group chat. |
| F24 | **SSO và Settings/Access:** đăng nhập doanh nghiệp, mapping danh tính và quản lý access theo quyền. | Backend xác minh identity; có hành vi từ chối và cấu hình quyền quản trị. Identity setup/role matrix cần chốt cho demo. |
| F25 | **RBAC framework và agent permissions:** enforcement dùng chung tại API, admission, data retrieval, tool/action và delegation; UI phản ánh quyền. | Case allowed/denied xuyên flow; agent/approval không tự làm tăng quyền requester. Giới hạn requester ∩ agent ∩ task đã chốt; role matrix và disclosure chi tiết còn mở. |
| F26 | **Human approval/input:** cấu hình khi nào cần con người; có thể duyệt plan, delegation, output, memory/skill hoặc action theo policy, không giới hạn tool execution. | Tạo request, thông báo, chờ và xử lý approve/reject/reply đúng run; kiểm quyền người duyệt và xử lý request hết hiệu lực. |
| F27 | **Audit và credential controls:** ghi ai/agent nào làm gì, quyết định quyền/approval và action liên quan; giữ credentials ngoài prompt/log/source. | Truy vết được một task và quyết định của con người; kiểm tra không ghi credential vào evidence. |

### 3.4. Vận hành, evaluation và bàn giao

| ID | Feature và ranh giới cần làm | Bằng chứng hoàn thành đề xuất |
| --- | --- | --- |
| F28 | **Observability:** liên kết task/run/agent/tool/model trace; lỗi, latency, usage/cost để điều tra. | Tìm nguyên nhân một flow lỗi và xem usage theo run; không thay audit bằng log debug. |
| F29 | **Harness evaluation:** kiểm routing, tool use, delegation, permission boundary, wait/resume, retry/recovery và giới hạn execution. | Bộ case versioned, expected behavior và báo cáo regression có trace; tiêu chí đạt được duyệt. |
| F30 | **Prompt template eval:** so sánh phiên bản instruction/prompt trên cùng case. | Ghi model/config/dataset version, kết quả và lỗi; đánh giá vượt ngoài một câu trả lời mẫu. |
| F31 | **Agent/team template eval:** kiểm role, prompts, skills, tools và delegation của cả cấu hình team. | Chạy cùng scenario trên các version template; kiểm đúng agent, hành vi phối hợp, quyền và kết quả. |
| F32 | **RAG và skill eval:** retrieval relevance, grounded answer/citation, access scope; tính đúng và regression của skill. | Có case đúng/sai/không đủ nguồn/sai quyền; skill synthesis có validation trước review. |
| F33 | **Platform persistence:** PostgreSQL lưu platform data, task/run/session, config và memory; contract/schema/migration rõ. | Dữ liệu cần giữ còn sau restart; checkpoint/session/store có trách nhiệm tách biệt. Chưa chọn ORM, vector storage hoặc artifact storage. |
| F34 | **Test, CI và môi trường demo:** unit/integration/E2E, cấu hình chạy, dữ liệu tổng hợp, hướng dẫn setup/reset và demo script. | Team tái lập bản demo từ version xác định; test/eval report, known limitations và acceptance được review. |

## 4. Phần đã loại và những cách hiểu không được áp dụng lại

| Nội dung | Ranh giới hiện tại |
| --- | --- |
| Shared VM, computer use, cloud browser/desktop execution | Ngoài scope hiện tại; không tạo lại C6 execution VM từ diagram cũ. |
| Teach-by-demonstration | Đã loại; **skill synthesis từ execution trace vẫn thuộc scope**. |
| Teams group-chat monitoring/secretary intake | Đã loại; **Teams prompt/reply gateway và group conversation trong cAI vẫn thuộc scope**. |
| Không embed SharePoint / chỉ lưu reference mọi dữ liệu ngoài | Đã bị thay thế bởi yêu cầu RAG. Cho phép ingest/chunk/embed nội dung được chọn, theo quyền; không tự sao chép toàn bộ dữ liệu doanh nghiệp. |
| Mock toàn bộ integration trong demo | Không đúng baseline hiện tại: connector thật, dữ liệu tổng hợp; mock trong unit test không thay bằng chứng integration thật. |
| Chỉ làm hero flow rồi coi final PoC hoàn thành | Không đúng scope đã xác nhận: hero flow ưu tiên iteration đầu, các feature được duyệt vẫn phải được giao đến demo cuối. |
| Specialist gọi trực tiếp specialist khác | Không theo flow đã chọn: phải yêu cầu coordinator điều phối. |
| Lint/formatter bắt buộc | Không thuộc tooling hiện tại; không tự thêm ESLint/Prettier/Ruff hoặc gate tương ứng. |

Multi-company SaaS, connector bổ sung, hosting cụ thể và animation chi tiết không được suy ra chỉ từ hình minh họa hoặc tên folder. Khi cần, phải có quyết định scope riêng.

## 5. Tuần 2 — Mở rộng từ hero flow, deadline chờ xác nhận

**Đề xuất:** tích hợp các feature còn lại theo nhóm dưới đây; F29–F32 chạy xuyên tuần, không để evaluation tới cuối.

| Nhóm công việc | Feature | Dependency và đầu ra để review |
| --- | --- | --- |
| Workspace, agent và template | F01–F09 | Dựa trên contract BE và permission policy; FE hoàn thiện UX/flow, registry/template và Studio tích hợp dữ liệu thật. |
| Harness, context và skills | F10–F18 | Dựa trên F25/F26/F33; hoàn thiện delegation, checkpoint, control flow, memory/compaction và skill lifecycle; có regression evidence. |
| Knowledge và external access | F19–F23 | Site/tài khoản demo, data policy và integration contract; ingestion/retrieval thật, citations và Teams gateway. |
| Quyền và vận hành | F24–F28, F33 | Policy xuyên nhóm, persistence contract và môi trường; kiểm quyền/approval/audit/trace cùng flow thực tế. |
| Chất lượng và tái lập | F29–F32, F34 | Mỗi feature tích hợp có case và báo cáo; theo dõi phần chưa đạt và việc cần hoàn thiện trước final demo. |

**Điều kiện review đề xuất:** mỗi Fxx có owner, spec, trạng thái implementation/test và dependency còn thiếu; các flow mở rộng chạy trên cùng platform. Phần thiếu được đưa vào kế hoạch tuần cuối có owner, không tự xóa khỏi scope.

## 6. Tuần 3 — Hoàn thiện và demo cuối, ngày chờ xác nhận

- Hoàn thiện phần còn thiếu của F01–F34 theo scope được duyệt; ưu tiên lỗi chặn flow và permission/data isolation.
- TESTING kiểm end-to-end và failure/security case; AI chạy lại harness, prompt/team template, RAG và skill eval trên version demo.
- DEVOPS và các nhóm chuẩn bị môi trường, dữ liệu, hướng dẫn chạy/reset; FE rà UX của toàn flow và trạng thái lỗi/chờ.
- Chạy thử demo; từng feature có spec, code/PR, test/eval evidence và limitation để Project Lead/team lead review.

**Final acceptance đề xuất:** đối chiếu toàn bộ danh mục feature với scope đã duyệt, acceptance và evidence. Một hero flow pass không chứng minh các feature khác đã hoàn thành. Nếu khối lượng vượt thời gian, Project Lead phải duyệt điều chỉnh scope hoặc lịch; không đánh dấu feature thiếu là Done.

## 7. Doc scope phải đủ gì để giao cho người và AI agent?

Mỗi Fxx cần một mục trong `docs/scope.md` hoặc link đến spec có đủ:

1. **Actor, mục tiêu và entry point:** ai dùng, muốn đạt gì, bắt đầu từ đâu.
2. **Trong/ngoài phạm vi:** hành vi phải làm và phần không được tự thêm.
3. **Happy path và nhánh khác:** lỗi, thiếu dữ liệu/quyền, chờ người, retry/cancel nếu liên quan.
4. **Dữ liệu và state:** input/output, nguồn, nơi lưu, scope truy cập, trạng thái trước/sau.
5. **Permission và approval:** ai được xem/làm/duyệt; không thay enforcement bằng UI ẩn nút.
6. **Dependency và contract:** module liên quan, schema source chính, version và owner cần phối hợp.
7. **Acceptance và evidence:** cách kiểm đúng/sai; yêu cầu model/connector thật, dữ liệu demo và mock được phép ở đâu.
8. **Open questions và approval:** điều gì chưa chốt, ai quyết định, task nào bị chặn; người và phiên bản đã duyệt.

Không cần dồn mọi thiết kế kỹ thuật vào một file lớn. `docs/scope.md` là điểm vào: đủ hành vi và liên kết chính xác đến spec/contract, không bắt AI agent đọc toàn bộ chat hoặc tự diễn giải diagram lịch sử.

Trước mỗi task, cung cấp tối thiểu **mã Fxx + spec/version được duyệt + allowed paths + dependency/contract + acceptance + ngoài phạm vi**. Roadmap không phải lệnh cho agent triển khai toàn platform trong một task. Khi đổi scope, cập nhật nguồn chính và doc bị ảnh hưởng trong cùng PR.

## 8. Ownership và quyết định còn cần chốt

Giữ [phân công hiện có](docs/teams.md): FE chịu UI/UX và frontend integration; BE skeleton/API/contracts; AI harness và evaluation; DEVOPS real integration với BE hỗ trợ, CI/CD/deployment; TESTING flow validation. Project Lead là primary owner của governance, RAG và persistent memory/skills. Người viết, người triển khai và reviewer cụ thể từng Fxx phải được giao; tên nhóm không thay thế assignee.

| Điểm còn mở | Cần chốt để làm gì? |
| --- | --- |
| Hero flow, actor và kết quả review 22/09 | Đã chọn hero flow GSM; cần chốt định nghĩa chỉ số, fixture contract và acceptance chi tiết. Không coi ví dụ trong attachment cũ là spec đã duyệt. |
| Ngày final demo và deadline tuần 2–3 | Phê duyệt kế hoạch giao hàng và điều chỉnh theo năng lực thực tế. |
| Hành vi chi tiết của F01–F34 | Hoàn thiện doc scope ưu tiên số 1, rồi chia task có thể code/kiểm chứng. |
| Role/permission matrix, delegation disclosure, memory scope, approval policy | Nguyên tắc authority và human-only approval/routing đã chốt; xem policy decisions. Thiết kế framework trước; role matrix, disclosure và ngoại lệ còn mở. |
| Site, synthetic documents, tài khoản/quyền SharePoint và Teams | Chuẩn bị real integration và dataset demo. |
| Model/version, embedding/vector storage, database/migration và môi trường demo | Chốt thiết kế phụ thuộc; không tự thêm công nghệ từ roadmap. |
| Dataset, grader, acceptance threshold cho eval | Có tiêu chí đánh giá harness và cả hai loại template; không tự đặt con số đạt. |
| Assignee/reviewer, reviewer thay thế khi lead là PR author | Thực hiện đúng quy trình cả Project Lead và team lead review. |

## 9. Trạng thái xuất phát và quy tắc cập nhật

Scaffold đã có React/TypeScript/Vite/npm, FastAPI/Pydantic/uv, LangGraph smoke graph và test/CI cơ bản. Đây là nền tảng phát triển, **không phải bằng chứng F01–F34 đã hoàn thành**. Chưa suy ra đã có DB connection, business harness, SSO/RBAC, model call hoặc RAG/connector từ folder/manifests.

Feature chỉ được ghi hoàn thành khi đạt spec/acceptance, có evidence và đủ review theo CONTRIBUTING. Trạng thái task chi tiết nằm ở issue/spec được liên kết; roadmap giữ scope và milestone để tránh nhiều bảng tiến độ tự mâu thuẫn.

Thay đổi deadline, feature hoặc ranh giới scope phải được Project Lead duyệt. Ghi ngày, nội dung thay đổi và PR/decision liên quan; không xóa câu hỏi mở bằng một giả định không được xác nhận.
