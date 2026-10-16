# Thuật ngữ và mô hình dữ liệu nền tảng

> Draft v0.1 — 18/09/2026, cập nhật 24/09/2026 theo [ADR 009](decisions/009-platform-first-scope-reset.md) và [ADR 010](decisions/010-knowledge-retrieval-strategies.md): Template, Member, Assignment, corpus/chiến lược. Mô hình logic để thống nhất cách gọi và trách nhiệm dữ liệu; **không phải DDL, API schema hay state enum đã chốt**. Đọc cùng [Scope](scope.md) và [Module contracts](module-contracts.md).

## 1. Quy ước đọc

Các phân biệt dưới đây phản ánh hướng thiết kế đã thảo luận. Field tối thiểu, liên kết và state semantics là đề xuất cần review trước khi chuyển thành contract. Không tự suy ra một entity tương ứng một bảng, service hoặc REST endpoint. Namespace C1/C2… và S1/S2… trong tài liệu cũ cần map bằng trách nhiệm, không chỉ bằng số.

## 2. Các thuật ngữ dễ nhầm

| Thuật ngữ | Nghĩa trong cAI | Không đồng nhất với |
| --- | --- | --- |
| Installation | Một triển khai cAI cho một công ty theo hướng đã trao đổi | Entra tenant, database schema hoặc mọi team trong công ty |
| Organization / security scope | Phạm vi tổ chức dùng khi kiểm quyền/liên kết dữ liệu; tên ID và mapping cần chốt | Trường org do frontend/model tự gửi là bằng chứng đáng tin |
| Workspace | Giao diện/phạm vi cộng tác: agent, conversation, task và output | C6 execution VM hoặc remote desktop đã ngoài scope |
| Principal | Danh tính được hệ thống dùng khi kiểm quyền: user, agent hoặc service/actor được định nghĩa | Tên hiển thị, email, hoặc role chuyên môn |
| Member | Thành viên của org, con người hoặc agent, với cùng một loại profile: vị trí, trách nhiệm, tuyến báo cáo, role. Agent có thêm instructions/model/tools và người giám sát là con người | Principal (danh tính) hoặc grant quyền |
| Người giám sát (supervisor) | Con người sở hữu cấu hình của một agent và là điểm escalate của agent đó; tự có quyền cấu hình agent | Approver của mọi việc agent làm |
| Role chuyên môn | Trách nhiệm như coordinator/specialist hoặc tên nghiệp vụ của agent | Access role/grant cho phép đọc dữ liệu hay gọi tool |
| Task | Công việc/mục tiêu mà người dùng theo dõi | Một message, một model call hay một run duy nhất |
| Run | Một execution có identity, lifecycle và state | Toàn bộ history của conversation |
| Assignment | Cơ chế giao việc duy nhất, hai chiều giữa con người và agent. Delegation cho specialist, chờ input, phê duyệt và handoff đều là các loại assignment | Chuyển quyền truy cập; giao việc không cấp quyền |
| Activation / lượt runtime | Một lần runtime nhận context và xử lý cho agent; ranh giới lượt cần chốt | Run mới bắt buộc mỗi lần gọi model/tool |
| Conversation | Dòng trao đổi có audience, participants và history | Task; một conversation có thể liên quan nhiều công việc |
| Session state | State hỗ trợ tiếp tục conversation, như summary và context coverage | Browser session/controller trong C6 cũ |
| Checkpoint | Execution snapshot/position để khôi phục graph | Persistent memory dùng lại tùy ý cho mọi agent |
| Agent config version | Instruction/model/skill/tool selection tại một phiên bản | Agent identity hoặc permission hiện hành vĩnh viễn |
| Template | Profile của một org hoặc use case: member, binding tool/nguồn, skill, role và business rule, luồng phê duyệt và effect, trigger, knowledge/fixture, eval. Chỉ là dữ liệu. Định nghĩa có version thuộc org gốc, không có `org_id`; org dùng nó ghim version và điền slot, runtime đọc bản dựng (ADR 016) | Code/connector, màn UI, grant cho người cụ thể; "prompt template" (không dùng nữa) |
| Org con (space) | Org có `org_id` riêng do admin org gốc mở; ghim một Template@version của org gốc và điền slot; thành viên là tập con của org gốc (ADR 016) | Thư mục, nhóm hay lớp trong một org; override cấu hình cục bộ |
| Slot | Giá trị riêng của nơi dùng mà định nghĩa Template khai (`slot:NAME`); org điền khi mở hoặc nâng version (ADR 016) | Secret/credential; biến môi trường của deployment |
| Role (access) | Tập quyền mà Template khai báo; người thật được gắn vào role lúc chạy | Role chuyên môn của agent; người cụ thể |
| Corpus | Một tập knowledge có nguồn, chiến lược phục vụ (`full_context`/`indexed`/`live`), mô tả "khi nào dùng" và grant riêng | Toàn bộ KB; một thư mục Drive bất kỳ |
| Skill | Procedural instruction: cách thực hiện một loại việc. Khai trong `skills/` của Template, bind cho agent, version theo Template version (từ 25/09/2026) | Executable tool, fact, credential hoặc quyền; skill không cấp quyền, không thêm tool/nguồn |
| Tool definition | Schema và mô tả capability thực tế trong catalog/version | Việc agent được chọn tool đồng nghĩa được phép gọi |
| Connection | Binding tới external system/identity và credential reference | Tool definition chung cho mọi user |
| Operation / receipt | Một action attempt logic và record kết quả external effect | Kết quả LLM nói rằng action đã thành công |
| Approval proposal | Nội dung có version/binding cần con người quyết định | Human reply bất kỳ hoặc một grant quyền |
| Chế độ duyệt (approval mode) | Thiết lập của từng người quyết định ai duyệt thay họ trong request của họ: **Tự động** — kế hoạch tự áp dụng, bộ duyệt tự động duyệt effect như Claude Code auto mode; **Duyệt kế hoạch trước** — kế hoạch và effect chờ chính người đó | Planning mode của agent trong Template (agent có lập kế hoạch không); "permission mode" |
| Bộ duyệt tự động (approval classifier) | Model riêng duyệt hoặc chặn effect thay requester khi chế độ duyệt là Tự động; chặn hoặc không có kết luận thì effect về lại con người | Agent làm việc; người duyệt; grant quyền |
| Effect luôn cần người duyệt | Effect Template đánh dấu không bao giờ để bộ duyệt tự động quyết định, ở mọi chế độ | Effect thường (`requires_approval`), vốn do người hoặc bộ duyệt tự động duyệt tùy chế độ |
| Câu tiến độ (progress note) | Một dòng agent điều phối nói với người dùng đang làm gì hoặc vừa biết gì trong lúc chạy; lưu trong hội thoại, xem lại được | Câu trả lời, evidence, hay history đưa vào model ở lượt sau |
| Phòng (room) | Hội thoại nhiều người và nhiều agent do Template khai (`rooms.yaml`); thành viên là người đang giữ role của phòng; có một agent chính nhận tin không nhắc @ | Kênh/nhóm chat ngoài cAI; agent đọc cả phòng |
| Hội thoại riêng (direct conversation) | Hội thoại của một người với agent (và các agent được giao việc), như trước Spec 055 | Phòng |
| Việc của agent (agent task) | Một lần agent giao việc cho agent khác trong một hội thoại/phòng: brief, các bước, tin qua lại, kết quả; hiện thành một dòng mở xem được | Nhiệm vụ (task của người); run |
| Điều hướng (guidance) | Chỉ dẫn requester gửi cho riêng một agent đang chạy, áp ở bước kế tiếp của agent đó | Việc mới; tạm dừng cả request (Spec 045) |
| Bản tóm tắt hội thoại (conversation summary) | Các dòng tóm các lượt cũ cho model khi history vượt ngưỡng; mỗi dòng gắn nguồn và requester, kiểm quyền từng dòng; tin gốc vẫn giữ | Memory lâu dài của agent; xóa history |
| Context | Input được chọn cho một lượt model | Toàn bộ database hoặc toàn bộ history |
| Knowledge | Nội dung nguồn và dữ liệu dẫn xuất phục vụ tìm kiếm/evidence | Memory do agent đề xuất hoặc instruction đáng tin |
| Audit | Lịch sử hành động/quyết định có authority và correlation | Debug log hoặc sampled trace |
| Evaluation | Kiểm hành vi/chất lượng trên case và cấu hình xác định | Chỉ unit test, smoke test hay một demo thành công |

## 3. Entity, dữ liệu tối thiểu và quyền ghi — đề xuất

Field dưới đây là **ý nghĩa cần có**, chưa chọn tên/type/nullability hoặc primary key vật lý. `Ref` phải đi kèm scope/version khi cần và được kiểm quyền khi sử dụng; biết một ID không cấp quyền đọc nó.

| Entity | Thông tin cần giải thích được | Owner logic / nguồn chính |
| --- | --- | --- |
| Principal | Internal identity, external identity mapping, status, organization scope | Identity/Governance; external IdP là nguồn xác thực |
| Agent + config version | Agent identity, owner, role, instruction, model config, skills/tools đã chọn, lifecycle version | Registry trong platform services |
| Template version | Identity, org, version, member/binding/rule/flow/trigger/corpus/eval, provenance | Registry. File là bản seed/export, DB là nguồn sự thật sau seed (ADR 009) |
| Member profile | Principal, kind, vị trí, trách nhiệm, tuyến báo cáo, role; agent có người giám sát | Registry/Identity. Người thật gắn vào role qua seed môi trường, không nằm trong git |
| Corpus | Org, Template, nguồn, chiến lược, mô tả, cap, grant | Knowledge (ADR 010) |
| Conversation + message | Conversation kind/audience, sender principal, order, content/ref, reply/correlation, run liên quan nếu có | Task Services |
| Conversation summary | Conversation, phạm vi message đã tóm tắt, summary version/content/ref và nguồn | Task Services sở hữu session record; runtime đề xuất compaction |
| Task | Objective/input, requester/audience, status, conversation/routine links và result refs | Task Services |
| Routine + occurrence | Owner, schedule/timezone/policy, task spec, occurrence identity và outcome | Task Services |
| Run | Run identity, initiating principal, scope, selected config, lifecycle revision, parent/correlation, engine mapping | Coordination |
| Assignment / child link | Parent, target agent/version, objective/input refs, status, result và delegation dedupe identity | Coordination |
| Checkpoint / continuation | Run/thread/checkpoint correlation, workflow/config versions, saved execution state và pending intent/wait | Coordination qua engine persistence; Runtime quản phần continuation của mình |
| Runtime outcome | Activation identity nếu dùng, outcome kind, proposed effect/result, usage, source refs và conflict/dedupe identity | Runtime tạo; Coordination nhận kết quả và chuyển lifecycle |
| Human request / proposal / decision | Target run/wait, request kind, content/version/digest, audience/approver authority, deadline, decision actor | Governance giữ approval truth; Coordination giữ wait execution |
| Tool/catalog version + connection | Input/output schema, capability, adapter version, identity/scope và secret ref | Integrations; Governance giữ policy/credential boundary |
| Operation + receipt | Stable action identity, args/target binding, attempts, provider reference, status/outcome uncertainty | Integrations |
| Source + document/chunk/index generation | Connection/source identity, document/version, digest, passage ref, embedding config, permission/freshness information | Knowledge; external system giữ bản nguồn |
| Retrieval evidence | Query/case correlation, source/document/chunk/version, passages được phép, outcome | Knowledge; citation không phải reusable permission grant |
| Memory entry | Subject/scope, category, content, provenance, version/status và expiry nếu policy yêu cầu | Memory service/module |
| Skill version | Hiện hành (Template, 25/09/2026): `skill_id`, tên, mô tả khi nào dùng, `required_tools`, instructions; version chính là Template version chứa skill, run pin qua snapshot. Source trace refs và review/publication chỉ cần khi có synthesis (F18, legacy) | Template (`skills/`); agent tham chiếu bằng `skills: [skill_id]` |
| Eval case/dataset + result | Case/version, input, expected behavior/rubric, grader/model/prompt/team/skill versions, observations/verdict/evidence | Evaluation; không ép mọi artifact thành SQL table |
| Audit entry | Actor, action, target/version, decision/effect, timestamp, correlation, safe details | Governance/Audit |
| Trace/metrics | Run/tool/model correlation, duration, errors, usage/cost, telemetry metadata | Observability; không làm execution source of truth |

## 4. Quan hệ phải thống nhất trước khi chốt schema

[Spec 003](specs/003-execution-state.md) và [ADR 004](decisions/004-week1-contract-alignment.md) chốt logical mapping tuần 1; chưa áp vào database. Physical fields/constraints còn cần BE/AI rà. Hướng hiện hành thay các câu hỏi mapping cũ như sau:

1. **Task–run:** chat/routine alert có run với task_id nullable; cuộc điều tra tạo một task chung cho các run/assignment. HR task riêng sau approval. Retry terminal tạo linked run mới; resume cùng run.
2. **Conversation–run:** một top-level request active; request mới FIFO bền. Wait giữ slot; human reply/approval đúng run đi ngoài queue mới; terminal giải phóng slot. Group-chat routing chi tiết vẫn Q06.
3. **Run–assignment–child run:** assignment/child run cùng task điều tra; ghi intent trước dispatch, kết quả keyed theo assignment. Cancellation propagation cụ thể cần task spec, không tự suy từ queue cancel.
4. **Approval–wait:** proposal/decision thuộc Governance, wait thuộc Coordination; decision phải trỏ đúng proposal version và wait. Chỉ human quyết định; agent chuyển tiếp về human trực tiếp giao task, escalation cấp trên do human chủ động yêu cầu. Cách mapping người nhận còn cần contract. ID chỉ unique theo proposal thì mọi consumer phải truyền đủ proposal + decision, hoặc chọn global decision ID (Q03).
5. **Agent–config–skills/tools:** pin config phục vụ reproducibility, nhưng permission/credential hiện hành vẫn cần re-check. Không giữ quyền cũ chỉ vì config cũ vẫn hợp lệ (Q02).
6. **Knowledge–memory–skills:** evidence từ source khác memory fact được đề xuất, và khác skill hướng dẫn. Promote giữa các loại phải có flow/policy, không chỉ insert sang một bảng khác (Q08).

## 5. Context gồm ba nhóm

| Nhóm | Chứa gì? | Lấy từ đâu? | Ai cập nhật? |
| --- | --- | --- | --- |
| Runtime context | Agent config/version, instruction, selected skill/tool definitions, trusted execution scope | Registry/Skills/Integrations/Governance | Owner cấu hình qua validation; runtime lấy snapshot phù hợp |
| State | Current request, objective, recent messages/summary, run progress, pending action/wait, tool result, human response | Task Services, Coordination/checkpoint, Integrations | Module sở hữu state; runtime báo outcome/update qua contract |
| Store | Facts, lessons, preferences có subject/scope và provenance | Memory | Write intent được validate/authorize; approval khi policy yêu cầu |

Retrieved knowledge được thêm vào context như evidence theo lượt; source/index có lifecycle riêng. Không phân loại mọi thứ đã ghi PostgreSQL là “Store”: conversation và checkpoint dù được lưu bền vẫn là State về mặt sử dụng.

LangGraph phân biệt checkpointer theo thread với store dùng cho memory giữa các thread. cAI vẫn cần mapping thread–run–conversation và ownership của summary; không tự dùng `thread_id = conversation_id` cho mọi multi-agent run. [LangGraph checkpoints](https://reference.langchain.com/python/langgraph.checkpoint), [LangGraph stores](https://github.com/langchain-ai/docs/blob/main/src/oss/langgraph/stores.mdx).

## 6. Ngữ nghĩa state — chưa chốt tên enum

| Đối tượng | Các trạng thái cần phân biệt | Invariant để review |
| --- | --- | --- |
| Run | Nhận/đợi chạy, đang chạy, đợi dependency/human, đang dừng, kết thúc | Requested cancel không bằng stopped; terminal run không tự mở lại vì duplicate event |
| Tool operation | Chưa dispatch, chờ approval, đã dispatch, thành công, thất bại chắc chắn, chưa rõ effect | Timeout không chứng minh external write thất bại; retry phải dựa receipt/reconciliation |
| Approval | Draft/submitted, approved/rejected, stale/expired, applied | Approved không bằng đã thực hiện; decision phải bind nội dung hiện hành |
| Skill | Draft, validation/review, published, suspended/retired | Draft hoặc validation failed không được runtime dùng như published. Skill trong Template chỉ có một trạng thái: có trong Template version đã validate; lifecycle đầy đủ chờ F18 |
| Ingestion | Đang đọc/xử lý, candidate generation, published, failed/revoked | Chưa xử lý xong không tự quảng bá toàn bộ generation là searchable/current |
| Memory | Đề xuất/đã chấp nhận, superseded/revoked/expired nếu policy dùng | Phải biết entry nào còn hiệu lực; scope/provenance không biến mất khi update |

Tên enum, transition, retry identity và transaction boundary được chốt trong spec/contract; không sao chép nguyên enum từ hai attachment chỉ vì chúng đã có bảng.

## 7. Source of truth, dẫn xuất và lưu trữ

- **Authoritative:** task/conversation, agent/template/skill version được duyệt, run/assignment/wait, approval/decision, memory được chấp nhận, external action receipt và audit. Owner logic ở bảng trên; PostgreSQL đã chọn nhưng physical schema còn review.
- **External authoritative source:** hệ thống nguồn (hiện là Google Drive/Sheets theo ADR 008) giữ tài liệu gốc; connector/index không tự thành nguồn đúng nhất khi source/quyền thay đổi.
- **Derived:** vector index, UI timeline/projection và policy cache nếu có. Phải biết nguồn rebuild và cursor/version; stale data không được dùng để vượt permission.
- **Artifact:** output, instruction body, evidence passage, eval dataset/report có thể cần content/ref storage; backend lưu và policy retention chưa chọn. Không mặc định S3-compatible storage, Redis hoặc BYTEA embedding là quyết định đã duyệt.
- **Secret:** credential value không đi vào các record nội dung thường; chỉ module có authority lấy secret theo purpose, các module khác giữ reference phù hợp.

## 8. Kiểm tra mô hình trước khi chuyển sang database/API

- Mỗi entity có owner; mỗi relation có scope và cardinality rõ.
- Chốt bảng global hay org-scoped; khóa/lookup/FK phải phù hợp. Cột `org_id` một mình không enforce isolation.
- Dedupe xác định key scope, payload digest và replay lifetime; cùng key khác payload là conflict cần xử lý, không tự trả receipt của tác vụ khác.
- Nếu invariant là một settled outcome/activation, uniqueness phải bảo vệ activation identity, không chỉ cặp activation + result key.
- Quyết định reference cứng/logic dựa invariant và ownership; không bỏ mọi FK chỉ để có thể tách service tương lai.
- Với unique key chứa nullable parent, PostgreSQL mặc định cho nhiều NULL; chọn semantics phù hợp trước DDL. [PostgreSQL constraints](https://www.postgresql.org/docs/current/ddl-constraints.html).
- Mỗi retained record có read/write authority, retention/deletion/revocation policy; thời hạn cụ thể còn mở, không tự invent.

Q01/Q02/Q03/Q07/Q08/Q09 trong [Scope](scope.md) là các quyết định đang chặn physical schema. Không chọn mọi default của attachment khi thiếu câu trả lời.
