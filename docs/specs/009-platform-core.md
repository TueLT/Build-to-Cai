# SPEC 009 — Core platform: Template, member, assignment

- Trạng thái: **Approved** — 24/09/2026, Project Lead giao chốt S1–S8 theo đề xuất
- Implementation: phase A–F đã làm trên nhánh `feat/platform-core` (25/09/2026), **chờ review/merge**. Trạng thái từng acceptance ở mục "Trạng thái triển khai" cuối file; cách core chạy: [platform-core](../implementation/platform-core.md)
- Issue/PR: bổ sung
- Owner và nhóm phối hợp: Project Lead; BE (Template, member, assignment, migration), AI (runtime, Template mẫu, knowledge), TESTING (isolation, route coverage)
- Người/ngày phê duyệt: Project Lead, 24/09/2026 (trong trao đổi)
- Quyết định nền: [ADR 009](../decisions/009-platform-first-scope-reset.md), [ADR 010](../decisions/010-knowledge-retrieval-strategies.md), [Scope v1.0 §5 bước 4](../scope.md)

> **Sửa đổi 10/10/2026 ([Spec 062](062-plan-step-cards-parallel-tasks.md) D24):** ở protocol native, prompt chỉ có danh
> sách skill (id, tên, khi nào dùng); agent đọc thân skill bằng built-in `load_skill`. `/<skill_id>` vẫn nạp sẵn thân skill
> được yêu cầu. Protocol decision giữ cách đưa cả thân skill vào system instructions như mục "Skill trong Template".

> **Cách đọc.** "Đã chốt" là quyết định có trong ADR 009/010. "Đề xuất" là thiết kế của spec này, đã được duyệt cùng spec ngày 24/09/2026. Bản đồ decoupling (24/09) và baseline test đã hoàn tất; kết quả nằm trong §5, §9, §11 và mục Verification.

## Mục tiêu

Làm core backend độc lập với kịch bản. Sau spec này:

- một use case được mô tả hoàn toàn bằng một Template dữ liệu;
- con người và agent là member cùng loại, giao và nhận việc qua một cơ chế assignment;
- hai Template test `_sample` và `_sample_b` chạy end-to-end.

Đạt **cổng kết thúc giai đoạn platform** (ADR 009 §6).

## Ngoài phạm vi

- FE, trừ việc giữ build không vỡ; danh sách màn chờ mockup UI.
- Nội dung GSM Template v1, eval runner (team AI), integrations/connector library mới (thành viên team phụ trách), group conversation.
- Governance gaps (spec riêng, bước 5), dù bước 4 dùng cùng `authorize`.
- Hybrid search/rerank, sync incremental, kiểm ACL nguồn (ADR 010: để sau).
- Tạo Template không cần code, màn admin role, SSO.

## Phạm vi file/module

- Allowed: `backend/**` (trừ `.venv`), `templates/**` (mới), `configs/**`, `backend/migrations/**`, `contracts/**` (regenerate), `docs/specs/009-*`, `docs/implementation/**`.
- Không sửa `apps/web/**` ngoài những gì cần để giữ `npm run build` pass khi contract đổi.

## 1. Định dạng Template

**Đã chốt:**

- Chỉ là dữ liệu.
- ~~Một cấp, thuộc một org.~~ Thay bởi ADR 016 (16/10/2026): định nghĩa thuộc org gốc; org con ghim version và điền slot.
- Khai báo role, không chứa người thật.
- Viết thành file rồi seed; sau lần seed đầu, DB là nguồn sự thật; có lệnh export.
- Không chứa code, UI, migration hay secret.

**Đề xuất cấu trúc thư mục:**

```
templates/<template_id>/
  template.yaml        # template_id, org_id, name, description, format_version
  roles.yaml           # human role profiles + quyền theo role
  agents/<agent>.yaml  # agent members
  corpora.yaml         # corpus: nguồn, chiến lược, mô tả, cap, role được truy cập
  tools.yaml           # tool binding: tool_id → connector + tham số
  rules.yaml           # interaction rules + evidence rules
  triggers.yaml        # routine/trigger theo lịch
  effects.yaml         # loại effect: gửi task/notification tới role
  skills/<skill>.md    # skill: front matter + hướng dẫn quy trình (tuỳ chọn; bổ sung 25/09/2026)
  fixtures/            # dữ liệu tổng hợp (tuỳ chọn)
  eval/                # dataset cho team AI (tuỳ chọn; runner ngoài scope)
```

**Đề xuất định dạng:** YAML để viết (hỗ trợ comment và instructions nhiều dòng), validate bằng Pydantic model; JSON Schema export ra `contracts/template/`. **Cần duyệt dependency:** PyYAML hiện chỉ là dependency gián tiếp trong `uv.lock`; spec đề xuất thêm nó làm dependency trực tiếp. Phương án thay thế: dùng JSON, không thêm dependency, nhưng instructions phải escape `\n` như `configs/agents/*.json` hiện nay.

**Ví dụ phác thảo (không phải schema cuối):**

```yaml
# roles.yaml
roles:
  - role_id: ops-manager
    title: Trưởng vận hành
    responsibilities: Theo dõi chỉ số vận hành, yêu cầu điều tra, duyệt đề xuất
    reports_to: regional-director
    permissions:
      - {action: agent.execute, resource: agent:orchestrator}
      - {action: knowledge.retrieve, resource: corpus:procedures}
      - {action: task.create, resource: role:hr-lead}
      - {action: approval.decide, resource: self}

# agents/orchestrator.yaml
member_id: orchestrator
position: Điều phối điều tra
responsibilities: Phân rã yêu cầu, giao specialist, tổng hợp đề xuất
supervisor_role: ops-manager
reports_to: null
model_ref: model-coordinator
delegation: {role: coordinator, delegates: [metrics-specialist, knowledge-specialist]}
# Format 2 (Spec 015, 26/09/2026): thay dòng trên bằng `delegates: [metrics-specialist, knowledge-specialist]`;
# không còn vai coordinator/specialist.
tools: []
corpora: []
instructions: |
  ...

# corpora.yaml
corpora:
  - corpus_id: procedures
    source: {connector: google_drive, folder_ref: env:SAMPLE_DRIVE_FOLDER}
    strategy: full_context        # full_context | indexed
    description: Quy trình nội bộ; dùng cho câu hỏi "được phép/phải làm gì"
    max_tokens: 20000             # cap của full_context
    readers: [ops-manager, hr-lead]
```

**Quy tắc validate khi load** (vi phạm là lỗi, không tự sửa):

- ID duy nhất trong Template.
- Mọi tham chiếu (delegates, supervisor_role, reports_to, corpora, tools, role trong rules/effects) phải trỏ tới phần tử tồn tại.
- Tuyến báo cáo không có vòng.
- Con người không báo cáo cho agent.
- Mỗi agent có `supervisor_role` là role của con người.
- Specialist không delegate cho specialist (giữ quy tắc F12). *Đã bỏ theo [Spec 015](015-unified-agent-graph.md): mọi agent chạy một graph; giữ luật tham chiếu, không tự delegate, không vòng, độ sâu `CAI_DELEGATION_MAX_DEPTH`.*
- `full_context` vượt `max_tokens` hoặc vượt mức tối đa của platform là lỗi (ADR 010 §8).
- Không có trường nào chứa giá trị giống secret. Tham chiếu tới môi trường dùng dạng `env:NAME`; giá trị lấy lúc chạy.
- `connector` phải có trong connector library; tham số phải hợp lệ theo connector đó.

### Skill trong Template (bổ sung 25/09/2026)

Project Lead chốt 25/09/2026: skill là một phần của Template ([ADR 009 — bổ sung 25/09](../decisions/009-platform-first-scope-reset.md#bổ-sung-25092026--skill-thuộc-template)); skill synthesis (F18) vẫn legacy. Skill là hướng dẫn quy trình, không phải tool: không cấp quyền, không thêm tool/nguồn, không mang credential.

**Định dạng.** `skills/<skill_id>.md`: front matter YAML giữa hai dòng `---` rồi thân Markdown (= `instructions`).

```markdown
---
skill_id: stock-review          # phải trùng tên file
name: Rà soát tồn kho theo kho
description: Dùng khi được giao rà soát tồn kho của một kho   # khi nào dùng
required_tools: [read_metrics]  # tool built-in skill cần; có thể rỗng
---

1. Xác định kho và khoảng ngày...
```

Agent member bind skill bằng `skills: [skill_id]`. Skill nằm trong nội dung Template version (tính vào digest), export ra lại đúng file, seed lại cho cùng digest.

**Validate** (cùng dạng lỗi `<file>: <trường>: <message>`):

- `skill_id` duy nhất, trùng tên file; front matter chỉ nhận 4 key trên (thân không khai lại trong front matter); `name`, `description`, thân không rỗng.
- `skills` của agent: skill phải tồn tại, không chọn trùng, `required_tools` ⊆ `tools` của agent.
- Cap (Project Lead duyệt 25/09/2026; đổi bằng env như cap `full_context`): mỗi skill ≤ `CAI_TEMPLATE_SKILL_MAX_TOKENS` (mặc định 2000), tổng skill của một agent ≤ `CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS` (mặc định 6000). Token ước lượng ~3 ký tự/token trên văn bản đưa vào prompt (tên + mô tả + thân).
- Quét secret áp cho front matter và thân skill (cùng heuristic với trường YAML).
- Skill không agent nào bind vẫn hợp lệ (catalog). Loader chưa có kênh cảnh báo nên không báo.

**Runtime (v1).**

- Skill của agent đi vào system instructions của mỗi lượt model, bọc giữa `<<<skill <id>>>>` và `<<<hết skill <id>>>>`, kèm câu nêu rõ skill là hướng dẫn quy trình, không cấp quyền. Thứ tự theo `skills` của agent.
- Văn bản skill pin vào `RuntimeSnapshot.skills` lúc tạo request; child run kế thừa. Sửa Template giữa chừng không đổi run đang chạy.
- `/<skill_id>` ở đầu objective của run (run gốc: tin nhắn của requester; run con: objective do coordinator giao), theo sau là khoảng trắng hoặc hết chuỗi: nếu skill được bind cho agent thì skill đó lên đầu và prompt ghi đây là quy trình requester yêu cầu cho lượt này. `/<id>` lạ hoặc skill không bind cho agent là chữ bình thường, không lỗi. Objective giữ nguyên.
- Runtime áp lại trần tổng hiện hành (trần có thể bị hạ sau seed): skill vượt trần bị bỏ nguyên cái (skill được yêu cầu giữ trước), prompt nêu tên skill bị bỏ.

**Config editor.** Org Template chọn `skill_ids` trong catalog `skills/` của Template; lưu qua cùng validator, tạo Template version mới như sửa khác (`agent.configure`). `GET /agents/{id}/configuration` (cần `agent.read`) trả `skill_ids`, `skill_catalog` (id) và `skill_options` (id, tên, mô tả; không có thân skill).

**Seed và export (đề xuất):**

- `cai-template seed <dir> --org <org_id>`: validate rồi ghi thành version mới trong DB. Nếu DB đã có Template cho org, lệnh từ chối trừ khi có `--force-new-version`. Vì DB là nguồn sự thật, UI edit không bị ghi đè âm thầm.
- `cai-template export --org <org_id> <dir>`: ghi version hiện hành ra file.
- DB lưu mỗi version Template bất biến (bảng `template_versions`, xem §7).
- Config editor (Spec 007) sửa agent tạo version mới của Template, không sửa file.
- Run pin version Template như cách pin config snapshot hiện nay (migration 0007). Snapshot mở rộng từ agent config sang toàn Template.

## 2. Member

**Đã chốt:** một loại profile (vị trí, trách nhiệm, tuyến báo cáo, role). Agent có thêm instructions, model, tools và `supervisor`. Con người không báo cáo cho agent. Danh bạ hiển thị cho cả org. Agent thấy member như requester thấy.

**Đề xuất:**

- Giữ `principals` làm danh tính.
- Thêm bảng `member_profiles`: `org_id`, `principal_id`, `template_version`, `position`, `responsibilities`, `reports_to_principal_id`, `supervisor_principal_id` (chỉ agent), `availability` (`available | unavailable`).
- Người thật: seed file theo môi trường, gắn `principal_id` với `role_id` và tuyến báo cáo. Người demo ở `configs/environments/local/people.yaml` (trong git). Môi trường thật dùng file ngoài git, đường dẫn qua env.
- Người giám sát: con người đầu tiên được gắn vào `supervisor_role` của agent. Nếu role có nhiều người, cần chỉ định rõ trong people file; thiếu là lỗi khi seed.
- Visibility:
  - Trường danh bạ (tên, vị trí, team, role, tuyến báo cáo) đọc được bởi mọi member của org.
  - Instructions, model và tools của agent cần `agent.read`.
  - Context Builder chỉ đưa vào context profile của requester và của member liên quan tới flow (người duyệt, người nhận), trong giới hạn requester ∩ agent.
- API (cho FE sau): `GET /members`, `GET /members/{id}`, có phân trang, lọc theo kind và role.

## 3. Assignment

**Đã chốt:**

- Một cơ chế, hai chiều giữa con người và agent.
- Delegation, chờ input, phê duyệt và handoff là các loại assignment.
- Giao việc ra ngoài chuỗi của requester phải qua phê duyệt.
- Con người hoàn thành việc trong tab Tasks; kết quả đánh thức run đang chờ.

**Đề xuất mô hình.** Giữ bảng hiện có, thêm lớp khái niệm chung thay vì viết lại mọi thứ.

| Loại assignment | Người nhận | Hiện đang là | Đề xuất |
| --- | --- | --- | --- |
| `delegate` | Agent | `assignments` + child run | Giữ nguyên; thêm `assignee_kind = agent` |
| `human_task` | Con người | Chưa có | **Mới.** `assignments` với `assignee_kind = user`, tạo `tasks` cho người nhận; run cha chờ như chờ child |
| `input` | Requester | wait `input` + `run_replies` | Giữ cơ chế; coi là assignment tới requester trong model khái niệm |
| `approval` | Người duyệt | `proposals`/`decisions` | Giữ cơ chế; routing theo role (§4) |
| `effect` | Role | `effects` (HR handoff) | Tổng quát hóa: effect type từ `effects.yaml`, gửi task/notification tới role (§5) |

**Luồng `human_task` (đề xuất):**

1. Agent trả outcome `delegate` với target là member con người (cùng outcome như delegate cho agent; runtime nhìn `kind`).
2. Platform kiểm:
   - `task.create` trên người nhận, trong requester ∩ agent;
   - nếu người nhận nằm ngoài chuỗi của requester (không phải requester hoặc người mà requester quản lý), cần phê duyệt: tạo proposal trước, chỉ giao việc sau khi được duyệt.
3. Tạo `tasks` (assignee = người nhận, `source_run_id`) và notification; run cha vào `waiting_children`.
4. Người nhận mở task, gửi kết quả qua `POST /tasks/{id}/result` với `{outcome: done | cannot_do, summary, attachments/refs}`. Có idempotency key; chỉ assignee được gửi, và chỉ một lần mỗi revision.
5. Worker ghi kết quả vào assignment như kết quả child; khi mọi sibling xong thì resume run cha (`deliver_child_result` hiện có).
6. Hủy hoặc timeout (S4). Đề xuất: không tự timeout; requester có thể hủy assignment, run cha nhận `cannot_do`.

**Đề xuất:** `delegation_key` và dedupe giữ nguyên; kết quả của con người được coi là dữ liệu, không phải chỉ dẫn (giống output của tool).

## 4. Role, grant, routing

**Đã chốt:**

- Grant theo role từ Template.
- Người được gắn vào role lúc chạy.
- Người giám sát tự có quyền cấu hình agent; quyền này cũng cấp được cho role khác.
- Routing theo role: agent đề xuất, con người xác nhận trong phê duyệt. Loại member không khả dụng. Có 0 hoặc từ 2 ứng viên trở lên thì hỏi requester.
- Escalate chỉ khi con người yêu cầu.

**Đề xuất:**

- **Mở rộng policy.** Grant trong `PolicyDocument` được sinh ra từ Template, không viết tay:
  - `role` → mọi principal gắn với role đó;
  - resource `role:<id>` → mọi member giữ role;
  - resource `corpus:<id>` → corpus;
  - resource `self` → chính principal.
  - Evaluator giữ nguyên ngữ nghĩa: fail-closed, khớp chính xác sau khi đã mở rộng. Không có wildcard.
- **Grant của agent** được suy ra từ binding: agent được bind `corpora` hoặc `tools` thì có quyền đọc đúng các resource đó. Không cần viết tay như 56 dòng hiện nay (xem phân tích trong trao đổi 24/09).
- **O5 — "Owner luôn truy cập item của chính mình"** (conversation, request, notification, routine của mình): **đề xuất** thành platform rule, bỏ khoảng 16 grant self. Cần Project Lead duyệt.
- **Quyền cấu hình agent của người giám sát:** thêm như grant `agent.configure` sinh tự động khi seed/bind; có audit như grant thường.
- **Routing:** `resolve_candidates(role, org)` trả các member đang khả dụng giữ role đó. Proposal ghi `recipient_ref` là member được agent chọn, kèm danh sách ứng viên. Gate recipient hiện có kiểm lại lúc thực thi.

## 5. Effect tổng quát (thay HR handoff)

**Đã chốt:** effect tổng quát "gửi task/notification tới một role"; giữ ba gate (binding, caller, recipient); phê duyệt trước effect.

**Hiện trạng (theo bản đồ decoupling):** cơ chế đã gần như tổng quát. `PgHandoffPort` chạy trong một transaction: ghi effect → ba gate (hàm thuần trong `governance/approvals/handoff_gates.py`) → tạo task cho `recipient_ref` → notification `task.assigned` → receipt → event, idempotent theo `effect_key`. Phần gắn GSM:

- tên gọi: `create_hr_handoff`, `handoff_*`, `HandoffPayload`, route `/approvals/{id}/handoff`, event `handoff.status_changed`;
- người nhận là user ID model chép từ prompt (`user-nhan-luc` trong `configs/agents/coordinator.json`);
- `ProposalDraft.action` bị giới hạn `Literal["create_hr_handoff"]` (`harness/runtime/types.py:128,137`);
- văn bản kết quả hardcode (`graphs.py:179,186,301`, `harness_stores.py:92-95`).

**Đề xuất:**

- `effects.yaml` khai báo effect type:

  ```yaml
  effects:
    - effect_type: assign_task
      recipient_role: hr-lead
      requires_approval: true
      payload_schema: {...}   # JSON Schema cho nội dung task
  ```

- **Đổi tên trong code/API:**
  - `HandoffPort.create_hr_handoff` → `EffectPort.apply`;
  - `PgHandoffPort` → `PgEffectPort`; `PolicyHandoffGates` → `PolicyEffectGates`;
  - `evaluate_hr_handoff_gates` → `evaluate_effect_gates` (logic giữ nguyên);
  - `HandoffPayload`/`Request`/`Receipt` → `Effect*`;
  - `ResourceType.HANDOFF`/`handoff.read` → `effect`/`effect.read`;
  - route `/approvals/{id}/handoff` → `/approvals/{id}/effect`;
  - event `handoff.status_changed` → `effect.status_changed`;
  - khóa `result_payload["handoff_payload"]` → `effect_payload`.
- **Action của proposal:** `ProposalDraft.action` = `effect_type`, validate theo catalog effect của Template thay cho `Literal`.
- **Người nhận:**
  - model không còn chép user ID từ prompt;
  - platform giải role → ứng viên (§4); agent chọn trong danh sách đó; proposal ghi `recipient_ref` + danh sách ứng viên;
  - gate recipient kiểm người nhận có role đúng `recipient_role` và vẫn khả dụng;
  - `tasks.assignee_ref` giữ là một principal (người đã được chọn), không cần gán task cho role.
- **Văn bản kết quả** (`transferred`/`not_transferred`, thông báo tiếng Việt) lấy từ config, key trung tính `effect: applied | not_applied`.
- **DB (S6):**
  - giữ tên bảng/cột `effects.handoff_id` và giá trị status;
  - chỉ đổi hằng `HANDOFF_STATUSES` → `EFFECT_STATUSES` trong code;
  - thêm cột `effects.effect_type` (hiện action chỉ nằm ở `proposals`).
- **Giới hạn giữ lại:** `receipts` bắt buộc `task_id` + `notification_id`. Điều này phù hợp với effect "giao task/thông báo". Effect loại khác (ghi ra hệ thống ngoài) thuộc việc integrations, không nằm trong spec này.
- **Người duyệt:** vẫn là người khởi tạo run (`persistence/approvals.py:211`, theo policy decisions). Đây là chỗ duy nhất cần sửa nếu sau này duyệt theo role.

## 6. Cơ chế chung khác

| Cơ chế | Đề xuất |
| --- | --- |
| Dispatch song song | Worker dispatch mọi assignment `pending_dispatch` của cùng run cha trong một vòng, không tuần tự. `deliver_child_result` đã chờ đủ sibling. Cần giới hạn đồng thời, cấu hình qua env (T08). |
| Trigger theo lịch | `triggers.yaml` sinh routine: schedule, timezone, agent đích, nội dung task. Routine hiện đã tổng quát (`RoutineServices.tick/trigger`, `routine_occurrences`); headline chỉ là lớp giả model. Xóa `integrations/headlines.py` (`RoutineHeadlineModel`), `api/headline.py` và mount ở `api/main.py:12,32`, cùng wrapper ở `runner.py:37,181`. Nội dung cho trigger lấy qua tool binding bình thường. |
| Cổng "có điều tra không?" | Rule trong `rules.yaml`: trước khi orchestrator delegate, tạo wait `input` hỏi requester, dùng cơ chế wait/reply hiện có. Bật/tắt theo Template. |
| Port dữ liệu tổng quát | `MetricQuery/MetricsResult.region_ids` → `dimensions: dict[str, list[str]]` (`types.py:33-58`). Header cố định kiểu GSM của Sheets (`google_sheets.py:43`) → schema nguồn do Template khai báo. Tool catalog giữ 2 built-in `read_metrics`/`retrieve_evidence`; Template chỉ binding, chưa tự khai tool mới. |
| Nguồn qua registry | `runner.build_source_ports` (`runner.py:128-170`) và `read_fixture_source` (`task_services/evidence.py:100-133`) đọc cứng `metrics.json`/`knowledge.json`. Thay bằng source registry dựng từ binding của Template; adapter fixture thành adapter "file source" đọc thư mục dữ liệu của Template. |
| Loop budget (B4) | Giới hạn số vòng tool/act mỗi run; vượt thì run `failed` với lý do rõ. Giá trị qua env. Liên quan hardening nhưng thuộc runtime, làm cùng. |

## 7. Knowledge trong giai đoạn platform (ADR 010)

- Bảng `corpora`: `org_id`, `template_version`, `corpus_id`, nguồn, chiến lược, mô tả, cap, top_k, `min_similarity`.
- Thêm `org_id` và `corpus_id` cho `knowledge_chunks` và `knowledge_index_current`.
- **Router `retrieve_evidence`:**
  - phân theo `corpus_refs`;
  - `full_context`: nạp vào context đầu run, không qua tool;
  - `indexed`: pgvector như hiện nay;
  - tool definition chỉ liệt kê corpus được bind và được phép, kèm mô tả.
- **Ingest:**
  - `npm run google:ingest` nhận `--org`/`--corpus`, đọc cấu hình corpus từ DB;
  - chunk có tiền tố tiêu đề + đường dẫn heading;
  - locator duy nhất (sửa B6).
- **Evidence rules:**
  - `rules.yaml` khai báo loại claim bắt buộc có evidence;
  - evidence ID phải được trả về trong chính run đó;
  - claim bắt buộc thiếu evidence thì chặn trước phê duyệt, claim khác thì đánh dấu;
  - thay luật T10 hardcode: `missing_metrics` + `close_missing_metrics` (`graphs.py:165-193,269`) và limitation "Thiếu evidence từ KB" (`graphs.py:199-212`). Chúng trở thành rule khai báo, ví dụ `require: [{tool: read_metrics, status: ok}]`, `on_missing: block | add_limitation`, văn bản lấy từ config;
  - `unsupported_claim` + `harness/runtime/checks.py` (observation phải cite nguồn thật) là **bất biến của platform**, giữ trong core.
- **Registry corpus:** `DEFAULT_CORPUS_REF` (`google_drive.py:51,369`) và `_canonical_document_map` đọc `configs/fixtures/knowledge.json` (`:186-212`) được thay bằng manifest corpus trong Template.

## 8. Hai Template test

**Đã chốt:** `_sample` và `_sample_b` cố ý khác nhau; chỉ dùng cho dev/E2E, không trình diễn.

| | `_sample` | `_sample_b` |
| --- | --- | --- |
| Agent | orchestrator + 2 specialist | orchestrator + 1 specialist + 1 agent dẫn agent (lồng 2 cấp) |
| Người nhận effect | role `reviewer` | role `ops-lead` |
| Knowledge | 1 corpus `full_context` (fixture local) | 1 corpus `indexed` + 1 `full_context` |
| Tool số liệu | fixture metrics | không có |
| Trigger | routine hằng ngày | không có; có cổng "điều tra?" |
| Human task | không | có (agent giao việc cho người) |
| Evidence rule | số liệu bắt buộc từ tool | giả thuyết bắt buộc cite corpus |

Dữ liệu hoàn toàn tổng hợp, không dùng từ ngữ GSM. Kiểm tra isolation:

- grep core không còn ID hay từ khóa kịch bản;
- test chạy cùng bộ kiểm với cả hai Template (pytest parametrize theo template).

## 9. Migration

Thiết kế ban đầu gom 3 migration; khi triển khai tách theo phase thành 5 migration. Tất cả viết SQL tường minh, không import bảng từ `persistence.schema`; `alembic check` sạch; không sửa 0001–0010.

| Migration | Nội dung |
| --- | --- |
| `0011_template_versions` | `template_versions` (org, version, template_id, content JSONB đã validate, digest, `created_by`, `created_at`; UPDATE/DELETE bị trigger chặn như 0007/0008) và `template_current` (org → version hiện hành). |
| `0012_member_profiles` | `member_profiles` (org, template_version, principal, position, responsibilities, `reports_to_principal_id`, `supervisor_principal_id`, `availability`) và `role_memberships` (org, template_version, principal, role_id); khóa ngoại kèm `org_id` tới `principals` và `template_versions`. |
| `0013_effect_type` | `effects.effect_type` (backfill từ `proposals.action` của đúng proposal/revision; nullable vì `effects.proposal_id` nullable từ 0001) và `proposals.recipient_candidates` JSONB (ứng viên theo role, nằm ngoài `content_digest`). |
| `0014_knowledge_corpora` | `corpora` (org, template_version, corpus_id, source, strategy `full_context`/`indexed`, description, `max_tokens`, `top_k`, `min_similarity`); dựng lại `knowledge_chunks` và `knowledge_index_current` theo `(org_id, corpus_id)` thay cho `corpus_ref` toàn cục. Chunk cũ (tổng hợp) bị xóa, không backfill: ingest lại bằng `npm run google:ingest -- --org <org> --corpus <corpus>`. |
| `0015_human_task_assignment` | `assignments.assignee_kind` (`agent`/`user`, default `agent`), `child_run_id` bỏ NOT NULL, `assignments.task_id` (unique, FK cùng org tới `tasks`), status thêm `pending_approval`; `tasks.source_run_id` + index (không FK tới `runs` để tránh vòng khóa ngoại). |

- **Không đổi:** `effects.handoff_id` và giá trị status (S6); `vector(1536)` (pin của platform); `routines` (grammar lịch mở rộng sau); `notifications` (thêm kind `task.cancelled` chỉ là giá trị mới, không đổi schema).
- **Không dùng nữa nhưng giữ bảng:** `agent_config_bundles` (0008) — config editor giờ tạo Template version mới; xóa bảng cần migration riêng.
- **Dữ liệu demo cũ:** không backfill. DB local reset theo `docs/development.md`; run tạo trước khi pin Template version fail với `missing_run_configuration`.

**Policy với role (đã làm):** evaluator giữ nguyên. Lúc load policy, grant theo role được **mở rộng** thành grant theo từng principal từ `role_memberships`, nên `PrincipalType` và thuật toán khớp chính xác không đổi. `FilePolicyRepository` không còn nối vào API/worker: `TemplatePolicyRepository` đọc Template version hiện hành + memberships, `policy_version` = digest của Template version + memberships + quy tắc sinh (`DERIVATION_VERSION`). Org chưa có Template → `TemplateNotConfigured` (fail closed).

## 10. API thay đổi (để FE nối sau)

Trạng thái đã triển khai (contract trong `contracts/openapi.json` và `contracts/events/`, FE type sinh bằng `npm run gen:types --workspace @cai/web`):

- **Mới:**
  - `GET /members` (phân trang, lọc `kind`, `role`), `GET /members/{member_id}`: trường danh bạ cho mọi member của org, gồm `disabled` (agent bị tắt theo Spec 014; người luôn `false`; bổ sung 13/10/2026 để trang Thành viên báo trạng thái cả ở `production`); `agent` (instructions, model, tools, corpora, effects, delegation) chỉ khi viewer có `agent.read`.
  - `GET /templates/current`: tóm tắt Template version hiện hành (roles, agents, `investigate_gate`); corpus chỉ khi viewer được `knowledge.retrieve`/`source.read`, effect chỉ khi viewer chạy/đọc được agent bind effect đó hoặc giữ role nhận; `details` của agent chỉ khi có `agent.read`.
  - `POST /tasks/{task_id}/result` body `{outcome: done | cannot_do, summary, refs}`, header `Idempotency-Key`: chỉ assignee, một lần mỗi task; trả `TaskResultReceipt {task_id, status, outcome, version, processing_status: accepted}` (202). Worker mới resume run cha.
  - `POST /tasks/{task_id}/cancel` body `{reason?}`: chỉ requester (S4); task `cancelled`, run cha nhận `cannot_do` (`reason = cancelled_by_requester`).
- **Đổi:**
  - Approval view: `action` là `effect_type` trong catalog của Template; thêm `candidates` (ứng viên người nhận theo role, rỗng với proposal duyệt giao việc cho người).
  - Task view: thêm `assignee_kind` (`agent`/`user`), `source_run_id`, `human_result {outcome, summary, refs, reason}` với `reason ∈ submitted | cancelled_by_requester | not_approved | parent_run_ended`.
  - Event `assignment.completed` (đã phát): payload `{assignment_id, parent_run_id, child_run_id, task_id, assignee_kind}`, audience là conversation của run cha; phát cho cả child run của agent và human task.
  - Notification kind mới `task.cancelled` (human task bị đóng vì run cha `failed`/`cancelled`); cùng quy tắc đọc như `task.assigned`.
  - Org chưa có Template hiện hành: mọi route cần policy trả **409** `ErrorBody{code: "template_not_configured"}`.
- **Đổi tên:** `GET /approvals/{id}/handoff` → `GET /approvals/{id}/effect`; `HandoffView`/`HandoffStatus` → `EffectView`/`EffectStatus`; event `handoff.status_changed` → `effect.status_changed`.
- **Bỏ:** `GET /demo/headline`; route `/approvals/{id}/handoff`.
- `GET /sources/{id}` giữ nguyên contract, đọc qua source registry dựng từ binding của Template version hiện hành; không còn viewer đọc file fixture cố định.

## 11. Chuyển test

Theo bản đồ decoupling: phần lớn test đã dùng ID tổng hợp `FIXTURE_*` và policy tạm. Phần gắn GSM chủ yếu là tên handoff và luật T10.

| Nhóm | File | Việc |
| --- | --- | --- |
| Trung tính | `test_governance_policy`, `test_policy_file_reload`, `test_google_retrieval_guards`, `test_cached_context_access`, `test_queue`, `test_run_config_pinning`, `test_agent_configuration`, `test_task_status_transitions`, `test_health`, `test_runtime_config`, `test_export_contracts` | Giữ nguyên |
| Đổi tên handoff → effect | `test_governance_handoff_gates`, `test_handoff_source_union`, `test_access_wait`, `test_harness_smoke`, `test_harness_on_postgres`, `test_access_wait_on_postgres`, `test_approvals_and_handoff`, `test_audit_sink`, `test_api_hero_flow`, `test_stream`, `test_task_list_pagination`, `test_basic_chat`, `test_investigation_task`, `test_api_conversations_and_replies`, `test_migrations` | Đổi tên, giữ logic kiểm |
| Contract | `test_api_v1_routes`, `test_api_schemas`, `test_wire_events`, `test_canonical`, `test_stream_contract` | Cập nhật route/enum/event |
| Trỏ sang `_sample` | `test_evidence_viewer`, `test_task_evidence`, phần model-port của `test_model_and_fixtures`, `test_agent_editor_rules`, `test_runtime_snapshot`, `test_followup_delegation` (đổi headline → "agent tiếp nhận"), `test_routine_schedule`, `test_routines` | Dữ liệu từ thư mục của Template mẫu |
| Luật T10 → evidence rule | `test_harness_topology.py:593-710` | Viết lại thành test của rule engine với cấu hình `_sample` |
| Chạy lại với cả hai Template | `test_routine_followup_runner` (hiện là E2E GSM qua `runner.build_worker`) | Parametrize `_sample`/`_sample_b`; đây là test chính cho acceptance 3 |
| Chỉ GSM → legacy/xóa | `test_demo_configuration`, `test_routine_alert_publication`, phần dữ liệu fixture của `test_model_and_fixtures` | Thay bằng test trigger → alert tổng quát và test validate Template |
| Mới | `test_template_loader` (validate, seed/export, round-trip), `test_core_isolation` (grep), `test_member_routing`, `test_human_task`, `test_effect_rules` | Theo acceptance |

Không giảm độ phủ các nhánh governance: deny, delegation widened, gate.

**Config và dữ liệu GSM chuyển ra khỏi `main` (bước 3, sau khi test đã trỏ sang `_sample`):**

- `configs/agents/*`, `configs/policies/org-cai-demo.json`, `configs/demo-users.json`, `configs/fixtures/*`;
- `evals/datasets/gsm-hero-flow-v1.json`, `evals/harness/reference_check.py`;
- `tools/demo/run_hero_flow.py`, `tools/google/manual-upload/*`, `docs/guides/demo-week1.md`.

Giữ: `configs/models.json` (config platform); `tools/setup/seed_demo.py` (thành loader seed Template); `tools/google/*.py` (cơ chế, trỏ sang manifest corpus).

Thực hiện ở Phase F (25/09/2026): danh sách trên đã xóa khỏi cây (còn ở `legacy/full-scope`). Khác đề xuất: `tools/setup/seed_demo.py` bị bỏ thay vì chuyển thành loader, vì `template.cli` đã là loader (`npm run template:seed`, thêm `npm run template:seed-samples`); `tools/google/upload_demo_data.py` bị xóa vì chỉ đẩy fixture GSM lên Google, còn `tools/google/ingest_demo_corpus.py` giữ và nhận `--org/--corpus`.

## Dependency và contract

- Phụ thuộc: ADR 009/010; contract nền Spec 003/004/005 (giữ queue, SSE/outbox, approval binding, execution scope).
- Thay đổi contract: §10. FE chưa cần nối ngay; build FE phải pass.
- Dependency mới cần duyệt: PyYAML trực tiếp (hoặc chọn JSON).

## Acceptance criteria

Cổng platform (ADR 009 §6), cụ thể hóa:

1. Grep `backend/` (ngoài test và legacy) không còn: `agent-headline`, `agent-coordinator`, `user-nhan-luc`, `agent-sharepoint-specialist`, `agent-kb-specialist`, `user-van-hanh`, `create_hr_handoff`, `HandoffPayload`, `RoutineHeadlineModel`, `fixture-corpus-nghiep-vu`, `fixture-headline-monitor`, `tai_xe`, `metrics.json`, `knowledge.json`, `headline.json`, `GSM`.
2. `cai-template seed` nạp được `_sample` và `_sample_b`. Template lỗi (tham chiếu sai, vòng báo cáo, con người báo cáo cho agent, vượt cap, `env:` thiếu) bị từ chối với thông báo chỉ rõ trường.
3. Với mỗi Template mẫu, một run end-to-end đi qua: trigger hoặc chat → orchestrator → specialist (song song) → proposal có ứng viên người nhận → con người duyệt → effect tới role → task và notification. Với `_sample_b` thêm: human task → người nhận gửi kết quả → run tiếp tục.
4. Các nhánh governance, kiểm bằng test:
   - người không có role bị deny;
   - agent không vượt requester ∩ agent;
   - delegation không mở rộng quyền;
   - giao việc ngoài chuỗi phải qua phê duyệt;
   - kết quả human task chỉ assignee gửi được;
   - người giám sát cấu hình được agent của mình, người khác thì không.
5. Export rồi seed lại cùng Template ra nội dung tương đương (digest bằng nhau).
6. `npm run test:api`, integration tests, `npm run build` pass; E2E cập nhật hoặc ghi rõ phần chờ mockup.

## Verification

Dự kiến (chưa chạy):

- `uv run --directory backend pytest` (unit, parametrize theo Template)
- `uv run --directory backend pytest tests/integration` (Postgres local cổng 5433, DB `cai_test`)
- script grep isolation (đặt trong `backend/tests/unit/test_core_isolation.py`)
- `npm run build`

**Baseline đã chạy** 24/09 trên `main` tại `0e33a68`:

- `npm run build` pass;
- web test 8 pass (2 file; PR #51 đã xóa 11 file test FE);
- unit backend 382 pass, 3 skip;
- integration (Postgres local, `cai_test`) pass toàn bộ, khoảng 122 test.

## Quyết định đã chốt trong spec này (24/09/2026)

| # | Nội dung | Chốt |
| --- | --- | --- |
| S1 | Định dạng file Template | YAML + thêm PyYAML trực tiếp |
| S2 | O5: owner luôn truy cập item của mình | Có, thành platform rule |
| S3 | Người giám sát khi role có nhiều người | Chỉ định rõ trong people file; thiếu là lỗi |
| S4 | Human task: hủy/timeout | Không tự timeout; requester hủy được, run nhận `cannot_do` |
| S5 | "Ngoài chuỗi của requester" | Không phải requester và không phải người trong tuyến báo cáo dưới requester |
| S6 | Tên cột `handoff_*` trong DB | Giữ trong DB, đổi ở code/API (API đổi route `/handoff` → `/effect`) |
| S7 | Vị trí people file demo | `configs/environments/local/people.yaml` |
| S8 | Role trong policy | Mở rộng role → grant theo principal lúc load; evaluator không đổi |

## Mặc định đã duyệt sau khi chốt spec

| Setting | Mặc định | Duyệt |
| --- | --- | --- |
| `CAI_DISPATCH_MAX_CONCURRENCY` | 4 (trần kỹ thuật 16) | Project Lead, 25/09/2026 |
| `CAI_RUN_MAX_MODEL_STEPS` | 16 | Project Lead, 25/09/2026 |
| `CAI_TEMPLATE_SKILL_MAX_TOKENS` / `CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS` | 2000 / 6000 | Project Lead, 25/09/2026 |
| `CAI_WORKER_LEASE_SECONDS` (B3) | 600 (heartbeat 1/3 lease) | Project Lead, 25/09/2026 |
| `CAI_WORKER_MAX_ATTEMPTS` (B5) | 3 (trần kỹ thuật 10) | Project Lead, 25/09/2026 |
| `CAI_WORKER_RETRY_BACKOFF_SECONDS` (Phase H) | `30,120,480` | Project Lead, 25/09/2026 |

## Trạng thái triển khai (25/09/2026, nhánh `feat/platform-core`)

Phase A–F đã commit trên `feat/platform-core`, chưa merge. Đánh giá acceptance và cổng platform (ADR 009 §6) kèm bằng chứng nằm trong báo cáo bàn giao Phase F; tóm tắt:

- Acceptance 1–5: đạt, kiểm bằng test (`test_core_isolation`, `test_template_loader`, `test_template_store`, `test_template_platform`, `test_effect_routing`, `test_human_task`, `test_routine_followup_runner`, `test_governance_policy`, `test_template_policy`).
- Acceptance 6: `npm run test:api`, integration, `npm run build`, `npm test` pass; **E2E Playwright chưa cập nhật** (FE còn persona GSM cũ, chờ mockup UI).
- Cổng platform: phần governance gaps/route-coverage thuộc bước 5 (hardening), chưa làm.
- Phase G (25/09/2026): skill trong Template theo mục "Skill trong Template" ở §1; kiểm bằng `test_template_loader`, `test_template_skills`, `test_template_platform`, `test_agent_configuration`.
- Phase H (25/09/2026, theo [ADR 009 bổ sung 25/09 — hai lớp duyệt](../decisions/009-platform-first-scope-reset.md#bổ-sung-25092026--hai-lớp-duyệt)): approval rule trong Template (corpus `requires_approval`, `rules.yaml` `approval_rules: [{kind: assign_to_role, role}]`), agent xin duyệt một bước (outcome `step_approval`, proposal `step.approval`), backoff giữa các lượt thử của worker (migration 0018). Chi tiết: [platform core §12](../implementation/platform-core.md#12-lớp-duyệt-approval-rule-của-template-agent-xin-duyệt-backoff-phase-h); kiểm bằng `test_step_approval`, `test_step_approval_flow`, `test_human_task`, `test_routine_followup_runner`, `test_worker_hardening`.

## Kết quả review

Chưa có.
