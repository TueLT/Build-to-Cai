# SPEC 090 — Trợ lý quản trị sửa Template như sửa file YAML

- Trạng thái: **Approved** (owner/Project Lead, 17/10/2026: "ok, implement"). Q&A với owner đã chốt 17/10/2026 (mục "Q&A với
  owner").
- Issue/PR: [#220](https://github.com/HoangPhong210703/vsf-cAI-prj/pull/220)
- Owner và nhóm phối hợp: BE (`template_read`/`template_update`, service lưu Template), FE (thẻ diff), Template (trợ lý
  quản trị của `starter` và `green_sm_fleet`)
- Người/ngày phê duyệt: owner (Project Lead), 17/10/2026
- Bước trong Scope: bước 4 (Template, member, assignment). Chỉ đổi built-in tool và service của platform; không có logic
  riêng của kịch bản nào trong core.
- Quyết định nền: [Spec 065](065-tickets-and-admin-assistant.md) §5–6 (trợ lý quản trị, `template_update` luôn chờ người
  duyệt thẻ diff, áp bằng service của `PUT /admin/template-config` dưới quyền người duyệt), [Spec 061](061-template-config-editor.md)
  (màn sửa Template và các khóa), [Spec 014](014-agent-create-disable.md) (tạo agent không tăng quyền),
  [Spec 087](087-template-definitions-and-spaces.md) + [ADR 016](../decisions/016-template-definitions-and-child-orgs.md)
  (định nghĩa định dạng 3, `org:self`, `slot:NAME`), Spec 063 §1 luật 3 (đọc và ghi là tool riêng), AGENTS.md (thay đổi
  Template chỉ áp sau khi con người duyệt; không dựng luồng duyệt riêng).
- Thay phần cơ chế của Spec 065 §6 và mục "Sửa đổi 13/10/2026: vòng đời agent qua `template_update`". Bản nháp: ý tưởng 7
  của owner ("admin agent tool to write into YAML; merge all its tools into one").

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `2771b2d`.

## Bối cảnh

- **Hai tool Template.** `template_read(section, id?)` trả một mục dạng YAML; `template_update(changes, note, ticket_ids)`
  nhận 1–20 thay đổi `{section, id, content, remove, op}` với `content` là **chuỗi JSON nằm trong lời gọi JSON**
  (`backend/harness/runtime/types.py:611-693`). Model đọc một định dạng và viết một định dạng khác, và phải escape nguyên
  khối `instructions` dài.
- **Bốn kiểu sửa cộng `op`** (`backend/task_services/template_update.py:165-264`): mục văn bản thay nguyên văn; `rules`,
  `people` thay cả object; mục danh sách ghép nông theo id; `remove`. `op` `create`/`enable`/`disable` chỉ cho `agents`, mỗi
  agent một op, không kèm sửa nội dung của cùng agent.
- **Lỗi chép lại.** Đổi `people` hay `permissions` của một role là gửi lại **toàn bộ** danh sách; thiếu một dòng là người đó
  bị tắt hoặc role mất quyền (`templates/starter/skills/onboarding-teams/SKILL.md:17-25`).
- **Onboard một team cần hai thẻ duyệt** (cùng file, bước 4–5): phần nội dung được kiểm trước khi agent mới tồn tại, nên quyền
  và phòng trên agent mới phải để đề xuất sau. Lúc áp, phần nội dung qua `TemplateConfigServices.save`, rồi từng agent qua
  `AgentLifecycleServices`, mỗi bước một version; bước agent lỗi thì phần nội dung đã áp không tự hoàn tác
  (`template_update.py:385-425`).
- **Không có YAML lúc chạy.** Template lưu là tài liệu JSON có version (`template_versions.content`, JSONB). Thư mục
  `templates/<name>/` chỉ dùng cho seed và export (`backend/template/loader.py:658-725`); `template_read` dựng YAML để model đọc.
- **Ghi là đề xuất, không phải ghi file.** Lúc đề xuất: khóa (`agent_set_locked`, `tool_binding_locked`, `skill_files_locked`,
  `backend/task_services/template_config.py:314-337`), `check_template`, kiểm người và người giám sát. Thẻ diff luôn chờ người,
  kể cả chế độ Tự động (`always_ask_human`, `backend/template/effects.py:112`). Lúc áp: kiểm base version, quyền của người
  duyệt (`role.manage`, `agent.configure` trên agent bị sửa), audit, đồng bộ routine từ `triggers`, người → principal
  (`template_config.py:117-158`). Tạo agent: không tăng quyền, principal của agent, `agent.execute` cho role giám sát,
  `delegates` của agent cha (`backend/task_services/agent_lifecycle.py:173-238`, `330-352`).

## Q&A với owner (17/10/2026)

Owner hỏi: gộp các tool sửa Template của trợ lý quản trị thành một, vì bản chất chỉ là ghi vào YAML của Template?

Trả lời (kiểm trên code, mục Bối cảnh): đúng ở **giao diện** cho model, không đúng ở **cơ chế**. Phần ghi đã là một tool; cái
làm nó thành "nhiều tool" là bốn kiểu sửa và `op` bên trong. Cho model thấy và sửa Template như file YAML là hợp lý, nhưng
mọi rào chắn ở trên phải ở lại server.

Quyết định của owner:

1. **Hai tool, đọc và ghi riêng.** Duyệt gắn theo tool (`always_ask_human` là của effect `template_update`); gộp đọc vào ghi
   thì mọi lần đọc thành đề xuất chờ duyệt, hoặc phải đổi core để tách lời gọi.
2. **Một thẻ duyệt cho cả việc onboard một team** (người, role, agent, phòng), thay cho hai thẻ hiện nay.
3. **Chặn xóa file agent.** Muốn bỏ agent thì tắt (`disabled: true`), rồi admin xóa ở màn Template như hiện nay.

Mặc định kỹ thuật đã chọn và báo owner: giữ id `template_update`, `template_read`; cây file theo layout của `template:export`
cộng `people.yaml`; sửa bằng `str_replace`; thẻ diff theo file; không gộp 6 tool đọc của màn Quản trị và các tool ticket.

## Cách ngành làm

| Nguồn | Điểm chính | Hệ quả cho cAI |
|---|---|---|
| [Anthropic text editor tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/text-editor-tool) | `view`, `str_replace` (`old_str` phải khớp đúng một chỗ, không thì báo số chỗ khớp), `create`; bên cài đặt kiểm path | Sửa bằng `str_replace` trên text; lỗi khớp trả model sửa |
| [OpenAI apply_patch](https://developers.openai.com/api/docs/guides/tools-apply-patch) | Model GPT-5.x (cùng họ với model của trợ lý) chỉ phát `create_file`/`update_file`/`delete_file`; bên cài đặt áp, kiểm path, chọn áp tất cả hay từng file, gắn được duyệt | Model quen sửa file; validate, áp và duyệt là việc của platform. Không dùng hosted tool đó vì gắn core vào một provider |
| [Anthropic — Writing effective tools for agents](https://www.anthropic.com/engineering/writing-tools-for-agents) | Gộp tool theo việc thay vì bọc từng endpoint; đặt ranh giới rõ giữa các tool; lỗi để agent hành động được | Một tool ghi cho mọi file Template; không trộn đọc với ghi |
| [MCP — Tools](https://github.com/modelcontextprotocol/modelcontextprotocol/blob/main/docs/specification/2025-06-18/server/tools.mdx) | Nên luôn có con người có quyền từ chối lời gọi tool | Thẻ diff vẫn là bước người duyệt bắt buộc |
| [kubectl diff](https://kubernetes.io/docs/reference/kubectl/generated/kubectl_diff), [Terraform plan](https://developer.hashicorp.com/terraform/tutorials/cli/plan) | Server tính kết quả và diff; plan cũ (state đã đổi) không áp | Diff tính ở server từ bản dựng chuẩn; base version đổi thì `template_changed` |

## Mục tiêu

1. Trợ lý quản trị thấy Template **như các file của thư mục Template** (đúng layout và nội dung `template:export` sẽ ghi),
   cộng `people.yaml`, và sửa bằng một kiểu duy nhất: sửa text của file.
2. `template_update` có **một dạng đầu vào** cho mọi file: thay một đoạn text, tạo file, xóa file. Tạo agent là tạo
   `agents/<id>.yaml`; bật/tắt agent là đổi `disabled`.
3. **Một đề xuất = một thẻ diff = một Template version**, áp tất cả hoặc không áp gì, kể cả khi onboard cả một team.
4. Giữ nguyên mọi rào chắn hiện có (mục Bối cảnh) và quyền = requester ∩ agent.
5. Sửa đúng chỗ cần sửa: không còn phải gửi lại cả `people` hay cả danh sách quyền của một role.

## Ngoài phạm vi

- Gộp đọc với ghi; gộp `admin_overview`, `run_list`, `approval_list`, `connector_status`, `audit_search`, `trace_read`, hay các
  tool `ticket_*`.
- Xóa agent qua trợ lý (vẫn chỉ ở màn Template, khi agent đã tắt và không còn tham chiếu).
- Thêm hay bớt tool binding, đổi connector, sửa `scripts/`/`assets/` của skill, `artifacts/`, `eval/`, `fixtures/`, `slots`,
  `template_id` (khóa giữ nguyên).
- Giữ comment YAML: Template lưu dạng JSON nên file ảo không có comment.
- Sửa YAML trực tiếp cho người trên màn Quản trị; đổi màn Template hay contract `PUT /admin/template-config`.
- Hosted tool `apply_patch` của OpenAI.

## Thiết kế

```mermaid
flowchart TD
  M[Trợ lý quản trị] -->|template_read| T[Cây file của version hiện hành]
  M -->|template_update edits| E[Áp edits lên cây file]
  E --> P[Parse bằng model của loader, dựng cho org]
  P --> C[Kiểm khóa, check_template, người, không tăng quyền]
  C -->|lỗi trả model| M
  C --> D[Thẻ diff theo file, luôn chờ người]
  D -->|người duyệt| A[Một transaction dưới quyền người duyệt]
  A --> V[(Một Template version mới)]
```

### 1. Template dạng cây file

- Cây file của một version là đúng những file `template:export` ghi cho version đó: định nghĩa định dạng 3 (`org:self`,
  `slot:NAME`), cùng serializer. Export được tách thành hàm dựng cây file trong bộ nhớ; `export_definition_dir` ghi cây đó ra
  đĩa, nên tool và export không lệch nhau.
- Thêm `people.yaml` (người + `supervisors`), cùng định dạng file người của seed (`configs/environments/<env>/people-*.yaml`).
  File này không thuộc định nghĩa Template; nó là người của chính org, như mục `people` của màn Template.
- File sửa được: `template.yaml` (chỉ `name`, `description`), `AGENTS.md`, `roles.yaml`, `rules.yaml`, `corpora.yaml`,
  `effects.yaml`, `triggers.yaml`, `rooms.yaml`, `tools.yaml` (chỉ `description`, `result`, `source` của từng tool, như Spec
  061), `agents/<id>.yaml`, `skills/<id>/SKILL.md`, `skills/<id>/references/*.md`, `people.yaml`.
- File chỉ đọc (liệt kê kèm kích thước): `skills/<id>/scripts/*`, `skills/<id>/assets/*`, `artifacts/*`, `eval/*`, `fixtures/*`.
  File nhị phân không hiện nội dung.
- Org con (space) đọc được như hiện nay; ghi bị từ chối `template_managed_by_parent` như màn Template.

### 2. `template_read`

- `path` bỏ trống: danh sách file, mỗi dòng gồm path, kích thước, sửa được hay không, và một gợi ý ngắn (agent: tên hiển thị;
  skill: mô tả và "cần tool: …"; role: tên).
- `path` có giá trị: nguyên văn file, đầu kết quả ghi `Template vN — <path> (dòng a–b / n)`. Mỗi lần trả tối đa 40.000 ký tự;
  file dài hơn thì đọc tiếp bằng `from_line`.
- Quyền như hiện nay: qua `TemplateConfigServices.view` (`role.manage`, có audit).

### 3. `template_update`

Đối số: `edits` (1–20), `note` (1–400 ký tự), `ticket_ids` (như hiện nay). Mỗi phần tử của `edits` là đúng một trong:

| Dạng | Nghĩa | Path được dùng |
|---|---|---|
| `{path, old_str, new_str}` | Thay một đoạn. `old_str` khác rỗng và phải khớp **đúng một chỗ** trong file (tính sau các edit trước đó của cùng lời gọi); `new_str` có thể rỗng | Mọi file sửa được |
| `{path, create}` | Tạo file mới với nội dung đầy đủ; path chưa tồn tại | `agents/<id>.yaml`, `skills/<id>/SKILL.md`, `skills/<id>/references/<tên>.md`, file mục còn thiếu (vd `rooms.yaml`) |
| `{path, delete: true}` | Xóa file | `skills/<id>/SKILL.md` (xóa cả skill), `skills/<id>/references/<tên>.md` |

Lỗi trả model và không tạo thẻ, mỗi lỗi có mã và path: `old_str_not_found`, `old_str_not_unique` (kèm số chỗ khớp),
`path_not_found`, `path_exists`, `path_not_editable`, `file_delete_blocked`, `agent_delete_blocked` ("tắt agent bằng
`disabled: true`; xóa ở màn Template"), `template_file_locked`, `invalid_yaml` (path + dòng), `invalid_configuration` (path +
trường, cùng thông báo như seed), cộng các mã có sẵn: `tool_binding_locked`, `skill_files_locked`, người quản trị cuối cùng, tự gỡ
mình, `template_managed_by_parent` (space). Mã không tăng quyền của Spec 014 (`tool_not_held:…`, `corpus_not_held:…`…) về ở kết
quả áp (§5), cũng không ghi gì; `supervisor_role_not_held` thấy ngay lúc đề xuất qua kiểm người giám sát.

### 4. Lúc đề xuất

1. Dựng cây file của version hiện hành (base) và `people.yaml`.
2. Áp `edits` theo thứ tự trên text.
3. Parse các file đã đổi bằng chính model từng file của loader, rồi dựng định nghĩa cho org với giá trị slot của org (như seed);
   `people.yaml` qua `parse_people`.
4. Phân loại thay đổi agent: file mới → tạo agent; `disabled` đổi → bật/tắt; file agent bị xóa → `agent_delete_blocked`; thay
   đổi khác → sửa agent (cần `agent.configure`).
5. Với mỗi agent mới, thêm phần platform tự thêm như Spec 014 (`_with_new_agent`): `agent.execute` cho `supervisor_role`,
   `agent.read`/`agent.configure` cho role giữ `role.manage`, agent mới vào `delegates` của `reports_to`. Đã có thì không thêm lại.
6. Kiểm trên **cả bản dựng cuối**: khóa (tool binding, file skill, `template.yaml`), `check_template`, người và người giám sát
   (người giám sát agent mới là requester, phải giữ `supervisor_role`), id agent chưa bị dùng. Vì kiểm trên bản cuối, role và
   phòng trỏ tới agent mới qua được ngay trong cùng đề xuất. Kiểm không tăng quyền (quyền hiện có của requester trên base) chạy
   lúc áp (§5): validator lúc đề xuất chỉ có database, không có bộ đánh giá quyền.
   File agent mới không ghi `model_ref` thì dùng model mặc định như màn Agents.
7. Diff theo file: unified diff giữa bản dựng chuẩn của base và của bản cuối (thấy cả phần platform tự thêm), tối đa 400 dòng
   mỗi file như hiện nay. `proposals.preview` = `{status, kind, base_version, note, ticket_refs, files: [{path, change, diff}]}`
   với `change` ∈ `add`, `update`, `remove`, `create`, `enable`, `disable`.

### 5. Lúc áp (sau khi người duyệt)

- Vẫn là `TemplateConfigServices.save`. Hàm nhận thêm danh sách agent tạo mới và agent bật/tắt từ `template_update`;
  `PUT /admin/template-config` không truyền phần này, nên màn Template vẫn khóa như Spec 061.
- Một transaction có `lock_org`: `role.manage`; base version còn là version hiện hành (không thì `template_changed`, không áp gì);
  dựng lại kế hoạch; `agent.create` cho từng agent mới, `agent.configure` cho từng agent bị sửa hoặc bật/tắt; kiểm không tăng
  quyền; tạo principal cho agent mới; ghi **một** version (người giám sát agent mới là người duyệt, như Spec 014); đồng bộ
  routine nếu đổi `triggers`; audit `template_config.saved` cùng `agent.created`/`agent.enabled`/`agent.disabled` từng agent;
  idempotency như hiện nay.
- Lỗi ở bất kỳ bước nào thì không ghi gì (thay câu "phần nội dung đã áp không tự hoàn tác" của Spec 065).
- Ticket trong `ticket_ids`: như hiện nay ("Đã xử lý ở Template vN", `resolved_version`).
- Kết quả cho model: `template_version`, các file đã đổi, agent đã tạo/bật/tắt.

### 6. Thẻ duyệt

`TemplateUpdateCard` hiện mỗi file một khối: nhãn loại thay đổi, path, diff. Thẻ cũ (mục theo `section`/`id`) vẫn hiện được.

### 7. Template của trợ lý quản trị

`templates/starter` và `templates/green_sm_fleet`: mô tả tool trong `tools.yaml`, `instructions` của trợ lý, và các skill
`administering-template` (bảng "mục nào ở đâu" thành "file nào ở đâu"; vòng đời agent bằng file; không xóa agent),
`onboarding-teams` (một đề xuất; thêm dòng vào `people.yaml`, `roles.yaml` bằng `str_replace`, không chép lại cả mục),
`creating-skills` (tạo `skills/<id>/SKILL.md` và thêm id vào `skills` của agent), `setting-up-org`, `handling-tickets`. Câu chữ
skill của Green SM là tạm, sẽ rà lại sau.

### 8. Chuyển đổi

- Đổi một lần, không giữ dạng cũ song song. Giữ tool id, `administers_template` của `GET /agents`, `proposal.action`, effect
  `always_ask_human`.
- Proposal dạng cũ còn chờ (`payload.fields` có `changes`): thẻ vẫn hiện; duyệt thì không áp, kết quả `proposal_outdated` để
  trợ lý đề xuất lại. Lượt cũ trong lịch sử hội thoại vẫn dựng lại được.

## Phạm vi file/module

- BE: `backend/task_services/template_files.py` (cây file, edits, dựng lại từng file), `backend/task_services/template_update.py`
  (kế hoạch, diff, áp, `template_read`), `backend/template/store.py` (định nghĩa đang ghim), `backend/template/loader.py` (dựng cây file
  trong bộ nhớ dùng chung với export; parse từng file), `backend/task_services/template_config.py` (`save` nhận agent tạo mới và
  bật/tắt trong cùng transaction), `backend/task_services/agent_lifecycle.py` (tách phần platform tự thêm cho agent mới,
  `with_agent_links`), `backend/task_services/ticket_tools.py`, `backend/harness/runtime/types.py`,
  `backend/harness/runtime/template_update_effect.py`, `backend/harness/runtime/native_protocol.py`, `backend/agents/tool_catalog.py`,
  `backend/template/effects.py` và `backend/harness/coordination/runner.py` (truyền requester cho validator và preview),
  `backend/api/schemas/views.py` + `backend/api/mappers.py` (`files` của thẻ duyệt; `contracts/openapi.json` sinh lại).
- FE: `apps/web/src/components/workspace/TemplateUpdateCard.tsx` (+ test), `proposedEntities.ts` (chip agent/skill mới lấy từ
  diff theo file, Spec 082), `apps/web/src/api/schema.d.ts` (sinh lại), `apps/web/src/i18n/locales/vi.ts`, `en.ts`.
- Template: `templates/starter/`, `templates/green_sm_fleet/` (mục 7).
- Test: unit cho edits, cây file (khớp từng byte với `template:export`), lỗi parse, khóa, diff; integration cho áp một thẻ, áp
  nguyên tử, proposal cũ; sửa test hiện có dùng `template_update`/`template_read` (`test_tickets.py`, `test_template_platform.py`,
  `test_create_org.py`, `test_starter_template.py`, `test_green_sm_template.py`, `test_tool_catalog.py`).
- Tài liệu: spec này; ghi chú ở Spec 065 §5–6 và Spec 088 trỏ sang spec này; `docs/guides/template-guide.md` (bảng built-in);
  `docs/implementation/platform-core.md` (mục `template_update`).

## Dependency và contract

- Đổi contract của tool với model: đối số `template_read` (`path`, `from_line`) và `template_update` (`edits`), dạng
  `proposals.preview` (`files` thay `items`) và `payload.fields` (`edits` thay `changes`).
- Không đổi route API, schema DB; không có migration. Không có route mới nên `backend/tests/route_authorization.py` không đổi.
- Dựa trên định dạng 3 của Spec 087. Nếu layout thư mục Template đổi, cây file đổi theo vì dùng chung code với export.

## Acceptance criteria

1. `template_read` không `path` liệt kê `template.yaml`, `roles.yaml`, từng `agents/<id>.yaml`, `skills/<id>/SKILL.md`,
   `people.yaml`…; file `scripts/`, `assets/`, `artifacts/` có kích thước và đánh dấu chỉ đọc.
2. Nội dung mọi file của cây (trừ `people.yaml`) trùng từng byte với file `template:export` ghi cho cùng version.
3. Sửa một câu trong `instructions` của một agent bằng `str_replace` → thẻ có đúng một file, một hunk; duyệt → version mới, chỉ
   câu đó đổi.
4. `old_str` khớp 0 hoặc nhiều chỗ → lỗi có mã và số chỗ khớp, không tạo thẻ. YAML sai thụt lề → `invalid_yaml` có path và dòng.
5. Thêm tool binding vào `tools.yaml` → `tool_binding_locked`; sửa file `scripts/` (file byte, chỉ đọc) → `path_not_editable`; xóa
   `agents/<id>.yaml` → `agent_delete_blocked`; đổi `template_id` hoặc `slots` → `template_file_locked`; tạo file ngoài layout →
   `path_not_editable`.
6. Onboard một team (người mới trong `people.yaml`, role mới, hai agent mới trong đó agent con `reports_to` agent dẫn, phòng mới,
   role có `agent.execute` trên agent mới) trong **một** `template_update` → một thẻ; duyệt → **một** version; có principal của
   hai agent, người giám sát là người duyệt, agent dẫn có agent con trong `delegates`; người mới đăng nhập vào được phòng.
7. Agent mới gắn tool mà requester không chạy được → duyệt thì lỗi `tool_not_held:…` (kiểm lúc áp, §4 bước 6), không ghi gì;
   trợ lý nhận lỗi và đề xuất lại.
8. Đổi `disabled: true` của một agent → duyệt → agent tắt; người duyệt thiếu `agent.configure` trên agent đó → bị từ chối, không
   ghi gì.
9. Template có version mới giữa lúc đề xuất và lúc duyệt → `template_changed`, không áp.
10. Lỗi ở bước áp bất kỳ (ví dụ id agent vừa bị dùng) → không có version mới, không có principal mới.
11. Chế độ Tự động: thẻ vẫn chờ người; bộ duyệt tự động không xét.
12. Requester không có `role.manage` → không đọc được cây file; edit nào cần `old_str` thì không dựng được; duyệt bị từ chối
    (`not_allowed`), không ghi gì.
13. Proposal dạng cũ đang chờ: thẻ vẫn hiện; duyệt → `proposal_outdated`, không áp.
14. Org con (space): ghi → `template_managed_by_parent`.
15. `npm run template:validate` pass cho `templates/starter` và `templates/green_sm_fleet`; mọi skill có `required_tools` bind cho
    trợ lý.
16. FE: thẻ duyệt hiện từng file với nhãn và path; thẻ cũ vẫn hiện.

## Verification

- `npm run test:api` (unit: edits, cây file khớp export, lỗi parse và khóa, diff, Template khởi đầu và Green SM).
- `npm run test:db` (integration: áp một thẻ cho onboard team, áp nguyên tử, bật/tắt, `template_changed`, proposal cũ, quyền).
- `npm test`, `npm run build` (thẻ duyệt).
- Browser (Playwright trên cloud, model scripted): admin org mới chat với trợ lý, mở thẻ diff theo file, duyệt, chụp màn hình thẻ
  và kết quả. Model thật chỉ có trên máy owner: một lượt onboard team bằng model thật làm ở máy owner và ghi rõ là thử tay.

## Kết quả review

Kiểm chứng 17/10/2026 trên cloud (Node 22, PostgreSQL 16 + pgvector, server Google MCP chế độ fake, model scripted; không có
model thật):

- `npm run test:api`: 2477 pass, 3 skip. `tests/unit/test_template_files.py` phủ acceptance 1, 2, 4, 5 (phần edit và khóa
  file); `tests/unit/test_tickets.py` phủ schema, nhãn thẻ và proposal dạng cũ.
- `npm run test:db`: 1015 pass, 12 skip, 1 fail không liên quan
  (`test_tool_error_boundary_flow.py::test_tool_exception_and_crashed_child_do_not_crash_the_request`, chạy riêng thì pass).
  `tests/integration/test_tickets.py` phủ acceptance 3, 5–10, 12, 13 (onboard team một thẻ một version, áp nguyên tử, bật/tắt,
  `template_changed`, `tool_not_held` lúc áp); `test_spaces.py` phủ acceptance 14; `test_create_org.py` phủ đường tạo agent
  của org mới bằng file.
- `npm test`: 872 pass (có `TemplateUpdateCard.test.tsx`, acceptance 16). `npm run build`: pass.
- `template:validate` cho `templates/starter`: hợp lệ. `templates/green_sm_fleet` cần MCP server fleet-db nên kiểm qua
  `tests/unit/test_green_sm_template.py` (validate + discover với server của phiên test): pass (acceptance 15).
- Browser (Playwright, Chromium 1440×900, org `org-new` từ Template khởi đầu): admin nhờ trợ lý onboard tổ kế toán → một thẻ
  5 file (2 file sửa, 3 file tạo, thấy cả quyền và người giám sát platform tự thêm) → duyệt → v2, có principal của hai agent và
  người mới; sửa một câu → thẻ một hunk → v3; người mới thấy phòng và chat được với agent mới; xóa file agent bị chặn, không có
  thẻ (ảnh chụp không đưa vào repo).
- Sửa trong lúc chạy browser: nhãn thẻ ghi agent và skill bằng id ("tạo agent X") để chip agent không nằm giữa path; `people.yaml`
  bỏ trường null.
- Còn lại: một lượt onboard team bằng model thật ở máy owner.
