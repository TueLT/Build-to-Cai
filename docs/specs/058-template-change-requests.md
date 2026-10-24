# SPEC 058 — Yêu cầu sửa Template gửi admin duyệt

> **Bị thay bởi [Spec 065](065-tickets-and-admin-assistant.md)** (ticket + trợ lý quản trị): UI của spec này đã tháo, Green SM
> không còn `template.propose`/`template_request_change`; route, service, bảng và test giữ nguyên, code sẽ xóa ở đợt sau.

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): built-in `template_change` → `template_request_change`.

- Trạng thái: **Draft, chờ Project Lead duyệt**. Code đã implement kèm test trên nhánh `feat/template-change-tickets`, chỉ merge sau khi spec được duyệt. Spec này mở thêm một đường sửa Template ngoài quyết định "lưu trực tiếp, không qua draft/approval" của config editor và [Spec 056](056-role-config-tab.md) §3, và thuộc phạm vi Template (Scope §5).
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công.
- Người/ngày phê duyệt: chưa có.
- Quyết định đã xác nhận với người yêu cầu task (05/10/2026):
  1. Người không có quyền sửa phải **gửi yêu cầu** để admin duyệt trên `/admin/`. Áp dụng cho cả 4 đường sửa Template: role và quyền (Spec 056), cấu hình agent (config editor), tạo và bật/tắt agent (Spec 014), connector (Spec 016).
  2. Người có quyền ghi tương ứng (admin) **vẫn lưu trực tiếp** như hiện nay, vẫn có version và audit. Họ không cần gửi yêu cầu.
  3. **Approval sửa Template của admin được xử lý như approval trong conversation.** Yêu cầu là một proposal `template.change` gắn với một run, dùng chung bảng `proposals`/`decisions`, chung route `POST /approvals/{proposal_id}/decisions` và cùng ngữ nghĩa approve/reject/revise, revision, digest, hạn duyệt, audit. Điểm khác duy nhất là người duyệt: admin thay cho requester.
  4. Mục tiêu của (3): người dùng chỉ cần bảo agent sửa Template, agent tự tạo yêu cầu; admin duyệt như phiếu thường. Đã làm ở §8 (bổ sung 05/10/2026).
- Quyết định nền: [ADR 009](../decisions/009-platform-first-scope-reset.md) (Template là dữ liệu, DB là nguồn sự thật), [policy decisions](../decisions/policy-framework-decisions.md) (chỉ con người duyệt, duyệt không cấp quyền), [Spec 005](005-policy-framework.md) §3–4 (proposal, digest, decision), [Spec 056](056-role-config-tab.md), [Spec 014](014-agent-create-disable.md), [Spec 016](016-google-workspace-mcp-and-connector-directory.md).

## Mục tiêu

- Người dùng không có quyền ghi vẫn đề xuất được thay đổi Template ngay trên màn hình sửa. Nút "Lưu" đổi thành "Gửi yêu cầu duyệt".
- Admin thấy mọi yêu cầu của org trong tab mới **"Yêu cầu sửa Template"** của `/admin/`. Admin xem nội dung, duyệt hoặc từ chối kèm ghi chú.
- Thay đổi chỉ được áp sau khi admin duyệt. Lúc áp, quyền được kiểm trên chính admin, kết quả là một Template version mới, có audit như khi admin tự lưu.

## Ngoài phạm vi

- Phần "forbidden" của prompt (đoạn cấm chỉ admin được sửa, user không được gửi yêu cầu). Người yêu cầu task bỏ dòng này khỏi bảng phân quyền ngày 05/10/2026. Hiện yêu cầu sửa instructions là sửa toàn bộ; admin kiểm nội dung khi duyệt.
- Sửa nội dung yêu cầu sau khi gửi. Người gửi gửi yêu cầu mới; yêu cầu cũ hết hạn hoặc bị từ chối.
- Thông báo (notification) cho admin khi có yêu cầu mới (§9).
- FE gửi yêu cầu cho tạo agent và connector: API đã nhận, nhưng màn hình hiện cần chính quyền ghi để đọc (`agent.create` cho creation options, `connector.manage` cho danh mục), nên người không có quyền chưa mở được form (§9).
- Gắn người vào role (vẫn hoãn theo scope, chờ SSO).

## 1. Quyền

- **Gửi yêu cầu:** action mới `template.propose`, resource type `template`, resource ID là org ID. Template khai `{action: template.propose, resource: org:<org_id>}`, chỉ trên org của chính Template. `DERIVATION_VERSION` tăng từ 12 lên 13. Template mẫu `_sample` cấp quyền này cho `area-director` (`user-sample-director`), kèm `admin.view` để role này xem được tab Role & quyền. Không cấp cho `ops-manager`, vì nhiều test dựa vào việc manager không có `admin.view`.
  - Người gửi còn phải đọc được thứ mình sửa, qua đúng gate đọc của màn hình: `admin.view` cho role, `agent.read` cho cấu hình agent.
  - Server kiểm quyền ghi trước. Nếu người gửi đã có quyền ghi của thao tác thì trả 409 `template_change_direct_save`, vì admin lưu trực tiếp (quyết định 2). Sau đó mới kiểm `template.propose` và gate đọc.
- **Người duyệt (admin):** người có **quyền ghi của chính thao tác** (bảng §2) tại lúc duyệt. Route decision cũ kiểm thêm:
  - Phiếu `template.change` có `approver_ref` = `template-admins:<org_id>` (không phải một principal). Thay cho `actor == approver_ref` + `approval.decide` trên chính mình, route gọi `PlatformServices.authorize(<gate action>, <gate resource>, payload_digest = content_digest của proposal)`. Decision nào cũng ghi audit.
  - Người gửi không tự duyệt yêu cầu của mình (403 `template_change_self_approval`), kể cả khi về sau được cấp quyền ghi.
  - Chỉ có `approve`/`reject`/`revise`. Không có bản sửa kèm decision (`plan` → 422).
- **Duyệt không cấp quyền:** thay đổi được áp **bằng danh tính và quyền của người duyệt**. Worker gọi lại đúng service ghi (cùng validate, cùng kiểm quyền có audit) với caller là admin. Nếu admin mất quyền giữa lúc duyệt và lúc áp thì yêu cầu thất bại với `permission_denied`. Template version mới có `created_by` = admin; audit mang cả người gửi.
- **Xem yêu cầu:** `GET /template-changes` trả mọi yêu cầu trong org cho người có `admin.view`. Người có `template.propose` mà không có `admin.view` chỉ thấy yêu cầu của chính mình. Không có cả hai quyền thì nhận 403. `GET /approvals/{proposal_id}` của phiếu `template.change` mở cho người gửi và người có gate của thao tác.
- Gửi, duyệt và áp chỉ chạy ở `local`/`test`/`demo` như mọi editor Template. `production` trả 403 `demo_configuration_only`.

## 2. Thao tác được hỗ trợ

`body` là đúng command của route ghi trực tiếp, nên một yêu cầu luôn áp được bằng đúng service đó.

| `operation` | `target` | `body` (schema) | Gate của admin | Service áp |
| --- | --- | --- | --- | --- |
| `role.create` | role_id mới | `CreateRoleCommand` | `role.manage` trên org | `RoleConfigServices.create` |
| `role.update` | role_id | `UpdateRoleCommand` | `role.manage` trên org | `RoleConfigServices.update` |
| `role.delete` | role_id | `{expected_template_version}` | `role.manage` trên org | `RoleConfigServices.delete` |
| `agent.configure` | agent_id | `CreateConfigurationRevisionCommand` | `agent.configure` trên agent | `AgentConfigurationServices.save` |
| `agent.create` | agent_id mới | `CreateAgentCommand` | `agent.create` trên org | `AgentLifecycleServices.create` |
| `agent.set_status` | agent_id | `SetAgentStatusCommand` | `agent.configure` trên agent | `AgentLifecycleServices.set_status` |
| `connector.enable` | connector_id | `EnableConnectorCommand` | `connector.manage` trên org | `ConnectorServices.enable` |
| `connector.disable` | connector_id | `DisableConnectorCommand` | `connector.manage` trên org | `ConnectorServices.disable` |

- Lúc gửi, server parse `body` bằng đúng schema (sai thì 422 `invalid_configuration`) và kiểm `target` còn tồn tại trong Template hiện hành với các thao tác sửa/xóa/bật/tắt (không có thì 404). Validate đầy đủ (tham chiếu, matrix quyền, no-escalation của Spec 014) chạy lúc áp, trên quyền của admin.
- `expected_template_version` / `expected_version` trong `body` giữ nguyên ngữ nghĩa optimistic concurrency. Nếu Template đã đổi sau lúc gửi thì lúc áp trả 409, yêu cầu thất bại với `template_changed`, và người gửi tải lại rồi gửi yêu cầu mới. Như vậy không bao giờ ghi đè thay đổi của người khác.

## 3. Mô hình: yêu cầu = proposal trên một run

- `POST /template-changes` ghi trong một transaction:
  - `execution_scopes`: một scope gốc của người gửi.
  - `runs`: một **run nền tảng**, `agent_id` = `platform:template-change`, không gắn request và conversation, `initiator_id` = người gửi, `objective` = tiêu đề yêu cầu. Run có trạng thái `waiting_human`/`approval`, với `wait_id`/`wait_revision` = proposal.
  - `proposals`: revision 1, `action` = `template.change`, `recipient_ref` = `<loại>:<target>` (`role:`, `agent:`, `connector:`), `approver_ref` = `template-admins:<org_id>`, `content_digest` tính như mọi proposal, `expires_at` theo `CAI_APPROVAL_TTL_HOURS`.
  - Audit `template_change.requested`.
- Payload (`TemplateChangePayload`) thuộc digest, bất biến theo revision:
  - `title`: tiêu đề do server sinh, ví dụ "Sửa role ops-manager".
  - `summary`: lý do của người gửi, có thể trống, tối đa 2000 ký tự.
  - `operation`, `target`, `body` (đã chuẩn hóa theo schema).
  - `base_template_version`: version hiện hành lúc gửi.
  - `gate`: `{action, resource_type, resource_id}`.
- Run nền tảng không có graph và không có snapshot cấu hình. Worker không resume nó bằng coordinator mà áp thay đổi trực tiếp (§5). Proposal hết hạn đi đúng đường cũ (`expire_approvals`): run `failed` với `approval_expired`, kèm notification cho người gửi.
- Trạng thái yêu cầu suy ra từ proposal và run:

| `status` | Điều kiện |
| --- | --- |
| `pending` | proposal `pending`, run `waiting_human` |
| `approved` | đã có decision `approve`, worker chưa áp xong (run vẫn `waiting_human`) |
| `applied` | run `succeeded`; `result.template_version` là version mới |
| `rejected` | decision `reject` hoặc `revise` (`revise` = trả lại kèm ghi chú; người gửi gửi yêu cầu mới); run `cancelled` |
| `failed` | áp lỗi; run `failed`; `result.code` thuộc `template_changed`, `permission_denied`, `invalid_configuration`, `not_found`, `conflict` |
| `expired` | run `failed` với `approval_expired` |

## 4. Route

| Route | Gate | Hành vi |
| --- | --- | --- |
| `POST /api/v1/template-changes` | `template.propose` (digest = nội dung yêu cầu) + gate đọc của mục sửa | Tạo yêu cầu. Bắt buộc `Idempotency-Key`; gửi lại cùng key thì trả cùng receipt. Trả `{proposal_id, run_id, status: pending, title}` |
| `GET /api/v1/template-changes?status=` | `admin.view` hoặc `template.propose` (§1) | Mới nhất trước, tối đa 100. Mỗi mục có payload, người gửi, trạng thái, decision (người duyệt, ghi chú), kết quả, `expected_version` của proposal và `can_decide` (probe gate, có audit; luôn false với người gửi) |
| `POST /api/v1/approvals/{proposal_id}/decisions` | gate của thao tác (§1) | Route cũ, không đổi contract |
| `GET /api/v1/approvals/{proposal_id}` | người gửi hoặc gate của thao tác | Route cũ |

## 5. Worker áp thay đổi

- Bước mới `apply template changes` trong vòng worker, chạy ngay sau bước resume decision. Bước này chọn run nền tảng đang `waiting_human/approval` mà proposal đúng `wait_id`/`wait_revision` đã có decision.
- Worker áp trước, rồi mới đóng run bằng CAS `waiting_human` → trạng thái cuối. Worker khác đã đóng run thì bỏ qua. Nếu gặp lỗi bất ngờ (không phải lỗi nghiệp vụ ở dưới) thì chỉ log, run giữ nguyên để lượt sau thử lại; áp lại an toàn nhờ idempotency. Cụ thể:
  - `approve`: gọi service ở §2 với caller = người duyệt (`decisions.actor_id`), `Idempotency-Key` = `tcr:<proposal_id>:r<revision>`. Nếu áp lại sau khi worker chết giữa chừng thì service replay đúng receipt, không tạo version thứ hai.
    - Thành công: run `succeeded`, `output` = `{outcome: applied, template_version, receipt}`, audit `template_change.applied`.
    - Lỗi: run `failed`, `failure` = `{code, message}`, audit `template_change.failed`.
  - `reject`/`revise`: run `cancelled`, `output` = `{outcome: rejected, choice, comment}`.
- Run đang chạy của người khác giữ Template version đã pin, như mọi lần lưu.

## 6. FE

- **Tab mới "Yêu cầu sửa Template"** trong `/admin/`, đặt sau "Role & quyền", ẩn/hiện theo `admin.view` như các tab khác.
  - Danh sách lọc theo trạng thái (mặc định "Chờ duyệt"). Mỗi mục hiện tiêu đề, người gửi, thời điểm, thao tác + đối tượng, lý do, version gốc, nội dung thay đổi (JSON đã định dạng), trạng thái và kết quả.
  - Khi `can_decide` thì có nút **Duyệt** và **Từ chối**, kèm ô ghi chú. Từ chối thì bắt buộc nhập ghi chú. Quyết định đi qua `POST /approvals/{id}/decisions` như phiếu duyệt trong hội thoại.
- **Tab Role & quyền** (Spec 056) có thêm `can_propose` trong `GET /admin/roles`.
  - `can_manage` = true: giữ nguyên hành vi lưu trực tiếp.
  - Chỉ có `can_propose`: form tạo/sửa/xóa vẫn mở, ô "Lý do" xuất hiện, nút "Gửi yêu cầu duyệt" gọi `POST /template-changes`. Sau khi gửi hiện "Đã gửi yêu cầu, chờ admin duyệt".
- **Cấu hình agent** (Agents): `GET /agents/{id}/configuration` có thêm `can_configure` và `can_propose`. Khi chỉ có `can_propose` thì nút lưu và bật/tắt agent gửi yêu cầu (`agent.configure` / `agent.set_status`) thay vì ghi trực tiếp.

## 7. Audit

- `template_change.requested`: actor là người gửi, resource là proposal, reason = operation.
- `approval.decided`: không đổi, actor là admin.
- `template_change.applied` / `template_change.failed`: actor là admin, `subject_id` là người gửi, reason = `template_version_<n>` hoặc mã lỗi.
- Mỗi thao tác ghi của service vẫn ghi audit riêng (`role.updated`, `agent.configuration.applied`…) với actor là admin.

## 8. Agent tạo yêu cầu thay requester (built-in `template_change`)

Quyết định đã xác nhận với người yêu cầu task (05/10/2026):
- (a) Agent gửi yêu cầu rồi trả lời ngay. Run hội thoại **không** chờ admin, nên hội thoại không bị khóa trong lúc chờ duyệt.
- (b) Chỉ agent được bind tool `template_change` trong Template mới gửi được.

Thay đổi so với hướng ban đầu ("run chờ admin rồi resume"): yêu cầu vẫn là run nền tảng của §3, nên §4–§7 giữ nguyên.

- **Tool:** built-in `template_change`, tier W.
  - Agent khai trong `tools:`; binding không có connector/params.
  - Đối số (`TemplateChangeQuery`): `operation` ∈ `role.create | role.update | role.delete | agent.configure | agent.set_status`, `target`, `summary`, và chỉ phần thay đổi. Phần thay đổi gồm: trường mới (null = giữ nguyên), `add_permissions`/`remove_permissions` cho role, và `add_/remove_tools|skills|delegates` cho agent.
  - Connector không mở cho agent, vì bật connector cần manifest từ bước xem trước.
- **Ghép:** platform ghép phần thay đổi vào role/agent của Template hiện hành, tạo đúng `body` của §2 (kèm `expected_*` hiện hành), rồi gửi qua cùng đường với màn hình (`_create`). Payload có thêm `source = {via: agent, agent_id, run_id, conversation_id}`; danh sách trả `via_agent_id`, và tab admin ghi "qua agent X trong hội thoại".
- **Quyền:** requester ∩ agent ∩ scope của run, kiểm bằng `PlatformServices.authorize` trong context của run, có audit.
  - Agent có `template.propose` trên org **nhờ binding**. Grant này chỉ cấp cho agent và không lan sang người có `agent.execute`, khác với grant tool thường.
  - `template.propose` thuộc `DELEGABLE_ACTIONS` để vào scope của run.
  - Requester cũng phải qua gate đọc của mục sửa (§1).
  - Requester đã có quyền ghi thì tool trả lỗi "sửa trực tiếp" và không tạo yêu cầu.
- **Kết quả cho model:**
  - `ok` kèm `proposal_id`/tiêu đề/ghi chú "chờ admin duyệt".
  - Hoặc `error` với các mã:
    - `not_allowed`: thiếu quyền, hoặc requester tự sửa được.
    - `invalid_args`: đối tượng không có, thiếu field, hoặc body không hợp lệ.
    - `tool_error`: xung đột.
  - Agent báo lại cho requester và không bao giờ nói là đã sửa xong.
- **Idempotency:** `agent:<run_id>:<digest>`. Lượt chạy lại cùng nội dung trả cùng yêu cầu.
- **Template mẫu `_sample`:** `sample-orchestrator` bind `template_change`; `area-director` có thêm `agent.execute` trên agent đó để nhờ agent gửi. Hệ quả theo Spec 016 §4: area-director dùng được tool của agent đó và của các delegate.
- **Chưa làm:** thẻ trạng thái yêu cầu ngay trong hội thoại. Hiện có câu trả lời của agent và dòng hoạt động "template_change"; trạng thái xem ở tab admin.

## 9. Hạn chế đã biết

- Chưa có notification cho admin. Admin xem số yêu cầu chờ trong tab. Lý do: proposal hiện chỉ báo cho một `approver_ref` là principal, còn danh sách người giữ gate theo resource chưa có API.
- Mọi thay đổi Template sau lúc gửi đều làm yêu cầu thất bại `template_changed` lúc áp, kể cả khi thay đổi đó không đụng tới mục được sửa. Cách này nghiêm nhưng không bao giờ ghi đè.
- Bảng trước/sau trong tab duyệt chỉ có cho `agent.configure` (§11); các thao tác khác vẫn chỉ hiện nội dung yêu cầu dạng JSON. Diff version sau khi áp có ở tab Lịch sử Template.
- Tạo agent và connector chỉ gửi được qua API (xem Ngoài phạm vi).

## 10. Chấp nhận

- Integration agent (`tests/integration/test_template_change_agent.py`): requester nhờ agent → yêu cầu "qua agent" đã ghép thay đổi → admin duyệt → áp; requester thiếu `template.propose` hoặc có quyền ghi → tool lỗi, không có yêu cầu; grant của agent không lan sang requester.
- Integration (`tests/integration/test_template_changes.py`):
  - Manager không có `role.manage` gửi yêu cầu sửa role, nhận `pending`. Admin thấy yêu cầu với `can_decide`; manager không thấy `can_decide`.
  - Admin duyệt rồi worker áp: Template có version mới, role đã đổi, audit `template_change.applied`.
  - Từ chối kèm ghi chú: không có version mới, trạng thái `rejected`.
  - Người gửi không tự duyệt được. Người không có gate nhận 403. Admin gửi yêu cầu nhận 409 `template_change_direct_save`. Member không role nhận 403.
  - Template đổi sau lúc gửi: áp thất bại `template_changed`.
  - Cùng `Idempotency-Key` khi gửi trả cùng receipt. Chạy lại bước áp không tạo version thứ hai.
  - Cấu hình agent và bật/tắt agent áp qua yêu cầu.
- Spec §11 (tham số agent): integration `test_template_changes.py` có 3 test, gồm yêu cầu mức suy nghĩ + trần chạy → bảng trước/sau → duyệt, áp; `budget: null` bỏ trần riêng; trần vượt trần env thì áp thất bại `invalid_configuration`; không gửi `budget` thì giữ nguyên. Unit `test_agent_changes_lists_only_changed_fields_with_budget_flattened`. FE (Vitest): trình sửa agent gửi yêu cầu với thanh trượt + lý do (không còn form riêng), bảng trước/sau trong tab admin.
- Unit: registry action `template.propose`; validate `org:` nhận `template.propose`; payload/thao tác; trạng thái suy ra.
- Route-coverage: `POST /template-changes` và `GET /template-changes` có entry; member không role nhận 403.
- FE (Vitest): tab yêu cầu hiện danh sách, duyệt/từ chối gọi đúng API; tab Role & quyền gửi yêu cầu khi chỉ có `can_propose`.

## 11. Tham số agent bằng thanh trượt và form yêu cầu riêng (bổ sung 06/10/2026)

Quyết định đã xác nhận với người yêu cầu task (06/10/2026):
- Người gửi **không gắn với một role cụ thể**: bất kỳ ai có `template.propose` đều gửi được. Người có `agent.configure` vẫn lưu trực tiếp (quyết định 2); ai giữ quyền đó đổi ở §12.
- Admin thấy bảng trước/sau và người gửi ghi được lý do. Chỉ có **một** đường gửi yêu cầu sửa agent: trình sửa agent tại chỗ (chọn agent ở danh sách bên trái). Bản đầu có thêm form riêng với dropdown chọn agent nhưng đã bỏ cùng ngày vì trùng với trình sửa.
- Mức suy nghĩ bỏ lựa chọn "Tối thiểu" khỏi giao diện (thanh trượt Thấp, Vừa, Cao). Backend vẫn nhận `minimal` để cấu hình đã có không bị lỗi; giá trị `minimal` có sẵn hiển thị ở mức Thấp cho tới khi người dùng kéo thanh trượt.
- Danh sách "Yêu cầu của tôi" cho người gửi **chưa làm** (người gửi không có `admin.view` nên không thấy trạng thái ticket; xem §9).

**Tham số của agent**
- `budget` (mới trong `CreateConfigurationRevisionCommand`, `AgentConfigurationView`, `AgentConfigurationRevisionView`): trần riêng của agent cho **một lần chạy**, gồm `max_model_steps` (số lượt gọi model) và `max_tokens` (token vào + ra). Đây là `budget` đã có trong Template của [Spec 036](036-run-budgets.md); từ [Spec 170 §13](170-agent-computer-sessions-and-tools.md) giá trị của agent thay trần mặc định (nâng hoặc hạ) tới trần platform `CAI_AGENT_MAX_*_CEILING`; `budget_ceilings` trả trần platform (`max_*`, đầu thanh trượt) và trần mặc định của agent (`default_*`).
- Ngữ nghĩa khi lưu: không gửi `budget` = giữ trần hiện có; `null` hoặc object rỗng = bỏ trần riêng (dùng trần chung); giá trị = đặt trần. Trần vượt trần env bị validator Template từ chối (422 `invalid_configuration`; với yêu cầu thì thất bại lúc áp).
- `budget_ceilings` trong `GET /agents/{id}/configuration`: trần chung hiệu lực của một lần chạy (env ∩ thiết lập org) để giới hạn thanh trượt. Chỉ để hiển thị; server vẫn kiểm theo trần env.
- Không đổi model catalog hay snapshot run: `budget` đã nằm trong cấu hình agent được pin.

**Trình sửa agent khi người dùng không lưu trực tiếp được**
- Người dùng chỉ có `template.propose` (không có `agent.configure`) thấy dòng "Bạn không sửa trực tiếp được agent này", các trường vẫn sửa được (model dropdown, mức suy nghĩ và trần chạy bằng thanh trượt, instructions, tool, skill…), ô "Lý do", và nút "Gửi yêu cầu duyệt" thay cho "Lưu và áp dụng". Thanh dưới ghi "Chưa có thay đổi nào để gửi" / "Có thay đổi chưa gửi" thay vì "Đã lưu".
- Body gửi là `CreateConfigurationRevisionCommand` đầy đủ dựng từ cấu hình hiện hành kèm phần đã sửa; `expected_version` bảo vệ khỏi ghi đè.

**Bảng trước/sau**
- Lúc gửi `agent.configure`, server so `body` với cấu hình agent hiện hành và ghi `changes` vào payload (thuộc digest, bất biến theo revision): danh sách `{field, before, after}` chỉ gồm trường thực sự đổi, `budget` trải thành `budget.max_model_steps` / `budget.max_tokens`.
- `GET /template-changes` trả `changes` cho mỗi mục (trống với thao tác khác và yêu cầu gửi trước bản này). Tab "Yêu cầu sửa Template" hiện bảng Trường / Trước / Sau; `null` ở mức suy nghĩ hiển thị "Theo model", ở `budget.*` hiển thị "Trần chung". Nội dung JSON đầy đủ vẫn có trong mục "Nội dung thay đổi".

## 12. Chỉ admin lưu trực tiếp; người giám sát gửi yêu cầu và theo dõi trạng thái (bổ sung 06/10/2026)

Quyết định đã xác nhận với người yêu cầu task (06/10/2026):
- **Chỉ admin (role khai `agent.configure` trong `roles.yaml`) lưu trực tiếp cấu hình agent.** Mọi role khác, kể cả người giám sát agent, gửi yêu cầu cho admin duyệt. Đổi quyết định 2 ở phần "Quyết định đã xác nhận" và [Spec 014](014-agent-create-disable.md) Q8a.
- Người gửi biết yêu cầu đã chuyển cho ai, xem trạng thái trong màn Agent, và nhận thông báo chuông khi có kết quả. Admin nhận thông báo chuông khi có yêu cầu mới.

**Quyền (core, `backend/template/policy.py`)**
- Người giám sát agent chỉ còn tự có `agent.read` trên agent mình giám sát. Không còn tự có `agent.configure`; quyền lưu trực tiếp chỉ đến từ grant khai trong `roles.yaml`. `DERIVATION_VERSION` tăng từ 14 lên 15 (policy sinh lại từ Template khi nạp, không có dữ liệu cũ cần migrate).
- Hệ quả đi theo `agent.configure`: tắt/bật agent, gắn agent mới dưới agent cha (cần `agent.configure` trên cha) và trang Cài đặt model của org (cần `agent.configure` trên mọi agent) chỉ còn admin làm trực tiếp. Người giám sát tạo agent mới (`agent.create`) vẫn được, agent đó đứng độc lập; muốn gắn dưới cha thì gửi yêu cầu.
- Agent mới tạo (Spec 014): role quản trị (giữ `role.manage` trên org) được thêm `agent.read` + `agent.configure` trên agent đó, để luôn có người duyệt/lưu được cấu hình của nó.
- Template khai `template.propose` trên org cho các role được gửi yêu cầu. Template mẫu: `_sample` `ops-manager`; `_sample_b` `desk-manager`; `green_sm_fleet` `giam-doc-van-hanh`, `quan-ly-doi-xe`, `truong-xuong`. Role quản trị không khai `template.propose` (lưu trực tiếp).
- Người gửi vẫn cần đọc được thứ mình sửa (§1): người giám sát đọc agent của mình tự động; role khác cần `agent.read` trong `roles.yaml`.

**Người duyệt hiển thị được**
- `approvers`: danh sách `{principal_id, display_name}` người đang giữ quyền duyệt của thao tác (grant của gate trong policy hiện hành, principal `user` đang `active`). Không gồm principal hệ thống của Telegram gateway (ADR 012 D9, không phải người duyệt).
- `POST /template-changes` trả `approvers` trong receipt; `GET /template-changes` trả `approvers` cho mỗi mục. Chỉ để hiển thị; quyền duyệt thật vẫn kiểm bằng `authorize` lúc quyết định (§1).
- FE: sau khi gửi hiện "Đã chuyển cho <tên> (<id>) duyệt. Agent chỉ đổi sau khi được duyệt."

**Thông báo (chuông và SSE)**
- Lúc gửi, mỗi người trong `approvers` (trừ người gửi) nhận notification `template_change.requested` (`target_ref` = proposal, mở tab "Yêu cầu sửa Template" của `/admin/`).
- Khi worker đóng yêu cầu (áp thành công, bị từ chối/trả lại, áp thất bại), người gửi nhận notification `template_change.decided` với nội dung ngắn: đã duyệt và áp (kèm Template version), bị từ chối kèm ghi chú của admin, hoặc áp thất bại kèm lý do (mở màn Agent). Hết hạn đi đường cũ (§3).
- Mỗi cặp (proposal, loại thông báo, người nhận) chỉ tạo một notification (áp lại sau khi worker chết không nhân đôi).
- Thay phần "Chưa có notification cho admin" ở §9.

**Màn Agent**
- Mục "Yêu cầu của tôi" (hiện khi người dùng có `template.propose`): các yêu cầu do chính họ gửi, mới nhất trước, mỗi mục có trạng thái, "Đang chờ <admin> duyệt" / "Đã duyệt và áp dụng (Template vN)" / "Bị <admin> từ chối" kèm ghi chú / "áp thất bại: <lý do>", lý do đã gửi và bảng trước/sau. Tự đọc lại mỗi 10 giây khi còn yêu cầu đang mở.
- Thu gọn và ẩn (07/10/2026): khối "Yêu cầu của tôi" bấm tiêu đề để thu gọn/mở (nhớ trong localStorage; chưa chọn thì mở khi còn yêu cầu đang chờ, gọn khi đã xong hết). Yêu cầu đã áp/hết hạn hiện một dòng, đang chờ và bị từ chối/lỗi mở sẵn. Người gửi ẩn được yêu cầu đã xử lý bằng `PUT /template-changes/{proposal_id}/dismissal` (bỏ ẩn: `DELETE`, idempotent, cần `template.propose`; yêu cầu đang chờ/đang áp trả 409 `template_change_open`; yêu cầu của người khác 404). Cờ lưu ở bảng `template_change_dismissals` (migration 0056), chỉ ảnh hưởng hiển thị phía người gửi: `TemplateChangeView.dismissed`; proposal, decision, audit và tab admin không đổi.
- Trình sửa agent khi người dùng không lưu trực tiếp được hiện ô "Lý do" và nút "Gửi yêu cầu duyệt".

**Hạn chế**
- Danh sách người duyệt hiển thị dựa vào grant của policy, không phân biệt người đang có mặt hay không.
- Principal hệ thống chỉ được loại theo quy ước tên của Telegram gateway; principal hệ thống khác sau này cần cờ riêng trên principal.
- Thông báo cho admin chỉ gửi cho người giữ quyền duyệt tại lúc gửi; người được cấp quyền sau đó không nhận thông báo cũ (vẫn thấy yêu cầu trong tab).
