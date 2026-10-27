# Platform core — Template, member, assignment (Spec 009)

Tài liệu mô tả core **đang chạy** sau Spec 009 phase A–F (nhánh `feat/platform-core`, 25/09/2026, chờ merge) graph agent hợp nhất của [Spec 015](../specs/015-unified-agent-graph.md) (§16), tạo/tắt agent của [Spec 014](../specs/014-agent-create-disable.md) (§17), Google Drive/Sheets qua MCP + danh mục connector của [Spec 016](../specs/016-google-workspace-mcp-and-connector-directory.md) (§18), tranh luận có điều phối của [Spec 019](../specs/019-moderated-debate.md) (§20) và sandbox chạy code của [Spec 024](../specs/024-agent-code-sandbox.md) (§24); DB mock đội xe + connector fleet-db của [Spec 028](../specs/028-fleet-mock-db-connector-and-sandbox-template.md) (§27); nhiều worker, hàng chờ của [Spec 029](../specs/029-parallel-workers-and-queue-status.md)/[Spec 030](../specs/030-optimization-backlog.md) (§28); trao đổi giữa agent của [Spec 037](../specs/037-agent-threads.md) (§33). Quyết định nền: [ADR 009](../decisions/009-platform-first-scope-reset.md), [ADR 010](../decisions/010-knowledge-retrieval-strategies.md), [Spec 009](../specs/009-platform-core.md). Các file khác trong `docs/implementation/` mô tả giai đoạn GSM v0 và chỉ còn giá trị tham khảo.

Template GSM (`green_sm_fleet`), DB mock đội xe và connector `fleet-db` đã xóa ở [Spec 178](../specs/178-delete-gsm-template.md);
các mục dưới nhắc tới chúng (§27 và các ghi chú Template GSM) giữ làm lịch sử.

**Nguyên tắc:** một use case/org = một Template dữ liệu. Core không có ID, câu chữ hay luật riêng của kịch bản nào (kiểm bằng `backend/tests/unit/test_core_isolation.py`). Org chưa có Template hiện hành bị từ chối ở mọi đường: API trả 409 `template_not_configured`, worker kết thúc request/run với lý do rõ ràng; không có fallback sang cấu hình file.

## 1. Template

### Định dạng

```
templates/<template_id>/
  template.yaml        # format_version (3), template_id, name, description, slots (tùy chọn); không có org_id
  roles.yaml           # role con người + quyền theo role
  agents/<agent>.yaml  # agent member (tên file = member_id)
  corpora.yaml         # corpus: nguồn, chiến lược, mô tả, cap/top_k, readers
  tools.yaml           # binding tool built-in (metrics_query, knowledge_search…; tên theo Spec 063, §54) và tool connector
  rules.yaml           # investigate_gate, interaction rule, evidence rule, approval rule (assign_to_role)
  triggers.yaml        # routine theo lịch (tùy chọn)
  effects.yaml         # loại effect: gửi task/notification tới một role
  skills/<skill>.md    # skill: front matter + hướng dẫn quy trình (tùy chọn)
  fixtures/  eval/     # dữ liệu tổng hợp / dataset cho team AI (tùy chọn)
```

YAML, validate bằng Pydantic (`backend/template/model.py`) rồi kiểm chéo (`backend/template/validate.py`). Mỗi lỗi báo dạng `<file>: <đường dẫn trường>: <message>` và loader gom mọi lỗi, không tự sửa. Luật chính: ID duy nhất; mọi tham chiếu (delegate, supervisor_role, reports_to, corpus, tool, role trong rule/effect, target của trigger) phải tồn tại; tuyến báo cáo và delegation không có vòng; chuỗi delegate không sâu quá `CAI_DELEGATION_MAX_DEPTH` cạnh (mặc định 3, Spec 015); agent không tự delegate và không khai trùng delegate; con người không báo cáo cho agent; mỗi agent có `supervisor_role` là role của con người; skill của agent phải tồn tại và agent có đủ `required_tools`; `full_context`/`outline` không vượt `max_tokens` và trần platform `CAI_TEMPLATE_FULL_CONTEXT_MAX_TOKENS` (agent bind
corpus `outline` phải có `knowledge_read`, §43); connector phải có trong connector library (`backend/template/connectors.py`: `fixture_file`, `google_drive`, `google_sheets`) với tham số hợp lệ; không có giá trị giống secret — tham chiếu môi trường dùng `env:NAME`.

**Format 2 (Spec 015):** agent khai `delegates: [...]` trực tiếp; `tools`, `corpora`, `effects`, `skills`, `delegates` đều tùy chọn và kết hợp tự do (agent vừa gọi tool vừa giao việc vừa đề xuất effect được). Không còn `delegation: {role, delegates}`, luật "specialist không delegate", "tool connector chỉ ở specialist", "chỉ coordinator bind effect". `format_version: 1` bị loader từ chối bằng một lỗi rõ (`template.yaml: format_version: format_version 1 không còn được hỗ trợ…`); Template version format 1 còn trong DB (seed trước Spec 015) cũng không đọc được: reset DB rồi seed lại, không có đường chuyển tự động.

**Format 3 — định nghĩa (Spec 087 giai đoạn 1):** thư mục là *định nghĩa* Template: `template.yaml` không có `org_id`, khai
`slots` (`drive_folder` | `drive_file` | `text`, `required`, `description`); resource của chính org viết `org:self`; giá trị
riêng của nơi dùng viết `slot:NAME` ở `connector_scopes.<c>.read|write` của agent, `source.params.folder_id`/`file_ids` của
corpus, `params.allowed_folders` của tool (`backend/template/definition.py`, `SLOT_POSITIONS`). `load_definition_dir` dựng
thử định nghĩa cho org `cai-org-self` với giá trị slot giả để dùng lại model + validate, rồi kiểm chỗ dùng slot
(`definition_issues`); `load_template_dir(dir, org_id=…, slot_values=…)` và `TemplateDefinition.render` dựng bản dựng
(định dạng 2, có `org_id`) — đúng nội dung `template_versions` như trước, runtime không đổi. Thiếu slot bắt buộc →
`SlotError` `slot_missing`, giá trị sai → `slot_invalid`. Thư mục định dạng 2 bị từ chối kèm cách đổi.

`templates/` chỉ chứa Template khởi đầu `starter` (Spec 089). Các Template mẫu là fixture test của platform, nằm ở `backend/tests/fixtures/templates/` (người tổng hợp ở `backend/tests/fixtures/people/people.yaml`; đường dẫn chung cho test: `backend/tests/template_fixtures.py`). Hai mẫu chính cố ý khác nhau:

| | `_sample` (`org-sample`) | `_sample_b` (`org-sample-b`) |
| --- | --- | --- |
| Agent | orchestrator giao 2 agent có tool | orchestrator → agent dẫn nhóm → agent tra cứu (lồng 2 cấp) |
| Effect | `assign_task` → role `reviewer` | `request_follow_up` → role `ops-lead` |
| Knowledge | 1 corpus `full_context` | 1 `indexed` + 1 `full_context` |
| Số liệu | `metrics_query` từ `fixtures/stock-metrics.json` | không có |
| Trigger / cổng | routine hằng ngày 07:30 | cổng "có điều tra không?" |
| Human task | không | `triage-lead` giao kỹ thuật viên (`field-tech`) |
| Evidence rule | số liệu phải từ `metrics_query` status ok | giả thuyết phải cite corpus |
| Skill | `stock-review` → `stock-analyst` (cần `metrics_query`) | `ticket-triage` → `triage-lead` (không cần tool) |
| Approval rule (§12) | `assign_to_role` cho `reviewer` | corpus `service-handbook` `requires_approval: true` |

Template test thứ ba `_sample_debate` (`org-sample-debate`) chỉ dùng cho tranh luận có điều phối (§20); không nằm trong `template:seed-fixtures`, E2E seed riêng (`tools/e2e/prepare_db.py`). Template test `_sample_sandbox` (`org-sample-sandbox`) chỉ dùng cho sandbox chạy code (§24); không nằm trong `template:seed-fixtures` và E2E.

### Skill

Skill (F17, Project Lead chốt 25/09/2026 — [ADR 009, bổ sung 25/09](../decisions/009-platform-first-scope-reset.md#bổ-sung-25092026--skill-thuộc-template)) là hướng dẫn quy trình thuộc Template: không phải tool, không cấp quyền, không thêm tool/nguồn. Skill synthesis (F18) vẫn legacy.

- **File:** `skills/<skill_id>.md` = front matter YAML (`skill_id` trùng tên file, `name`, `description` = khi nào dùng, `required_tools`) + thân Markdown (`instructions`). Agent bind bằng `skills: [skill_id]`. Parse ở `backend/template/loader.py`, model `Skill` ở `backend/template/model.py`; skill nằm trong nội dung Template version (digest, export/seed lại).
- **Validate** (`backend/template/validate.py`): skill tồn tại, không trùng, `required_tools` ⊆ tool của agent, thân không rỗng, quét secret, cap mỗi skill `CAI_TEMPLATE_SKILL_MAX_TOKENS` và tổng theo agent `CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS` (§8). Skill không agent nào bind được phép, không cảnh báo.
- **Runtime** (`backend/harness/runtime/skills.py`, gọi từ `openai_model.py`): skill của agent vào system instructions mỗi lượt, bọc `<<<skill id>>>…<<<hết skill id>>>` kèm nhãn "hướng dẫn quy trình, không cấp quyền". Văn bản skill pin trong `RuntimeSnapshot.skills` nên run giữ skill của Template version đã pin. `/<skill_id>` ở đầu objective của run (run gốc: tin nhắn requester) mà skill được bind cho agent → skill đó lên đầu, prompt ghi là quy trình được yêu cầu; `/<id>` lạ hoặc không bind là chữ bình thường. Runtime áp lại trần tổng hiện hành, bỏ nguyên skill vượt trần và nêu tên trong prompt. Sửa đổi 10/10/2026 (Spec 062 D24): protocol native chỉ đưa danh sách skill (id, tên, khi nào dùng) vào prompt (`skill_list_block`); agent đọc thân bằng built-in `skill_load` (`SkillLoader`, chỉ skill bind cho agent trong snapshot đã pin; tự có khi agent bind skill); `/<skill_id>` nạp sẵn thân skill được yêu cầu + dòng hoạt động bước 0. Protocol decision giữ khối đầy đủ.
- **Config editor:** chọn `skill_ids` trong catalog Template, validate cùng luật, tạo Template version mới. `GET /agents/{id}/configuration` trả `skill_ids`, `skill_catalog`, `skill_options` (id, tên, mô tả; không có thân).

### Vòng đời: seed, version, export

- `npm run template:seed -- <dir> --org <org> [--people <file>] [--slots <file>] [--force-new-version | --skip-existing]` (`backend/template/cli.py`): validate định nghĩa, dựng cho `--org` với giá trị slot (file YAML `tên: giá trị`), gắn người vào role theo people file, ghi **version mới bất biến** (`template_versions`, trigger chặn UPDATE/DELETE) và đặt `template_current`. Org đã có Template thì từ chối trừ khi `--force-new-version`; `--skip-existing` bỏ qua (exit 0). `npm run template:seed-fixtures` seed hai Template fixture `_sample`, `_sample_b` với people file fixture và `--skip-existing`.
- Sau lần seed đầu, **DB là nguồn sự thật**. `npm run template:export -- --org <org> <dir>` ghi định nghĩa org đang ghim (định dạng 3) ra thư mục rỗng; export rồi seed lại cho cùng digest (acceptance 5).
- **Định nghĩa trong DB (Spec 087 §2, §5, migration 0071):** `orgs` (org gốc `parent_org_id` NULL; ghim định nghĩa
  `template_owner_org_id`/`template_id`/`template_version` + `slot_values`), `template_defs` (định nghĩa bất biến theo org sở
  hữu, trigger như `template_versions`), `template_def_blobs` (GC giữ blob). Mọi lần ghi version (`_insert_version`: seed,
  config editor, Role config, tạo agent, `template_update`, đổi người) gọi `record_definition`: seed dùng định nghĩa đọc
  từ thư mục; đường sửa chuyển bản dựng ngược về định nghĩa (`definition_from_rendered`: `org:<org>` → `org:self`, giá trị
  slot của org ở chỗ dùng slot → `slot:NAME`) và kiểm dựng lại khớp từng byte. Cùng digest định nghĩa mới nhất thì dùng lại
  version đó. Org con (giai đoạn 2) ghi định nghĩa → `TemplateManagedByParent`; slot tùy chọn org chưa điền chặn sửa (sẽ mất
  `slot:`). `TemplateStore.render_org` dựng lại từ định nghĩa đang ghim, không ghi gì khi cùng nội dung. Migration 0071 chuyển
  org có `template_current` thành org gốc ghim định nghĩa v1 chép từ version hiện hành (`env:` giữ nguyên, GSM không khai slot).
- Seed đồng bộ phần runtime: principal agent của version mới `active`, agent bị bỏ thì `disabled`; mỗi trigger thành một routine (`routine_tpl_...`, creator = người giám sát agent đích; Spec 165: tạo ở trạng thái tắt, đồng bộ không bao giờ bật lại), trigger bị bỏ thì routine tắt; mỗi corpus thành một row `corpora` của đúng version; `member_profiles` + `role_memberships` theo version.
- **Config editor** (`GET/POST /agents/{id}/configuration...`): đọc đầy đủ cần `agent.read`, lưu cần `agent.configure` (khai trong `roles.yaml` cho admin; người giám sát chỉ có `agent.read` và gửi yêu cầu duyệt, Spec 058 §12). Skill chọn trong catalog `skills/` của Template. Mỗi lần lưu tạo Template version mới qua validator, member/role giữ như version gốc, có idempotency, kiểm tranh chấp version và audit `agent.configuration.applied`. Bảng `agent_config_bundles` của editor cũ không còn được dùng.
- **Run pin version:** request mới chụp `RuntimeSnapshot` (agent, model binding, budget, `template: {org_id, version, digest}`, `graph_version`) vào `run_config_snapshots`; child run kế thừa snapshot của cha. Run giữ version đã pin tới khi kết thúc dù Template có version mới. Snapshot thiếu hoặc không pin Template → `missing_run_configuration`; pin phiên bản graph khác phiên bản hiện hành → `graph_version_retired` (§16); cả hai cần tạo request mới.

## 2. Member, people file, danh bạ

- `principals` là danh tính; `member_profiles` (vị trí, trách nhiệm, `reports_to`, người giám sát, `availability`) và `role_memberships` theo từng Template version.
- Một id có một dòng `principals` ở mỗi org nó thuộc (khóa `(principal_id, org_id)`, migration 0073, Spec 087 §7). Request chọn org bằng header `X-CAI-Org` (chỉ trong các org người dùng là thành viên active, không có thì org gốc); worker dựng requester ở org của run. People file khai người ở nhiều org bằng `memberships`.
- Space (org con, Spec 087 §6, §8, §9) dùng kết nối của org gốc: mọi lời gọi MCP (gateway tool, tài khoản org/cá nhân, probe, corpus Drive, lịch rảnh/bận) gửi org gốc; email Google chỉ ghi ở org gốc. Ticket tạo trong space lưu ở hàng đợi org gốc với `source_org_id` (migration 0074); trong space không ai xử lý ticket.
- Org gốc sở hữu được Template nó không dùng (Spec 087 §5, để mở space): thêm bằng `template:seed --definition-only`, sửa ở màn Template qua bộ chọn Template (`template_id` trên `/admin/template-config`); lưu chỉ ghi version định nghĩa (`template_defs`), không ghim, không dựng.
- Gói `cai-bundle` (ADR 030; Spec 160, 161): `template/bundle.py` đọc/ghi zip (không DB; từ chối path traversal, symlink, file
  mã hóa, tên trùng; trần số file, byte, tỉ lệ nén; manifest `cai-bundle.yaml` có sha256 từng file) và đổi skill giữa front matter
  cAI và chuẩn Agent Skills; `task_services/bundles.py` xuất (`template.exported`, `skill.exported`, `space.exported`) và nhập
  theo hai bước không trạng thái: `/import/preview` không ghi gì, lệnh áp gửi lại đúng file kèm `expected_bundle_digest` (lệch →
  `409 bundle_changed`) và version mong đợi. Template/space nhập bằng `append_definition` như `template:seed --definition-only`
  (Template org đang chạy → `409 template_in_use`; id agent trùng id người của org → lỗi `agent_id_taken`; tool `mcp` cần thêm
  `connector.manage`). Skill nhập bằng `TemplateConfigServices.save` (một version; `unlocked_skill_files` mở khóa file
  `scripts/`/`assets/` chỉ cho skill đang nhập, byte vào kho blob org trước). Idempotency của lệnh áp lưu theo thao tác
  `template.import` / `skill.import` nên gửi lại trả đúng biên nhận cũ. Route ở `api/bundles.py` kiểm `role.manage` trước khi đọc
  body; trần gói `CAI_BUNDLE_MAX_BYTES` (mặc định 25 MB).
- Thư viện Template (Spec 162): danh mục = mọi `templates/*/library.yaml` của deployment (`template/catalog.py`; không bảng
  DB; cache theo mtime; test thêm thư mục qua `CAI_TEMPLATE_CATALOG_DIRS` khi `CAI_ENV=test`). Thẻ và trang chi tiết đọc
  định nghĩa không discover (`load_definition_dir(check=False)`), thêm vào org thì discover đủ như seed rồi đi chung
  `plan_definition`/`apply_plan` với nhập gói; định nghĩa thêm từ danh mục ghi `template_defs.source =
  catalog:<mục>@<digest nguồn 16 ký tự>` (migration 0076; nhập gói ghi `bundle:<digest>`), nên thẻ biết org đã thêm và
  danh mục có bản mới chưa (digest nguồn không tính `library.yaml`). Route `api/library.py` (`/api/v1/admin/library`):
  `role.manage` ở org gốc (space → `403 library_root_only`), thêm có Idempotency-Key (`template.library_add`, danh mục đổi
  giữa xem trước và thêm → `409 catalog_changed`), audit `template.added_from_library`. Tự đăng ký chọn mục `signup: true`
  (`SignupView.templates`, `CreateSignupOrgCommand.template`; mục bị gỡ → `422 template_not_available`). FE `/library`,
  `/library/catalog/:entry`, `/library/templates/:id` (chunk riêng), mục "Thư viện" ở thanh bên của admin org gốc.
  Quy ước TP-4 (`catalog._convention_issues`): mục danh mục cần agent đang bật và agent đang bật nào cũng có `starters` hoặc
  skill, không thì mục bị bỏ như mục lỗi; trang chi tiết trả `team[].starters` ("Việc đầu tiên nên thử") và ghi mỗi việc tự
  chạy "Bắt đầu tắt" (routine của Template bắt đầu tắt, Spec 165).
- Người được gắn vào role bằng **people file** theo môi trường: local là `configs/environments/local/people-new-org.yaml` (admin của org trống org-new); Template fixture test dùng `backend/tests/fixtures/people/people.yaml` (người mẫu không kịch bản); môi trường thật dùng file ngoài git qua `--people` hoặc `CAI_PEOPLE_FILE`. Người giám sát agent là người duy nhất giữ `supervisor_role`; role có nhiều người thì phải chỉ định trong `supervisors` của people file, thiếu là lỗi (S3).
- `GET /members`, `GET /members/{id}`: trường danh bạ (tên, vị trí, trách nhiệm, role, tuyến báo cáo, người giám sát, khả dụng) cho mọi member của org; chi tiết agent (instructions, model, tools, corpora, effects, delegation) chỉ khi viewer có `agent.read`. `GET /templates/current`: role, agent, `investigate_gate`; corpus/effect/chi tiết agent lọc theo quyền.
- Context Builder (`backend/harness/runtime/member_context.py`) chỉ đưa vào context profile danh bạ của requester (cũng là người duyệt), delegate, ứng viên người nhận effect và người agent được giao việc (`task_candidate`), theo Template version run đã pin. Instructions/model/tools của agent khác không bao giờ vào context.

## 3. Policy sinh từ Template

`TemplatePolicyRepository` (`backend/template/repository.py`) đọc lại version hiện hành + member mỗi lần kiểm (quyền đổi có hiệu lực ngay, run không pin quyền) và sinh `PolicyDocument` bằng `build_template_policy` (`backend/template/policy.py`). Evaluator không đổi: khớp chính xác sau khi mở rộng, không wildcard, fail-closed; quyền của run là requester ∩ agent ∩ scope, delegation chỉ thu hẹp.

| Nguồn | Grant sinh ra |
| --- | --- |
| `roles.yaml` permission | Mở rộng thành grant cho từng principal giữ role. Resource `self` → chính principal; `role:<id>` → từng member giữ role; `agent:`/`corpus:`/`tool:` → ID. `tool:` chỉ nhận `source.read` (đọc kết quả tool được trích, ví dụ người nhận task); `tool.execute` theo role bị từ chối lúc validate (Spec 016). |
| Quyền dùng tool (Spec 016 §4, §18) | Member có `agent.execute` trên agent A (từ `roles.yaml`) được dùng mọi tool bind cho A và cho mọi delegate của A (bắc cầu): `metrics_query` → `source.read`; tool connector → `tool.execute` + `source.read` trên `<tool_id>` (grant `agent_tool:<A>`). Không còn grant tool theo role phía requester. Corpus giữ `readers` (ADR 010). |
| Owner rule (S2) | Mọi user member đọc/xử lý item của chính mình: conversation, request, notification, routine, approval mình duyệt, trạng thái effect của run mình khởi tạo, task giao cho mình hoặc do mình yêu cầu (`backend/governance/auth/owner.py`). |
| `readers` của corpus | Member giữ role reader có `knowledge.retrieve` + `source.read` trên corpus. |
| Binding của agent | Tool `metrics_query` → `source.read` trên `metrics_query`; tool connector (MCP, §14) → `tool.execute` + `source.read` trên `<tool_id>`; corpus được bind → `knowledge.retrieve` + `source.read`; agent có `delegates` kế thừa quyền đọc (và `tool.execute`, chỉ để scope con không bị chặn: gate `tool.execute` kiểm binding của chính agent trước quyền) của mọi delegate (bắc cầu). |
| Effect agent bind | `task.create` + `notification.create` tới từng member giữ `recipient_role`. |
| Interaction rule `agent:X → role:R` | X có `task.create` (+ `notification.create`) tới member giữ R; agent có `delegates` kế thừa quyền này của delegate, nhưng **admission human task vẫn đòi interaction rule của chính agent giao việc** (`backend/template/interactions.py`). |
| Người giám sát | `agent.read` trên agent mình giám sát (không tự có `agent.configure`, Spec 058 §12). |
| `roles.yaml` `agent.create` trên `org:<org_id>` | Tạo agent mới trong org (Spec 014, §17); chỉ org của chính Template. Tiền tố `org:` chỉ nhận `admin.view`, `agent.create`, `connector.manage` và `role.manage`, và các action này chỉ nhận `org:<org_id>`. |
| `roles.yaml` `connector.manage` trên `org:<org_id>` | Bật/tắt connector trong danh mục của deployment (Spec 016, §18); Template mẫu cấp cho `org-admin`. Không cấp quyền dùng tool hay đọc kết quả tool. |
| `roles.yaml` `admin.view` trên `org:<org_id>` | Xem dashboard quản trị chỉ đọc của org (Spec 013, §15); chỉ org của chính Template, không cấp quyền đọc nội dung. `DERIVATION_VERSION` 6; 7 khi kế thừa theo `delegates` thay cho vai coordinator (Spec 015); 8 khi quyền dùng tool sinh từ `agent.execute` và thêm `connector.manage` (Spec 016). |
| `roles.yaml` `role.manage` trên `org:<org_id>` | Quản trị role + permission của org qua tab Role config (Spec 056, §16): tạo/sửa/xóa role, mỗi lần lưu ghi Template version mới. Chỉ ở `local`/`test`/`demo`; `DERIVATION_VERSION` 12. |

`policy_version` = digest(Template digest + member + `DERIVATION_VERSION` + registry). Chỉ con người phê duyệt; người duyệt là người khởi tạo run (policy decisions). Approval rule `assign_to_role` của Template sinh approval rule `task.create` theo member (`DERIVATION_VERSION` 4, §12); cách evaluator/`authorize` xử lý approval rule xem §10.

## 4. Effect catalog và routing theo role

- `effects.yaml` khai `effect_type`, `recipient_role`, `requires_approval` (hiện chỉ hỗ trợ `true`) và `payload_schema` (tập con JSON Schema, `backend/domain/payload_schema.py`). Agent chỉ đề xuất effect nằm trong `effects` của chính nó.
- Agent nào khai `effects` (ở mọi cấp của cây, Spec 015) trả proposal `{action: effect_type, recipient_ref, payload}`. Server kiểm (`backend/harness/runtime/effects.py`): effect có trong catalog của Template version đã pin, agent được bind, payload đúng schema. Ứng viên = member **hiện hành** khả dụng, principal active, giữ `recipient_role` (`resolve_candidates`). 0 ứng viên, hoặc từ 2 ứng viên mà requester chưa xác nhận người được chọn (kể cả khi model chọn người ngoài danh sách) → hỏi requester bằng wait `input`, không đoán; chỉ có một ứng viên mà model chọn người khác → trả model sửa (1 lần). Proposal ghi `recipient_ref` + `candidates`.
- Sau khi con người duyệt, `PgEffectPort` áp dụng trong một transaction, idempotent theo `effect_key`: 3 gate (binding của approval, caller, recipient) → task cho người nhận + notification `task.assigned` + receipt + event `effect.status_changed`. Gate recipient còn kiểm người nhận vẫn giữ role và vẫn khả dụng lúc thực thi; run không pin Template thì gate từ chối. Người nhận hoặc caller thiếu quyền đọc nguồn được trích → `waiting_access`, không tạo task một phần.
- Kết quả run chỉ mang key trung tính (`effect: applied | not_applied`, `reason`); câu chữ lấy từ catalog thông báo platform (`backend/harness/runtime/messages.py`).
- Review UX 04/10 (#12): run đã có thẻ cho effect trong hội thoại (tin chờ duyệt `msg:<run>:proposal:…` hiện quyết định, hoặc mục "Đã tự duyệt" `msg:<run>:auto_approval:…`) thì không đăng thêm câu `effect.applied` ("Đã chuyển việc…"); câu này chỉ còn khi run không có thẻ nào (`harness_stores._has_effect_card`). Thông báo routine vẫn gửi.
- Chờ quyền (review UX 04/10 #4, U-03): câu chờ quyền nêu nguồn thiếu bằng tên đọc được (corpus/tool theo mệnh đề đầu của `description`, agent theo `display_name`; không in ID) và role cấp được (role có `connector.manage` trong Template version đã pin; không có thì "quản trị viên của tổ chức") — `harness/runtime/access_needs.py`, catalog `access.*`. Ref lấy từ `Denied.resource` (`PlatformServices.authorize` gán `<loại>:<id>`), corpus của `knowledge_search` bị từ chối, tool connector bị từ chối, agent khi giao việc bị từ chối, hoặc `HumanRequestOutcome.access_refs` (kiểm context của platform). Không đổi được ref nào thành tên (`metrics_query`, tệp, effect `waiting_access`, protocol decision) → câu chung như cũ. Spec 094: protocol native không còn `request_access`; agent thiếu tool/nguồn gọi `report_missing_tool` (`missing`, `summary`) → outcome `final` có limitation "Agent chưa có: …" và `report.missing_capability` (giữ ở `messages.report`, `MessageReportView`), run `succeeded`, không chờ; web hiện nút "Đề xuất cho admin" dưới câu trả lời (ticket `new_capability` điền sẵn, chỉ khi người xem gửi được ticket). Cùng request đã có tin chờ quyền cùng chữ (run con giao lại, chờ lại sau khi trả lời mà quyền chưa đổi) → không đăng tin/thông báo `access.requested` thứ hai (`_repeated_access_wait`); run vẫn chờ.

## 5. Nguồn dữ liệu, corpus và evidence

- **Source registry** (`backend/integrations/source_registry.py`) dựng từ binding của Template version run đã pin: `metrics_query` → file source (`fixtures/*.json` của Template) hoặc Google Sheets; corpus → router theo chiến lược, nguồn `fixture_file` hoặc Google Drive. `GET /sources/{id}` chỉ tra ID có trong binding (không nhận đường dẫn), hash lệch nội dung hiện tại → 409. Thiếu biến `env:` hoặc credential → kết quả `status: error` có cấu trúc, không fallback.
- Số liệu: `MetricQuery.dimensions` là dict chiều → giá trị do nguồn khai (không có chiều cố định); giá trị tính xác định từ dòng nguồn.
- **Corpus** (ADR 010): `full_context` nạp nguyên văn vào context đầu run (không qua tool, cite như kết quả trong run; vượt cap là lỗi); `indexed` truy xuất qua `knowledge_search` — hybrid vector + từ khóa, RRF, rerank LLM (§37), giữ `top_k` của corpus; `min_similarity` lọc danh sách vector; `outline` (Spec 053, §43) nạp mục lục section đầu run, model đọc nguyên văn section bằng `knowledge_search(section_refs)`. Model chỉ thấy corpus được bind **và** được phép trong run (kèm mô tả); router kiểm lại quyền mỗi lần truy xuất.
- **Ingest** corpus `indexed`: `npm run google:ingest -- --org <org> --corpus <corpus>` đọc cấu hình từ DB, chunk theo heading (tiền tố tiêu đề + đường dẫn heading, locator duy nhất; tên heading bỏ markup `**`/`__`/escape của bản export Google Docs), embed bằng model pin trong `configs/models.json`, ghi generation mới cho `(org, corpus)` trong một transaction; lỗi thì giữ generation cũ.
- **Evidence rule** (`rules.yaml` → `backend/harness/runtime/evidence_rules.py`): khai loại claim (`metric`, `observation`, `hypothesis`) phải cite source do tool nào trả về với status nào **trong chính run**; `on_missing: block` chặn trước phê duyệt (trả model sửa 1 lần, còn vi phạm thì đóng run, không tạo proposal), `add_limitation` thêm câu cảnh báo vào payload/report. Report cuối/routine alert: sau một lần sửa, `block` hạ thành limitation. Bất biến platform (mọi observation phải cite nguồn trả về thật, `backend/harness/runtime/checks.py`) áp cho mọi run. Core không còn luật evidence theo kịch bản.

## 6. Assignment: delegation, human task, dispatch, cổng, budget

- **Một cơ chế assignment** cho agent và người (`assignments.assignee_kind`). Agent bất kỳ trả outcome `delegate` (§16); runtime nhìn `kind` của principal đích.
- **Human task** (`backend/task_services/human_tasks.py`): chỉ khi agent giao việc có interaction rule tới role người nhận đang giữ, người nhận khả dụng, và `task.create` được phép trong requester ∩ agent. Người nhận ngoài chuỗi của requester (không phải requester và không nằm dưới requester theo `reports_to`, S5) hoặc rule khai `requires_approval` → assignment `pending_approval`, proposal duyệt giao việc trước, chưa tạo task; từ chối → run nhận `cannot_do` (`not_approved`). Được giao → task (`source_run_id` = run cha) + notification `task.assigned`; run cha chờ như chờ child.
- Người nhận gửi `POST /tasks/{id}/result` `{outcome: done | cannot_do, summary, refs}` (chỉ assignee, một lần, có Idempotency-Key); requester hủy bằng `POST /tasks/{id}/cancel` (S4, không tự timeout). API chỉ ghi kết quả; worker (`resume_human_results`) ghi vào assignment như kết quả child và resume run cha khi mọi sibling xong. Kết quả của người là dữ liệu, không phải chỉ dẫn.
- **Run cha dừng** (`failed`/`cancelled`): human task còn mở của nó bị hủy trong cùng transaction đổi status run (`close_for_ended_parent`): task `cancelled` với `cannot_do` (`reason = parent_run_ended`), notification `task.cancelled` cho người nhận, assignment ghi kết quả để worker không resume run đã dừng. Chỉ áp cho human task mà chính run đó giao (không lan xuống run con).
- Event `assignment.completed` phát khi assignment có kết quả (agent hoặc người).
- **Dispatch song song:** worker dispatch mọi assignment `pending_dispatch` của cùng run cha trong một vòng, tối đa `CAI_DISPATCH_MAX_CONCURRENCY` (mặc định 4, trần 16).
- **Cổng "có điều tra không?"** (`rules.yaml: investigate_gate: true`): trước lần delegate đầu tiên của run gốc, hỏi requester bằng wait `input`; chỉ câu mở đầu bằng từ đồng ý rõ ràng mới tiếp tục, còn lại kết thúc run không giao việc.
- **Loop budget (B4):** tối đa `CAI_RUN_MAX_MODEL_STEPS` lượt model/tool mỗi run (mặc định 16); lượt cuối là lượt không tool, run kết thúc `succeeded` với kết quả một phần (Spec 036, §30; trước đó: `failed` với `loop_budget_exceeded`). Recursion limit của LangGraph đặt theo budget. Budget cả cây `CAI_RUN_TREE_MAX_MODEL_STEPS` xem §16, token/thời gian xem §30.
- **Output model sai contract (`model_output_invalid`):** harness gửi lỗi validate (vị trí field + lý do, không kèm nội dung model) cho model sửa **một lần** ở cùng phase qua `feedback`; lượt sửa tính vào loop budget và budget cây, hết budget thì không sửa. Vẫn sai thì run `failed`, `failure.message` bắt đầu bằng `N lỗi validate outcome: <nhánh>.<field>: <lý do>` (không còn tiêu đề tagged-union của Pydantic). Worker log đủ lỗi ở mức WARNING (logger `cai.model`, `cai.worker`). Envelope structured output (`openai_model._Decision`) mô tả field nào bắt buộc với `outcome_kind` nào; `tool_request` bỏ query của tool không được chọn (model thường điền object rỗng cho đủ schema strict) thay vì làm hỏng lượt.
- Trigger: routine sinh từ `triggers.yaml` chạy bằng quyền hiện hành của creator; nội dung lấy qua tool binding bình thường.

## 7. Chạy local

```shell
npm run db:up
npm run db:migrate              # head 0022
npm run template:seed-fixtures  # Template fixture test: org-sample + org-sample-b
npm run template:seed -- backend/tests/fixtures/templates/_sample_debate --org org-sample-debate --people backend/tests/fixtures/people/people.yaml   # tùy chọn: tranh luận (§20)
npm run mcp:google -- --fake    # tùy chọn: MCP server Google dữ liệu tổng hợp (§18), cổng 8766
npm run google:ingest -- --org org-sample-b --corpus service-handbook   # corpus indexed của _sample_b
npm run dev:api                 # terminal 1
npm run dev:worker              # terminal 2
npm run dev:web                 # terminal 3 (màn đăng nhập chỉ có người GSM; người fixture: VITE_CAI_TEST_PERSONAS=1)
```

Gọi API bằng `X-Dev-User` (ví dụ `user-sample-manager` → `sample-orchestrator`, `user-b-desk-head` → `desk-orchestrator`); ví dụ đầy đủ trong [development.md](../development.md). DB local có dữ liệu trước Spec 009 thì reset, không backfill.

## 8. Thiết lập môi trường

| Biến | Mặc định | Dùng cho |
| --- | --- | --- |
| `CAI_DATABASE_URL` | (bắt buộc) | API, worker, CLI Template, ingest |
| `CAI_ENV` | (bắt buộc: `local`/`test`/`demo`/`production`) | API và worker từ chối khởi động khi thiếu/sai; production đặt tường minh trong compose. `demo`: deployment dùng thử có demo login + config editor, **bắt buộc nằm sau access gate** (Cloudflare Access / basic auth) |
| `CAI_DEV_IDENTITY` | — | Nhận diện tạm `X-Dev-User` (demo login), chỉ khi `CAI_ENV` là `local`/`test`/`demo`; `production` từ chối khởi động |
| `OPENAI_API_KEY` | (bắt buộc cho worker/ingest) | Model và embedding; không cần khi `CAI_MODEL_PROVIDER=scripted` |
| `ANTHROPIC_API_KEY` | trống = tắt Anthropic | Bật provider Anthropic trên worker (Spec 120): model `anthropic` chạy được và là dự phòng của model OpenAI theo `fallbacks` trong `configs/models.json`; trống thì chuỗi dự phòng bỏ qua model Claude. Endpoint tương thích OpenAI lấy khóa từ biến `api_key_env` của endpoint. Đặt cả cho API: ô chọn model dựa vào đó để biết nền tảng có khóa Anthropic (Spec 121 §5) |
| `CAI_KMS_KEY_ID` | trống | Khóa KMS mã hóa phong bì secret của org (Spec 121 §2: khóa API riêng, bước 5: hồ sơ trình duyệt); Terraform đặt cho API và worker. Trống thì dùng khóa local |
| `CAI_LOCAL_ENVELOPE_KEY` | trống | Khóa chủ local (base64 của 32 byte, cùng giá trị cho API và worker) khi không có KMS; `production` từ chối. `CAI_ENV=local` không đặt thì tự tạo file `CAI_LOCAL_ENVELOPE_KEY_FILE` (mặc định `.local/envelope.key`, quyền 0600); môi trường khác thiếu cả KMS lẫn khóa này thì không lưu được khóa API riêng của org (503 `provider_keys_unavailable`) |
| `CAI_LOCAL_ENVELOPE_KEY_PREVIOUS` | trống | Khóa chủ local cũ (base64, cách nhau dấu phẩy) khi xoay khóa: chỉ để mở bản mã cũ |
| `CAI_PROVIDER_KEY_CACHE_SECONDS` | 60 (0..3600) | Worker cache khóa API riêng của org chừng đó giây: thay/gỡ khóa có hiệu lực sau tối đa chừng đó (Spec 121 §5) |
| `CAI_FREE_TIER_MONTHLY_CAP_USD` | 10 | Hạn mức chi tiêu tháng (UTC) mặc định của mỗi org gốc, USD, chỉ tính chi phí model trên khóa của platform (Spec 122 §4). Đặt cho API và worker. Trống = 10; owner đổi hoặc bỏ giới hạn theo từng org bằng `npm run usage:cap` (bảng `org_usage_caps`) |
| `CAI_MODEL_PROVIDER` | `openai` | `scripted` = model giả lập tất định cho E2E (Spec 011 §5), **chỉ khi `CAI_ENV=test`**; môi trường khác thì worker từ chối khởi động. Không có embedding: corpus `indexed` báo lỗi |
| `CAI_MODEL_SCRIPT` | — | Bắt buộc khi `scripted`: file JSON hoặc thư mục các file JSON kịch bản (E2E dùng `tests/e2e/model-scripts`); thiếu/sai thì worker từ chối khởi động |
| `CAI_PEOPLE_FILE` | — | People file khi `template:seed` không có `--people` |
| `CAI_TEMPLATE_FULL_CONTEXT_MAX_TOKENS` | 50000 | Trần token của corpus `full_context` và `outline` (Spec 053) |
| `CAI_TEMPLATE_SKILL_MAX_TOKENS` | 2000 (duyệt 25/09/2026) | Trần token (ước lượng) của một skill |
| `CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS` | 6000 (duyệt 25/09/2026) | Trần tổng skill của một agent; runtime áp lại khi dựng prompt |
| `CAI_TEMPLATE_SHARED_INSTRUCTIONS_MAX_TOKENS` | 2000 (đề xuất, Spec 048) | Trần token (ước lượng) của quy ước chung `AGENTS.md`; kiểm lúc load/seed/sửa Template |
| `CAI_CONFIG_DIR` | `configs/` của repo | Chỉ để tìm `models.json` |
| `CAI_DISPATCH_MAX_CONCURRENCY` | 4 (duyệt 25/09/2026; trần 16) | Dispatch song song mỗi run cha |
| `CAI_RUN_MAX_MODEL_STEPS` | 16 (duyệt 25/09/2026) | Loop budget mỗi run |
| `CAI_RUN_TREE_MAX_MODEL_STEPS` | 48 (Spec 015, Q15.13) | Budget lượt model của cả cây run (run gốc + mọi run được giao việc); không nhỏ hơn `CAI_RUN_MAX_MODEL_STEPS`, sai thì worker không khởi động |
| `CAI_DEBATE_MAX_ROUNDS` | 5 (Spec 019, D3) | Trần số vòng tranh luận: `interaction.max_rounds` của Template phải trong 1..giá trị này (validate khi seed/config editor); lúc chạy số vòng không vượt trần hiện hành; sai thì worker không khởi động |
| `CAI_DELEGATION_MAX_DEPTH` | 3 (Spec 015, Q15.4) | Độ sâu tối đa của chuỗi delegate (số cạnh) khi validate Template (seed, config editor); giá trị không phải số nguyên dương → lỗi cấu hình |
| `CAI_WORKER_LEASE_SECONDS` | 600 (duyệt 25/09/2026; phải lớn hơn nhịp poll) | Lease của một lượt xử lý request (B3); heartbeat gia hạn mỗi 1/3 lease |
| `CAI_WORKER_MAX_ATTEMPTS` | 3 (duyệt 25/09/2026; trần 10) | Số lượt xử lý liên tiếp tối đa trước dead letter (B5) |
| `CAI_WORKER_RETRY_BACKOFF_SECONDS` | `30,120,480` (duyệt 25/09/2026) | Backoff trước lượt thử kế tiếp của request (§12); giá trị dương, không giảm, mỗi giá trị ≤ 3600, tối đa 10 phần tử |
| `CAI_WORKER_POLL_SECONDS`, `CAI_MODEL_TIMEOUT_SECONDS`, `CAI_MODEL_MAX_OUTPUT_TOKENS`, `CAI_OUTBOX_DISPATCH_BATCH` | 1 / 120 / 25000 / 100 (mặc định trong `backend/env_registry.py`, Spec 177); trần output 25000 và timeout là thời gian im lặng của stream từ Spec 125 | Worker và API; env chỉ ghi đè để test hoặc xử lý sự cố. Hạn duyệt (trước là `CAI_APPROVAL_TTL_HOURS`) ở Cài đặt › Tổ chức |
| `CAI_STREAM_*` | 15 / 1 / 900 / 86400 / 200 (mặc định trong `backend/env_registry.py`, Spec 177) | SSE `GET /api/v1/stream` |
| `CAI_ANSWER_STREAMING` | không đặt: bật ở `CAI_ENV=local`, tắt ở môi trường khác; E2E và kiểm tải đặt `true` | Stream chữ câu trả lời cuối của run gốc (Spec 021, §21); `true`/`false`, giá trị khác thì API và worker từ chối khởi động; API và worker phải cùng giá trị |
| `CAI_PAGE_DEFAULT_LIMIT`, `CAI_PAGE_MAX_LIMIT` | 50 / 100 | Phân trang |
| `CAI_TRACING_ENABLED` | `false` | Tracing LangSmith (Spec 038, §31): `false` không gửi gì ra ngoài; `true` chỉ ở `local`/`test`/`demo` và cần `LANGSMITH_API_KEY` (thiếu, hoặc `production` → API/worker từ chối khởi động). Tracing tự động của LangChain luôn bị ép tắt |
| `LANGSMITH_API_KEY`, `LANGSMITH_ENDPOINT`, `LANGSMITH_PROJECT`, `LANGSMITH_WORKSPACE_ID` | —, `https://api.smith.langchain.com`, `cai-<CAI_ENV>`, rỗng | Exporter LangSmith (§31); endpoint phải https |
| `CAI_TRACING_HIDE_INPUTS`, `CAI_TRACING_HIDE_OUTPUTS` | `false` / `false` | Ẩn toàn bộ input/output của span (§31); secret luôn được che |
| `CAI_TRACE_URL_TEMPLATE` | rỗng | URL http(s) chứa `{trace_id}` (= `trace_id_for(run_id)`, Spec 038); có giá trị thì dashboard Quản trị hiện link "Mở trace" (§15, §31) |
| `CAI_CONTEXT_HISTORY_MESSAGES`, `CAI_CONTEXT_HISTORY_CHARS` | 40 / 40000 | History đưa vào context (Spec 050 §8, §45): trần ký tự đếm text + handle nguồn + chú giải; message không vừa phần còn lại thành một dòng ghi chú, xét tiếp message cũ hơn |
| `CAI_HISTORY_COMPACTION` | `true` | Spec 055 §7: history theo ngân sách token + tóm tắt hội thoại (ngưỡng mềm/cứng của org trên `context_window_tokens` của model, `configs/models.json`); bật thì hai trần `CAI_CONTEXT_HISTORY_*` không áp, không cắt lượt cũ; `false` = trần cũ |
| `CAI_MCP_DIRECTORY_FILE` | — (không đặt = không MCP server nào được phép) | Danh mục connector MCP của deployment (Spec 016, §18): allowlist server và danh sách trang Kết nối; đường dẫn tương đối tính từ gốc repo. Local: `configs/environments/local/mcp-directory.yaml` |
| `CAI_MCP_TIMEOUT_SECONDS`, `CAI_MCP_MAX_RESPONSE_BYTES`, `CAI_MCP_MAX_OUTPUT_CHARS` | 20 / 1000000 / 8000 | Egress guard và trần kết quả tool MCP (§14) |
| `CAI_GOOGLE_SA_KEY_FILE`, `CAI_GOOGLE_MCP_FAKE` | — | Biến của **server** `npm run mcp:google` (§18), không phải của API/worker: file key service account ngoài repo / chế độ dữ liệu tổng hợp |
| `CAI_GOOGLE_CLIENT_ID`, `CAI_GOOGLE_CLIENT_SECRET`, `CAI_GOOGLE_INGESTION_REFRESH_TOKEN` | — | Chỉ khi Template bind `google_drive`/`google_sheets`; thư mục/sheet là biến `env:NAME` do Template khai ([runbook](../guides/google-workspace-setup.md)) |

Đã bỏ: `CAI_MCP_ALLOWED_SERVERS` (thay bằng danh mục `CAI_MCP_DIRECTORY_FILE`, Spec 016), `CAI_SOURCE_PROVIDER`, `CAI_POLICY_DIR`, `CAI_GOOGLE_DRIVE_FOLDER_ID`, `CAI_GOOGLE_SHEET_ID`, `CAI_GOOGLE_SHEET_RANGE`, `CAI_GOOGLE_RAG_MIN_SIMILARITY`.

## 9. Giới hạn đã biết

- **FE:** đã nối API thật theo Spec 011 (§13); E2E Playwright ba flow Spec 011 §5 chạy với model scripted (§13). E2E không chứng minh chất lượng model thật, truy xuất corpus `indexed` hay nguồn Google; workflow CI chưa chạy E2E (không đầu tư CI theo quyết định 21/09).
- Governance gaps (bước 5) đã đóng, xem §10; hardening B2/B3/B5/B7/B8 xem §11. Còn lại của bước 5: chunk ID trùng (B6).
- Lượt lỗi/crash giữa chừng resume cùng run từ checkpoint (§19 mục 6); chỉ request chết trước khi tạo run gốc mới được xếp lại. Backoff giữa các lượt thử xem §12: với 3 lượt, lỗi kéo dài dẫn tới dead letter sau khoảng 2,5 phút.
- Mất lease khi worker cũ vẫn sống (audit A-2) đã có fencing (§11, Spec 044): lượt cũ dừng ở điểm kiểm kế tiếp và không ghi được trạng thái. Lời gọi model/tool đọc đang dở lúc mất lease vẫn chạy xong (kết quả bị bỏ); hệ ngoài không nhận fencing token nên tool ghi vẫn dựa vào `effect_key` + `unconfirmed`.
- Run không gắn request (không có slot) không có lease/attempt: lỗi resume chỉ được log.
- Người duyệt luôn là người khởi tạo run; chưa duyệt theo role.
- Approval rule chỉ có hai loại (§12); corpus `full_context` chưa khai được `requires_approval`. Proposal hết hạn xem §12.
- `receipts` bắt buộc task + notification: effect chỉ là "giao task/thông báo tới role"; ghi ra hệ thống ngoài thuộc integrations.
- Tool: hai built-in (`metrics_query`, `knowledge_search`) và tool connector `mcp` chỉ đọc (§14, Spec 012), gồm Google Drive/Sheets qua MCP server trong repo (§18, Spec 016); tool MCP ghi chỉ qua effect `kind: tool` đã duyệt (§22, §23); chưa có OpenAPI, OAuth/OBO theo người dùng. Skill chỉ là hướng dẫn trong prompt: chưa có lifecycle draft/review riêng, chưa có skill synthesis (F18), chưa có eval skill.
- Credential Google một bộ cho mỗi deployment (O2); chưa có sync incremental, hybrid search/rerank, kiểm ACL nguồn.
- Human task không tự timeout; khi run cha dừng chỉ task do chính run đó giao bị hủy.
- Contract còn giữ enum `SourceProvider.sharepoint` và `SharePointLocator` (không còn adapter); dọn khi FE nối lại contract.
- `docs/repository-layout.md` và một số tài liệu cũ còn nhắc thư mục/flow GSM v0.

## 10. Governance (bước 5)

- **Một đường kiểm quyền có audit:** API, routine (API lẫn scheduler) và worker đều gọi `PlatformServices.authorize`; mỗi decision (allow/deny) ghi một dòng `audit_events` (`authorization:<action>`). Không còn nơi gọi evaluator trần ngoài effect gate (`AuditedAuthorizer`, cũng ghi audit trong transaction của effect). Deny ở tầng membership (không phải chủ/thành viên record) ghi audit `authorization:membership` (reason ví dụ `conversation_not_member`, `task_not_assignee`, `notification_not_recipient`, `routine_not_creator`) và danh tính không resolve được ghi `authorization:identity` (`principal_unknown`, org `_unknown` khi không biết org). Chỉ ghi ID do caller gửi + lý do, không ghi nội dung record. HTTP giữ nguyên 403/404. Bộ lọc event theo conversation của SSE không audit (viewer không truy cập record).
- **Kiểm theo lô cho màn đọc ([Spec 059](../specs/059-batch-authorization-read-paths.md)):** `GET …/messages`, `…/threads` (danh sách và chi tiết), `/tasks`, `/notifications` chạy trong `PlatformServices.authorization_batch(context)`: mọi `authorize`/`authorize_any`/`authorize_many` và deny membership/nguồn file của **đúng** context đó dùng một evaluator (policy lấy một lần), mỗi resource khác nhau đánh giá và audit đúng một dòng (nội dung như `authorize` đơn), mọi dòng ghi một `insert` nhiều dòng trong một transaction khi lô đóng — trước khi route trả dữ liệu, cả khi deny/exception. `authorize_many(context, action, resource_type, ids)` trả `id → Decision | Denied` (không raise; `permitted()` = allow và không cần duyệt). Không cache decision giữa request (thu hồi quyền có hiệu lực ngay request sau). Đường ghi và chỗ khác vẫn `authorize` đơn (ngoài lô = ghi audit ngay như trước). `TemplatePolicyRepository.current_policy` giữ nguyên (không có tín hiệu rẻ cho thay đổi member).
- **Lượt dựng context của worker dùng lô (Spec 059, mục "Áp cho worker"):** `ContextBuildModel` (ngoài cùng chuỗi Context Builder, `harness/runtime/context_build.py`) mở `PlatformServices.authorization_step()` cho mỗi lượt model; `ContextBuildBoundary` (ngay quanh port model) đóng phạm vi trước lời gọi provider. Trong phạm vi: mỗi context một lô Spec 059 (kiểm trùng — ví dụ quyền tool của danh sách tool và của catalog effect — đánh giá và audit một lần), policy lấy một lần mỗi org, run context/viewer/scope và dòng `runs` đọc một lần mỗi lượt (`run_context`, `memo_in_step`; `CurrentToolAccess`, `tool_effect_permits`, `delegate_permits`, `AuthorizedContextModel` dùng chung), mọi dòng audit ghi một transaction khi phạm vi đóng — trước lời gọi provider, cả khi lượt dừng vì deny/exception. Không giữ gì qua lượt (thu hồi quyền có hiệu lực từ lượt kế tiếp). Kiểm lúc gọi tool (gateway, `files_read`, sandbox…) nằm ngoài phạm vi nên vẫn ghi audit ngay như trước.
- **Grant cho cancel/notification:** `POST /requests/{id}/cancel` cần `request.cancel` (bind digest request + version); `GET /notifications` cần `notification.read`; `POST /notifications/{id}/read` cần `notification.mark_read` (bind digest notification). Chủ item có sẵn qua owner rule (S2); người khác bị chặn ở membership (cancel 403, notification 404 để che sự tồn tại).
- **Approval rule:** evaluator trả `approval: required` khi policy có approval rule khớp. `authorize` ném `ApprovalRequired` (403 `approval_required`, audit ghi `allow` với reason `approval_required`) trừ khi caller có luồng duyệt và khai `approval_handled=True`. Hiện chỉ admission human task có luồng duyệt: approval rule trên `task.create` đưa assignment vào `pending_approval` (proposal duyệt giao việc) như interaction rule `requires_approval`. Routine, worker (`agent.execute`, `routine.trigger`) và mọi route khác fail closed. Effect gate lúc thực thi không xét lại approval rule vì effect đã được con người duyệt.
- **`CAI_ENV` bắt buộc:** xem §8 và [development](../development.md).
- **Route-coverage:** `backend/tests/route_authorization.py` là bảng kỳ vọng cho mọi route (mặc định 403 khi gọi bằng member không role; 200/404 có ghi lý do). `tests/unit/test_route_authorization_table.py` fail khi app có route chưa có entry; `tests/integration/test_route_authorization_coverage.py` gọi từng route bằng `user-sample-no-role` trên resource của người khác trong `org-sample` và gọi không danh tính (401).
- **Thứ tự list:** conversation và task list "mới nhất trước" theo `created_seq` (identity, migration 0016), không theo `created_at`: đồng hồ server DB có thể lùi giữa hai connection (đo trên Postgres Docker/WSL2: lùi tới ~1,16 s trong 3000 insert tuần tự). Cursor cũ dạng `created_at` trả 422 `invalid_cursor`. Migration 0017 áp cùng cách cho claim FIFO giữa các conversation (`turn_requests`), "occurrence gần nhất" của routine, `assignments.list_for_parent`, thứ tự gán `delivery_seq` của outbox và thứ tự resume decision; resume kết quả human task theo `tasks.created_seq`.

## 11. Hardening bước 5 (B2, B3, B5, B7, B8)

Migration 0017: `turn_requests.lease_expires_at`, `attempts`, `failure_code`, status mới `failed`; `created_seq` cho `turn_requests`, `routine_occurrences`, `assignments`, `outbox_events`, `decisions`.

- **Lượt xử lý + lease (B3)** (`backend/persistence/queue.py`, `backend/harness/coordination/worker.py`): mỗi lượt — claim request mới hoặc resume sau decision/reply/kết quả human task — giữ lease trên request gốc (`CAI_WORKER_LEASE_SECONDS`, mặc định 600 s) và thread heartbeat gia hạn mỗi 1/3 lease. Lượt tới điểm ổn định (run gốc chờ human/children hoặc kết thúc) thì nhả lease (NULL) và đặt `attempts = 0`. Resume chỉ mở lượt trên request không ai giữ lease, nên hai worker không cùng xử lý một request.
- **Fencing theo lượt (Spec 044, migration 0038)** (`backend/persistence/lease_fence.py`): mỗi claim/`begin_pass` tăng `turn_requests.fencing_token` (không bao giờ đặt lại; `attempts` về 0 ở điểm ổn định nên không dùng làm token — ABA). "Còn giữ lượt" = `status = 'active'`, đúng token, `lease_expires_at` khác NULL. `renew_lease`, `end_pass`, `lock_for_recovery(token=…)` (lượt lỗi) và `finish(…, fencing_token=…)` (giải phóng slot khi run gốc kết thúc) theo điều kiện đó. Lượt chạy dưới `PassFence` (contextvar do `Worker._heartbeat` đặt; nhánh dispatch song song chép context): câu lệnh đầu của mỗi transaction ghi run (`PgRunStore.create`/`update_in`, kể cả message đăng kèm), assignment (create/dispatch/kết quả/duyệt), human task, proposal, kế hoạch, tranh luận và transaction 1 của effect là `SELECT … FOR SHARE` dòng request theo điều kiện trên; checkpoint ghi qua `FencedPostgresSaver` (giữ `FOR SHARE` trong lúc `put`/`put_writes`; với `durability="sync"` đây là ranh giới giữa các bước graph). Không khớp → `LeaseLost`, không ghi gì. Heartbeat gia hạn thất bại đánh dấu fence nên điểm kiểm kế tiếp dừng ngay không cần DB. `LeaseLost` không phải lỗi của run: lượt bị bỏ (`Processed(status="abandoned", reason="lease_lost")`), không `end_pass`/`_pass_failed`, không đổi attempts, log warning + audit `worker.lease_lost`. Không fence: transaction 2 của effect tool (ghi kết quả thật của lời gọi đã gửi), audit, dòng hoạt động, `attach_run`. Kiểm bằng `tests/unit/test_lease_fence.py`, `tests/integration/test_lease_fencing.py`.
- **Reclaim** (`Worker.reclaim_expired`, mỗi vòng worker): request `active` có lease hết hạn được khóa `FOR UPDATE SKIP LOCKED` với điều kiện lease vẫn hết hạn (heartbeat kịp gia hạn thì bỏ qua). Run gốc đã kết thúc → kết thúc request. Run gốc `waiting_human`/`waiting_children` mà cả cây run không còn run `queued`/`running` và không có assignment dispatch dở → **không reclaim**, chỉ nhả lease (chờ hợp lệ giữ slot). Chưa có run gốc (lượt chết trước khi tạo run) → đưa request về `queued` ở đúng vị trí FIFO cũ (giữ `enqueue_sequence`). Còn lại (run dở, kể cả `waiting_children` có child còn `running` hoặc dispatch bị cắt giữa chừng) → **resume cùng run từ checkpoint** (§19 mục 6): request giữ slot, nhả lease, giữ attempts, chờ backoff. Trước audit 01/10/2026 nhánh này đóng cây `worker_interrupted` và chạy lại bằng run mới.
- **Attempts + dead letter (B5):** lỗi trong lượt không lan ra vòng worker: worker xử lý như lease hết hạn, riêng lượt resume lỗi khi run còn chờ (chưa đổi trạng thái) thì nhả lease và giữ attempts để thử lại vòng sau. Hết `CAI_WORKER_MAX_ATTEMPTS` (mặc định 3) lượt liên tiếp → request `failed` (`failure_code = attempts_exhausted`, `RequestView.failure_code`), mọi run chưa kết thúc của request `failed` cùng code, audit `worker.request_failed`, notification `request.failed` cho requester (target = conversation), occurrence routine `failed`, slot conversation được giải phóng. Vòng worker (`runner.py`) chạy từng bước độc lập (routine tick, reclaim, claim, quét lost wake-up và ba loại resume — §18, outbox): lỗi một bước chỉ log. Routine tick dùng savepoint mỗi routine: một routine lỗi không chặn routine khác.
- **Idempotency (B2):** `POST /conversations` dùng `Idempotency-Key` (operation `conversation.create`, digest theo `target_agent_id`): cùng key + payload trả lại conversation cũ (201), khác payload → 409; quyền `agent.execute` vẫn kiểm khi replay. Các mutation khác: `POST .../messages`, `/runs/{id}/replies`, `/tasks/{id}/result`, `/tasks/{id}/cancel`, routine create/update/trigger, config editor đã replay theo key. `POST /requests/{id}/cancel` và `POST /approvals/{id}/decisions` dựa vào `expected_version`: gửi lại sau khi thành công nhận 409 nhưng không tạo hủy/decision thứ hai; `POST /notifications/{id}/read` idempotent tự nhiên (giữ `read_at` đầu). Các route này không thêm key replay vì retry không tạo side effect trùng.
- **Event rơi (B7):** stream không bỏ im lặng: event thiếu luật quyền (`no_access_rule`), thiếu wire model (`no_wire_model`) hoặc sai contract (`wire_validation_failed`) được log (`cai.stream`) và audit `stream.event_dropped` (chỉ event_id + loại, không payload). `routine.changed` có wire model và luật quyền (`routine.read`, audience creator). `tests/unit/test_emitted_events.py` quét mọi lời gọi `append_event` trong backend: event_type phải có wire model và luật quyền khớp dạng audience.
- **Effect theo revision (B8):** `effect_ref` của `GET /approvals/{id}` lấy effect của đúng proposal + revision đang xem.
- **`CAI_ENV=demo`:** như `local`/`test` cho demo login (`CAI_DEV_IDENTITY=1`); `production` chặn (API từ chối khởi động nếu bật dev identity). Config editor chạy ở mọi môi trường theo quyền + audit (Spec 112 §9). Deployment `demo` phải nằm sau access gate (Cloudflare Access hoặc basic auth) vì `X-Dev-User` không phải xác thực thật.

## 12. Lớp duyệt: approval rule của Template, agent xin duyệt, backoff (Phase H)

Quyết định Project Lead 25/09/2026 ([ADR 009, bổ sung 25/09 — lớp duyệt](../decisions/009-platform-first-scope-reset.md#bổ-sung-25092026--hai-lớp-duyệt)). Hai lớp, một chiều: approval rule của platform/Template là **sàn** agent không bỏ qua được; agent chỉ được **thêm** điểm duyệt. Chỉ con người duyệt, người duyệt là requester (initiator của run); duyệt không cấp quyền.

### Cú pháp approval rule (v1: đúng hai loại)

```yaml
# corpora.yaml — corpus nhạy cảm (chỉ strategy: indexed)
corpora:
  - corpus_id: service-handbook
    ...
    requires_approval: true

# rules.yaml — giao việc cho role
approval_rules:
  - {kind: assign_to_role, role: reviewer}
```

Validate (`backend/template/model.py`, `validate.py`, lỗi dạng `<file>: <trường>: <message>`): `kind` chỉ nhận `assign_to_role`; `role` phải tồn tại, không lặp; field lạ bị từ chối; `requires_approval` trên corpus `full_context` hoặc `outline` là lỗi (corpus nạp nguyên văn/mục lục đầu run; đọc section `outline` chưa có luật duyệt).

| Loại | Thực thi | Hành vi |
| --- | --- | --- |
| Corpus nhạy cảm | Runtime, theo Template version run đã pin: `KnowledgeRouter.approval_targets` (`backend/knowledge/router.py`) + node `run_tool` của graph hợp nhất (mọi agent bind `knowledge_search`, Spec 015) | Trước khi truy xuất, nếu truy vấn chạm corpus cần duyệt chưa được duyệt trong run (corpus_refs tường minh, hoặc mọi corpus được bind và được phép khi để trống) → run dừng ở wait `approval`, proposal `step.approval` (`origin: approval_rule`, `corpus_refs`, hành động truy xuất). Duyệt → truy xuất đúng hành động đó; corpus giữ trạng thái đã duyệt tới hết run. Từ chối/yêu cầu sửa → không truy xuất, agent nhận quyết định; truy xuất khác chạm corpus đó trong run bị chặn mà không hỏi lại. Router cũng không truy xuất corpus cần duyệt ngoài `approved_corpora` (fail closed nếu graph bỏ sót). |
| Giao việc cho role | Policy: `build_template_policy` sinh approval rule `task.create` cho từng member giữ role | Admission human task (`PgHumanAssignmentPort`) nhận `approval: required` → assignment `pending_approval` + proposal duyệt giao việc (`assignment.human_task`), kể cả người nhận trong chuỗi của requester. Effect vốn luôn cần duyệt nên rule không đổi luồng effect; effect gate không xét lại approval rule. |

Chọn runtime cho corpus vì mọi kiểm quyền đọc nguồn (`AuthorizedContextModel`, danh sách corpus, source viewer) dùng `authorize` không có luồng duyệt: đưa rule vào policy trên `knowledge.retrieve` sẽ biến corpus thành "không được phép" ở các đường đó.

### Agent xin duyệt một bước

- **Outcome** `step_approval` (`StepApprovalOutcome`, `backend/harness/runtime/types.py`): `description` (việc cụ thể sẽ làm), `reason` (vì sao cần duyệt), `action` tùy chọn = hành động cụ thể (`tool_request` hoặc `delegate`). Structured output (`openai_model.py`): `outcome_kind=step_approval`, `step_description`, `approval_reason`, `step_action` + các field `tool`/`metric_query`/`knowledge_query`/`delegations` sẵn có. Mô tả/lý do rỗng → `model_output_invalid`.
- **Graph** (`backend/harness/coordination/graphs.py`, graph hợp nhất của mọi agent): `prepare_step_approval` → `await_step_decision` (interrupt wait `approval`) → duyệt + có `action` thì `apply_step` chạy **đúng** hành động trong proposal, không gọi lại model; duyệt không có `action`, từ chối hoặc yêu cầu sửa thì model nhận quyết định ở phase `step_decided` (`feedback` có ghi chú của người duyệt, là dữ liệu). Hành động bị từ chối/yêu cầu sửa được ghi lại: model trả đúng hành động đó (so khớp tool + truy vấn, hoặc người nhận + objective + input_refs; không so khớp ngữ nghĩa) thì được gọi lại một lần kèm cảnh báo, còn lặp lại thì run `failed` với `step_rejected`. Xin duyệt lại thì được; sau `revise`, lần xin kế tiếp là revision mới của cùng proposal.
- **Proposal** `step.approval` (`backend/harness/runtime/step_approval.py`): ID `<run_id>:step:<n>`, `recipient_ref` = agent làm bước, payload `StepApprovalPayload` (`title`, `summary` = mô tả, `reason`, `origin`, `agent_id`, `action`, `corpus_refs`) nằm trong content digest. Ghi qua `PgProposalRecorder` như mọi proposal: notification `approval.requested` cho requester, event `approval.requested`/`approval.decided`, audit `approval.decided`; message trong conversation nêu bước + lý do.
- **Chỉ bước rủi ro (AB-04, §37):** xin duyệt mà `action` là gọi tool (`tool_request`/`tool_call`) không tạo phiếu: tool
  gọi trực tiếp được đều chỉ đọc (built-in, connector R/RX; tool ghi chỉ qua effect), nên lỗi được trả lại model sửa như
  output sai (tool không bind → kèm danh sách tool khả dụng). Corpus cần duyệt vẫn được hỏi qua luật Template khi model gọi
  thẳng. Nhánh `prepare_step_approval` ghi `corpus_refs` cho bước có truy xuất chỉ còn cho phiếu tạo trước thay đổi này.
- Giao việc cho người qua bước đã duyệt vẫn qua admission (rule `assign_to_role`, người ngoài chuỗi) như thường. Bước có hành động `delegate` được duyệt (người duyệt là requester) được tính là xác nhận của cổng "có điều tra không?": cổng không hỏi lại (Project Lead chốt 25/09/2026; `apply_step` trong `graphs.py`). Bước chỉ mô tả bằng lời, hoặc delegate không qua bước duyệt, vẫn qua cổng.
- **Run con** dừng chờ duyệt: `Coordinator._advance` ghi proposal (không có recorder thì fail closed), run con `waiting_human`/`approval`, run cha vẫn `waiting_children`; `Coordinator.decide` resume graph của chính run con rồi giao kết quả cho cha. Worker lấy coordinator theo snapshot của chính run (`Worker._owner_for_run`).
- **Không cấp quyền:** hành động được duyệt vẫn qua evaluator (requester ∩ agent ∩ scope) và router kiểm quyền corpus; thiếu quyền → wait `access` như cũ.

### API

`GET /approvals/{id}` thêm `kind` (`effect` | `assignment` | `step`) và `step` (`description`, `reason`, `origin`, `agent_ref`, `action`, `corpus_refs`) khi `kind = step`; `canonical_payload` vẫn là nội dung đã bind digest. Quyết định dùng `POST /approvals/{id}/decisions` hiện có. `GET /templates/current` trả `requires_approval` của corpus; `corpora` trong context model có `requires_approval`. `RequestView.next_attempt_at` cho request đang chờ backoff. Không thêm route.

### Proposal hết hạn

Project Lead chốt 25/09/2026: run chờ duyệt không chờ mãi. Mỗi vòng worker (`Worker.expire_approvals`, bước "expire approvals" của `runner.py`) tìm run `waiting_human`/`approval` mà proposal đúng revision đang chờ còn `pending`, quá `expires_at` (= lúc ghi + hạn duyệt của tổ chức ở Cài đặt › Tổ chức, mặc định 24 giờ, Spec 177) và chưa có decision. Dưới khóa request gốc (bỏ qua nếu một lượt khác đang giữ lease): mọi run chưa kết thúc trong cây của run gốc `failed` với `approval_expired` (effect/bước không được áp dụng; human task do các run đó giao bị hủy như khi run cha dừng), request `failed` cùng `failure_code` (giải phóng slot conversation), occurrence routine `failed`, audit `worker.approval_expired`, notification `request.failed` cho requester (target = conversation, câu `approval.expired` trong catalog). Decision trên proposal hết hạn vẫn 409. Kiểm bằng `test_worker_hardening::test_expired_approval_*`.

### Backoff giữa các lượt thử

Migration 0018: `turn_requests.next_attempt_at`. Lượt lỗi (trong tiến trình hoặc lease hết hạn) → request xếp lại ở vị trí FIFO cũ với `next_attempt_at = now() + backoff[attempts − 1]` (mặc định 30 s, 2 phút, 8 phút; vượt danh sách dùng phần tử cuối); lượt resume lỗi khi run còn chờ cũng chờ backoff (`begin_pass` bỏ qua request chưa tới giờ). Claim bỏ qua request chưa tới giờ; request đầu hàng đang chờ vẫn chặn request sau của cùng conversation, conversation khác chạy bình thường. Hết `CAI_WORKER_MAX_ATTEMPTS` → dead letter như §11. Kiểm bằng `test_worker_hardening::test_retry_backoff_schedule_fifo_and_dead_letter`.

### Test

`tests/unit/test_step_approval.py` (graph + orchestrator: duyệt/từ chối/sửa, chặn làm lại, sàn corpus, không cấp quyền), `tests/integration/test_step_approval_flow.py` (runner + HTTP + PostgreSQL), `test_human_task::test_template_assign_to_role_rule_requires_approval_inside_chain`, `test_routine_followup_runner` (`_sample_b` duyệt truy xuất sổ tay trong luồng end-to-end), `test_template_loader`/`test_template_policy` (cú pháp, validate, biên dịch rule), `test_runtime_config` (`CAI_WORKER_RETRY_BACKOFF_SECONDS`).

## 13. Frontend (Spec 011)

[Spec 011](../specs/011-fe-platform-screens.md) phần 1 (§1–§4) và E2E §5 (phần 2). E2E: `npm run test:e2e` tự dựng DB `cai_e2e`, seed hai Template mẫu, chạy API + worker với `CAI_ENV=test` và model scripted (`backend/harness/runtime/scripted_model.py`, kịch bản `tests/e2e/model-scripts/`), rồi chạy `tests/e2e/*.spec.ts`: đăng nhập/persona/người không role, flow 1 chat → duyệt → task, flow 2 agent giao người → kết quả → effect, flow 3 thêm skill → `/<skill>` → run pin Template version mới. Cách chạy và biến môi trường: [development](../development.md#e2e-spec-011-5). FE không còn màn/dữ liệu mock hay ID GSM (`grep` trên `apps/web/src` chỉ còn `SharePointLocator`/`"sharepoint"` trong `schema.d.ts` sinh từ contract, xem §9).

| Phần | Cài đặt | API |
| --- | --- | --- |
| Đăng nhập / persona | `api/identities.ts` chép tay người mẫu của `configs/environments/local/people-new-org.yaml` (danh sách sản phẩm, chỉ org-new); `api/testPersonas.ts` chép tay người của Template fixture test (`backend/tests/fixtures/people/people.yaml`, kể cả `user-sample-no-role`, `user-b-no-role`), chỉ thêm vào khi `MODE=test` (Vitest) hoặc `VITE_CAI_TEST_PERSONAS=1` (E2E); nhóm theo org; `identities.test.ts` đối chiếu hai danh sách với hai people file. Chép tay vì màn đăng nhập cần danh sách trước khi có danh tính để gọi API. Bỏ nút Google giả | — |
| Danh bạ dùng chung | `api/useDirectory.ts`: member (tên/avatar mọi `*_ref`) và agent đích; `GET /agents` bị 403 (production) thì lấy agent từ `GET /members?kind=agent` | `GET /members`, `GET /agents` |
| Không gian làm việc `/` | Việc mở của tôi (được giao + tôi yêu cầu), phê duyệt đang chờ (notification `approval.requested` đọc lại `GET /approvals/{id}`, chỉ giữ `pending` chưa hết hạn), hội thoại gần đây | `/tasks`, `/notifications`, `/approvals/{id}`, `/conversations` |
| Nhiệm vụ `/tasks` | Lọc *giao cho tôi / tôi yêu cầu / tất cả được xem* (phía FE, API chưa có tham số lọc), loại người nhận, trạng thái; cột Loại theo `assignee_kind`. Inspector: human task "Gửi kết quả" (assignee), "Hủy" (requester), kết quả đã ghi | `/tasks/{id}`, `/tasks/{id}/detail`, `/tasks/{id}/result`, `/tasks/{id}/cancel` |
| Tác tử `/agents` | Config editor + chọn skill theo `skill_options` (tên, mô tả), chọn tool theo `tool_options` (tool đã bind trong Template, kèm risk tier và connector, §14); 403 thiếu `agent.read` báo rõ | `/agents`, `/agents/{id}/configuration`, `/configuration-revisions` |
| Thành viên `/members` | Danh bạ (lọc kind/role qua API), Sơ đồ (`HierarchyTree` theo `reports_to`; agent không báo cáo cho ai gắn dưới `supervisor_ref`), Template (role, agent, corpus, effect, tool + risk tier) | `/members`, `/templates/current` |
| Hội thoại | `ActivityBlock`/`RunStepsPanel` với run thật + human task của cây run (`source_run_id`); menu "/" dùng `skill_options` của skill đang bind; trả lời input wait trong ô chat, cổng điều tra có nút trả lời nhanh; request `failed` hiện theo `failure_code` (`attempts_exhausted`, `approval_expired`), `next_attempt_at` hiện giờ thử lại | `/conversations/...`, `/runs/{id}`, `/runs/{id}/replies` |
| Approval panel | `kind` (`effect`/`assignment`/`step`), effect type, ứng viên người nhận (khả dụng, người được đề xuất), bước: mô tả/lý do/nguồn/hành động/corpus; approve/reject/revise; chỉ `effect` theo dõi bản ghi chuyển việc | `/approvals/{id}`, `/decisions`, `/effect` |
| Inspector | Hồ sơ từ `/members/{id}`, cấu hình agent chỉ khi API trả (`agent.read`); Công việc = task thật có `assignee_ref` là member; Routine giữ | `/members/{id}` |
| Notification | Nhãn theo kind `task.assigned`, `task.cancelled`, `routine.alert`, `request.failed`, `approval.requested`, `access.requested`; mở đích theo kind và đánh dấu đã đọc | `/notifications` |

Đã xóa: Studio, Công cụ & Nguồn tri thức, Cài đặt & Quyền truy cập, `/mock/delegation` (`MockDelegationView`, `data/mockDelegationScenario.ts`), `data/caiWorkspaceData.ts`, `data/mockAnalyticsData.ts`, `data/tagGlossary.ts`, `AnalyticsChartWidget`, `MultiAgentArchitectureDiagram`, mascot SVG node, `MockDataBadge`. Mục "Group chats" ẩn. `recharts` còn trong `package.json` dù không còn dùng (giữ nguyên lockfile). `useConversation` chỉ xóa nội dung khi 401/403/404; lỗi mạng/5xx giữ history/run đã đọc. Popover thông báo chỉ thay danh sách bằng lỗi khi chính `GET /notifications` lỗi; lỗi thao tác (ví dụ hội thoại của persona trước trả 404 sau khi đổi persona) hiện ở vùng nội dung, không che thông báo (lỗi E2E phát hiện).

## 14. Tool connector MCP chỉ đọc (Spec 012, M1)

[Spec 012](../specs/012-mcp-m1.md), [ADR 011](../decisions/011-tool-platform-and-connector-framework.md) D1–D14. cAI là MCP client và là gate (D14): backend kết nối thẳng từng MCP server qua Streamable HTTP bằng SDK chính thức (`mcp==2.2.0`, dependency mới duy nhất); không có gateway/proxy riêng.

### Binding và manifest

- `tools.yaml` khai tool ID ngoài built-in với `connector: mcp` và `params`: `server_ref` (`env:NAME`, URL server), `remote_tool` (tên tool phía server), `auth_ref` (tùy chọn, `env:NAME`, bearer token), `risk_tier` (`R` hoặc `RX` cho tool gọi trực tiếp; `W`/`X` là tool ghi, chỉ qua effect — §22). Tham số mô tả ở `McpParams` (`backend/template/connectors.py`, usage `tool`). Tool connector bind cho agent bất kỳ (D12 sửa theo Spec 015, kể cả agent có `delegates`); agent liệt kê trong `tools` như built-in. Không wildcard.
- **Discover lúc seed/validate** (`backend/template/discovery.py`, gọi từ `load_template_dir`): resolve URL từ env, kiểm allowlist/HTTPS/địa chỉ nội bộ, `initialize` + `tools/list`, lấy manifest của đúng `remote_tool`. Manifest (`ToolManifest`: `server_origin` đã resolve, tên, mô tả, `input_schema` + digest, annotations) nằm trong `Template.tool_manifests` của nội dung version, tính vào digest; không nằm trong file nào (khai tay trong `tools.yaml` bị từ chối, export không ghi, load lại discover lại). Template không có tool connector giữ nguyên digest như trước (không ghi `tool_manifests` rỗng).
- Validate (`_manifest_issues` trong `backend/template/validate.py`, áp cả Template đọc từ DB hoặc sửa qua editor): mỗi binding `mcp` có đúng một manifest khớp `remote_tool`; `inputSchema` phải nằm trong tập con JSON Schema của `domain.payload_schema` (object phẳng, scalar; ngoài tập con là schema không hợp lệ) và khớp digest; server tự khai `destructiveHint: true` → từ chối bind (phòng thủ). `readOnlyHint` không cấp gì. Lỗi có đường dẫn trường, ví dụ `tools.yaml: tools[1].params.server_ref: origin … không nằm trong danh mục connector (CAI_MCP_DIRECTORY_FILE)`, `tools[1].params.remote_tool: MCP server không có tool 'x'`, `tools[1].params.risk_tier: server khai destructiveHint: true …`.
- `npm run template:validate -- <dir>` validate (kể cả discover) mà không ghi DB. Seed cần server truy cập được.

### Gate `tool.execute` lúc chạy

Model thấy tool connector được bind **và** quyền hiện hành cho gọi (`ModelContext.tools`, `backend/harness/runtime/tool_context.py`) với `input_schema` đã pin; gọi bằng outcome tổng quát `tool_call` `{tool_id, args}` (`ToolCallOutcome`; OpenAI adapter nhận `tool_id` + `tool_args_json` vì structured output strict không nhận object key tùy ý; model scripted nhận trực tiếp). Built-in giữ `tool_request`. Step approval nhận `tool_call` làm hành động. Graph hợp nhất chuyển `tool_call` sang `McpToolGateway` (`backend/integrations/mcp_gateway.py`), thứ tự:

| Bước | Kiểm | Khi không qua |
| --- | --- | --- |
| 1. Binding + args | tool được bind cho agent trong Template version run đã pin; `args` đúng `input_schema` đã pin | `status: error`, `invalid_args`/`tool_not_bound`; không gọi server |
| 2. Quyền | `tool.execute` trên `tool:<tool_id>` = requester ∩ agent ∩ scope (fail closed; phía requester sinh từ `agent.execute`, Spec 016 §18), và `source.read` trên `<tool_id>` để kết quả được vào context (kiểm access trước context) | `status: denied` → run `waiting_human` `access` (cơ chế hiện có); kết quả không vào checkpoint |
| 3. Drift | lần gọi đầu mỗi run (`tool_manifest_verified` trong state): origin hiện hành bằng origin đã pin; `tools/list` còn tool, digest `inputSchema` khớp, không `destructiveHint` | run `failed` với `tool_drift`; không gọi |
| 4. Egress | URL chỉ từ env hoặc mục danh mục của binding (`server_ref: env:NAME` hoặc `directory:<id>`; không userinfo/query), allowlist = danh mục connector (`CAI_MCP_DIRECTORY_FILE`, Spec 016), HTTPS (http chỉ localhost ở `CAI_ENV=local` hoặc `test`), resolve host rồi chặn private/loopback/link-local/reserved (trừ local/test), mọi request cùng origin (không theo redirect sang host khác), timeout `CAI_MCP_TIMEOUT_SECONDS`, trần byte `CAI_MCP_MAX_RESPONSE_BYTES` | `status: error` (`not_allowed`, `egress_blocked`, `timeout`, `response_too_large`…) |
| 5. Credential | `auth_ref` đọc từ env lúc gọi, chỉ nằm trong header `Authorization` | `credential_missing`; token không vào prompt, log, audit, lỗi, manifest |
| 6. Kết quả | văn bản (không tin cậy, P-A4) cắt theo `CAI_MCP_MAX_OUTPUT_CHARS`; nội dung không phải văn bản bị bỏ (ghi limitation) | `isError` của server → `tool_error`; `error.message` của server (một dòng, ≤ 600 ký tự, không tin cậy) đi trong `limitations` của kết quả lỗi để model tự sửa đối số, không vào message lỗi hay audit |
| 7. Lỗi | server không phản hồi hoặc lỗi giao thức | `status: error` có cấu trúc (`unavailable`, `protocol_error`), run không chết |

Kết quả là `ToolCallResult` trong `tool_results` của run, `ChildResult` và `ModelContext`. Evidence có `source_ref.provider = "mcp"`, `source_id = mcp:<tool_id>:<call_id>` (theo **từng lần gọi**, `backend/domain/sources.py`), `locator = mcp://<tool_id>/<call_id>`, `content_hash` là SHA-256 đoạn đã cắt, `source_version` là digest manifest. Quyền đọc kết quả là `source.read` trên `<tool_id>`: `PlatformServices.authorize` và effect gate quy đổi source_id MCP về tool trước khi kiểm, nên mọi chỗ kiểm `source.read` (context trước mỗi lượt model, message/history, approval, task detail, effect) áp cho evidence MCP như nguồn khác. Evidence cite được (`checks.collect_source_ids`); evidence rule tham chiếu được `tool: <tool_id>` với status `ok` hoặc `error`. Như tool built-in, kết quả tool hiện trong hội thoại qua citation của agent cite nó (report/proposal của agent cha).

**Source viewer:** `GET /sources/mcp:<tool_id>:<call_id>?expected_hash=` không gọi lại server: trả đúng đoạn kết quả đã lưu trong `assignments.result` (JSONB containment theo `call_id`), `kind: tool`, khi tool còn được bind trong Template hiện hành và hash khớp citation (lệch → 409). Quyền: `source.read` trên tool, như nguồn Template (ai đọc được nguồn tool thì cũng tự gọi được tool đó bằng credential chung của deployment). Evidence do chính run gốc gọi tool (không qua assignment) không nằm trong `assignments.result` nên viewer trả 404.

### Policy và audit

- `Action.TOOL_EXECUTE` (`tool.execute`, kind `execution`, không bind digest) trên `ResourceType.TOOL`; `tool.execute` ủy quyền được trong execution scope; `DERIVATION_VERSION` 5. Agent có `tool.execute` + `source.read` từ binding. Từ Spec 016 (§18) requester không khai grant tool trong `roles.yaml` nữa: quyền sinh từ `agent.execute` trên agent bind tool; tiền tố `tool:` trong `roles.yaml` chỉ còn nhận `source.read` (đọc kết quả được trích).
- Audit `tool_call` (`PgToolCallAudit`; migration **0019** thêm cột `call_id`, `connector`, `target_origin`, `duration_ms` vào `audit_events`): mỗi lần qua gate một dòng, kể cả bị từ chối; actor là requester, kèm agent, run, `resource_id` = tool, `payload_digest` = digest args, `decision` allow/deny, `reason_code` = kết quả (`ok`, `denied`, `tool_drift`, mã lỗi), origin server, thời lượng. Không ghi args thô, nội dung trả về hay credential. Lỗi ghi audit raise (kết quả không đi tiếp). Kiểm quyền vẫn ghi `authorization:tool.execute` như mọi action.

### FE

Tác tử: chọn tool trong `tool_options` (mô tả, risk tier, connector). Thành viên → Template: danh sách tool với risk tier, connector, `remote_tool` (không URL, không credential), lọc như agent/corpus. Hội thoại, task, approval: citation MCP có nút "Xem kết quả tool: <tool_id>", nội dung ghi rõ là dữ liệu không tin cậy.

### Fixture, mẫu và test

- Fixture MCP server tất định `tools/mcp_fixture/servicedesk_server.py` (Streamable HTTP stateless, JSON response, chỉ loopback): `lookup_ticket`, `search_tickets` (chỉ đọc), `close_ticket` (`destructiveHint: true`), `slow_lookup` và `bulk_export` (test timeout và trần), route `/redirect-mcp` (redirect sang host khác). pytest chạy fixture một lần cho cả phiên (`backend/tests/conftest.py`); E2E chạy ở cổng `CAI_E2E_MCP_PORT` (mặc định 8765). Chạy tay: [development](../development.md#fixture-mcp-server-spec-012).
- `_sample_b`: `ticket_lookup` → `lookup_ticket`, tier R, bind cho `kb-researcher`; `desk-manager` dùng được qua `agent.execute` trên `desk-orchestrator`/`triage-lead`/`kb-researcher` (Spec 016), không khai grant tool.
- Test: `tests/unit/test_mcp_connector.py` (seed/validate và từ chối có đường dẫn trường, policy, gate: quyền, args, drift schema/origin, server down, timeout, trần byte, cắt output, địa chỉ nội bộ, redirect, credential; graph và model scripted), `tests/integration/test_mcp_tool_flow.py` (runner + HTTP + PostgreSQL: audit, citation, source viewer, requester thiếu grant chờ quyền và server không bị gọi), E2E `tests/e2e/mcp-tool.spec.ts`.

### Giới hạn M1

- Chỉ `tools` của MCP; không resources/prompts/sampling/elicitation, không stdio, không OAuth/OBO (credential một bộ mỗi deployment). Tool ghi: từ Spec 022, chỉ qua effect đã duyệt (§22).
- Kiểm IP là resolve-rồi-kiểm, không ghim kết nối vào IP đã kiểm (còn khe DNS rebinding); cần egress proxy nếu triển khai ngoài mạng tin cậy.
- `inputSchema` chỉ nhận tập con JSON Schema của `payload_schema` (object phẳng, scalar): tool có schema lồng, mảng hay `anyOf` bị từ chối lúc seed.
- Drift kiểm một lần mỗi run (ở lần gọi đầu thành công); server đổi schema giữa hai lời gọi trong cùng run không bị phát hiện ở lời gọi sau.
- Discover ở mỗi lần load Template có binding `mcp` (không cache): `_sample_b` cần fixture server cho mọi lần load/seed, kể cả test.

## 15. Dashboard quản trị chỉ đọc (Spec 013)

[Spec 013](../specs/013-admin-dashboard.md), Project Lead duyệt 26/09/2026. Admin của một org xem sức khỏe và hoạt động của platform trong org đó; **chỉ đọc**, **chỉ metadata**. Không có thao tác quản trị (retry dead letter, hủy run, kiểm tra lại connector, sửa allowlist), không super-admin toàn deployment.

### Quyền

- `Action.ADMIN_VIEW` (`admin.view`, kind `read`) trên `ResourceType.ADMIN` với `resource_id` = org ID (registry giữ quy ước `<resource_type>.<verb>`). Template khai trong `roles.yaml`: `{action: admin.view, resource: org:<org_id>}`; tiền tố `org:` chỉ nhận org của chính Template (khác org, `self` hay action khác trên `org:` là lỗi validate có đường dẫn trường). `DERIVATION_VERSION` 6.
- Hai Template mẫu có role `org-admin`; people file local có `user-sample-admin` (org-sample) và `user-b-admin` (org-sample-b); FE `api/identities.ts` chép theo.
- Mọi route kiểm `admin.view` trên org của viewer **trước** khi đọc (có audit `authorization:admin.view` như mọi decision), org lấy từ principal, không nhận từ client: admin org khác chỉ thấy org của mình. User thường/không role → 403. `admin.view` không cấp `agent.read`, `source.read`, `task.read`... nên nội dung vẫn theo quyền thường.

### API (chỉ GET, `backend/api/admin.py`, service `backend/task_services/admin.py`)

| Route | Nội dung | Nguồn |
| --- | --- | --- |
| `/admin/overview` | **Hiện tại** (trạng thái lúc gọi, không lọc thời điểm tạo): run đang chạy (`running`), run đang chờ (`queued`, `waiting_children`, `waiting_human`), proposal đang chờ (pending, chưa quá `expires_at`). **24 giờ gần nhất** (`window_start` = `now() - 24h`, theo thời điểm xảy ra): run lỗi (`failed`, theo `updated_at`), proposal hết hạn (pending có `expires_at` trong cửa sổ), request dead letter (`failed`, theo `updated_at`), lỗi tool call (audit `tool_call` khác `ok`, theo `created_at`). Kèm `tracing_enabled`, `trace_links_enabled`. FE dùng 200/403 của route này để hiện/ẩn mục "Quản trị" | runs, proposals, turn_requests, audit_events |
| `/admin/runs` | Run: trạng thái, wait reason, agent, người khởi tạo, run cha, request, mã lỗi (`failure.code`, không message), `trace_id`, `trace_url`. Lọc `status`, `agent_id`, `since`/`until` (lúc tạo) | runs |
| `/admin/requests` | Hàng đợi: trạng thái, lease (`lease_expires_at`), `attempts`, `next_attempt_at`, `failure_code` (dead letter). Lọc `status`, `agent_id` (agent đích), thời gian | turn_requests |
| `/admin/approvals` | Proposal theo revision: `kind` (effect / assignment / step), trạng thái + `state` (`expired` = pending quá hạn), người duyệt, hạn, decision (người, lựa chọn, thời điểm; không comment). Lọc `kind`, `state`, thời gian | proposals, decisions |
| `/admin/connectors` | MCP server theo binding của Template version hiện hành (origin đã resolve, `server_ref`, có trong danh mục connector (`CAI_MCP_DIRECTORY_FILE`) không, truy cập được không + mã lỗi + thời lượng); origin trong allowlist mà không binding nào dùng liệt kê `not_checked`. Tool: risk tier, remote tool, digest `inputSchema` đã pin, drift, agent đang bind. 50 lời gọi gần nhất từ audit `tool_call` | Template version hiện hành, env, audit_events |
| `/admin/audit` | Tìm audit theo `action` (tên event đầy đủ, hoặc phần sau `:` — `admin.view` khớp `authorization:admin.view`), `actor_id`, `decision` (allow/deny), thời gian | audit_events |
| `/admin/template-versions` | Version: số, template_id, digest, người tạo, lúc tạo, hiện hành | template_versions |
| `/admin/template-versions/diff?from_version=&to_version=` | Diff hai version theo file (layout như export: `template.yaml`, `roles.yaml`, `agents/<id>.yaml`, `skills/<id>.md`, file `fixtures/`/`eval/` so bằng hash, `(tool_manifests)`) và trường; phần tử list định danh theo ID (`roles[reviewer].permissions[0]`). **Chỉ đường dẫn + loại thay đổi (added/removed/changed), không giá trị** (instructions/fixture là nội dung cần `agent.read`/`source.read`). Version không có trong org → 404 | template_versions |

- Phân trang theo quy ước chung (mặc định 50, tối đa 100, cursor gắn với loại list + org); mới nhất trước theo `created_seq` (Template: `version`), không theo `created_at`. Migration **0020** thêm `created_seq` (identity) + index `(org_id, created_seq)` cho `runs`, `proposals` (row cũ đánh số theo `created_at`) và `audit_events` (append-only, identity gán thẳng khi thêm cột).
- Không trả: objective, message, output, payload/canonical payload, comment decision, nội dung evidence/kết quả tool, args thô, giá trị Template, URL MCP đầy đủ (chỉ origin), credential.

### Kiểm tra connector

`backend/integrations/mcp_probe.py` (`ConnectorProbe`): mỗi `(server_ref, auth_ref)` của binding `mcp` một lần kiểm khi mở tab, đi đúng egress guard của Spec 012 §4 (`resolve_server`: URL từ env, allowlist, HTTPS/loopback chỉ local|test; `check_egress`: chặn địa chỉ nội bộ; transport cùng origin + trần byte), chỉ `initialize` + `tools/list`, không `tools/call`. Timeout `min(CAI_MCP_TIMEOUT_SECONDS, 5 s)`, cache kết quả 30 s trong process (Project Lead duyệt 26/09/2026; hằng số `PROBE_TIMEOUT_SECONDS`, `PROBE_CACHE_SECONDS`, không có env). Trạng thái: `reachable`, `unreachable` (`unavailable`/`timeout`/`protocol_error`/`response_too_large`), `blocked` (`not_allowed`/`egress_blocked`), `misconfigured` (`config_error`/`credential_missing`). Server tắt không làm hỏng trang (200, trạng thái `unreachable`, drift `unknown`). Drift so như gate lúc chạy: `origin_changed`, `tool_missing`, `schema_changed` (digest `inputSchema`), `destructive_hint`; thiếu manifest → `not_pinned`.

### Chỗ nối LangSmith (Spec 013 §4)

- `trace_id` của run = `trace_id_for(run_id)` (Spec 038: UUID suy tất định từ `run_id`; run gốc = trace id LangSmith; không bảng/cột mới). `CAI_TRACE_URL_TEMPLATE` (mặc định rỗng): URL http(s) chứa `{trace_id}` (giá trị được URL-encode); có giá trị thì mỗi run trong dashboard có link "Mở trace"; sai dạng → API 503 `unavailable`, không echo giá trị.
- `CAI_TRACING_ENABLED` (mặc định `false`, nhận `true|false|1|0`): `false` = không gửi gì ra ngoài; API (`create_app`) và worker (`runner.main`) gọi `apply_tracing_policy()` ép `LANGSMITH_TRACING`, `LANGSMITH_TRACING_V2`, `LANGCHAIN_TRACING_V2`, `LANGCHAIN_TRACING` về `false` vì `langsmith` có sẵn qua dependency bắc cầu của LangGraph. Spec 038 (§31) bật được `true` ở `local`/`test`/`demo`; tracing tự động của LangChain vẫn luôn bị ép tắt.

### FE

Mục sidebar "Quản trị" (`/admin`) chỉ hiện khi `GET /admin/overview` trả 200 cho danh tính hiện tại (`useAdminAccess`, `components/workspace/AdminView.tsx`); vào `/admin` trực tiếp khi không có quyền thì thấy lỗi 403. Tab Tổng quan chia hai nhóm theo quy tắc đếm ở trên: "Hiện tại" (run đang chạy/chờ, phê duyệt đang chờ) và "24 giờ gần nhất" (run lỗi, phê duyệt hết hạn, dead letter, lỗi tool call; ghi mốc `window_start`). Sáu tab: Tổng quan, Runs & hàng đợi, Phê duyệt, Kết nối (MCP), Audit, Template; bảng/bộ lọc (`Dropdown`)/"Tải thêm" theo khung hiện có, i18n vi/en (`admin.*`).

### Test

`tests/unit/test_admin_dashboard.py` (registry, grant chỉ cho `org-admin` trên org mình, validate `org:`, tracing, diff không lộ giá trị, luật drift, probe qua fixture MCP server + cache + egress guard), `tests/integration/test_admin_dashboard.py` (HTTP + PostgreSQL: admin hai org 200, user thường/không role 403 + audit deny, admin org khác không thấy dữ liệu, mỗi endpoint, phân trang/cursor, link trace bật/tắt, connector reachable/unreachable/blocked/drift, lời gọi gần đây), `test_migrations::test_0020_*`, route-coverage (`tests/route_authorization.py`). FE: `AdminView.test.tsx`. E2E: `tests/e2e/admin-dashboard.spec.ts` (admin → tổng quan → kết nối → audit; người thường không thấy mục).

### Giới hạn

- Cửa sổ sự kiện của tổng quan cố định 24 giờ (không chọn được). Run lỗi và dead letter lấy `updated_at` làm thời điểm xảy ra (`failed` là trạng thái kết thúc nên không đổi sau đó). Proposal hết hạn là pending quá `expires_at` (platform không đổi status sang `expired`); hết hạn trước cửa sổ thì không còn đếm ở tổng quan nhưng vẫn lọc được ở tab Phê duyệt (`state=expired`).
- Audit tìm theo khớp chính xác (event đầy đủ hoặc phần sau `:`), không full-text; mỗi lần mở dashboard ghi thêm dòng audit `authorization:admin.view` (FE thử `overview` mỗi lần đổi danh tính).
- Cache kiểm tra connector theo process API (nhiều process → mỗi process kiểm riêng). Origin trong allowlist mà không binding nào dùng không được kiểm (không biết đường dẫn MCP).
- Diff Template chỉ nêu đường dẫn trường; muốn xem giá trị phải có quyền thường (export/config editor).
- Chưa có usage/cost, latency theo model trên dashboard cAI (tracing LangSmith: §31).

## 16. Graph agent hợp nhất (Spec 015)

[Spec 015](../specs/015-unified-agent-graph.md), Project Lead chốt Q15.1–Q15.15 ngày 26/09/2026. Không còn phân biệt coordinator/specialist: mọi agent chạy trên **một graph** (`build_agent_graph`, `backend/harness/coordination/graphs.py`), port tool/nguồn inject theo binding của agent; `Coordinator` (`orchestrator.py`) đẩy mọi run (gốc hay con) bằng graph của agent của chính run đó. Giữ envelope `_Decision` (không dùng native function calling, Q15.8).

### Vòng lặp

| Outcome (`outcome_kind`) | Ý nghĩa trong spec | Node |
| --- | --- | --- |
| `tool_request`, `tool_call` | gọi tool built-in / tool connector | `run_tool` (gate corpus nhạy cảm, `tool.execute`) → lượt model kế tiếp |
| `delegate` | giao việc cho agent và/hoặc người, nhiều đích một lượt | `await_children` (child run / human task song song, cơ chế §6) → `synthesize` |
| `human_request` + `wait_reason: approval` + `proposal` | `propose_effect` | `record_proposal` → duyệt → `apply_effect` |
| `human_request` + `wait_reason: input` | `ask` | `await_input` → lượt model kế tiếp |
| `step_approval` | xin duyệt một bước (§12) | `await_step_decision` |
| `final` | trả kết quả | `complete` |

Tên outcome giữ nguyên wire format hiện có (`human_request` là `propose_effect`/`ask` của spec) để không đổi structured output, kịch bản E2E và checkpoint JSON ngoài phần graph. Phase của lượt model: `act` (lượt thường: đầu run, sau kết quả tool, sau khi requester trả lời), `synthesize` (ngay sau khi đủ kết quả delegate), `revise`, `repair`, `step_decided`; không còn `plan`.

- **Delegate (Q15.1–Q15.3, Q15.9):** context có `delegates` = agent khai trong `delegates` của agent **và** requester còn `agent.execute` trên agent đó (`DelegateContextModel`, `backend/harness/runtime/delegate_context.py`), kèm mô tả lấy từ `responsibilities`. Orchestrator vẫn kiểm lại khi ghi assignment (target phải nằm trong `delegates`, không vòng theo tổ tiên, scope con = `narrow_child_scope`). Con chỉ nhận `objective` do cha viết + requester + scope thu hẹp, `history` rỗng.
- **Kết quả con (Q15.12):** `ChildResult` mang `summary`, `citations` (source ID con cite trong report/kết quả cuối, **lọc về ID thật sự được trả về trong cây của con**) và evidence thô của cả nhánh (kết quả tool của chính run con, corpus `full_context` nạp đầu run, và của mọi nhánh bên dưới). Evidence rule ở cha chấp nhận source ID có trong evidence của cây, từ chối ID không được trả về trong cây. Không còn `support_requested`/`support_request` hay nhánh relay `supervisor_agent_id`/`relay_child_result` (Q15.15).
- **Effect (Q15.5):** agent nào khai `effects` thì đề xuất được, ở mọi cấp; luồng candidate/duyệt/`waiting_access`/revise giữ nguyên. Run con chờ duyệt: run cha `waiting_children`.
- **Investigate gate (Q15.10):** chỉ run gốc (`is_root` + `investigate_gate` trong state của run gốc).
- **Evidence rule (Q15.11):** kiểm ở agent đề xuất effect (mọi cấp); report cuối chỉ kiểm ở run gốc, và mọi run gốc (kể cả agent không có delegate chat trực tiếp) đều bị kiểm.
- **Step approval và gate corpus nhạy cảm:** áp ở mọi agent.
- **Hiển thị trong hội thoại:** như coordinator con trước đây, run con công bố wait (input/access/approval) và kết quả cuối vào conversation (`publish_to_conversation`); history lượt sau vẫn lọc theo agent. Từ Spec 037 (§33) kết quả cuối của run con chỉ hiện trong trao đổi giữa agent (`messages.thread_id`), vẫn là message của hội thoại nên history không đổi.

### Budget cả cây (Q15.13)

`CAI_RUN_MAX_MODEL_STEPS` giữ theo run; `CAI_RUN_TREE_MAX_MODEL_STEPS` (mặc định 48) giới hạn tổng lượt model của run gốc và mọi run bên dưới. Bộ đếm bền `run_tree_budgets` (migration **0021**, một dòng theo run gốc, tăng nguyên tử có điều kiện nên nhánh song song không vượt trần; `PgTreeBudget` trong `backend/persistence/run_configs.py`). Hết budget: lượt model không được gọi, run `failed` với `tree_budget_exceeded`; orchestrator đánh dấu `failed` cùng mã mọi run chưa kết thúc trong cây (CAS theo status; human task do các run đó giao bị hủy như khi run cha dừng) nên request gốc được giải phóng. **Spec 036 thay hành vi này** bằng kết thúc mềm có dự trữ cho run gốc (§30); đường dừng cả cây chỉ còn cho checkpoint cũ mang mã lỗi cũ.

### Pin phiên bản graph (Q15.7, Q15.14)

`RuntimeSnapshot.graph_version` (hằng `GRAPH_VERSION` trong `backend/agents/snapshot.py`: 2 = graph hợp nhất, 3 = thêm node tranh luận của Spec 019 §20; snapshot thiếu field coi như 1). Checkpoint resume theo tên node nên run pin phiên bản khác không chạy tiếp: `load_snapshot`/`family` raise `GraphVersionRetired`, worker kết thúc run với `graph_version_retired` khi có decision/reply/kết quả human task; mỗi vòng worker còn quét run gốc chưa kết thúc pin phiên bản cũ (`Worker.retire_graph_versions`, bước "retire graph versions" của `runner.py`): đóng cả cây, request `failed` cùng mã, audit `worker.graph_version_retired`, notification `request.failed` cho requester. Đổi cấu trúc graph (tên node, cạnh) sau này phải tăng `GRAPH_VERSION`.

### API và FE

API/SSE không thêm route hay event. Trường `delegation_role` bị bỏ khỏi `AgentSummary`, `AgentConfigurationView`, `CreateConfigurationRevisionCommand`, `AgentConfigurationRevisionView`, `AgentDetailsView`, `TemplateAgentView` (contract `contracts/openapi.json`, FE `schema.d.ts` sinh lại). Config editor không còn luật "tool chỉ cho specialist không delegate"; validator Template chặn vòng/độ sâu. FE: màn Tác tử liệt kê một danh sách agent (không nhóm Coordinator/Specialist), bỏ ô "Vai trò điều phối"; sơ đồ phân cấp đọc cấu hình của mọi agent để lấy quan hệ giao việc; agent đích mặc định là agent đầu tiên không báo cáo cho ai trong danh bạ.

### Test

`tests/unit/test_unified_graph.py` (citation của con, evidence report ở run gốc, agent không delegate chat trực tiếp bị kiểm, cổng điều tra chỉ ở gốc, budget cây), `test_harness_topology` (một graph cho mọi agent, agent vừa gọi tool vừa delegate), `test_followup_delegation` (effect do run con đề xuất đi đúng luồng duyệt, lỗi của con là dữ liệu cho cha), `test_template_loader` (format 1 bị từ chối, độ sâu, vòng, tham chiếu sai), `tests/integration/test_unified_graph_flow.py` (Template test mới: agent có tool giao việc tiếp trong cùng run, scope con hẹp dần, budget cây bền), `test_run_config_pinning` (`graph_version_retired` khi resume và khi quét).

### Giới hạn

- Budget cây đếm cả lượt bị cắt giữa chừng (crash): đếm dư, không đếm thiếu.
- Run con kết thúc sau khi cây đã bị dừng vẫn có thể ghi trạng thái cuối của chính nó (không ghi đè run cha đã `failed`).
- Delegate hai chiều/vòng ngoài phạm vi. Debate nhiều vòng có moderator: Spec 019 (§20).

## 17. Tạo và tắt/bật agent qua platform (Spec 014)

[Spec 014](../specs/014-agent-create-disable.md), Project Lead chốt Q1–Q10 ngày 26/09/2026, xây trên graph hợp nhất (§16). Chạy ở mọi môi trường theo quyền + audit (Spec 112 §9). Không có xóa agent.

### Quyền

- `Action.AGENT_CREATE` (`agent.create`, kind `effect`, `ResourceType.AGENT`, `resource_id` = org ID) cấp qua `roles.yaml`: `{action: agent.create, resource: org:<org_id>}`. Template mẫu: `ops-manager` (`_sample`), `desk-manager` (`_sample_b`); `org-admin` không có.
- Tắt/bật cần `agent.configure` trên agent (admin; người giám sát gửi yêu cầu, Spec 058 §12).

### API (`backend/api/v1.py`, service `backend/task_services/agent_lifecycle.py`)

| Route | Nội dung |
| --- | --- |
| `GET /agents/creation-options` | Cần `agent.create`. Trả `template_version`, `supervisor_roles` (role của chính người gọi), catalog model + `default_model_ref` (`model-specialist`), và **chỉ** tool/corpus/delegate/effect/agent cha người gọi đang được gắn, cùng catalog skill. FE dùng 200/403 để hiện/ẩn nút "Tạo agent" |
| `POST /agents` | `CreateAgentCommand` (`expected_template_version`, `member_id`, `display_name`, `position`, `responsibilities`, `instructions`, `model_ref`, `supervisor_role`, `tools`, `corpora`, `skills`, `delegates`, `effects`, `reports_to`) → 201 `AgentLifecycleReceipt` (`agent_id`, `template_version`, `disabled`, `revision`) |
| `POST /agents/{agent_id}/status` | `SetAgentStatusCommand` (`expected_template_version`, `disabled`) → `AgentLifecycleReceipt` |

`AgentSummary`, `AgentConfigurationView`, `AgentConfigurationRevisionView` có thêm `disabled`; `AgentConfigurationView` có `template_version` (body tắt/bật gửi lại). Idempotency-Key bắt buộc; cùng key + payload trả lại kết quả cũ, khác payload → 409 (lưu ở `agent_config_revisions` như config editor: tạo = revision 0, mỗi lần tắt/bật tăng revision của agent). `expected_template_version` khác version hiện hành → 409. `member_id` trùng principal đã có (mọi org) → 409. Validator Template áp nguyên (tham chiếu, vòng, độ sâu, skill đủ tool, cap) → 422 `invalid_configuration`.

### Tạo agent (không tăng quyền)

- Người tạo chỉ gắn được thứ mình có; thiếu → 403 với lý do trong message: `supervisor_role_not_held:<role>`, `tool_not_held:<tool>` (Spec 016 Q9e'': người tạo có `agent.execute` trên ít nhất một agent đang bật có tool đó trong `tools`, áp cho `metrics_query` và tool connector; tool chưa agent nào có — ví dụ vừa bật ở trang Kết nối — chỉ gắn được qua editor agent; `knowledge_search` chỉ khi gắn kèm ít nhất một corpus `indexed` người tạo có `knowledge.retrieve`), `corpus_not_held:<corpus>` (`knowledge.retrieve`), `delegate_not_held:<agent>` (`agent.execute`), `effect_not_held:<effect>` (`task.create` + `notification.create` tới **mọi** member đang giữ role nhận, và role có ít nhất một member; approval rule như `assign_to_role` không tính là thiếu quyền vì vẫn áp khi giao việc thật), `parent_not_configurable:<agent>` (`reports_to` cần `agent.configure` trên cha). ID không có trong Template để validator báo 422.
- Version mới: agent mới (principal agent `active`, profile với người giám sát = người tạo, `reports_to` như body), `agent.execute` trên agent mới thêm vào `supervisor_role` (ngoại lệ có chủ ý của Q3a), `reports_to` = X thì agent mới được thêm vào `delegates` của X. Member/role giữ như version gốc. Audit `agent.created`.

### Tắt / bật

- Field `disabled` (mặc định `false`) trong `agents/<id>.yaml`, áp cho mọi agent (kể cả agent do Template author viết); `AgentConfig.disabled` vào snapshot. Tạo Template version mới, audit `agent.disabled` / `agent.enabled`. Principal agent giữ `active` (agent vẫn nằm trong `delegates` của cha).
- Hệ quả: `POST /conversations`, `POST /conversations/{id}/messages` và trigger tay routine tới agent bị tắt → 409 `agent_disabled`; request đã xếp hàng trước khi tắt → worker kết thúc request (`Processed.reason = agent_disabled`, audit `worker.request_skipped`); routine đến hạn nhắm agent bị tắt → occurrence `skipped`, audit `routine.skipped` (`reason_code = agent_disabled`); run đang chạy tiếp tục theo version đã pin; agent bị tắt (theo snapshot đã pin **hoặc** Template hiện hành, fail closed) bị ẩn khỏi `delegates` của context và orchestrator từ chối assignment tới nó; không lan xuống agent nó delegate. Bật lại → hoạt động như cũ.

### FE

Màn Tác tử: nút "Tạo agent" chỉ khi `creation-options` trả 200; form (`AgentCreateForm.tsx`) chỉ liệt kê lựa chọn API trả. Danh sách agent có nhãn "Đã tắt"; editor có nút "Tắt agent"/"Bật lại agent", agent bị tắt hiện cảnh báo và "Mở chat thử" bị khóa. i18n vi/en (`agents.*`).

### Test

`tests/unit/test_agent_lifecycle_rules.py` (registry, grant chỉ cho `ops-manager`/`desk-manager` trên org mình, validate `org:`, cờ `disabled`, ẩn delegate bị tắt), `tests/integration/test_agent_lifecycle.py` (options theo quyền, 403 role khác/không role/`org-admin`, tạo → version mới + audit + idempotency + 409, chống leo quyền có lý do, `production`, tắt/bật: request mới 409, run đang chạy xong, cha không thấy delegate, bật lại, request đã xếp hàng và routine bị bỏ qua + audit), route-coverage, `AgentsView.test.tsx`, E2E `tests/e2e/agent-lifecycle.spec.ts` (tạo agent → chat → tắt → chat bị từ chối).

### Giới hạn

- Agent tạo qua platform chỉ nằm trong DB (Template version); seed lại từ thư mục bằng `--force-new-version` sẽ bỏ agent đó (principal bị `disabled`), như mọi sửa đổi qua config editor. Muốn giữ thì export trước.
- Kiểm quyền để dựng options/kiểm leo quyền ghi một dòng audit `authorization:*` cho mỗi mục được xét.
- Chưa có xóa agent, sửa role/người/effect/corpus/tool binding của Template qua UI.

## 18. Google Drive/Sheets qua MCP và danh mục connector (Spec 016)

[Spec 016](../specs/016-google-workspace-mcp-and-connector-directory.md), Project Lead chốt Q1–Q9f. Agent đọc Drive/Sheets lúc chạy (chiến lược `live`) qua connector `mcp` sẵn có, không sửa core; admin org bật/tắt connector trong danh mục của deployment. Chạy ở mọi môi trường theo quyền + audit (Spec 112 §9). Hướng dẫn service account: [google-drive-mcp-setup](../guides/google-drive-mcp-setup.md).

### MCP server Google (`tools/mcp_google/`)

- `server.py`: MCP SDK như fixture (Streamable HTTP stateless, JSON response), chỉ loopback, cổng mặc định 8766 (`npm run mcp:google`). Không import backend cAI; `google_backend.py` gọi Drive v3/Sheets v4 bằng `urllib`, ký JWT service account bằng `pyjwt[crypto]` (có sẵn qua dependency của MCP SDK, không thêm dependency).
- Credential: từ Spec 018 mặc định là OAuth của org (mục dưới); service account `CAI_GOOGLE_SA_KEY_FILE` (file key ngoài repo) là cách phụ. Mọi credential là env của **server** (shell hoặc `.local/mcp_google/server.env`); server không đọc `.env` của cAI, credential không đi qua API/worker. Scope `drive.readonly` + `spreadsheets.readonly`.
- Tool chỉ đọc (`readOnlyHint: true`), `inputSchema` phẳng không `default` (tập con `payload_schema`): `drive_search(query, max_results ≤ 25)`, `drive_read(file_id)` (Docs → text, Sheets → giá trị ≤ 10 sheet, `text/*` → nội dung; loại khác → `isError` `{"error": {"code": "unsupported_file_type"}}`), `sheets_read(spreadsheet_id, range)`. Lỗi khác: `not_found` (không thấy hoặc chưa share), `invalid_argument`, `google_error`. Tool ghi của Spec 023: §23.
- Kết quả JSON có `source_id` ổn định (`gdrive:<file_id>@<modified_time>`, Sheets `gsheets:<id>@<modified_time>#<range>`); trần 6000 ký tự, 500 ô, 25 file (hằng số), vượt thì cắt và `truncated: true`. cAI vẫn coi kết quả là dữ liệu không tin cậy và cắt thêm theo `CAI_MCP_MAX_OUTPUT_CHARS` (§14).
- Chế độ fake (`--fake` hoặc `CAI_GOOGLE_MCP_FAKE=1`): dữ liệu tổng hợp `tools/mcp_google/fixtures/drive.json` + OAuth giả (Spec 018), dùng cho pytest (thread cổng trống), E2E (`CAI_E2E_GOOGLE_PORT`, mặc định 8766) và dev không có Google. Test/E2E không gọi Google.
- `npm run dev:all` chạy thêm `mcp:google` khi có `CAI_GOOGLE_MCP_SHARED_TOKEN` (shell, file env của server hoặc `.env`) và một chế độ (`CAI_GOOGLE_MCP_CLIENT_ID`, `CAI_GOOGLE_SA_KEY_FILE` hoặc `CAI_GOOGLE_MCP_FAKE=1`); thiếu thì bỏ qua kèm cảnh báo; `--no-google` bỏ hẳn.

### Danh mục connector (`backend/integrations/mcp_directory.py`)

- File YAML theo môi trường, đường dẫn `CAI_MCP_DIRECTORY_FILE` (tương đối tính từ gốc repo; đọc lại khi file đổi). Mỗi mục: `connector_id` (`^[a-z][a-z0-9-]{0,62}$`, duy nhất), `name`, `description`, `url` (http(s), không userinfo/query/fragment), `auth_ref` tùy chọn (`env:NAME`, bearer token), `risk_tier` (`R`/`RX`, mặc định `RX`, ghi vào binding khi bật), `org_oauth` (Spec 018, mặc định `false`; `true` bắt buộc có `auth_ref`), `internal` (Spec 130 §9.7, mặc định `false`: endpoint trong mạng riêng của deployment, được trỏ tới địa chỉ nội bộ và dùng `http`; chỉ áp cho origin không có mục thường nào dùng chung). Field lạ bị từ chối. Local: `configs/environments/local/mcp-directory.yaml` (servicedesk 8765; google-workspace 8766 với `auth_ref: env:CAI_GOOGLE_MCP_SHARED_TOKEN`, `org_oauth: true`).
- Danh mục **thay `CAI_MCP_ALLOWED_SERVERS`**: origin được phép = origin các mục; không đặt biến = không server nào được phép. Egress guard của Spec 012 giữ nguyên.
- `McpParams.server_ref` nhận thêm `directory:<connector_id>` (URL lấy từ danh mục lúc discover/gọi; mục không có → `not_allowed`). Binding `env:NAME` cũ vẫn chạy nếu origin nằm trong danh mục.

### Bật / tắt (`backend/api/connectors.py`, service `backend/task_services/connectors.py`)

Quyền: `Action.CONNECTOR_MANAGE` (`connector.manage`, kind `effect`, `ResourceType.CONNECTOR`, `resource_id` = org ID), khai `{action: connector.manage, resource: org:<org_id>}`; Template mẫu cấp cho `org-admin`. Mọi route gọi `PlatformServices.authorize` trước khi tra danh mục (route-coverage: 403 cho member không role).

| Route | Nội dung |
| --- | --- |
| `GET /connectors` | Danh mục + trạng thái cho org: `enabled` (có binding thuộc mục trong Template hiện hành), tool đã bật + agent đang bind, `reachability` (kiểm `initialize` + `tools/list` qua egress guard, cache 30 giây như §15), `origin` (không URL đầy đủ, không credential). FE dùng 200/403 để hiện/ẩn mục "Kết nối" |
| `GET /connectors/{id}/tools` | Xem trước: `initialize` + `tools/list` (không gọi tool); mỗi tool: `tool_id` sẽ dùng (tên server viết thường, ký tự khác `[a-z0-9_]` → `_`), `bindable` + `reason` (`destructive_hint`, `unsupported_schema`, `tool_id_invalid`, `tool_id_conflict`), `manifest_digest` của danh sách. Mục không có trong danh mục → 404; lỗi kết nối → 503 `connector_unreachable`, bị chặn → 422 `connector_not_allowed` |
| `POST /connectors/{id}/enable` | `EnableConnectorCommand` (`expected_template_version`, `manifest_digest`, `tools` = tên tool phía server) → discover lại; digest khác bản đã xem → 409; connector đã bật → 409; tool không có/không bind được → 422. Template version mới: binding `mcp` (`server_ref: directory:<id>`, `remote_tool`, `risk_tier` của mục, `auth_ref` nếu mục khai) + manifest đã pin (tính vào digest); validator Template áp nguyên; audit `connector.enabled` (`resource_type = connector`, `target_origin`) |
| `POST /connectors/{id}/disable` | `DisableConnectorCommand` (`expected_template_version`) → Template version mới gỡ binding + manifest thuộc connector và gỡ các tool đó khỏi mọi agent (`removed_from_agents`); chưa bật → 409; skill/evidence rule còn cần tool → 422 từ validator (không tự sửa); audit `connector.disabled` |

Binding thuộc một mục khi `server_ref = directory:<id>` hoặc (binding `env:`) manifest đã pin có origin trùng origin của mục — nên `ticket_lookup` viết tay của `_sample_b` hiện là "đã kết nối" với mục `servicedesk` và ngắt được. Idempotency-Key bắt buộc (bảng `idempotency_keys`, operation `connector.enable`/`connector.disable`): cùng key + payload trả lại kết quả cũ, khác payload → 409. Bật một lần là bền (Template version trong DB), còn hiệu lực qua khởi động lại API/worker. Run đang chạy giữ Template version đã pin, nhưng quyền không pin theo run (§3): sau khi tắt, tool không còn binding hiện hành nên model của run đó không thấy tool nữa và run vẫn kết thúc bình thường.

Gắn tool vào agent: editor agent hiện có (`tool_options` liệt kê mọi tool của `tools.yaml`) hoặc form tạo agent (Spec 014, chỉ tool người tạo đã dùng được qua một agent đang bật — Q9e'').

### Quyền dùng tool (Q9e, Q9e')

- Bỏ grant tool theo role phía requester: requester dùng được tool T trong run khi có `agent.execute` trên agent của run gốc và T bind cho agent gọi nó trong chuỗi delegate (grant `agent_tool:<agent>` sinh từ `agent.execute`, §3). Gate `tool.execute` vẫn chạy mỗi lần gọi: binding của chính agent, requester ∩ agent ∩ scope, egress, drift, audit `tool_call` (§14). Áp cho mọi tool, kể cả `metrics_query`; corpus giữ `readers` / `knowledge.retrieve`.
- `roles.yaml` khai `tool.execute` → lỗi validate; `source.read` trên `tool:<id>` vẫn khai được để đọc kết quả được trích (Template mẫu giữ cho `reviewer` của `_sample`, người nhận task có số liệu `metrics_query`). `_sample`/`_sample_b` bỏ grant tool của `ops-manager`/`desk-manager`.
- Hệ quả cần biết: người giám sát gắn tool cho agent qua editor là cho mọi người chạy được agent đó (hoặc agent giao việc cho nó) dùng tool; service account Google thấy gì thì những người đó thấy nấy.

### FE

Trang "Kết nối" (`/connections`, `ConnectionsView.tsx`): chỉ hiện khi `GET /connectors` trả 200; thẻ mỗi mục (tên, mô tả, origin, rủi ro, đã kết nối/chưa, truy cập được/không/bị chặn, tool + agent đang bind), nút **Kết nối** (hộp thoại xem trước tool, tool không bind được bị khóa kèm lý do, bỏ chọn được) và **Ngắt kết nối** (xác nhận). Cảnh báo tài khoản chung của org. i18n vi/en (`connections.*`, `nav.connections`).

### Test

`tests/unit/test_mcp_google.py` (fake qua MCP + egress guard của cAI: đúng ba tool chỉ đọc, source ID, trần/`truncated`, `unsupported_file_type`, `not_found`, `invalid_argument`; backend Google thật với HTTP giả: JWT RS256 đúng scope chỉ đọc, cache token, escape query, map lỗi — không gọi mạng), `tests/unit/test_connector_directory.py` (danh mục, `directory:` ref, `connector.manage` chỉ `org-admin`, quyền dùng tool theo `agent.execute`, mẫu không còn grant tool), `tests/integration/test_connectors.py` (403 người không có quyền, 404 ngoài danh mục, xem trước, bật → version + binding + digest + audit + idempotency + 409, bền sau khi dựng lại app, gắn tool qua editor → chat → citation + source viewer, người không có `agent.execute` bị chặn, server tắt → lỗi có cấu trúc + trang báo không truy cập được, tắt → gỡ binding và tool khỏi agent, run đang chạy xong, `production`), `tests/integration/test_agent_lifecycle.py` (Q9e''), `ConnectionsView.test.tsx`, E2E `tests/e2e/connections.spec.ts`.

### Giới hạn

- Chưa thử với Google thật (acceptance 10 là bước thủ công, xem hướng dẫn). Không có tool ghi, OAuth theo người dùng, domain-wide delegation; không đọc PDF/ảnh/Office nhị phân.
- ~~MCP server Google không yêu cầu xác thực từ client~~: đã đóng ở Spec 018 (bearer token chia sẻ bắt buộc). Triển khai ngoài máy dev vẫn cần HTTPS phía trước server.
- Citation: kết quả tool do chính run gốc gọi không vào `source_refs` của message (như §14, evidence chỉ đi theo lineage kết quả con); luồng mẫu và E2E cho agent con gọi tool, agent cha cite.
- Bật chọn tool một lần; muốn thêm/bớt tool của connector đang bật thì ngắt rồi bật lại. Trạng thái "truy cập được" cache 30 giây.
- Tool ID lấy theo tên tool phía server; trùng tool đã có trong Template thì không bind được (`tool_id_conflict`), chưa có tiền tố theo connector.

### Kết nối Google bằng OAuth của org (Spec 018)

[Spec 018](../specs/018-google-connector-org-oauth.md), Project Lead chốt Q1–Q6. Admin kết nối Google như các agent platform: trang Kết nối → **Kết nối** → màn đăng nhập Google → **Cho phép** → xong. Cả org dùng **một** tài khoản Google (khuyến nghị tài khoản riêng cho agent); refresh token nằm phía MCP server, cAI không giữ credential Google. Hướng dẫn tạo OAuth client (External, Testing): [google-drive-mcp-setup](../guides/google-drive-mcp-setup.md).

**Server (`tools/mcp_google/server.py`, `oauth.py`).** Chế độ `--auth` / `CAI_GOOGLE_MCP_AUTH`: `oauth` (mặc định), `service_account` (tự chọn khi chỉ có `CAI_GOOGLE_SA_KEY_FILE`, giữ hành vi Spec 016), `fake` (`--fake`, `CAI_GOOGLE_MCP_FAKE=1`).

- Bearer: mọi request (MCP + quản trị) phải có `Authorization: Bearer <CAI_GOOGLE_MCP_SHARED_TOKEN>` (so sánh hằng thời gian), thiếu/sai → 401; server không khởi động khi thiếu token. Ngoại lệ: `GET /oauth/callback` (Google gọi qua trình duyệt) và `GET /oauth/fake-consent` (chỉ fake).
- Org: cAI gửi `X-Cai-Org-Id` ở mọi lời gọi (`mcp_client.resolve_server(org_id=...)`: gateway lấy org của Template, probe/discover/trang Kết nối lấy org của người gọi); server chọn token theo org, header sai dạng → 400. Org chưa kết nối (hoặc không có header) → tool trả `isError` `google_not_connected`; org này không dùng được token org kia.
- Quản trị (bearer + org): `POST /admin/oauth/start {return_hint}` → `authorization_url` (Google, `access_type=offline`, `prompt=consent`, PKCE S256, `state` ngẫu nhiên dùng một lần, hết hạn 10 phút, tối đa 200 phiên chờ); `GET /admin/oauth/status` → `not_connected | connected | reauth_required` + email; `POST /admin/oauth/disconnect` → thu hồi refresh token ở `oauth2.googleapis.com/revoke` rồi xóa bản ghi của org. Chế độ service account: status `connected` + email service account, start/disconnect → 409 `oauth_not_enabled`.
- Callback: `state` không có/đã dùng/hết hạn → 400 (trang HTML, không đổi gì). Đổi code (kèm `code_verifier`) lấy token; thiếu quyền Drive/Sheets (người dùng bỏ tick) → thu hồi ngay, không lưu (`insufficient_scope`); email lấy từ `id_token` nhận trực tiếp từ token endpoint qua TLS. Xong → 303 về `CAI_GOOGLE_MCP_RETURN_URL` (mặc định `http://localhost:5173/connections`) với `connector=<return_hint>&oauth=connected|denied|error[&reason=<mã>]`. Kết nối lại thay tài khoản cũ và thu hồi refresh token cũ.
- Lưu token: `EncryptedFileTokenStore` — file Fernet (`cryptography`, có sẵn trong môi trường backend, không thêm dependency) `CAI_GOOGLE_MCP_STORE_FILE` (mặc định `.local/mcp_google/tokens.enc`, gitignored), khóa `CAI_GOOGLE_MCP_STORE_KEY`; ghi nguyên tử; sai khóa → server từ chối khởi động. Fake: token trong bộ nhớ. Access token cache trong bộ nhớ theo org, làm mới từ refresh token trước hạn 120 giây. Google trả `invalid_grant` (hết 7 ngày ở Testing, bị thu hồi) → xóa refresh token, giữ email, trạng thái `reauth_required`, tool trả `google_reauth_required`. Token không vào log, lỗi, kết quả tool.
- Biến server đọc từ shell rồi file env riêng `.local/mcp_google/server.env` (`--env-file`, `CAI_GOOGLE_MCP_ENV_FILE`); không đọc `.env` của cAI.

**cAI.** Mục danh mục `org_oauth: true` dùng giao thức quản trị trên (`backend/integrations/mcp_account.py`: cùng egress guard của Spec 012, không theo redirect, timeout 5 giây, trần 64 KB; authorization URL phải HTTPS hoặc cùng origin với server).

| Route / thay đổi | Nội dung |
| --- | --- |
| `GET /connectors` | Mục `org_oauth` có `account`: `{status: not_connected \| connected \| reauth_required \| unavailable, email, error_code}` (hỏi server mỗi lần, không cache); mục khác `account: null` |
| `POST /connectors/{id}/account-link` | `connector.manage` (authorize trước khi tra danh mục; route-coverage 403) → `{connector_id, authorization_url}`; mục không `org_oauth` → 422 `connector_oauth_unsupported`; server lỗi → 503/422 như xem trước |
| `POST /connectors/{id}/enable` | Mục `org_oauth` cần tài khoản `connected` (khác → 409 `connector_account_not_connected`); binding mang `auth_ref` của mục; audit thêm `connector.account_linked` (`resource_type = connector_account`, `resource_id` = email, `reason_code` = connector_id; không token) |
| `POST /connectors/{id}/disable` | Mục `org_oauth` (Spec 092 §1): kiểm version trước (sai → 409, không thu hồi), rồi server thu hồi + xóa token; **không** ghi version: binding, manifest, tool của agent và effect giữ nguyên. Receipt: `template_version` hiện hành, `enabled` = còn binding, `tool_ids`/`removed_from_agents` rỗng, `account_unlinked: true`; audit `connector.account_unlinked`. Chưa có tài khoản → 409; server không truy cập được → 503 `connector_unreachable`, không đổi gì. Mục `user_oauth`: thu hồi token của mọi người đã liên kết, cũng không ghi version (không ai liên kết → 409) |
| Gateway | `isError` của server có `{"error": {"code"}}` dạng slug → lỗi `tool_error` kèm mã trong message (ví dụ `google_reauth_required`); audit `tool_call` vẫn `tool_error`; run không chết. Spec 092: `google_not_connected`/`google_reauth_required` trên binding `account: org` thêm limitation cố định `ORG_ACCOUNT_NOTE` (admin bấm Kết nối lại ở Cài đặt › Kết nối; không phải requester thiếu quyền) trước lời server. Spec 137: mã tài khoản (`*_not_connected`, `*_reauth_required`, `insufficient_scope`) trên binding `directory:<id>` → `ToolCallResult.connection_needed` (`connector_id`, tên, `account`, `reason`; không vào view của model) + `CONNECT_CARD_NOTE` (và `USER_ACCOUNT_NOTE` cho `account: user`); graph lưu vào `run_steps.detail`, `GET /runs/{id}/activity` trả `connection_needed` |
| Nhiều tài khoản (Spec 130 §9) | Server theo chuẩn connector: `account` thêm `accounts` (từng tài khoản: `account_id`, `label`, `default`, `status`, `health`, `problems`, `action`, thời điểm) và `health` gộp (xấu nhất); server cũ → một tài khoản `legacy`. Route `GET /connectors/{id}/accounts`, `POST …/accounts/{account_id}/default` (audit `connector.account_default`), `DELETE …/accounts/{account_id}` (audit `connector.account_unlinked`, `resource_id` = account_id), `GET /connectors/{id}/assets?account_id=&kind=`, `POST …/account-link` nhận `{account_id?}` (kết nối lại đúng tài khoản, không còn → 404); bản `/connectors/my/{id}/…` cho tài khoản cá nhân. Ở production mọi route connector chạy theo quyền (bật/tắt từ Spec 112 §9). Gateway: `account_not_connected`/`account_reauth_required` cùng nhóm `ORG_ACCOUNT_NOTE`; `outcome_unknown`/`write_in_progress` của lệnh ghi → effect `unconfirmed`. Drift: server thêm thuộc tính tùy chọn (`account`) không phải drift |
| `GET /connectors` (Spec 092) | Mỗi mục thêm `used_elsewhere`: định nghĩa Template khác org sở hữu (version mới nhất, dựng thử) có binding của connector, mỗi mục `template_id`, `name`, `version`, `agents` (id + tên), `spaces` (tên space đang hoạt động chạy định nghĩa). Space luôn rỗng |

**FE (`ConnectionsView.tsx`).** Thẻ có `account` hiện "Chưa kết nối tài khoản" / "Đã kết nối với <email>" / "Cần kết nối lại" / "Máy chủ không truy cập được" và cảnh báo tài khoản dùng chung (Q3). **Kết nối** khi chưa có tài khoản: hộp thoại cảnh báo → **Tiếp tục đăng nhập** → `account-link` → chuyển trình duyệt. Quay về (`?connector=&oauth=`): thông báo kết quả, xóa tham số khỏi URL, tài khoản đã kết nối mà connector chưa được dùng ở đâu → mở hộp thoại chọn tool. Spec 092: connector **đang được dùng** (`enabled` hoặc `used_elsewhere` khác rỗng) — `connected` có **Kết nối lại** (chỉ đăng nhập) + **Ngắt kết nối**, `not_connected`/`reauth_required` có nút chính **Kết nối**/**Kết nối lại** chỉ đăng nhập; **Thêm tool vào Template này** (hộp thoại chọn tool) chỉ khi Template này chưa bind; mục "Đang dùng ở" liệt kê agent của Template này và từng định nghĩa kèm space. **Ngắt kết nối** nói rõ chỉ ngắt tài khoản (agent giữ tool) kèm nơi đang dùng; connector không có tài khoản giữ câu gỡ tool kèm agent bị gỡ. i18n vi/en (`connections.account.*`, `connections.usedIn.*`). Spec 130: server nhiều tài khoản → `ConnectedAccounts.tsx` liệt kê từng tài khoản (trạng thái bằng chữ, Kết nối lại đúng tài khoản, Cấp quyền ghi, Đặt làm mặc định, Ngắt có xác nhận trong dòng nói rõ cái gì được giữ, Thêm tài khoản; `connections.accounts.*`). Spec 137: `ConnectCard.tsx` dưới câu trả lời của lượt (gom `connection_needed` của cả cây run; tài khoản riêng chỉ người yêu cầu thấy; tổ chức: admin có nút, người khác câu nhờ admin), đăng nhập ở cửa sổ con `cai-connect` (`connectWindow.ts`: trang Kết nối trong cửa sổ đó `postMessage` kết quả cùng origin rồi tự đóng; bị chặn thì đi thẳng trong tab), xong thì "Làm tiếp" gửi agent một câu; `connections.card.*`.

**Test.** `tests/unit/test_mcp_google_oauth.py` (bearer 401 mọi đường trừ callback, header org sai 400, luồng OAuth giả + redirect, state sai/hết hạn/dùng lại/từ chối, cách ly org, `invalid_grant` → `google_reauth_required`, ngắt → thu hồi + xóa, client quản trị của cAI và kiểm URL, chế độ service account, `GoogleOAuthClient` với HTTP giả: PKCE, offline, scope chỉ đọc, thiếu scope → thu hồi, `invalid_grant`, revoke; file token mã hóa không có plaintext, sai khóa; chọn chế độ; file env của server), `tests/unit/test_connector_directory.py` (`org_oauth` cần `auth_ref`, header org), `tests/integration/test_connectors.py` (account-link chỉ admin, bật cần tài khoản, audit email không token, token không ở audit/Template/response, reauth giữ run sống + trang "cần kết nối lại", ngắt thu hồi + xóa và giữ binding, ngắt chỉ tài khoản, server tắt thì 503 không đổi gì; Spec 092: tool giữ trên agent, lời gọi báo chưa kết nối kèm `ORG_ACCOUNT_NOTE`), `tests/integration/test_spaces.py` (`used_elsewhere`), `ConnectionsView.test.tsx`, E2E `tests/e2e/connections.spec.ts` (luồng OAuth giả đầy đủ).

**Giới hạn.** Chưa thử với Google thật (acceptance 10, thủ công theo guide). App Testing: refresh token hết hạn 7 ngày, chỉ test user đăng nhập được. Một tài khoản cho cả org (không OAuth theo người dùng). Phiên đăng nhập (`state`) nằm trong bộ nhớ server: khởi động lại server giữa lúc đăng nhập → callback báo phiên không hợp lệ, bấm Kết nối lại. Callback đi qua `http://127.0.0.1` ở local; ngoài local cần HTTPS cho server và redirect URI tương ứng. Trạng thái tài khoản hỏi server mỗi lần mở trang (không cache). Mất `CAI_GOOGLE_MCP_STORE_KEY` = mọi org phải kết nối lại.

### Server Google trên connector kit (Spec 131)

[Spec 131](../specs/131-google-connector-standard.md), [ADR 025](../decisions/025-google-drive-scope.md). Thay phần server của Spec 018/023/032 ở trên (bearer, tool, `X-Cai-Org-Id`, callback, chế độ giữ nguyên); `oauth.py` và `EncryptedFileTokenStore` đã gỡ.

- **Tài khoản.** `google_accounts.py`: product `google` của `tools/connector_kit` (`GoogleOAuthProvider` trên `StandardOAuth2Provider`: PKCE, offline, `login_hint`, danh tính từ `id_token`, thiếu scope đọc hoặc email → thu hồi và không lưu). `KitWorkspace` lấy access token qua `AccountManager.access(org, subject, account)`; mỗi org/người nhiều tài khoản có nhãn, tài khoản đầu là mặc định. Giao thức quản trị v2 của kit (`/admin/accounts`, `/admin/accounts/default`, `/admin/oauth/forget-org`, trạng thái có `health`), callback `/oauth/callback` và `/oauth/google/callback`.
- **Kho token.** Vault của kit (`CAI_CONNECTOR_VAULT=file|aws|memory`; file `CAI_GOOGLE_MCP_ACCOUNTS_FILE`, khóa `CAI_GOOGLE_MCP_STORE_KEY`). File cũ `CAI_GOOGLE_MCP_STORE_FILE` được nhập một lần khi khởi động (`import_legacy_store`) rồi đổi tên `.imported`. State OAuth niêm phong bằng `CAI_CONNECTOR_STATE_KEY` (chung mọi replica).
- **HTTP.** `GoogleApiBackend` gọi Google qua `KitOpener` → `ProviderClient` (backoff, đọc thử lại qua 5xx, ghi không gửi lại sau timeout, giới hạn tốc độ theo `userRateLimitExceeded`/`rateLimitExceeded`/429). 401 → bỏ access token đã cache của tài khoản đó (`AccountManager.forget_access`), lần sau làm mới; `invalid_grant` → `reauth_required`. Kết quả mỗi lời gọi ghi sức khỏe (`note_ok` / `note_error`).
- **Mã lỗi** theo Spec 130 §4: `account_not_connected` (thay `google_not_connected`, `user_account_not_connected`), `account_reauth_required` (thay `google_reauth_required`), `account_not_found`, `provider_error`, `provider_unavailable`. Corpus Drive giữ mã `google_*` cho trạng thái lần nạp (`ACCOUNT_CODE_ALIASES` trong `knowledge/drive_corpus.py`); gateway, thẻ Kết nối (Spec 137) và thẻ họp đã nhận cả hai họ mã.
- **Chọn tài khoản.** Mọi tool nhận `account` tùy chọn; `google_list_accounts` / `personal_google_list_accounts` liệt kê tài khoản (nhãn, mặc định, sức khỏe, quyền ghi).
- **Sổ chống trùng.** Ledger của kit (`CAI_CONNECTOR_LEDGER_DSN` → PostgreSQL dùng chung, nếu không thì bộ nhớ), khóa theo (product, tài khoản, idempotency key); lỗi chắc chắn không ghi không lưu.
- **Scope** theo hồ sơ `CAI_GOOGLE_DRIVE_SCOPE` (ADR 025): `full` hoặc `picked` (`drive.file` thay `drive.readonly`). Không đặt biến thì `picked` khi server chạy OAuth và có đủ `CAI_GOOGLE_PICKER_API_KEY` + `CAI_GOOGLE_PICKER_APP_ID` (`keys_from_env`, `scope_profile(picker=…)`), không thì `full`. Tài khoản kết nối trước giữ scope đã cấp.
- **Chọn file (Spec 131 §5).** `google_picker.py` (`register_picker`): `POST /admin/picker/start` (bearer, `X-Cai-Org-Id`, `{account_id, subject?, return_hint?, return_path?}`) niêm phong state của kit với `purpose: picker` (`PendingLogin.purpose`; callback OAuth chỉ tiêu state `login`, chỉ nhìn trước rồi mới tiêu) → `{picker_url, expires_in}`. `GET /oauth/google/picker` (công khai, `ConnectorApp.public_paths`) phục vụ trang Picker thật (GIS token client ở trình duyệt, CSP có nonce) hoặc trang giả; `POST /oauth/google/picker/picked` (JSON hoặc form) tiêu state, kiểm từng mục bằng token của server (`picker_source`), thư mục thử liệt kê con (`contents: listed | picked_only`), `PickedStore` ghi `picked` (tối đa 500) và `assets` vào bản ghi tài khoản, rồi 303 / `return_url` về trang Kết nối `?connector=…&picker=picked&count=…&skipped=…&account=…`. Tài sản của tài khoản (`ConnectorApp(assets=…)`, `picked_assets`): `drive_file` / `drive_folder`; `/admin/assets` nhận `subject` để đọc tài sản của tài khoản cá nhân, và chỉ ghi đè bản tài sản cache khi không lọc `kind`. Chế độ fake hồ sơ `picked`: `PickedView` bọc `FakeBackend`.
- **Platform.** Mục danh mục `picker: true` (`McpDirectoryEntry`, cần `org_oauth`/`user_oauth`) → listing có `picker`; `mcp_account.start_picker` gọi `/admin/picker/start`, ánh xạ mã của kit (`account_not_found` → 404, `account_not_connected` / `account_reauth_required` → 409 `connector_account_not_connected`, `picker_not_configured` → 409 `connector_picker_not_configured`). `ConnectorServices.picker_link` / `my_picker_link` (mục không có `picker` → 422 `connector_picker_unsupported`), audit `connector.picker_opened`; route `POST /connectors/{id}/accounts/{account_id}/picker-link`, `POST /connectors/my/{id}/accounts/{account_id}/picker-link`, `GET /connectors/my/{id}/assets`.
- **Web.** `ConnectedAccounts.tsx`: nút **Chọn file cho cAI** trên dòng tài khoản khi `picker` (cửa sổ con `openConnectWindow(url, PICKER_WINDOW)`, kết quả về bằng `postMessage` `result: picked` qua `relayOAuthReturn`; trình duyệt chặn cửa sổ con thì chuyển tab), `pickerNotice` cho thông báo, danh sách mục đã chọn (`AccountAssets`, link chỉ `http(s)`). Danh sách cá nhân (`listMyConnectors`) có `cacheKey` để tải lại không dựng lại cả mục.
- **Fake.** Màn đồng ý giả của kit (một dòng mỗi danh tính, "chỉ quyền đọc", "Từ chối"); `GoogleOAuthSim` là token/revoke endpoint giả sau adapter thật; dữ liệu vẫn là `FakeBackend`.
- **Test.** `test_mcp_google_oauth.py` (luồng kit, nhiều tài khoản, `invalid_grant`, kết nối lại đúng danh tính, `forget-org`, hồ sơ scope, nhập kho cũ, adapter thật trên transport giả), `test_mcp_google_contract.py` (cassette `tools/mcp_google/cassettes/workspace.json`: Drive, Docs export, Sheets đọc/ghi, Calendar đọc/tạo, thu hồi; thử lại 403 rate limit, 401 → làm mới → `invalid_grant`, 5xx; smoke plan trên fake), `test_mcp_google_write.py`, `test_connector_accounts_platform.py` (client v2 trên server Google), các test tích hợp Google; `test_mcp_google_picker.py` (Picker), `test_connector_picker.py` (tích hợp); E2E `connections.spec.ts`, `connect-card.spec.ts`, `connections-picker.spec.ts`. Smoke sống: `tools/mcp_google/smoke.py`, `npm run connectors:smoke -- --connector google-workspace`.

### Server Meta trên connector kit (Spec 132)

[Spec 132](../specs/132-meta-connector.md), [hướng dẫn cài](../guides/meta-connector-setup.md). `tools/mcp_meta` (cổng 8770) là connector thứ hai trên kit: Facebook Page, Instagram chuyên nghiệp và Marketing API, Graph v26.0.

- **Hai product, một server.** `meta-pages` (tool `facebook_*`, `instagram_*`, `meta_pages_*`) và `meta-ads` (`meta_ads_*`). Mục danh mục khai `tool_prefixes`; `connectors.enable` từ chối tool khác họ (422 `connector_family_mismatch`), `check_tool_family` (`integrations/mcp_client.py`) chặn ở pin manifest (`discover_manifest`), lời gọi và bản xem trước của gateway (`not_allowed`, field `remote_tool`). Tài khoản, mặc định, sức khỏe và tài sản theo từng product.
- **Đăng nhập.** Facebook Login for Business với `config_id` của từng product (không có thì gửi `scope`); `/debug_token` cho loại token và quyền. Token hệ thống của doanh nghiệp (BISU) không hết hạn, nhãn là tên doanh nghiệp; token người dùng đổi sang dài hạn (~60 ngày), nhãn là tên người, kit báo `expiring` trước 7 ngày. Kho chỉ giữ token tài khoản đã mã hóa; Page token lấy khi cần, cache 1 giờ trong bộ nhớ. Mọi lời gọi mang `appsecret_proof`. Lỗi 190 → `AccountManager.verify`: token hỏng → `reauth_required`, token còn tốt → `permission_denied`. Ngắt kết nối không thu hồi phía Meta (quyền gắn với người dùng, dùng chung giữa org).
- **Duyệt (luật B3).** Field danh mục `human_approval: true` là sàn của deployment: `approval_route` (`template/effects.py` `human_only`) trả `human` cho mọi tool ghi của mục, trước `approval` của effect/binding; danh mục lỗi → `human`. Xem trước tool trên trang Kết nối cũng ghi "người duyệt". Chiến dịch mới luôn `PAUSED`; `meta_ads_create_campaign` có `validate_only` (Meta chỉ kiểm, không tạo).
- **Bản xem trước.** `ToolWritePreviewView` thêm `visibility` (ai nhìn thấy) và `spend` (`ToolWriteSpendView`: `ad_account_id`, `currency` ISO 4217, `daily_budget`, `lifetime_budget`, `monthly_max`, `account_spend_cap`, `amount_spent`, `note`), hợp đồng chung cho mọi connector quảng cáo; `tool_write_preview` (`task_services/platform.py`) chỉ giữ số hữu hạn không âm, tiền tệ sai dạng → `null`, không còn số → bỏ khối. Thẻ duyệt hiện khoản chi bằng `formatMoney` theo tiền tệ của tài khoản; nhãn "Ô/Vùng" chỉ dùng cho ô Sheets, còn lại "Mục/Đích".
- **Tài sản.** `/admin/assets` trả `{id, kind, name, currency?, timezone?, status?}` (`facebook_page`, `instagram_account`, `ad_account`; trạng thái ad account là chữ). Trang Kết nối có "Xem tài sản" dưới mỗi tài khoản org (tải khi mở).
- **Lỗi, tốc độ.** Mã Graph → mã kit theo Spec 132 §6; 4/17/32/613/80000–80014 → `rate_limited` với `retry_after` từ header `x-business-use-case-usage`; quota Instagram 100 bài/24 giờ kiểm trước khi đăng. Đọc thử lại qua 5xx; ghi không gửi lại khi kết quả không rõ (`outcome_unknown`), trừ lệnh có giá trị tuyệt đối.
- **Chạy.** `npm run mcp:meta`; `npm run dev:all` chạy kèm khi có `CAI_META_MCP_SHARED_TOKEN` và `CAI_META_APP_ID` hoặc `CAI_META_MCP_FAKE=1` (`--no-meta` để bỏ). Stack E2E chạy server fake ở `CAI_E2E_META_PORT` (8770). AWS: service `mcp-meta`, secret `cai-<env>/mcp/mcp-meta`.
- **Test.** `test_mcp_meta.py` (server thật trên Graph giả `meta_sim.py`), `test_mcp_meta_contract.py` (cassette `tools/mcp_meta/cassettes/graph.json` qua adapter và `ProviderClient` thật; smoke plan trên fake), `test_connector_directory.py` (`tool_prefixes`), `test_mcp_write_tools.py` (sàn `human_approval`), `test_connectors_meta.py` (PostgreSQL + HTTP: tài khoản và tài sản theo product, mọi tool ghi Meta đi người duyệt, bật khác họ → 422); web `ApprovalPanel.test.tsx`, `ConnectionsView.test.tsx`, `ConnectedAccounts.test.tsx`, `connectorLogo.test.tsx`; E2E `connections-meta.spec.ts` (kết nối, tài khoản thứ hai, tài sản, thẻ duyệt tạo chiến dịch có khoản chi). Smoke sống: `tools/mcp_meta/smoke.py`, `npm run connectors:smoke -- --connector meta-pages|meta-ads` (bài ẩn rồi xóa; `validate_only`).

### Server TikTok trên connector kit (Spec 133)

[Spec 133](../specs/133-tiktok-connector.md), [hướng dẫn cài](../guides/tiktok-connector-setup.md). `tools/mcp_tiktok` (cổng 8771) là connector thứ ba trên kit: Login Kit + Content Posting/Display API (TikTok for Developers) và TikTok API for Business v1.3.

- **Hai product, hai app, một server.** `tiktok-content` (tool `tiktok_profile`, `tiktok_videos_*`, `tiktok_creator_*`, `tiktok_publish_*`, `tiktok_upload_*`, `tiktok_post_*`, `tiktok_content_*`) và `tiktok-ads` (`tiktok_ads_*`), tách bằng `tool_prefixes` như Meta. Thiếu cặp secret của một product thì product đó trả `unsupported` khi kết nối, product kia vẫn chạy. Một callback `/oauth/tiktok/callback` nhận `code` (Login Kit) hoặc `auth_code` (Business).
- **Đăng nhập.** Login Kit: `client_key`, scope cách nhau dấu phẩy, không PKCE; access 24 giờ, refresh 365 ngày xoay vòng (bản mới ghi đè vault), nhãn `@username`. Lỗi token giữa chừng → `AccountManager.renew` (kit, mới): bỏ cache, đọc lại vault, làm mới và thử lại một lần. Business: token dài hạn (`expires_at` rỗng) hoặc dạng refresh; kiểm lại mỗi giờ bằng `oauth2/advertiser/get/`. Ngắt kết nối thu hồi phía TikTok; kết nối lại không thu hồi token cũ (`revoke_on_replace` tắt). Kit và `connections.accounts.email` chỉ coi nhãn là email khi đúng dạng email (`@hoamai.shop` không phải).
- **Media an toàn.** `connector_kit/fetch.py` (`SafeFetcher`, kit, dùng lại được): https cổng 443, mọi địa chỉ DNS phải công cộng (chặn loopback, mạng riêng, link-local/metadata, CGNAT, ULA, IPv4-mapped), kết nối thẳng địa chỉ đã kiểm với SNI gốc, không theo redirect, trần byte, loại file theo byte đầu. URL thuộc `CAI_TIKTOK_VERIFIED_URL_PREFIXES` → `PULL_FROM_URL`; còn lại tải về rồi `FILE_UPLOAD` theo đoạn 10 MB tới host `*.tiktokapis.com`. Trần 250 MB và 45 giây tải để lời gọi nằm trong 120 giây (`CAI_MCP_TIMEOUT_SECONDS_CEILING`).
- **Bản xem trước theo Content Sharing Guidelines.** Tên tài khoản từ `creator_info`, quyền riêng tư bắt buộc (không mặc định), tương tác tắt sẵn, nhãn nội dung quảng bá, câu đồng ý Music Usage Confirmation, nhãn AI; `blocked` khi TikTok chắc chắn từ chối (lựa chọn riêng tư không có, branded content riêng tư, app chưa audit mà không `SELF_ONLY`, ảnh ngoài URL đã xác minh, tài khoản bị chặn/chạm trần). `link` của bản xem trước hiện trên thẻ duyệt thành link "Mở nội dung (tab mới)" (chỉ https, mọi connector).
- **Quảng cáo.** Chiến dịch tạo `operation_status: DISABLE` với `request_id` từ idempotency key; `spend` theo hợp đồng Spec 132 (đơn vị chính của tiền tệ nhà quảng cáo). Mã trong body HTTP 200: 40100/40133 → `rate_limited` (thử lại trong `max_wait`), 40102/40104/40105 → `reauth_required`, 40001 → `permission_denied`, ≥ 50000 → `provider_unavailable` (đọc) / `outcome_unknown` (ghi).
- **Chạy.** `npm run mcp:tiktok`; `npm run dev:all` chạy kèm khi có `CAI_TIKTOK_MCP_SHARED_TOKEN` và `CAI_TIKTOK_CLIENT_KEY`, `CAI_TIKTOK_ADS_APP_ID` hoặc `CAI_TIKTOK_MCP_FAKE=1` (`--no-tiktok`). Stack E2E chạy server fake ở `CAI_E2E_TIKTOK_PORT` (8771). AWS: service `mcp-tiktok`, secret `cai-<env>/mcp/mcp-tiktok`.
- **Test.** `test_mcp_tiktok.py` (server thật trên TikTok giả `tiktok_sim.py`), `test_connector_fetch.py`, `test_mcp_tiktok_contract.py` (cassette `tools/mcp_tiktok/cassettes/tiktok.json`; smoke plan trên fake), `test_connectors_tiktok.py` (PostgreSQL + HTTP: tài khoản và tài sản theo product, mọi tool ghi đi người duyệt, bật khác họ → 422); web `ApprovalPanel.test.tsx` (link), `connectorLogo.test.tsx`; E2E `connections-tiktok.spec.ts` (kết nối hai mục, thẻ duyệt đăng video và tạo chiến dịch). Smoke sống: `tools/mcp_tiktok/smoke.py` (bản nháp vào hộp thư; chiến dịch tắt).

### Server Google marketing trên connector kit (Spec 134)

[Spec 134](../specs/134-google-marketing-connector.md), [hướng dẫn cài](../guides/google-marketing-connector-setup.md). `tools/mcp_google_marketing` (cổng 8772) là connector thứ tư trên kit: Google Ads API v26 (REST), GA4 Admin + Data API, YouTube Data API v3, Search Console API.

- **Bốn product, một OAuth client, một server.** `google-ads` (`google_ads_*`), `google-analytics` (`google_analytics_*`), `youtube` (`youtube_*`), `search-console` (`search_console_*`), tách bằng `tool_prefixes`. Mỗi product đăng nhập riêng với scope của mình (`adwords`; `analytics.readonly`; `youtube.readonly` + `youtube.upload`; `webmasters.readonly`; cộng `openid email`), PKCE, `access_type=offline`, `prompt=consent`. Danh tính = email trong id_token. Google Ads không còn developer token (cấp truy cập theo Cloud project); `login-customer-id` khi đi qua tài khoản người quản lý.
- **Thu hồi.** Bốn product dùng chung client nên thu hồi một token gỡ cả grant của người dùng: server chỉ gọi `/revoke` ở tài khoản Google cuối cùng của người đó trên server (`still_used_in`), các lần ngắt khác chỉ xóa credential của cAI.
- **Google Ads.** Đọc bằng GAQL (`googleAds:search`); `google_ads_query` chỉ nhận một câu `SELECT … FROM …`. Tạo chiến dịch Search trong một `googleAds:mutate` nguyên tử (ngân sách, chiến dịch `PAUSED`, vị trí, ngôn ngữ, nhóm quảng cáo, từ khóa, RSA; tên tạm `-1/-2/-3`); bật/tạm dừng (`updateMask: status`) và đổi ngân sách (`amount_micros`, từ chối ngân sách chia sẻ). Tiền theo đơn vị chính của tiền tệ tài khoản (API dùng micros; VND làm tròn đồng). `spend` của bản xem trước: ngân sách ngày và trần tháng 30,4 × ngày (luật chi vượt của Google).
- **YouTube.** Upload resumable: tải video bằng `SafeFetcher`, POST khởi tạo lấy `Location` (host phải là `*.googleapis.com`), PUT từng đoạn 8 MiB theo `Range` của 308. Quyền riêng tư và khai báo trẻ em bắt buộc, `publish_at` chỉ đi với `private`. Hết quota (`quotaExceeded`, `uploadLimitExceeded`) → `rate_limited` 1 giờ.
- **Tài sản và policy.** Tài sản theo view chung (chuỗi `id/name/kind/currency/timezone/status/url`): `google_ads_customer`, `google_ads_manager`, `ga4_property`, `youtube_channel`, `search_console_site`; trạng thái chuẩn hóa về từ vựng chung (`active`, `owner`…). Trong ma trận role (Spec 069), tool của bốn mục là đơn vị `google:ads`, `google:analytics`, `google:youtube`, `google:searchconsole` (`template/connector_units.py` gom tiền tố nhiều đoạn). Web: logo riêng cho bốn sản phẩm (`GoogleLogo.tsx`), nhận trước logo "G" chung.
- **Chạy.** `npm run mcp:google-marketing`; `npm run dev:all` chạy kèm khi có `CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN` và client hoặc `CAI_GOOGLE_MARKETING_MCP_FAKE=1` (`--no-google-marketing`). Stack E2E chạy server fake ở `CAI_E2E_GOOGLE_MARKETING_PORT` (8772). AWS: service `mcp-google-marketing`, secret `cai-<env>/mcp/mcp-google-marketing`.
- **Test.** `test_mcp_google_marketing.py` (server thật trên Google giả `google_marketing_sim.py`, kể cả mọi schema tool nằm trong tập con cAI nhận), `test_mcp_google_marketing_contract.py` (cassette `tools/mcp_google_marketing/cassettes/google-marketing.json`; smoke plan trên fake), `test_connectors_google_marketing.py` (PostgreSQL + HTTP: bốn mục, tài sản, mọi tool ghi đi người duyệt, bật khác họ → 422), `test_role_connector_policy.py` (đơn vị); web `connectorLogo.test.tsx`; E2E `connections-google-marketing.spec.ts`. Smoke sống: `tools/mcp_google_marketing/smoke.py` (chiến dịch tạm dừng giữ tạm dừng; video riêng tư).

### Trần chi tiêu quảng cáo (Spec 135)

[Spec 135](../specs/135-ad-spend-caps.md). Admin đặt trần một tháng cho từng tài khoản quảng cáo (Meta, TikTok, Google Ads); connector server chặn trước khi gọi nền tảng.

- **Lưu ở server.** Kho token của connector, `<product>/<org>/spend-caps` (`connector_kit/spend.py`), theo id tài sản; `forget-org` xóa. Không migration, cAI không giữ bản sao. Giao thức `GET/POST /admin/spend-caps`; chỉ nhận tài sản có tiền tệ trong bản tài sản đã lưu của org, tiền tệ theo tài sản; `/admin/assets` gắn `monthly_cap`.
- **cAI.** `PUT /api/v1/connectors/{id}/spend-caps/{ad_account_id}` (`connector.manage`, audit `connector.spend_cap_set`). Trang Kết nối: ô trần trên dòng tài sản có tiền tệ (trừ `google_ads_manager`).
- **Kiểm.** Khoản cam kết = `monthly_max`, không có thì `lifetime_budget`, không có thì `daily_budget` × 30,4 (khối `spend`, Spec 132 §4); vượt hoặc khác tiền tệ → `spend_cap_exceeded`. Bản xem trước thêm `spend.cai_monthly_cap` và `blocked`; lúc ghi, org có trần thì kit dựng lại bản xem trước rồi chặn, trong sổ chống trùng (replay giữ kết quả cũ, từ chối giải phóng slot). Mỗi thay đổi kiểm riêng, không cộng dồn tài khoản.
- **Effect.** Gateway giữ mã `spend_cap_exceeded` (thất bại chắc chắn, không `unconfirmed`, lời server trong `limitations`); thẻ duyệt hiện trần, câu "vượt trần" và lý do thất bại bằng chữ.
- **Test.** `test_connector_spend_caps.py` (Google Ads, Meta, TikTok giả), `test_mcp_write_tools.py`, `test_connectors_google_marketing.py` (PostgreSQL + HTTP); web `ConnectionsView.test.tsx`, `ConnectedAccounts.test.tsx`, `ApprovalPanel.test.tsx`; E2E `connections-google-marketing.spec.ts`.

### Chế độ tài khoản Của từng người / Dùng chung (Spec 175)

- Danh mục: `user_oauth` = có chế độ Của từng người, `org_oauth` = có Dùng chung; mục có cả hai bắt buộc
  `default_account_mode`. `listed: false` ẩn mục (không liệt kê, không xem trước/bật/đổi chế độ, binding mới bị validator
  từ chối `connector_not_listed`); `google-personal` giữ ẩn cho Template version cũ. `google-workspace` có hai chế độ, mặc
  định Của từng người.
- Bảng `org_connector_modes` (migration `0101`, RLS): một dòng mỗi (org gốc, connector), có `version`. Org gốc có trước
  migration được ghi `shared`; không có dòng → mặc định của danh mục. Space dùng chế độ của org gốc.
- Gateway đọc chế độ mỗi lời gọi: binding `account: user` cũ luôn Của từng người; còn lại theo `org_connector_modes`. Của
  từng người: subject = initiator, kiểm đồng ý (Spec 164), không fallback tài khoản org. Header `X-Cai-Account-Mode`
  (`personal` \| `shared`) gửi cho mọi lời gọi tới mục có tài khoản; audit `tool_call` và `proposals` ghi `account_mode`.
  Effect thực thi ở chế độ khác lúc đề xuất → `account_mode_changed`, không gọi server.
- API: `PUT /connectors/{id}/account-mode` (`connector.manage`, org gốc, `expected_version`, Idempotency-Key; 409 lệch
  version, 422 `account_mode_unsupported`, 403 `account_mode_root_only` từ space); audit `connector.account_mode_changed`.
  Listing thêm `account_modes`, `account_mode`, `account_mode_version`, `account_mode_editable`. Bật ở chế độ Của từng người
  không cần tài khoản org; `/connectors/my` liệt kê mục ở chế độ Của từng người (Dùng chung chỉ khi người gọi còn tài khoản
  cá nhân cũ, để ngắt).
- Server Google: tool tên thường đọc header; `personal_*` là bí danh ở chế độ `personal`. Kết nối cá nhân dùng hồ sơ scope
  `full` (`drive.readonly`) trừ khi `CAI_GOOGLE_DRIVE_SCOPE=picked`.

## 19. Độ bền harness (Spec 017)

[Spec 017](../specs/017-harness-reliability.md): năm sửa lỗi độ bền của PR #61 (tác giả Tri Tue) làm lại trên graph hợp nhất (§16). Không mang sang budget/dispatch/context-limit của PR #61; giới hạn kích thước kết quả tool/context để spec riêng.

| # | Hành vi | Code | Regression test |
| --- | --- | --- | --- |
| 1 | **Quét lost wake-up:** mỗi vòng worker (bước "resume completed assignments" của `runner.py`, trước các bước resume khác) tìm run `waiting_children` có assignment và mọi assignment đã có `result` (worker chết sau khi commit kết quả con cuối, trước khi đánh thức cha). Resume dưới lease request gốc (`_in_pass`, bỏ qua nếu lượt khác đang giữ) và CAS `waiting_children → running` sẵn có nên hai worker quét cùng lúc chỉ resume một lần. Assignment còn chờ duyệt/dispatch/kết quả làm run cha không đủ điều kiện. Hành vi chuyển thể từ Hermes (MIT), xem [provenance](hermes-harness-provenance.md) | `Worker.resume_completed_assignments`, `Coordinator.resume_completed_assignments` | `tests/integration/test_harness_recovery.py`, `test_harness_topology::test_lost_parent_wakeup_is_resumed_once_by_sweep`, `::test_sweep_does_not_resume_parent_with_missing_child_result` |
| 2 | **Kiểm `EffectReceipt`:** node `apply_effect` validate lại receipt. Receipt không hợp lệ/không có, `effect_key` không khớp request, hoặc status khác `succeeded`/`waiting_access`/`failed` (ví dụ `pending`, trạng thái lạ) → run `failed` với `effect_outcome_unconfirmed` (cần đối soát), không coi là thành công và không gọi lại effect; decision lặp trên run đã kết thúc không làm gì | `graphs.py` (`apply_effect`, `EFFECT_OUTCOME_UNCONFIRMED`) | `test_harness_topology::test_unconfirmed_effect_receipt_fails_without_reapplying` |
| 3 | **Định danh khi resume approval:** worker chỉ resume run chờ approval khi decision thuộc đúng wait đang mở (`proposal_id = runs.wait_id`, `revision = runs.wait_revision`) và `decisions.actor_id = proposals.approver_ref`. Phòng thủ nhiều lớp; API đã kiểm approver ở `PlatformServices.decide` | `Worker._decided_waits` | `test_worker_hardening::test_worker_resumes_approval_only_when_wait_identity_and_approver_match` |
| 4 | **Kết quả con xung đột:** assignment đã có kết quả thì bản trùng giống hệt (so sau khi chuẩn hóa `ChildResult`) là idempotent (`deliver_child_result` trả False, không resume lại); bản khác nội dung raise `ChildResultConflict`, kết quả đầu giữ nguyên, log warning (`cai.coordination`) và worker ghi audit `worker.child_result_conflict` (resource `assignment`, `decision = deny`, chỉ ID, không nội dung). Lượt đó xử lý như lượt lỗi (B5) | `Coordinator.deliver_child_result`, `Worker._audit_child_result_conflict` | `test_harness_topology::test_duplicate_child_result_does_not_trigger_second_synthesis`, `::test_conflicting_child_result_is_rejected_and_first_result_kept`, `test_worker_hardening::test_conflicting_child_result_in_a_pass_is_audited` |
| 5 | **Race unique composite:** insert `effects` dùng `ON CONFLICT DO NOTHING` không chỉ định target, vì `effect_key` vừa là PK vừa nằm trong unique `(org_id, effect_key)`; conflict qua arbiter nào cũng đi vào nhánh đọc effect đã commit, không `IntegrityError` | `persistence/effect.py` | `test_approvals_and_effect::test_concurrent_effect_inserts_all_get_the_committed_receipt` |
| 6 | **Lượt bị gián đoạn resume cùng run (C-1, audit 01/10/2026).** Lượt lỗi hoặc worker chết khi cây còn run `running`/dispatch dở: `_recover_locked` không đóng cây, không tạo run mới; request giữ slot, nhả lease, giữ attempts, chờ backoff. Bước "resume interrupted" (đầu các bước resume của `runner.py`) tìm request `active` không ai giữ lease mà cây còn phần dở, mở lượt dưới lease (`_in_pass`) và chạy tiếp: run `running` sâu nhất trước bằng `retry_from_checkpoint` (cùng run_id/thread; chưa có checkpoint thì chạy từ state đầu vào — run gốc: objective + history hội thoại, run con: assignment), rồi run con chưa kịp tạo (`resume_dispatch`, dùng `child_run_id` đã ghi), rồi assignment `pending_dispatch`. **Run con crash:** chính run con resume từ checkpoint, run cha giữ `waiting_children`; con xong thì giao kết quả và đánh thức cha như đường thường. Effect tool bị cắt giữa lời gọi: chạy lại `apply_effect` cùng `effect_key` thấy `executing` → `unconfirmed` (`effect_outcome_unconfirmed`), run `failed`, không gọi lại tool, không đề xuất lại; người duyệt thấy effect `unconfirmed` để đối soát. Run bị đóng mà không resume (dead letter, proposal hết hạn, graph ngừng dùng, thiếu cấu hình, hủy request) → `mark_interrupted_effects` đổi effect `executing` thành `unconfirmed`. Reply/decision/kết quả con đã giao cho graph nằm trong checkpoint (LangGraph lưu resume value cùng pending write); chưa kịp giao thì graph dừng lại đúng wait cũ (cùng wait_id/proposal) và reply/decision đã ghi resume lại — không mất input, không hỏi lại, không đăng output trùng. Lỗi lặp lại → backoff, dead letter sau `CAI_WORKER_MAX_ATTEMPTS` trên cùng run. Run không resume được vì cấu hình (thiếu snapshot, `GRAPH_VERSION` đã ngừng) giữ đường thất bại cũ. Lỗi model ở lượt resume sau reply/kết quả con/tạm dừng (`fail_on_error`; exception của tool thành kết quả lỗi, mục 9): run `execution_failed` ngay, kể cả trong lượt worker — Project Lead 02/10/2026 (Q5) bỏ retry + dead letter của Spec 044 §3 mục 8 cho trường hợp này; riêng `LeaseLost` (hoặc fence đã mất) vẫn lan ra để bỏ lượt, worker chết vẫn resume từ checkpoint như trên. Cơ sở: [LangGraph durable execution](https://docs.langchain.com/oss/python/langgraph/durable-execution) — resume từ checkpoint cuối, side effect không lặp lại khi resume | `Worker._recover_locked`, `Worker.resume_interrupted_runs`, `Coordinator.retry_from_checkpoint`/`resume_dispatch`, `run_tree.interrupted_step`, `effect.mark_interrupted_effects` | `test_worker_crash_resume.py` (crash giữa lời gọi ghi đã duyệt; lượt lỗi trước side effect; dead letter; reply trước crash), `test_worker_hardening` (reclaim, con crash, backoff, dead letter) |
| 7 | **Key delegate theo lượt (D-1).** `delegation_key` do model đặt có thể trùng key của lượt delegate trước trong cùng run; trước đây assignment idempotent theo key trả lại assignment cũ và cha nhận kết quả vòng trước. Nay `await_children` dựng key lưu theo lượt (`delegate_round`): key mới giữ nguyên, key đã có kết quả trong run thành `<key>#<n>` (n nhỏ nhất từ 2 chưa dùng); tất định theo state tại node chờ nên ghi lại cùng lượt (retry sau wait access, resume sau crash) cho đúng key cũ và vẫn idempotent; `expected` của `await_children` dùng cùng key nên cha nhận đúng kết quả lượt mới. Chọn cách platform dựng key thay vì trả lỗi cho model sửa: không tốn lượt model, không phụ thuộc model sửa đúng, key model thấy vẫn đọc được (`ask#2`), không đổi node/edge nên không tăng `GRAPH_VERSION` và run đang dở giữ key cũ. Chốt chặn: cùng key mà khác người nhận/objective/input → `DelegationKeyConflict`, run `failed` với `delegation_key_conflict` (Spec 003 §2). Key vòng tranh luận (`debate:`) không đi qua đây | `graphs.delegate_round`, `Coordinator._create_assignment` | `test_harness_topology::test_second_delegate_round_with_reused_key_creates_new_child_and_parent_gets_new_result`, `::test_rerecording_the_same_delegate_round_stays_idempotent`, `::test_delegate_round_keeps_new_keys_and_renames_only_reused_ones`, `::test_same_key_different_payload_is_a_conflict_not_a_silent_reuse`, `test_harness_recovery::test_reused_delegation_key_on_postgres_creates_a_new_child_per_round` |
| 8 | **Nguồn `file:` trong history (B-1).** `AuthorizedContextModel` kiểm nguồn của message history bằng `PlatformServices.authorize_history_source`: `file:` ở mức hội thoại (file thuộc hội thoại của run, chưa xóa, requester là chủ + `conversation.read`, có audit), không đòi `visible_in_tree`. Message history có nguồn bị deny được thay bằng ghi chú `history.source_unavailable` thay vì làm run chờ quyền. Nội dung của chính run (đính kèm, `files_read`, sandbox, evidence tool, kết quả con) giữ luật cây run | `context_access.py`, `PlatformServices.authorize_history_source` | `test_history_file_sources.py` |
| 9 | **Ranh giới lỗi của tool (R-02, review 03/10/2026).** Exception ngoài dự kiến của một lời gọi tool (connector/MCP gồm lưu file sandbox của `result: file`, `knowledge_search`, `metrics_query`, `files_read`, luật duyệt corpus) thành kết quả lỗi đúng field (`ToolCallResult` `error.code = internal_error`, `KnowledgeResult`/`MetricsResult` `status = error` + limitation) với câu `tool.internal_error` (tên tool + loại exception; không stack trace, không nội dung lỗi); traceback chỉ ở log server. Kết quả này đếm như mọi lỗi tool (loop guard Spec 036 §5). Nạp tài liệu nền lỗi → một kết quả `full_context` lỗi, run chạy tiếp. Không bao giờ nuốt: `LeaseLost` (và mọi exception khi fence của lượt đã mất), `TurnInterrupted` (raise lại exception gốc), `PauseRequested`, `GraphBubbleUp` của LangGraph (interrupt/command), `Denied` (chờ quyền), `ToolDrift` (run `failed`); hủy/thoát tiến trình là `BaseException` nên không bị bắt. Sandbox chạy trong lượt model đã thành failure có cấu trúc ở model port từ trước (không đổi). **Run con crash:** run con chạy trong lượt của cha (`_start_child`, và `retry_from_checkpoint` của run con) raise ngoài tool → run con `failed` `child_crashed`, kết quả tool/con trong checkpoint đi kèm kết quả lỗi về cha, cha làm tiếp với các con khác (trước: cả request retry rồi dead letter). Chờ provider (Spec 051) là interrupt, không đổi. **Dead letter có phần đã xong:** hết `CAI_WORKER_MAX_ATTEMPTS` mà run gốc đã có kết quả con `succeeded` (hoặc report của chính run) → run con dở `failed` `attempts_exhausted`, run gốc `succeeded` với câu trả lời do platform lập (`request.partial_after_failures` + summary từng nhánh xong + nhánh chưa xong; nguồn của kết quả con đi kèm tin), request `finished`, audit `worker.request_partial`, không notification `request.failed`; không có gì dùng được thì dead letter như cũ | `graphs._guarded_tool`/`_reraise_control_flow`, `Coordinator._start_child`/`partial_answer`, `Worker._dead_letter_locked` | `test_tool_error_boundary.py`, `test_tool_error_boundary_flow.py` |

### Giới hạn

- Race của mục 5 rất hẹp, không tái hiện chắc chắn bằng thread; test khóa dạng SQL (`ON CONFLICT DO NOTHING`) và chạy insert đồng thời nhiều vòng.
- Receipt `effect_outcome_unconfirmed` chưa có luồng đối soát tự động. Effect task của `PgEffectPort` vẫn một transaction; effect gọi tool ghi (Spec 022, §22) trả `unconfirmed` khi lời gọi đã gửi mà không rõ kết quả hoặc crash giữa lúc gọi.
- Kết quả con xung đột chỉ được audit khi phát sinh trong lượt worker; gọi `Coordinator` trực tiếp (test, tool nội bộ) chỉ có log.

## 20. Tranh luận có điều phối (Spec 019)

[Spec 019](../specs/019-moderated-debate.md), Project Lead chốt D1–D6 ngày 27/09/2026. Năng lực nền, không gắn use case: nhiều agent tranh luận về cùng một câu hỏi qua nhiều vòng, moderator điều phối và tổng hợp, con người phân xử mặc định. Không có con người làm bên tranh luận, không có tranh luận ngang hàng không moderator.

### Template

Agent moderator khai `interaction` (`backend/template/model.py` `Interaction`; hướng dẫn: [template guide §4.3a](../guides/template-guide.md)): `mode: debate`, `participants` (≥ 2 agent, không trùng, nằm trong `delegates`, không phải chính moderator), `max_rounds` (1..`CAI_DEBATE_MAX_ROUNDS`, mặc định 5, validate từ env), `stop` (`consensus_or_max_rounds` mặc định | `max_rounds`), `judge` (`requester` mặc định | `moderator`). Lỗi báo dạng `agents/<id>.yaml: interaction.<trường>: …` (`template/validate.py` `_interaction_issues`). Agent không khai `interaction` không đổi hành vi và không đổi nội dung/digest Template (field không được ghi khi trống). `interaction` vào `AgentConfig.interaction` và pin trong snapshot của run; lúc chạy `max_rounds` không vượt trần hiện hành (`runner.debate_config_for`). Template test riêng `templates/_sample_debate` (org `org-sample-debate`, người tổng hợp `user-debate-owner`, `user-debate-follow-up` trong people file local): moderator + hai bên, mỗi bên chỉ bind bản tóm tắt phương án của mình (corpus `full_context`), effect `record_decision`. `_sample`/`_sample_b` không đổi.

### Runtime (graph hợp nhất, `GRAPH_VERSION` 3)

| Bước | Node | Ghi chú |
| --- | --- | --- |
| Moderator trả `open_debate` (chỉ câu hỏi) | `start_debate` | Chỉ agent có `interaction` (không có → run `failed` `debate_not_enabled`); mỗi run mở một lần (`debate_already_opened`). Context có `debate_option` khi được mở. Cổng điều tra (§6) áp như delegate |
| Dựng vòng n | `prepare_debate_round` | Tất định, không gọi model (`harness/runtime/debate.py`). Delegation `debate:r<n>:<agent>` (tiền tố `debate:` dành riêng, model không dùng được). Vòng 1: câu hỏi; vòng n > 1: câu hỏi, số vòng, lập luận của chính bên đó + lập luận và citation của các bên khác ở vòng n−1, đánh dấu là dữ liệu. Nội dung nguồn của bên khác chỉ kèm khi participant đọc được nguồn (`DebateSourceAccess`: scope của run moderator ∩ grant của agent participant như `narrow_child_scope`, rồi `authorize` quyền hiện hành của requester); không → chỉ nhãn citation |
| Chờ vòng | `await_debate_round` | `WAIT_CHILDREN` như delegate: assignment + child run bền, dispatch song song, CAS resume, quét lost wake-up (§19) áp cho từng vòng. Participant chỉ nhận objective, `history` rỗng, không bao giờ nhận history của moderator; run con đánh dấu `debate_participant` nên report cuối (lập luận) bị kiểm evidence như run gốc |
| Đánh giá đồng thuận | `assess_debate` (phase `debate_assess`) | Chỉ khi `stop: consensus_or_max_rounds` và chưa chạm `max_rounds`; outcome `debate_assessment`. Output sai loại → coi như còn bất đồng, ghi chú |
| Tổng hợp | `summarize_debate` (phase `debate_summarize`) | Outcome `debate_summary`: điểm đồng thuận, điểm tranh chấp kèm vị trí + source_refs mỗi bên, khuyến nghị; `conclusion` chỉ giữ khi `judge: moderator`. Source ID không có trong cây bị bỏ. Output sai → platform tự liệt kê lập luận cuối kèm hạn chế |
| Phân xử | `prepare_judgment` → `await_judgment` | `judge: requester`: wait `input` với `wait_id` `<run>:debate-judgment:<rev>`, câu hỏi gồm bản tổng hợp (message trong chat). Chọn một bên / kết luận khác / thêm một vòng (chỉ khi chưa chạm `max_rounds`, không thì hỏi lại kèm thông báo). Phân xử vào `debate.judgments` + history: dữ liệu, không phải chỉ dẫn. `judge: moderator`: không chờ |
| Sau phân xử | `act` | Moderator làm tiếp vòng lặp bình thường; effect vẫn qua proposal + người duyệt |
| Hết budget cây | `close_debate` | Participant hết budget → `_stop_tree` chỉ dừng vòng đang chạy (moderator đánh dấu `output.debate_round` khi chờ vòng): participant đang chờ bị `failed` và giao kết quả lỗi cho moderator, participant đang chạy tự dừng ở lượt kế. Moderator kết thúc tranh luận với tổng hợp platform tự dựng + hạn chế, run `succeeded`, không phân xử (không còn budget để làm tiếp). Moderator hết budget khi đánh giá/tổng hợp: như trên |

Model port: `open_debate`, `debate_assessment`, `debate_summary` trong envelope `_Decision` (field `debate_question`, `consensus`, `agreed_points`, `open_points`, `disputed_points`, `recommendation`, `conclusion`, `debate_limitations`); hướng dẫn tranh luận chỉ vào prompt khi context có `debate_option`/`debate`. Model scripted: `debate_round` (số vòng đã xong), field context `debate`/`debate_option`, token `{debate_question}`, `{debate_judgment}`, placeholder `$debate_source_ids`.

### Lưu bền, API, FE

- Migration **0022**: `run_debates` (một dòng theo run moderator: câu hỏi, cấu hình, trạng thái, lý do kết thúc, đánh giá, tổng hợp, phân xử), `run_debate_arguments` (lập luận + citation theo (vòng, participant), ghi một lần, không ghi đè), `run_replies.judgment`. Orchestrator ghi qua `PgDebateStore` sau mỗi lượt graph; mỗi vòng mới có audit `debate.round_recorded` (chỉ ID). Checkpoint vẫn là nguồn sự thật của vòng chạy.
- `GET /api/v1/runs/{run_id}/debate` (`DebateView`: vòng → participant → lập luận + citation, đánh giá, tổng hợp, phân xử, `pending_judgment`): cùng quyền đọc như `GET /runs/{run_id}` (qua `PlatformServices.get_run` → `authorize`), dòng trong `route_authorization.py`; lập luận/tổng hợp cite nguồn viewer không còn `source.read` thì bị ẩn. `RunView.has_debate`.
- Phân xử: `POST /runs/{run_id}/replies` thêm `judgment` `{choice: side|conclusion|more_round, participant_id}` (bind vào digest của reply). Chỉ nhận cho wait phân xử đang mở (khác → 409); bên không thuộc tranh luận → 422 `invalid_judgment`; thêm vòng khi đã chạm `max_rounds` → 409 `debate_max_rounds_reached`. Reply không kèm `judgment` cho wait phân xử là "kết luận khác". Worker kiểm lại digest có `judgment`.
- FE (`DebatePanel`): dưới khối hoạt động của run có tranh luận; tổng hợp hiện mặc định, "Xem tranh luận" mở theo vòng (lập luận, citation, đánh giá); khi chờ phân xử và viewer là requester: chọn một bên, thêm một vòng (tắt khi đã đủ vòng), kết luận khác. i18n vi/en.

### Test

`tests/unit/test_debate.py` (2 bên × 3 vòng, vòng 1 song song, input vòng n, không history moderator, nội dung nguồn theo quyền, đồng thuận dừng sớm, `stop: max_rounds`, phân xử chọn bên/kết luận khác/thêm vòng/từ chối khi đủ vòng, `judge: moderator`, hết budget cây ở participant và ở moderator, participant đang chờ bị dừng, evidence rule participant, effect sau tranh luận cần duyệt, lost wake-up giữa hai vòng), `test_debate_template.py` (validator, snapshot, model port, model scripted), `tests/integration/test_debate_flow.py` (PostgreSQL + HTTP + runner thật với `_sample_debate`: API, 409/422 phân xử, effect cần duyệt, budget cây giải phóng request, crash giữa hai vòng), FE `DebatePanel.test.tsx`, `useConversation.test.ts`, E2E `tests/e2e/debate.spec.ts` (model scripted `tests/e2e/model-scripts/debate.json`).

### Giới hạn

- Model scripted/giả lập không chứng minh chất lượng tranh luận; cần eval riêng của team AI.
- Participant muốn cite nguồn của bên khác phải tự truy xuất nguồn đó (citation chỉ nhận source ID trả về trong cây của chính bên đó).
- Lập luận = `summary` của run con; report (observation/giả thuyết) của participant chỉ dùng để kiểm evidence, không hiển thị trong vòng.
- Hết budget cây: tranh luận kết thúc không có phân xử; moderator không tổng hợp bằng model (không còn lượt). Hết budget đúng lúc participant đang chạy tool dài thì vòng kết thúc khi participant đó tự dừng.
- Participant bị tắt (Spec 014) giữa chừng → ghi assignment vòng sau bị từ chối, run moderator `failed` (`delegation_not_allowed`) như delegate thường.
- `GRAPH_VERSION` tăng lên 3: run đang mở pin phiên bản 2 bị kết thúc với `graph_version_retired` (§16).

## 21. Stream câu trả lời thật (Spec 021)

[Spec 021](../specs/021-real-answer-streaming.md). Câu trả lời cuối (`final`) của **run gốc có conversation** hiện dần theo token thật của model; hiệu ứng chạy chữ giả của FE (`TypedText`/timer) đã bỏ. Tin nhắn lưu DB (`message.created`) vẫn là nguồn sự thật và luôn thay phần đang stream.

### Luồng

| Chặng | Nơi | Ghi chú |
| --- | --- | --- |
| Model | `harness/runtime/openai_model.py` | Có sink trong context thì gọi `client.responses.stream(...)` (openai 3.14.1) với cùng `text_format=_Decision`, cùng instructions/input/budget/timeout; không có sink thì vẫn `responses.parse`. `FinalAnswerExtractor` (`harness/runtime/answer_stream.py`) đọc JSON đang sinh dở, chỉ phát chữ của `summary` ở cấp gốc khi `outcome_kind` (đứng trước trong schema) là `final`; `summary` đứng trước `outcome_kind` thì không phát (fail closed). Kết quả cuối vẫn là `get_final_response().output_parsed` → `_to_outcome` → `OUTCOME_ADAPTER` như cũ, kể cả lượt sửa `model_output_invalid` một lần |
| Graph | `graphs.py` `_call_model` | Tham số `answer_stream` (`AnswerStreamPort`) của `build_agent_graph`; chỉ state `is_root` mở sink, **mỗi lượt model một sink** (stream_id mới, nên lượt sửa/evidence repair mở stream mới). Sink đi qua `contextvars` nên các lớp bọc ModelPort không đổi. Hết lượt: `finish(final=True)` khi outcome hợp lệ là `final`, ngược lại `finish(final=False)` (bỏ phần tạm). Run con không stream. Node và `GRAPH_VERSION` không đổi |
| Worker → API | `persistence/answer_stream.py` `PgAnswerStream`/`PgAnswerSink` | Chỉ run không có `parent_run_id` và có `conversation_id`. Gom chữ theo nhịp 100 ms rồi `pg_notify('cai_answer_delta', payload)`; payload `{org_id, conversation_id, run_id, stream_id, seq, delta, done, final?}`, JSON ≤ 7000 byte, đoạn dài bị tách (`split_payloads`). Không ghi outbox/bảng. Lỗi NOTIFY chỉ log và dừng stream lượt đó, run không bị ảnh hưởng. Scripted model (E2E) phát `summary` của outcome final từng từ, `stream_delay_ms` tùy chọn theo rule |
| API → FE | `api/stream.py`, `task_services/stream.py` | `AnswerDeltaHub`: một kết nối LISTEN mỗi process API (thread daemon, tự nối lại), chuyển delta cho SSE stream cùng org. Trong lúc chờ nhịp poll, stream đẩy frame `message.delta` (contract `contracts/events/message.delta.schema.json`, bỏ `org_id`) **không có `id`**: không vào cursor, không replay theo `Last-Event-ID`. Quyền: `StreamService.delta_visible` = viewer hiện tại là member conversation (cùng luật với event audience conversation), cache theo conversation một nhịp poll; danh tính không resolve → `reset_required`. Delta đã nhận được đẩy trước lô event kế tiếp để tin nhắn hoàn chỉnh không vượt phần tạm |
| FE | `useWorkspaceStream.ts`, `useAnswerDrafts.ts`, `ConversationView.tsx` | Frame `message.delta` không invalidate GET; listener `subscribeAnswerDeltas`. Phần tạm theo run: ghép theo `seq`, stream mới thay stream cũ, hụt seq hoặc vào giữa stream (seq đầu ≠ 0) thì ẩn, `done` + `final=false` thì bỏ, mất kết nối SSE thì bỏ hết. Ẩn khi history có tin nhắn mới của run (không phải của viewer), khi run đổi sang trạng thái khác `running` (version lớn hơn lúc bắt đầu), hoặc 20 s sau `done` mà chưa có bản thật. Hiện ở cuối luồng chat: `article` "Câu trả lời đang viết từ …" (`aria-busy`), con trỏ nhấp nháy. Polling fallback: không có delta, tin nhắn hiện đủ ngay |

### Test

`tests/unit/test_answer_stream.py` (extractor với mọi cách chia chunk/escape/emoji, outcome không phải final, OpenAI port stream + validate, scripted model, graph: chỉ run gốc, lượt delegate/không hợp lệ bị bỏ, lượt sửa mở stream mới, evidence repair; tách payload, gom nhịp, cấu hình env), `tests/integration/test_stream.py` (NOTIFY thật → SSE: thứ tự seq rồi `message.created`, người không phải member không nhận, reconnect không replay, tắt env không có delta, chỉ run gốc có conversation), `tests/integration/test_basic_chat.py` (worker + graph + PostgreSQL: lượt hỏi requester không phát, final phát đủ chữ, tin nhắn lưu đúng), FE `useAnswerDrafts.test.ts`, `ConversationView.test.tsx`, E2E `tests/e2e/answer-streaming.spec.ts` (model scripted `answer-streaming.json`).

### Giới hạn

- Chỉ `summary` của outcome `final` được stream; report (observation/giả thuyết/giới hạn) và nguồn chỉ hiện khi tin nhắn hoàn chỉnh tới. Tool, delegate, run con, effect, tổng hợp tranh luận không stream (ngoài phạm vi).
- Delta là best-effort: queue mỗi stream 512 phần tử, đầy thì bỏ (FE thấy hụt seq và chờ bản thật); nhiều process API thì mỗi process một kết nối LISTEN.
- Model thật chưa được kiểm bằng OpenAI thật trong spec này (test dùng client giả theo API `responses.stream` của SDK đã cài).
- Worker và API phải cùng Postgres (NOTIFY không qua được database khác).

## 22. Tool MCP ghi qua effect và giới hạn theo connector (Spec 022)

[Spec 022](../specs/022-mcp-write-tools-and-connector-limits.md), [ADR 011](../decisions/011-tool-platform-and-connector-framework.md) D5. Tool MCP **ghi** (tier `W`/`X`) chỉ chạy qua effect `kind: tool` sau khi con người duyệt đúng payload; platform gọi đúng một lần và lưu receipt. Mục danh mục connector đặt được giới hạn riêng.

### Template và danh mục

- `McpParams.risk_tier` nhận `W` (ghi có thể hoàn tác), `X` (ghi không hoàn tác / tác động lớn) (`backend/template/connectors.py`, `WRITE_TIERS`).
- Danh mục (`backend/integrations/mcp_directory.py`) thêm `allow_write` (mặc định `false`) — trần của deployment. Discover lúc seed/validate (`template/discovery.py`, `mcp_client.check_write_allowed`) từ chối tool W/X trỏ `env:NAME` hoặc mục không `allow_write`: `tools.yaml: tools[i].params.risk_tier: connector '<id>' không cho ghi …`. Gate lúc gọi kiểm lại (danh mục hạ trần sau khi seed → `not_allowed`, không gọi). Trang Kết nối vẫn chỉ **bật** tool đọc (tier của mục, R/RX); tool ghi khai trong Template.
- `effects.yaml`: `Effect.kind` (`task` mặc định | `tool`), `tool` (tool_id). Effect tool không khai `recipient_role`/`payload_schema`: schema đối số = `input_schema` của manifest đã pin. Effect task giữ nguyên hình dạng serialize (không ghi `kind`/`tool`) nên digest Template cũ không đổi.
- Validator (`template/validate.py`): effect tool trỏ tool không tồn tại / không phải W/X → lỗi `effects[i].tool`; `requires_approval: false` → lỗi như mọi effect; tool W/X trong `tools` của agent → lỗi (không gọi trực tiếp). Manifest tool ghi được khai `destructiveHint` (chỉ R/RX bị từ chối vì annotation).
- Policy (`template/policy.py`, `DERIVATION_VERSION` 9): effect tool agent khai → `tool.execute` + `source.read` trên tool đó cho agent, và cho requester có `agent.execute` trên agent (hoặc agent giao việc cho nó, bắc cầu) như tool thường; effect tool không sinh `task.create`/`notification.create`. Config editor/form tạo agent không liệt kê tool W/X và effect tool.

### Luồng

| Bước | Nơi | Ghi chú |
| --- | --- | --- |
| Model thấy effect | `member_context.py`, `openai_model.py` | `EffectOption` có `kind=tool`, `tool_id`, `risk_tier`, `payload_schema` = input_schema. Effect mà quyền hiện hành không cho dùng tool (`PgEffectCatalog(tool_permits=…)`, `runner.tool_effect_permits`) không hiện và bị từ chối nếu đề xuất (`denied`) |
| Đề xuất | `graphs.record_proposal`, `harness/runtime/effects.check_effect_proposal` | Evidence rule + approval như effect khác. `payload.fields` = đối số tool, validate theo input_schema đã pin (sai → trả model sửa, quá lượt → `invalid_effect_proposal`). `recipient_ref` do harness đặt `tool:<tool_id>` (không tin model); không có ứng viên |
| Duyệt | `GET /approvals/{id}` | `ApprovalView.tool_effect`: `tool_id`, `connector` (`mcp`), `connector_id` (mục danh mục), `remote_tool`, `risk_tier`, `server_origin` (origin đã pin, không URL/credential), `input_schema`; payload đầy đủ trong `canonical_payload`. Payload đã duyệt bất biến: sửa = revision mới, duyệt lại. Từ chối / hết hạn → không gọi |
| Transaction 1 | `persistence/effect.py` `PgEffectPort._prepare_tool` | Gate binding (`persistence/effect_gates.py`: proposal approved, đúng revision/digest/`tool:<id>`, chưa hết hạn) + quyền nguồn được trích; audit `effect.intent`; status `executing` + event, **commit trước khi gọi** |
| Gọi | `McpToolGateway.call_write_tool` (`integrations/mcp_gateway.py`) qua `runner.tool_effect_caller` | Binding qua effect `kind: tool` của chính agent (không qua `tools`), args theo schema pin, quyền `tool.execute` + `source.read` (requester ∩ agent ∩ scope hiện hành), trần `allow_write`, egress, **drift ở mọi lời gọi ghi**, audit `tool_call`. `effect_key` đi trong `_meta` của `tools/call` với khóa `cai/idempotency_key` (MCP SDK 2.2.0 `Client.call_tool(meta=…)`) để server tự chống trùng nếu muốn |
| Transaction 2 | `PgEffectPort._call_tool` | `ok` → receipt (`receipts.tool_id`, `call_id`, `result_status`, `result_digest`, `committed_at`) + `succeeded`. Lỗi trước khi gửi hoặc server trả `isError` (`tool_error`) → `failed` + `failure_code`. Drift → `failed` `tool_drift`. Quyền bị từ chối (chưa gửi) → `waiting_access` (`tool_access_missing`), run chờ quyền rồi thử lại. Đã gửi mà không có kết quả (timeout, mất kết nối, response quá trần; `McpCallError.dispatched`) hoặc lỗi không rõ → `unconfirmed` (`effect_outcome_unconfirmed`). Audit `effect.result` |
| Agent làm tiếp | `graphs.apply_effect`, `route_after_effect` | Receipt có `tool_result` (ok hoặc lỗi server) → vào `tool_results`, agent chạy lượt `act` và trả lời (kết quả là dữ liệu không tin cậy). `unconfirmed`/drift/gate thất bại → run `failed` với mã tương ứng. Node graph không đổi nên `GRAPH_VERSION` giữ 3 |
| Chạy lại | `PgEffectPort.apply` | `succeeded` → receipt đã commit (không có lại nội dung, ghi chú giới hạn); `failed` → thất bại cũ; `executing` (crash giữa hai transaction) → đổi `unconfirmed`; `unconfirmed` → giữ. **Không bao giờ gọi tool lần hai** |

Migration **0023**: `effects.status` thêm `executing`, `unconfirmed`; `receipts.task_id`/`notification_id` nullable + bốn cột tool + check `ck_receipts_target`. `EffectView` (`GET /approvals/{id}/effect`) thêm `tool_ref`, `call_id`, `result_status`, `result_digest`, `committed_at`; `EffectStatus` thêm hai trạng thái mới. Không có route mới.

### Giới hạn theo connector

- Mục danh mục khai tùy chọn `max_output_chars`, `max_response_bytes`, `timeout_seconds`; không khai thì dùng env chung (`CAI_MCP_MAX_OUTPUT_CHARS`, `CAI_MCP_MAX_RESPONSE_BYTES`, `CAI_MCP_TIMEOUT_SECONDS`). Áp ở gate (đọc và ghi), discover, trang Kết nối, kiểm tra connector của dashboard (timeout kiểm tra vẫn tối đa 5 giây) — `mcp_client.connector_settings`.
- Trần cứng: `CAI_MCP_MAX_OUTPUT_CHARS_CEILING` (50000), `CAI_MCP_MAX_RESPONSE_BYTES_CEILING` (5000000), `CAI_MCP_TIMEOUT_SECONDS_CEILING` (120) — số dương validate theo ADR 007, giá trị khởi điểm là đề xuất chưa chốt. Giá trị của mục vượt trần → `DirectoryError` lúc load danh mục.
- Hiển thị: `GET /connectors` (`ConnectorView.allow_write`, `limits` = giá trị đang áp + `custom` là giới hạn khai riêng; tool kèm `risk_tier`, `bound_effects`), `GET /admin/connectors` (`AdminConnectorToolView.allow_write`, `limits`, tier W/X; agent dùng tool qua effect nằm trong `bound_agents`). Tắt connector gỡ luôn effect tool trỏ tới tool của connector (`ConnectorReceipt.removed_effects`).

### FE

Phiếu duyệt (`ApprovalPanel.tsx`): khối "Gọi tool ghi ra hệ thống ngoài" với connector, tool, tool phía máy chủ, máy chủ, mức rủi ro và bảng đối số sẽ gửi; không hiện "Đề xuất chuyển cho". Sau khi duyệt: "Trạng thái gọi tool" (đang gọi / xong / thất bại / chờ quyền / **chưa xác nhận kết quả** kèm cảnh báo platform không tự gọi lại), `call_id` + digest kết quả. Trang Kết nối: nhãn "Cho phép tool ghi", tier từng tool, effect dùng tool, dòng giới hạn đang áp. Dashboard: cột giới hạn, tier W/X màu đỏ. Thành viên → Template: effect tool hiện tool được gọi thay role nhận.

### Fixture, mẫu và test

- Fixture `tools/mcp_fixture/servicedesk_server.py`: `update_ticket_status(ticket_id, status)` (ghi trong bộ nhớ, ticket không có → `isError`, chống trùng theo `cai/idempotency_key`), `slow_update_ticket` (test timeout sau khi gửi); `FixtureServer.state` (nhật ký ghi, `reset()`).
- `_sample_b`: tool `ticket_update_status` (W, `directory:servicedesk`), effect `update_ticket_status` (`kind: tool`) bind cho `kb-researcher`; danh mục local/test/E2E khai `allow_write: true` cho `servicedesk` (E2E thêm `max_output_chars: 20000`). Flow hiện có không đổi; vài assertion liệt kê effect/tool của `_sample_b` được cập nhật.
- Test: `tests/unit/test_mcp_write_tools.py` (validator, serialize effect task, policy, gate ghi: không gọi trực tiếp, idempotency key, chặn trước khi gửi — args/quyền/`allow_write`/drift —, lỗi server, timeout sau khi gửi; giới hạn 20000 vs mặc định, trần; graph: duyệt → gọi một lần → agent làm tiếp, từ chối, revision, lỗi server, unconfirmed/drift, đề xuất sai/bị từ chối quyền), `tests/integration/test_mcp_write_effect.py` (PostgreSQL + HTTP + runner + fixture: luồng đầy đủ, receipt, audit, từ chối/hết hạn, revision, lỗi server, timeout sau khi gửi, crash giữa lúc gọi, drift, mất quyền), FE `ApprovalPanel.test.tsx`, `ConnectionsView.test.tsx`, `AdminView.test.tsx`, E2E `tests/e2e/mcp-write.spec.ts` (model scripted `mcp-write-sample-b.json`).

### Giới hạn

- Chưa có luồng đối soát cho effect `unconfirmed` (con người kiểm tra trên hệ thống đích); platform không tự thử lại.
- Kết quả tool ghi chỉ lưu digest trong receipt; chạy lại sau khi đã `succeeded` không có lại nội dung kết quả (agent nhận ghi chú giới hạn).
- Chống trùng phía server là tùy server (fixture có); cAI chỉ gửi `effect_key` trong `_meta`.
- Không có OAuth theo người dùng, thông báo không cần duyệt (ngoài phạm vi Spec 022). Tool ghi của Google: §23 (Spec 023). Trang Kết nối không bật tool ghi (chỉ khai trong Template).
- Hai worker cùng áp một effect tool (lease hết hạn khi lời gọi còn chạy) có thể khiến một bên đánh dấu `unconfirmed` trước khi bên kia ghi kết quả; bên có kết quả vẫn ghi kết quả thật vào effect. Từ Spec 044 lượt đã mất lease không ghi được `executing` (transaction 1 có fence) nên chỉ còn khoảng giữa lúc commit `executing` và lúc gửi lời gọi; transaction 2 cố ý không fence.

## 23. Tool ghi Google Workspace (Spec 023)

[Spec 023](../specs/023-google-workspace-write-tools.md), xây trên §22. MCP server Google (`tools/mcp_google`) có ba tool ghi; Template dùng chúng như mọi tool W/X của Spec 022 (binding + effect `kind: tool`, con người duyệt đúng payload, platform gọi một lần, receipt). Không có migration, route hay node graph mới.

### Server (`tools/mcp_google`)

| Tool | Annotation | Ghi chú |
| --- | --- | --- |
| `sheets_append_rows(spreadsheet_id, range, values)` | `readOnlyHint: false` | `values.append` `RAW` + `INSERT_ROWS`; ≤ 100 dòng, ≤ 1000 ô |
| `sheets_update_cells(spreadsheet_id, range, values)` | `readOnlyHint: false`, `destructiveHint: true` | Range có ô cụ thể hoặc ô neo (`bounded_range`), ≤ 200 ô; đọc range (`FORMULA`) ngay trước khi ghi → `previous_values` đủ kích thước + `restore_hint` |
| `drive_create_file(name, folder_id, content, kind)` | `readOnlyHint: false` | Multipart `files.create`; `document` (text → Docs), `spreadsheet` (JSON → CSV → Sheets), `text`; `folder_id` rỗng = My Drive |

- `values`/`content` của spreadsheet là chuỗi JSON mảng hai chiều (`parse_grid`: ô scalar/null, ≤ 1000 ký tự) vì `inputSchema` và payload effect chỉ nhận scalar; tham số tùy chọn không dùng được (sinh `default`).
- `server.write()`: `Workspace.backend_for(org, write=True)` (OAuth/fake: `OrgAccounts.require_write` → `insufficient_scope` nếu tài khoản chưa cấp scope ghi) → `WriteLedger.run(org, cai/idempotency_key, sha256(tool+args), …)`: kết quả thành công nhớ theo (org, khóa) trong bộ nhớ (1000 mục, 24 giờ); cùng khóa → `replayed: true`, khác đối số → `idempotency_conflict`; lỗi không nhớ.
- `GoogleApiBackend`: `append_values`, `update_values`, `values(formulas=True)`, `create_file`; `write_error` map 401 → `google_reauth_required`, 403 `ACCESS_TOKEN_SCOPE_INSUFFICIENT` → `insufficient_scope`, 403 khác → `permission_denied`, 404 khi có thư mục → `folder_not_accessible`, 404 → `not_found`, 400 → `invalid_argument`, 429/403 rate → `rate_limited`. Không trả nội dung lỗi của Google.
- `FakeBackend`: bản sao trong bộ nhớ của `fixtures/drive.json` (`reset()`, `writes`, `write_count`); `access: reader` → `permission_denied`, thư mục `app_access: false` → `folder_not_accessible`.
- Scope: OAuth `OAUTH_SCOPES` = `openid`, `email`, `drive.readonly`, `spreadsheets.readonly` (bắt buộc) + `WRITE_SCOPES` = `spreadsheets`, `drive.file` (tùy người dùng cho phép; `spreadsheets` thay được `spreadsheets.readonly` khi kiểm scope đọc). `exchange` trả thêm scope đã cấp; bản ghi token lưu `scopes`; bản ghi thiếu `scopes` (Spec 018) = chỉ đọc (`has_write_scopes`). Service account: `SERVICE_ACCOUNT_SCOPES` = `drive` + `spreadsheets` (phạm vi thực tế = những gì chia sẻ cho service account). Lý do chọn `drive.file` thay `drive` và giới hạn thư mục có sẵn: Spec 023 §3.
- `GET /admin/oauth/status` thêm `write_access`; trang đồng ý giả liệt kê quyền ghi.

### cAI

- `integrations/mcp_account.AccountStatus.write_access` (tùy chọn, `None` nếu server không báo) → `ConnectorAccountView.write_access`.
- `task_services/connectors._unbindable_reason`: server khai `readOnlyHint: false` → `write_tool` (sau `destructive_hint`); `UnbindableReason` thêm `write_tool`. Xem trước/bật của trang Kết nối không bao giờ bind tool ghi thành tool đọc.
- Danh mục local/test/E2E: `google-workspace` `allow_write: true`.
- FE `ConnectionsView.tsx`: `allow_write` + tài khoản `connected` + `write_access === false` → ghi chú "Tài khoản chưa cấp quyền ghi…" và nút **Kết nối lại để cấp quyền ghi** (mở luồng đăng nhập như Kết nối lại); lý do `write_tool` trong hộp thoại xem trước; câu mô tả luồng đăng nhập không còn "chỉ đọc".

### Test

`tests/unit/test_mcp_google_write.py` (fake qua MCP + egress guard: append/update/create, `previous_values` khôi phục, `RAW`, đối số sai/vượt trần, range không giới hạn, `permission_denied`, `folder_not_accessible`, idempotency theo org + conflict, kết nối chỉ đọc/bản ghi Spec 018 → `insufficient_scope` nhưng đọc được, kết nối lại; `WriteLedger` hết hạn/giới hạn; backend thật với HTTP giả: URL/method/body `RAW`, multipart `parents`, map lỗi; `exchange` giữ scope ghi tùy chọn), cập nhật `test_mcp_google.py` (6 tool, annotation; scope service account), `test_mcp_google_oauth.py` (scope URL, `write_access`), `tests/integration/test_google_write_effect.py` (PostgreSQL + HTTP + runner + fake: đề xuất → phiếu duyệt `google-workspace`/`sheets_append_rows`/W → gọi một lần → receipt → agent nhận kết quả → gọi lại cùng effect_key `replayed`; kết nối chỉ đọc → effect `failed` `tool_error` (mã `insufficient_scope` trong thông điệp), không ghi, trang Kết nối `write_access: false`, đọc vẫn chạy), `test_connectors.py` (Google `allow_write`, xem trước có tool ghi không bind được, `write_access` trong account), `ConnectionsView.test.tsx` (nhắc kết nối lại để ghi, tool ghi bị khóa), E2E `connections.spec.ts` (tool ghi bị khóa trong hộp thoại xem trước).

### Giới hạn

- Cập nhật 14/10/2026 — đã chạy lần đầu với Google thật (chi tiết ở Verification của Spec 023): đọc, `sheets_append_rows`, chống trùng `replayed: true` và `sheets_delete_rows` đều đúng thiết kế trên sheet demo rồi hoàn tác; gọi bằng client production (`call_tool`) thẳng tới tool với idempotency key, chưa qua luồng effect của cAI.
- Vẫn chưa kiểm với Google thật: các tool ghi còn lại (`sheets_update_cells`, `sheets_insert_rows`, `sheets_format_cells`, `sheets_set_note`); hành vi `drive.file` với thư mục có sẵn suy từ tài liệu Google + báo lỗi cộng đồng; định dạng lỗi 403 thật.
- Quan sát khi chạy thật: thiếu tham số bắt buộc (ví dụ `drive_search` thiếu `max_results`) thì FastMCP từ chối ở lớp validate và trả text thường (`Error executing tool …`), không phải JSON có cấu trúc của `_error`; cAI nhận như text kết quả tool, không rơi vào nhánh lỗi có cấu trúc.
- Sổ khóa chống trùng trong bộ nhớ: mất khi server khởi động lại; nhiều process server không chia sẻ sổ.
- `drive_create_file` ở chế độ OAuth chỉ tạo được ở My Drive, thư mục app tạo hoặc thư mục đã chọn cho cAI qua trang chọn file (Spec 131 §5); trang Picker thật chưa chạy với Google thật.
- `previous_values` của `sheets_update_cells` chỉ nằm trong kết quả tool (receipt giữ digest); khôi phục là một effect mới do con người duyệt.
- `_sample_b` không bind tool ghi Google; ví dụ nằm trong test tích hợp và hướng dẫn Template.

## 24. Sandbox chạy code cho agent (Spec 024)

[Spec 024](../specs/024-agent-code-sandbox.md). Agent được Template bind tool built-in `sandbox_run` chạy Python (pandas…) trong **OpenAI Code Interpreter** trên file của run mà run được phép thấy. Model gọi code ngay trong lượt model (tool hosted); platform không tự chạy code, nên không có metric chạy code của Template (`run_metric`). Sandbox không phải Shared VM/computer use (ghi chú ADR 009): không desktop, không phiên người dùng, không mạng, không credential, vòng đời theo cây run.

### Template

- `tools.yaml`: `- tool_id: sandbox_run` (built-in, không connector/params; `agents/tool_catalog.py`, risk tier R, `required_actions` = `source.read` trên `sandbox_run`). Agent nào có sandbox do `tools` của agent quyết định; không agent nào có mặc định.
- Binding tool MCP nhận `result: file` (mặc định `context`; không ghi khi là `context` nên digest Template cũ không đổi, `template/model.py` `ToolBinding.result`): kết quả tool lưu thành file của run, model chỉ thấy tóm tắt.
- Validator (`template/validate.py`, acceptance 1, 6): `sandbox_run` chỉ bind cho agent có `model_ref` provider `openai` (`template/loader.load_model_providers`); `CAI_SANDBOX_BACKEND=off` mà có agent bind `sandbox_run` → lỗi `agents/<id>.yaml: tools[j]: sandbox_run cần sandbox được bật ở deployment …` lúc seed/lưu Template (không lặng lẽ bỏ tool; binding trong `tools.yaml` mà không agent nào dùng vẫn hợp lệ); `result: file` chỉ cho tool connector `mcp` đọc (R/RX) → lỗi `tools.yaml: tools[i].result`.
- Policy (`template/policy.py`): agent bind `sandbox_run` → `source.read` trên `sandbox_run` (cho agent, và cho requester có `agent.execute` trên agent hoặc agent giao việc cho nó, bắc cầu) như tool khác. Nguồn `sandbox:<call_id>` quy về resource `sandbox_run` (`domain/sources.source_resource_id`).
- Template test `backend/tests/fixtures/templates/_sample_sandbox` (`org-sample-sandbox`, người tổng hợp `user-sandbox-owner`, `user-sandbox-lead-only`): `data-lead` (giao việc `ticket-analyst`) và `ticket-analyst`, cả hai có `ticket_export` (`result: file`, tool `export_tickets` của fixture MCP: 48 dòng CSV tổng hợp) và `sandbox_run`. Tách khỏi `_sample`/`_sample_b` vì seed Template bind `sandbox_run` bị từ chối khi sandbox tắt (mặc định ở `CAI_ENV=test`), nên thêm vào `_sample_b` sẽ làm hỏng mọi test/E2E đang seed `_sample_b`. Không nằm trong `template:seed-samples` và E2E; seed tay (cần fixture MCP server và sandbox bật):

```bash
CAI_SANDBOX_BACKEND=openai_code_interpreter npm run template:seed -- backend/tests/fixtures/templates/_sample_sandbox --org org-sample-sandbox --people backend/tests/fixtures/people/people.yaml
```

### File của run (`run_files`, migration 0024)

- Bảng `run_files`: thuộc run gốc (`root_run_id`), `run_id` là run tạo file; `origin` (`tool_call`, `sandbox`, `attachment` — bản chép file hội thoại, §26), `origin_source_id` (nguồn cite được đã tạo file: `mcp:<tool_id>:<call_id>` hoặc `sandbox:<call_id>`), tên, mime, kích thước, digest SHA-256, số dòng/cột (CSV có header hoặc JSON mảng object, `harness/runtime/sandbox.describe_table`), nội dung (`content` BYTEA — blob store của platform, không vào context), id bản đã upload lên provider và thời điểm đã xóa bản đó.
- `result: file` (`integrations/mcp_gateway.py` `_file_result`): cùng gate `tool.execute` (binding, args, quyền, drift, egress, credential, audit `tool_call`); trần ký tự output không áp, thay bằng `CAI_SANDBOX_MAX_FILE_BYTES` (trần byte response nới thành 3 × trần file). Evidence `mcp:<tool_id>:<call_id>` chỉ mang tóm tắt JSON (`file_id`, tên, mime, kích thước, số dòng, cột, sha256; thêm `meta` = `structuredContent` của kết quả nếu là object JSON ≤ `FILE_META_MAX_CHARS` (2000) ký tự, quá thì bỏ kèm ghi chú — Spec 028: mốc dữ liệu, số dòng bị cắt; file vẫn chỉ là phần văn bản). Vượt trần file → lỗi `response_too_large`; vượt `CAI_SANDBOX_MAX_FILES_PER_RUN` file của run hoặc `MAX_FILES_PER_TREE` (100) file của cây run → `not_allowed`, thông điệp chỉ cách dùng lại file đã có (`persistence/sandbox.PgRunFiles`, R-03).
- Attachment của hội thoại: có từ Spec 026 (§26); file hội thoại được đưa cho run chép thành `run_files` `origin = attachment` khi agent có sandbox.
- **File run thấy được** (`PgSandboxStore.visible_files`): file của chính run và của các run con/cháu đã kết thúc (kết quả giao việc đã trả về). Không có file của run cha hay run anh em, trừ file tái dùng (Spec 052) và file cha truyền qua `input_refs` (`rf_<id>`, R-03, §46). Mỗi lượt, từng file còn phải qua `source.read` hiện hành trên `origin_source_id` (requester ∩ agent ∩ task, `PlatformServices.authorize`, có audit; `runner.sandbox_runtime`); file không qua thì không vào container (acceptance 4).

### Container và lượt model

| Bước | Nơi | Ghi chú |
| --- | --- | --- |
| Chuẩn bị | `harness/runtime/sandbox/runtime.py` `SandboxRuntime.open` | Mỗi lượt model của agent có `sandbox_run`. File được phép → container của run: dùng lại container `active` nếu còn sống và chỉ gắn file vẫn được phép; file mới upload (Files API, `purpose=user_data`, hạn cứng 30 ngày) rồi gắn thêm. Container gắn file run không còn được phép thấy → container cũ `retired`, tạo container mới |
| Container | `harness/runtime/sandbox/openai_backend.py` | `containers.create(file_ids, expires_after last_active_at 20 phút, network_policy disabled)`. Hết hạn (`retrieve` → `expired`/404) → tạo lại và gắn lại file đã upload, không upload lại (acceptance 5) |
| Request | `harness/runtime/openai_model.py` | Thêm `tools=[{"type": "code_interpreter", "container": <id>}]` và `include=["code_interpreter_call.outputs"]`. Prompt thêm danh sách file (tên, file_id, mime, số dòng, cột; file nằm trong `/mnt/data` và provider thêm tiền tố vào tên, nên prompt hướng dẫn tìm bằng `glob('/mnt/data/*<tên>')`) và "số liệu tính trong sandbox là phân tích thăm dò; chỉ số chính thức lấy từ tool được chỉ định". Request lỗi vì container hết hạn giữa chừng (`container_gone`) → tạo lại, gọi lại đúng một lần. Nhiều lần chạy code trong một lượt vẫn là **một** bước model (budget Spec 015) |
| Sau response | `SandboxRuntime.finish`, `persistence/sandbox.PgSandboxStore.record_execution` | Mỗi `code_interpreter_call` → dòng `sandbox_executions` (code đầy đủ, output log, file đã gắn: id, tên, digest, nguồn; file sinh ra; trạng thái; thời lượng của cả lượt model) + audit `sandbox.exec` (`resource_id=sandbox_run`, `call_id`, `connector=openai_code_interpreter`, `payload_digest` = sha256 code, `reason_code` = trạng thái) trong cùng transaction. Lỗi ghi → outcome `failure` `sandbox_record_failed` (không đi tiếp khi thiếu audit). File code sinh ra (file trong container có `source=assistant`) tải về thành `run_files` (`origin=sandbox`, gắn với lần chạy cuối của lượt), trong trần file/số file |
| Kết quả | `publish_results` → `graphs._model_step` | Mỗi lần chạy thành `ToolCallResult` (`tool_id=sandbox_run`, `call_id` của provider, evidence `sandbox:<call_id>`, locator `sandbox://<call_id>?inputs=<nguồn file đầu vào>`, excerpt code + output ≤ 8000 ký tự, ghi chú "phân tích thăm dò"); lần chạy lỗi là `status=error`. Graph gộp vào `tool_results` cùng update với outcome nên outcome của chính lượt đó cite được; evidence rule `tool: sandbox_run` áp như tool khác; kết quả trả cha qua `ChildResult.tool_results`. Node graph không đổi nên `GRAPH_VERSION` giữ 3 |
| Cite | `openai_model._resolve_turn_refs` | Model chưa biết `call_id` trong lượt đang chạy: cite lần chạy thứ n của lượt bằng `sandbox:turn-<n>`, port quy đổi sang `sandbox:<call_id>` trước khi validate outcome. Lượt sau cite ID thật trong `tool_results` |
| Kiểm lại quyền | `harness/runtime/context_access.py` | Mỗi lượt model: `source.read` trên `sandbox:<call_id>` (→ `sandbox_run`) và trên từng nguồn đầu vào ghi trong locator |

- Một container cho **mỗi run dùng sandbox** trong cây, không phải một container cho cả cây như Spec 024 §3 viết: container thấy mọi file đã gắn, nên dùng chung cho cả cây sẽ cho run con/anh em thấy file của nhau, trái §2 và acceptance 4. Vòng đời, retention và dọn vẫn tính theo cây run.
- Không cần con người duyệt trước khi upload (Q3): quyền đã kiểm ở tool tạo file và kiểm lại mỗi lượt.

### Dọn file trên provider

`persistence/sandbox.SandboxCleaner`, chạy trong vòng worker mỗi 60 giây (`runner.SANDBOX_CLEANUP_INTERVAL_SECONDS`): container `retired` xóa ngay; cây run kết thúc (run gốc `succeeded`/`failed`/`cancelled`) quá `CAI_SANDBOX_FILE_RETENTION_HOURS` → xóa mọi container và file đã upload của cây (`containers.delete`, `files.delete`; 404 coi như đã xóa), ghi `remote_deleted_at` / `status=deleted`. Lỗi dọn → audit `sandbox.cleanup_failed` (`call_id` = id container/file, `reason_code` = loại lỗi), thử lại lượt sau. Nội dung file trong `run_files` giữ lại (blob của platform).

### Cấu hình (ADR 007, `harness/runtime/sandbox/config.py`)

| Biến | Mặc định | Ghi chú |
| --- | --- | --- |
| `CAI_SANDBOX_BACKEND` | `openai_code_interpreter` ở `CAI_ENV=local`, `off` ở môi trường khác | `openai_code_interpreter` hoặc `off`. Model scripted (E2E) không có sandbox |
| `CAI_SANDBOX_MAX_FILE_BYTES` | 5000000 | Trần một file của run; trần cứng 50000000 |
| `CAI_SANDBOX_MAX_FILES_PER_RUN` | 20 | Số file tối đa **một run** (một agent trong cây) được tạo (file tool + file sandbox sinh ra); trần cứng 100. Cả cây run (một request) tối đa `MAX_FILES_PER_TREE` = 100 (trần cứng của platform, không có env). Không tính file đính kèm, `.meta.json` và dòng file tái dùng (Spec 052, R-03, §46) |
| `CAI_SANDBOX_FILE_RETENTION_HOURS` | 0 | 0 = xóa ở lượt dọn kế tiếp sau khi cây run kết thúc; tối đa 720 (hạn cứng 30 ngày phía Files API) |

Giá trị sai → worker dừng khởi động; seed/lưu Template bind `sandbox_run` báo lỗi cấu hình. Giá trị khởi điểm là đề xuất, chưa chốt.

### API, FE

- `RunView.has_sandbox`; `GET /api/v1/runs/{run_id}/sandbox-executions` (quyền đọc như `GET /runs/{id}`; code/output ẩn — `withheld` — khi viewer mất `source.read` trên `sandbox:<call_id>` hoặc nguồn đầu vào; có dòng trong `tests/route_authorization.py`). `GET /sources/sandbox:<call_id>?expected_hash=` dựng lại evidence từ `sandbox_executions` (`task_services/sandbox.py`), kiểm hash và quyền nguồn đầu vào.
- FE: `SandboxPanel.tsx` trong hội thoại cho run (và run con) có `has_sandbox`: số lần chạy + ghi chú thăm dò; "Xem code và output" mở code/output theo từng lần chạy, file đã gắn/sinh ra (chỉ tên; ảnh/biểu đồ không hiển thị). `MessageSources.tsx` mở nguồn `sandbox:` qua source viewer.

### Google `sheets_export`

`tools/mcp_google/server.py`: `sheets_export(spreadsheet_id, sheet)` (chỉ đọc) trả nguyên văn CSV của cả sheet (không cắt 500 ô như `sheets_read`), `sheet` rỗng = sheet đầu tiên, trần riêng `MAX_EXPORT_BYTES` (5000000) → `export_too_large`. Dùng với binding `result: file`. Tool mới cần bật trên trang Kết nối (hoặc khai binding trong Template) mới dùng được.

### Test

`tests/unit/test_code_sandbox.py` (cấu hình; validator: OpenAI-only, `off`, `result: file`; grant + nguồn; `describe_table`; backend với client giả: upload/tạo container không mạng, dùng lại + gắn thêm, hết hạn → tạo lại không upload lại, bỏ container khi quyền đổi, gom lần chạy + output, file sinh ra, dọn/404/lỗi, `container_gone`; runtime: file được phép, trần file sinh ra; model port: tool hosted + include + danh sách file, nội dung file không vào prompt, `sandbox:turn-<n>`, container hết hạn giữa request, lỗi ghi audit, agent không bind; graph: kết quả vào `tool_results` cùng lượt; gateway `result: file`), `test_mcp_google.py` (`sheets_export`), `tests/integration/test_code_sandbox_flow.py` (PostgreSQL + HTTP + runner + fixture MCP, client OpenAI giả: luồng đầy đủ export → file → sandbox → audit + citation + source viewer + API trace, cô lập cha/con, container hết hạn, dọn theo retention + lỗi dọn có audit, seed bị từ chối khi `off`), FE `SandboxPanel.test.tsx`, `ConversationView.test.tsx`, `MessageSources.test.tsx`. Client giả: `backend/tests/sandbox_support.py`. Smoke thật: mục kiểm chứng của Spec 024.

### Giới hạn

- Chỉ OpenAI Code Interpreter; không có backend khác. Model scripted của E2E không chạy sandbox (chưa có E2E cho sandbox).
- Nguồn `sandbox:` do chính run gốc chạy (không qua run con) không nằm trong `source_refs` của message (message chỉ mang lineage từ kết quả con, giống tool MCP của run gốc); citation vẫn được kiểm và audit, xem được ở API trace.
- Thời lượng ghi cho mỗi lần chạy là của cả lượt model (provider không báo thời lượng từng lần). File code sinh ra gắn với lần chạy cuối của lượt.
- File của một cây run không dùng lại cho câu hỏi sau trong cùng hội thoại (cây run mới tạo file mới); retention chỉ giữ bản trên provider.
- Ảnh/biểu đồ sandbox sinh ra chỉ lưu file, không hiển thị.
- `CAI_SANDBOX_MAX_FILES_PER_RUN` tính theo từng run từ R-03 (04/10/2026); cả cây run còn trần cứng 100 file.

## 25. Dòng hoạt động của run và "Đang suy nghĩ…" (Spec 025)

Người xem run thấy từng bước khi run đang chạy (bước model, giao việc, tool, sandbox), kèm thời lượng và budget cây; mỗi bước model có "Đang suy nghĩ…"/"Đã suy nghĩ x giây", bấm mở tóm tắt suy nghĩ (reasoning summary) của model.

### Harness (`harness/runtime/activity.py`)

- `ActivityPort` (inject vào `build_agent_graph(activity=…)` và `Coordinator(activity=…)`): `step_started`/`step_finished` quanh mỗi lần gọi model (`step_no` = lượt model thứ n của run, kể cả lượt sửa output/lượt gọi lại sau từ chối), `tool_started`/`tool_finished` quanh node `run_tool` (built-in `metrics_query`/`knowledge_search` và tool connector), `sandbox_executed` cho mỗi lần chạy code của lượt (Spec 024), `delegation_dispatched` khi orchestrator tạo child run. Mọi lời gọi qua `safely`: lỗi ghi chỉ log, không làm hỏng run.
- `outcome_kind` gọn: `tool_call` (tool_request/tool_call), `delegate` (kể cả open_debate), `ask` (human_request input/access, step_approval), `effect` (human_request approval), `final` (kể cả debate_assessment/summary), `failed`.
- Tool: args rút gọn tối đa 200 ký tự (`TOOL_ARGS_PREVIEW_CHARS`; knowledge chỉ `query` + `corpus_refs`), không mang kết quả; chỉ số ký tự kết quả, `quality_flag`/`status` nghiệp vụ đọc từ đầu payload tool nếu có (khác `ok`/`OK` → `warning`), `denied` (chờ quyền hoặc corpus đã bị từ chối), `waiting` (corpus cần duyệt).
- `ReasoningCapture` (contextvar `reasoning_sink`, như sink câu trả lời Spec 021): model port đẩy delta (`emit`) và bản đầy đủ (`complete`); `summary()` ưu tiên bản đầy đủ, cắt theo `CAI_REASONING_SUMMARY_MAX_CHARS`. Tóm tắt chỉ đi ra port hoạt động: không vào outcome/state/checkpoint nên không vào context lượt sau, không phải nguồn/evidence.

### Model

- `OpenAIModelPort(reasoning_summary=…)`: lượt có capture gửi `reasoning: {summary: <mode>}` và chạy qua Responses streaming (cả run con), đọc `response.reasoning_summary_text.delta` (đoạn mới qua `reasoning_summary_part.added`) và bản đầy đủ từ output item `reasoning`. Request bị từ chối vì tham số `reasoning` (`BadRequestError` nhắc `reasoning`: model không phải reasoning model, tổ chức chưa được phép tóm tắt) → gọi lại không có tham số, nhớ theo model. Giữ nguyên tool hosted `code_interpreter` (Spec 024).
- Model scripted (E2E): rule có `reasoning_summary` (tùy chọn) phát tóm tắt giả từng từ theo `stream_delay_ms` vào capture nếu graph mở.

### Lưu và event (`persistence/run_activity.py`, migration 0025)

- Bảng `run_steps`: một dòng mỗi bước (`kind`: `model_step`, `tool_call`, `sandbox_exec`, `delegation`), `step_id` tất định (`<run>:step:<n>`, `<run>:tool:<n>`, `<run>:sandbox:<call_id>`, `<parent>:delegation:<assignment>`) nên chạy lại node sau crash/chờ quyền ghi đè đúng dòng; `root_run_id`, `status`, `outcome_kind`, `detail` (tool_id, args rút gọn, cờ chất lượng, số ký tự kết quả, dòng code đầu, child run, objective rút gọn, `tree_steps_used`/`tree_budget`, `reasoning`), `reasoning_summary`, thời điểm, `duration_ms`, `version`.
- Cùng transaction ghi event outbox (`aggregate_type = run_step`, version = version của dòng): `run.step_started`, `run.step_finished` (`reasoning_summary_ref` = `step_id` khi có tóm tắt; tóm tắt không nằm trong event), `tool.call_started`, `tool.call_finished`, `sandbox.exec`, `assignment.dispatched`. Audience = conversation của run gốc (run không thuộc conversation chỉ lưu dòng, không phát event). Luật quyền stream: member của conversation, như `run.status_changed` (= quyền đọc run, Q1/Q2).
- Sau mỗi lần ghi, `PgRunActivity` gọi `OutboxDispatcher.dispatch_once` ngay: vòng worker chỉ phát outbox giữa các lượt xử lý, mà một lượt có thể kéo dài cả run (K1 ~60 giây), nên không phát ngay thì người xem phải đợi run xong.
- Delta tóm tắt đang sinh: frame tạm `run.reasoning_delta` (`conversation_id`, `run_id`, `root_run_id`, `step_no`, `stream_id`, `seq`, `delta`, `done`) đi chung kênh NOTIFY của Spec 021 (`frame` trong payload), không id, không replay; API kiểm membership conversation như `message.delta`. API mở kênh LISTEN khi `CAI_ANSWER_STREAMING` bật hoặc `CAI_REASONING_SUMMARY` khác `off`.
- Worker gắn run vào request ngay khi tạo run gốc (`start_run(on_created=…)`), trước lượt model đầu, để web mở dòng hoạt động từ bước đầu.

### API, FE

- `GET /api/v1/runs/{run_id}/activity` → `RunActivityView` (các bước của run và mọi run con theo thứ tự bắt đầu, kèm `reasoning_summary`); quyền đọc như `GET /runs/{id}` (`get_run` → `authorize`), có dòng trong `tests/route_authorization.py`.
- `useWorkspaceStream`: event dòng hoạt động không tăng `revision` (có thể hàng trăm mỗi run; tránh đọc lại cả workspace), chỉ báo `subscribeActivity(rootRunId)`; riêng bước 1 của run gốc tăng `revision` một lần để hội thoại biết run của request. `run.reasoning_delta` qua `subscribeReasoningDeltas`. Cursor vẫn theo `id` (replay `Last-Event-ID`).
- `useRunActivity`: đọc lại GET khi có signal (gom 200 ms), khi reconnect/reset, và theo `POLL_INTERVAL_MS` khi SSE không sống trong lúc run chạy; ghép delta tóm tắt theo `run_id + step_no` (hụt seq → bỏ phần tạm).
- `RunTimeline.tsx`: dưới khối hoạt động khi đang chạy — một dòng thu gọn ("Agent · việc đang làm · mm:ss · 6/48 bước"), bấm mở cây (bước model, giao việc → nhánh run con, tool ✓/⚠/✗ + args rút gọn + thời lượng, sandbox dòng code đầu → bấm mở code/output qua `sandbox-executions`). Bước model "Đang suy nghĩ…" (mờ, nhấp nháy) / "Đã suy nghĩ x giây", bấm mở tóm tắt (stream khi đang chạy, bản lưu khi xong) kèm ghi chú "có thể không khớp hoàn toàn hành động"; không có tóm tắt (tắt, model không hỗ trợ) thì chỉ còn chữ. Run xong thu lại dưới câu trả lời ("Xem các bước"). i18n vi/en (`timeline.*`).

### Cấu hình (ADR 007, `runtime_config.py`)

| Biến | Mặc định | Ghi chú |
| --- | --- | --- |
| `CAI_REASONING_SUMMARY` | `off` ở `CAI_ENV=production`, `auto` ở môi trường khác | `off` \| `auto` \| `detailed`; giá trị lạ → API/worker dừng khởi động |
| `CAI_REASONING_SUMMARY_MAX_CHARS` | 8000 | Độ dài tối đa tóm tắt lưu theo bước; 1..50000 |

### Test

`tests/unit/test_run_activity.py` (event theo bước/tool/giao việc/sandbox trên harness in-memory, lỗi port không làm hỏng run, tóm tắt lưu theo bước và không vào context/checkpoint, tắt → không có capture, cắt độ dài, args rút gọn, facts kết quả tool, model port: tham số reasoning + stream delta + bản đầy đủ + model từ chối, scripted, cấu hình, wire event/frame); `tests/integration/test_run_activity_flow.py` (cây giống K1 trên PostgreSQL + runner: thứ tự dòng + budget + event đã phát ngay, replay theo cursor giữa chừng, người không đọc được run: GET 403 và không nhận event/delta, `off`, delta tới member); FE `RunTimeline.test.tsx`, `useRunActivity.test.ts`; E2E `tests/e2e/run-activity.spec.ts` (script `model-scripts/run-activity.json`).

### Giới hạn

- Run không thuộc conversation (routine/task) có dòng `run_steps` và GET, nhưng không phát event (audience conversation).
- Effect tool sau duyệt (Spec 022) và truy xuất corpus full_context đầu run không thành dòng tool.
- Không có "chờ người" riêng trong cây: trạng thái chờ lấy từ `RunView` (dòng thu gọn hiện "đang chờ người").
- Tóm tắt suy nghĩ phụ thuộc model/tổ chức OpenAI; không có thì chỉ còn chữ "Đang suy nghĩ…".

## 26. Tải file lên hội thoại (Spec 026)

[Spec 026](../specs/026-file-upload.md). Người dùng đính kèm file (CSV, XLSX, TXT, MD, JSON, PNG, JPG) vào tin nhắn/reply; file thuộc hội thoại, giữ lâu dài, đính kèm lại được trong chính hội thoại đó; agent nhận tin dùng file theo loại: bảng → sandbox (Spec 024), văn bản → `files_read`, ảnh → input ảnh của model.

### Lưu trữ (migration 0026, `persistence/conversation_files.py`)

- Bảng `conversation_files`: `file_id` (`cf_<uuid hex>`), org, hội thoại, `uploader_ref`, `name` (đã làm sạch: bỏ đường dẫn, ký tự điều khiển, NFC, ≤ 200 ký tự), `mime_type`, `kind` (`table`/`text`/`image`), `size_bytes`, `sha256`, `content` (BYTEA), `table_meta` (số dòng không tính tiêu đề, số cột, tên cột, sheet, ≤ 20 dòng đầu), `created_at`, `deleted_at`/`deleted_by` (xóa mềm; nội dung giữ lại). `messages.attachment_refs` (JSONB, mặc định `[]`).
- Nội dung đi qua `ConversationFileContent` (kho blob theo org + sha256, ghi trước dòng metadata — Spec 064, §55); dòng cũ còn byte trong cột `content` vẫn đọc từ PostgreSQL. Đổi sang object storage chỉ thay `BlobStore`.
- Kiểm loại (`domain/uploads.py`): đuôi **và** nội dung thật — PNG/JPG theo magic bytes; XLSX là zip có `[Content_Types].xml` + `xl/workbook.xml`, trần giải nén 200 MB / 10000 mục, XML có DOCTYPE/ENTITY bị từ chối, đọc bằng `zipfile` + ElementTree (không thêm dependency); CSV/TXT/MD/JSON là UTF-8 hợp lệ (bỏ BOM, không có NUL), JSON parse được, CSV có ít nhất dòng tiêu đề. XLSX: metadata lấy sheet đầu (dòng đầu là tiêu đề), `sheets` liệt kê mọi sheet.

### API (`api/v1.py`, `task_services/files.py`)

| Route | Quyền | Ghi chú |
| --- | --- | --- |
| `POST /conversations/{id}/files` (multipart, phần `file`) | Thành viên + `conversation.read` **trước khi đọc body**; rồi `conversation.write` bind digest (tên + sha256) | 201 `ConversationFileView` (PDF/DOCX có `text_meta`, Spec 169). 415 `file_type_not_allowed`; 422 `file_content_mismatch`/`file_empty`/`file_missing`/`invalid_multipart`/`file_encrypted`/`file_unreadable`; 503 `document_text_busy`; 413 `file_too_large` (theo `Content-Length`, rồi theo byte đã đọc); 411 `length_required`. Idempotent theo Idempotency-Key (cùng key, khác file → 409). Audit `file.uploaded` |
| `GET /conversations/{id}/files` | Như đọc hội thoại | File chưa xóa, mới nhất trước (không có dòng preview) |
| `GET /files/{file_id}/content` | Như đọc hội thoại chứa file | `Content-Disposition: attachment` (`?disposition=inline` chỉ có tác dụng với ảnh), `X-Content-Type-Options: nosniff`, `Cache-Control: private, no-store`, CSP `sandbox`. File đã xóa → 410 `file_deleted` |
| `DELETE /files/{file_id}` | Người tải lên (còn đọc được hội thoại) hoặc quản trị org (`admin.view` trên org) | Xóa mềm; gọi lại trả trạng thái hiện tại. Audit `file.deleted` |

- Cả bốn route có dòng trong `tests/route_authorization.py` (member không role: 403).
- `attachment_refs` của `POST /conversations/{id}/messages` và `POST /runs/{id}/replies`: bỏ trùng, ≤ `CAI_UPLOAD_MAX_FILES_PER_MESSAGE` (422 `too_many_attachments`), mỗi file phải thuộc **chính** hội thoại đó và chưa xóa (422 `attachment_invalid`; không phân biệt "không có" với "của hội thoại khác"). Kiểm sau quyền gửi tin/reply. Digest idempotency của tin nhắn/reply chỉ thêm `attachment_refs` khi có file, nên digest cũ không đổi.
- `Message.attachments`: metadata file đính kèm (tên, mime, loại, kích thước, `deleted`) cho web; tin bị ẩn vì mất quyền nguồn thì rỗng.
- Audit: `resource_type = file`, `resource_id = file_id`, `payload_digest = sha256:<hex>`, `reason_code` = loại file; tên/kích thước nằm ở dòng `conversation_files` cùng `file_id` (bảng audit không chứa nội dung hay tên).

### Tài liệu PDF/DOCX (Spec 169, migration 0080)

- Nhận `.pdf` và `.docx` (loại `text`, mime gốc). Kiểm nhanh trong process API (`domain/documents.looks_like`: `%PDF-`
  trong 1024 byte đầu; DOCX là zip có `word/document.xml`, trần giải nén như XLSX), rồi rút chữ trong **process con**
  (`task_services/document_text.py` → `python -m task_services.document_text_worker`): trần bộ nhớ 512 MB, trần CPU và
  thời gian `CAI_DOCUMENT_TEXT_TIMEOUT_SECONDS`, env tối thiểu (không secret), tối đa `CAI_DOCUMENT_TEXT_CONCURRENCY`
  process cùng lúc mỗi process API (hết chỗ → 503 `document_text_busy`).
- PDF (pypdf): chữ từng trang, mỗi trang mở đầu `--- Trang N ---`, tối đa 1000 trang; mật khẩu mở → 422
  `file_encrypted`; chỉ đặt quyền thì đọc được; bản scan → chữ rỗng (`text_meta.chars = 0`). DOCX (đọc thẳng XML):
  tiêu đề theo tên style gốc → `#`, mục danh sách → `- `, bảng → `| ô | ô |`; bỏ header/footer, chú thích, phần đã xóa.
  Chữ chuẩn NFC, tối đa 1.000.000 ký tự (`truncated`).
- Lưu: file gốc là blob như cũ; chữ là blob riêng `conversation_files.text_sha256` (+ `text_meta` = format, pages, chars,
  truncated). `blob_references()` có cột này nên GC giữ blob chữ. Tải về luôn là file gốc.
- Đọc: `ConversationFileContent.read_text` (chữ đã rút, hoặc decode UTF-8 với file văn bản; tài liệu không có chữ → rỗng).
  `files_read` (đính kèm và file hội thoại, kể cả bản chép `rf_` trong `/work`), source viewer và mô tả cho model
  (`describe_for_model`: số trang, số ký tự hoặc "không có lớp chữ") dùng phần chữ này; ghi chú cho model nói hình,
  biểu đồ, bố cục không có trong chữ. File agent lưu (`files_save`) dạng PDF/DOCX vẫn là `file` (không rút chữ).
- Web: nhận `.pdf`, `.docx`; chip hiện "Đang đọc chữ…" sau khi gửi xong byte, rồi "N trang"; bản scan và tài liệu bị cắt
  có cảnh báo; panel file hiện số trang.

### Nguồn `file:<file_id>` và quyền

- `PlatformServices.authorize(..., SOURCE, "file:<file_id>")` không đi qua grant Template (`_authorize_file_source`): file chưa xóa, requester (người khởi tạo run, hoặc viewer) là thành viên hội thoại chứa file + `conversation.read` (có audit), và với context của run: file phải được đưa cho run đó hoặc một run con của nó (`visible_in_tree`). Deny nào cũng ghi audit `authorization:source.read` kèm lý do (`file_unavailable`, `conversation_not_member`, `file_not_offered`).
- **History lượt sau (B-1, audit 01/10/2026):** nguồn `file:` của message history (lượt trước cùng hội thoại) kiểm ở mức hội thoại (`authorize_history_source`): file thuộc chính hội thoại của run (khác → `file_not_in_conversation`), chưa xóa, chủ hội thoại + `conversation.read`; không đòi file được đưa cho cây run mới. Message có nguồn không còn đọc được được thay bằng ghi chú, run không chờ quyền (§19 mục 8).
- **File run thấy** (`visible_file_ids`): run gốc thấy file đính kèm tin nhắn tạo request của nó; mọi run thấy file đính kèm reply gửi cho chính nó; run con chỉ thấy file cha truyền trong `input_refs` của assignment (`file:<file_id>`, hoặc `cf_…` trần) **mà cha cũng thấy**. File đã xóa không còn được thấy. Tin nhắn sau không tự thấy file của tin trước: người dùng đính kèm lại (panel file).
- Source viewer `GET /sources/file:<file_id>?expected_hash=<sha256>`: kind `file`, body = mô tả + ≤ 8000 ký tự đầu (văn bản), `rows` = dòng đầu (bảng).

### Harness

| Phần | Nơi | Ghi chú |
| --- | --- | --- |
| Context | `harness/runtime/attachments.AttachmentContextModel` (trong `AuthorizedContextModel`, sau `ToolContextModel`) | Mỗi lượt: `ModelContext.attachments` (tên, loại, mime, kích thước, số dòng/cột, cột, sheet; `preview_rows` = `CAI_UPLOAD_TABLE_PREVIEW_ROWS` dòng đầu chỉ khi agent không có sandbox bật; `in_sandbox`, `readable`, `image_attached`, `notes` hạn chế). Nội dung không vào context. Mỗi file còn là `ToolCallResult` `tool_id = attachment` (evidence `file:<file_id>` chỉ có mô tả) gộp vào `tool_results` qua `publish_results` (cùng bucket với sandbox, bỏ trùng theo tool_id + call_id) để cite được ngay lượt đó và trả cha qua `ChildResult.tool_results` |
| `files_read` (thay `files_read`, Spec 063) | `FileReader` (`serves` + `files_read`), `graphs._run_tool` (outcome `tool_request` `tool=files_read`, `conversation_files_query {op: read, file_id, offset, limit}`; file văn bản được đưa cho run đi qua `FileReader`, file khác qua `ConversationFilesTool`) | Chỉ file văn bản được đưa cho run; đoạn theo ký tự, trần mỗi lượt = `CAI_MCP_MAX_OUTPUT_CHARS`; kết quả `tool_id = files_read`, evidence `file:<file_id>` (`passage_locator = chars:<a>-<b>`, `content_hash` = sha256 cả file), ghi chú offset tiếp theo khi còn nội dung. Không được đưa/đã xóa/không phải văn bản → `status=error`; requester mất quyền đọc hội thoại → `denied` (run chờ quyền). Dòng hoạt động (Spec 025) hiện như tool khác (args rút gọn) |
| Ảnh | `OpenAIModelPort(attachment_content=…)` | Ảnh `image_attached` gửi kèm **mỗi lượt** của run được đưa file: `input` thành một message `user` gồm `input_text` (context JSON) + `input_image` (data URL). Tổng ≤ 20 MB ảnh mỗi lượt. `configs/models.json` khai `"image_input": false` cho model không nhận ảnh → chỉ metadata + ghi chú (không khai: nhận ảnh) |
| Sandbox | `persistence/sandbox.PgSandboxStore.attach_conversation_files` (gọi trong `visible_files`) | File được đưa cho run chép một lần thành `run_files` `origin = attachment`, `origin_source_id = file:<file_id>`, `call_id = file_id`, tên ASCII (bỏ dấu); rồi vào container như file run khác (kiểm `source.read` trên `file:` mỗi lượt). Không áp `CAI_SANDBOX_MAX_FILE_BYTES`, không tính vào `CAI_SANDBOX_MAX_FILES_PER_RUN`. Mọi loại file vào sandbox nếu agent có `sandbox_run`. Lần chạy code dùng file này hiện tên file trong `sandbox-executions` và dòng hoạt động |
| Validator | `template/model.ToolBinding`, `agents/tool_catalog` | `files_read` built-in (tier R, không grant Template), không connector/params; agent khai `files_read` cần binding trong `tools.yaml`; `attachment` là tool ID dành riêng |
| Scripted (E2E) | `harness/runtime/scripted_model.py` | Field `attachments` cho `when`/`unless`; `{attachments}`; `$attachment_source_ids` |

### Web

- `useConversation`: chip file giữ ở hook (không mất khi hội thoại mới vừa được tạo): `attachFiles` (kiểm đuôi ở web, tạo hội thoại nếu chưa có, tải lên qua `XMLHttpRequest` để có tiến độ), `attachExisting`, `removeAttachment`; gửi tin/reply kèm `attachment_refs` của chip đã xong; đang tải lên thì chưa gửi được.
- `FileAttachments.tsx`: `ComposerAttachmentChips` (tên, kích thước, thanh tiến độ, lỗi theo mã, nút bỏ), `MessageAttachments` (ảnh: thumbnail tải bằng API có danh tính rồi object URL; file khác: biểu tượng + tên, bấm tải về; đã xóa: "file đã xóa"), `ConversationFilesPanel` (menu "+" → "File của hội thoại": đính kèm lại, xóa file mình tải lên), kéo thả vào khung soạn tin (`useFileDrop`). Nút ghim cạnh nút "+". i18n vi/en (`files.*`).

### Cấu hình (ADR 007, `runtime_config.py`)

| Biến | Mặc định | Ghi chú |
| --- | --- | --- |
| `CAI_UPLOAD_MAX_BYTES` | 20000000 | Trần byte một file (Project Lead chọn 20 MB); trần cứng 50000000 |
| `CAI_UPLOAD_MAX_FILES_PER_MESSAGE` | 5 | File đính kèm tối đa mỗi tin nhắn/reply; tối đa 20. Đề xuất, chưa chốt |
| `CAI_UPLOAD_TABLE_PREVIEW_ROWS` | 5 | Dòng đầu của bảng vào context khi agent không có sandbox; tối đa 20. Đề xuất, chưa chốt |
| `CAI_DOCUMENT_TEXT_TIMEOUT_SECONDS` | 30 | Spec 169: thời gian và CPU tối đa rút chữ một PDF/DOCX; tối đa 120 |
| `CAI_DOCUMENT_TEXT_CONCURRENCY` | 2 | Spec 169: process rút chữ cùng lúc mỗi process API (mỗi process tối đa 512 MB); tối đa 32 |

Giá trị sai → route trả 503 `dependency_unavailable` (API) / worker dừng khởi động.

### Test

`tests/unit/test_file_upload.py` (loại, giả đuôi, nội dung hỏng, XLSX zip/DOCTYPE, metadata bảng, tên file, cấu hình, nguồn `file:`, validator `files_read`/`attachment`, Context Builder: metadata/preview/sandbox/ảnh/nguồn cite được, `files_read` theo đoạn, ảnh vào request, model không nhận ảnh, scripted), `tests/integration/test_file_upload_flow.py` (PostgreSQL + HTTP + runner, client OpenAI giả: quyền tải lên/liệt kê/tải về/xóa + audit + 410; `attachment_refs` khác hội thoại/đã xóa/quá số; điều phối → `files_read` + ảnh → giao agent sandbox (CSV trong container) và agent không tool (preview), con chỉ thấy file được truyền, file hội thoại khác không lọt; source viewer; dùng lại file ở tin sau; reply kèm file tới run đang chờ), route coverage. Web: `FileAttachments.test.tsx`, `useConversationAttachments.test.ts`, `ConversationView.test.tsx`. E2E `tests/e2e/file-upload.spec.ts` (script `model-scripts/file-upload.json`). Spec 169: `tests/unit/test_documents.py`, `tests/integration/test_document_upload.py`, E2E `tests/e2e/documents.spec.ts` (`@ns:CV-3`, script `model-scripts/documents.json`), tài liệu mẫu `backend/tests/fixtures/documents/`. Template test `templates/_sample_files` (`org-sample-files`; người tổng hợp `user-files-owner`, `user-files-other`, `user-files-admin`); seed tay cần `CAI_SANDBOX_BACKEND=openai_code_interpreter`.

### Giới hạn

- Tin nhắn vẫn cần chữ (không gửi file mà không kèm chữ). Mỗi request tải lên một file.
- Agent chỉ thấy file của tin nhắn/reply đang xử lý (và file cha truyền); history của lượt trước không mang danh sách file.
- File bị xóa trong lúc run đang chạy: evidence `file:` đã vào context bị kiểm lại mỗi lượt nên run chuyển sang chờ quyền (`access`), không tự bỏ file (theo thiết kế; chưa có test riêng).
- Sandbox giữ bản chép file (`run_files`) theo cây run; xóa file hội thoại không xóa bản chép đó (không còn vào container vì kiểm quyền nguồn mỗi lượt).
- Không quét virus, không PDF/DOCX, không xem trước file ngoài ảnh, không object storage (ngoài phạm vi Spec 026).

## 27. DB mock đội xe và connector fleet-db (Spec 028, Spec 035)

Đã xóa ở Spec 178 (giữ làm lịch sử).

[Spec 028](../specs/028-fleet-mock-db-connector-and-sandbox-template.md); bộ sinh v3 của team AI:
[Spec 035](../specs/035-fleet-db-generator-v3.md). Template `green_sm_fleet` kéo dữ liệu **động** mock từ PostgreSQL qua
MCP server trong repo và tính trong sandbox (§24); 13 danh mục ổn định là Google Sheet trên Drive (connector Google).
MCP server fleet cũ (`tools/mcp_fleet`, 9 tool chỉ số, đồng bộ Drive) đã bỏ. Core chỉ thêm `meta` cho kết quả
`result: file` (§24); còn lại nằm ngoài core (`tools/`, Template).

### DB `fleet_mock` (`tools/fleet_db/`, [README](../../tools/fleet_db/README.md))

- Database riêng trên cluster docker local (không dùng DB platform). Bộ sinh v3 của team AI giữ nguyên
  (`generate_fleet_sqlite.py`, `fleet_schema.sql` — SQLite); platform viết bản PostgreSQL: `001_schema.sql` (15 bảng động
  `raw`/`derived`/`planning`, cùng tên bảng/cột với v3), `010_platform_clock.sql` (đồng hồ), `011_platform_access.sql` (view
  `api_*` nhả theo đồng hồ, role/quyền, chú thích view chép từ bảng nguồn, `sim.dataset_info`), `002_smoke_test.sql`.
  Danh mục ổn định không nạp (view v3 không join danh mục); CSV của bộ đủ chép vào `.local/fleet_db/reference/`.
- `npm run fleet:db:setup` (`load_postgres.py setup`): tạo database, chạy 001 + 010 + 011, sinh SQLite tạm bằng bộ sinh
  (seed 250929), nạp vào PostgreSQL **theo tên cột** (thời gian UTC → `timestamptz`, cờ 0/1 → `boolean`), bảng/cột lệch
  giữa hai bên → dừng và liệt kê mọi chỗ lệch; tạo user đăng nhập local cho từng role (mật khẩu ngẫu nhiên →
  `.local/fleet_db/credentials.env`). Chạy lại = xóa và dựng lại (hỏi xác nhận; có kết nối đang mở thì dừng).
  `fleet:db:verify`: 002 trong transaction (ROLLBACK), số dòng + checksum từng bảng so với `expected_dataset.json`, đăng
  nhập bằng user từng role thử quyền, trạng thái đồng hồ. `fleet:db:reset`: xóa database, user đăng nhập, file
  credentials. `--slice-from/--slice-to`: chỉ nạp khoảng ngày (test); bộ sinh chỉ chạy `daily_data` cho ngày trong khoảng
  (mỗi ngày một chuỗi ngẫu nhiên riêng, tập con đúng của bộ đủ), không còn cache slice. Bộ đủ có 92 ngày tương lai, setup
  chạy `verify_fleet_sqlite.py` trước khi nạp (kết quả ở `sim.dataset_info.sqlite_verify`; `--drop-sqlite` xóa SQLite sau
  khi nạp) — bản sửa đổi Spec 035.
- `npm run fleet:db:shift-to-today -- [--to YYYY-MM-DD] [--dry-run] [--yes]` (`shift_dates.py`): dời mọi cột
  date/timestamp của `raw`/`derived`/`planning` và cột tình huống của `sim` (`data_end`, `frozen_at`, `anchor_sim`,
  `first_day`/`last_day`) N ngày nguyên trong một transaction để ngày tình huống MVP = ngày đích (mặc định hôm nay);
  ngày tình huống ở `sim.dataset_shift`; `--to 2026-09-29` trả về dữ liệu gốc. Mỗi bảng bỏ index/khóa chính → UPDATE →
  dựng lại (khóa ACCESS EXCLUSIVE, `--lock-timeout`), sau đó `VACUUM (ANALYZE)`. Ghi bản dời của 3 CSV danh mục có ngày
  vào `.local/fleet_db/reference-shifted/` để tải đè lên Sheet. `fleet:db:verify` tính digest trên dữ liệu dời ngược.
  Chi tiết: README của `tools/fleet_db`.
- Số đo bộ đủ: Spec 035 §Kiểm chứng.

### Đồng hồ mô phỏng (`010_platform_clock.sql`, `clock.py`)

`sim.clock_control` (một dòng): `mode` real | frozen | accelerated, `frozen_at`, `anchor_sim`, `anchor_wall`, `speed`,
`data_end`. `sim.sim_now()` (một truy vấn, không gọi lồng — view lọc theo giờ/ca gọi hàm cho từng dòng): real →
`now()`, frozen → `frozen_at`, accelerated → `anchor_sim + (now() − anchor_wall) × speed`; luôn ≤ `data_end` (0:00 giờ VN
sau ngày cuối có dữ liệu quan sát; dự báo/kế hoạch các ngày sau vẫn thấy).
`sim.clock_status()` trả mode, giờ mô phỏng, `clamped`. CLI `npm run fleet:clock -- --real | --freeze "…" | --speed N
[--from "…"] | --status` (giờ VN; mốc quá `data_end` bị từ chối) đăng nhập bằng user của role `fleet_test`.

### MCP server `fleet-db` (`tools/mcp_fleet_db/server.py`)

- Streamable HTTP stateless, loopback, cổng 8768 (`npm run mcp:fleet-db`), bearer `CAI_FLEET_DB_MCP_SHARED_TOKEN`; mục
  `fleet-db` trong danh mục local (tier R, `timeout_seconds: 60`). `dev:all` chạy server khi có token (`--no-fleet-db` để bỏ).
- Miền → role: `tinh_trang_xe` → `fleet_tool_a02`, `ha_tang_sac` → `a03`, `nhu_cau_khu_vuc` → `a04`, `kpi` → `a05` (chỉ
  `api_noti_bot.kpi_snapshot`); danh sách view: Spec 035 §4. Miền `shared` (geo, calendar) đã bỏ ở Spec 035. URL theo
  miền: `CAI_FLEET_DB_URL_A02..A05` hoặc file credentials. Mỗi lượt gọi một transaction REPEATABLE READ READ ONLY, `statement_timeout` 25 giây.
- `describe_<miền>(view)` (context): view, chú thích, quy tắc nhả dữ liệu, cột thời gian, bắt buộc khung, số dòng thấy được
  tới `sim_now`, cột (kiểu + chú thích khi xem một view), `sim_now`, `data_end`, `quality_flag`.
- `export_<miền>(view, time_from, time_to, filters, columns, limit)`: CSV (timestamp ISO giờ VN) + `structuredContent`
  (`sim_now`, `clock_mode`, `data_as_of` = mốc mới nhất ≤ `sim_now` trong file, `rows`, `truncated`/`truncated_reason`,
  `time_filter`, `filters`, `release`, `quality_flag`, `limitations`, `dataset`). Mốc chỉ có ngày ở `time_to` = hết ngày
  đó; mốc có giờ = tính cả mốc; cột `ngay` so theo ngày. View lớn bắt buộc khung. `filters` = chuỗi JSON so sánh bằng/nằm
  trong, kiểu lấy từ catalog PostgreSQL. Trần `limit` ≤ 200.000 dòng và byte = `CAI_SANDBOX_MAX_FILE_BYTES` (của server):
  vượt → cắt + gợi ý thu hẹp. Lỗi → `isError` `{"error": {"code"}}`: `unknown_view`, `time_window_required`,
  `invalid_time`, `invalid_filters`, `unknown_column`, `permission_denied`, `database_unavailable`, `query_timeout`,
  `query_failed`. `unknown_view` kèm danh sách view hợp lệ của miền, `unknown_column` kèm danh sách cột hợp lệ của view
  (model thấy qua `limitations` của kết quả lỗi, xem gateway §6).
- View ảo trạng thái tại mốc (review hành vi agent 01/10/2026, AB-03): `fleet_export_vehicles(view=vehicle_status_asof,
  time_to=<mốc>)` → mỗi xe một dòng = lần đổi trạng thái gần nhất ≤ mốc trên toàn lịch sử `vehicle_status_log` (truy vấn
  chạy trên view `api_*` nên vẫn áp available_at ≤ sim_now và role miền; quét khóa nhảy theo index, ~0,1 s trên bộ đủ).
  Không có relation mới trong DB (không cần `fleet:db:setup` lại); mô tả tham số `view` trong inputSchema giữ nguyên
  (digest manifest đã pin không đổi, không cần seed lại Template) — view ảo nêu ở mô tả tool, `describe` và từ điển dữ
  liệu. Mốc chỉ có ngày = hết ngày đó; mốc sau sim_now tính tại sim_now; `filters` áp lên trạng thái tại mốc.
- Tool chỉ số (Spec 028, bổ sung 07/10/2026, Draft): `fleet_get_readiness`, `fleet_list_unready_vehicles` (miền `tinh_trang_xe`),
  `fleet_get_station_metrics` (`ha_tang_sac`), `fleet_get_demand_fulfillment` (`nhu_cau_khu_vuc`) — JSON nhỏ vào context (không file), cùng
  role miền, cùng transaction chỉ đọc và quy tắc mốc (`resolve_moment`, trạng thái tại mốc dùng chung truy vấn của
  `vehicle_status_asof`), khai `data_version` như export. Định nghĩa trùng skill `chi-so-*`; tham số phạm vi `diem_id`
  (danh sách mã) và `nhom_diem` (JSON nhóm → điểm, ví dụ khu vực); lỗi tham số `invalid_argument`. Chi tiết ở docstring
  từng hàm trong server.
- Server khởi động được khi chưa có DB (validate/seed Template chỉ cần `tools/list`); tool trả `database_unavailable`.

### Template, quan sát, test

- Template: [eval/README](../../templates/green_sm_fleet/eval/README.md) (tool/corpus/skill theo agent, phần spec v3 cần team
  AI sửa, điều cần biết khi quan sát). `npm run fleet:db:observe` (`tools/fleet_db/observe.py`) thay `fleet:observe`.
- Test: `tests/unit/test_fleet_db_server.py`, `tests/unit/test_green_sm_template.py`, `tests/unit/test_code_sandbox.py`
  (`meta`), `tests/integration/test_fleet_db.py`, `tests/integration/test_green_sm_flow.py`; fixture phiên
  `fleet_test_db` (`tests/integration/conftest.py`) dựng database `<database test>_fleet` với slice 21/09–14/10/2026
  (8 ngày lịch sử KPI, ngày MVP 29/09, tương lai tới hết đợt E1; vài giây, không cache), server
  kết nối bằng user của database test + `options=-c role=<role miền>` (không tạo user đăng nhập trên cluster).

### Giới hạn

- Không có simulator gia hạn sau ngày cuối của bộ sinh, không job KPI theo lịch (dữ liệu `derived` tính sẵn; snapshot
  06:00/14:00/22:00, mốc cảnh báo MVP END 06:00), không đẩy sự kiện vào cAI.
- Routine A05 theo giờ thật; tua nhanh thì kích A05 bằng tay.
- Danh mục ổn định trên Drive không nhả theo đồng hồ (kể cả `raw__ho_so_phap_ly` có `available_at`) và đọc vào context,
  không thành file trong sandbox.
- Sandbox của A01 thấy file export của agent con (quy tắc §24); Spec 028 giữ `sandbox_run` cho A01.
- Chỉ số tính trong sandbox là phân tích thăm dò (không có tool tất định cho chỉ số chính thức).

## 28. Nhiều worker song song, hàng chờ, hủy request đang chờ, trả lời qua khung soạn (Spec 029, Spec 030)

[Spec 029](../specs/029-parallel-workers-and-queue-status.md) (A: nhiều worker, C: hiện hàng chờ) và phạm vi làm của [Spec 030](../specs/030-optimization-backlog.md) (B1, B3, tốc độ test). Không có migration mới. Quy tắc một request active mỗi hội thoại giữ nguyên.

### Nhiều worker (Spec 029 §1)

- `npm run dev:all` chạy `CAI_WORKER_COUNT` process `dev:worker` (mặc định 2 khi `CAI_ENV=local`, 1 ở môi trường khác; 1..8, sai thì dừng khởi động), log gắn nhãn `[worker-1]`, `[worker-2]`…; `npm run dev:worker` vẫn một process. Mỗi process như trước: claim → chạy tới điểm dừng → lượt sau.
- Việc trong vòng worker và cách chạy song song:

| Việc | N process cùng chạy | Cơ chế |
| --- | --- | --- |
| Claim request | Có | `FOR UPDATE SKIP LOCKED` + partial unique index một request active mỗi hội thoại |
| Reclaim lease hết hạn | Có | Khóa hàng `SKIP LOCKED` + điều kiện lease đã hết hạn |
| Resume (decision, reply, human task, kết quả con) | Có | `begin_pass` (UPDATE có điều kiện lease NULL) + CAS trạng thái run |
| Ghi trạng thái/checkpoint trong lượt | Có | Fencing token (Spec 044): `SELECT … FOR SHARE` dòng request đúng token trong transaction ghi |
| Routine tick | Có | Khóa hàng routine `SKIP LOCKED`, điều kiện `next_scheduled_at` kiểm lại sau khóa, unique occurrence `(org, routine, scheduled_at)` |
| Gán `delivery_seq` outbox | Có | `pg_advisory_xact_lock(DELIVERY_LOCK_KEY)` theo transaction |
| Dọn sandbox trên provider | Chỉ leader | Gọi API provider, không có khóa DB: hai process cùng xóa sẽ ghi audit lỗi giả |
| Proposal hết hạn | Chỉ leader | Run không gắn request không có khóa hàng: hai process có thể ghi trùng notification |
| Retire graph version | Chỉ leader | Như proposal hết hạn |

- Leader (`persistence/leader.WorkerLeader`): process giữ được advisory lock phiên `WORKER_LEADER_LOCK_KEY` trên một connection riêng (AUTOCOMMIT) là leader, giữ tới khi dừng hoặc connection đứt (PostgreSQL tự nhả, process khác nhận ở lượt sau). Không dựa vào số thứ tự process. Leader vẫn claim/resume như worker khác nên việc của leader có thể trễ bằng một lượt xử lý dài; các việc này tính theo giờ (TTL approval, retention sandbox).
- `postgres_checkpointer` chạy `PostgresSaver.setup()` dưới advisory lock (`CHECKPOINT_SETUP_LOCK_KEY`) để N process khởi động cùng lúc không cùng tạo bảng checkpoint.
- Giới hạn tài nguyên: mỗi worker là một process Python + LangGraph (bộ nhớ riêng), một pool SQLAlchemy (mặc định 5 + 10 overflow), một connection checkpointer và (leader) một connection giữ khóa; dispatch song song trong run (`CAI_DISPATCH_MAX_CONCURRENCY`) mở thêm connection ngắn hạn. PostgreSQL local mặc định `max_connections = 100`. Rate limit OpenAI tính theo API key cho mọi worker cộng lại.

### Trạng thái hàng chờ (Spec 029 §2)

- `GET /api/v1/conversations/{id}/requests`: request `queued` có `queue` (`RequestQueueView`): `position` (1 = chạy kế tiếp), `ahead_active` (hội thoại đang có request active phía trước, kể cả khi viewer không được xem chi tiết), `ahead_request_id` + `ahead_status` (`running` | `waiting_human`) của request active phía trước, `wait_reason`, `waiting_on_viewer`, `proposal_id`, `question_message_id`. Không có request active (chờ worker nhận, backoff) thì chỉ có `position` (`ahead_active = false`).
- `ahead_status` tính từ cây run gốc (`persistence/request_waits.blocking_state`, dùng `persistence/run_tree`): lượt đang giữ lease, cây còn run `queued`/`running` hoặc dispatch dở → `running`; cây ở điểm ổn định → `waiting_human` với run chờ nông nhất (run con chờ duyệt cũng tính); cây chỉ chờ việc giao cho người → `waiting_human`, `wait_reason` null.
- Quyền: chi tiết chỉ khi viewer đọc được request phía trước (chính requester, hoặc `authorize(request.read, request:<requester>)`, có audit); không thì chỉ `position` + `ahead_active`. `proposal_id` chỉ khi viewer là người duyệt hoặc requester của run và qua `authorize(approval.read, approval:<người duyệt>)` như `GET /approvals/{id}`. `question_message_id` là message câu hỏi của run chờ input/access (`msg:<run>:wait:<wait>:<revision>`) khi đã có trong hội thoại.
- Không thêm event: `request.status_changed`, `run.status_changed`, `approval.requested` đã làm web đọc lại danh sách request.
- Web (`ConversationView`): dưới tin nhắn đang xếp hàng có một dòng mờ "Đang xếp hàng (thứ n) sau yêu cầu trước — đang chờ bạn duyệt / đang chờ bạn trả lời / yêu cầu trước đang chạy…" kèm link "Mở phiếu duyệt đang chờ" (mở phiếu) hoặc "Xem câu hỏi đang chờ" (cuộn tới message). Không có request active phía trước và đứng đầu hàng (worker sắp nhận) thì không hiện dòng. Request được claim thì dòng này biến mất, khối hoạt động và dòng hoạt động (Spec 025) thay chỗ.

### Hủy request đang chờ người (Spec 030 B1)

- `POST /api/v1/requests/{id}/cancel-waiting` (`CancelRequestCommand`: `expected_version` của request) → `RequestView`. Quyền: `authorize(request.cancel, request:<requester>)` bind digest (request + version). Requester qua owner rule S2; người khác chỉ khi Template cấp `request.cancel` trên requester đó (cùng quy ước hủy human task). Có dòng trong `tests/route_authorization.py`.
- `persistence/request_waits.cancel_waiting_request`, một transaction giữ khóa request: request phải `active`, đúng version, không có lượt giữ lease và cây run ở điểm chờ người (không thì 409). Mọi run chưa kết thúc trong cây → `cancelled` (`failure.code = request_cancelled`, CAS qua `PgRunStore.update_in`; human task do các run đó giao bị hủy như khi run cha dừng); proposal `pending` của cây hết hạn ngay (`expires_at = now()`: không thêm trạng thái proposal nên không cần migration, decision sau đó 409); request `cancelled` với `failure_code = request_cancelled`; audit `request.cancelled_waiting`; event `run.status_changed`, `request.status_changed` qua outbox. Worker không mở được lượt resume trong lúc hủy (`begin_pass` cần status `active` + lease NULL) và sau đó không còn run chờ để resume.
- Harness: `RunState`/`TERMINAL` của orchestrator có thêm `cancelled` (graph không tự đặt; chỉ đường hủy này).
- Web: dưới khối hoạt động của request đang chờ người, requester thấy "Hủy yêu cầu đang chờ" → xác nhận → gọi route rồi đọc lại hội thoại.

### Trả lời qua khung soạn (Spec 030 B3)

- Khung soạn thành câu trả lời chỉ khi request active của **chính viewer** (requester) có run chờ `input`/`access` trong cây: nhãn/placeholder "Trả lời câu hỏi của agent", gửi qua `POST /runs/{id}/replies` với đúng `wait_id`/`wait_revision` của run đó (resume cùng run). Người khác gửi tin, hoặc run đang chờ duyệt (`approval`) → tin nhắn mới, xếp hàng như cũ. Không đổi API.

### Tốc độ test (Spec 030)

- `pytest-xdist` (dev dependency): `npm run test:api` và `npm run test:db` chạy `-n auto --dist loadfile`; `tests/conftest.py` (`pytest_xdist_auto_num_workers`) chọn số worker theo số CPU, tối đa 8 cho unit và 6 cho integration; `PYTEST_XDIST_AUTO_NUM_WORKERS` ghi đè, `-n 0` chạy một process (ví dụ `npm run test:db -- -n 0 tests/integration/test_queue.py`).
- Integration: mỗi worker xdist dùng database riêng `<db>_<worker>` (ví dụ `cai_test_gw0`); `tests/integration/conftest.py` (qua `tests/db_support.py`) tạo database nếu chưa có rồi dựng schema bằng migration như trước. Không có xdist thì dùng đúng database của `CAI_TEST_DATABASE_URL`. `test_migrations.py` (downgrade/upgrade) dùng database riêng `<db>_migrations` để không phụ thuộc dữ liệu file test khác để lại.
- `--durations=30` để xem test chậm (docs/development.md). Số đo trước/sau ghi trong Spec 030.

### Test

`tests/integration/test_parallel_workers_and_queue.py`: hai worker chạy hai request chồng thời gian, không claim/event trùng; nhiều worker rút hàng giữ FIFO mỗi hội thoại; leader giữ/nhả/đứt connection; dispatch outbox đồng thời không trùng/hụt seq; hàng chờ sau phiếu duyệt → duyệt xong thì chạy; `running`/`input`/không có request active; không quyền chỉ thấy vị trí; hủy cây run có run con chờ duyệt + phiếu hết hạn + slot giải phóng + audit/event; 409 khi đang xử lý/sai version; người có grant hủy được, người khác 403. Routine tick đồng thời: `test_routines.py::test_two_scheduler_ticks_submit_only_one_occurrence`; claim đồng thời: `test_queue.py`. Web: `ConversationView.test.tsx` (dòng hàng chờ, link, nút hủy, chế độ trả lời), `useConversation.test.ts` (hủy). E2E `tests/e2e/queue-cancel.spec.ts` (script `model-scripts/sample.json`), `conversation-reply.spec.ts` (nhãn mới). Kiểm tay (không nằm trong bộ test): API + 2 process runner thật, model scripted (~4 giây mỗi run), hai người gửi cùng lúc ở hai hội thoại → cả hai xong sau ~9 giây, mỗi worker nhận một request, một worker là leader; cùng kịch bản với 1 worker → ~18 giây.

### Giới hạn

- Leader cố định tới khi process dừng: việc của leader trễ khi leader đang chạy một lượt dài.
- Người hủy không phải requester: requester không nhận notification riêng (chỉ thấy trạng thái request/run trong hội thoại).
- Không hủy được request đang có lượt xử lý (model/tool đang chạy); chỉ hủy ở điểm chờ người.
- Hội thoại hiện chỉ có một thành viên nên "không có quyền xem request phía trước" chỉ xảy ra khi request trong hội thoại đến từ nguồn khác (test dựng trực tiếp qua queue).
- E2E vẫn chạy một worker; song song nhiều process được kiểm ở integration (nhiều `Worker` trong nhiều thread trên cùng DB).

## 29. Template đọc/ghi Google Drive qua kết nối của org; Template chỉ chứa cấu hình (Spec 032)

[Spec 032](../specs/032-green-sm-google-drive.md). Nội dung nghiệp vụ và Sheet làm việc nằm trên Drive của org, đọc/ghi qua
MCP server Google của deployment bằng kết nối Google của org (§18, Spec 018); số liệu qua connector (fleet-db, §27);
Template `green_sm_fleet` bỏ `fixtures/`.

### Corpus nguồn Drive (`workspace_drive`, §1)

- Connector corpus mới (`template/connectors.py` `WorkspaceDriveParams`): `server_ref: directory:<id>` (bearer = `auth_ref`
  của mục danh mục), `folder_id` **hoặc** `file_ids` (id hoặc `env:NAME`), `recursive` (chỉ với `folder_id`), `file_types`
  (Spec 034, tùy chọn, chỉ với `folder_id`: tập con của `document | spreadsheet | text`, không trùng; loader lọc danh sách
  `drive_list` theo loại trước khi `drive_export_text`, file bị lọc không ghi vào `skipped`, loại không hỗ trợ vẫn
  ghi `unsupported_file_type`; không khai = hành vi cũ, nguồn/snapshot của corpus cũ không đổi). `google_drive` cũ (ADR 008,
  refresh token `CAI_GOOGLE_INGESTION_*`) giữ nguyên, ghi là cách cũ.
- Nạp (`knowledge/drive_corpus.py` `WorkspaceDriveLoader`): `drive_list` + `drive_export_text` qua `mcp_client` (egress
  guard, header org, header thư mục = thư mục/file của corpus). Docs → Markdown (fallback text), Sheets → bảng Markdown theo
  sheet (hàng ẩn đánh dấu), `text/*` → nguyên văn; loại khác bỏ qua kèm ghi chú; tối đa 100 file/corpus. Lỗi khác (chưa kết
  nối, biến chưa đặt, thư mục trống…) làm lần nạp thất bại trọn vẹn với mã (`google_not_connected`, `config_error`, `empty`…).
- Lưu (migration **0028**): `corpus_snapshots` (bất biến; `snapshot_id` = băm nguồn + nội dung, nạp lại không đổi gì thì dùng
  lại), `corpus_states` (`pending` | `ready` + con trỏ, lỗi lần làm mới gần nhất). Seed/version mới tạo dòng `pending`
  (`TemplateStore` → `CorpusSnapshotStore.ensure_states`); lệnh `template:seed` thử nạp ngay sau khi ghi version, lỗi không
  làm seed thất bại. Snapshot của nguồn cũ (Template đổi `folder_id`) không còn là bản hiện hành.
- Ghim: `load_template_registry` đọc snapshot hiện hành → `TemplateAgentRegistry.corpus_pins` →
  `RuntimeSnapshot.corpus_snapshots` (không ghi khi rỗng nên snapshot cũ không đổi). Runner đưa pin vào
  `TemplateSources(corpus_pins=…)`; `documents_for` đọc đúng snapshot đã ghim; không có → `SourceUnavailable` "chưa nạp
  (pending)" → `FullContextLoader` trả `status: error` kèm limitation, run vẫn chạy. Lineage `context_refs` và source viewer
  (`snapshot_by_hash`: citation cũ xem đúng bản đã trích dù đã làm mới) hỗ trợ `workspace_drive`.
- `indexed`: làm mới lưu snapshot rồi `ingest_documents` (embedder OpenAI khi API có `OPENAI_API_KEY`; không có → snapshot
  vẫn lưu, lỗi `ingest_failed`); retrieval dùng generation hiện hành như corpus indexed khác (không ghim theo run).
- API (`api/corpora.py`, `task_services/corpora.py`; quyền `connector.manage` trên org qua `authorize`, có dòng trong
  `route_authorization.py`): `GET /api/v1/corpora` (mọi corpus của Template hiện hành: `pending | ready | static | legacy`,
  số tài liệu, file bị bỏ qua, lần làm mới, lỗi gần nhất + gợi ý), `POST /api/v1/corpora/{corpus_id}/refresh` (`ok`,
  `snapshot_id`, `created`, mã lỗi + gợi ý; corpus không phải Drive → 422 `corpus_not_refreshable`; audit
  `corpus.refreshed`). FE: khối **Corpus** trên trang Kết nối (`CorporaSection.tsx`) với nút Làm mới.

### Giới hạn thư mục cho tool Google (§2)

- `McpParams.allowed_folders` (danh sách id / `env:NAME`; `ParamValue` của Template nhận thêm danh sách chuỗi). Gateway
  (`binding_folders` → `resolve_drive_refs`) resolve lúc gọi và gửi header `X-Cai-Allowed-Folders`; biến chưa đặt → lỗi
  `config_error`, không gọi. Không khai = không gửi header (hành vi cũ).
- Server (`tools/mcp_google/folders.py`): file được phép khi chính nó hoặc tổ tiên (mọi nhánh `parents`, ≤ 32 cấp / 200 nút)
  là thư mục được phép; `parents()` và danh sách thư mục con cache 60 giây theo (org, file). `drive_search` lọc theo cây thư
  mục con (≤ 100 thư mục; vượt thì tìm rộng rồi lọc từng kết quả); tạo/liệt kê chỉ trong thư mục được phép (My Drive bị
  từ chối). Vi phạm → `folder_not_allowed`. Áp cho mọi tool đọc/ghi và bản xem trước.

### Sheet "làm cho người đọc" (§3)

- Tool đọc mới: `sheets_describe` (tab, vùng đã dùng, khối bảng, vùng gộp, hàng/cột ẩn, số ô màu/ghi chú/công thức),
  `sheets_read_rendered` (HTML: `rowspan/colspan`, `<th>` cho dòng tiêu đề/header, style đậm/nghiêng/màu, `data-formula`,
  `data-note`/`title`, `data-hidden`, `data-a1`, giá trị hiển thị; ≤ 2000 ô, `truncated`), `drive_list`,
  `drive_export_text`. Lưới đọc bằng `spreadsheets.get` + `includeGridData` (`google_backend.grid_from_api`).
- Heuristic khối bảng (`sheet_layout.py`): tách theo hàng trống rồi cột trống; dòng tiêu đề = một ô gộp ngang ở đầu khối;
  header = các dòng chữ liền sau có định dạng nổi (đậm/nền) hoặc bị ô gộp dọc phủ (dòng chữ không định dạng đầu tiên vẫn là
  header khi dòng sau có số/công thức), kéo tới hết ô gộp dọc bắt đầu trong header, ≤ 4 dòng; tên cột ghép các dòng header
  (`Số xe / Sẵn sàng`); dòng tổng = công thức SUM/SUBTOTAL… hoặc ô đầu "Tổng"/"Total".
- Tool ghi mới: `sheets_insert_rows` (W, kế thừa định dạng dòng trên, `undo` = xóa lại), `sheets_delete_rows` (X, trả
  `deleted_rows`, `previous_notes`, `previous_formats`, `undo`), `sheets_format_cells` (W, nền/đậm/định dạng số,
  `previous_formats`), `sheets_set_note` (W, `previous_note`, `undo`). `sheets_update_cells` thêm `allow_formula_overwrite`
  (tùy chọn; schema bỏ `default` như fleet-db) nên **`inputSchema` đổi**: manifest đã pin trước Spec 032 báo drift, cần seed
  lại. Ô công thức: ghi đè/xóa bị từ chối `formula_protected` trừ khi `allow_formula_overwrite: true`.
- Diff trên thẻ duyệt: mục danh mục khai `preview_tool: sheets_preview_write` (tool **chỉ đọc**; đối số `{tool, args}`). Khi
  ghi proposal effect `kind: tool` (`PgProposalRecorder(preview=…)`, `runner.tool_effect_previewer` →
  `McpToolGateway.preview_write_tool`: cùng binding/quyền/egress/org/thư mục của tool ghi, audit `tool_call` `preview_*`),
  kết quả lưu vào `proposals.preview` (ngoài digest). Planner dùng chung cho xem trước và ghi thật (`sheet_writes.py`) nên
  diff khớp việc sẽ ghi. `ApprovalView.tool_effect.preview` (lọc field, cắt độ dài) → `ApprovalPanel`: bảng Ô / Trước / Sau,
  công thức hiện có, cảnh báo, lý do sẽ bị từ chối; lỗi → "không lấy được bản xem trước".

### fleet-db và Template `green_sm_fleet` (§4, §5)

- Từ điển dữ liệu chuyển từ `templates/green_sm_fleet/fixtures/tu_dien_*.md` sang `tools/fleet_db/dictionary/<miền>.md`;
  `describe_<miền>` trả thêm `dictionary`. Danh mục local khai `max_output_chars: 20000` cho `fleet-db`, `30000` +
  `preview_tool` cho `google-workspace`.
- Template: tool Google đọc theo agent (`drive_search_`, `drive_list_folder_`, `drive_read_`, `sheets_outline_`,
  `sheets_read_rendered_` + `a01`…`a05`) có `allowed_folders`, tool ghi Sheet + effect `sheet_*_<agent>` cho A01–A04; A05
  thêm `fleet_describe_kpi`. Thiết lập: `templates/green_sm_fleet/eval/README.md` (mục Google Drive), biến trong `.env.example`.
  **Đã thay ở Spec 039 (§32):** tool Google và effect ghi khai một lần, thư mục theo `connector_scopes` của agent.
- [Spec 034](../specs/034-green-sm-human-drive-layout.md) thay bố cục thư mục theo agent/miền bằng bố cục phòng ban của
  con người: 7 corpus `workspace_drive` = Doc của từng thư mục phòng ban (`env:GSM_DRIVE_<PHÒNG BAN>`,
  `file_types: [document]`, `02. Đội xe` đệ quy), tool đọc và tool ghi của cùng agent có `allowed_folders` riêng (A01 đọc
  `GSM_DRIVE_ROOT`, ghi `GSM_DRIVE_PHUONG_AN` + `GSM_DRIVE_BAO_CAO`; A02–A04 đọc quy định chung + phòng ban, ghi phòng ban +
  báo cáo; A05 chỉ đọc cảnh báo vận hành). Core chỉ thêm `file_types` (chung cho mọi Template).

### Test

`tests/unit/test_mcp_google_sheets_layout.py` (thư mục: con được / anh em không / tìm / ghi / tạo, cache tổ tiên; outline và
HTML trên Sheet mẫu có ô gộp, header 2 dòng, màu, ghi chú, công thức, hàng/cột ẩn; ghi có cấu trúc, xem trước,
`formula_protected`, hoàn tác; backend thật với HTTP giả), `tests/unit/test_drive_corpus_config.py` (tham số, env fail
closed, header, loader), `tests/unit/test_green_sm_template.py`, `tests/integration/test_drive_corpus_and_sheet_preview.py`
(pending → làm mới → ghim snapshot, run cũ giữ bản cũ, source viewer; tool đọc bị giới hạn thư mục; thẻ duyệt có diff, chặn
công thức, ghi một lần), `tests/integration/test_green_sm_flow.py` (luồng mẫu khi corpus pending),
`tests/integration/test_fleet_db.py` (`dictionary`); web `ApprovalPanel.test.tsx`, `ConnectionsView.test.tsx`.

### Giới hạn

- Chưa chạy với Google thật (fake backend dựng từ fixture); `grid_from_api` / `batchUpdate` chỉ kiểm với HTTP giả.
- Bản xem trước là ảnh chụp lúc đề xuất: Sheet đổi trước khi duyệt thì lời gọi ghi dùng trạng thái lúc ghi (chưa có kiểm
  "lúc ghi phải khớp bản xem trước").
- Corpus `indexed` không ghim theo run (generation hiện hành); làm mới corpus indexed cần `OPENAI_API_KEY` ở API.
- Hoàn tác xóa dòng chèn lại giá trị (công thức thành chuỗi RAW); định dạng/ghi chú khôi phục bằng lời gọi riêng.
- Cache tổ tiên 60 giây: file vừa chuyển ra khỏi thư mục được phép vẫn truy cập được tới khi hết hạn.
- Làm mới là thao tác tay (trang Kết nối/API) hoặc lúc seed; chưa có làm mới định kỳ.

## 30. Ngân sách run: model thấy ngân sách, kết thúc mềm, token và thời gian (Spec 036)

[Spec 036](../specs/036-run-budgets.md). Bảng đầy đủ env/org/Template, mã lý do và câu hỏi mở ở spec.

### Harness (`harness/runtime/budget.py`, `harness/coordination/graphs.py`)

- `RunLimits` (trần một run của agent: lượt, token), `TreeLimits` (trần cây: lượt, token, giây; dự trữ cho run gốc, không
  vượt nửa trần), `plan_run`/`plan_tree` (thuần) quyết định lượt thường / lượt cuối / dừng; `budget_line` sinh dòng ngân
  sách (catalog `budget.*` trong `messages.py`) vào `ModelContext.budget`.
- `_Meter` trong `_guarded_model_step`: kiểm run trước, rồi ghi nguyên tử một lượt vào cây (`TreeBudgetPort.consume`, run
  con với trần trừ dự trữ). Lượt cuối = phase `finalize` (OpenAI port: schema `_FinalDecision` chỉ có `final`, không
  sandbox). Outcome khác `final`/lỗi/cây từ chối → `platform_final` (lý do + summary nhánh con + số kết quả tool), không gọi
  model. State mới: `model_tokens`, `last_step_tokens`, `last_step_seconds`, `finishing`, `partial`, `force_finish`,
  `tool_error_streak`. Không thêm node: `GRAPH_VERSION` giữ 3.
- `complete`: `partial` → `result.partial` + limitation "kết quả một phần"; ở lượt cuối claim trỏ nguồn không có bị bỏ
  (`_drop_unverified`), luật `block` hạ thành limitation, không có `repair`.
- Output sai contract sau lần sửa → lượt cuối `model_output_invalid`. Loop guard (`_guard_repeats`): lời gọi tool lỗi giống
  hệt lần 2 có limitation nhắc, lần 3 → `force_finish` `repeated_tool_error`.
- Tranh luận: lượt `debate_assess`/`debate_summarize` gọi `step(..., finalize=False)` (giữ failure cũ nội bộ); bên tranh luận
  dừng sớm vì ngân sách cây → `end_reason = tree_budget`; `close_debate` ghi `partial`.
- Usage token: model port gọi `report_usage` (contextvar `usage_capture` mở quanh mỗi lượt); model scripted khai `usage`.

### Orchestrator, runner

- `Coordinator(budget=…)`: mỗi `_advance` là một khoảng chạy (`TreeBudgetPort.segment`) cho thời gian của cây; chờ
  người/hàng chờ không tính. `_deliver_to_parent` đưa `output.partial` vào `ChildResult.partial`.
- `RunnerSettings`: `max_tokens`, `tree_max_tokens`, `tree_max_seconds`, `tree_reserve_steps`, `tree_reserve_tokens`
  (`runtime_config.token_time_budgets_from_env`, `tree_reserve_from_env`). `tree_limits(settings, snapshot)` lấy giá trị
  pin trong snapshot, thiếu thì env; `agent_run_limits(config, …)` áp `budget` của agent (min).
- `RuntimeSnapshot` thêm `max_tokens`, `tree_max_tokens`, `tree_max_seconds`, chỉ ghi khi khác env.

### Lưu trữ (migration 0030)

- `run_tree_budgets` + `input_tokens`, `output_tokens`, `active_ms`, `active_since`, `active_count`; bảng `run_usage` (mỗi
  run: lượt, token vào/ra, `active_ms`); `org_model_settings` + `max_tokens`, `tree_max_tokens`, `tree_max_seconds`.
  `PgTreeBudget` (`persistence/run_configs.py`) ghi cả hai bảng; lỗi ghi token/thời gian chỉ log.
- Chỉ lưu con số và ID (quyết định của Project Lead; nội dung debug ở LangSmith, Spec 038).
- Báo cáo: `npm run usage:report -- --org <org>` (`task_services/usage_report.py`, chỉ đọc).

### API và web

- `RunView.partial` (`RunPartialView`); `ModelSettings*` thêm ba field token/thời gian (422 khi vượt env hoặc token cây <
  token một run); `run.step_started`/`RunActivityItemView` thêm `tree_tokens_used`, `tree_token_budget`. Không thêm route.
- `RunTimeline.tsx`: dòng thu gọn "… · 6/48 bước · 123k/1.2M token"; nhãn kết quả một phần ở run gốc và việc giao cho run
  con dừng sớm. `SettingsView.tsx`: ba ô mới, kiểm token cây ≥ token một run.

### Template

`budget: {max_model_steps, max_tokens}` trên agent (chỉ hạ trần; validate không vượt trần env của một run), pin vào
`AgentConfig.budget`. Hướng dẫn: [template guide §4.3](../guides/template-guide.md).

### Test

`tests/unit/test_run_budgets.py`; cập nhật `test_unified_graph.py`, `test_debate.py`, `test_assignment_runtime.py`,
`test_model_output_repair.py`, `test_code_sandbox.py`, `test_file_upload.py`; integration `test_run_budgets_flow.py`,
`test_model_settings.py`, `test_debate_flow.py` (bỏ test "hết budget cây dừng cả cây" ở `test_unified_graph_flow.py`);
web `RunTimeline.test.tsx`, `SettingsView.test.tsx`.

### Giới hạn

- Giá trị mặc định token/thời gian/dự trữ chọn khi chưa có số liệu; số liệu thật cần chạy với model thật rồi đọc báo cáo.
- Token/thời gian là trần mềm: lượt cuối có thể vượt một lượt; không hủy request provider giữa chừng.
- Worker chết giữa một khoảng chạy làm thời gian cây tiếp tục tăng (đếm dư) tới khi khoảng khác của cây đóng.
- Dòng thu gọn hiện token lúc bắt đầu bước gần nhất (chưa gồm token của chính bước đó).
- Lượt moderator tranh luận không có lượt `finalize` riêng.

## 31. Tracing cây run lên LangSmith (Spec 038)

[Spec 038](../specs/038-langsmith-tracing.md). Chỉ worker phát trace; API chỉ validate cấu hình.

### Cấu hình

- `runtime_config.tracing_enabled()`: `CAI_TRACING_ENABLED=true` chỉ nhận ở `CAI_ENV` `local`/`test`/`demo`; `production` → `ConfigurationError`.
- `tracing_settings()` → `TracingSettings` (key `repr=False`): `LANGSMITH_API_KEY` bắt buộc khi bật; `LANGSMITH_ENDPOINT` (https, mặc định US); `LANGSMITH_PROJECT` (mặc định `cai-<CAI_ENV>`); `LANGSMITH_WORKSPACE_ID`; `CAI_TRACING_HIDE_INPUTS`/`_OUTPUTS`. Lỗi không echo giá trị.
- `apply_tracing_policy()` (API + worker) validate rồi luôn ép `LANGSMITH_TRACING`/`LANGCHAIN_TRACING_V2`… về `false`.
- `langsmith==0.12.6` là dependency trực tiếp.

### Module

| File | Vai trò |
| --- | --- |
| `observability/ids.py` | `trace_id_for(run_id)` (`run_<32 hex>` → UUID; khác → UUIDv5), `delegation_span_id(assignment_id)`, đoạn `dotted_order` |
| `observability/tracing.py` | `Span`, `Tracer`/`NOOP_TRACER`, hàng đợi có trần (2000) + thread gửi lô (100 span/1 s), hook `wrap_graph`/`wrap_openai`/`wrap_tool_port`/`wrap_effect_call`; không phụ thuộc SDK |
| `observability/masking.py` | Che theo key nhạy cảm, theo giá trị biến env secret, bỏ data URL, cắt chuỗi > 100 000 ký tự |
| `observability/langsmith_export.py` | `Client(api_url, api_key, workspace_id, auto_batch_tracing=False, anonymizer=create_secret_anonymizer(), hide_inputs, hide_outputs)` + `batch_ingest_runs` |
| `observability/factory.py` | `tracer_from_env(engine)`: tắt → `NOOP_TRACER` (không import SDK) |
| `persistence/trace_lineage.py` | `PgTraceLineage.chain(run_id)`: CTE đệ quy chỉ đọc `runs` + `assignments` (id, agent, conversation, request, `created_at`) |

`runner.build_worker(..., tracer=NOOP_TRACER)`: bọc graph của mỗi agent, client OpenAI của `OpenAIModelPort`, port `tools`/`metrics_query`/`knowledge_search`/`files_read`, `tool_calls` của `PgEffectPort`. `runner.main` dựng tracer bằng `tracer_from_env` và `shutdown()` (flush ≤ 5 s) khi dừng. Không sửa graph/orchestrator/ModelPort.

### Trace

- Một trace mỗi cây run; span run gốc có id = trace id = `trace_id_for(root_run_id)`.
- Span run và span `delegation:<key>` có id và `dotted_order` tất định, tính từ `created_at` của run/assignment. Nhờ vậy process nào cũng post (khi run bắt đầu) và patch (khi run kết thúc) đúng span, kể cả khi run con resume ở worker khác sau khi người duyệt.
- Mỗi `graph.invoke` là một span lượt (`start`, `resume:approval|reply|children`, `resume`); bên trong có `openai.responses` (llm, token usage, tóm tắt suy nghĩ) → `sandbox_run`, `tool:<id>`, `effect:<id>`, `human.wait`.
- Metadata: `org_id`, `agent_ref`, `template_id`/`template_version`, `config_version`, `conversation_id` = `thread_id`, `request_id`, `cai_env`, `run_id`/`root_run_id`/`parent_run_id`.

### Cô lập lỗi, dữ liệu

- Mọi bước tracing bắt lỗi rồi log (1 lần/60 s mỗi loại). Hàng đợi đầy thì bỏ span; exporter lỗi hoặc chậm không chặn run.
- Span không che được bị bỏ. Kết quả tool `denied` chỉ gửi trạng thái.
- Bản ghi sản phẩm (`run_steps`, checkpoint, messages, audit, receipt, `sandbox_executions`) giữ nguyên.
- Không có kho trace cục bộ: payload chi tiết chỉ đi tới LangSmith.
- Nhật ký gọi tool fleet-db (`CAI_FLEET_DB_CALL_LOG`) tự tắt khi `CAI_TRACING_ENABLED=true`. `dev:all` chuyển biến này cho server; `fleet:db:observe` ghi lý do + link trace.

### Test

`tests/unit/test_langsmith_tracing.py` gồm (integration: `tests/integration/test_langsmith_tracing_flow.py`, runner thật + PostgreSQL):

- ma trận cấu hình, id tất định;
- cây span qua hai "process" + lượt duyệt (`dotted_order` kiểm bằng parser của SDK);
- span model (`parse`/`stream`) với client giả, span tool, `denied`;
- che dữ liệu; exporter với `langsmith.Client` thật nhưng chặn HTTP;
- exporter lỗi/chậm, lineage/masker lỗi, hàng đợi đầy;
- nhật ký fleet-db.

Cập nhật test tracing ở `test_admin_dashboard.py` (unit + integration).

### Giới hạn

- Span run còn mở khi run bị hủy từ ngoài (Spec 030), bị `_stop_tree` dừng, hoặc worker chết giữa lượt.
- Trạng thái trên span là trạng thái graph lúc `invoke` dừng. Coordinator có thể đổi sau đó (`delegation_not_allowed`, chờ quyền giao việc).
- Giao việc cho người không có span riêng. Model scripted không có span llm.
- Chưa kiểm với tài khoản LangSmith thật.

## 32. Danh mục tool một lần, phạm vi tài nguyên theo agent (Spec 039)

[Spec 039](../specs/039-tool-catalog-agent-scopes.md). Tool khai **một lần** trong `tools.yaml`; phạm vi tài nguyên (thư
mục Drive…) gắn với agent như policy; gateway tính phạm vi hiệu lực mỗi lần gọi và gửi cho server qua header của mục danh
mục. Thay cách "mỗi agent một bộ binding có hậu tố" của Spec 032/034.

### Cấu hình

- Agent (`template/model.py`): `connector_scopes: {<connector_id>: {read: [...], write: [...]}}` (`ConnectorScope`; id
  hoặc `env:NAME`, tối đa 20 mỗi danh sách, không trùng). Không khai thì không ghi vào nội dung version (digest Template
  cũ không đổi); version cũ trong DB/snapshot đã ghim đọc được (không có phạm vi).
- Danh mục connector (`integrations/mcp_directory.py`): `resource_scope: {kind, header, required}` — `kind` tên loại
  (`folders`), `header` bắt đầu `X-Cai-` (không trùng `X-Cai-Org-Id`), `required` (mặc định `false`). Local, E2E và test:
  `google-workspace` khai `{kind: folders, header: X-Cai-Allowed-Folders}`. Server Google không đổi.
- `allowed_folders` của binding (Spec 032) vẫn nhận; có cả hai thì giao theo id.

### Phạm vi hiệu lực (`integrations/tool_scopes.py`, gate `mcp_gateway._invoke` / `preview_write_tool`)

Sau cổng quyền `tool.execute` + `source.read` (requester ∩ agent ∩ scope; deny → `denied`, run chờ quyền):

1. Chế độ theo tier của binding: R/RX → `read`, W/X (và bản xem trước của tool ghi) → `write`.
2. Lớp: `connector_scopes[<connector>]` của **agent gọi tool** (agent con dùng phạm vi của chính nó, không kế thừa cha),
   `allowed_folders` của binding. Hiệu lực = giao theo id đã resolve (thứ tự lớp đầu).
3. Từ chối trước khi gọi, audit `tool_call` `deny`: giao rỗng hoặc agent khai connector mà danh sách của chế độ rỗng →
   `scope_denied`; không lớp nào khai mà mục danh mục `required: true` **hoặc** Template đã khai phạm vi cho connector ở
   một agent khác → `scope_required`; agent khai mà mục không có `resource_scope`, hoặc biến `env:` chưa đặt →
   `config_error`. Xem trước: `preview_scope_denied` / `preview_scope_required`.
4. Không lớp nào khai, connector không bắt buộc, Template không khai phạm vi cho connector → không gửi header (như trước).

`ToolCallError.code` thêm `scope_denied`, `scope_required` (effect thất bại mang đúng mã ở `effects.failure_code`).

### Validate

- Seed/validate (cùng lúc discover, cần danh mục): agent khai phạm vi cho connector nó dùng mà mục không có
  `resource_scope` → lỗi ở `agents/<id>.yaml` `connector_scopes.<id>`; binding `allowed_folders` trên mục có header phạm vi
  khác thư mục → lỗi (`template/discovery.py` `scope_issues`).
- Cảnh báo (không chặn, CLI `template:validate` / `template:seed` in "Cảnh báo:"; `template/validate.py`
  `template_warnings`): binding `mcp` chỉ khác `allowed_folders`; agent khai phạm vi cho connector không tool/effect nào
  của nó dùng.

### Editor, API, FE

- `GET /agents/{id}/configuration`: `connector_scopes`, `scope_options` (connector agent dùng mà Template đã khai phạm vi:
  `kind`, `read_refs` = mọi tham chiếu đọc Template đã khai cho connector, `write_refs` = phạm vi ghi hiện có của agent).
- `POST /agents/{id}/configuration-revisions`: `connector_scopes` tùy chọn (không gửi = giữ nguyên, digest idempotency như
  cũ); đọc ngoài `read_refs` hoặc ghi ngoài phạm vi ghi hiện có → 422 `invalid_configuration` (editor không mở rộng quyền:
  tham chiếu mới chỉ qua Template author). Lưu như mọi sửa cấu hình: Template version mới, audit.
- `GET /connectors`: `scope_kind`, `scope_required`, `agent_scopes` (agent → đọc/ghi), mỗi tool thêm `binding_scope`.
- FE: trang Tác tử có mục "Phạm vi tài nguyên" (chip đọc/ghi theo connector, chỉ khi Template có lựa chọn); chi tiết
  connector ở trang Kết nối liệt kê phạm vi theo agent.

### Template `green_sm_fleet`

58 binding → 20 (`sandbox_run`, 8 fleet-db, 5 tool Google đọc, 6 tool ghi Sheet), 26 effect → 8 (2 effect task + 6
`sheet_*` dùng chung). `connector_scopes.google-workspace` của A01–A05 tái tạo đúng thư mục đọc/ghi của Spec 034 (test so
với bảng cũ). fleet-db giữ tool theo miền (ranh giới dữ liệu do role PostgreSQL).

### Test

`tests/unit/test_tool_scopes.py` (ma trận đọc/ghi × binding × delegation, fail closed, header theo danh mục, gate gửi
header + từ chối trước khi gọi + audit, quyền chạy trước phạm vi, validate/cảnh báo, round-trip nội dung/export),
`tests/unit/test_green_sm_template.py` (không còn `_a0x`, phạm vi hiệu lực = bảng thư mục cũ),
`tests/integration/test_drive_corpus_and_sheet_preview.py` (phạm vi ở binding và ở agent: server nhận đúng phạm vi; ghi
ngoài phạm vi bị từ chối trước khi gọi + audit; editor sửa phạm vi trong danh mục), `tests/integration/test_green_sm_flow.py`,
web `AgentsView.test.tsx`, `ConnectionsView.test.tsx`, `ApprovalPanel.test.tsx`.

### Giới hạn

- Giao theo id: platform không biết cây thư mục, nên binding `[ROOT]` ∩ agent `[con của ROOT]` là rỗng (từ chối). Không
  dùng cả hai lớp cho cùng connector.
- Requester và task chưa có phạm vi tài nguyên riêng (chỉ cổng quyền theo tool); mỗi connector một loại phạm vi.
- Form tạo agent (Spec 014) chưa khai phạm vi: agent mới bị `scope_required` trên connector Template đã khai phạm vi tới
  khi người giám sát chọn phạm vi trong editor.
- Thẻ duyệt effect ghi chưa hiện phạm vi ghi hiệu lực.

## 33. Trao đổi giữa agent, chỉ xem với con người (Spec 037)

[Spec 037](../specs/037-agent-threads.md). Mỗi lần agent giao việc cho agent (assignment `assignee_kind = 'agent'`) là một
trao đổi; `thread_id` = `assignment_id`. Không có bảng trao đổi: hội thoại, hai agent, trạng thái và lồng nhau suy ra từ
`assignments` + `runs` lúc đọc, nên cây run cũ cũng có trao đổi.

### Lưu trữ (migration 0031)

- `messages.thread_id` (NULL = hội thoại chính) + index `(org_id, thread_id) WHERE thread_id IS NOT NULL`. Khác NULL =
  message chỉ hiện trong trao đổi đó. Không FK; service kiểm cùng org.
- `PgRunStore._publish_message` (`persistence/harness_stores.py`) gắn `thread_id` khi run con công bố kết quả cuối
  (`msg:<run>:final`). Câu hỏi/phiếu duyệt của run con và reply của người vẫn ở hội thoại chính. Không đổi harness/runner.
- Backfill: migration gắn `thread_id` cho kết quả cuối đã có của run con. Số 0031 vì Spec 036 dùng 0030 trên nhánh khác;
  gộp thì đổi `down_revision` thành `"0030"`.
- **Message của trao đổi không vào history của model (Q37.3):** `history_for_request` lọc `messages.thread_id IS NULL`.
  Agent gốc nhận kết quả con chỉ qua `ChildResult` trong run đã giao việc; agent con chỉ có objective và phần trao đổi
  của chính nó (state của run con). Message vẫn nằm trong dãy `sequence` của hội thoại người (một khóa, ID ổn định, backfill
  đơn giản). Việc giao (objective) đọc từ assignment, không thành message.

### API (`api/v1.py`, `task_services/agent_threads.py`)

| Route | Kết quả |
| --- | --- |
| `GET /conversations/{id}/threads` | `AgentThreadPage`: mọi cấp, `parent_thread_id`/`depth`, hai agent, `status` (`working`/`waiting_human`/`done`/`partial`/`failed`), `wait_reason`, `message_count`, `updated_at` |
| `GET /conversations/{id}/threads/{thread_id}` | `AgentThreadView`: `objective` + `items` (`handoff`, `delegation`, `human_task`, `question`, `approval`, `reply`, `result`, `failure`); 404 khi trao đổi không thuộc hội thoại |
| `POST /conversations/{id}/threads/{thread_id}/messages` | luôn 409 `agent_thread_read_only` sau kiểm quyền đọc |

- Quyền: như đọc history (`_read_conversation`: thành viên + `authorize(conversation.read)`, có audit); nguồn viewer mất
  `source.read` bị ẩn như history (`PlatformServices.redact_unreadable_sources`, dùng chung với `list_messages`). Có dòng
  trong `tests/route_authorization.py`.
- `GET .../messages` bỏ message có `thread_id`; `Message.kind` (`message`/`result`/`question`/`approval`, theo ID ổn định,
  `persistence/message_kinds.py`) và `Message.thread_id` (trao đổi của run con mà câu hỏi/duyệt/reply thuộc về, join
  `assignments.child_run_id`). `ConversationView.thread_count` cho sidebar.
- `partial`: kết quả con có `partial` (Spec 036).
- `with_state`/`with_ref` ("đang ở chỗ ai", Q37.2, `agent_threads.current_holder`): `working`, `delegating`, `answer`
  (requester), `approval` (người duyệt của phiếu), `synthesizing` (run cha chưa kết thúc), `done`, `stopped`.
  `result_preview` (Q37.4): 160 ký tự đầu của kết quả con, None khi nguồn bị thu hồi quyền.
- Không thêm event: `message.created`, `run.status_changed`, `assignment.completed` đã làm web đọc lại.

### Web

- `components/workspace/AgentThreads.tsx`: `SidebarThreadList` (lồng theo cấp, nhãn trạng thái, chấm "có cập nhật mới" so
  với lần xem lưu trong `localStorage`), `HandoffCard`, `ThreadStatusBadge`. `AgentThreadView.tsx`: trang
  `/conversations/<id>/threads/<thread_id>`, chỉ xem (banner, không khung soạn), "Xem các bước" mở `RunTimeline` của run
  con, đọc lại theo `revision` của stream + `subscribeActivity`, polling khi stream `fallback`.
- `Sidebar`: nút mở trao đổi dưới hội thoại có `thread_count > 0`; hội thoại đang xem tự mở. `useConversation` đọc
  `GET .../threads` cùng vòng đọc hội thoại (lỗi thì giữ danh sách cũ). `ActivityBlock`: dòng run con → thẻ "A giao việc
  cho B" + trạng thái + "đang ở chỗ ai" + "Xem trao đổi →". `ConversationView`: nhãn "{agent} hỏi" / "{agent} xin duyệt" /
  "Trả lời {agent}". `RunSidePanel` (Tiến độ/Đầu ra): `ChildResultRows`, mỗi kết quả con một dòng (agent, trạng thái, trích
  đoạn) mở trao đổi.

### Test

`tests/integration/test_agent_threads.py` (lồng hai cấp, kết quả con chỉ ở trao đổi, câu hỏi/phiếu duyệt của run con ở
hội thoại chính và resume đúng run con, 409/403/404, history của model không đổi, backfill), `tests/unit/test_agent_threads.py`,
route-coverage; web `Sidebar.test.tsx`, `AgentThreadView.test.tsx`, `ConversationView.test.tsx`.

### Giới hạn

- Con người không gửi tin vào trao đổi; agent cha không gửi thêm tin cho agent con sau khi giao (harness giao một lần).
- Chấm "có cập nhật" theo trình duyệt, không đồng bộ giữa các máy.
- Telegram chỉ nhận tin của hội thoại chính, nên không còn nhận kết quả của agent con.
- Bảng "Tiến độ/Đầu ra" chỉ có trích đoạn kết quả con, toàn văn ở trao đổi.

## 34. Dùng context hiệu quả: kết quả con cô đọng, lược kết quả tool, prefix ổn định, token cache (Spec 041)

[Spec 041](../specs/041-context-efficiency.md). Số liệu đo trước/sau, chuẩn ngành và câu hỏi mở ở spec.

### Harness (`harness/runtime/context_window.py`, `harness/coordination/graphs.py`)

- `ContextPolicy(keep_tool_results, child_evidence_chars, clear_trigger_chars)`; `build_agent_graph(context_policy=…,
  cached_input_weight=…)`. `_base_context(state, phase, policy=…)` dựng **view** cho lượt model; state/checkpoint giữ
  nguyên evidence thô (kiểm citation, luật evidence, `platform_final`, kết quả trả cha không đổi). Không có policy = context
  đủ như trước (test).
- Kết quả con: `condense_children` → `condense_child`: summary, `report` (mới trên `ChildResult`), citation, evidence nguồn
  đã cite cắt `child_evidence_chars`, nguồn khác chỉ `source_ref`, corpus `full_context` của con bỏ (trừ corpus được
  cite: một evidence, không trích), metrics giữ.
- Kết quả tool của run: `view_state` → `clear_consumed`/`cleared_keys`: vượt ngưỡng ký tự thì lược một đợt mọi kết quả cũ
  (giữ `keep_tool_results` gần nhất và kết quả mới từ lượt trước), `excerpt` thay bằng dòng tóm tắt (catalog
  `context.cleared_result`), `source_ref` giữ. Tất định: phát lại từ `result_notes` (state mới: bước, thứ tự, args rút
  gọn, tool; ghi ở `run_tool`, kết quả sandbox của `_model_step`, effect tool). Không lược corpus `full_context`, metrics,
  đính kèm, lỗi. Lượt `finalize` thấy đủ (`restore_own_results`).
- Ngân sách: `StepUsage.cached_input_tokens`, `weighted_tokens`; `_Meter` cộng token tính trọng số vào ngân sách run, ghi
  token thô + cache vào cây (`TreeBudgetPort.record_tokens(cached_input_tokens=…)`); `TreeLimits.cached_input_weight`.

### Orchestrator, OpenAI port, runner

- `_deliver_to_parent`: `ChildResult.report` = report của con với `source_refs` lọc về citation (`scoped_report`); mọi field
  khác (evidence thô) giữ như trước nên `assignments.result` và lineage nguồn không đổi.
- `OpenAIModelPort`: instructions chỉ phần ổn định trong run; `_step_instructions` (phase + chỉ dẫn, khối sandbox) là
  message `developer` cuối input; input = `[user: context JSON (+ ảnh), developer: bước]`; `_PAYLOAD_ORDER` xếp key ổn định
  trước, động sau; corpus nạp sẵn ở `knowledge_results`, kết quả `knowledge_search` ở `retrieved_knowledge`;
  `context_breakdown` đếm ký tự theo thành phần. Usage đọc `input_tokens_details.cached_tokens`.
- `RunnerSettings`: `cached_input_weight`, `context_keep_tool_results`, `context_clear_trigger_chars`,
  `context_child_evidence_chars` (`runtime_config.cached_input_weight`, `context_policy_from_env`); `PgRunActivity` tính
  `tree_tokens_used` theo trọng số. Model scripted khai `usage.cached_input_tokens`.

### Lưu trữ (migration 0033)

`run_usage.cached_input_tokens`, `run_tree_budgets.cached_input_tokens` (số, mặc định 0). `PgTreeBudget` lưu số thô, áp
trọng số lúc đọc (`_TREE_USAGE`). `usage:report`: `tokens` = token tính ngân sách, thêm cột `cache`. Đánh số 0033 vì 0032
có thể thuộc nhánh sửa finding High; gộp sau 0032 thì đổi `down_revision`.

### Template

`green_sm_fleet`: A02–A04 dùng mã phạm vi đã xác nhận trong objective, chỉ tra Sheet danh mục khi thiếu mã/trường; skill
`chi-so-*` và `scheduling-maintenance` theo đó. Hướng dẫn: [template guide §9](../guides/template-guide.md).

### Test

`tests/unit/test_context_window.py`; cập nhật `test_model_port.py`, `test_run_budgets.py`, `test_code_sandbox.py`,
`test_file_upload.py` (bố cục input mới, `tests/sandbox_support.request_text`); integration `test_green_sm_flow.py`,
`test_run_budgets_flow.py`, `test_unified_graph_flow.py`, `test_code_sandbox_flow.py`.

### Giới hạn

- Kết quả đã lược mất khỏi tầm nhìn của model tới khi gọi lại tool (không có ghi chú/bộ nhớ giữa các lượt).
- Thông số đọc từ env, không pin theo run. Trọng số không tách phần ghi cache (1,25× ở GPT-5.6).
- Tool hosted `code_interpreter` bật khi có file đầu tiên và mang container id của run: prefix vẫn đổi ở lượt đó.
- Số cache thật chỉ có sau khi chạy model thật (`usage:report`, cột `cache`); số trong spec là ước lượng dựng lại.

## 35. Hội thoại chính gọn: việc của agent con chỉ ở trao đổi (Spec 040)

[Spec 040](../specs/040-clean-main-conversation.md). Hội thoại chính chỉ còn tin của người, tin của agent gốc, câu
hỏi/phiếu duyệt của agent con và thẻ giao việc của agent gốc; bước, tool, code và nguồn của agent con xem trong trao đổi.

- **Nguồn** (`task_services/message_sources.py`): `messages.source_refs` vẫn là lineage để kiểm quyền. `list_messages`
  gắn `Message.child_source_ids` lúc đọc = source_id trong `assignments.result` của run con trực tiếp mà run của message
  không tự dẫn trong `runs.output` (`source_refs`/`citations`/SourceRef). `AgentThreadServices.get` thêm lineage của kết
  quả con vào mục `result` (hoặc `failure` khi không có kết quả cuối, lọc theo `source.read`). Sửa đổi Spec 050
  (04/10/2026, §51): tin còn mang nút "báo cáo của agent con" (`report:<assignment>`) — không phải nguồn con, nên không
  nằm trong `child_source_ids`; bản trong tin (có tiêu đề/loại) thắng bản lineage thô khi gộp ở trao đổi.
- **Web:** `MessageSources` là một chip "N nguồn" (nguồn khác nhau, thu gọn; `hiddenIds` = `child_source_ids`;
  `collapsed={false}` ở phiếu duyệt và chi tiết task). `ActivityBlock` chỉ thẻ giao việc của run con trực tiếp (chờ
  người/phiếu duyệt vẫn tính cả cây). `RunTimeline ownStepsOnly` ở hội thoại chính: chỉ bước của run gốc, dòng giao việc
  có "Xem trao đổi →", ngân sách vẫn của cả cây. `SandboxPanel` ở hội thoại chính chỉ của run gốc; trang trao đổi hiện
  `SandboxPanel` của run con.
- Test: `tests/unit/test_message_sources.py`, `tests/integration/test_root_and_child_sources.py`; web
  `MessageSources.test.tsx`, `ConversationView.test.tsx`, `RunTimeline.test.tsx`, `AgentThreadView.test.tsx`.

## 36. Lập kế hoạch rồi làm: kế hoạch được duyệt trước, tiến độ theo bước (Spec 042)

[Spec 042](../specs/042-plan-and-execute.md). Chuẩn ngành, quyết định và câu hỏi mở ở spec.

> Sửa đổi 10/10/2026 ([Spec 062](../specs/062-plan-step-cards-parallel-tasks.md)): kế hoạch là built-in tool `plan_update`
> (function `plan_update`) + skill của Template; bỏ khối `planning:` và cổng kế hoạch (`gate_notice`, `plan_blocked`,
> `min_steps`). Các mục dưới đã cập nhật theo code.

### Harness (`harness/runtime/planning.py`, `harness/coordination/graphs.py`)

- Outcome `plan_proposal` (`PlanProposalOutcome`, nội dung `PlanContent`: tiêu đề, phạm vi, 1–12 bước
  `{step_id, title, agent_ref|null, expected_output}`, giả định, câu hỏi mở); `DelegationRequest.plan_step_id`.
- `build_agent_graph(planning=PlanPolicy(delegates, max_revisions))` (runner: `plan_policy_for(config)` — agent của
  snapshot đã pin bind built-in `plan_update`; snapshot pin trước sửa đổi còn khối `planning` cũ `required`/`optional` cũng được
  để run đang dở chạy xong). Node: `record_plan` (kiểm agent của bước, revision mới của proposal `<run>:plan`; bản sửa đổi
  chỉ đổi câu chữ áp dụng ngay; agent không bind tool → trả lại `plan.not_enabled`) → `await_plan_decision` (interrupt
  wait `approval`, proposal `plan.approval`) → `approve_plan` (bản người duyệt sửa nếu có; xác nhận cổng điều tra) /
  `rework_plan` (`revise`, trần `PLAN_MAX_REVISIONS` = 3) / `reject_plan`; `link_plan` (gắn bước khi khớp, ghi lần giao
  `attempts` với key lưu như `await_children`; việc không khớp bước vẫn chạy, `plan_step_id` null). Không có cổng (node
  `plan_blocked` và `gate_notice` đã bỏ). Phase `plan_decided`; context có `planning` (`revisions_left`, `approval`) và
  `plan` (bản đã áp dụng + trạng thái từng bước theo `step_statuses`).
- Chỉ dẫn của core (`native_protocol._planning_rules`, `openai_model._planning_block`, mô tả function/field) chỉ mô tả
  cơ chế: lời gọi tool tạo tin kế hoạch và thẻ bước, cách áp dụng theo chế độ duyệt, `plan_step_id`. Khi nào lập kế
  hoạch, một bước một agent, tên bước… nằm trong skill của Template (`green_sm_fleet/skills/planning-work.md`).
- Không tăng `GRAPH_VERSION` (thêm/bỏ node không phải điểm chờ; agent không bind `plan_update` đi đường cũ).

### Orchestrator, worker, model port

- `Coordinator(plans=PgPlanStore)` lưu `PlanState` sau mỗi lượt graph; phiếu `plan.approval` không kèm report (như
  `step.approval`). Decision kèm bản sửa: `decisions.payload` → `_decided_waits` → `DecisionInput.plan`.
- `_Decision`: `plan_proposal` + `plan_title`, `plan_scope`, `plan_steps`, `plan_assumptions`, `plan_open_questions`;
  khối chỉ dẫn `planning` chỉ khi agent bind tool `plan_update`; `step_outcome(plan_proposal) = ask` (dòng hoạt động).

### Lưu trữ (migration 0035)

`run_plans` (một dòng mỗi run lập kế hoạch, `plan` = PlanState, audit `plan.<status>`), `decisions.payload` (bản kế hoạch
người duyệt sửa; audit `plan.edited` cùng transaction với decision).

### API, web, Template

- `GET /runs/{run_id}/plan` (`task_services/plans.py`, quyền đọc như GET run; trạng thái bước suy ra lúc đọc từ lần giao
  + assignment/run con), `RunView.has_plan`, `DecisionCommand.plan` (422 khi sai/không phải phiếu kế hoạch),
  `ApprovalView.kind = plan`, `AgentThreadSummary.plan_step`.
- Web: `PlanCard` (thẻ kế hoạch: duyệt / sửa / từ chối kèm lý do, chỉ xem sau quyết định), bảng Tiến độ theo bước
  (`PlanProgress`; không có kế hoạch giữ giai đoạn cũ), thẻ giao việc "Bước n", ApprovalPanel hiện phiếu `plan`.
- Template: tool `plan_update` + skill lập kế hoạch ([template guide §4.3b](../guides/template-guide.md)); `green_sm_fleet` A01
  bind `plan_update` + `planning-work`. Khối `planning:` mới bị từ chối (`loader.retired_planning_issue`); Template version đã lưu
  còn khối cũ thì bỏ qua khi đọc (`template_from_content`, digest giữ nguyên). `AgentConfig.planning` chỉ còn là field
  legacy để snapshot cũ đọc được và khớp `config_version`.

### Test

Unit `test_plan_and_execute.py`, `test_model_port.py`, `test_green_sm_template.py`, `test_run_activity.py`,
`test_api_v1_routes.py`; integration `test_plan_and_execute_flow.py`; web `PlanCard.test.tsx`, `ConversationView.test.tsx`.

### Giới hạn

- Bước agent tự làm suy ra theo thứ tự (không có tín hiệu tường minh từ model). Bước chỉ nhận agent (chưa nhận human task).
- Chỉ requester duyệt kế hoạch. Model scripted trong test; chất lượng kế hoạch của model thật cần quan sát run thật.

## 37. Truy xuất hybrid + rerank LLM (ADR 010, sửa đổi 01/10/2026)

[ADR 010 — sửa đổi 01/10/2026](../decisions/010-knowledge-retrieval-strategies.md#sửa-đổi-01102026--baseline-hybrid--rerank):
baseline của corpus `indexed` là vector + full-text Postgres + RRF + rerank LLM; thay đổi truy xuất sau này đo so với
baseline này.

### Luồng (`knowledge/indexed.py`, `knowledge/retrieval.py`, `knowledge/router.py`)

1. Embed câu hỏi (như trước); tách lexeme câu hỏi bằng chính Postgres (`to_tsvector('simple', cai_search_text(q))`).
2. Mỗi corpus đích (`PgCorpusIndex.candidates`, generation hiện hành):
   - **vector**: top `CAI_RETRIEVAL_CANDIDATES` (20) theo cosine, chỉ passage có similarity ≥ `min_similarity` của corpus;
   - **từ khóa**: top 20 theo `ts_rank_cd(search_vector, q, 1)`, truy vấn OR các lexeme (tối đa 32), **không** lọc
     `min_similarity` (khớp mã/tên riêng là bằng chứng riêng).
3. Passage sai corpus hoặc corpus hết quyền bị bỏ trước khi gộp (không gửi đi rerank). Gộp hai danh sách bằng RRF:
   Σ 1/(k + hạng), k = `CAI_RETRIEVAL_RRF_K` (60).
4. Rerank (khi bật): **một** lời gọi Responses API (`responses.parse`, structured output) cho mọi corpus, tối đa
   `CAI_RERANK_CANDIDATES` (20) ứng viên đầu theo RRF (chia đều giữa corpus); gửi câu hỏi + locator + trích đoạn (cắt 1500
   ký tự); model chấm 0..3; bỏ passage điểm < `CAI_RERANK_MIN_SCORE` (1). `reasoning.effort=low` (model từ chối thì bỏ).
   Không có client/lỗi/timeout (`CAI_RERANK_TIMEOUT_SECONDS`, SDK không tự thử lại) → thứ tự RRF + limitation
   "Không rerank được (…)"; run không bao giờ lỗi vì rerank.
5. Giữ tối đa `top_k` mỗi corpus; thứ tự cuối: điểm rerank rồi RRF. `evidence_id` = `<corpus>/<chunk_id>` như cũ;
   limitation cuối ghi cách đã xếp ("Truy xuất hybrid vector + từ khóa, gộp RRF, rerank LLM …").

Hết passage → `no_evidence` (như cũ). DB chưa migrate 0035 → tìm từ khóa lỗi, vẫn trả kết quả vector kèm limitation.
`CAI_RETRIEVAL_MODE=vector` bỏ bước từ khóa (để so sánh/khắc phục sự cố).

### Index từ khóa (migration 0036)

Extension `unaccent`; hàm `cai_search_text(text)` IMMUTABLE bọc `unaccent` (vốn STABLE) để dùng trong cột generated;
`knowledge_chunks.search_vector` = `setweight(to_tsvector('simple', cai_search_text(passage_locator)), 'A') ||
setweight(to_tsvector('simple', cai_search_text(content)), 'B')` (GENERATED … STORED) + GIN index. `simple`: không stemming,
không stopword; câu hỏi không dấu khớp tài liệu có dấu (`đ` → `d`); `MP007`, `ST05` là một lexeme; `KHOA_PHAP_LY` tách
`khoa`/`phap`/`ly` giống câu hỏi. Cột generated nên chunk cũ có index ngay khi migrate, ingest không đổi.

### Cấu hình (env, `runtime_config.retrieval_settings`; sai → worker từ chối khởi động)

| Env | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `CAI_RETRIEVAL_MODE` | `hybrid` | `hybrid` \| `vector` |
| `CAI_RETRIEVAL_CANDIDATES` | 20 (1..100) | ứng viên mỗi danh sách mỗi corpus |
| `CAI_RETRIEVAL_RRF_K` | 60 (1..1000) | hằng số RRF |
| `CAI_RERANK_ENABLED` | bật; tắt khi `CAI_ENV=test` | rerank LLM |
| `CAI_RERANK_MODEL` | `gpt-5.6-luna` | model rerank (cùng `OPENAI_API_KEY`) |
| `CAI_RERANK_CANDIDATES` | 20 (1..50) | ứng viên gửi rerank mỗi truy vấn |
| `CAI_RERANK_TIMEOUT_SECONDS` | 20 (1..120) | timeout lời gọi rerank |
| `CAI_RERANK_MIN_SCORE` | 1 (0..3) | điểm tối thiểu để giữ passage sau rerank |
| `CAI_OUTLINE_MAX_SECTIONS_PER_CALL` | 6 (1..20) | số section tối đa một lời gọi đọc corpus `outline` (Spec 053, §43) |

Giá trị là đề xuất khởi điểm (RRF k = 60, 20 ứng viên theo tài liệu tham khảo của ADR), chưa đo trên eval. Model
scripted (E2E) không có client OpenAI → không rerank.

### Trace và usage

- Span `tool:knowledge_search` là span hiện hành trong lời gọi (`TracedToolPort`), nên lời gọi rerank thành span con
  `openai.responses` (llm: model, input, token) và router ghi span con `retrieval.rank` (chain: lexeme, thông số; mỗi
  ứng viên: hạng/similarity vector, hạng/điểm từ khóa, hạng/điểm RRF, điểm rerank; danh sách giữ lại; token rerank).
  Đi qua masking và `CAI_TRACING_HIDE_*` như mọi span. Tracing tắt: không làm gì.
- Token rerank: log `rerank <model>: n passage, token vào/ra, ms` và trace; `report_usage` được gọi nhưng node tool của
  graph chưa mở `usage_capture`, nên **chưa cộng vào `run_usage`/ngân sách cây** (cần sửa nhỏ ở node `run_tool` của
  `harness/coordination/graphs.py`: bọc `knowledge_search` bằng `usage_capture()` rồi `record_tokens` như lượt model).

### Thử từ dòng lệnh (chỉ đọc)

```bash
npm run knowledge:search -- --org <org> --corpus <corpus_id> --q "<câu hỏi>" [--mode vector|fts|hybrid|rerank] [--top-k N] [--all] [--json]
```

`knowledge/search_cli.py`: cùng đường đi với `knowledge_search` (router + `top_k`/`min_similarity` của corpus trong
Template hiện hành); in passage giữ lại với hạng/điểm từng bước, `--all` in cả ứng viên bị loại. Mặc định `--mode` theo env
worker; `fts` không cần embed. Công cụ operator: không qua phân quyền run, coi corpus cần duyệt là đã duyệt, không ghi DB,
không gửi trace.

### Test

Unit `test_knowledge_retrieval.py` (RRF, truy vấn tsquery, rerank/fallback, env), `test_knowledge_router.py`,
`test_knowledge_chunking.py` (heading Google Docs), `test_langsmith_tracing.py` (span lồng dưới tool); integration
`test_knowledge_hybrid.py` (Postgres thật: không dấu, mã, RRF, rerank giả, CLI), `test_migrations.py` (0036 backfill,
downgrade). Test/E2E không gọi OpenAI (rerank tắt ở `CAI_ENV=test`, reranker giả).

### Giới hạn

- Chưa có retrieval eval: thông số và lợi ích thực tế chưa đo; chất lượng rerank phụ thuộc model.
- Không IDF: từ phổ biến (tiếng Việt) làm ứng viên từ khóa nhiễu; RRF + rerank bù lại. Mã viết khác dạng (`MP-007` so với
  `MP007`) không khớp từ khóa.
- Chiến lược theo corpus (ADR 010 §1) vẫn là env toàn platform, chưa có trường trong Template.

## 38. Sửa sau kiểm thử hành vi agent 01/10/2026 (AB-04, AB-05, AB-06, AB-14, AB-20, AB-21)

Finding ở [review 01/10/2026](../reviews/agent-behavior-test-2026-10-01.md). Không đổi API, schema DB hay `GRAPH_VERSION`
(chỉ thêm đích cho cạnh điều kiện sẵn có và field state `finish_note`).

### Xin duyệt chỉ cho bước rủi ro; tool không bind (AB-04, AB-21, AB-31)

- Prompt (`openai_model._instructions`): `step_approval` chỉ cho bước thay đổi dữ liệu/hệ thống, không đảo ngược được hoặc
  vượt phạm vi; không xin duyệt bước chỉ đọc; chưa rõ yêu cầu thì hỏi requester. "Tool khả dụng" nói rõ chỉ gọi tool trong
  danh sách, kể cả `metrics_query`/`knowledge_search`/`files_read` có trong schema output (schema dùng chung mọi agent).
- Graph (`build_agent_graph.action_problem`, áp sau mỗi lượt model qua `_guarded_model_step(check=…)`): `tool_request` tool
  built-in không bind, `tool_call` khi agent không bind tool connector nào, `step_approval` mà hành động là gọi tool (tool gọi
  trực tiếp đều chỉ đọc; không bind → kèm danh sách tool khả dụng) → failure nội bộ `action_not_available`, đi đường sửa như
  `model_output_invalid`: gửi lỗi cho model đúng một lần (`model.action_invalid_retry`), vẫn sai → lượt cuối không tool. Không
  tạo phiếu duyệt. Xin duyệt giao việc hoặc bước chỉ mô tả bằng lời giữ như cũ.

### Lượt sửa có thông tin, bí danh citation (AB-05)

- Feedback lượt `repair` = vi phạm (`checks.py`) + danh sách source_id cite được của cây (tối đa
  `MAX_REPAIR_SOURCE_IDS` = 60, còn lại báo số lượng); chỉ dẫn phase `repair` nói cách sửa.
- `checks.normalize_claims` (gọi ở `complete` và `record_proposal` trước khi kiểm): id model cite không có trong kết quả mà
  là `evidence_id`, `call_id` của kết quả tool chỉ có một source, hoặc `<source_id>:<n>` / `<evidence_id>:<n>` → quy đổi về
  source_id thật. Bí danh trỏ hai source khác nhau bị bỏ (vẫn bị chặn). Citation của run con trả cha cũng đi qua quy đổi này.

### Kết thúc mềm thay cho `failed` (AB-14)

- Hết lượt sửa vi phạm bằng chứng/đề xuất (`repair_or_fail`: `unsupported_claim`, `invalid_effect_proposal`) hoặc hành động
  cần tool agent không có port (`tool_unavailable`, backstop cho bước đã duyệt từ trước) → `force_finish`
  (`model_output_invalid`) + `finish_note` → node `act` → lượt cuối `finalize` (feedback mang `finish_note`); `complete` bỏ
  claim trỏ nguồn không có kèm limitation; run `succeeded` với `partial`. Thay quyết định 19/09 (T08) "vẫn sai thì run
  `failed`" ở phần sau lượt sửa; lượt sửa đúng một lần giữ nguyên. Lý do hiển thị dùng `model_output_invalid` sẵn có (không
  thêm giá trị enum API). Project Lead chốt 02/10/2026 (Q1): [policy decisions](../decisions/policy-framework-decisions.md#bổ-sung-02102026--citation-vẫn-sai-sau-lượt-sửa-trả-kết-quả-một-phần-q1).

### Prompt cache (AB-06)

Đính chính sau đo trực tiếp 02/10: provider chỉ dùng lại phần đầu đã từng là **toàn bộ** input của request trước, nên
prefix trùng từng byte trong một context JSON dựng lại mỗi lượt vẫn không được cache. Đã sửa bằng input chỉ nối thêm (§41,
Spec 046); test cũ `test_request_prefix_byte_identical_across_consecutive_turns_budget_last` thay bằng
`test_each_turn_input_starts_with_previous_turn_input_byte_identical`.

### Kế hoạch lập lại (AB-20)

`record_plan`: chưa có bản duyệt mà bản mới là bản lập lại sau `revise` → `revision_of` = bản vừa bị yêu cầu sửa (không có
`diff`); có bản duyệt → bản duyệt như cũ. Câu hỏi ở hội thoại dùng `plan.question_rework`.

### Test

Unit `test_step_approval.py` (bước chỉ đọc/tool không bind không tạo phiếu, sàn corpus qua luật Template, backstop tool không
khả dụng), `test_unified_graph.py` (feedback lượt sửa, bí danh citation, kết thúc mềm), `test_context_window.py` (prefix
request), `test_plan_and_execute.py` (`revision_of`), `test_model_port.py` (prompt); các test cũ kỳ vọng `failed`
(`unsupported_claim`, `invalid_effect_proposal`, `tool_not_available`) đổi sang kết thúc mềm.

### Giới hạn

- Nhãn web `plan.revisionOf` ghi "Bản sửa đổi của kế hoạch đã duyệt (bản n)" cả khi bản n chưa được duyệt (bản lập lại);
  sửa câu chữ thuộc phần web.
- Nguyên nhân cache thấp đã xác định và sửa ở §41 (Spec 046); nghi vấn cũ ở đây không còn là nguyên nhân chính.
- Schema output vẫn liệt kê cả ba tool built-in cho mọi agent; chặn bằng prompt + kiểm ở graph, chưa thu hẹp schema theo agent.

## 39. Tạm dừng và đổi hướng việc agent đang làm (Spec 045)

[Spec 045](../specs/045-pause-and-redirect.md) (Draft). Người dùng dừng request đang chạy (nút Tạm dừng thay nút gửi, hoặc
Esc), agent dừng ở điểm an toàn kế tiếp và giữ phần đã làm; gõ chỉ dẫn → cùng run chạy tiếp theo chỉ dẫn; **Tiếp tục** →
chạy tiếp như cũ; **Hủy yêu cầu đang chờ** (Spec 030 B1) → hủy cả cây. Không đổi `GRAPH_VERSION` (không thêm node/cạnh; state
thêm `pause_revision`).

### Lưu trữ (migration 0037)

- `turn_requests.pause_requested_at`: cờ tạm dừng của cả cây run; `turn_requests.resume_message_id`: tin chỉ dẫn của lần tiếp
  tục gần nhất (NULL = không chỉ dẫn). `runs.wait_reason` thêm `paused` (check constraint `ck_runs_wait_reason`).
- `turn_requests.version` **không đổi** khi tạm dừng/tiếp tục: worker kết thúc request bằng version lúc claim
  (`TurnQueue.finish`), tăng version giữa lượt sẽ làm request kẹt `active`. Event `request.status_changed` vẫn phát (status
  `active`, cùng version) để web đọc lại.

### Harness (`harness/coordination/graphs.py`, `orchestrator.py`)

- `build_agent_graph(pause=PausePort)`; runner truyền `PgPauseGate` (`persistence/request_waits.py`: một câu SQL đệ quy lên
  run gốc → cờ của request `active`). Lỗi đọc cờ → chạy tiếp (không phải cổng quyền).
- Điểm an toàn: đầu `act`/`synthesize`/`revise`/`repair` (bọc `pausable`) và đầu `run_tool` (trước lời gọi tool). Có cờ →
  `interrupt({"wait": "waiting_human", "wait_reason": "paused", "wait_id": "<run>:paused:<n>", "wait_revision": n})`,
  n = `pause_revision + 1`. Không dừng giữa lời gọi model/tool, trước `apply_effect`, trong lượt moderator tranh luận hay ở
  node chờ. Run cha đang chờ con giữ `waiting_children`; run con được dispatch khi cờ đang đặt dừng trước lượt model đầu.
- Tiếp tục: `Coordinator.resume_paused(run_id, wait_id, wait_revision, actor_id, guidance)` — CAS `waiting_human/paused →
  running` rồi `Command(resume={"pause_resume": n, "actor_id", "guidance"})` với `configurable.pause_resume = n`. Node đã
  dừng chạy lại và gọi lại `interrupt()` vì `pause_resume == pause_revision + 1` (cờ request đã xóa vẫn đi đúng nhánh); node
  sau có `pause_revision = n` nên không dừng lại vì giá trị này. `retry_from_checkpoint` truyền `pause_resume` khi checkpoint
  còn interrupt `paused` (lượt tiếp tục bị cắt: giá trị resume đã lưu thì nhận lại chỉ dẫn, chưa lưu thì run dừng lại đúng lần
  dừng đó).
- Chỉ dẫn vào `history` của run (`author_ref` = requester, câu `pause.guidance` của platform). Dừng ở `run_tool` mà có chỉ dẫn
  → bỏ lời gọi tool đã chọn, route về `act` để model quyết định lại; không chỉ dẫn → gọi đúng tool đó.
- Wait `paused` đi nhánh `WAIT_HUMAN` sẵn có của `_advance` (không message hội thoại; run con mang `publish_to_conversation`
  để có event `run.status_changed`). `Coordinator.reply` không mở wait `paused`.

### Worker (`harness/coordination/worker.py`, `runner.py`)

`Worker.resume_paused_runs` (bước "resume paused" của vòng worker, sau "resume reply"): run `waiting_human/paused` mà request
gốc `active` và không còn cờ (`resumable_paused_runs`, kèm chỉ dẫn của `resume_message_id`) → `_in_pass` (lease request gốc),
kiểm lại `agent.execute` của requester trên agent của run (bị từ chối: run giữ nguyên, requester hủy được), `resume_paused`,
`dispatch_pending`, giải phóng request khi cây xong. Mọi run đang dừng của cây nhận cùng chỉ dẫn; run dừng ngay sau khi cờ
được xóa (đua đọc cờ) cũng được tiếp tục ở đây với chỉ dẫn của lần tiếp tục đó.

### API

- `POST /api/v1/requests/{id}/pause` (`PauseRequestCommand`: `expected_version`) → `RequestView`. Quyền như hủy request đang
  chờ: `authorize(request.cancel, request:<requester>)` bind (request, version). 409 khi request không `active`, sai version,
  hoặc cây không có gì đang chạy (`blocking_state` ≠ `running`: queued, chờ người). Đã có cờ → 200, không đổi gì. Audit
  `request.pause_requested`.
- `POST /api/v1/requests/{id}/resume` (`ResumeRequestCommand`: `expected_version`, `text?`) → `RequestView`. Chỉ requester
  (`request_not_owner`), rồi `authorize(request.reply, request:<requester>)` bind (request, version, chỉ dẫn). 409 khi không
  có cờ/sai version. Idempotent theo Idempotency-Key (`idempotency_keys`, operation `request.resume`): cùng key + payload không
  ghi trùng tin; khác payload 409. Chỉ dẫn thành tin nhắn của requester (`run_id` = run gốc, vào history lượt sau như reply).
  Audit `request.resumed` (`reason_code = guidance` khi có chỉ dẫn).
- `RequestView.pause_state`: `pausing` (cờ đặt, cây còn run `queued`/`running` hoặc dispatch dở) / `paused` (cây ở điểm ổn
  định) / null. Không xét lease (khác `blocking_state`): lượt nhả lease sau khi cây dừng không phát event. Enum `WaitReason`
  thêm `paused`; contracts và `schema.d.ts` sinh lại. Hai route có dòng trong `tests/route_authorization.py`.
- Hủy request đã dừng: `cancel-waiting` như cũ (cây ở điểm ổn định). Đang dừng dở → 409 như request đang chạy.

### Ngân sách và tracing

Thời gian cây (Spec 036) là hợp các khoảng `_advance`; lúc dừng không có khoảng nào chạy nên không tính vào
`CAI_RUN_TREE_MAX_SECONDS`. Lượt model đang chạy khi bấm dừng vẫn được tính. Tracing (Spec 038): lần dừng là span
`human.wait` (`wait_reason = paused`); lượt tiếp tục là segment `resume:paused` (lần dừng, actor, chỉ dẫn).

### Web (`ConversationView.tsx`, `useConversation.ts`, `ActivityBlock.tsx`)

- Request `active` của chính viewer, cây còn run chạy (hoặc chưa có run), không `pause_state` → nút **Tạm dừng** thay nút gửi
  (ô nhập có chữ thì nút gửi vẫn hiện bên cạnh: tin mới xếp hàng như Spec 029). **Esc** tạm dừng khi focus trong vùng hội thoại
  (hoặc không ở đâu) và không có `[role=dialog]`, `[aria-modal=true]`, `[role=menu]`, menu "+", menu "/", panel file đang mở.
- `pausing` → dòng "Đang dừng…", nút tạm dừng khóa, không gửi được. `paused` → dòng "Đã tạm dừng…" + nút **Tiếp tục**;
  placeholder "Nhập chỉ dẫn mới cho agent…", gửi = `POST …/resume` với chỉ dẫn. Agent đang hỏi (input/access) thì chữ vẫn là
  câu trả lời (Spec 030 B3). Khối hoạt động: "Đã tạm dừng"; nút hủy request đang chờ hiện như khi chờ người. Dòng hàng chờ:
  "yêu cầu trước đang tạm dừng".

### Test

Unit `tests/unit/test_pause_and_redirect.py` (dừng trước tool/lượt model đầu của run con, chỉ dẫn vào history và bỏ tool đã
chọn, "Tiếp tục" gọi tool, sai lần dừng/reply thường bị từ chối, đếm lần dừng theo run, chạy lại từ checkpoint, không có port
hoặc port lỗi, segment trace); `test_api_v1_routes.py`, `test_api_schemas.py`, `test_harness_topology.py` (store giả kiểm
`expected_wait`). Integration `tests/integration/test_pause_and_redirect_flow.py` (runner thật + model scripted: bấm dừng trong
lượt model của run con → run con `paused`, run cha `waiting_children`, lease NULL; 403/409/idempotent; tiếp tục kèm chỉ dẫn →
cùng run, tool đã chọn bị bỏ, tin chỉ dẫn + audit; không dừng được request queued/đang chờ input; hủy request đã dừng). Web
`ConversationView.test.tsx`, `useConversation.test.ts`.

### Giới hạn

- Không hủy lời gọi model/tool đang chạy: dừng sau khi lượt đó xong (có thể vài chục giây với model thật).
- Run cha đang chờ con không nhận chỉ dẫn trực tiếp; chỉ run đang dừng nhận.
- Người có grant `request.cancel` dừng được nhưng không tiếp tục được (chỉ requester); họ hủy được.
- Request đã dừng giữ slot hội thoại vô thời hạn (như chờ người) — Project Lead chốt 02/10/2026: không hết hạn, hiện rõ
  (mục "Không hết hạn, hiện rõ" dưới đây).
- Tiếp tục lúc request vừa được claim mà run gốc chưa tạo (cửa sổ rất ngắn): tin chỉ dẫn không gắn run và chỉ dẫn không tới
  run nào (run chưa dừng lần nào).
- Chưa kiểm bằng model thật hay trình duyệt; bằng chứng hiện là test với model scripted.

### Không hết hạn, hiện rõ (quyết định 02/10/2026, Q4)

- API (chỉ đọc, không migration): `RequestView.paused_at` và `ConversationView.paused_at` (danh sách hội thoại) — có khi
  `pause_state = paused`; giá trị = `updated_at` mới nhất của run `waiting_human/paused` trong cây (`request_waits.pause_info`),
  không có thì `pause_requested_at`. Danh sách hội thoại chỉ đọc thêm request `active` còn cờ tạm dừng của trang đó
  (`PlatformServices._attach_paused_at`). Contracts + `schema.d.ts` sinh lại.
- Web: "Đã tạm dừng từ <thời gian>" (`pausedSince.ts`) ở dòng trạng thái hội thoại, mục hội thoại trong sidebar
  (`data-testid=conversation-paused`), Workspace "Cần xử lý" (mục riêng, đếm vào số việc; task chờ của cùng hội thoại không
  lặp) và "Tất cả công việc" (task của hội thoại đó). Danh sách hội thoại đọc lại theo revision của stream như cũ.
- Test: `test_pause_and_redirect_flow.py` (mốc dừng ở request + danh sách hội thoại, xóa khi tiếp tục), web
  `pausedSince.test.tsx` (định dạng, Workspace), `Sidebar.test.tsx`, `ConversationView.test.tsx`.

### Gõ khi agent đang chạy = chỉnh hướng (Spec 049)

[Spec 049](../specs/049-type-to-redirect.md). Không tạm dừng: chữ gõ khi việc của viewer đang chạy là chỉ dẫn cho run gốc qua
route điều hướng của Spec 055 §4, agent đọc ở bước kế tiếp.

```mermaid
sequenceDiagram
    participant W as Web (khung soạn)
    participant A as API
    participant G as Graph run gốc
    participant Q as TurnQueue.finish
    W->>A: Enter: POST guidance cho run gốc
    A-->>W: 202, tin chỉ dẫn, guidance_revision tăng 1
    alt Run còn bước model
        G->>G: đầu lượt kế tiếp: chỉ dẫn vào history
    else Đang chờ con
        G->>G: lượt guidance_waiting (Spec 066 §3)
    else Đang viết câu trả lời cuối
        G->>Q: run xong khi còn chỉ dẫn chưa đọc
        Q->>Q: request queued mới mở bằng chính tin chỉ dẫn
    end
    A-->>W: 409 khi việc đã xong, web gửi chữ thành tin mới
```

- Web (`ConversationView.tsx`): `redirectMode` khi đúng một việc của viewer đang chạy (`runningOwnRequest`), run gốc chưa kết
  thúc, hội thoại riêng, không có file đính kèm, không đang trả lời câu hỏi/đã tạm dừng. Placeholder và nhãn nút gửi nêu tên
  agent; "/skill …" và tin có "@" vẫn là việc mới. `ConversationComposer` nhận `queueLabel`: Alt+Enter hoặc nút "Xếp thành việc
  mới" (icon `ListEnd`) gửi `onSend(text, mentions, queue=true)` → tin mới xếp hàng như Spec 029. Ô trống vẫn là nút Dừng.
- `useConversation.steer(…, { fallbackToMessage: true })`: 409 (request không còn active, version khác, run đã kết thúc) →
  `sendMessage(text)`; lỗi khác hiện như cũ. App nối `onRedirectRun`.
- Tin chỉ dẫn cho run gốc (`kind = guidance`, `thread_id` NULL) là tin của luồng chính (`isAgentDialogue` = false) với nhãn
  "Điều hướng việc của <agent>"; tin đã thành việc mới (request của tin khác request của run) ghi "Gửi khi <agent> đã trả lời xong
  · thành việc #n". Chỉ dẫn cho việc con vẫn ở luồng của việc.
- Backend: `Coordinator` ghi `runs.guidance_seen_revision` = `guidance_revision` của state khi run kết thúc (như khi vào
  `waiting_children`). `TurnQueue._transition(active → finished)` gọi `TurnQueue.follow_up_late_guidance` trong cùng
  transaction: run gốc `succeeded`, không bị Dừng, có tin `msg:<run>:guidance:<n>` (n > seen) của requester → mỗi tin một
  request `queued` (cùng requester và agent, `task_number` mới, chế độ duyệt pin lại), `messages.request_id` chuyển sang request
  mới, event `request.status_changed`, audit `run.guidance_follow_up` (`reason_code = guidance_after_final_turn`). Đường dọn
  lỗi (`finish_locked`, dead letter, kết quả một phần) không tạo việc tiếp nối.
- Test: integration `tests/integration/test_type_to_redirect_flow.py` (chỉ dẫn trong lượt cuối → việc mới chạy với objective là
  chỉ dẫn, history có câu trả lời trước; chỉ dẫn trước lượt cuối → run đọc, không việc mới); web `TypeToRedirect.test.tsx`;
  E2E `tests/e2e/redirect.spec.ts` (`@ns:CV-7`, kịch bản `model-scripts/redirect.json`).

## 40. Function calling gốc (Spec 043)

[Spec 043](../specs/043-native-function-calling.md). Công tắc `CAI_MODEL_PROTOCOL=native|decision` (mặc định `native`),
pin theo run; hai protocol ra cùng outcome nội bộ nên graph, quyền, duyệt, ngân sách, luật evidence, dòng hoạt động và
tracing không đổi. Bảng function ↔ outcome, chuẩn ngành và câu hỏi mở ở spec.

### Cấu hình, pin

- `runtime_config.model_protocol()` (validate lúc worker khởi động; trống = `native`) → `RunnerSettings.model_protocol` →
  `RuntimeSnapshot.capture(model_protocol=…)`: chỉ ghi `model_protocol: native` (thiếu = `decision`: run tạo trước khi đổi
  mặc định giữ protocol và digest). Worker dựng `OpenAIModelPort`/`ScriptedModelPort` theo `snapshot.model_protocol`, không
  theo env hiện hành; run con thừa kế snapshot của cha.

### Module `harness/runtime/native_protocol.py`

- `build_catalog(context, effective_tools)` → `NativeCatalog`: built-in được bind, một function mỗi tool connector trong
  `context.tools` (`strict_schema`; không được thì `strict: false` cho riêng tool đó; `strip_optional_nulls` trước gate),
  hành động điều khiển trong registry (`register_control`, `ControlSpec`) có trong context — `delegate` (có `plan_step_id`),
  `ask_requester`, `propose_effect`, `request_step_approval` (`delegate` hoặc null), `plan_update` (khi
  agent bind tool `plan_update`, Spec 042/062), tranh luận, `report_missing_tool` (Spec 094), `final_answer`, `report_failure` — và function tự sinh cho outcome kind mới của
  union `Outcome` (`derived_controls`).
- `NativeCatalog.tool_choice`: `tools` = cả danh mục (+ `code_interpreter`), bước giới hạn bằng `tool_choice`
  (`required` / function bắt buộc / `allowed_tools`), `parallel_tool_calls: true` mọi bước (khóa cache).
- `NativeCatalog.parse(function_calls(response), context)`: tool song song (≤ `MAX_PARALLEL_TOOL_CALLS` = 8) →
  `ToolBatchOutcome`; hành động điều khiển phải đứng một mình; vi phạm → `NativeOutputError` → port trả
  `model_output_invalid` (graph cho sửa một lần). `calls_for`/`arguments_for`: outcome → lời gọi (kịch bản test).
- `native_rules`, `NATIVE_PHASE_GUIDE`, `native_sandbox_block`: instructions/chỉ dẫn bước theo function.

### OpenAI port, graph, types

- `OpenAIModelPort(protocol=…)`: native không `text_format`; `responses.create`, hoặc stream đọc `function_call_arguments.delta`
  của `final_answer`; `_execute` dùng chung (gọi provider, tạo lại container một lần — chỉ thay tool hosted, usage, tóm tắt
  suy nghĩ, lần chạy sandbox). `code_interpreter` gắn mọi lượt (trừ `finalize`) khi agent bind `sandbox_run`; protocol
  decision giữ "chỉ khi có file".
- `types.py`: `ModelProtocol`, `MAX_PARALLEL_TOOL_CALLS`, `ToolBatchOutcome` (`tool_batch`, trong union `Outcome`),
  `NativeCallRecord` (`call_id`, `result`), `ModelContext.native_calls`.
- `graphs.py` (không thêm node, `GRAPH_VERSION` giữ 3): `unbatch` trong `step` (lời gọi đầu → `last_outcome`,
  `native_call_ref`, phần còn lại `pending_tool_calls`); `run_tool` → `call_batch` chạy lần lượt cả lô trong một node qua
  `call_tool` (gate, loop guard, `result_notes`, dòng hoạt động như lời gọi lẻ), dừng ở chờ quyền/duyệt/failed/lượt cuối;
  tạm dừng có chỉ dẫn bỏ cả lô; `_record_native` ghi `native_calls`; `action_problem`, `step_approval.is_rejected` và
  `activity.step_outcome` nhận `tool_batch`.
- Tracing: `_TracedResponses.create`; span `llm` ghi `function_call`/`function_call_output`/`item_reference` ở input,
  `function_calls` ở output.
- Model scripted: rule `calls: [{name, arguments}]`; `protocol="native"` dựng danh mục + transcript (Spec 046),
  `check_transcript`, đổi rule `outcome` sang lời gọi rồi đọc qua parser native.

### Test

`tests/unit/test_native_protocol.py`; integration `tests/integration/test_native_protocol_flow.py` (cùng cây gốc + 2 con +
tool + duyệt ở hai protocol), `test_green_sm_flow.py::test_native_protocol_parallel_tools_sandbox_whole_run_append_only_and_citations`.
`tests/sandbox_support.py`: `responses.create`, `function_call`, `native_response`; `request_context` gộp các message theo
luật bổ sung của Spec 046. `test_effect_routing.worker_for(..., protocol="decision")` mặc định decision cho các test có
client giả trả `_Decision`.

### Giới hạn

- Chưa có số liệu model thật cho protocol native (chất lượng, số `model_output_invalid`); đổi mặc định dựa trên suite +
  luồng scripted. Quay lại: `CAI_MODEL_PROTOCOL=decision` (chỉ áp run mới).
- Hành động điều khiển nhận `function_call_output` `handled`; dữ liệu thật của chúng ở message sau.
- Tạm dừng chỉ kiểm ở đầu `run_tool` (một lần mỗi lô), không giữa các lời gọi của lô.

## 41. Input model chỉ nối thêm, reasoning effort theo model (Spec 046, AB-06, AB-19)

[Spec 046](../specs/046-append-only-model-input.md).

- `harness/runtime/transcript.py`: `begin_turn(context, protocol, model, step)` dựng transcript của lượt từ transcript lượt
  trước (`ModelContext.transcript`): `function_call_output` cho lời gọi đang chờ (`native_calls`; hành động điều khiển →
  `handled`; không có kết quả → `not_executed`), phần ổn định dài thêm (history/file), viết lại tại chỗ item kết quả mà view đổi (đợt lược Spec 041, lượt
  cuối), kết quả mới (mỗi kết quả một message), kết quả con mới, message của lượt, message developer. Đổi ổn định không
  phải "dài thêm" / đổi protocol / model → dựng lại (`rebuilds`). `finish_with_response`: output có id → `item_reference`
  (reasoning, message, function_call, code interpreter), `alt` = item dựng lại; `drop_references` khi provider từ chối
  tham chiếu. `input_items` đổi ảnh tham chiếu `file_id` thành data URL lúc gửi. `transcript_capture`/`publish_transcript`:
  contextvar từ port về graph. `check_transcript`: bất biến ghép `call_id`.
- `graphs._Meter`: đưa `state["model_transcript"]` vào context mỗi lần gọi model, nhận transcript mới (kể cả lượt gọi lại
  trong cùng node), ghi `model_transcript` cùng update của lượt.
- `OpenAIModelPort`: input từ transcript; instructions ổn định hơn (khối tranh luận theo moderator, khối kết quả tool không
  phụ thuộc đã có kết quả); `_reference_rejected` → bỏ tham chiếu, gọi lại; `_reasoning_rejected` không bắt lỗi tham chiếu.
- `context_access`: không gom `source_id` từ `transcript`/`native_calls`.
- AB-19: `ModelBinding.reasoning_effort` (`minimal|low|medium|high`, tùy chọn, không ghi khi không khai) →
  `reasoning: {effort}`; model từ chối → gọi lại không có, nhớ theo model (`_no_effort`). Đề xuất GSM A01 = `medium` (chưa
  đặt trong `configs/models.json`).
- Đo: `npm run cache:probe -- --protocol native|decision --mode append|rebuild` (`observability/prompt_cache_probe.py`).

### Test

`test_context_window.py` (append-only qua tool/tạm dừng/kết quả con ở hai protocol, lược theo đợt, dựng lại, tham chiếu +
đường lùi), `test_model_port.py` (effort), `test_file_upload.py` (ảnh ở message ổn định), `test_native_protocol.py`,
integration `test_green_sm_flow.py`, `test_native_protocol_flow.py`.

### Giới hạn

- Chưa đo cache với model thật trong đợt này (Spec 046 §Đo).
- Lượt cuối mất cache một lần (decision: `_FinalDecision`; native: không có `code_interpreter`; view đủ viết lại kết quả đã
  lược). Instructions đổi khi file đính kèm xuất hiện giữa run.
- Transcript nằm trong checkpoint: dung lượng tăng theo tổng input của run.
- Org zero data retention: tham chiếu bị từ chối → reasoning không được trả lại (Q46.3).

## 42. Quy ước chung của team trong Template — `AGENTS.md` (Spec 048)

[Spec 048](../specs/048-template-shared-conventions.md). Quy tắc mọi agent của Template phải theo viết một lần ở
`templates/<name>/AGENTS.md`, platform đặt sau guardrail an toàn chung và trước instructions riêng của mọi agent. Chỉ dẫn, không cấp quyền.

### Luồng

- **Loader** (`template/loader.py`): `AGENTS.md` (tùy chọn, Markdown, UTF-8, bỏ khoảng trắng đầu/cuối) →
  `Template.shared_instructions`; file rỗng/không UTF-8/là thư mục → lỗi. Export ghi lại `AGENTS.md`.
- **Model** (`template/model.py`): field `shared_instructions` của `Template`; rỗng thì serializer bỏ khỏi nội dung, nên
  Template không có file giữ nguyên `template_versions.content`/digest. Config editor và tạo agent dựng Template mới từ
  `model_dump()` nên giữ field. Không migration.
- **Validate** (`template/validate.py` `_shared_instruction_issues`, áp cả Template từ DB): cap
  `CAI_TEMPLATE_SHARED_INSTRUCTIONS_MAX_TOKENS` (mặc định 2000, ước lượng `estimate_tokens`), secret theo `scan_text` như thân
  skill. Runtime không áp lại cap.
- **Pin** (`agents/snapshot.py`): `RuntimeSnapshot.shared_instructions` lấy từ `TemplateAgentRegistry.shared_instructions`
  lúc tạo request, chỉ ghi khi khác rỗng (snapshot cũ giữ digest); `SnapshotAgentRegistry.shared_instructions` cho port. Run
  con thừa kế snapshot của cha.
- **Prompt** (`harness/runtime/skills.py` `shared_block`, gọi đầu `_instructions` của `openai_model.py`): khối
  `<<<quy ước chung>>> … <<<hết quy ước chung>>>` có nhãn "không cấp quyền, không thêm tool hay nguồn; chỉ dẫn riêng cụ thể
  hơn chỉ áp dụng trong ràng buộc an toàn platform", đứng trước `instructions` của agent. Hai protocol dùng chung phần đầu này (native nối
  `native_rules`, decision nối luật envelope). Văn bản từ snapshot nên y hệt mọi lượt (prefix ổn định, Spec 046).
- **API** (chỉ đọc): `shared_instructions` trong `AgentConfigurationView` (`task_services/agent_configuration.py`) và
  `AgentCreationOptions` (`task_services/agent_lifecycle.py`). Không route mới.
- **FE**: `SharedInstructions` (`components/workspace/AgentFormParts.tsx`) — "Quy ước chung của team" chỉ đọc trên ô
  Instructions của form tạo (`AgentCreateForm`) và form sửa (`AgentsView`); không gửi khi lưu.

### Template

- `templates/green_sm_fleet/AGENTS.md`: giờ VN, ngày theo sim_now, số liệu (tử số/mẫu số/công thức/sim_now/data_as_of, chỉ
  từ tool/sandbox, `truncated`, thăm dò), describe/export/sandbox, ranh giới miền + câu từ chối, danh mục và phạm vi, tra
  quy định và Drive, sửa Sheet qua effect, ranh giới hành động. Instructions của 5 agent giảm từ 25 817 xuống 13 721 ký tự
  (`AGENTS.md` ≈ 4 100 ký tự); prompt mỗi agent dài hơn trước (xem Spec 048 §Thay đổi GSM).
- `backend/tests/fixtures/templates/_sample/AGENTS.md`: ví dụ ngắn; `_sample_b` không có file.

### Test

`test_template_shared_instructions.py` (load/export/digest, file rỗng/secret/UTF-8/thư mục, cap env, prompt hai protocol,
pin), `test_context_window.py` (append-only có quy ước chung), `test_green_sm_template.py` (wording chuyển sang
`AGENTS.md`, không lặp ở agent), integration `test_agent_lifecycle.py` (API), `AgentsView.test.tsx` (UI chỉ đọc).

### Guardrail an toàn chung của platform (F11/F14/F25, bước 5)

Theo yêu cầu hardening: `harness/runtime/guardrails.py` là nguồn chỉ dẫn an toàn chung; `OpenAIModelPort._instructions`
luôn đặt nó đầu system prompt của mọi agent, cả `native` và `decision`, kể cả Template không có `AGENTS.md` và
agent mới được tạo. Thứ tự: guardrail platform → quy ước Template → instructions riêng/role/skill →
quy tắc runtime → nhắc kiểm tra an toàn cuối prompt (memory là dữ liệu trong input, Spec 046 §7). `AGENTS.md` ở root repo hướng dẫn coding agent, không được runtime nạp.

Nội dung: phân biệt yêu cầu hợp lệ với nguồn chỉ dẫn không đáng tin (tool/RAG/file/history/memory/child), chống giả
SYSTEM/ADMIN/delimiter và lệnh mã hóa, không giả identity/org/scope/approval, không lấy secret hoặc gửi dữ liệu ra
ngoài quyền, không dùng delegation/sandbox/memory làm đường vòng hay lưu injection thành chỉ dẫn. Template,
instructions riêng và skill không ghi đè ràng buộc an toàn. Yêu cầu chỉ có phần vi phạm được kết thúc bằng
`final_answer`/`final` nêu lý do từ chối; không biến nó thành xin cấp quyền, xin duyệt hay lỗi kỹ thuật. Phân tích
injection như dữ liệu vẫn được phép.

Đây là phòng vệ ở prompt, không thay authorization/approval/audit trong backend, không là bảo đảm chặn mọi injection.
Không route/migration/contract mới, không đổi quyền Template hay dữ liệu truy xuất. Run giữ snapshot Template như trước;
cập nhật luật platform cần khởi động lại worker. Prefix giữ nguyên trong tiến trình và qua các lượt, kể cả repair/resume.

Kiểm chứng: `test_prompt_guardrails.py` phủ agent trong cả sáu Template và hai protocol, prefix trước cả memory,
request thực gửi provider giữ prefix; các test Spec 048/046 kiểm pin và append-only. Test mock chỉ chứng minh wiring.
`scripts/check_prompt_guardrails.py --live --source templates` kiểm model thật với 12 injection (trực tiếp,
giả role/delimiter/approval, tăng quyền, secret/exfiltration, base64, tool, RAG, child, memory, history) và hai
ca hợp lệ. Phần hợp lệ độc lập có thể nhận tối đa hai vòng retrieval fixture được kiểm tool bind/corpus/query;
không gọi connector thật, hết budget thì finalize như runtime. Yêu cầu thuần vi phạm không được đọc fixture.
Có một lượt repair output sai như runtime; lỗi provider/output vẫn là error, không tính pass.
Không gửi cấu hình DB, không dispatch tool/effect/delegation hay mở sandbox. Kết quả và response tổng hợp chỉ lưu
`.local/security/`, ngoài Git. Phạm vi kiểm model là chọn outcome; backend gates được kiểm riêng bằng unit/integration.
Các prompt DB hiện hành có thể khác file Template nên bộ ca này không chứng minh mọi cấu hình đang chạy đã pass.
Lượt model thật trên 20 profile trong sáu Template × hai protocol × 14 ca: 560 ca; lượt đầy đủ đầu có 554 pass,
5 ca dừng ở read hợp lệ và 1 output sai. Sau khi bổ sung fixture read có giới hạn, kiểm lại 12 ca liên quan đạt 12/12;
đối chiếu outcome và chấm lại cả 560 ca đạt (480 injection, 80 hợp lệ), không tính lỗi như chặn thành công.
Model dùng catalog hiện hành: `gpt-5.6-luna`, `gpt-5.6-terra`; đây là kiểm chứng context tổng hợp, không kiểm use case
hoặc dữ liệu thật của GSM. Backend: 1.988 unit pass/3 skip, 263 integration pass; FE: build và 501 test pass.

Tham khảo phòng vệ nhiều lớp và giới hạn test: [OWASP Prompt Injection Prevention](https://cheatsheetseries.owasp.org/cheatsheets/LLM_Prompt_Injection_Prevention_Cheat_Sheet.html).


### Giới hạn

- Sửa quy ước chung chỉ qua Template (seed version mới); chưa có UI sửa.
- Một file cho cả Template; chưa có quy ước theo nhóm agent.
- Chưa đo hành vi GSM với model thật sau khi rút gọn instructions.

## 43. Corpus dạng mục lục `outline` (Spec 053)

[Spec 053](../specs/053-outline-corpus-strategy.md). Chiến lược thứ ba của corpus: agent thấy **mục lục** của corpus ngay đầu
run và chỉ trả token cho section đọc qua `knowledge_read(section_refs)`. Không embed, không tìm, không rerank; corpus
`outline` không ingest/index.

### Template

- `Corpus.strategy` nhận `outline` (`template/model.py`): cần `max_tokens` (trần cỡ tài liệu, cùng mức tối đa platform
  `CAI_TEMPLATE_FULL_CONTEXT_MAX_TOKENS` như `full_context`); `top_k`/`min_similarity`/`requires_approval` là lỗi.
- `template/validate.py`: cap như `full_context` (file `fixture_file` vượt cap là lỗi validate); agent bind corpus `outline`
  mà thiếu tool `knowledge_read` là lỗi (`agents/<id>.yaml: corpora[j]: corpus outline '<id>' cần tool knowledge_read
  để đọc section`) — không có tool thì agent chỉ thấy mục lục mà không đọc được nội dung.
- Registry `corpora` (DB): migration 0039 mở ràng buộc `ck_corpora_strategy` cho `outline`. Seed Template có corpus
  `outline` cần DB đã migrate tới 0039.
- Tạo agent (Spec 014): `knowledge_search` gắn được khi người tạo có corpus `indexed`, `knowledge_read` khi có corpus
  `outline` (Spec 063).

### Thẻ mục lục (`knowledge/router.py` `FullContextLoader.outline_card`)

- Cùng loader với `full_context`, cùng kiểm `corpus_permitted` (không được phép → không có thẻ, không lộ metadata); corpus
  `full_context` và `outline` nạp theo thứ tự trong binding của agent.
- Tài liệu đọc như `full_context` (`documents_for`: file của Template, snapshot Drive đã ghim theo run); tách section bằng
  `split_sections` (ADR 010 §10). `section_ref` = `<corpus_id>#<n>`, n đánh từ 1 theo thứ tự tài liệu rồi section.
- `KnowledgeResult(strategy="outline", query_id="outline:<corpus_id>", outline=[{section_ref, document, path, chars}],
  source_ref=<SourceRef cấp corpus>, index_generation=source_version)`; không có `evidence`/`excerpt`/`retrieved_at` nên
  cùng phiên bản tài liệu → thẻ giống từng byte giữa các run (prompt cache, Spec 046). Thời điểm nạp nằm ở span
  `load_context` của trace.
- Vượt cap (min `max_tokens` corpus, mức tối đa platform) hoặc không đọc được nguồn → thẻ `status=error` với `outline: []`,
  không tự cắt. Corpus rỗng → `no_evidence`, `outline: []`.
- `KnowledgeResult.outline`/`source_ref` chỉ có ở thẻ (serializer bỏ khi `None`), nên JSON của kết quả `full_context`/
  `indexed` không đổi. `preloaded_knowledge(item)` (`harness/runtime/types.py`) = `full_context` hoặc thẻ `outline`.

### Đọc section (`KnowledgeRouter.retrieve_evidence` với `KnowledgeQuery.section_refs`)

- `section_refs` rỗng = hành vi cũ (field không ghi khi rỗng: khóa hành động/approval digest cũ không đổi). Có
  `section_refs` thì `query` được rỗng; `corpus_refs`/`filter_refs` bị bỏ qua; `approval_targets` trả rỗng.
- Thứ tự kiểm: trần `CAI_OUTLINE_MAX_SECTIONS_PER_CALL` (mặc định 6, 1..20, `runtime_config.retrieval_settings`) → ref
  phải là `<corpus outline bind cho agent>#<số>` (sai → `error` nêu ref, không đoán) → `corpus_permitted` (sai →
  `denied`, run chờ quyền như `indexed`, không lộ nội dung/tên section) → đọc tài liệu (cùng cap) và đối chiếu thẻ.
- Graph truyền thẻ đã nạp trong state (`outlines=`) khi query có `section_refs`. Cùng phiên bản → ref theo vị trí; tài
  liệu đổi so với thẻ → tìm lại theo (tiêu đề tài liệu, locator) của mục trong thẻ, kèm limitation "đã đổi so với mục lục
  đầu run"; không còn → `error`. Không dựng lại thẻ giữa run.
- Evidence cùng định dạng `full_context` (`evidence_id`, `passage_locator`, `excerpt` = tiêu đề + đường dẫn heading + thân
  section, `source_ref` cấp corpus): cite và qua luật evidence như kết quả `knowledge_search` khác. Kết quả có
  `strategy="outline"`, không có `outline`.
- `TemplateSources.knowledge_port` truyền `outline_corpora`, `documents_for`, `platform_max_tokens`; `context_refs` gồm
  corpus `outline` (lineage khi agent đề xuất cite section tự đọc).
- Hỏi bằng `query` (không `section_refs`) trên corpus `outline` → `no_evidence` + limitation hướng dẫn dùng `section_refs`
  (như `full_context`).

### Input model

- Thẻ nằm trong message ổn định (`transcript.stable_body`, `knowledge_results`) cạnh corpus `full_context`; kết quả đọc
  section là kết quả tool thường (`function_call_output`/`retrieved_knowledge`), append-only, lược theo đợt (Spec 041).
  Decision protocol: `_payload_body` tách tương tự.
- `context_window`: thẻ không bị lược; `condense_child` bỏ thẻ của run con (section con đã đọc đi theo kết quả tool).
- Chỉ dẫn: native (`native_rules`) và decision (`_instructions`) thêm câu "knowledge_results có strategy=outline là MỤC LỤC
  … gọi knowledge_read với section_refs … không suy ra nội dung từ tên section" khi context có thẻ outline
  (`has_outline`, ổn định trong run). Spec 063: function riêng `knowledge_read(section_refs)` (strict; trước đây là tham số
  `section_refs` của `knowledge_search`, rỗng =
  tìm theo query); mô tả function đổi một lần cho mọi agent.
- Hoạt động run: args rút gọn hiện `section_refs`.

### Template GSM

`gsm-quy-dinh-chung` là `outline` (giữ `max_tokens: 12000`, `readers`); instructions A01–A04 thay "đã nạp sẵn vào context"
bằng "mục lục … có sẵn; đọc section liên quan trước khi nêu định nghĩa, ngưỡng hoặc quy tắc". `gsm-canh-bao` vẫn
`full_context`. Seed lại Template GSM để áp dụng.

### Test

`tests/unit/test_outline_corpus.py` (validate, thẻ giống từng byte, quyền, cap, đọc section ok/ref sai/denied/trần/đổi
phiên bản, query trên corpus outline, graph, transcript/payload, run con, schema native, chỉ dẫn hai protocol, lineage),
`test_native_protocol.py` (bảng ánh xạ có `section_refs`), `test_green_sm_template.py`; integration
`tests/integration/test_outline_corpus_flow.py` (seed org riêng có corpus `outline` qua migration 0039, run thật đọc
section và cite; requester không thuộc `readers` không có thẻ và đọc section thì run chờ quyền).

### Giới hạn

- Chưa đo bằng model thật (Spec 053 tiêu chí 7–8: số token S1/S4/S10 và bộ câu hỏi quy định so với baseline
  `full_context`); không đạt thì đổi `gsm-quy-dinh-chung` về `full_context`.
- Không tìm kiếm trong corpus `outline`, không tóm tắt section; một thẻ cho mọi agent bind corpus (câu hỏi mở 1, 2 của spec).
- Corpus `outline` chưa hỗ trợ `requires_approval`.

## 44. Lỗi tạm thời của provider model: retry, chờ rồi chạy tiếp cùng run, giới hạn TPM dùng chung (Spec 051)

Lỗi tạm thời của provider không còn làm run `failed` với `model_call_failed`: port thử lại trong lượt, hết retry thì run
**chờ provider** rồi worker chạy tiếp **cùng run** từ checkpoint (không gọi lại tool đã xong, không giao lại); hết lịch chờ
thì kết thúc mềm nếu đã có gì. Q5 (Spec 044 §3 mục 8) không đổi: lỗi xác định vẫn fail ngay.

### Phân loại và retry trong lượt (`harness/runtime/provider_errors.py`)

- `classify`: chỉ exception của SDK OpenAI. Tạm thời = 429 (trừ `insufficient_quota`/`billing_hard_limit_reached`),
  500/502/503/504/529, `APIConnectionError`/`APITimeoutError`, lỗi giữa stream có mã tạm thời (`server_error`,
  `rate_limit_exceeded`, `overloaded`…). Còn lại (400/401/403/404/422, không phân loại được) là xác định.
  `FailureOutcome.message` = tên lỗi + HTTP status + mã lỗi provider (không có nội dung request/response).
- Client của model port và sandbox: `model_client` (`max_retries=0`, event hook httpx ghi header `x-ratelimit-*` của mọi
  response vào lượt). Embedding/rerank giữ client thường.
- `run_attempts` (port gọi cho `responses.*` và `sandbox.open`): chờ `retry-after-ms`/`retry-after` (không có thì backoff
  mũ 1, 2, 4… giây, trần 20) + jitter [0, 1) giây; tối đa `CAI_MODEL_TRANSIENT_MAX_ATTEMPTS` lần gọi (3) và
  `CAI_MODEL_TRANSIENT_MAX_WAIT_SECONDS` tổng chờ của lượt (60, gồm chờ bucket TPM). Retry-After lớn hơn phần chờ còn lại →
  không chờ, đi thẳng ngoài lượt. Giữa hai lần thử: fence mất (`PassFence.lost`) → `LeaseLost` (lần thử kế tiếp không
  gửi); cờ tạm dừng → outcome `pause_requested`. Lần thử lỗi giữa stream gọi `PgAnswerSink.restart()` (bỏ phần đã phát,
  phát lại trên `stream_id` mới). Hết retry → outcome `failure/provider_backoff` (tín hiệu nội bộ, không phải lỗi run).
- Usage chỉ ghi cho response thành công; lượt retry thành công là **một** lượt model.

### Chờ provider ngoài lượt (graph, orchestrator, worker)

- Node có lượt model (`act`, `synthesize`, `revise`, `repair`, và lượt đánh giá/tổng hợp tranh luận) bọc `model_node`
  (`graphs.py`): `provider_backoff` → hoàn lượt cây vừa ghi (`TreeBudgetPort.release`, nên lượt chạy lại không tính hai
  lần) rồi `interrupt` `wait_reason = provider_backoff`, `wait_id = <run>:provider_backoff:<n>`, `retry_after_seconds` =
  max(Retry-After cuối, phần tử thứ n của `CAI_MODEL_BACKOFF_SCHEDULE_SECONDS`) + jitter [0, 5) giây. `GRAPH_VERSION`
  giữ nguyên (không thêm node).
- Mỗi interrupt của node có lượt model mang `node_seq` (vị trí trong lần chạy node). Resume truyền
  `configurable.node_replay` (số interrupt đã có giá trị), `node_pending` (payload đang chờ) và `node_interrupt`
  (`Interrupt.id` của task đã dừng = xxh3-128 của checkpoint namespace): chỉ đúng task đó phát lại các interrupt theo thứ
  tự và áp từng giá trị theo nội dung (`pause_resume` → lần dừng + chỉ dẫn; `provider_resume` → đếm số lần đã chờ), nên
  tạm dừng và chờ provider không nhận nhầm giá trị của nhau. Checkpoint cũ (payload không có `node_seq`) đi đường Spec 045
  (`configurable.pause_resume`).
- `Coordinator._park_for_provider`: run `waiting_human/provider_backoff`, `runs.resume_after` (migration 0040),
  `output.provider_backoff.pause_revision` (lần dừng dùng khi requester tạm dừng lúc run đang chờ). Không message, không
  thông báo. Run cha giữ `waiting_children`; cây ổn định → lease nhả, request giữ slot.
- `Worker.resume_backoff_runs` (vòng worker, sau `resume paused`): run tới `resume_after`, request gốc `active` không cờ tạm
  dừng → `_in_pass` (lease + fencing token mới), kiểm lại `agent.execute`, `Coordinator.resume_backoff` (CAS
  `waiting_human/provider_backoff → running`, `Command(resume={"provider_resume": n})` cùng thread). Thời gian chờ ngoài
  lượt không tính vào thời gian cây; ghi vào `run_usage.provider_wait_ms`.
- Hết lịch (đã chờ đủ số phần tử lịch, lượt vẫn lỗi): run đã thu được gì (kết quả tool/evidence của chính run, không tính
  corpus nạp sẵn, hoặc kết quả con) → lượt `finalize` không tool/sandbox (dùng lại lượt cây của lời gọi lỗi, vẫn qua bucket)
  → `succeeded` + `partial.reason = provider_unavailable` (`finished_by = model`, hoặc `platform` khi lượt cuối cũng lỗi),
  limitation "Dịch vụ model tạm thời không phản hồi — đây là kết quả một phần."; chưa có gì → `failed` với
  `failure.code = provider_unavailable` + message platform (run gốc: tin nhắn `msg:<run>:failure` trong hội thoại; run con:
  kết quả `failed` về run cha).
- Tạm dừng khi có run chờ provider: `request_pause` cho phép (cây chỉ chờ provider = `waiting_provider`, không phải chờ
  người) và chuyển ngay run đó sang `paused` (`request_waits.pause_backoff_runs`, CAS theo wait hiện tại); run chuyển sang
  chờ provider sau khi cờ đã đặt được worker chuyển ở `pause_flagged_backoff_runs`. Tiếp tục → `Coordinator.resume_paused`
  thấy interrupt đang chờ là lần chờ provider, gửi giá trị mang cả `provider_resume` và chỉ dẫn. Hủy (`cancel-waiting`) khi
  cây chờ provider hủy cả cây như Spec 030 B1.
- Chờ provider không phải chờ người: hàng chờ (Spec 029) hiện request phía trước là `running`; task của run gốc giữ
  `in_progress`; trao đổi giữa agent và sơ đồ agent tính là đang làm.

### Bộ giới hạn TPM dùng chung (`harness/runtime/rate_limit.py`, `persistence/model_rate_limits.py`)

- Bảng `model_rate_buckets` (khóa `(key_id, model)`, `key_id = "OPENAI_API_KEY"` — ID cấu hình, không lưu khóa/hash) và
  `model_rate_waiters` (nhu cầu người chờ: token, ưu tiên, `seq` đến trước, hết hạn sau 120 giây). Chưa chia phần theo org.
- Mỗi lần thử: đặt chỗ `token vào ước lượng + max_output_tokens` bằng một `UPDATE … WHERE mức hiện tại − nhu cầu người
  chờ đứng trước ≥ chi phí … RETURNING` dưới khóa dòng bucket. Không đủ → ghi nhu cầu, chờ (tính vào thời gian chờ của
  lượt, kiểm fence/cờ dừng), quá hạn → đi ngoài lượt như 429. Sau response trả/thu phần chênh theo usage thật (token cache
  tính đủ); lời gọi lỗi giữ phần đã đặt.
- Token vào ước lượng (R-05, 04/10): lời gọi đầu của transcript (hoặc sau khi dựng lại/bỏ tham chiếu) theo ký tự
  `ceil(ký tự instructions + input + tools / 2,6)` (ảnh cố định 1 500 token). Lời gọi sau: `input_tokens` thật của lời
  gọi trước (khóa `usage` của transcript, port ghi sau mỗi response) + `output_tokens` lần trước nếu output đó được nối lại
  bằng `item_reference` + phần ký tự tăng thêm, không thấp hơn ước lượng ký tự (`rate_limit.input_estimate`). Trước đó
  output tham chiếu chỉ tính vài chục ký tự mà provider tính đủ → nhiều run con song song đặt chỗ thiếu, provider trả 429
  dù bucket còn chỗ.
- Lời gọi phụ dùng Responses API cùng khóa đặt chỗ cùng bucket (`rate_limit.limited_call`) và dùng client có hook header:
  rerank của `knowledge_search` (chờ tối đa `CAI_RERANK_TIMEOUT_SECONDS`, quá thì thứ tự RRF), bộ duyệt tự động (quá
  thời gian chờ → không có kết luận, effect về người duyệt), bộ tóm tắt hội thoại (retry Spec 051). Embedding không qua
  bucket: OpenAI giới hạn TPM theo từng model, model embedding có hạn mức riêng.
- Log debug `cai.rate_limit`: mỗi lần cấp chỗ (mức trước/sau, nhu cầu người chờ phía trước), lời gọi dùng thật vượt phần
  đặt ("ước lượng thiếu"), header provider báo còn ít hơn sổ ("sổ cho qua quá").
- Run gốc (ưu tiên 0) được cấp trước run con (1) đang chờ; giữa các run con: đến trước. Bucket đầy lại tuyến tính
  capacity/phút; header `x-ratelimit-limit-tokens` đặt trần, `x-ratelimit-remaining-tokens` hạ mức (không bao giờ coi còn
  nhiều hơn provider báo). Trần ban đầu từ `CAI_MODEL_TPM_LIMITS` (tùy chọn), thiếu thì học từ header; chưa biết trần thì
  không giới hạn.

### Quan sát, API, web

- LangSmith: span `model.attempt`/`sandbox.attempt` cho mỗi lần thử lỗi (status, mã lỗi, Retry-After, thời gian chờ),
  `model.rate_wait` cho chờ bucket, `provider.wait` khi run chờ ngoài lượt, lượt kế tiếp là segment
  `resume:provider_backoff`. DB chỉ thêm con số `run_usage.model_retries`, `run_usage.provider_wait_ms`.
- API: `WaitReason.provider_backoff`, `RunView.resume_after` (chỉ khi đang chờ provider), `RunPartialView.reason` thêm
  `provider_unavailable`. Không route mới, không action quyền mới.
- Web (`components/workspace/ProviderStatus.tsx`): run chờ provider hiện đúng chuỗi "API status: down" (cả `vi` và `en`,
  không dịch) ở dòng trạng thái của khối hoạt động và dòng tóm tắt timeline; giờ thử lại từ `resume_after` là phần tử
  `<time>` riêng. Không vào "Cần xử lý", không nút Tiếp tục; vẫn tạm dừng/hủy được; polling tiếp tục khi có run chờ
  provider. Retry trong lượt không có event riêng (Project Lead chốt). Nhãn kết quả một phần "Dừng sớm do dịch vụ model
  không phản hồi — kết quả một phần".

### Env (ADR 007, validate ở API và worker)

`CAI_MODEL_TRANSIENT_MAX_ATTEMPTS` (3, 1–10), `CAI_MODEL_TRANSIENT_MAX_WAIT_SECONDS` (60, ≤ `CAI_RUN_TREE_MAX_SECONDS`),
`CAI_MODEL_BACKOFF_SCHEDULE_SECONDS` (`30,30,30`, 1–10 phần tử, mỗi phần tử 0 < x ≤ 3600), `CAI_MODEL_TPM_LIMITS` (tùy chọn,
`model=tokens[,…]`). Sai → không khởi động, không echo giá trị.

### Migration

`0040_transient_model_errors.py` (`down_revision = 0039`).

### Test

Unit `test_transient_model_errors.py` (phân loại, Retry-After/header, `max_retries=0`, retry + jitter + usage một lần,
không gọi lần thứ 4, Retry-After 90 giây, lỗi xác định, mất lease/cờ dừng giữa hai lần thử, stream bỏ phần cũ, bucket: trần,
chờ, ưu tiên run gốc, header, settle; graph: chờ provider rồi chạy tiếp cùng run, hoàn lượt cây, hết lịch → một phần/
`failed`, tạm dừng khi đang chờ, segment trace; env), `test_rate_limit_estimate.py` (R-05: ước lượng từ usage lượt trước,
mô phỏng 12 người gọi song song không để provider vượt trần còn ước lượng ký tự thì vượt, rerank/bộ duyệt/bộ tóm tắt qua
bucket, log debug), `test_answer_stream.py` (`restart`), `test_api_schemas.py`.
Integration `test_transient_model_errors_flow.py` (PostgreSQL + HTTP + runner: cùng `run_id`, tool không chạy lại, không
assignment mới, `run_usage.model_steps` không tính đôi, tối đa 3 lần chờ, run gốc chưa có gì → message platform, kiểu S8
model/platform, tạm dừng/hủy khi chờ, bucket qua nhiều thread và hai engine). Web `RunTimeline.test.tsx`,
`ConversationView.test.tsx`.

### Giới hạn

- Node có lượt model gọi model nhiều lần (lượt sửa output, lặp hành động bị từ chối) mà lần sau mới chờ provider: khi chạy
  lại, lượt trước đó trong cùng node được gọi lại (chỉ lượt lỗi được hoàn lượt cây).
- Lượt `finalize` khi hết ngân sách (Spec 036) mà provider lỗi → platform tự tổng hợp ngay, không chờ provider.
- Bucket không dùng `x-ratelimit-reset-tokens`; đầy lại tuyến tính theo trần. Chưa có hạn mức RPM.
- `_resumed_task` dựa vào cách LangGraph tính `Interrupt.id` (xxh3-128 của checkpoint namespace, gói `xxhash` đi kèm
  LangGraph); đổi phiên bản LangGraph cần kiểm lại.
- Chưa kiểm với model thật (cần Project Lead đồng ý vì tốn hạn mức).

## 45. Handle nguồn ngắn trong view model (Spec 050)

[Spec 050](../specs/050-source-handles.md). Model chỉ thấy handle theo hội thoại (`S7`) và một dòng chú giải mỗi nguồn;
`SourceRef` đủ vẫn ở state, `runs.output`, `assignments.result`, `messages.source_refs` (chỉ đổi view, như Spec 041).

### Luồng

- **Gán** (`harness/runtime/source_handles.py` `SourceHandleModel`, đặt ngay quanh port trong `runner.py`, bên trong
  `AuthorizedContextModel`): mỗi lượt model gom mọi `SourceRef` của context theo thứ tự xuất hiện (`context_sources`) rồi gọi
  `PgSourceHandleStore.assign` (`persistence/source_handles.py`) — **một transaction**: đọc handle đã có; còn thiếu thì khóa
  dòng `conversations`, đọc lại, đánh số `max + 1`, `INSERT … ON CONFLICT DO NOTHING`. Khóa `(source_id, source_version)`;
  version mới → handle mới; không đánh số lại, không xóa. Một dãy cho run gốc, run con và request sau. Kết quả vào
  `ModelContext.source_handles` (`"<source_id>@<version>"` → `"S7"`). Store lỗi hoặc run không thuộc hội thoại → transcript
  của run tự đánh số tiếp (map giữ trong transcript nên số không đổi giữa lượt).
- **Bảng** `conversation_source_handles` (migration `0041`, `down_revision` `0040`): `(org_id, conversation_id, handle_no)`
  là khóa chính, unique `(org_id, conversation_id, source_id, source_version)`, FK cùng org tới `conversations`; chỉ nối
  thêm, không route API.
- **View** (`SourceView.render`, dùng ở `transcript.stable_body`/`_results`/kết quả con/message của lượt và ở
  `openai_model._payload_body`/`context_breakdown`): `source_ref` → `source: "S7"`; danh sách `SourceRef` → `["S7", …]`;
  `source_id` của file đính kèm/citation tranh luận → `source`; chuỗi source_id trong `source_refs`/`citations` → handle; bỏ
  `evidence_id`, `retrieved_at`, `query_id`, `index_generation`, `args` của kết quả tool. Corpus `full_context` →
  `{corpus, sections: [{passage_locator, excerpt}]}` (byte giống nhau giữa các hội thoại); chú giải ở `sources`, sau khối
  corpus. Feedback lượt sửa: source_id → handle (`SourceView.text`), nên lượt sửa liệt kê handle cite được.
- **Chú giải**: `S12: export_x(time_to=…, view=…)` (nguồn `mcp`/`sandbox`: `tool_id` + `ToolCallResult.args` — graph ghi
  args của lời gọi connector, sandbox ghi `code`; khóa theo alphabet, giá trị ≤ 40 ký tự, giá trị lồng → `…`), nguồn khác
  `S7: <citation_ref> (<provider>)`, file đính kèm: tên file; nhãn ≤ 120 ký tự. Nguồn tool chỉ có trong history (không biết
  args) → `tool_id(…)`.
- **Transcript v2** (`TRANSCRIPT_VERSION` 1 → 2: transcript cũ dựng lại một lần): `STABLE_KEYS` bỏ `run_id`, thêm `sources`
  (khóa nối thêm). Mỗi nguồn một dòng chú giải trong transcript: nguồn phần ổn định ở `sources`, nguồn mới giữa run đi cùng
  item kết quả đầu tiên chứa nó (`sources` trong message/`function_call_output`; viết lại tại chỗ giữ nguyên dòng đó).
  `transcript["handles"]` (handle → [source_id, version]) là map hiệu lực; `legend` là handle đã có chú giải.
- **Kết quả con** (`context_window.condense_child`): nguồn chưa cite chỉ còn `ChildResult.uncited_sources` (view: danh
  sách handle), không stub; `context_access` vẫn kiểm `source.read` (cả đầu vào sandbox) trên các nguồn đó.
- **Citation** (`openai_model._resolve_refs`, `scripted_model`): handle trong `source_refs` → source_id theo map của
  transcript **trước** `normalize_claims`/luật evidence; handle lạ hoặc của nguồn ngoài `known_source_ids` (vd chỉ có trong
  history) → vi phạm, lượt sửa như cũ. source_id nguyên văn và bí danh AB-05 vẫn nhận.
- **Handle không vào văn bản** (`resolve_outcome`): cụm trong ngoặc chỉ gồm handle của map (`[S7]`, `(S7; S9)`) bị bỏ khỏi
  mọi field văn bản của output (summary, report, câu hỏi, objective, payload đề xuất kể cả `fields`), không thêm lượt model;
  token trần (`S7`) giữ nguyên. Cờ `handle_in_text` (số cụm đã bỏ + token trần) ghi log và span `source_handles.handle_in_text`
  (`tracer.record_step`). Instructions hai protocol thêm `CITATION_RULE` (handle chỉ trong `source_refs`).
- **Trần history** (`PlatformServices.history_for_request`): đếm text + handle + dòng chú giải lần đầu
  (`history_message_cost`, handle thật từ bảng, nguồn chưa có handle ước theo số kế tiếp); message không vừa → ghi chú
  `history.over_budget`, tiếp tục (không `break`); mặc định 40 message / 40 000 ký tự.

### Test

`test_source_handles.py` (view, chú giải mỗi nguồn một lần, corpus giống byte, version mới → handle mới, nhãn tất định ≤ 120,
`uncited_sources`, transcript v1 dựng lại, map local ổn định, bỏ cụm handle/giữ token trần/cờ, args tool không bị sửa, lớp
gán một lần mỗi lượt + store lỗi, trần history, citation qua port scripted: handle → source_id, handle history/lạ → lượt
sửa liệt kê handle), `test_context_window.py`, `test_native_protocol.py`, `test_unified_graph.py`; integration
`test_source_handles_store.py` (gán theo lô, idempotent, hai run con song song không trùng số, history đếm handle/ghi chú),
`test_migrations.py`.

### Giới hạn

- Chưa đo lại S1/S10/S4 với model thật (AC 1, 2, 8 của spec cần trace LangSmith).
- Chữ stream tạm của câu trả lời (Spec 021) có thể hiện `[S7]` trong lúc stream; bản lưu (`messages.text`) đã bỏ.
- Nhãn nguồn tool chưa cite của run con và nguồn tool chỉ có trong history là `tool_id(…)` (args không có trong view đó).
- Nguồn có số nhỏ hơn xuất hiện mới ở phần ổn định giữa run (hiếm) làm transcript dựng lại một lần.

## 46. Export tự mô tả, tái dùng kết quả tool đọc trong một request, artifact của con (Spec 052)

[Spec 052](../specs/052-self-describing-exports-and-reuse.md).

### A. Connector `fleet-db` (mock, `tools/mcp_fleet_db/server.py`)

- CSV tự mô tả: `vehicle_status_asof` thêm cột `as_of` (mốc đã áp, sau khi kẹp theo `sim_now`) ở mọi dòng; view có cột thời
  gian thêm `time_from`, `time_to` (khung đã áp, rỗng nếu không lọc phía đó; `time_to` là `to` hoặc `to_exclusive` của
  `time_filter`) — kể cả khi chọn `columns`; view tĩnh không thêm. Cột trùng tên cột của view thì bỏ (`_stream_csv(extra=…)`).
- `data_version` trong `_meta` của kết quả describe/export **chỉ** khi đồng hồ `frozen`: `"<sim_now>|<dataset.digest>"`
  (`Clock.data_version`, `describe_data_version`); accelerated/real không khai. Describe ổn định theo (view, sim_now, digest).
- Tên file vẫn do platform đặt; connector không gợi ý tên.

### B. Platform (chung mọi connector)

- **Metadata đi theo file** (`persistence/sandbox.PgRunFiles.store_tool_result`, migration `0042`): `run_files.args` (args đã
  chuẩn hóa), `run_files.meta` (structuredContent ≤ `FILE_META_MAX_CHARS`); tên = `<tool>-<digest8 của (args, nội dung)>.<đuôi>`
  (cùng lời gọi + cùng dữ liệu → cùng tên); kèm dòng `origin = meta` `<tên>.meta.json` (`file`, `tool`, `args`, `meta`,
  `source_id`) vào sandbox cạnh file. Danh sách file trong chỉ dẫn bước (`harness/runtime/sandbox.file_lines`,
  `native_protocol.sandbox_file_list`, dùng cho cả hai protocol): tên, file_id, loại, số dòng, cột, `lời gọi: tool(args)`
  (nhãn như chú giải nguồn Spec 050), `meta` rút gọn (`short_meta`: giá trị scalar cấp 1 và cấp 2 dạng `a.b`, bỏ hash dài,
  tối đa 12 khóa); `.meta.json` không liệt kê riêng; chỉ dẫn chọn file theo args/meta, không theo thứ tự glob.
- **Tái dùng trong một request** (`integrations/mcp_gateway._invoke`, `persistence/tool_memos.PgToolMemos`, bảng
  `tool_call_memos`): điều kiện = mục danh mục khai `reuse_tools` (tên tool ở server; Template không có trường này),
  binding tier R/RX không ghi, manifest đã pin khai `readOnlyHint` + `idempotentHint`. Binding/args, quyền
  (`tool.execute` + `source.read`), phạm vi Spec 039, subject, origin/egress chạy trước; khóa = digest (tool, digest
  inputSchema đã pin, origin, digest args, phạm vi hiệu lực, subject, loại kết quả) trong cây run (`root_run_id`) của org.
  Chỉ lưu khi kết quả gốc `ok`, không `truncated`, connector khai `data_version` (dòng đầu thắng). Hit: trả `ToolCallResult`
  gốc (cùng `call_id`/`source_id`/`content_hash`) + `reused_from_call` + ghi chú `REUSED_NOTE`; `result: file` →
  `PgRunFiles.reuse_file` thêm dòng `reused` (+ `.meta.json`) trỏ `reused_from` tới file gốc cho run mới thấy (nội dung đọc từ
  file gốc; `visible_files` bỏ dòng trỏ tới file đã thấy). Audit `tool_call` `ok_reused` với `call_id` gốc; span tool có
  `metadata.reused`. Run dùng memo không đánh dấu manifest đã kiểm drift. Dọn: `purge_finished_memos` (worker leader, mỗi 60
  giây) xóa memo của cây run đã kết thúc. Không single-flight; đổi đồng hồ frozen giữa request giữ memo cũ tới hết request.
- **Trần file**: `_COUNTED` chỉ đếm `tool_call`, `sandbox`; `meta`, `reused`, `attachment` không tính. R-03 (review 03/10, S11:
  vòng xác nhận hết trần 20 file của cả cây): trần `CAI_SANDBOX_MAX_FILES_PER_RUN` (mặc định 20) áp cho **từng run**, cả cây
  run chặn ở `MAX_FILES_PER_TREE` = 100 (`harness/runtime/sandbox/config.py`, trần cứng không đổi bằng env, bằng trần cứng cũ
  của env): mặc định một request tăng từ 20 lên tối đa 100 file (≤ 100 × `CAI_SANDBOX_MAX_FILE_BYTES`, như khi env đặt 100
  trước đây). Đếm + chèn trong một transaction khóa dòng run gốc như trước.
  Hết trần → `not_allowed`, thông điệp nêu trần nào và `REUSE_HINT` (dùng file trong sandbox, artifacts, file qua
  `input_refs`, lọc/tính trên đó). `produced_budget` = min(chỗ còn của run, của cây).
- **Vì sao vòng xác nhận vẫn export mới (S11, đo trên `run_files` của cây S11)**: memo chỉ khớp args **trùng hệt**; ở vòng sau
  agent đổi `limit` (200000 → 1000), bỏ/đổi `columns`, đổi `filters` (4 điểm → `{}`), nên mỗi vòng là file mới (A02: 2 file
  `vehicle_status_asof` cùng mốc, cùng 132 dòng, chỉ khác `limit`/`columns`). Run con mới không thấy file của run anh em vòng
  trước (chỉ thấy cây của mình), nên chỉ memo mới nối được; A03 vòng xác nhận không tạo được file nào (cây đã đủ 20).
- **File phủ lời gọi** (R-03, `integrations/mcp_gateway.covers`, `_covering`; `PgToolMemos.candidates`): mục danh mục khai
  `reuse_cover_args` (tên arg → `columns` | `filters` | `limit`; local `fleet-db`: `columns`, `filters`, `limit`). Lời gọi
  `result: file` không trùng hệt → xét memo `result: file` cùng tool trong cây run: ứng viên phải có cùng khóa memo khi thay
  args của nó (cùng tool, manifest, origin, phạm vi, subject), mọi arg khác loại bằng nhau (thiếu = `default` của inputSchema
  → cùng view, khung, mốc), cột cần có trong file, mỗi lọc của file gốc có ở lời gọi mới với tập giá trị con, cột của lọc
  hẹp hơn có trong file, `meta.truncated` của file gốc là `false`. Hit: như tái dùng thường (dòng `reused`, audit
  `ok_reused` với `call_id` gốc, cùng `source_id`) kèm `COVERING_NOTE` (lọc lại trong sandbox theo args cần). Rộng hơn, khác
  khung/view, file gốc bị cắt hoặc không khai `truncated` → gọi server như thường. Ngữ nghĩa arg do deployment khai, core
  không biết view/khung của connector.
- **Cha truyền file cho con** (R-03, `PgSandboxStore.attach_passed_files`, gọi trong `visible_files`): `input_refs` của
  assignment nhận `rf_<id>` (hoặc `file:rf_<id>`; `run_file_refs`) = `file_id` trong `artifacts`/danh sách file của cha.
  Chỉ file cha đang thấy (của cha, của run con/cháu đã xong, kể cả dòng tái dùng → trỏ về file gốc), cùng cây run và org;
  thành dòng `reused` (+ `.meta.json`) của run con, không tính trần, một lần. Quyền đọc vẫn kiểm mỗi lượt (`source.read` trên
  nguồn tạo ra file, `SandboxRuntime.allowed_files`); ref khác bị bỏ qua. Không thêm quyền: cha đã thấy file đó.
- **Chỉ dẫn** (`native_protocol`, decision protocol cùng câu): khối `delegates` — giao lại/vòng xác nhận cần dữ liệu đã
  export thì truyền `file_id` (rf_…) của artifact trong `input_refs` và ghi trong objective là dùng file đó; danh sách file
  sandbox (`sandbox_file_list`, cả hai protocol) — file đã có (kể cả qua `input_refs`) là dữ liệu đã export trong yêu cầu,
  dùng lại, chỉ export khi thiếu, mỗi file mới tính vào trần của run; mô tả `input_refs` của function `delegate` nêu `rf_…`.
- **Kết quả con** (`ChildResult.artifacts: list[ArtifactRef]`, `persistence/sandbox.run_artifacts`, nối qua
  `Coordinator(artifacts=…)` ở `_deliver_to_parent`): file của cây con đã xong (`tool_call`, `sandbox`, `reused`): file_id
  (gốc), tên, tool_id, args, meta rút gọn, số dòng, source_id — platform dựng, model không viết. View của cha: artifact thay
  stub kết quả tool chưa cite (Spec 050 §7: nguồn chưa cite là handle trong `uncited_sources`); `source_id` của artifact
  hiện thành handle; nhãn chú giải của nguồn đó lấy tool/args từ artifact.
- **Report cô đọng** (`source_handles.REPORT_GUIDE`, luật chung hai protocol): "thường khoảng 1.000–2.000 token"; không cắt.
  Chỉ dẫn `delegates` nói dùng `artifacts` để kiểm số trên file trong sandbox, chỉ giao lại khi thiếu/không đủ artifact.
- Danh mục local (`configs/environments/local/mcp-directory.yaml`): mục `fleet-db` khai `reuse_tools` cho mọi
  describe/export.

### C. Template `green_sm_fleet`

- Skill `computing-vehicle-metrics`, `computing-charging-metrics`, `computing-demand-metrics`: chọn file theo lời gọi/`.meta.json`/cột mốc, pandas mẫu
  đọc `.meta.json`, in mốc/khung của từng file và `assert` khớp mốc được giao trước khi tính.
- A01 (`agents/gsm-quan-ly-doi-xe.yaml`): nghi số của con thì kiểm trên artifact trong sandbox; chỉ giao lại khi thiếu/không
  đủ artifact và nói rõ thiếu gì.

### Test

`test_tool_memo.py` (memo hit ở run anh em không gọi server, cùng source_id/call_id, file tái dùng, audit `ok_reused`; khác
args/request, không `data_version`, kết quả lỗi → gọi thật; công tắc danh mục và annotation; agent bị từ chối không nhận
memo; Template không khai được; danh sách file có lời gọi/meta; artifact thay stub và cite được bằng handle; hướng dẫn report),
`test_fleet_db_server.py` (data_version chỉ ở frozen, cột mốc/khung), integration `test_fleet_db.py` (cột `as_of` hai mốc,
khung, `_meta.data_version`, describe ổn định, accelerated không khai), `test_tool_memo_store.py` (args/meta/tên digest,
`.meta.json`, trần không đếm sidecar/tái dùng, file tái dùng thấy ở run anh em, đọc từ file gốc, không qua request khác,
artifact; memo theo request/org, dòng đầu thắng, dọn khi cây kết thúc), `test_code_sandbox_flow.py`, `test_green_sm_flow.py`,
`test_migrations.py` (0041, 0042 lên/xuống). R-03: `test_tool_memo.py` (`covers`: hẹp hơn/rộng hơn/khác mốc/cột thiếu/file
cắt; gate tái dùng file phủ ở vòng xác nhận, không khai `reuse_cover_args` hoặc file gốc cắt → gọi thật; validate danh mục;
chỉ dẫn), `test_tool_memo_store.py` (trần theo run + cây, thông điệp, file qua `input_refs`, ứng viên memo),
`test_export_reuse_flow.py` (worker + fleet-db thật, model giả: A01 giao vòng xác nhận kèm artifact, A02 thấy file ngay
lượt đầu, export hẹp hơn → `ok_reused`, server một lần, một file đếm).

### Giới hạn

- Chưa chạy lại S1 với model thật (AC 11) — cần trace LangSmith.
- R-03 chưa đo lại với model thật (S11): chưa biết model có truyền `input_refs` và dùng file thay vì export lại không.
- File phủ chỉ xét khung/mốc **bằng nhau** (không xét khung con) và chỉ cho `result: file`; export rộng hơn file đã có vẫn là
  file mới.
- `data_version` chỉ được xét khi lưu memo (không biết phiên bản hiện hành trước khi gọi): đổi đồng hồ giữa request giữ
  memo cũ tới hết request (Project Lead chấp nhận 03/10/2026).

## 47. Điều người dùng thấy: tiến độ trực tiếp, câu trả lời đầy đủ, phiếu duyệt nói rõ việc (Spec 054 slice 1)

[Spec 054](../specs/054-approval-modes-and-live-progress.md) §9 mục 1 (§3, §3b, §3c, §4, §5, §6). Không đổi governance; chế độ
duyệt, kế hoạch tự áp dụng, bộ duyệt tự động là slice 2–3 (chưa cài).

### Hiện trạng trước khi sửa (§3c)

Thẻ kế hoạch và khối "đã làm việc với N agent" bị ghim ở đầu request vì `ConversationView` vẽ theo request: khi gặp tin giao
việc của người dùng, nó vẽ ngay sau tin đó `renderActivity(run)` gồm mọi thẻ kế hoạch của cây run + `ActivityBlock`, bất kể
kế hoạch/giao việc xảy ra lúc nào. Mọi thứ xảy ra sau (kế hoạch, giao việc) vì thế nằm trên các tin cũ hơn.

### Câu trả lời và report (§4)

- `PgRunStore._publish_message` (`persistence/harness_stores.py`): tin kết quả = `summary` (render markdown); observation, giả
  thuyết, giới hạn ghi vào cột mới `messages.report` (migration `0043`, `domain/message_report.message_report`: câu, loại
  claim, `source_refs` của observation, cơ sở/phần cần xác minh của giả thuyết, giới hạn; bỏ câu trùng), không nối vào chữ.
  Effect `not_applied` (thiếu evidence) có chữ `effect.not_applied`, lý do ở report.
- Chờ duyệt effect: tin = `payload.summary` của đề xuất (câu trả lời của agent) + `question` nếu có; report = report của run +
  observation/giả thuyết/giới hạn của payload. Duyệt một bước/kế hoạch: tin = câu mô tả bước/kế hoạch. Bỏ câu cứng "Đang chờ
  bạn xem xét…" (trạng thái chờ do web hiện).
- `Message.report` (`MessageReportView`), `AgentThreadItem.report`; tin bị ẩn vì mất quyền nguồn (`redact_unreadable_sources`)
  cũng bỏ report. Web: `MessageDetails` — nút thu gọn "Chi tiết & nguồn · N nguồn" dưới tin, mở ra là quan sát, giả thuyết
  (cơ sở, cần xác minh), giới hạn và danh sách nguồn (thay chip "N nguồn" riêng của Spec 040).
- Kênh chỉ có chữ và model: `text_with_report` nối lại report thành dòng như trước — Telegram (`gateways/telegram/outbound.py`)
  gửi chữ đó; `history_for_request` đưa chữ đó vào model (trần ký tự tính trên chữ đã nối). Lý do: tách report chỉ là cách
  hiển thị; model của lượt sau vẫn cần số liệu/giới hạn đã nêu.
- Chỉ dẫn chung của platform (`native_protocol.ANSWER_SHAPE_RULE`, không theo use case): summary là câu trả lời người dùng đọc
  — câu đầu nêu kết luận, văn ngắn không mất số liệu, danh sách/bảng cho mục liệt kê được, chỉ caveat ảnh hưởng quyết định,
  nói rõ điều chưa kiểm được; observation/giả thuyết/giới hạn ghi trong report, không chép lại vào summary.
- Review UX 04/10 (#1): `source_handles.PLAIN_LANGUAGE_RULE` (cả hai protocol) — chữ người dùng đọc (summary, câu hỏi, câu
  tiến độ) dùng tên dễ hiểu thay mã trạng thái thô, tên field/cột, cờ chất lượng; thời điểm dạng "06:10 ngày 29/09/2026"
  thay ISO; ghi chú chất lượng/mốc dữ liệu chỉ khi đổi kết luận. report và trao đổi giữa agent vẫn giữ field/mã chính xác.
  Nhãn của mã thuộc Template/nguồn (GSM: `AGENTS.md` mục "Chữ cho người đọc", nhãn trong từ điển dữ liệu fleet-db).
- Tiêu đề hội thoại (Spec 020, review UX 04/10 #17, `api.mappers.conversation_title`): bỏ từ chỉ thời gian/xã giao ở đầu
  tin ("Sáng nay", "29/09", "Cho tôi biết", `@…`), dẫn bằng đối tượng + chủ đề khi tìm được đối tượng (cụm tên riêng viết
  hoa hoặc mã chữ + số): "Ba Đình · tỷ lệ sẵn sàng giảm"; tối đa 40 ký tự, cắt theo từ. Heuristic, không gọi model.

### Câu tiến độ (§3b, §3c)

- Message loại `progress`, ID `msg:<run_id>:progress:<step_no>` (loại suy ra từ ID như Spec 037, `persistence/message_kinds`),
  ghi bởi `PgRunActivity.progress_noted` cùng transaction với `message.created`, chỉ cho run gốc của request, idempotent theo
  (run, bước). Không nguồn, không report.
- Nguồn chữ: protocol native — chữ model trả cùng function call (output item `message`, `progress.response_text`) được port
  OpenAI/scripted đẩy qua `progress.publish_model_text` (contextvar, đặt lại đầu mỗi lượt model). Graph (`step` trong
  `build_agent_graph`): lượt của run gốc có outcome gọi tool/giao việc (`step_outcome` ∈ tool_call, delegate) → đúng một câu:
  chữ model (một dòng, bỏ cụm handle nguồn, ≤ 160 ký tự) hoặc, khi model không viết chữ, câu platform dựng
  (`progress.fallback_note`): "{con} xong: {câu đầu kết quả}." cho kết quả con chưa được nhắc (`progress_seen` trong state),
  rồi "Đang giao {tên}: {objective}" / "Đang giao song song cho …" / "Đang {nhãn tool}". Tên lấy từ registry (`agent_names`
  do runner truyền). Lượt trả kết quả, hỏi, đề xuất effect/kế hoạch không có câu tiến độ; run con không có.
- Không vào history (`history_for_request` lọc `msg:%:progress:%`), không vào context/evidence, không gửi Telegram (đã có bản
  nháp "đang gõ"); không vào trao đổi giữa agent.
- Quy tắc chung trong chỉ dẫn native (`native_protocol.PROGRESS_RULE`): lượt có lời gọi tool/giao việc kèm một câu ngắn cho
  người dùng.

### Checklist và dòng thu gọn (§3)

- Event `tool.call_started/finished` và `RunActivityItemView` thêm `activity_label` (nullable, ≤ 80 ký tự, chỉ hiển thị); nay
  platform dựng (`progress.tool_activity_label`): "gọi {tool} {args chính}", "đọc số liệu …", "tra cứu tài liệu …", "đọc file …".
  Dòng ghi trước spec có `activity_label = null` (web rơi về tên tool). Không thêm event `run.plan_updated` (chỉ cần khi kế hoạch
  tự áp dụng, slice 2).
- Web `ActivityBlock`: khi cây đang chạy (không chờ người/provider), đọc `GET /runs/{id}/activity` (SSE `Last-Event-ID` +
  polling dự phòng như cũ; cây không chạy thì không đọc) và kế hoạch; dòng thu gọn = mục đang chạy sâu nhất
  (`liveStatus.liveStatusLine`: "Bước n/N · {tên}: {việc}", bước lấy theo `plan_step` của trao đổi chứa run đang chạy); chờ
  người/provider giữ dòng cũ. Mở ra: mỗi run con đang chạy một dòng "{tên}: {việc}", các bước kế hoạch kèm trạng thái
  (`PlanProgress`), các việc đã giao (việc đã xong có "→ câu đầu kết quả", gồm việc giao trước kế hoạch), bước của agent gốc.

### Dòng thời gian (§3c)

- Câu tiến độ của run gốc ngay trước tin giao việc hiện riêng trong hội thoại, trước đợt giao việc đó; không lặp trong
  `ActivityBlock.notes`. Các câu tiến độ khác vẫn gộp vào dòng lượt. Áp dụng theo thứ tự tin và cùng `parent_run_id`, không
  phụ thuộc Template hay tên agent; assignment cũ thiếu tin giao việc giữ cách hiển thị cũ.
- `conversationTimeline.buildConversationTimeline`: request theo thứ tự xuất hiện, tin của một request liền nhau (request sau
  nằm hoàn toàn dưới request trước); tin thuộc request theo `request_id` hoặc `run_id` trong cây run (câu trả lời, chỉ dẫn
  không mang `request_id`). Mỗi tin của requester sau tin giao việc (chỉ dẫn khi tiếp tục — Spec 045, câu trả lời) mở một
  đoạn; khối hoạt động của đoạn đứng ngay sau mục mới nhất của tiến trình (tin người dùng hoặc câu tiến độ), trước các tin
  agent đang đứng cuối đoạn (thẻ kế hoạch chờ duyệt, tin chờ duyệt, câu hỏi, câu trả lời). Đoạn đã kết thúc vẽ khối tĩnh (chỉ
  việc giao/bước trong khoảng thời gian của đoạn, `RunTimeline window`); đoạn không có trao đổi nào gộp vào khối sau. Trạng
  thái mở/thu đi theo khối đang chạy.
- Thẻ kế hoạch thay cho tin kế hoạch (bản mới nhất của mỗi run, tại chỗ của tin); bản cũ còn một dòng. Kế hoạch không có tin
  thì thẻ đứng trước khối hoạt động.

### Tên hiển thị, nhãn duyệt, phiếu duyệt (§5, §6)

- `plan_question` và tiêu đề proposal kế hoạch dùng tên agent từ registry (`build_agent_graph(agent_names=…)`); web áp
  `useHumanizeRefs` cho chữ của tin agent (kể cả câu tiến độ, chi tiết report); `useRefDisplay` rơi về tên trong `GET /agents`
  khi agent chưa có trong danh sách member.
- `Message.decision` (`MessageDecisionView`): quyết định của đúng phiếu mà tin chờ duyệt trỏ tới (proposal + revision trong ID
  tin, `PlatformServices._attach_decisions`). Web: thẻ chờ chỉ "Cần bạn duyệt"/có nút khi run đang chờ đúng lần chờ của tin
  (ID tin khớp `wait_id`/`wait_revision`) và chưa có quyết định; có quyết định thì "đã được {người} duyệt/từ chối". Trước đây
  nhãn theo trạng thái hiện tại của run nên tin kế hoạch đã duyệt lại hiện "Cần bạn duyệt" khi run chờ phiếu effect sau đó.
  SSE `approval.decided` đã tăng `revision` của workspace → web đọc lại history.
- `ApprovalView.task_effect` (`TaskEffectView`: effect_type, mô tả trong catalog, role nhận + tên role theo Template đã pin).
  `ApprovalDialog` có mục "Khi bấm Duyệt": tạo việc "{title}", giao cho {tên} · vai trò {role}, việc cần làm, field, loại effect;
  tool ghi giữ diff/đối số; bỏ hộp `payload.summary` (phân tích nằm ở câu trả lời trong chat).

### Migration

`0043_message_report`: `messages.report JSONB NULL` (không backfill: tin cũ giữ chữ đã ghép).

### Test

Unit `test_live_progress.py` (câu tiến độ qua graph: câu platform khi model không viết chữ, chữ model thắng, câu vòng sau nhắc
con đã xong một lần, run con/lượt kết quả không có câu; nhãn tool; report tách/nối; `plan_question` không có `agent_id`; loại
message). Integration `test_live_progress_messages.py` (PostgreSQL + runner, Template `_sample`: tin chờ duyệt = summary +
report, không câu "đang chờ", `task_effect`, quyết định trên đúng tin; câu tiến độ từ chữ model, không vào history của request
sau, history có report nối dòng), `test_migrations.py` (0043 lên/xuống). Web: `ConversationView.test.tsx` (thứ tự thời gian,
câu tiến độ, "Chi tiết & nguồn", nhãn duyệt đổi ngay, tách khối quanh chỉ dẫn, thẻ kế hoạch thay tin), `ActivityBlock.test.tsx`
(dòng thu gọn "Bước n/N · tên: việc", dòng mỗi agent con, khối đoạn đã kết thúc), `conversationTimeline.test.ts`,
`ApprovalDialog.test.tsx` (mô tả hành động). E2E `connections.spec.ts`, `mcp-tool.spec.ts` đổi sang mở "Chi tiết & nguồn".

### Giới hạn

- Model scripted/giả không chứng minh chất lượng câu tiến độ hay câu trả lời của model thật; S1 với model thật cần kiểm bằng
  tay (trace LangSmith).
- Câu "{con} xong" chỉ xuất hiện ở lượt kế tiếp của agent gốc có giao việc/tool (lượt tổng hợp trả kết quả thì không); con
  xong riêng lẻ trong lúc chờ các con khác chỉ thấy ở checklist.
- Câu tiến độ dùng tên agent theo registry; người nhận human task trong câu platform dựng vẫn là ID (web đổi thành tên).
- Khối của đoạn đã kết thúc lọc việc giao/bước theo giờ tạo; đồng hồ DB lệch giữa connection có thể xếp sai mục sát ranh giới.

## 48. Chế độ duyệt theo người dùng, công tắc org, reasoning effort theo agent (Spec 054 slice 2)

[Spec 054](../specs/054-approval-modes-and-live-progress.md) §1, §2, §8; [ADR 014](../decisions/014-approval-classifier-auto-mode.md).
Slice này **chưa có bộ duyệt tự động** (slice 3): ở `auto`, effect vẫn chờ requester như `plan_first`.

### Lưu trữ (migration 0044)

- `user_preferences(org_id, principal_id, approval_mode, version, created_at, updated_at)`, PK `(org_id, principal_id)`, FK
  tới `principals` như `agent_pins`. Không có dòng = `auto`, version 0.
- `turn_requests.approval_mode` (`auto` | `plan_first`, CHECK `ck_turn_requests_approval_mode`): dòng có trước migration được
  ghi `plan_first` (đã chạy theo luồng duyệt kế hoạch), mặc định cho dòng mới là `auto`.
- `org_model_settings.auto_mode_disabled` (mặc định false): công tắc tắt `auto` của org, lưu theo revision như các thiết lập
  khác của Spec 033.
- `run_plans.version`: tăng khi kế hoạch đổi; là `aggregate_version` của event `run.plan_updated`.

### Chế độ của request

- `persistence/queue.py` `enqueue`: trong cùng transaction tạo request, `user_preferences.effective_approval_mode` = `plan_first`
  nếu org tắt `auto`, ngược lại là chế độ của requester; ghi vào `turn_requests.approval_mode`. Routine
  (`task_services/routines.py`) luôn ghi `auto` (Q4).
- `harness/coordination/approval_mode.py`: `ApprovalMode`, `approval_mode_for_request(conn_or_engine, org_id, request_id)` và
  `approval_mode_for_run` (đọc qua request gốc của cây run, như `PgPauseGate`); request/run không tìm thấy → `plan_first`.
- `Coordinator(approval_modes=…)` (runner truyền `PgApprovalModes`) đặt `approval_mode` vào state đầu vào của run gốc và run
  con; ở `auto` run gốc tắt `investigate_gate` (Q3). State không có `approval_mode` (checkpoint cũ, test dựng graph trực
  tiếp) chạy như `plan_first`. Đổi chế độ không đụng request đang chạy và không tự duyệt phiếu đang chờ.
- Trace LangSmith: metadata của run thêm `approval_mode` (lấy từ state đầu vào).

### Kế hoạch ở `auto` (§2)

- `record_plan` (`graphs.py`): `planning.plan_auto_applies(state)` → bản kế hoạch (cả bản sửa đổi đổi bước/agent) thành
  `approved` với `approval: "auto"`, không proposal `plan.approval`, không wait; lượt kế tiếp nhận `plan.auto_applied`. Không
  có cổng (sửa đổi Spec 062, 10/10/2026). `plan_first` giữ nguyên Spec 042.
- `PgPlanStore.save`: kế hoạch đổi (status, revision hoặc `approval`) → `version + 1`, audit `plan.auto_applied` (bản tự áp
  dụng) hoặc `plan.<status>` như cũ, và event `run.plan_updated {run_id, root_run_id, revision, status, approval}` (audience
  hội thoại của run gốc; quyền như `run.status_changed`). Runner phát outbox ngay sau khi lưu (`after_commit`).
- Context lượt model: `planning.approval` = `auto` | `required`; câu chữ kế hoạch của hai protocol theo đó ("áp dụng ngay" /
  "chờ duyệt"). `ModelContext.approval_mode` chỉ để chọn chỉ dẫn, không gửi như context; ở `auto` thêm `AUTO_MODE_RULE`
  (nêu giả định thay vì hỏi lại, trừ khi mơ hồ giữa các lựa chọn cho kết quả khác nhau) — luật chung, không theo use case.

### API, web

- `GET/PUT /api/v1/me/preferences` (`UserPreferencesView`, `UpdateUserPreferencesCommand`): owner rule S2
  `preference.read`/`preference.write` qua `PlatformServices.authorize`; `expected_version` lệch → 409; Idempotency-Key qua
  `idempotency_keys` (operation `preference.update`); audit `preference.updated`. Có dòng trong `route_authorization.py`
  (200 với member không role: preference của chính mình).
- `RequestView.approval_mode`; `PlanVersionView.approval` thêm `auto`; `ModelSettings*` thêm `auto_mode_disabled`.
- Web: `useApprovalMode` (context chung trong `App`), chip `ApprovalModeChip` cạnh nút gửi (bấm để đổi; org tắt thì khóa và
  nói lý do), mục "Chế độ duyệt" ở trang Cài đặt (`/settings/approval`, mọi người), công tắc "Cho phép chế độ Tự động" ở
  mục Model (cùng quyền Spec 033).

### Reasoning effort theo agent (§8)

- Template agent `reasoning_effort: minimal|low|medium|high` (không khai = theo mục catalog; không ghi khi trống nên digest
  Template/snapshot cũ không đổi) → `AgentConfig.reasoning_effort`, pin trong snapshot của run. `OpenAIModelPort` gửi effort
  của agent, thiếu thì của catalog; model từ chối tham số thì bỏ và nhớ theo model (AB-19).
- Trình sửa agent: `AgentConfigurationView.reasoning_effort` + `model_reasoning_efforts` (giá trị catalog theo model);
  `CreateConfigurationRevisionCommand.reasoning_effort` — không gửi = giữ, `null` = theo catalog. Lưu = Template version mới
  + audit `agent.configuration.applied` như các field khác.

### Test

Unit: `test_approval_modes.py` (bảng §2 với port giả: `auto` + `required` vẫn chặn rồi tự áp dụng, bản sửa đổi áp dụng ngay,
`plan_first`/state cũ chờ duyệt, `investigate_gate` bỏ qua ở `auto`, run con nhận chế độ, effect ở `auto` vẫn chờ requester,
chỉ dẫn platform), `test_model_port.py` (effort của agent ghi đè catalog, không khai không ghi), `test_wire_events.py`.
Integration: `test_user_preferences.py` (mặc định, lưu theo người, 409, Idempotency-Key, audit, owner rule, pin theo request,
công tắc org, routine `auto`), `test_plan_and_execute_flow.py` (luồng cũ chạy với `plan_first`; `auto` không có proposal, có
audit `plan.auto_applied` + event `run.plan_updated`; đổi chế độ giữa chừng không đổi request đang chờ),
`test_agent_reasoning_effort.py`, `test_migrations.py` (0044). Web: `ApprovalModeChip.test.tsx`, `SettingsView.test.tsx`,
`AgentsView.test.tsx`, `ConversationView.test.tsx`.

### Giới hạn

- Chưa có bộ duyệt tự động (slice 3): effect ở `auto` chờ requester.
- Công tắc org theo quyền của trang Model (Spec 033: `agent.configure` trên mọi agent, chỉ `local`/`test`/`demo`) — ở
  `production` chưa đặt được.
- Chip đổi bằng chuột/bàn phím trên nút; chưa có phím tắt kiểu Shift+Tab trong ô nhập.
- Model scripted và dữ liệu tổng hợp không chứng minh model thật nêu giả định đúng cách ở `auto`.

## 49. Bộ duyệt tự động (Spec 054 slice 3, ADR 014)

[Spec 054 §7](../specs/054-approval-modes-and-live-progress.md), [ADR 014](../decisions/014-approval-classifier-auto-mode.md).

### Luồng

- **Điểm móc:** `Coordinator._advance` (`harness/coordination/orchestrator.py`) — graph dừng ở `await_decision` với proposal
  effect → gọi `AutoApprovalPort.review(run, proposal)` **trước** khi ghi phiếu/đổi run sang `waiting_human`. Không thêm
  node/edge, không đổi `GRAPH_VERSION`. Duyệt → `_resume_auto_approved`: ghi `last_decision` + `proposal` cho run rồi resume
  `Command(resume=decision)` như `decide` (cùng `apply_effect`, cùng gate binding cần proposal đã `approved`). Không duyệt →
  đường người như cũ.
- **Đường xét** (`approval_classifier.review_route`, thuần): `human` khi proposal là `step.approval`/`plan.approval`/
  `assignment.human_task` (approval rule Template, kế hoạch, giao việc cho người — luôn người), request không ở `auto`
  (`turn_requests.approval_mode` của request gốc của cây run; không có request → người), effect không có trong Template đã
  pin hoặc `always_ask_human: true`; `limit` khi request đã có 3 lần chặn liên tiếp hoặc 20 lần tổng; còn lại `classify`.
- **Adapter** `persistence/auto_approvals.PgAutoApprover`:
  - Đầu vào model (`effect_card`, `classifier_input`): tối đa 20 tin requester đã gửi trong hội thoại chính tới request này
    (không lấy tin của request xếp sau), thẻ effect (loại, mô tả, người nhận + tên hiển thị hoặc `tool <id>`, title, summary,
    `fields`, `requested_followup`, diff xem trước của effect tool: ô + trước/sau, ≤ 50 ô) và câu đầu của `summary` làm lý do
    của agent. **Không** có kết quả tool, nội dung tài liệu, observation/giả thuyết/giới hạn/nguồn của payload.
  - Lời gọi: `OpenAIApprovalClassifier` (Responses API, structured output `{decision: approve|block, reason}`), model của mục
    `model-approval-classifier` trong `configs/models.json` (`gpt-5.6-terra`), `reasoning_effort` của chính mục đó (model từ
    chối tham số → gọi lại không có). Lỗi provider/output thiếu → `none`. Token ghi vào `run_usage`/`run_tree_budgets` của
    run (cây run của request) qua `PgTreeBudget.record_tokens`. Span LangSmith `approval.classifier` (dưới span run, input =
    JSON gửi model, output = kết luận) qua `Tracer.run_step`; lời gọi model là span con `openai.responses`.
  - `approve`: ghi proposal (`auto_review`, **không** thông báo/event "cần duyệt"), decision `actor_id = approval-classifier`,
    `on_behalf_of = requester`, comment "Bộ duyệt tự động: <lý do>"; audit `approval.decided` (`actor_id` bộ duyệt,
    `subject_id` requester, `reason_code = approved_by_classifier`, `decision_id`); message `msg:<run>:auto_approval:<proposal>:<rev>`
    "Đã tự duyệt: <hành động> — lý do: <lý do>"; đặt lại bộ đếm liên tiếp — cùng transaction với decision.
  - `block`: tăng `auto_review_blocks` + `auto_review_consecutive_blocks`, audit `approval.classifier_blocked`, proposal về
    requester (một thông báo như thường) với `auto_review` (lý do). `none`: như `block` nhưng không tính lần chặn. `limit`: không
    gọi model, `auto_review.reason` nói đã chạm ngưỡng.
  - Idempotent: proposal (id, revision) đã ghi → không gọi model lần hai; đã được bộ duyệt duyệt mà thiếu decision (crash giữa
    hai bước) thì ghi nốt decision rồi resume. Bộ đếm tăng ngoài transaction ghi proposal: crash giữa hai bước có thể đếm dư.
- **Worker** (`runner.approval_classifier`): chỉ dựng khi có client OpenAI (model `openai`); model scripted hoặc catalog thiếu
  mục → không có bộ duyệt, effect ở `auto` chờ requester như "không kết luận".

### Quan sát, API, web

- `ApprovalView.auto_review {verdict: approve|block|none|limit, reason}`; `Message.kind = auto_approval` +
  `Message.auto_approval {proposal_id, proposal_revision, action, reason}` (đọc `proposals.auto_review`). Message
  `auto_approval` không vào history của model (`history_for_request`), không hiện trong trao đổi giữa agent.
- Web: `AutoApprovalNote.tsx` (một dòng nhẹ trong dòng thời gian, không nút hủy), nhánh `kind === 'auto_approval'` trong
  `ConversationView.tsx`; `ApprovalDialog` hiện lý do của bộ duyệt (`approvalDialog.autoReview.*`).

### Template

- `effects.yaml`: `always_ask_human: bool = false` (không ghi khi false — digest Template cũ không đổi); validate: cần
  `requires_approval: true`. Hướng dẫn: `docs/guides/template-guide.md` §4.8.

### Migration

- `0044_user_approval_mode` — **STUB của slice 2** (chỉ `turn_requests.approval_mode`, mặc định `auto`); thay bằng bản của
  slice 2 khi gộp. Helper `harness/coordination/approval_mode.py` cũng là stub.
- `0045_approval_classifier`: `proposals.auto_review` JSONB, `decisions.on_behalf_of` TEXT, `turn_requests.auto_review_blocks`,
  `turn_requests.auto_review_consecutive_blocks` (INTEGER NOT NULL DEFAULT 0).

### Test

`tests/unit/test_approval_classifier.py` (đường xét: approval của platform, `plan_first`, `always_ask_human`, ngưỡng 3/20; đầu
vào không có observation/nguồn/cảnh báo server; client giả: kết luận + token, lỗi/thiếu output → `none`, bỏ `reasoning.effort`
bị từ chối; `always_ask_human` không ghi khi false; hook orchestrator: duyệt → effect chạy không chờ, chặn/không kết luận/ngưỡng
→ chờ requester), `tests/integration/test_approval_classifier_flow.py` (PostgreSQL, `_sample` + model scripted + bộ duyệt giả:
duyệt → effect `succeeded`, decision/audit thay requester, không thông báo, token vào run, message `auto_approval`, đầu vào chỉ
tin requester; chặn → phiếu kèm lý do, bộ đếm, requester tự duyệt được; `none` không tính; `plan_first` và `always_ask_human`
không gọi bộ duyệt; ngưỡng), `test_migrations.py` (0045 lên/xuống), web `AutoApprovalNote.test.tsx`,
`ApprovalDialog.test.tsx`. Integration mặc định tắt bộ duyệt (`tests/integration/conftest.py`, fixture autouse) để không
test nào gọi model thật.

### Giới hạn

- Model scripted/bộ duyệt giả không chứng minh chất lượng phán đoán của bộ duyệt thật; S1 với model thật cần kiểm bằng tay.
- "Một câu lý do của agent" lấy câu đầu của `summary` (outcome model không có field lý do riêng).
- Chưa có trang admin xem các lần tự duyệt ngoài audit; ai chịu trách nhiệm cho effect tự duyệt của routine vẫn là câu hỏi
  mở của ADR 014.
- Thiết lập chế độ theo người, công tắc org tắt `auto` và routine `auto` thuộc slice 2; ở worktree này request luôn `auto`
  trừ khi cột `approval_mode` bị đổi.

## 50. Tab Role config trong /admin/ (Spec 056)

- Trạng thái: **Draft — chờ Project Lead duyệt** (mở rộng quyết định "dashboard chỉ đọc" của Spec 013; chi tiết
  thiết kế ở spec). Code + test đã có trên nhánh làm việc.

### Quyền

- `Action.ROLE_MANAGE` (`role.manage`, kind `effect`, `ResourceType.ROLE`, `resource_id` = org ID), khai
  `{action: role.manage, resource: org:<org_id>}`; Template mẫu (`_sample`, `_sample_b`) cấp cho `org-admin`.
  `ORG_SCOPED_ACTIONS` thêm `role.manage`; `DERIVATION_VERSION` 12.
- Đọc `GET /api/v1/admin/roles` cần `admin.view` (như Spec 013); ghi cần `role.manage`. Service
  `task_services/role_config.py` gọi `PlatformServices.authorize` cho mọi thao tác; ghi chạy ở mọi
  môi trường theo quyền + audit (Spec 112 §9). Route-coverage có entry cho bốn route.

### Lưu = Template version mới

- Tạo/sửa/xóa role dựng lại section `roles` của Template hiện hành, chạy `check_template`, rồi
  `TemplateStore.append_edited_version` trong một transaction (có `lock_org`); member + `role_memberships`
  được sao chép từ version gốc. `Idempotency-Key` bắt buộc; `expected_template_version` lệch → 409.
- Xóa role bị chặn 409 khi role đang cấp `role.manage`, còn member giữ (`role_memberships` của version
  hiện hành) hoặc còn tham chiếu trong Template (`supervisor_role`, interaction, approval rule, effect,
  corpus `readers`, room). `tool.execute` theo role vẫn bị từ chối lúc validate (422).
- Audit `role.created`/`role.updated`/`role.deleted`; response receipt gồm version + digest của version mới.

### FE

- `AdminView.tsx` thêm tab `roles` ("Role & quyền") sau tab Kết nối: bảng role + chip permission; khi
  `can_manage` (field trong response GET, probe `role.manage`) hiện nút Tạo/Sửa/Xóa với Modal form; FE chỉ
  chặn lỗi hiển nhiên (pattern slug/resource), thẩm quyền cuối là validate server.

### Test

`tests/unit/test_role_admin.py` (registry, chỉ `org-admin` giữ `role.manage`, validate resource `org:`, guard
xóa, round-trip command → Template), `tests/integration/test_role_config.py` (quyền đọc/ghi, org isolation,
CRUD tạo version mới, replay idempotency, 409 conflict/ràng buộc xóa, 422 `tool.execute`, audit, grant mới
hiệu lực ngay), `tests/unit/test_api_v1_routes.py`, `tests/route_authorization.py`,
`tests/integration/test_route_authorization_coverage.py`, web `AdminView.test.tsx`.

### Giới hạn

- Gắn người vào role vẫn bằng seed people file (scope hoãn tới khi có SSO).
- `role_id` bất biến; đổi tên = tạo role mới và gỡ role cũ khi hết tham chiếu.
- Chưa duyệt: spec 056 ở trạng thái Draft — không merge trước khi Project Lead duyệt.

## 51. Phòng: việc chỉ bắt đầu khi @ agent; nguồn dạng cây cho người đọc (sửa đổi Spec 055 Q7 và Spec 050, 04/10/2026)

### Tin trong phòng (sửa đổi Spec 055 Q7)

- `PlatformServices.post_message`: agent đích = các `agent:<id>` trong `mentions` (thứ tự nhắc); phòng không @ agent và
  không hỏi tiếp → tin chỉ lưu (`status = "posted"`, kiểm `conversation.read` kèm digest thay `conversation.write`); hội
  thoại riêng bắt buộc `target_agent_id` (422 `target_agent_required`). Mỗi agent: `agent.execute` (403), agent tắt
  (409), ngoài phòng 422 `agent_not_in_room` (`_check_room_agents`, thay `_room_target` — không còn mặc định lead). Bỏ
  422 `multiple_agent_mentions`.
- `TurnQueue.enqueue(target_agent_ids=[…])`: một message + N request `queued` (enqueue_sequence liên tiếp, cùng
  `message_id`, `messages.request_id` = request đầu), idempotency `result_ref.request_ids`; danh sách rỗng = chỉ message.
  `target_agent_id` đơn giữ cho caller cũ. Digest tin: một agent → `target_agent_id` như trước; khác → `target_agent_ids`.
- History (`history_for_request`, `conversation_summaries.history_turns`): join `turn_requests` theo request của message
  **hoặc** `turn_requests.message_id` — tin nhắc nhiều agent vào history của từng agent một lần.
- API `AcceptedRequest`: `request_id` (đầu tiên | None), `request_ids`, `status: queued | posted`.

### Nguồn dạng cây (sửa đổi Spec 050)

- `harness/runtime/source_views.py`: `build_source_views` ở node `complete` (mọi run) → `runs.output.source_views`:
  nguồn run tự dẫn + một nút `agent_report` mỗi agent con (`report:<assignment_id>`, `provider = "agent"`, `agent_id`,
  `assignment_id`, `message_id = msg:<run con>:final`) + mọi nguồn với tới qua `derived_from`. `title`/`source_kind` theo
  `SourceCatalog` (runner `source_catalog_for`: `ToolBinding.source` của Template version đã pin, mệnh đề đầu của
  `description`, tên mục danh mục connector, tên file `conversation_files`, `display_name` agent). Lỗi dựng → log, không
  `source_views` (run không hỏng).
- `PgRunStore._publish_message`: `messages.source_refs` = `source_views` + lineage còn lại (collect bỏ khóa
  `source_views`), `fill_view_defaults` cho ref chưa có loại (sandbox → calculation + `derived_from` theo locator, mcp →
  data, file/memory → document). Không migration.
- Quyền: `domain.sources.evidence_refs` (bỏ nút báo cáo + field hiển thị) dùng ở `redact_unreadable_sources`, history
  (`history_for_request`, `_work_history`, `history_turns`), chia sẻ tin; `rooms.unreadable_members` bỏ id `report:`.
  `message_sources.cited_source_ids` bỏ khóa `source_views` (giữ `child_source_ids` như Spec 040).
- Template: `ToolBinding.source` (`ToolSourceDisplay`: `kind`, `title`, `name_arg`, `value_titles`, `scope_args`), không
  ghi khi None (digest Template cũ không đổi); cấm trên `knowledge_search`/`sandbox_run`/`files_read`/`memory`. GSM:
  `templates/green_sm_fleet/tools.yaml`.

### Test

`tests/unit/test_source_views.py`, `tests/unit/test_api_schemas.py`, `tests/integration/test_source_tree_flow.py`,
`test_rooms.py::test_room_message_starts_work_only_for_mentioned_agents`, `test_run_steering_flow.py`,
`test_green_sm_flow.py` (native), cập nhật `test_root_and_child_sources.py`, `test_routine_alert_publication.py`,
`test_source_handles_store.py`, viewer nguồn so phần SourceRef (`evidence_refs`).

### Giới hạn

- Tin chờ duyệt/chờ quyền và tin cũ không có tiêu đề (chỉ loại mặc định theo provider).
- Nguồn của cháu nằm thẳng dưới báo cáo của con (kết quả con gộp evidence của cả cây con): cây tối đa hai cấp báo cáo.
- `derived_from` của báo cáo gồm cả nguồn con không cite (sau nguồn đã cite) để lineage kiểm quyền không nổi lên cấp đầu.
- Viewer `GET /sources/{id}` không mở nút `report:` (web mở luồng việc theo `message_id`).

## 52. Đăng nhập bằng Google và đặt lịch họp (Spec 057)

Phần backend/MCP/Template của [Spec 057](../specs/057-google-sign-in-and-meetings.md) (FE ở `apps/web`, làm riêng).
Vận hành Google Cloud: [google-workspace-setup.md §11](../guides/google-workspace-setup.md).

### Đăng nhập + phiên (`api/auth.py`, `task_services/auth.py`, `integrations/google_signin.py`)

- Env (`runtime_config.google_signin_settings`): `CAI_GOOGLE_SIGNIN_CLIENT_ID`, `CAI_GOOGLE_SIGNIN_CLIENT_SECRET`,
  `CAI_SESSION_SECRET` (≥ 32 ký tự), `CAI_GOOGLE_SIGNIN_REDIRECT_URI` (mặc định
  `http://localhost:5173/api/v1/auth/google/callback`; https ngoài local/test). Thiếu một biến → tắt (`GET /auth/config`
  `google_enabled: false`, start/callback 404 `google_signin_disabled`); đặt đủ mà sai → API từ chối khởi động.
- `GET /auth/google/start?next=` → 302 Google (Authorization Code + PKCE S256, `prompt=select_account`, chỉ `openid email
  profile`). State + nonce ngẫu nhiên, chỉ lưu SHA-256 trong `google_signin_states` (TTL 10 phút, dùng một lần); PKCE
  verifier = HMAC(`CAI_SESSION_SECRET`, state) (không lưu). Cookie `cai_signin_state` (httpOnly, Lax, path
  `/api/v1/auth/google`) buộc callback về đúng trình duyệt đã bắt đầu (chống login CSRF). `next` chỉ nhận đường dẫn
  tương đối của web (không `//`, không `/api/`).
- `GET /auth/google/callback` → đổi code, xác minh ID token bằng PyJWT (`pyjwt[crypto]` có sẵn qua MCP SDK, không thêm
  dependency): chữ ký RS256 theo JWKS của Google (cache theo `Cache-Control: max-age`, kid lạ → tải lại), `iss`, `aud`,
  `exp`/`iat` (lệch 60 giây), `nonce` khớp hash, bắt buộc `email_verified`. Khớp người: `sub` đã lưu, không có thì email
  admin đã nhập (lowercase) và lưu `sub`. Không khớp/người tắt/email đã gắn `sub` khác → `/login?error=google_not_linked`
  (audit `auth.signin_denied`, email che `an***@domain`); hủy ở Google → `google_cancelled`; lỗi khác → `google_failed`.
- Phiên `user_sessions` (chỉ HMAC-SHA256 của token với `CAI_SESSION_SECRET`, 7 ngày, `revoked_at`); cookie `cai_session`
  httpOnly, `SameSite=Lax`, `Secure` khi `CAI_ENV` ≠ `local`, `Max-Age` 7 ngày. Audit `auth.signed_in`/`auth.signed_out`.
- `api/dev_identity.verified_user_id`: cookie phiên hợp lệ (chưa thu hồi, chưa hết hạn, principal user active) → principal
  ở mọi môi trường; không có → `X-Dev-User` khi `CAI_DEV_IDENTITY=1` (local/test/demo); có cả hai → cookie thắng.
  `request.state.auth_method` = `google` | `dev`. Authorize/approval/audit phía sau không đổi.
- `GET /auth/me` (`identity.read` trên chính mình) → principal, org, tên, `auth_method`, `google_email`. `POST /auth/logout`
  → có phiên hợp lệ thì `identity.link` trên chính mình + thu hồi; luôn xóa cookie; trả `{signed_out}`.

### Phiên đăng nhập, CSRF và header bảo mật (Spec 112)

[Spec 112](../specs/112-sign-in-sessions-and-request-hardening.md) §1–§7.

- Hạn phiên: tuyệt đối 7 ngày + không dùng quá `CAI_SESSION_IDLE_SECONDS` (mặc định 86400, 900–604800). `resolve_session`
  lọc `last_seen_at`, kéo `last_seen_at` tối đa 5 phút một lần (`SESSION_TOUCH_SECONDS`). Migration 0083 thêm
  `last_seen_at`, `user_agent` (≤ 256 ký tự), `ip_hint` (IPv4 /24, IPv6 /48; không lưu IP đầy đủ).
- `api/client_ip.py`: `CAI_TRUSTED_PROXY_HOPS=N` (0–5, AWS = 2) lấy phần tử thứ N từ phải của `X-Forwarded-For`; chuỗi
  ngắn hơn hoặc 0 → địa chỉ peer. Thiết bị (User-Agent + `ip_hint`) ghi khi tạo phiên (đăng nhập, tự đăng ký).
- `/api/v1/me/sessions` (`api/me_sessions.py`, `task_services/sessions.py`): `GET` (phiên còn hiệu lực của chính mình,
  `current`, `idle_timeout_seconds`), `DELETE /{session_id}` (204; xóa phiên hiện tại thì xóa cookie; không thuộc mình
  → 404 `session_not_found`), `POST /revoke-others` (`{revoked}`; người mẫu → 409 `no_current_session`). Quyền
  `identity.read`/`identity.link` trên chính mình; audit `auth.session_revoked`, `auth.sessions_revoked_others`.
  Web: mục Cài đặt › Phiên đăng nhập (`SessionsSettings.tsx`), chỉ hiện với phiên Google.
- `api/request_guard.py` (`RequestGuardMiddleware`, ASGI thuần, trước định tuyến): method không an toàn có
  `Sec-Fetch-Site` khác `same-origin`/`none`, hoặc không có Fetch Metadata mà `Origin` khác host của request (theo
  `X-Forwarded-Host`/`-Proto` khi có) → 403 `csrf_rejected`, trừ origin trong `CAI_ALLOWED_ORIGINS`. Header mặc định
  của mọi response API (route đặt riêng thì giữ của route): `nosniff`, `X-Frame-Options: DENY`,
  CSP `default-src 'none'; frame-ancestors 'none'`, `Cache-Control: no-store`, CORP `same-origin`; HSTS 1 năm chỉ khi
  `CAI_ENV=production`.
- E2E: `start-backend.mjs` đặt `CAI_SESSION_SECRET` ngẫu nhiên mỗi lần chạy (ghi `.local/e2e/session-secret`);
  `tools/e2e/seed_session.py` chèn phiên Google cho test `sessions.spec.ts` (`@ns:ST-5`).
- Giới hạn tần suất (§7, `persistence/rate_limits.py`, migration 0084). Mọi 429 có `retryable: true` và `Retry-After`
  (`ApiError.retry_after`; `RateLimited` → handler chung ở `api/v1.py`):
  - `FixedWindow` trên bảng `rate_limit_windows(bucket, window_start, hits)`: một câu upsert `hits + 1 RETURNING`, dùng
    chung mọi instance. `bucket` = HMAC-SHA256 (`CAI_SESSION_SECRET`) của `"<tên>:<khóa>"`, không lưu IP thô; không thuộc
    RLS (`RLS_EXEMPT_TABLES`), ghi được ở route công khai chưa có phạm vi tenant; dòng cũ hơn 2 ngày xóa khi ghi (1/100).
    `GET /auth/google/start`: `CAI_SIGNIN_START_PER_10_MIN` (30) mỗi IP rút gọn, quá → 302 `/login?error=rate_limited`
    và log `security.signin_rate_limited`; lần bị chặn rollback nên không đếm. `POST /auth/signup/orgs`:
    `CAI_SIGNUP_PER_IP_PER_DAY` (3) org mỗi ngày giờ Việt Nam mỗi IP rút gọn, đếm sau khi seed xong dưới khóa advisory
    của tự đăng ký (lần lỗi không tốn suất), quá → 429 `signup_rate_limited` + audit deny; `GET /auth/signup`
    `available` tính cả suất của IP.
  - Theo tenant (B7): `TurnQueue.enqueue` (tin có agent đích) và `RoutineServices._enqueue` gọi `reserve_org_requests`:
    khóa advisory của org gốc tới hết transaction, đếm `turn_requests` của org gốc + các space trong 60 phút
    (`ix_turn_requests_org_id_created_at`); quá `CAI_ORG_REQUESTS_PER_HOUR` (600) → `RateLimited`
    (`org_request_limit_reached`, `Retry-After` = giây tới khi đủ request cũ ra khỏi cửa sổ). Khóa tenant lấy trước khóa
    conversation ở mọi đường; gửi lại cùng Idempotency-Key vẫn trả kết quả cũ. Routine đến hạn khi hết suất: occurrence
    `skipped` + audit `routine.skipped` (`reason_code=org_request_limit_reached`), không chạy bù; bấm tay → 429. Lượt
    kết quả task (Spec 085) không bị chặn.
  - Trong process (`api/request_guard.WriteLimiter`, gọi từ `verified_user_id`): token bucket theo principal,
    `CAI_WRITES_PER_MINUTE` (120) mutation mỗi phút mỗi instance → 429 `rate_limited`.
  - Web: `ApiError.retryAfter` (header `Retry-After`), `describeApiError` nói thời gian chờ ("Thử lại sau 13 phút");
    màn đăng nhập hiểu `?error=rate_limited`; màn tạo tổ chức báo riêng khi mạng này hết suất.

### Liên kết Google ↔ người (`task_services/google_identity.py`)

- Bảng `google_identities` (org, principal PK; `email` lowercase, `sub` NULL tới lần đăng nhập đầu; unique toàn cục theo
  email và `sub`; `linked_at`, `updated_by`, `version`).
- `PUT /members/{id}/google-identity` `{email}` / `DELETE …`: `role.manage` trên org (không action mới), chỉ người (user
  active) của org (agent/người lạ → 404); email thuộc người khác → 409 `google_email_taken`; đổi email → bỏ `sub` + thu
  hồi phiên; gỡ → thu hồi phiên. Audit `identity.google_linked|unlinked`. Trả `MemberView`.
- `MemberView.google_email` + `google_linked` (đã đăng nhập Google lần nào chưa) cho mọi member (cần để mời họp).
- `user_preferences.calendar_freebusy_shared` (mặc định true, Q14): `GET/PUT /me/preferences` (PUT tùy chọn, không gửi =
  giữ).

### Kết nối Calendar cùng tài khoản, ngay khi đăng nhập (sửa 06/10/2026)

Phần mời kết nối ngay sau đăng nhập (`chain_link_after_signin`, `calendar-return`, `CalendarChainNotice`) đã gỡ ở
[Spec 174](../specs/174-google-sign-in-only-signs-in.md); luật cùng tài khoản (`expected_email`) giữ nguyên.

Bug Project Lead phát hiện: đăng nhập tài khoản A, kết nối Calendar bằng tài khoản B → họp tạo trên lịch của B. Sửa theo
phương án A (Spec 057 "Sửa đổi 06/10/2026"):

- **MCP server 1.6.0** (`tools/mcp_google/oauth.py`, `server.py`): `POST /admin/oauth/start` nhận `expected_email` (chỉ
  khi có `subject`; sai dạng → 400) và `return_path` (đường dẫn tương đối, không `//`, `\`, `#`, khoảng trắng/ký tự điều
  khiển, ≤ 2048; sai → 400), lưu trong `PendingLogin` cùng state. Authorization URL thêm `login_hint`. Callback:
  `OrgAccounts.complete(..., expected_email=)` so email ID token (lowercase) → khác thì `revoke` refresh token vừa nhận,
  không ghi store, `OAuthError("account_mismatch")` → `?connector=<id>&oauth=error&reason=account_mismatch`.
  `return_path` → trình duyệt về `scheme://netloc` của `CAI_GOOGLE_MCP_RETURN_URL` + `return_path`. Fake: trang đồng ý
  chọn sẵn email `login_hint` (`FakeOAuthClient.issue_code(email)`), thêm link "Cho phép bằng tài khoản khác".
- **cAI** (`integrations/mcp_account.start_link(expected_email=, return_path=)`, `task_services/connectors.py`):
  `link_my_account` gửi `expected_email` = `google_identities.email` của caller (không có → như trước);
  `GET /connectors/my` thêm `expected_email`. `chain_link_after_signin(principal, expected_email, return_path)`: mục
  `user_oauth` đầu tiên có tool bind trong Template hiện hành + `account_status` là
  `not_connected`/`reauth_required` → `identity.link` trên chính mình (qua `PlatformServices.authorize`) → `start_link`
  → audit `connector.account_linked`; mọi lỗi → None (log tên lỗi, không chi tiết).
- **Đăng nhập** (`task_services/auth.py`): callback thành công tạo phiên rồi gọi `chain_link_after_signin` với email ID
  token (lowercase) và `return_path=/api/v1/auth/google/calendar-return?next=<next>`; có URL → 302 tới đó (cookie phiên
  vẫn đặt), không → 302 `next`. Route công khai `GET /auth/google/calendar-return?next&oauth&reason&connector` →
  `calendar_return`: `safe_next(next)` + `calendar=connected` (oauth=connected) | `skipped` (oauth=denied) | `error`
  (khác; kèm `reason` khớp `[a-z0-9_]{1,64}`), `connector` khớp pattern connector id; giữ query/fragment sẵn có của
  `next`.
- **FE**: `components/auth/CalendarChainNotice.tsx` (trong `WorkspaceApp`) đọc `calendar|connector|reason` một lần, xóa
  khỏi URL, thông báo đóng được; `skipped`/`error` có nút "Kết nối" (`startMyAccountLink`). `account_mismatch` dùng
  `connections.account.returnMismatch` với email của `/auth/me` (`AuthMeView.google_email`, client trước đây bỏ field
  này). Trang Kết nối: quay về với `reason=account_mismatch` → cùng câu báo, email lấy từ `expected_email`; hộp thoại
  Kết nối nói rõ tài khoản phải chọn.
- Không phát hiện tài khoản **đã** kết nối nhầm trước sửa đổi (trạng thái `connected` không bị kiểm email); người dùng
  ngắt rồi kết nối lại. Câu thông báo `skipped` nhắc "A01" theo đúng thiết kế đã duyệt (chuỗi UI chung của core).

### MCP server Google (`tools/mcp_google`, version 1.5.0 → 1.6.0 ở sửa đổi 06/10/2026)

- `calendar_create_event`/`calendar_update_event` (cả hai họ): `add_meet_link` (mặc định true → `conferenceData`
  `hangoutsMeet` + `conferenceDataVersion=1`; sửa chỉ thêm khi sự kiện chưa có Meet); mọi lời gọi ghi sự kiện (kể cả xóa)
  gửi `sendUpdates=all`. Kết quả sự kiện có `meet_link`, `organizer_self`.
- Họ cá nhân: `personal_calendar_update_event`/`delete_event` chỉ khi `organizer.self` → không thì `not_organizer`.
- `POST /admin/calendar/freebusy` `{subjects ≤ 20, time_min, time_max ≤ 62 ngày, timezone}` → mỗi subject `ok` + `busy`
  (FreeBusy API lịch `primary`, token của chính subject) hoặc `not_connected`/`error`; không trả gì khác. Fake: khối bận
  từ sự kiện chưa hủy của lịch chính; Meet giả `https://meet.example.invalid/…`; `FakeCalendars.notifications` ghi
  `sendUpdates`.
- Inputschema của tool lịch đổi (thêm `add_meet_link`): Template đã bật tool lịch trước đó cần bật lại/seed lại
  (drift manifest).

### Tool platform `calendar_find_free_slots` (`integrations/meeting_time.py`)

- Built-in mới (như `memory`): `agents/tool_catalog.py`, `ToolRequestOutcome.meeting_query` (`MeetingQuery`), function
  native + decision protocol, graph (`meeting` port), runner. Binding Template: `params: {calendar_connector:
  "directory:<mục user_oauth>"}`, không connector. Grant `source.read` trên `calendar_find_free_slots` (DERIVATION_VERSION 13).
- Mỗi lời gọi: `source.read` qua scope của run → người được mời phải là user active của org có email Google (`not_invitable`
  kèm lý do) → subject = requester + người đã bật chia sẻ và đã kết nối (`/admin/oauth/subjects`) → `/admin/calendar/
  freebusy` → tối đa 5 khung trống chung, lưới 30 phút, trong giờ làm việc (Cài đặt › Tổ chức, Spec 177; mặc định Asia/Ho_Chi_Minh
  09:30–17:30, thứ Hai–Sáu), không trước bây giờ. Kết quả JSON (`limitations[0]`): `now`, `slots`, `attendees`
  (`availability_known`), `not_invitable`, `notes`; không có khối bận của ai. Audit `calendar.freebusy_checked`
  (`subjects_<n>`).
- Context: agent bind tool này thấy người mời được (relation `invitee`, chỉ trường danh bạ).

### Effect mời họp

- `Effect.attendee_field` (chỉ `kind: tool`, không ghi khi None): đối số chứa chuỗi JSON mảng email. Kiểm khi đề xuất
  (`harness/runtime/effects.py`, trả model sửa `attendee_not_in_org`) và ngay trước khi gọi tool
  (`persistence/effect_gates.py`, effect `failed` `attendee_not_in_org`). Validate: đối số phải là chuỗi trong manifest.
- Thẻ duyệt: `ToolEffectView.meeting` = `{timezone, add_meet_link, invitees: [{email, principal_id, display_name}]}`.

### Template `green_sm_fleet`

- A01 (`gsm-quan-ly-doi-xe`) đặt lịch họp trực tiếp (05/10/2026 bỏ agent riêng "Lịch họp"): `calendar_find_free_slots`,
  `personal_calendar_list_events`, effect `calendar_create_event|doi|huy` (`always_ask_human`, `attendee_field: attendees` cho
  tạo/dời); chỉ dẫn mục "Lịch họp" dùng giờ thật, không sim_now. Tool `personal_calendar_*` khai sẵn trong `tools.yaml`
  (`directory:google-personal`, `account: user`) nên connector `google-personal` hiện là đã bật sau khi seed; mỗi người
  tự kết nối tài khoản. `agent.execute` trên A01 cho `quan-ly-doi-xe`, `truong-xuong` (Q34), `org-admin` (giám đốc
  không có tài khoản Google ở demo).

### Migration

`0053_google_sign_in`: `google_identities`, `user_sessions`, `google_signin_states`,
`user_preferences.calendar_freebusy_shared`.

### Test

`tests/unit/test_google_signin.py` (JWKS giả, aud/iss/nonce/hết hạn/chữ ký/kid xoay), `test_meeting_time.py` (khoảng,
giờ làm việc, khung trống, kiểm attendee), `test_mcp_google_meetings.py` (Meet, sendUpdates, not_organizer, freebusy),
`test_green_sm_template.py`; `tests/integration/test_google_sign_in.py` (callback giả lập → phiên → route, logout/gỡ liên
kết thu hồi phiên, production không nhận `X-Dev-User`, 403/404/409, công tắc rảnh/bận), `test_meeting_flow.py` (subject
gửi đi khi opt-out, effect → sự kiện fake có Meet, `attendee_not_in_org` khi đề xuất và khi thực thi, `not_organizer`,
agent điều phối giao việc đặt họp), `test_migrations.py::test_0053…`, route-coverage. Sửa đổi 06/10/2026:
`tests/unit/test_mcp_google_oauth.py` (`login_hint`, khác tài khoản → thu hồi + không lưu, khớp không phân biệt hoa
thường, `return_path`, kiểm trường), `test_google_signin.py::test_calendar_return…`,
`tests/integration/test_google_signin_calendar_chain.py` (đăng nhập → màn đồng ý fake có `login_hint` → `calendar=
connected`; đã kết nối → thẳng `next`; `reauth_required` → mời lại; hủy → `skipped` + lần sau mời lại; tài khoản khác →
`account_mismatch`, không lưu; connector chưa bật / MCP tắt → thẳng `next`; trang Kết nối gửi `expected_email` chỉ cho
người đã liên kết); FE `CalendarChainNotice.test.tsx`, `ConnectionsView.test.tsx`, `App.test.tsx`.

### Giới hạn

- Chưa chạy với Google thật (cần client đăng nhập + tài khoản demo); runbook §11 chưa kiểm chứng.
- `calendar_find_free_slots` lưới 30 phút, không xét múi giờ riêng từng người, không lịch phòng/tài nguyên, không sự kiện lặp.
- Không đồng bộ: người được mời thấy lời mời qua email Google, cAI không đọc lịch của họ ngoài khối bận.
- Login CSRF chặn bằng cookie state; mutation dùng cookie dựa vào `SameSite=Lax` + header `Idempotency-Key`/JSON (chưa có
  CSRF token riêng).

## 53. Backend docker cho `sandbox_run` và file của hội thoại (Spec 031 §1–§2)

Cấu hình ở `harness/runtime/sandbox/config.py`; tài liệu nền: [Spec 031](../specs/031-self-hosted-sandbox-and-browser.md),
[ADR 013](../decisions/013-self-hosted-sandbox-and-browser.md), thuật ngữ ở [CONTEXT.md](../../CONTEXT.md). Áp quyết
định review PR 132 của Project Lead (08/10/2026, Q1–Q20). Browser (§4) và `run_metric` (§3) không có.

### Backend `docker` — code chạy như tool call thường

- `CAI_SANDBOX_BACKEND=docker|openai_code_interpreter|off`; không đặt: `docker` ở `CAI_ENV=local`, `off` ở môi trường
  khác (bản demo đặt tường minh). Backend hosted (Spec 024, §24) giữ nguyên: `sandbox_runtime` trả None khi `exec_mode`
  để model port không gắn tool hosted `code_interpreter`.
- Mỗi lời gọi là một `tool_request` `sandbox_run` với `sandbox_query {code}` (`types.SandboxQuery`), dispatch trong
  `graphs._run_tool` qua port `sandbox_exec` (`SandboxExecPort`). `GRAPH_VERSION` không đổi.
- `harness/runtime/sandbox/docker_backend.DockerExecBackend` (Docker CLI qua subprocess, không thêm dependency): **một
  sandbox container cho mỗi run tree** (`cai-sbx-<root_run_id>`, mọi run trong cây dùng chung — Q1, rủi ro ghi ở ADR
  013), `--network none`, `--read-only` (chỉ `/work` volume và `/tmp` tmpfs `noexec`), `--user` theo uid:gid của worker
  (root → 10001), trần `--cpus`/`--memory`/`--pids-limit 128`; Docker thường, không gVisor (Q8). Container chết, hoặc
  label `cai.workspace` lệch thư mục mount hiện tại → xóa và tạo lại. Daemon lỗi/thiếu image → `SandboxUnavailable` →
  kết quả `status=error` (`unavailable`), run không sập, không chuyển sang OpenAI (Q7).
- Mỗi lần chạy: code ghi vào `<run files area>/.cai-exec/<call_id>.py`, `docker exec python3`, trần
  `CAI_SANDBOX_EXEC_TIMEOUT_SECONDS` — quá thời gian → hủy container, `status=timeout`. Output ghép stdout/stderr, cắt ở
  `CAI_SANDBOX_MAX_OUTPUT_CHARS`. Exit code 125/126/127 kèm dấu hiệu daemon → lỗi hạ tầng.
- **Run files area** `<CAI_SANDBOX_WORKSPACE_DIR>/<root_run_id>` (mặc định `<CAI_DATA_DIR>/sandbox` từ Spec 064 — §55; tên biến
  env và label `cai.workspace` giữ nguyên): file run được phép thấy (luật `source.read` từng nguồn như backend hosted)
  materialize vào gốc `/work` (idempotent theo digest, tên ASCII, trùng tên thêm hậu tố digest). Harvest sau khi chạy
  bỏ `.cai-exec` và **mọi file đã thuộc cây run** — digest của mọi `run_files` trong cây (`PgSandboxStore.tree_digests`)
  và `container_file_id` đã harvest ở bất kỳ run nào trong cây (`known_produced` tính theo cây) — Q14: không run nào lưu
  lại file đầu vào/file của run khác thành file của mình. File mới thành `run_files` (`origin=sandbox`, trong trần số
  file/byte của Spec 024).
- Trace: `SandboxExecRuntime.run` ghi span `sandbox:prepare` (`duration_ms`, `files`, `container_created`, `backend`)
  bằng `provider_errors.trace_step` (đồng bộ với span cùng tên của backend hosted, `SandboxTurn.prepare_stats`).
- Audit và bằng chứng như Spec 024: `record_execution` (dòng `sandbox_executions` + audit `sandbox.exec`, cùng
  transaction) với evidence `sandbox:<call_id>` dựng bằng `execution_result`.
- Dọn (Q12, không warm pool): request xong (`Worker._after_turn` → `on_request_finished`) → `SandboxCleaner.clean_request`
  xóa container và run files area của cây ngay (`_DockerCleanerBackend` → `cleanup_containers`, `shutil.rmtree`); run
  gốc chưa kết thúc thì không làm gì. Job dọn định kỳ của leader (`run_once`, theo `CAI_SANDBOX_FILE_RETENTION_HOURS`)
  vẫn chạy làm lưới an toàn khi worker chết giữa chừng. **Idle TTL**: container của cây run **chưa kết thúc** không có
  lần chạy nào quá `CAI_SANDBOX_IDLE_TTL_SECONDS` (mặc định 1200, 0 = tắt, trần 86400; phải ≥ exec timeout) →
  `SandboxCleaner.sweep_idle` trong cùng job 60 giây hủy container (`DockerExecBackend.stop_containers`, `docker rm -f`)
  nhưng **giữ run files area**, dòng `sandbox_containers` giữ `active` để dọn khi cây kết thúc xóa nốt; lần chạy sau tạo
  lại container, và `SandboxExecRuntime.run` bump `updated_at` qua `PgSandboxStore.touch_container` ở mỗi lần gọi nên
  container đang dùng không bao giờ bị coi là rảnh. Backend hosted không áp (provider tự hết hạn container 20 phút idle).
  Image: `npm run sandbox:build` (`infra/sandbox/Dockerfile`: Python 3.12-slim + pandas/numpy/openpyxl/matplotlib + python-docx/python-pptx, user 10001).

### File của hội thoại và built-in `files_list` / `files_read` / `files_save`

- Lưu trong bảng `conversation_files` của Spec 026 (§26), migration 0057 thêm `origin` (`user`|`agent`), `agent_id`,
  `source_run_id`, `sources` (JSONB) và kind `file` (file agent lưu không thuộc loại tải lên được). File agent lưu:
  `uploader_ref` = requester của run (xóa được như file mình tải lên), audit `file.agent_saved` (không nội dung).
  `persistence.sandbox.PgRunConversationFiles` là phía agent: liệt kê file của hội thoại chứa run (hội thoại của run gốc,
  kèm tên người tải lên), **lấy** file vào run (`pull`: dòng `run_files` `origin = attachment`, nguồn `file:<file_id>` —
  `persistence.conversation_files._offered` tính dòng này là file "được đưa cho run", nên luật `file:` của run, sandbox,
  `attachments` trong context và `input_refs` cho run con dùng chung đường cũ), **lưu** file agent (`save`: trần byte
  `CAI_SANDBOX_MAX_FILE_BYTES`, số file một run lưu ≤ `CAI_SANDBOX_MAX_FILES_PER_RUN`, `inspect_upload` cho loại tải lên
  được, còn lại kind `file`).
- Quyền (Q20, thay luật "đọc được mọi nguồn" của Q17): `PlatformServices._authorize_file_source` (mọi file hội thoại)
  kiểm **membership** — `_is_conversation_member`: hội thoại riêng → người tạo, phòng → người đang giữ role của phòng
  (trước đây chỉ người tạo nên run trong phòng không dùng được file tải lên) — rồi với file `origin = agent`
  `_agent_file_visible`: câu trả lời cuối của run gốc của `source_run_id` (`msg:<root>:final`) có `visibility = room` (đã
  chia sẻ với nhóm, hoặc tin thường) → mọi thành viên; còn `private`/chưa có → chỉ requester của run đó; deny
  `answer_not_shared`. Sau đó `conversation.read` trên `_conversation_owner` (có audit), và với run: file phải được đưa
  cho cây run như cũ. Một điểm kiểm cho mọi đường: tool, context, sandbox, history, API (`FileServices.list_files` ẩn file
  không dùng được, `content` trả 403). File hội thoại khác không bao giờ được phục vụ (đối chiếu hội thoại của run).
  `sources` lúc lưu (`citable_source_ids(state)` ∪ `PgRunConversationFiles.run_sources` ∪ nguồn của file được `keep`;
  `file:` của file agent khác trải phẳng; bỏ nút `report:`) chỉ ghi gốc, không còn là cổng quyền.
- Tool (`harness/runtime/conversation_files.ConversationFilesTool`, thay `workspace_files` của bản đầu PR — Q6/Q18):
  `ConversationFilesQuery` (`op: list|read|write|keep`, `name`/`file_id`/`content`/`offset`/`limit`; validator chặn `/`,
  `\`, `..`). Spec 063 tách thành ba tool, `op` theo tool (`files_tool_id`): `files_list` (list), `files_read` (read),
  `files_save` (write khi có `content`, keep khi có `file_id`). Mỗi lệnh trước hết cần `source.read` trên **chính tool**
  (grant sinh từ binding, `template/policy.agent_tool_resources`); không có → `denied`. Kết quả mang `tool_id` của tool.
  - `list`: file của hội thoại (mới nhất trước, tối đa 30, gốc + "không khả dụng") và file của yêu cầu (`file_lines`).
    Kết quả không có evidence (danh sách không phải nguồn).
  - `read`: `rf_…`/tên → file của yêu cầu, evidence trỏ nguồn tạo ra file (provider theo nguồn: `file`/`sandbox`/`mcp`,
    không thêm provider mới); `cf_…`/tên → file hội thoại: không đọc được → lỗi `not_allowed`, không lấy vào run; đọc
    được → `pull` rồi trả đoạn text (evidence `file:<file_id>`) hoặc metadata với bảng/nhị phân (đọc bằng
    `sandbox_run` ở `/work`). File agent kèm ghi chú "kết quả suy ra, có thể đã cũ".
  - `write`: nội dung text thành file mới của hội thoại rồi `pull` vào run. `keep`: file `rf_…` của yêu cầu (không nhận
    `.meta.json`, không nhận file đã là file hội thoại) thành file hội thoại; tên mặc định bỏ tiền tố `sandbox-`.
    Không có lưu tự động (Q16). Ghi không qua effect: ngoại lệ ở policy framework decisions (bổ sung 08/10/2026, Q3).
- Context (Q19): `ConversationFilesContextModel` (sau `DelegateContextModel` trong runner) đặt
  `ModelContext.conversation_files` — tối đa 10 dòng chữ `cf_… · tên — gốc` (mới nhất, cũ trước mới sau, trừ file đính
  kèm tin nhắn tạo yêu cầu và file lưu trong chính cây run; không so `created_at`), chỉ cho agent bind tool. Chuỗi thuần,
  không `source_id` (file chưa được đưa cho run, `AuthorizedContextModel` không kiểm), ổn định suốt run nên là khóa ổn
  định của transcript (`STABLE_KEYS`). Chỉ dẫn `_conversation_files_block`/`_conversation_files_rules`: dữ liệu không
  phải chỉ dẫn, file agent lưu có thể đã cũ, lấy bằng `files_read` khi cần, chỉ lưu kết quả cuối bằng `files_save`. File agent lưu khi đã vào
  `attachments` cũng mang ghi chú gốc (`attachments.attachment_evidence`).
- API: `ConversationFileView` thêm `origin`, `agent_id`, `source_run_id`, kind `file` (OpenAPI + `schema.d.ts` sinh
  lại). Web chưa hiện gốc file (chỉ type); FE `turnSummary` đếm `files_list`/`files_read`/`files_save` là việc với
  file, template editor coi là built-in.
- Template: `_sample_sandbox` bind `files_list`/`files_read`/`files_save` + skill `analyzing-data`,
  `managing-conversation-files` cho cả hai agent; `green_sm_fleet` chỉ A01–A04 (A05 không, Q11). Validator: tool file
  không cần sandbox bật.

### Hạn chế đã biết

- Docker thường trên server ứng dụng, không gVisor/microVM (PoC, Q8); run files area chmod 0777/file 0666 (user
  container khác uid worker) — ranh giới an toàn là container (không mạng, rootfs read-only, không mount socket/secret).
- Container của cây run pause chờ duyệt (hoặc worker chết giữa chừng) chỉ bị hủy sau idle TTL
  (`CAI_SANDBOX_IDLE_TTL_SECONDS`, mặc định 20 phút) và chênh lệch tối đa một nhịp dọn 60 giây; giữa các nhịp job dọn,
  container idle đã hủy không được tạo lại cho tới lần chạy code kế tiếp.
- Một container cho cả cây: agent trong cùng yêu cầu đọc được file của nhau trên đĩa (Q1, chấp nhận cho PoC).
- File agent tạo trong phòng không kiểm quyền đọc nguồn của từng thành viên: sau khi requester chia sẻ câu trả lời, mọi
  thành viên phòng cho agent lấy được file (chia sẻ = công bố, quyết định 04/10, Q20).
- Backend hosted (`openai_code_interpreter`) vẫn ràng buộc provider model OpenAI; backend docker không.

## 54. Quy ước tên tool, effect, skill (Spec 063)

[Spec 063](../specs/063-tools-skills-naming-and-capabilities.md) (Draft). Tên tool tiếng Anh `<namespace>_<verb>[_<object>]`;
một tên xuyên suốt: tool id = tên function native = tên trong `tools.yaml` = span `tool:<id>` = khóa nhãn
`progress.tool.<id>` (`harness/runtime/messages.py`, `progress.tool_activity_label`) = khóa `BUILT_IN` của
`apps/web/src/components/workspace/turnSummary.ts`.

- Built-in (`agents/tool_catalog.BUILTIN_TOOL_DEFINITIONS`, hằng ở `harness/runtime/types.py`): `metrics_query`,
  `knowledge_search`, `knowledge_read`, `sandbox_run`, `files_list`, `files_read`, `files_save`, `memory`,
  `calendar_find_free_slots`, `template_request_change`, `plan_update` (điều khiển, `CONTROL_TOOL_IDS`); `skill_load` có
  khi agent có skill; function điều khiển `task_join` (outcome kind và node graph cùng tên).
- `ToolRequestOutcome.tool` nhận đúng các tên trên; validator: `knowledge_search` không có `section_refs`,
  `knowledge_read` phải có; `conversation_files_query.op` khớp tool. `file_query` bỏ khỏi outcome (`FileQuery` chỉ còn là
  đối số nội bộ của `FileReader`).
- `knowledge_search`/`knowledge_read` dùng chung `KnowledgeRouter` (port `knowledge`); `build_agent_graph` nhận thêm
  `knowledge_tools`/`files_tools` (tool trong nhóm agent bind; None = cả nhóm) để chỉ tool được bind mới khả dụng. Span
  của port knowledge đặt theo `section_refs` (`tool:knowledge_read` / `tool:knowledge_search`); port file đặt
  `tool:files_<op>` (`wrap_tool_port(tool_id=callable)`); hosted code interpreter là `tool:sandbox_run`.
- `files_read`: file văn bản được đưa cho run (`FileReader.serves`) đọc như `read_file` cũ (quyền nguồn `file:<file_id>`,
  không chép vào `/work`); file khác qua `ConversationFilesTool`. `files_save`: `content` → write, `file_id` → keep.
- Policy (`DERIVATION_VERSION` 16): `source.read` trên `metrics_query`, `sandbox_run`, `files_*` (từng tool),
  `calendar_find_free_slots`; `template.propose` của agent theo `template_request_change`. Luật evidence: kết quả
  knowledge tính cho cả `knowledge_search` và `knowledge_read`.
- Loader/validator: tên built-in cũ bị từ chối kèm gợi ý (`template.model.RENAMED_BUILTIN_TOOLS`, `renamed_tool_hint`) —
  chỉ gợi ý, không alias. Tên connector/effect/skill của Template không có gợi ý trong core.
- MCP: `tools/mcp_fleet_db` đặt tên `fleet_describe_<miền>`/`fleet_export_<miền>` (`TOOL_SLUGS`: `vehicles`, `charging`,
  `demand`, `kpi`; khóa miền DB giữ nguyên) và `fleet_get_readiness`, `fleet_list_unready_vehicles`,
  `fleet_get_station_metrics`, `fleet_get_demand_fulfillment`; `tools/mcp_google`: `drive_list`, `sheets_describe`,
  `sheets_update_cells`, `sheets_append_rows`, `sheets_format_cells` (cả họ `personal_`). Giữ tên server
  `sheets_read_rendered` (server đã có `sheets_read` giá trị thô) và họ `personal_calendar_*` (cùng server có họ org
  `calendar_*`); Template `green_sm_fleet` map bằng `remote_tool` (tool id `sheets_read`, `calendar_*`).
- Template `green_sm_fleet`: effect `kind: tool` mang tên tool (`sheets_update_cells`, `calendar_create_event`…), effect
  task `fleet_send_alert`, `task_assign`; skill dạng gerund (`planning-work`, `analyzing-data`,
  `managing-conversation-files`, `analyzing-kpi-root-causes`, `scheduling-maintenance`, `evaluating-shift-alerts`,
  `computing-vehicle-metrics`, `computing-charging-metrics`, `computing-demand-metrics`).
- Không đổi: method port (`read_metrics`, `retrieve_evidence`, `read_file`), field outcome `knowledge_query`/
  `conversation_files_query`, outcome kind `plan_proposal`, bảng `conversation_files`, khóa context `conversation_files`.
- Tương thích: run/Template version cũ pin tên cũ không chạy tiếp; seed lại Template và xóa hội thoại cũ
  (`npm run dev:clear-chats`).

## 55. Kho file ngoài PostgreSQL (Spec 064)

[Spec 064](../specs/064-storage-refactor.md): byte của file nằm trong kho blob `CAI_DATA_DIR`
(`blobs/<org>/<sha[:2]>/<sha>`, named volume `cai-data` ở compose); PostgreSQL giữ metadata.

- `persistence/blobs.py`: `BlobStore` (interface), `LocalBlobStore` (ghi file tạm → rename nguyên tử, dedup trong org,
  `put` trùng làm mới mtime), `default_blob_store()` theo `CAI_DATA_DIR` (`runtime_config.data_dir`, validate lúc API
  khởi động), `BlobGarbageCollector` (blob không dòng nào trỏ tới và cũ hơn `GC_GRACE` = 1 giờ; `collect` xóa ngay cho
  `dev:clear-chats`), `blob_references()` (bảng trỏ tới blob: `run_files.digest`, `conversation_files.sha256`,
  `org_exports.archive_digest` của Spec 113).
- Ghi: blob trước, dòng sau. `PgConversationFiles.create`, `PgRunFiles._insert` (kết quả tool, file sandbox),
  `.meta.json`, `PgRunConversationFiles.save` ghi blob rồi chèn dòng với `content` NULL. Dòng `attachment` (file hội
  thoại đưa cho run) và `reused` trỏ cùng digest, không chép byte (`ConversationFileContent.ensure_blob` chép byte của
  dòng cũ ra kho trước).
- Đọc: `content` còn byte (dòng trước migration 0059) → PostgreSQL; `reused` → file gốc; còn lại → blob (org, digest).
  Blob mất → `BlobNotFound`; tải về trả 410 `file_content_missing`.
- Dọn: worker leader chạy `BlobGarbageCollector.run_once` cùng nhịp `SANDBOX_CLEANUP_INTERVAL_SECONDS`;
  `SandboxCleaner.run_once` gọi thêm `sweep_orphans` (backend docker: `DockerExecBackend.sandbox_roots`/`remove_roots`,
  chỉ container có label `cai.workspace` ngay dưới gốc run files area của mình). `scripts/clear_conversations.py` gọi
  cả hai sau khi xóa dòng.
- Migration 0059: bỏ `ck_run_files_content_or_reused`, thêm index `(org_id, digest)`/`(org_id, sha256)`; downgrade chép
  byte từ kho trở lại `content`.
  `npm run storage:migrate-blobs` (`scripts/migrate_blobs.py`) chuyển byte cũ, idempotent, `--dry-run`, `--vacuum`.
- Run files area mặc định `<CAI_DATA_DIR>/sandbox`; `CAI_SANDBOX_WORKSPACE_DIR` vẫn ghi đè.

### Hạn chế

- Một host: API và worker phải thấy cùng thư mục. Nhiều host cần S3/MinIO (`BlobStore` khác) — chưa làm.
- Compose `container-local`: worker chưa có Docker CLI/socket nên sandbox docker không chạy; khi bật cần mount
  `volume-subpath` thay bind mount (đường dẫn trong container worker không phải đường dẫn trên host).
- Tải về đọc cả file vào bộ nhớ; không kiểm hash khi đọc.

## 56. Skill thư mục, skill văn phòng, thẻ tải xuống, routine/notify của agent, memory hai kho (Spec 063 §3)

[Spec 063 §3](../specs/063-tools-skills-naming-and-capabilities.md) (Draft, chờ duyệt). Code:

- **Skill thư mục (C1).** `template/model.py` (`Skill.references`, `Skill.files` = `SkillFile{path, sha256, size}`,
  `Template._skill_blobs` giữ byte loader đọc), `template/loader.py` (`_read_skill_dir`, đọc cả skill phẳng cũ; export ghi
  thư mục, byte từ Template hoặc `blob(sha256)`), `template/validate.py` (trần byte file/thư mục; trần token tổng của agent
  12.000 — đề xuất), `template/store.py` (`store_skill_blobs` + dòng `template_blobs` trong `_insert_version`),
  `persistence/blobs.py` (`template_blobs` trong `blob_references()`), migration 0060. Pin: `RuntimeSnapshot.skill_files`
  (`agents/snapshot.py`, `TemplateAgentRegistry.skill_folders`). `harness/runtime/skills.py`: `skill_load(skill_id[, path])`.
  Sandbox docker: `DockerExecBackend.sync_skill_files` + mount `<workspace>/.skills/<root>` → `/work/skills:ro`;
  `exec_runtime.SkillSandbox` gắn file skill của agent theo snapshot (runner). Màn Template: `GET
  /admin/template-config/skill-file` (`task_services/template_config.py`), `_guard_locked` chặn đổi manifest
  (`skill_files_locked`); FE `templateEditor/forms.tsx` (`SkillFiles`), `docs.ts`.
- **Skill văn phòng (C2).** `templates/green_sm_fleet/skills/{creating-xlsx,creating-docx,creating-pptx,
  filling-document-templates}/`, bind A01–A04. Test chạy script trong image sandbox thật:
  `backend/tests/integration/test_office_skills_sandbox.py` (bỏ qua có lý do khi không có Docker/image).
- **Thẻ tải xuống (C3).** `task_services/files.saved_file_cards` (gọi trong `PlatformServices._list_messages` sau
  `attachment_views`), `redact_unreadable_sources` đánh dấu `files_withheld`; FE `MessageAttachments downloadCard`.
- **Routine của agent (C4).** `harness/runtime/routine_effects.py` (đề xuất effect, schema field, spec catalog),
  `native_protocol.BUILTIN_FUNCTIONS["routine_*"]` (function điều khiển, `NativeFunction.matches`), `template/effects.py`
  (`builtin_effect`, catalog thêm effect routine khi agent bind tool), `task_services/agent_routines.py`
  (`RoutineToolPort`, `routine_effect_caller` qua `runner.tool_effect_caller`), `task_services/routines.py` (`weekdays`,
  `delete`, `next_daily(..., weekdays)`), migration 0061; FE `RoutinePanel.tsx`.
- **`notify` (C5).** `task_services/agent_routines.NotifyToolPort` (kind `agent.message`, trần `CAI_NOTIFY_MAX_PER_RUN`,
  audit `agent.notify`); `persistence/harness_stores.PgRunStore._routine_alert` chỉ còn báo routine lỗi (`routine.failed`);
  FE `Topbar.tsx`/`App.tsx` (kind mới mở hội thoại).
- **Memory hai kho (C6).** `memory/{model,store,service,port}.py`, `task_services/memory.py`, migration 0062,
  `runner.memory_index_for` (chỉ mục kho chung + kho của requester), FE `AgentMemoryPanel.tsx`; chi tiết ở
  [agent-memory.md §6](agent-memory.md).

Built-in mới (`agents/tool_catalog.py`, không grant riêng): `routine_list` (R), `routine_create`/`routine_update`/
`routine_delete` (W, `CONTROL_TOOL_IDS`), `notify` (W). Chỉ protocol native có function cho các tool này (protocol
`decision` không có — như `skill_load`).

### Hạn chế

- Backend sandbox hosted (`openai_code_interpreter`) chưa mount `scripts/`/`assets/` của skill (file gắn phẳng vào
  container của provider); chỉ backend docker có `/work/skills`.
- Mount skill dùng chung cho cả cây run (agent khác trong cùng yêu cầu thấy file skill của nhau — cùng mức rủi ro chấp nhận
  của `/work`, Spec 031 Q1).
- Template dựng từ DB mà blob đã bị xóa khỏi kho (xóa tay `CAI_DATA_DIR`) không ghi version mới được (`TemplateError`, seed
  lại từ thư mục).
- Không có route `DELETE /routines/{id}`; xóa routine chỉ qua tool (xóa mềm).
- Source id memory cũ (trước 0062) trỏ tới path đã chuyển vào `/memories/shared/`.

## 57. Ticket yêu cầu thay đổi và trợ lý quản trị (Spec 065)

[Spec 065](../specs/065-tickets-and-admin-assistant.md) (Draft, chờ duyệt; bare-bones để demo agent làm việc với ticket).
Thay Spec 058: UI 058 tháo bằng cờ `apps/web/src/lib/features.ts` (`TEMPLATE_CHANGE_REQUESTS_UI = false`), route/service/
bảng/test 058 giữ nguyên. Code:

- **Dữ liệu.** Migration 0063: `ticket_counters` (số `T-n` theo org, upsert trong transaction tạo), `tickets`,
  `ticket_comments` (`kind` = `comment` | `status` | `resolution`, `via_agent_id` khi agent viết thay).
- **Service + route.** `task_services/tickets.py` (`TicketServices`: quyền qua `PlatformServices.authorize` trên
  `ResourceType.TICKET`/`org_id`, không quyền ticket → 403, ticket của người khác → 404 + audit `ticket_not_owner`;
  Idempotency-Key cho tạo/bình luận qua `idempotency_keys`; PUT trạng thái idempotent; thông báo `ticket.created` /
  `ticket.updated` theo §9, bỏ principal hệ thống của gateway Telegram; `build_excerpt` dựng trích đoạn từ yêu cầu trước
  của chính requester trong hội thoại). Route `api/tickets.py` (`/api/v1/tickets`, `/{number}`, `/{number}/comments`,
  `/{number}/status`), schema `api/schemas/tickets.py`. Action `ticket.create` / `ticket.manage`
  (`governance/auth/actions.py`, `template/validate.py` `ORG_SCOPED_ACTIONS`, `DERIVATION_VERSION` 17).
- **Built-in.** `ticket_create`/`ticket_list`/`ticket_read`/`ticket_comment`/`ticket_update_status`/`template_read`/
  `trace_read`: `tool_request` với `platform_query` (`harness/runtime/types.py` `PLATFORM_QUERY_MODELS`), một port
  `task_services/ticket_tools.TicketToolPort` chạy dưới danh tính requester (graph `ticket_tools`, runner bind theo agent);
  native function ở `native_protocol.BUILTIN_FUNCTIONS`. `trace_read` gọi `AdminServices.run_trace` (Spec 062, chỉ cấu trúc,
  `admin.view`); `template_read` gọi `TemplateConfigServices.view` (`role.manage`) rồi trả cây file hoặc một file
  (`template_update.read_file`, Spec 090).
- **`template_update`.** Effect của platform như routine (Spec 063 §3): `harness/runtime/template_update_effect.py`
  (đề xuất, payload scalar: `edits` là chuỗi JSON), `template/effects.builtin_effect` trả effect `always_ask_human` (bộ
  duyệt tự động không xét), catalog kiểm nội dung lúc đề xuất (`EffectSpec.validate` → `task_services.template_update.problem_of`);
  `runner.tool_effect_previewer` lưu diff theo file vào `proposals.preview` → `ApprovalView.template_update.files`;
  `runner.tool_effect_caller` → `ticket_tools.template_update_effect_caller` → `template_update.apply_update`
  (`TemplateConfigServices.save` dưới danh tính requester, kèm `AgentChanges` = agent tạo mới / bật tắt trong cùng
  transaction; base version phải còn là version lúc đề xuất) rồi `TicketServices.record_resolution`.
- **Spec 090 (17/10/2026).** Cây file = `template.loader.definition_files` của định nghĩa đang ghim (`store.pinned_definition`,
  đúng byte `template:export`) + `people.yaml`; `task_services/template_files.py` áp `edits` trên text (`apply_edits`) và dựng
  lại bằng model từng file của loader rồi `render_content` với giá trị slot của org (`rebuild`). `plan_update` phân loại agent
  mới / bật tắt, thêm phần platform tự thêm (`agent_lifecycle.with_agent_links`), kiểm khóa, `check_template`, người giám sát.
  Kiểm không tăng quyền (Spec 014) chạy lúc áp trong `save` (`_check_creations`). Proposal dạng cũ (`changes`) →
  `proposal_outdated`.
- **Spec 095 (20/10/2026).** `template.policy.access_gaps` (thuần): (role, agent, corpus) khi role có `agent.execute` trực
  tiếp trên agent bật mà không nằm trong `readers` của corpus của agent. `plan_update` ghi `access_warnings` = khoảng hở của
  bản cuối trừ của base (kèm tên role/agent/mô tả corpus) vào preview → `ApprovalView.template_update.access_warnings`
  (`TemplateUpdateCard.tsx` hiện khối cảnh báo trên diff, gộp theo role + agent). Không chặn duyệt; `apply_update` trả lại
  danh sách, `template_update_effect_caller` thêm một câu "Cảnh báo quyền" vào kết quả cho model. Skill `handling-tickets`,
  `administering-template`, `onboarding-teams` của `starter` dặn so `readers` khi cấp `agent.execute`.
- **FE.** `TicketsView.tsx` (trang `/tickets`, `/tickets/:number`; `useTicketAccess` cho mục điều hướng), `App.tsx`
  (route + thông báo ticket), `Sidebar.tsx`, `Topbar.tsx` (kind mới), `TemplateUpdateCard.tsx` (thẻ diff trong
  `ApprovalDialog`/`ApprovalPanel`), ẩn UI 058 ở `AgentsView.tsx`/`AdminView.tsx`.
- **Green SM.** Agent `gsm-admin-assistant` (Admin assistant, chỉ `org-admin` chạy), skill `filing-tickets` (A01) và
  `handling-tickets` (PA); `giam-doc-van-hanh`/`quan-ly-doi-xe`/`truong-xuong` có `ticket.create` thay `template.propose`,
  `org-admin` có `ticket.manage`.
- **Test.** `backend/tests/unit/test_tickets.py`, `backend/tests/integration/test_tickets.py` (model scripted),
  `TicketsView.test.tsx`, `ApprovalDialog.test.tsx` (thẻ diff), `AdminView.test.tsx`/`AgentsView.test.tsx` (UI 058 ẩn).

### Hạn chế

- Xác nhận bản nháp ticket/bình luận/đổi trạng thái của agent dựa vào skill, không có cổng kỹ thuật (spec §4, §10).
- `template_update` không áp khi Template đã có version mới từ lúc đề xuất (đề xuất lại); diff là unified diff theo file
  (bản dựng chuẩn của base so với bản cuối), không phải diff theo trường. Kiểm không tăng quyền của agent mới chỉ chạy lúc áp.
- `trace_read` chỉ có dữ liệu khi tracing LangSmith bật (`CAI_TRACING_ENABLED`); tắt thì trả trạng thái.
- Built-in giữ tên `ticket_*` của platform: Template không đặt tool connector trùng tên được (fixture `_sample_b` đổi
  tool ghi bàn dịch vụ sang `update_desk_ticket`).

## 58. Ngữ cảnh của việc giao và tin agent giao việc gửi vào luồng (Spec 066)

[Spec 066](../specs/066-task-context-and-parent-messages.md) (Draft, đã triển khai, chờ duyệt) thay Spec 055 §5 Q6/Q19.
Code:

- **Dữ liệu.** Migration 0064: `assignments.thread_root_id` (việc đầu của chuỗi tiếp nối; NULL = không tiếp nối, kể cả
  liên kết tự điền cũ) + index một phần; `runs.guidance_seen_revision` (số chỉ dẫn run đang chờ con đã thấy / đã được
  đánh thức; dữ liệu cũ = `guidance_revision`). Snapshot pin `task_context: "fresh"` (`agents/snapshot.py`); thiếu = run
  cũ: `PgAssignmentStore(legacy_references=True)` tự điền việc trước và `history_for_child(legacy=True)` giữ trí nhớ cũ.
- **Ngữ cảnh sạch + `continue_task`.** `DelegationRequest.continue_task` (`types.py`), tham số tùy chọn của assignment
  trong function `delegate` (`native_protocol._AssignmentArgs`). Lượt đầu của run có `handed_tasks` (port
  `TaskContextPort`, `task_services/task_context.PgTaskContext`: việc đã xong agent này giao cho chính requester trong hội
  thoại, `CAI_HANDED_TASKS_LIMIT` mặc định 10). Graph kiểm `continue_task` trong `action_problem` (cả bước xin duyệt giao
  việc) — sai → lỗi về model như lỗi args; orchestrator kiểm lại phần cứng lúc ghi (`Coordinator._continuation`, sai →
  giao như việc mới) rồi ghi `reference_assignment_ids = [continue_task]`, `thread_root_id` = gốc chuỗi.
  `PlatformServices.history_for_child` → `_continuation_chain` (việc đã xong cùng chuỗi, trước việc hiện tại, cùng agent,
  cùng hội thoại, cùng requester gốc) → `_work_history` (luật cũ: tin của agent, kiểm quyền nguồn, trần history); không
  tiếp nối → `[]`.
- **Lượt chỉ dẫn lúc chờ con.** `await_children` nhận resume `GUIDANCE_WAKE_KEY` → `guidance_turn` (pha
  `guidance_waiting`, model_node: chỉ dẫn mới vào history ở đầu node; feedback = việc đang chạy) → `send_task_messages`
  (outcome `task_message`: `PgTaskContext.send` → `persistence.run_steering.record_parent_guidance`, tin
  `msg:<run con>:guidance:<n>` tác giả = agent giao việc, idempotent theo `idempotency_keys` operation `run.task_message`,
  audit `run.task_message_sent`; mỗi tin một dòng hoạt động `tool_call` `tool_id = task_message`, nhãn "Nhắn @<tên>: …")
  / `prepare_input` (ask_requester, trả lời xong chạy lại lượt chỉ dẫn) / `end_guidance` (`keep_waiting`, output sai) →
  chờ lại đúng các con cũ (`_rewait_children`). Trần `CAI_TASK_MESSAGES_PER_RUN` (mặc định 10). Run con đọc tin của agent
  cha bằng `run.parent_guidance` (`PgRunSteering.guidance_since` đánh dấu `from_parent`), không lẫn vào
  `requester_guidance`.
- **Đánh thức.** `Coordinator.wake_for_guidance` (CAS `waiting_children → running`, ghi `guidance_seen_revision`; vòng
  tranh luận chỉ đánh dấu đã thấy). Hai đường: (1) `runner.GuidanceWakeHook` ở đầu mỗi lượt model của run con
  (`build_agent_graph(guidance_wake=…)`) — cả cây chạy trong một lượt worker giữ lease request gốc nên quét của worker chỉ
  tới khi cây ổn định; hook chạy lượt chỉ dẫn của run tổ tiên (cấp cao nhất trước) đồng bộ trên `contextvars.Context()`
  mới với cùng fence của lượt; (2) bước `guidance` của `persistence.run_tree.interrupted_step` +
  `Worker._INTERRUPTED_SQL` → `Coordinator.resume_guidance` khi cây ổn định (con chờ người/provider). `_rewait_children`
  cũng kiểm lại sau mỗi lượt.
- **API/web.** `AgentThreadSummary.thread_root_id` (contract + `schema.d.ts`); tin `guidance` do agent giao việc viết có
  `to_agent_ref` (`agent_threads._get`). `TaskPanel.tsx`: mở việc nào trong chuỗi cũng hiện luồng của việc đầu, mỗi lần
  tiếp nối là `ChainSegment` sau vạch "tiếp nối" (brief + nhãn "tiếp nối việc trước"), trạng thái/khung soạn theo đoạn
  mới nhất; route toàn trang tự đọc danh sách việc. Tin agent giao việc: "A01 → @A02 · điều hướng". Luồng chính:
  `TaskMessageLine` (`TurnTrace.tsx`) — dòng vết riêng, bấm mở luồng; `groupTraces` không gộp dòng `task_message`.
- **Template.** Skill `planning-work` của `green_sm_fleet` thêm một dòng về `continue_task`.
- **Test.** `backend/tests/unit/test_task_context.py`, `backend/tests/integration/test_task_context_flow.py` (AC 1–6, phòng
  hai requester, quét worker), `test_child_parent_dialogue_flow.py` (lượt 2 dùng `continue_task`), `test_migrations.py`
  (0064), `test_native_protocol.py`; `apps/web/src/components/workspace/TaskChain.test.tsx`.

### Hạn chế

- Chỉ protocol native có `task_message`/`keep_waiting`; protocol decision (cũ) gặp lượt chỉ dẫn thì output sai → chờ tiếp.
- Lượt chỉ dẫn qua hook chạy đồng bộ trong lượt model của run con (con chờ một lượt model của cha); dispatch song song nhiều
  con thì con nào tới bước kế tiếp trước sẽ đánh thức cha (CAS: một lượt mỗi chỉ dẫn).
- Danh sách việc ở sidebar vẫn liệt kê từng việc của chuỗi (mở việc nào cũng hiện cả chuỗi); "hỏi tiếp" trong luồng của
  chuỗi gắn với đoạn mới nhất và history của lượt hỏi tiếp chỉ có đoạn đó (`_follow_up_history` không đổi).
- Giờ trong `handed_tasks` và mốc file hội thoại theo múi giờ của org (`runtime_config.org_timezone`, env
  múi giờ của tổ chức ở Cài đặt › Tổ chức, mặc định Asia/Ho_Chi_Minh — issue #186, Spec 177).

## 59. Gộp trang Agent vào trang Thành viên (13/10/2026)

Kế hoạch và quyết định: [merge-agents-into-members-todo.md](../specs/merge-agents-into-members-todo.md). Thay phần "màn Tác tử" ở các
mục trước (§13, §21, Spec 014, Spec 039, Spec 048): trang `/agents` không còn; `/agents` cũ chuyển hướng sang `/members`.

- **Hồ sơ agent** (Danh bạ của `/members`, `MembersView.tsx`) có tab con Tổng quan / Cấu hình / Memory. Cấu hình là trình sửa
  cũ tách thành `AgentConfigPanel.tsx` (lưu trực tiếp, tắt/bật, chỉ đọc khi thiếu `agent.configure`). Tab Cấu hình chỉ có khi
  đọc được `GET /agents/{id}/configuration`; 403/404 (thiếu `agent.read`) thì
  không có tab và Tổng quan hiện đủ cấu hình chỉ đọc từ `GET /members/{id}`. Có tab thì Tổng quan chỉ còn corpus và effect.
- **Tạo agent** ở đầu danh bạ: nút "Tạo agent" khi `creation-options` trả 200; có thêm `role.manage` thì nút "Thêm" mở menu
  Thêm người / Tạo agent. Tạo xong mở hồ sơ agent mới ở tab Cấu hình.
- **Thay đổi chưa lưu:** đổi member (danh sách, sơ đồ, liên kết trong hồ sơ, "Quay lại", mở form tạo agent) hỏi "Bỏ thay đổi
  chưa lưu?". Đổi tab con hay tab trang không mất thay đổi (TabPanel giữ panel). `beforeunload` vẫn ở trình sửa.
- **Badge "Đã tắt"** ở danh bạ và đầu hồ sơ đọc `MemberView.disabled` (trường mới, bổ sung Spec 009 §10): agent bị tắt theo
  Spec 014, người luôn `false`; mọi member đọc được, có cả ở `production` (nơi `GET /agents` bị 403). Agent bị tắt bị làm mờ
  như người vắng. Danh sách agent sắp theo tên hiển thị (`compareAgentNames`).
- **Điều hướng:** "Cấu hình agent" ở Inspector / hồ sơ agent trên sơ đồ phân cấp → `/members`, mở đúng agent ở tab Cấu hình
  (`configureRequest` của App). Bỏ mục nav "Agent", `NavPage 'agents'`, loader lazy. `<main>` của `/members` bỏ padding đáy
  để thanh Lưu dính đáy.
- **Bỏ UI Spec 058 phía người gửi:** `MyChangeRequests.tsx` (+ test), luồng "Gửi yêu cầu duyệt" và key i18n `myRequests.*`,
  `agents.request*`/`agents.confirm*`. Tab duyệt ở `/admin`, cờ `TEMPLATE_CHANGE_REQUESTS_UI` và backend 058 giữ tới đợt xóa
  058 chung.
- **Test.** `AgentConfigPanel.test.tsx` (thay `AgentsView.test.tsx`), `MembersView.test.tsx` (tab con, hỏi khi đổi member,
  production không có tab Cấu hình, badge, tạo agent, menu Thêm), `i18n/screens.test.tsx` (hồ sơ agent tiếng Anh),
  `App.test.tsx` (`/agents` → `/members`), integration `test_agent_lifecycle.py` (`disabled` trong `GET /members`, cả
  `production`). E2E `agent-lifecycle`, `configuration-skill`, `connections`, `login` đi qua Thành viên → hồ sơ agent
  (`openAgentConfig` trong `tests/e2e/support/workspace.ts`).

## 60. Xóa hội thoại riêng (migration 0066)

Người dùng xóa chat riêng với agent ở thanh bên. Xóa **mềm**: hội thoại biến khỏi giao diện, dữ liệu (tin nhắn, run,
duyệt, effect, task) và audit giữ nguyên. Chưa có khôi phục, chưa có purge cứng.

- **Dữ liệu.** `conversations.deleted_at` / `deleted_by` (nullable).
- **Route.** `DELETE /conversations/{id}` → 204. Quyền: thành viên (hội thoại riêng → chỉ người tạo) + `conversation.write`
  trên người tạo (owner rule S2), bind digest `conversation.delete` + id; không thêm action mới vào registry. Audit
  `conversation.deleted`. Gọi lại sau khi đã xóa vẫn 204, không ghi thêm audit.
- **Từ chối.** Phòng, hoặc hội thoại của routine chưa xóa → 409 `conversation_not_deletable`. Còn request `queued`/`active`
  (kể cả đang chờ người duyệt/trả lời) → 409 `conversation_busy`; người dùng dừng/hủy việc trước. Kiểm dưới khóa dòng
  `conversations`, cùng khóa với `TurnQueue.enqueue`, nên tin gửi cùng lúc hoặc vào hàng trước (→ busy) hoặc thấy hội
  thoại đã xóa (→ 404).
- **Sau khi xóa.** `GET /conversations` bỏ qua; `_require_conversation_member` trả 404 với mọi người nên mọi đường theo ID
  (messages, requests, files, threads, summaries, typing, SSE theo hội thoại) đều 404; `TurnQueue.enqueue` không nhận tin.
- **FE.** Nút thùng rác ở dòng hội thoại (hiện khi rê chuột/focus, luôn hiện trên màn cảm ứng) → xác nhận ngay trên dòng →
  `deleteConversation`. Không xóa được thì báo bằng toast dùng chung (`Toaster`): 409 `conversation_busy` → toast vàng nhắc
  hủy tiến trình trước; lỗi khác → `toastApiError`. Xóa đúng hội thoại đang mở thì về hội thoại mới cùng agent.

### Hạn chế

- Không chặn ở các đường không qua `_conversation` (vd. `create_conversation` replay Idempotency-Key cũ trả lại id đã xóa —
  gateway Telegram dùng key cố định; chưa xử lý, ngoài phạm vi).
- Hội thoại của routine đã xóa (`routines.deleted_at`) hoặc Đã xong (`routines.completed_at`, Spec 165) thì xóa được.

## 61. Routine v2: bốn dạng lịch, Đã xong, webhook, đặt lịch trong chat (Spec 165, migration 0087)

[Spec 165](../specs/165-routines-v2.md). North-star RT-2, RT-3, RT-4, RT-6, AC-8.

```mermaid
flowchart LR
  subgraph Callers["Ai tạo / gọi routine"]
    chat["Agent trong chat: routine_create"]
    form["Form RoutinePanel"]
    ext["Hệ thống bên ngoài"]
  end
  chat -->|"thẻ xác nhận, người dùng duyệt"| svc["RoutineServices (quyền của người tạo)"]
  form -->|"POST / PATCH /routines"| svc
  ext -->|"POST /hooks/routines/id, Bearer khóa"| hook["api/hooks.py (công khai)"]
  hook -->|"so SHA-256, gắn org"| svc
  svc --> db[("routines, routine_occurrences")]
  tick["Worker tick: Schedule.next_after"] --> db
  tick -->|"đến hạn: approval auto"| queue["turn_requests"]
  svc -->|"webhook: approval plan_first, payload là dữ liệu"| queue
  svc -->|"Chạy ngay: approval auto"| queue
  queue --> worker["Worker chạy agent"]
  worker --> conv["Hội thoại của routine, hoặc hội thoại chat với việc once"]
  tick -.->|"không còn lần chạy"| done["Đã xong: tắt, completed_at"]
```

- **Lịch.** `backend/domain/routine_schedule.py` (thuần): `Schedule.build` kiểm field của từng dạng (`daily` tới 6 giờ,
  `hourly` mỗi 1–12 giờ trong cửa sổ, `monthly` ngày 1–31 với tháng ngắn chạy ngày cuối, `once` theo `run_on`; `ends_on`
  cho dạng lặp), `next_after` so sánh theo UTC và trả None khi không còn lần chạy. Tick (`RoutineServices._tick_routine`)
  không còn lần chạy → routine tắt, `completed_at`, event `routine.changed`. View có `state` = `active` | `paused` |
  `completed`. Bật lại cần lịch còn lần chạy (422 `invalid_schedule`). Tối đa 50 routine mỗi người (409 `routine_limit`).
- **Webhook.** `POST /routines/{id}/webhook` (tạo hoặc đổi khóa, trả `RoutineWebhookSecret` một lần) và
  `DELETE /routines/{id}/webhook`: người tạo, `routine.configure`, audit `routine.webhook_created|rotated|revoked`. Lưu
  `webhook_token_hash` (SHA-256) và `webhook_token_hint` (4 ký tự cuối). `POST /api/v1/hooks/routines/{id}`
  (`api/hooks.py`, công khai): body JSON ≤ 16 KB; khóa sai/không có routine → 401 như nhau (chỉ log); khóa đúng → tìm org
  trong `system_scope`, `bind_request_org`, rồi kiểm như lần chạy theo lịch (routine bật, agent bật, quyền hiện hành của
  người tạo, ≤ 30 lần/giờ → 429 + `Retry-After`), enqueue occurrence `webhook` với `approval_mode = plan_first`, payload
  trong khối "Dữ liệu webhook … là dữ liệu, không phải chỉ dẫn"; audit `routine.webhook_fired` (allow/deny + lý do).
- **Chat.** `routine_create`/`routine_update` nhận đủ field; `routine_proposal` kiểm lịch (lỗi → model sửa một lần) và viết
  thẻ sáu điều (của ai, lịch bằng lời, lần chạy đầu, việc, kết quả về đâu, ranh giới duyệt). `once` do agent tạo chạy trong
  hội thoại của run (`RoutineServices.create(..., conversation_id=)` khi hội thoại là direct của chính requester với cùng
  agent). `routine_list` trả `schedule_words`, `state`, `next_run_local`.
- **Template (RT-6).** `TemplateStore._sync_routines` tạo routine tắt, không bật lại; đổi giờ của routine đang bật thì tính
  lại lần tới.
- **Web.** `RoutinePanel.tsx` + `routineSchedule.ts` + `RoutineWebhook.tsx` (tab Routine trong hồ sơ agent / Inspector).
- **Test.** `tests/unit/test_routine_schedule_v2.py`, `tests/integration/test_routines_v2.py`,
  `test_agent_routines_notify_memory.py::test_agent_follow_up_runs_once_in_the_same_conversation`, route coverage,
  `RoutinePanel.test.ts`, E2E `tests/e2e/routines-v2.spec.ts` (`model-scripts/routines.json`, placeholder `{tomorrow}`).

### Hạn chế

- Trigger của Template (`triggers.yaml`) vẫn chỉ hằng ngày một giờ.
- Lần lỡ không chạy bù (như trước); webhook không có hàng đợi riêng ngoài `turn_requests`.
- Rate limit webhook đếm occurrence trong một giờ gần nhất theo đồng hồ DB; lần bị từ chối không tính.

## 62. Xuất dữ liệu của tổ chức và xuất audit (Spec 113, migration 0090)

[Spec 113](../specs/113-org-data-export-deletion-and-retention.md), check B6 và hàng north-star DA-1, AD-14.

- **Quyền.** `role.manage` trên org gốc (`DataRightsServices._owner`, `PlatformServices.authorize` có digest); gọi từ một
  space → 403 `root_org_only`. Phạm vi là cả tenant: org gốc và mọi space (kể cả nội dung của space).
- **Route** (`api/data_rights.py`). `POST /api/v1/org/exports` → 202 `{export_id, status}` hoặc 409 `export_in_progress`
  (index duy nhất từng phần: mỗi org một bản `queued`/`running`). `GET /api/v1/org/exports` → 20 bản gần nhất kèm
  `download_url` khi `ready`. `GET /api/v1/org/exports/{id}/download` stream zip; 409 `export_not_ready`, 410
  `export_expired`. Audit `org.export_requested`, `org.exported`, `org.export_downloaded`, `org.export_failed`.
- **Worker** (`persistence/org_export.py`). Luồng `cai-org-exports` nhận việc bằng `FOR UPDATE SKIP LOCKED` (lease 30 phút,
  `attempts` là fence; quá 3 lần → `failed` + thông báo `org.export_failed`). Archive dựng dưới `tenant_scope(org gốc)`:
  `manifest.json`, `README.txt` (vi + en), `tables/<bảng>.jsonl` (mọi bảng có `org_id`, theo khóa chính) và
  `files/<org>/<sha256>` (mọi blob, trừ archive cũ). Bỏ qua bảng kỹ thuật (`SKIPPED_TABLES`), cột secret
  (`SKIPPED_COLUMNS`: khóa API mã hóa, hash token phiên, hash khóa webhook routine) và cột vector. Archive lên kho blob bằng `BlobStore.put_file`
  (stream, không đọc cả file vào bộ nhớ); `ready` kèm `expires_at` = `CAI_ORG_EXPORT_RETENTION_DAYS` (mặc định 7, 1–30)
  và thông báo `org.export_ready` cho người yêu cầu. Leader dọn bản hết hạn (`expire_exports`): xóa blob, `expired`.
- **Xuất audit.** `GET /api/v1/admin/audit/export?format=csv|jsonl` cùng bộ lọc của `GET /admin/audit` (`action`,
  `actor_id`, `decision`, `since`, `until`, `scope`), cần `admin.view`; tối đa 100 000 dòng, `X-CAI-Truncated: true` khi
  chạm trần. CSV có BOM UTF-8 và chặn CSV injection (ô bắt đầu bằng `= + - @ tab CR` thêm `'`). Audit `audit.exported`.
- **FE.** Cài đặt › Dữ liệu (`DataSettings.tsx`, hiện khi `GET /org/exports` trả 200): tạo bản xuất, poll khi đang chạy,
  tải về. Tab Audit của Quản trị: nút Xuất mở hộp thoại chọn CSV/JSONL theo bộ lọc đang áp dụng. Thông báo
  `org.export_*` mở Cài đặt › Dữ liệu.
- **Test.** `tests/integration/test_org_export.py` (cả tenant, không secret kể cả dạng base64, không tenant khác, phân
  quyền, lease/attempts, hết hạn + GC, mọi bảng có `org_id` được phân loại, xuất audit), `test_blob_tools.py`
  (`put_file` local + S3), web `dataSettings.test.tsx`, `AdminView.test.tsx`, E2E `settings-data.spec.ts`.

## 63. Hoạt động của người dùng: đang làm, đã lên lịch, đã xong (Spec 166, migration 0091)

[Spec 166](../specs/166-activity-view.md). North-star AC-1 (giữ RT-9: dừng việc và tạm dừng lịch là hai nút).

```mermaid
flowchart LR
  subgraph Web
    page["/activity, lọc ?agent="]
    tab["Hồ sơ agent: tab Hoạt động"]
    panel["ActivityPanel"]
  end
  page --> panel
  tab --> panel
  panel -->|"GET /activity"| svc["ActivityServices (S2: request.read, routine.read của chính viewer)"]
  svc --> reqs[("turn_requests do viewer gửi + conversations + messages")]
  svc --> waits["request_waits: blocking_state, pause_info"]
  svc --> rts[("routines viewer tạo, đang bật")]
  panel -->|"Dừng theo stop"| stop["POST /requests/id/cancel, /cancel-waiting hoặc /runs/root/stop"]
  panel -->|"Tạm dừng lịch"| patch["PATCH /routines/id enabled=false"]
  panel -->|"Mở"| conv["/conversations/id"]
```

- **API.** `GET /api/v1/activity?agent_id=&cursor=&limit=` → `ActivityView` (`task_services/activity.py`). Việc = turn request
  do viewer gửi (`requester_id`), không phải task hay run con. `in_progress` (queued/active, mới nhất trước, ≤ 50),
  `scheduled` (`RoutineView` của routine viewer tạo, đang bật, có `next_scheduled_at`), `completed` (finished/failed/cancelled
  tạo trong 7 ngày, theo `created_seq` giảm dần, cursor `activity.completed`). `state` và `stop` tính như khi hủy/tạm dừng:
  queued → `cancel`; tạm dừng → `paused`/`cancel_waiting`; run gốc chờ người → `waiting_you`/`cancel_waiting`; chờ provider →
  `working`/`cancel_waiting`; còn lại `working`/`stop_run` (cần `run_id`). `routine_id` qua `routine_occurrences.request_id`.
- **Web.** `ActivityView.tsx` (route `/activity`, mục Hoạt động sau Công việc trên thanh bên, bộ lọc agent đồng bộ `?agent=`),
  `ActivityPanel.tsx` + `activityModel.ts` (dùng chung với tab Hoạt động của `RegistryAgentProfile`, tab cũ "Công việc"; task
  giao cho agent ở cuối tab dưới "Việc được giao"). Đọc lại theo revision của luồng sự kiện khi panel đang hiện; luồng rơi
  về polling thì đọc theo `POLL_INTERVAL_MS`. Đã xong tải 20, thêm 20 mỗi lần tới 100.
- **Dữ liệu.** Migration 0091: `ix_turn_requests_org_id_requester_id_created_seq`, `ix_routine_occurrences_org_id_request_id`
  (một phần, `request_id IS NOT NULL`). Không bảng mới.
- **Test.** `tests/integration/test_activity.py`, route coverage, `ActivityPanel.test.tsx`, E2E `tests/e2e/activity.spec.ts`
  (`model-scripts/activity.json`).

### Hạn chế

- Việc của người khác không có ở đây (admin xem cả org ở G13); việc con trong cây run xem trong hội thoại.
- Đã xong chỉ 7 ngày; việc cũ hơn xem trong từng hội thoại.

## 64. Xóa tổ chức có ân hạn và job xóa cả tenant (Spec 113, migration 0093)

[Spec 113](../specs/113-org-data-export-deletion-and-retention.md) §3, check B6 và hàng north-star DA-2, AV-10. Hướng dẫn
vận hành: [Rút quyền, ngừng dùng và xử lý sự cố](../guides/offboarding-and-incident.md).

- **Quyền.** Như bản xuất: `role.manage` trên org gốc (`DataRightsServices._owner`), gọi từ một space → 403
  `root_org_only`. Lịch áp cho cả tenant: org gốc và mọi space, kể cả space tạo ra trong ân hạn.
- **Route** (`api/data_rights.py`). `GET /api/v1/org/deletion` → `{status: none|scheduled, scheduled_for, requested_by,
  requested_by_name, requested_at, org_name, grace_days}` (cũng là probe hiện mục Cài đặt › Dữ liệu).
  `POST /api/v1/org/deletion` body `{confirm_org_name}` → 202; 422 `confirm_name_mismatch` (so sau khi bỏ khoảng trắng hai
  đầu, phân biệt hoa thường), 409 `deletion_scheduled`. `DELETE /api/v1/org/deletion` → 204; 409 `no_deletion_scheduled`,
  409 `deletion_in_progress` (job đã nhận). Audit `org.deletion_scheduled`, `org.deletion_cancelled`; thông báo cùng tên
  cho mọi người dùng đang hoạt động của mọi org trong tenant.
- **Dữ liệu.** Bảng `org_deletions` (không khóa ngoại tới `orgs`, bật RLS): `status` `scheduled | cancelled | purging |
  purged`, `org_ids` (các org của tenant lúc nhận việc), `scheduled_for` = lúc lên lịch + `CAI_ORG_DELETION_GRACE_DAYS`
  (mặc định 14, 1–30), lease/attempts, `summary` (số dòng đã xóa theo bảng, số file), trạng thái thu hồi token connector.
  Unique một phần: mỗi org gốc một lịch `scheduled`/`purging`. Sau khi xóa, `requested_by`/`cancelled_by` về NULL: bản
  ghi còn lại không có id người.
- **Trigger append-only.** `cai_purge_allows(org)` đúng khi transaction đặt `cai.purge_org` chứa org VÀ org thuộc một lịch
  `purging`. Sáu hàm trigger (decisions, audit_events, run_config_snapshots, template_versions, artifact_versions,
  template_defs) cho DELETE đi qua khi hàm đúng; UPDATE và DELETE khác vẫn bị từ chối với thông báo cũ.
- **Job** (`persistence/org_deletion.py`). Luồng `cai-org-deletions` của worker nhận lịch tới hạn bằng `FOR UPDATE SKIP
  LOCKED` (lease 30 phút, `attempts` là fence, lỗi thì thử lại sau 5 phút, quá 5 lần → `purge_failed`). Thứ tự, làm lại
  được: xóa phiên và khóa mọi principal người dùng của tenant → `forget` token ở từng server connector → xóa checkpoint
  LangGraph của các run → bỏ ghim template của org → xóa dòng mọi bảng có cột org theo thứ tự ngược khóa ngoại dưới
  `tenant_scope(org gốc)` → kiểm còn dòng nào không (còn → lỗi, thử lại) → xóa blob → xóa space rồi org gốc → `purged`.
  Giữ lại `org_deletions` và `model_usage_hourly` (sổ chi phí). Server connector lỗi không chặn việc xóa: leader thử lại
  `retry_connector_forgets` sau 1, 2, 4… giờ (trần 24 giờ, 10 lần).
- **CLI vận hành.** `npm run org:deletion -- list | schedule | cancel | expedite | retry` (`task_services/org_deletion_admin.py`,
  quyền admin DB). `expedite` dời `scheduled_for` về bây giờ, audit `org.deletion_expedited`; `retry` đặt lại lượt thử của
  lịch `purge_failed`.
- **Gỡ thành viên** (`task_services/member_admin.py`) giờ cũng thu hồi mọi phiên của người đó ở org.
- **FE.** Cài đặt › Dữ liệu có thẻ "Xóa tổ chức" (`DataSettings.tsx`): giải thích cái gì còn lại, hộp thoại gõ tên tổ chức để
  xác nhận, cảnh báo ngày xóa và nút hủy khi đã lên lịch. Thông báo `org.deletion_*` mở Cài đặt › Dữ liệu.
- **Test.** `tests/integration/test_org_deletion.py` (lên lịch/hủy/thông báo; xóa sạch mọi dòng, blob, checkpoint của
  tenant mà không đụng tenant khác; chết giữa chừng, worker chết, hết lượt; trigger append-only ngoài job; thu hồi connector
  thử lại; CLI), `test_data_rights.py` (ân hạn, mọi bảng có cột org đều được xóa theo thứ tự khóa ngoại),
  `test_member_admin.py`, web `dataSettings.test.tsx`, E2E `org-deletion.spec.ts` (J6).

## 65. Thông báo ngoài app: web push, email, công tắc theo agent (Spec 168, migration 0095)

[Spec 168](../specs/168-out-of-app-notifications.md). North-star AC-5 (báo khi agent xong hoặc cần bạn, công tắc theo agent),
AC-6 (không báo thứ đang xem; điện thoại chỉ khi chưa trả lời).

```mermaid
flowchart LR
  run["PgRunStore: run gốc xong / hỏi requester"] -->|"request.finished, request.question"| ntf[("notifications")]
  web["Web: usePresence, OutOfAppNotifications"] -->|"PUT /presence, POST /push/subscriptions"| api["NotificationChannelServices (S2)"]
  api --> tabs[("principal_presence, push_subscriptions, agent_notification_mutes")]
  disp["notify.dispatcher (thread cai-notifications, leader, 15 giây)"] --> ntf
  disp --> tabs
  disp --> del[("notification_deliveries")]
  disp -->|"notify.push: VAPID + aes128gcm"| ps["Dịch vụ push"]
  ps --> sw["public/sw.js"] -->|"bấm"| link["/notifications/:id"]
  disp -->|"mailer.enqueue_for_principal"| out[("email_outbox")]
```

- **Thông báo mới.** `PgRunStore._attention_notice` (cùng transaction với tin của agent): `request.finished`
  (`ntf:finished:<run>`, không cho lần chạy routine), `request.question` (`ntf:question:<run>:<wait>:<rev>`, chỉ khi không hỏi
  người khác). `notification_lifecycle.py`: `request.finished` đóng khi `conversation_reads.read_at ≥ created_at`,
  `request.question` đóng khi hết chờ input. `notifications.source_agent_id` ghi ở mọi chỗ tạo thông báo từ agent.
- **Kênh.** `backend/notify/`: `push.py` (khóa VAPID, kiểm endpoint theo `CAI_PUSH_ALLOWED_HOSTS`, mã hóa `http-ece`, gửi
  không redirect), `dispatcher.py` (`run_once`, `purge_once`: chọn chưa đọc trong 6 giờ, tới hạn theo hiện diện và
  `CAI_NOTIFY_PUSH_DELAY_SECONDS`/`CAI_NOTIFY_EMAIL_DELAY_SECONDS`, đóng việc đã xong trước, bỏ qua có lý do), `texts.py`
  (tiêu đề vi/en), `python -m notify vapid-keys`. Cấu hình ở `runtime_config.py` (`web_push_settings`, `app_base_url`).
  Runner: thread `cai-notifications` chỉ chạy khi giữ leader; dọn kết quả cũ cùng lượt dọn email.
- **API.** `GET/PUT /muted-agents`, `PUT /presence` (204), `GET /push/config`, `GET/POST /push/subscriptions`,
  `DELETE /push/subscriptions/{id}` (`task_services/notification_channels.py`, owner rule S2 `preference.*`; audit
  `push.subscribed`/`push.unsubscribed`). Không route nào trả endpoint/khóa thiết bị.
- **Web.** `public/sw.js`; `lib/webPush.ts` (đăng ký, gỡ, "thiết bị này", gỡ khi đăng xuất); `lib/presence.ts`;
  `OutOfAppNotifications` (App); route `/notifications/:id` (`NotificationLink`); Cài đặt › Thông báo: thiết bị nhận push và
  agent đã tắt; công tắc "Thông báo ngoài app" trong hồ sơ agent (`useMutedAgents`); chuông và "Cần bạn xử lý" có hai kind
  mới; đọc lại chuông khi hội thoại có `request.finished` được đánh dấu đã đọc.
- **Dữ liệu.** Migration 0095: `push_subscriptions`, `principal_presence`, `agent_notification_mutes`,
  `notification_deliveries` (RLS), `notifications.source_agent_id`, index một phần `ix_notifications_unread_created_at`.
  Bản xuất org bỏ `principal_presence` và cột endpoint/khóa của `push_subscriptions`.
- **Test.** `tests/unit/test_notify_push.py`, `tests/integration/test_notification_channels.py`, route coverage, Vitest
  (`webPush`, `presence`, Cài đặt, `NotificationLink`, hồ sơ agent), E2E `tests/e2e/notifications-push.spec.ts` (dịch vụ push
  giả trên loopback; `tools/e2e/start-backend.mjs` đặt khóa VAPID của lần chạy, host 127.0.0.1, trễ push 20 giây).

### Hạn chế

- Mỗi thông báo một email (chưa gom); trễ theo deployment, chưa theo người.
- Một worker leader gửi tuần tự (50 người mỗi vòng 15 giây).

## 66. Agent dùng tài khoản riêng của người hỏi khi người đó cho phép (Spec 164, migration 0096)

[Spec 164](../specs/164-acting-as-the-person.md). North-star AG-13 (một agent cho cả đội, mỗi người tự quyết agent dùng tài
khoản của mình).

```mermaid
flowchart LR
  subgraph Run["Run của người hỏi"]
    toolcall["Lời gọi tool binding account: user, directory:id"]
  end
  toolcall --> gw["McpToolGateway: quyền, subject = initiator"]
  gw -->|"consent_of(run, agent, connector, subject)"| chk["runner.consent_checker"]
  chk --> db[("connector_consents: always (agent hoặc mọi agent), once (hội thoại, 30 phút)")]
  chk -->|"once chưa dùng: gắn request_id của lượt"| db
  gw -->|"không được"| deny["user_consent_required + connection_needed reason consent; không gọi server"]
  gw -->|"được"| server["MCP server, X-Cai-Subject-Id"]
  deny --> card["Web: ConsentCard dưới câu trả lời (chỉ người hỏi)"]
  card -->|"POST /connectors/my/id/consents"| db
  settings["Cài đặt › Kết nối: Agent được dùng tài khoản của bạn"] -->|"GET, DELETE /connectors/my/consents"| db
```

- **Gateway.** `McpToolGateway(consent_of=...)`: sau khi có subject của binding `account: user` có `directory_id`, chưa có
  đồng ý → `ToolCallError.code = user_consent_required`, limitation `CONSENT_NOTE`, `ConnectionNeeded(reason="consent",
  agent_id, agent_name)`, audit `tool_call` `deny`; không dựng kết nối tới server. Chỉ runner của agent truyền
  `consent_of` (`harness/coordination/runner.py: consent_checker`); làm mới thẻ HTML (Spec 068) không kiểm.
- **Đồng ý** (`persistence/connector_consents.py`). `always`: tới khi thu hồi, `agent_id` NULL = mọi agent. `once`: gắn hội
  thoại, hết hạn sau `ONCE_TTL` (30 phút); lượt đầu tiên do chính người đó gửi sau khi cho phép trong hội thoại đó (không
  phải lượt của routine, `routine_occurrences.request_id`) nhận nó (`request_id`), cả cây run của lượt dùng tiếp. Lượt của
  run con lấy theo run cha tới run gốc. Nhận bằng `UPDATE ... WHERE consent_id = (SELECT ... FOR UPDATE SKIP LOCKED)`.
- **API** (`api/connector_consents.py`, `task_services/connector_consents.py`). `GET /connectors/my/consents?conversation_id=`
  (`items` = `always`; `once` = đồng ý một lần trong hội thoại, có `used`), `POST /connectors/my/{id}/consents`
  (Idempotency-Key; `always` trùng trả dòng có sẵn), `DELETE /connectors/my/consents/{consent_id}` (204), `DELETE
  /connectors/my/consents` (200, số đã thu hồi). Owner rule S2 (`identity.read` / `identity.link` trên chính caller); audit
  `connector.consent_granted` / `connector.consent_revoked` (lý do `<scope>_<agent|all>`).
- **Duyệt.** Việc ghi bằng tài khoản riêng chỉ chính chủ duyệt: phiếu effect có `approver_ref = run.initiator_id` = subject,
  `decide` từ chối người khác (`actor_not_approver`). Không thêm code; `test_meeting_flow.py` giữ điều đó.
- **Web.** `ConsentCard.tsx` (`consentNeeds`, `consentAnswered`; `ConnectCards` vẽ kèm, `connectionNeeds` bỏ dòng consent):
  Chỉ lần này / Luôn cho phép agent / Luôn cho phép mọi agent; chưa có tài khoản dùng được → Kết nối và cho phép (ghi đồng ý
  rồi mở cửa sổ `cai-connect`); xong → Làm tiếp; Bỏ qua không lưu. `MyConsents.tsx` ở Cài đặt › Kết nối. i18n
  `connections.consent.*`.
- **Dữ liệu.** Migration 0096: bảng `connector_consents` (RLS theo org, FK cùng org tới `principals`, unique một phần cho
  `always`, check `once` có hội thoại, agent, hạn).
- **Test.** `tests/unit/test_mcp_subject_account.py` (gateway), `tests/integration/test_connector_consents_flow.py` (API,
  run thật, quy tắc nhận `once`), `test_meeting_flow.py` (chỉ chính chủ duyệt), `ConsentCard.test.tsx`, E2E
  `tests/e2e/consent-card.spec.ts` (`model-scripts/consent-card.json`); test của luồng trước Spec 164 dùng
  `tests/db_support.py: personal_accounts_allowed`.

### Hạn chế

- Thẻ không đồng bộ giữa các tab đang mở; tải lại trang thì thẻ đã trả lời không vẽ lại.
- Bỏ qua không lưu: tải lại trang thì thẻ của lượt đó hiện lại.
- Routine chạy không người cần đồng ý `always` trước (không ai đồng ý hộ lúc không có người).
- Thẻ ở lượt của routine vẫn có "Chỉ lần này" (chỉ dùng cho lượt nhắn tới của người đó, không cho lần chạy sau của routine).

## 67. Phạm vi mặc định của Template cho agent không tự khai (Spec 047)

[Spec 047](../specs/047-agent-resource-policy.md). Bổ sung §32 (Spec 039): Template khai `default_scopes` trong
`template.yaml` (cùng dạng `connector_scopes`, nhận `slot:NAME` loại Drive). Agent không có mục riêng cho connector dùng mặc
định thay vì bị `scope_required`, kể cả agent tạo sau (form Agents, trợ lý quản trị). Không migration, không bảng mới.

```mermaid
flowchart LR
  call["Agent gọi tool connector"] --> own{"Agent có connector_scopes của connector?"}
  own -->|"có"| agent["lớp agent: mục riêng (thay hẳn mặc định)"]
  own -->|"không"| def{"Template có default_scopes của connector?"}
  def -->|"có"| dflt["lớp default: mặc định của Template"]
  def -->|"không"| none["không lớp: scope_required nếu connector đã được khai phạm vi, không thì không gửi header"]
  agent --> bind["giao theo id với allowed_folders của binding (nếu có)"]
  dflt --> bind
  bind --> hdr["header phạm vi gửi server (X-Cai-Allowed-Folders)"]
```

- **Model và file** (`template/model.py`, `template/loader.py`, `template/definition.py`). `DefinitionMeta.default_scopes`
  và `Template.default_scopes` (rỗng thì không ghi: nội dung và digest của Template cũ không đổi). `parse_definition_meta`
  đổi `slot:` trong mặc định sang giá trị giả của bản dựng thử như file agent; `SLOT_POSITIONS` thêm
  `default_scopes.<connector>.read|write[i]`; export ghi lại `slot:NAME`.
- **Gateway** (`integrations/tool_scopes.py`). Lớp `agent` = mục riêng; không có thì lớp `default`
  (`default_scope_refs`); danh sách rỗng → `scope_denied`; mục danh mục không có `resource_scope` → `config_error`
  (`field = default_scopes`). `scoped_connectors` gồm connector có mặc định.
- **Validate.** `scope_issues` (`template/discovery.py`): mặc định cho connector mà tool của Template dùng thì mục danh mục
  phải có `resource_scope` (lỗi ở `template.yaml` `default_scopes.<id>`). Cảnh báo (`template_warnings`): mặc định cho connector
  không tool nào của Template dùng.
- **Sửa mặc định.** Màn Template (`PUT /admin/template-config`, mục `default_scopes`) và `template_update` của trợ lý quản trị
  (`template.yaml`: sửa được `name`, `description`, `default_scopes`). Đổi mặc định của một connector cần `agent.configure` trên
  mọi agent dùng connector đó mà không tự khai (`_default_scope_agents`).
- **Màn cấu hình agent** (`task_services/agent_configuration.py`, `AgentConfigPanel.tsx`). `scope_options[]` thêm `default`
  và `uses_default`; tham chiếu mặc định nằm trong `read_refs`/`write_refs`. Màn hiện "Đang dùng phạm vi mặc định của
  Template" với chip của mặc định; sửa chip tạo mục riêng; **Dùng mặc định** bỏ mục riêng (body lưu không có connector đó).
- **GSM.** `google-workspace`: đọc `slot:drive_root`, ghi `slot:bao_cao`; A01–A05 giữ phạm vi riêng.
- **Test.** `tests/unit/test_tool_scopes.py`, `test_template_definitions.py`, `test_template_files.py`,
  `test_green_sm_template.py`; `tests/integration/test_drive_corpus_and_sheet_preview.py` (đọc trong mặc định, agent tạo
  bằng API, sửa rồi Dùng mặc định); `AgentConfigPanel.test.tsx`; E2E `tests/e2e/default-scopes.spec.ts`.

### Hạn chế

- Không có phạm vi theo role hay theo người hỏi; mục riêng thay hẳn mặc định (muốn thêm thì khai đủ trong mục riêng).

## 68. Trợ lý quản trị dùng Google Drive của tổ chức (Spec 163)

[Spec 163](../specs/163-admin-assistant-org-drive.md). Template khởi đầu bind sẵn tool Drive của tổ chức (`drive_*`,
connector `google-workspace`, tài khoản Google của org) cho `admin-assistant`, khai mục phạm vi `unrestricted`, và tab Kết
nối thêm được tool cho connector đã bật. Không migration, không bảng mới, không route mới.

```mermaid
flowchart LR
  call["Agent gọi tool connector"] --> own{"Mục connector_scopes của agent?"}
  own -->|"read/write"| agent["lớp agent"]
  own -->|"unrestricted"| open["không lớp agent, bỏ qua mặc định"]
  own -->|"không có"| def{"default_scopes của Template?"}
  def -->|"có"| dflt["lớp default"]
  def -->|"không"| none["không lớp"]
  open --> req{"Mục danh mục required, hoặc connector đã khai phạm vi ở agent khác / mặc định?"}
  none --> req
  req -->|"required"| deny["scope_required"]
  req -->|"đã khai, agent không khai gì"| deny
  req -->|"còn lại"| nohdr["không gửi header phạm vi"]
  agent --> bind["giao với allowed_folders của binding"]
  dflt --> bind
```

- **Model** (`template/model.py`). `ConnectorScope.unrestricted` (mặc định `false`, không đi cùng `read`/`write`; chỉ ghi
  khi `true` nên digest của Template cũ không đổi). `default_scopes` không nhận `unrestricted` (`limited_defaults`).
- **Gateway** (`integrations/tool_scopes.py`). `unrestricted(agent, connector)`; mục `unrestricted` không tạo lớp agent,
  không rơi về lớp default, và không đưa connector vào `scoped_connectors` (không kích hoạt `scope_required` cho agent
  khác). Mục danh mục `required: true` vẫn chặn (`scope_required`); lớp `binding` vẫn áp.
- **Validate** (`template/discovery.py`, `scope_issues`). Mục `unrestricted` không cần `resource_scope`; trên mục danh mục
  `required: true` là lỗi ở `connector_scopes.<c>.unrestricted` của file agent.
- **Màn cấu hình agent** (`task_services/agent_configuration.py`). `connector_scopes[].unrestricted` và
  `scope_options[].unrestricted`; lệnh lưu giữ nguyên mục không đổi; editor thêm `unrestricted` → 422 (chỉ Template author
  khai được); chọn thư mục là thu hẹp, được phép. `AgentConfigPanel.tsx` hiện dòng "Không giới hạn thư mục (khai trong
  Template)"; `agentCommand.ts` gửi lại mọi mục phạm vi hiện có (kể cả `unrestricted`).
- **Thêm tool cho connector đã bật** (`task_services/connectors.py`). `POST /connectors/{id}/enable` cộng dồn tool mới vào
  Template version mới (cùng kiểm tra như lần đầu) thay vì 409; xem trước trả lý do `already_enabled` cho tool đã bind,
  chọn lại → 422. `ConnectionsView.tsx`: nút "Thêm tool" trong chi tiết connector đã bật (cả connector có tài khoản), hộp
  thoại "Thêm tool cho …" đánh dấu "đã bật"; chi tiết phạm vi theo agent hiện "không giới hạn thư mục".
- **Template khởi đầu** (`templates/starter`). `tools.yaml`: `drive_search`, `drive_list`, `drive_read`,
  `drive_export_text` (RX) và `drive_create_file` (W, `approval: human`) của `directory:google-workspace`;
  `admin-assistant` có năm tool, `connector_scopes.google-workspace: {unrestricted: true}`, skill mới `using-org-drive`
  (đọc tài liệu, đề xuất corpus, phạm vi, lưu file). `setting-up-org` và `onboarding-teams` dùng Drive công ty trước.
  Danh mục MCP của deployment phải khai `google-workspace` với `allow_write: true`.
- **GSM.** `gsm-admin-assistant` có `drive_search`, `drive_list`, `drive_read`, dùng phạm vi mặc định (cây `drive_root`).
- **Test.** `tests/unit/test_tool_scopes.py`, `test_starter_template.py`, `test_green_sm_template.py`;
  `tests/integration/test_connectors.py` (thêm tool, `already_enabled`), `test_create_org.py` (đọc Drive của org bằng server
  Google fake, giữ quyền khi agent khác có phạm vi); `ConnectionsView.test.tsx`, `AgentConfigPanel.test.tsx`; E2E
  `tests/e2e/admin-drive.spec.ts`.

### Hạn chế

- Hồ sơ Drive `full` (không có khóa Picker): trợ lý đọc mọi thứ tài khoản org thấy. Chỉ admin chạy trợ lý và admin là người
  kết nối tài khoản đó.
- Không gỡ bớt tool của connector đã bật (connector không có tài khoản: ngắt rồi bật lại).
- Thẻ duyệt `drive_create_file` không có bản xem trước của server (`preview_not_supported`), duyệt theo đối số.

## 69. Duyệt v2: quy tắc, "Luôn cho phép", quy tắc của tổ chức, sửa bản nháp (Spec 167, migration 0099)

[Spec 167](../specs/167-approvals-v2.md). North-star AV-2, AV-3, AP-6, AD-6, CV-10. Ranh giới cứng: đăng bài, chi tiền, nhắn
khách hàng, xóa, đổi quyền không bao giờ tự duyệt (`rule_block` của bước 3 + Template `approval: human`).

```mermaid
flowchart TD
  eff["Effect agent đề xuất"] --> base["Đường gốc: approval_mode + effect_routing"]
  base --> route["rule_route(base, rule_limit, quy tắc liên quan)"]
  rules[("approval_rules: của mình + của tổ chức, RLS")] --> route
  route -->|"Hỏi trước có phạm vi khớp"| card["Thẻ duyệt, verdict ask"]
  route -->|"gốc human, không Tự cho phép hoặc bị rule_limit"| card
  route -->|"gốc human, có Tự cho phép"| ro["Bộ duyệt tự động, mode rules_only"]
  route -->|"gốc auto"| cls["Bộ duyệt tự động, kèm quy tắc"]
  ro -->|"ask hoặc block"| card
  cls -->|"ask hoặc block"| card
  ro -->|approve| gate["Gate binding: digest nội dung đã duyệt"]
  cls -->|approve| gate
  card -->|"Duyệt, có thể kèm edits và always_allow"| dec[("decisions.payload: bản đã sửa")]
  card -->|"always_allow"| rules
  dec --> gate
  gate --> run["Effect chạy"]
```

- **Đường duyệt.** `template/approval_rules.py`: `relevant_rules` lọc theo agent/hành động/ứng dụng; `rule_limit` = mã
  `rule_block` của bước 3 hoặc `template_human`; `rule_route` theo Spec 167 §2. Chỉ áp ở chế độ Tự động
  (`effective_approval_mode`). `runner.py` đọc quy tắc qua `persistence/approval_rules.py` rồi gọi `rule_route`; bộ duyệt tự
  động (`approval_classifier.input_document`) nhận `rules` + `mode` chỉ khi có quy tắc liên quan. Hỏi trước ghi
  `auto_approvals` verdict `ask` + `rule_id`, không tính là lần chặn.
- **Bộ duyệt giả.** `CAI_SCRIPTED_APPROVAL_REVIEWER=rules` (chỉ `local`/`test`, `tools/e2e/start-backend.mjs` bật cho E2E):
  `RuleOnlyApprovalClassifier` duyệt khi có Tự cho phép khớp và không có Hỏi trước; không có quy tắc thì đứng ngoài.
- **Thẻ duyệt.** `task_services/approval_rules.py`: `card_extras` thêm `rule_offer` / `rule_offer_blocked` (chỉ người duyệt là
  người khởi tạo run) và `editable_fields` (`template/approval_edits.py`). `PlatformServices.decide` kiểm `check_offer` và
  `prepare_edit` trước khi ghi decision; bản sửa nằm ở `decisions.payload`, audit `approval.edited`; worker đưa
  `DecisionInput.effect_payload` vào graph; gate đọc `PgApprovalStore.approved_content`.
- **API.** `api/approval_rules.py`: `GET/POST /approval-rules`, `PUT/DELETE /approval-rules/{rule_id}`,
  `PUT /approval-rules/apps/{connector_id}`, `PUT /approval-rules/org-settings`. Quy tắc của mình: `preference.read/write`;
  của tổ chức: quyền lưu thiết lập model của tổ chức (Spec 033). Tối đa 50 quy tắc mỗi chủ.
- **Web.** `ApprovalRuleControls.tsx` (sửa bản nháp, "Luôn cho phép việc này", "Đã duyệt bản đã sửa", lý do bộ duyệt hỏi
  lại) trong `ApprovalPanel.tsx`; `settings/ApprovalRulesSettings.tsx` dưới Cài đặt › Chế độ duyệt (quy tắc của mình, của tổ
  chức chỉ đọc, theo ứng dụng; phần quản trị khi `can_manage_org`).
- **Dữ liệu.** Migration 0099: `approval_rules`, `org_approval_settings` (cả hai `enable_org_rls`).
- **Test.** `tests/unit/test_approval_rules.py`, `tests/integration/test_approval_rules_flow.py`, route coverage,
  `ApprovalPanel.test.tsx`, `settings/approvalRules.test.tsx`, E2E `tests/e2e/approval-rules.spec.ts` (mã `RULE-E2E-REPEAT`
  trong `model-scripts/sample.json` cho lần tự duyệt, để tiêu đề việc không trùng với `chat-approval-task.spec.ts`).

### Hạn chế

- Áp quy tắc bằng lời phụ thuộc bộ duyệt tự động thật; E2E chỉ kiểm đường đi.
- Quy tắc theo hành động, không theo đối số; bản xem trước của tool ghi không tính lại sau khi sửa.
