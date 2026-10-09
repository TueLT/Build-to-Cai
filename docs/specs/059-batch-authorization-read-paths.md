# SPEC 059 — Kiểm quyền theo lô cho các màn đọc (mở hội thoại nhanh)

- Trạng thái: **Approved (thiết kế)** — Project Lead yêu cầu 06/10/2026 sau khi đo thời gian mở phòng "Điều hành đội xe";
  văn bản chờ Project Lead review khi mở PR.
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: platform (BE)
- Người/ngày phê duyệt: Project Lead — 06/10/2026 (thiết kế)

## Bối cảnh (đo 06/10/2026, dev stack, persona `user-fleet-manager`)

Mở phòng có 55 tin nhắn mất ~2 s. Nguyên nhân không nằm ở số tin mà ở số lần kiểm quyền: mỗi lần
`PlatformServices.authorize` tốn ~25–40 ms vì (1) gọi `current_policy()` — mỗi lần chạy truy vấn pin Template + danh sách
member dù policy đã có trong cache (`template/repository.py`), (2) ghi một dòng audit trong một transaction riêng.

| Route (lúc mở phòng) | Thời gian | Lần `authorize` (tài nguyên khác nhau) |
| --- | --- | --- |
| `GET /conversations/{id}/messages` | 1,66–1,78 s | 80 (50) — `redact_unreadable_sources`, mỗi nguồn của mỗi tin |
| `GET /tasks` | 2,30 s | 55 (55) |
| `GET /notifications` | 1,50–1,66 s | 57 (57) |
| `GET /conversations/{id}/threads` | 0,61–0,81 s | 29 (25) |

Thực hành phổ biến: engine phân quyền có API kiểm theo lô — một principal, nhiều tài nguyên trong một lần gọi
([AWS Verified Permissions `BatchIsAuthorized`](https://docs.aws.amazon.com/verifiedpermissions/latest/apireference/API_BatchIsAuthorized.html),
[Cerbos — batch nhiều tài nguyên mỗi request](https://www.mintlify.com/cerbos/cerbos/operations/performance)); với màn
danh sách: lọc bằng truy vấn DB trước rồi kiểm quyền từng tài nguyên còn lại
([AWS Security Blog](https://aws.amazon.com/blogs/security/use-amazon-verified-permissions-for-fine-grained-authorization-at-scale)).

## Mục tiêu

Bốn route trên trả về trong ~0,1–0,3 s với dữ liệu hiện tại, **không đổi kết quả phân quyền** và **vẫn audit từng
decision** (governance: mọi quyết định allow/deny có audit).

## Ngoài phạm vi

- Đổi quy tắc phân quyền, grant, policy hoặc cách redact.
- Cache decision giữa các request (mỗi request vẫn đánh giá lại; thu hồi quyền có hiệu lực ngay request sau).
- Tối ưu FE (số lần gọi `/runs/{id}/activity` ~0,11 s mỗi lần là chấp nhận được).

## Thiết kế

1. **`PlatformServices.authorize_many(context, action, resource_type, resource_ids, *, payload_digest=None)`** → map
   `resource_id → Decision` (không raise; caller tự xử lý deny). Trong một lần gọi: lấy policy/evaluator **một lần**,
   đánh giá **mỗi tài nguyên khác nhau một lần** (chuẩn hóa như `authorize`: `source_resource_id`, nguồn file
   `_authorize_file_source`), ghi audit **mọi decision** trong **một** transaction (một `insert … values` nhiều dòng hoặc
   executemany). Nội dung từng dòng audit giống hệt `authorize` đơn (event, resource, decision, reason, policy_version,
   decision_id).
2. **`current_policy` rẻ hơn:** kiểm pin Template trước; chỉ tải lại member khi pin hoặc dấu thay đổi member đổi (dùng
   tín hiệu sẵn có, ví dụ version/updated_at của member/role membership — nếu không có tín hiệu rẻ thì giữ nguyên và chỉ
   dựa vào mục 1). Không thêm TTL.
3. Áp `authorize_many` cho: `redact_unreadable_sources` (messages), threads, `GET /tasks`, `GET /notifications` — giữ
   đúng hành vi hiện tại (tin có nguồn bị deny vẫn bị redact như cũ; task/notification bị deny vẫn bị loại/ẩn như cũ).
4. Đường ghi (POST/PUT/DELETE), worker và các chỗ khác giữ `authorize` đơn.

## Phạm vi file/module

`backend/task_services/platform.py`, `backend/task_services/*` nơi có 4 route, `backend/persistence/audit.py`,
`backend/template/repository.py`, `backend/governance/*` nếu cần evaluator dùng lại; test trong `backend/tests/`;
`docs/implementation/platform-core.md` (một mục ngắn).

## Acceptance criteria

1. Với cùng dữ liệu, 4 route trả **đúng cùng nội dung** trước/sau (test so sánh: redact, lọc, thứ tự).
2. Số dòng audit `authorization:*` bằng **số tài nguyên khác nhau** được kiểm trong request (trước đây có thể nhiều hơn
   do kiểm trùng), mỗi dòng đúng decision/reason như `authorize` đơn; deny vẫn có audit.
3. Mỗi route: policy được tải ≤ 1 lần, audit ghi trong 1 transaction (test đếm bằng spy).
4. Đo lại trên dev stack (cùng phòng, cùng persona): messages, tasks, notifications, threads mỗi route ≤ 0,3 s (ghi số
   đo trước/sau vào mục Kết quả review).
5. Thu hồi quyền đọc một nguồn → request kế tiếp redact ngay (không cache decision giữa request).

## Verification

Unit: `authorize_many` (allow/deny/approval, chuẩn hóa nguồn, nguồn file, trùng id), audit một transaction. Integration:
4 route trước/sau cho cùng kết quả + số dòng audit; revoke → redact. Đo tay bằng curl như bảng Bối cảnh.

## Kết quả review

Bản cài đặt (chờ Project Lead review khi mở PR).

### Đã làm

- **`PlatformServices.authorize_many(context, action, resource_type, resource_ids, *, payload_digest=None)`** →
  `dict[resource_id → Decision | Denied]`, không raise. `Decision` là kết quả evaluator (allow / deny / allow cần duyệt);
  `Denied` chỉ cho nguồn `file:` bị từ chối ngoài evaluator (`file_unavailable`, `conversation_not_member`…), vì các deny
  đó không có `Decision`. Hàm `permitted(outcome)` = allow và không cần duyệt (đúng điều kiện `authorize` không có luồng
  duyệt). Key là ID caller truyền (trùng → một kết quả); chuẩn hóa như `authorize` (`source_resource_id`, nguồn file).
- **Lô kiểm quyền `authorization_batch(context)`** (context manager, `ContextVar`): trong lô, `authorize`,
  `authorize_any`, `authorize_many` và deny ngoài evaluator (membership, nguồn file) của **đúng** context đó dùng một
  evaluator (policy lấy lazy một lần), mỗi resource khác nhau đánh giá một lần và audit đúng một dòng (nội dung giống
  `authorize` đơn: event, resource, decision, reason, policy_version, decision_id); mọi dòng ghi bằng một `insert` nhiều
  dòng trong **một** transaction khi lô đóng — trước khi route trả dữ liệu, kể cả khi deny/exception. Context khác (ví dụ
  requester dựng lại cho run agent) không gộp. Ngoài lô, `authorize` ghi audit ngay như trước (lô một lần gọi).
- `persistence/audit.py`: tách `audit_row`/`authorization_row`/`denial_row` (dựng dòng) khỏi việc ghi; thêm
  `append_audits` (insert nhiều dòng) và `PgAuditSink.record_rows`. `append_audit`, `record_authorization`,
  `record_denial` giữ hành vi.
- Áp lô cho 4 route: `list_messages` (+ `redact_unreadable_sources` dùng `authorize_many`), `AgentThreadServices`
  (`list_for_conversation` và `get`), `list_tasks` (nguồn của task dùng `authorize_many`), `list_notifications` (task của
  notification đọc bằng một truy vấn rồi kiểm như `_read_task`: không có → bỏ, không audit; không phải
  requester/assignee → audit `task_not_member`; rồi `task.read` + `source.read`).
- Đường ghi, worker, history cho model và chỗ khác giữ `authorize` đơn (không mở lô). Worker sau đó dùng lô cho lượt dựng context: mục "Áp cho worker" bên dưới.

### Lệch so với thiết kế

- **Mục 2 (`current_policy` rẻ hơn): không làm.** `role_memberships` không có `updated_at`/version và gỡ người khỏi role
  là xóa dòng, nên không có tín hiệu rẻ mà vẫn bắt được mọi thay đổi member; theo đúng điều kiện của mục 2, giữ nguyên và
  chỉ dựa vào mục 1 (mỗi route giờ lấy policy đúng một lần).
- Giá trị của `authorize_many` là `Decision | Denied` thay vì chỉ `Decision` (lý do ở trên).
- Trong lô, mọi nguồn khác nhau của trang đều được đánh giá và audit; trước đây một tin dừng ở nguồn bị deny đầu tiên nên
  nguồn sau đó (của cùng tin) không được kiểm. Kết quả redact không đổi; số dòng audit = số resource khác nhau được kiểm
  (acceptance 2). Nguồn file được phép ghi dòng `conversation.read` của hội thoại chứa file — trùng resource với dòng
  `conversation.read` của route nên gộp làm một.
- Lô bao cả `conversation.read`/`notification.read` đầu route (không chỉ vòng lặp), để acceptance 3 (policy ≤ 1 lần,
  audit 1 transaction mỗi route) đúng cho cả request.

### Đo (06/10/2026, dữ liệu dev hiện tại, persona `user-fleet-manager`, phòng `conv_room_de39…` 55 tin)

Đo trong process (`TestClient(create_app())` trên DB dev, chỉ GET), median 5 lần sau 1 lần làm nóng; "trước" là cùng
code trước thay đổi (HEAD của nhánh). Câu lệnh SQL, dòng audit và commit đếm bằng event listener của SQLAlchemy.

| Route | Trước | Sau | SQL / request | Dòng audit | Transaction audit |
| --- | --- | --- | --- | --- | --- |
| `GET /conversations/{id}/messages?limit=100` | 1,56 s | 0,14 s | 332 → 16 | 80 → 12 | 80 → 1 |
| `GET /conversations/{id}/threads?limit=100` | 0,60 s | 0,11 s | 126 → 14 | 29 → 11 | 29 → 1 |
| `GET /tasks?limit=50` | 1,99 s | 0,08 s | 423 → 7 | 105 → 10 | 105 → 1 |
| `GET /notifications?limit=50` | 1,51 s | 0,07 s | 266 → 8 | 64 → 11 | 64 → 1 |

**Nội dung trả về giống hệt:** cùng persona, JSON 4 route trước/sau trùng từng byte. Mở rộng: 5 persona
(`fleet-manager`, `fleet-workshop`, `fleet-director`, `fleet-admin`, `fleet-no-role`) × 3 hội thoại (messages, threads) +
tasks (kể cả trang 2 theo cursor) + notifications = 52 response (200: 32, 403: 16, 404: 4): trùng hoàn toàn trừ
`correlation_id` của body lỗi (sinh mỗi request). Dữ liệu dev không có tin/task bị deny nguồn, nên nhánh deny được kiểm
bằng test tích hợp (dưới đây); các test kiểm kết quả đó cũng pass trên code cũ.

### Test

`backend/tests/integration/test_batch_authorization.py`: `authorize_many` (allow/deny/approval, chuẩn hóa nguồn `mcp:`,
nguồn file được phép và đã xóa, trùng id, danh sách rỗng; từng dòng audit so với `authorize` đơn); 4 route giữ kết quả
(redact, lọc, thứ tự, cursor), mỗi resource một dòng audit, policy lấy 1 lần và audit 1 transaction (spy); deny
`conversation.read` vẫn audit trong lô; thu hồi grant → request kế tiếp redact ngay. Phần kiểm kết quả của các test route
(bỏ phần đếm/audit) cũng chạy pass trên code trước thay đổi.

Bộ đầy đủ: `test:api` 1903 passed, 3 skipped. `test:db` (`-n 2`) 712 passed, 7 failed, 3 errors — tất cả là lỗi đã biết
từ trước hoặc chập chờn: `test_telegram_gateway` (3 error), `test_green_sm_flow::test_shift_start_routine_a05…`,
`test_export_reuse_flow::test_confirmation_round…` (đã biết); `test_agent_threads`, `test_pause_and_redirect_flow` (2),
`test_routine_followup_runner[_sample]`, `test_run_budgets_flow::test_tree_budget_child…` pass khi chạy lại riêng file
(`test_run_budgets_flow` lần chạy lại thì `test_cached_input_tokens…` — lỗi đã biết — fail thay). FE không đổi nên không
chạy `npm test`/build.

## Áp cho worker: lượt dựng context

Bổ sung sau bản cài đặt trên (phương án "lô theo lượt model"). Profile worker cho thấy khoảng 29% thời
gian mỗi lượt model nằm **trước** lời gọi provider, gần hết là chờ PostgreSQL trong chuỗi Context Builder: mỗi lần
`CurrentToolAccess.permits` (tool đọc, effect tool, corpus) đọc lại dòng `runs`, run context, viewer, lấy policy và ghi một
transaction audit riêng (28–38 lần kiểm mỗi lượt). Trước đây worker không hưởng lô vì mỗi lần kiểm dựng một
`ExecutionContext` mới.

- **`PlatformServices.authorization_step()`** (phạm vi của một lượt model, `ContextVar`): trong phạm vi, `authorize`,
  `authorize_any`, `authorize_many` và deny ngoài evaluator của cùng `PlatformServices` vào lô theo **từng context** (mỗi
  context một lô như trên: kiểm trùng đánh giá và audit một lần); policy/evaluator lấy một lần mỗi org; scope của
  evaluator đọc một lần mỗi lượt; `viewer()`, `run_context()` và `memo_in_step()` (dòng `runs` theo scope/run) đọc DB một
  lần mỗi lượt và trả lại cùng đối tượng, nên mọi kiểm quyền của run trong lượt rơi vào cùng lô. Lỗi khi đọc không được
  nhớ (lần sau đọc lại và audit lại như cũ, ví dụ danh tính không resolve được). Mọi dòng audit ghi **một** transaction
  khi phạm vi đóng.
- **Ranh giới:** `ContextBuildModel` (ngoài cùng chuỗi Context Builder) mở phạm vi; `ContextBuildBoundary` (ngay quanh
  port model, trong `SourceHandleModel`) đóng phạm vi rồi mới gọi port, nên audit của lượt luôn ghi xong trước lời gọi
  provider. Lượt dừng trước port (deny ở `AuthorizedContextModel` → chờ quyền, exception) vẫn đóng phạm vi khi thoát.
- **Không đổi:** decision giữ nguyên; tập dòng audit giữ nguyên, trừ kiểm trùng hệt nhau trong cùng lượt chỉ audit một
  lần (như lô của route). Không giữ gì qua lượt: lượt sau lấy lại policy, thu hồi quyền có hiệu lực từ lượt kế tiếp.
  Kiểm lúc gọi tool (gateway, `read_file`, sandbox, `conversation_files`) và lời gọi bên trong port model nằm ngoài phạm
  vi, ghi audit ngay như trước.
- **Trace:** span `context:build` (Spec 038) cho mỗi lượt: thời gian dựng context, số lần kiểm, số dòng audit, số lần lấy
  policy, thời gian ghi audit.

**Đo** (DB test local, engine `pool_pre_ping=True` như worker, policy sinh từ Template `_sample`, chuỗi
`AuthorizedContextModel` → tool (6 tool × `tool.execute` + `source.read`) → effect tool (6) → corpus (3 × 2); 20 lượt,
sau một lượt làm nóng; "trước" = cùng chuỗi không có phạm vi lượt, đúng đường code cũ):

| | Trước | Sau |
| --- | --- | --- |
| Thời gian dựng context / lượt | ≈ 1,05–1,11 s | ≈ 58–65 ms |
| Lần kiểm quyền / lượt | 24 | 24 (18 khác nhau) |
| Câu SQL / lượt | 250 | 12 |
| Lần lấy connection / lượt | 178 | 9 |
| Transaction audit (commit) / lượt | 24 | 1 |
| Dòng audit / lượt | 24 | 18 |
| Lần lấy policy / lượt | 24 | 1 |

**Test:** `backend/tests/integration/test_batch_authorization.py` (phần "Lượt dựng context của worker"): cùng danh sách
tool/effect/corpus và cùng tập dòng audit (so từng trường với kiểm đơn) cho allow/deny, policy lấy 1 lần, audit 1
transaction và đã ghi trước lời gọi model, resolver đọc run context/viewer/scope 1 lần mỗi lượt, thu hồi grant giữa hai
lượt có hiệu lực ở lượt sau, deny làm lượt dừng chờ quyền vẫn được audit, kiểm ngoài lượt vẫn ghi audit ngay.
