# Review API_DESIGN.md và DATABASE_DESIGN.md

> Review ngày 18/09/2026. Kết luận: **giữ làm proposal, chưa dùng nguyên bản làm contract để sinh implementation/migration.** Hai file gốc không bị sửa. P1 = cần sửa trước khi code phần phụ thuộc; P2 = cần làm rõ trong vòng thiết kế kế tiếp. Đây là lỗi/gap trong tài liệu, không phải phát hiện vulnerability hoặc lỗi đã chạy trong production.

## 1. Bản được review và căn cứ

- `API_DESIGN.md`: 565 dòng; SHA-256 `B3491055EB9B17F12CC41A4F09544386BF887A6581904D7EEBFCCBB8342958BA`.
- `DATABASE_DESIGN.md`: 596 dòng; SHA-256 `78B94505D18D067998F4308552738A3286F9B6DBD54DEA4209C907E24E864BB3`.
- Nguồn là hai attachment người dùng gửi từ Downloads; line references dưới đây áp dụng cho đúng hash này. Hai attachment chưa được nhập vào repo thành schema/API authoritative.
- Đã đọc đầy đủ hai file, đối chiếu [roadmap](../../roadmap.md), [scope](../scope.md), [architecture](../architecture.md), ADR 001–003 và scaffold hiện có. Các ADR vẫn ghi Proposed, không tự đánh dấu Accepted trong review này.
- Các dẫn chiếu “doc-pinned”, review Fxx, S1–S5/C1–C6 trong attachment trỏ tới tài liệu lịch sử không nằm trong checkout hiện tại. Không chứng nhận mọi yêu cầu trích dẫn đó vẫn được duyệt; mã Fxx cũ **không đồng nghĩa** F01–F34 của roadmap.
- Review kỹ thuật được đối chiếu nguồn chính thức và kiểm tra lại các finding để loại suy diễn, đặc biệt về shorthand schema, hidden task và quyền SSE. Không chạy DDL/migration hoặc kiểm load/performance vì đây chưa phải schema/code thực thi.

## 2. Những điểm nên giữ

Phân biệt acceptance/completion (API 38); lookup trạng thái bền (186–195); lưu intent trước effect (232; DB 228–241, 428–446); approval không tăng quyền (API 248); trusted tool context không lấy từ output model (365); reconciliation khi effect uncertain (492); config/version và evidence có provenance; audit tách telemetry. Các ý này phù hợp protected invariants của harness, nhưng vẫn cần transaction/contract cụ thể.

## 3. Findings cần sửa trước implementation

### R01 — P1: Scope cũ khôi phục C6 và sai nguồn skill synthesis

**Chứng cứ:** API 21, 155, 407–428, 490; DB 169, 456–495. Hai file còn computer provisioning, browser session/control/demo capture và synthesis từ demo manifest. Scope hiện tại loại Shared VM/computer use/teach-by-demo, giữ synthesis từ execution trace (F18).

**Tác động:** team sẽ làm phần đã loại; skill synthesis hiện hành lại không có source contract đúng. **Đề xuất:** tách C6/demo sang lịch sử ngoài scope; thiết kế trace/run artifact + version/digest + allowed audience + validation/review cho synthesis. Giữ workspace cộng tác; không xóa F01 vì tên “workspace” trùng C6 cũ.

### R02 — P1: Proposal kind/state giữa API và DB không khớp

**Chứng cứ:** API 160, 240–242 dùng `publication`; DB 502, 507 chỉ chấp nhận `operation|agent_config`. DB 517 nói operation chuyển `denied`, nhưng CHECK chứa `rejected`, không có `denied`. Decision ở DB 522 có thể dùng tên khác proposal status, nhưng cần mapping rõ.

**Tác động:** triển khai theo đúng hai bản sẽ từ chối publication hoặc ghi trạng thái denial sai enum. F26 còn cần configurable approval ngoài tool/config; API chỉ reserve plan/milestone, chưa mô tả delegation/output/memory approval.

**Đề xuất:** một discriminated proposal contract chung theo type, target/version/digest, authority và transitions; thống nhất decision→proposal→run mapping. Ghi điểm policy được phép tạo approval; không tự bật mọi loại approval trong hero flow.

### R03 — P1: Unique key không dedup được root assignment có parent NULL

**Chứng cứ:** DB 218 cho `parent_id NULL`; 225 dùng `UNIQUE(run_id,parent_id,delegation_key)`. PostgreSQL mặc định coi NULL khác nhau trong unique constraint. [PostgreSQL constraints](https://www.postgresql.org/docs/current/ddl-constraints.html#DDL-CONSTRAINTS-UNIQUE-CONSTRAINTS).

**Tác động:** hai root assignment cùng run/key vẫn hợp lệ theo constraint đã mô tả; một guard khác có thể ngăn nhưng chưa được chỉ ra. **Đề xuất:** chọn `NULLS NOT DISTINCT` nếu version phù hợp, partial unique indexes cho NULL/non-NULL hoặc root key không NULL. Thêm rule cùng key khác digest; không coi key này bảo đảm exactly-once external effect.

### R04 — P1: Không bảo vệ “một settled outcome cho mỗi activation”

**Chứng cứ:** DB 279 và API 222 yêu cầu đúng một outcome; DB 284 chỉ unique `(activation_id,result_key)`.

**Tác động:** cùng activation với `result_key=a` và `result_key=b` đều hợp lệ, dù một outcome là Final và một là Delegate. Chưa có transaction/CAS được mô tả để loại trường hợp này. **Đề xuất:** unique settled outcome theo activation identity, giữ result key/digest để replay/conflict; ghi outcome, transition và pending effect theo boundary nhất quán.

### R05 — P1: Idempotency/dispatch chưa có hợp đồng transaction và recovery đủ rõ

**Chứng cứ:** DB 25 nói idempotency bằng constraint “not app logic”; inbox/outbox ở 228–241 và OPLOG ở 428–446 là nền tốt nhưng chưa chốt atomic write set, competing worker claim và hồi phục dispatch chưa ack. API 36 bắt key cho retry, nhưng retry ở 103/191 ghi “—”; 213 trả 409 cho duplicate ResumeWait, khác convention trả original result.

**Tác động:** các module có thể ack trước durable handoff, xử lý key khác payload như duplicate hoặc dispatch lặp sau crash. **Đề xuất:** thống nhất key scope/digest/retention, duplicate-vs-conflict response, transaction/claim authority và reconciliation. Không buộc thêm queue/service. POST tự nó không bảo đảm idempotency. [RFC 9110 §9.2.2](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2).

### R06 — P1: Coverage chưa đủ cho template/eval là ưu tiên của dự án

**Chứng cứ:** API registry 146–162, DB registry 137–186 mới bao phủ agent/skill; `registry.test_run` chỉ gắn skill. Chưa chỉ rõ source/contract cho prompt template, team topology/version, dataset/grader/model/config và eval result của F06/F08/F29–F32.

**Tác động:** team có thể coi bộ endpoint/table là toàn bộ scope và bỏ phần harness/template eval. **Đề xuất:** thêm bảng Fxx → owner → source of truth → contract/spec → trạng thái thiết kế. Không bắt mọi eval thành REST endpoint hoặc SQL table; CLI/job/artifact hợp lệ nếu có contract/version/evidence.

## 4. Findings cần làm rõ trước khi chốt contract liên quan

### R07 — P2: Quyền history, WS và SSE conversation chưa nhất quán

**Chứng cứ:** API 88 yêu cầu `transcript:READ`, 90 ghi `conversation:READ` cho SSE/replay, 532/538 yêu cầu transcript permission cho topic chứa content.

**Đánh giá:** đây là contract inconsistency; **chưa kết luận bypass thực tế**, vì quy tắc chung 538 có thể yêu cầu quyền mạnh hơn. **Đề xuất:** một authorization/content filter chung cho cùng nội dung trên history/live/replay. Nếu SSE chỉ metadata, khai báo schema khác. Với browser native EventSource, cũng cần chốt cookie/ticket hay fetch streaming; API bearer convention chưa tự đáp ứng tùy chọn header của EventSource. [WHATWG EventSource](https://html.spec.whatwg.org/multipage/server-sent-events.html).

### R08 — P2: Durable replay và delta content thiếu storage/cursor contract tương ứng

**Chứng cứ:** API 517, 522, 532–545 hứa per-topic sequence/order/replay cho conversation/task/approval; DB 264 chỉ có sequence trong một run, message 114–122 không có conversation cursor. API 532 dùng delta token từ run_event nhưng DB 267 và API 538 chỉ cho sanitized refs ngoài conversation.

**Tác động:** hai child run cùng seq có thể bị merge/dedupe sai nếu FE/BE tự diễn giải; token content chưa rõ lưu ở đâu và ai được đọc. **Đề xuất:** định nghĩa durable merged cursor/projection hoặc snapshot+resync, phân biệt live-only delta với retained event, gap/retention và content owner. Không kết luận phải bỏ WS hoặc phải thêm event table mới; cần thống nhất cam kết với storage.

### R09 — P2: Identity/trusted scope và policy defaults chưa có decision hiện hành

**Chứng cứ:** API 34, 395, 462 dùng Entra JWT và org “from token” nhưng chưa chốt access-token audience/issuer, allowed tenants, mapping `tid/oid → principal/org` hoặc service actor verification. DB 75–76 dùng global unique object ID/email; 145 mặc định agent `execution_mode=system`. API 274–276 và DB 327 pin cache/staleness timings mà chưa có approval/measurement trong repo hiện tại.

**Tác động:** các nhóm có thể hiểu identity/authority khác nhau hoặc coi default lịch sử là chính sách đã duyệt. **Đề xuất:** auth profile + role/execution authority decision riêng; reject token sai audience/issuer/actor, map identity đáng tin cậy, không dùng email để authorize. Microsoft khuyến nghị định danh tenant/object và kiểm claims liên quan. [Microsoft claims validation](https://learn.microsoft.com/en-us/entra/identity-platform/claims-validation). Review này không chọn default execution mode hoặc SLA thay người dùng.

### R10 — P2: Một số reference/key/index cần chuẩn hóa

| Vị trí | Vấn đề cụ thể | Hướng sửa/giới hạn kết luận |
| --- | --- | --- |
| DB 315–316; API 295 | Role PK `(role_name,principal_type)` không có org dù role lưu org và API resolve theo org | Chốt role name global hay per-org; nếu per-org thì khóa/lookup/reference cùng scope. Không suy ra cần multi-company SaaS. |
| DB 323 | Mapping ghi FK chỉ `role_name` trong khi role key gồm type | Có thể là shorthand vì type đã có; ghi đủ composite reference trước DDL. |
| DB 216, 277 | Assignment PK `(run_id,assignment_id)` nhưng activation ghi FK đơn | Ghi rõ composite/logical check; không coi bảng mô tả hiện tại là migration đã lỗi. |
| DB 522 so với 252/258; API 194 | Decision unique theo proposal nhưng wakeup/resume dùng decision ID đơn lẻ/global unique | Chọn cùng identity scope hoặc truyền đủ composite identity để hai proposal không va chạm. |
| DB 378–380 | Index `(org_id,run_id)` nhưng run_id chỉ nằm trong `ctx JSONB` | Thêm cột hoặc ghi expression index; không để migration generator đoán. |
| DB 78 và các relation scope | Một FK theo resource ID không tự kiểm cùng org | Chỉ ra module/constraint chịu invariant cùng scope; có cột org chưa đủ là enforcement. |

Không coi việc một hàng viết gọn thiếu `org_id` là lỗi đã xác nhận: DB 14/310 đã quy định global rằng mọi bảng có org. Review yêu cầu biểu diễn nhất quán khi tạo DDL.

### R11 — P2: Conversation, routine và run control còn các quyết định mở

**Chứng cứ:** API 89/92 cho agent work không tạo “formal task”, DB 197/265 cần task ID; API 140 khớp reply với “conversation's open task”; API 125 yêu cầu overlap_policy nhưng DB routine 128 chưa map field; API 184–195 chưa làm rõ user pause/resume hoặc specialist escalation.

**Đánh giá:** chat có thể tạo internal task nên chưa phải mâu thuẫn chắc chắn; routine policy có thể ở JSON nhưng chưa ghi. **Đề xuất:** chốt Q01/Q06/Q07: internal task hay taskless run; reply bind đúng run/wait/proposal hoặc hỏi khi ambiguous; persist timezone/overlap/catch-up rõ; pause/cancel khác nhau và specialist cần hỗ trợ đi qua coordinator. Không mặc định một conversation chỉ có một task mở.

### R12 — P2: RAG ingestion/quyền cần contract chi tiết hơn các cột revision

**Chứng cứ:** API 446–451, DB 533–546 có source/version/cursor/revision/chunk nhưng chưa xác định source item identity, ingest job/status/checkpoint, quyền của ai đối với chunk, publish generation và xử lý revoke/delete. `embedding BYTEA` ở DB 21/536 giữ bytes, chưa chỉ ra cơ chế semantic ranking/index.

**Tác động:** chưa chứng minh được F19/F20 chạy và chặn nội dung bị thu quyền; `state=authorized` không phải access matrix cho mọi user. **Đề xuất:** source/connection/document identity, ingestion state, sync/revocation/freshness và query authorization contract; chọn embedding/vector path qua review, không coi pgvector là drop-in đã được chứng minh. SharePoint sync qua Graph phải tính pagination, delta token, delete và resync khi cần. [Microsoft Graph driveItem delta](https://learn.microsoft.com/en-us/graph/api/driveitem-delta?view=graph-rest-1.0).

### R13 — P2: Session/memory và UI configuration chưa có coverage rõ

**Chứng cứ:** DB 109–122 chưa mô tả sender user, conversation kind/ordering/summary; memory 554 có scope/category/source nhưng chưa có write/review/update-conflict semantics. API mới có endpoint inventory; group/lounge/handoff read-only, Studio relation save/apply và config-through-chat chưa được map đầy đủ.

**Đề xuất:** chỉ định nguồn session summary/compaction, author identity và audience/write policy; memory có authority và lifecycle riêng; bổ sung coverage F02/F07/F08/F15/F16. Không tự chọn retention, schema hay quyền team memory khi Q02/Q08 còn mở.

## 5. Chỉnh nhỏ nên gộp cùng vòng sửa

- API 49–60 định nghĩa error envelope chung, 362–363 trả shape khác cho tool failure: chọn một hoặc khai báo exception có schema.
- API 555–556 dùng “chosen/resolved” trong tài liệu proposal; đổi nhãn theo decision evidence, không dùng chữ đó để mặc định approval.
- DB 542 yêu cầu `installation_id` nhưng chưa có producer/mapping; bổ sung định nghĩa hoặc xem lại tính bắt buộc.
- API health `/healthz` và DB/API scaffold hướng tới bước mới khác `/api/health` hiện chạy: cập nhật contract/migration nếu đổi, không mô tả endpoint proposal như đã triển khai.
- S3 trong tên module credential ở tài liệu cũ không tự là Amazon S3; tách rõ tên module và công nghệ. Redis, S3-compatible artifact storage, Guacamole, physical schemas và numeric timing defaults không tự được duyệt vì có trong attachment.

## 6. Thứ tự sửa đề xuất

1. Đối chiếu F01–F34, bỏ scope C6/demo, ghi các default chưa được duyệt và nguồn trace cho synthesis.
2. Chốt domain decisions Q01–Q03: task/run/assignment, principal/authority, approval model. Dùng [Domain model](../domain-model.md) làm draft trao đổi.
3. Đồng bộ API/DB về proposal union/state, identity/key scope, uniqueness, durable transaction/dispatch và replay semantics. Dùng [Module contracts](../module-contracts.md) để xác định owner.
4. Map coverage cho registry/templates/eval, session/memory, RAG và governance; chọn contract phục vụ hero flow sau khi flow được duyệt.
5. Sau khi phê duyệt, mới viết schema/migration/OpenAPI và test constraints/contract. Không scaffold lại toàn bộ backend từ các mặc định của hai attachment.

**Câu hỏi cần Project Lead review trước:** chat run có internal task hay không; delegation identity mapping; actor/authority model; proposal kinds và policy; hero flow. Những gap này được ghi mở trong ba doc draft, không được tự giải quyết bằng giả định.
