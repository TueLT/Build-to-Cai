# SPEC 063 — Quy ước đặt tên tool, effect, skill và năng lực tool

- Trạng thái: **Draft — chờ Project Lead duyệt.** §1–§3 đã cài trên nhánh làm việc (chưa merge).
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: platform core; Template `green_sm_fleet` (đổi tên theo quy ước).
- Người/ngày phê duyệt: chưa có.

## Mục tiêu

Tên tool, effect và skill hiện trộn bốn kiểu: thuật ngữ nội bộ (`retrieve_evidence`), động từ đứng đầu (`read_metrics`,
`find_meeting_time`), dịch vụ đứng đầu (`sheets_outline`) và id tiếng Việt không dấu (`chi_so_san_sang_xe`,
`sheet_ghi_de_o`, `lap-ke-hoach`). Debug khó vì cùng một việc mang nhiều tên (tool `plan` nhưng function
`propose_plan`), và một tool làm cả đọc lẫn ghi (`conversation_files`). Spec này chốt **một quy ước tiếng Anh** và đổi
tên toàn bộ một lần.

## Ngoài phạm vi

- Không đổi hành vi, quyền, luật duyệt hay dữ liệu trả về (ngoài hai lần tách tool ở §2).
- Không đổi tên định danh nội bộ không hiện cho người dùng/admin (outcome kind `plan_proposal`, field
  `knowledge_query`/`conversation_files_query`, method port `read_metrics`/`retrieve_evidence`/`read_file`, bảng DB
  `conversation_files`, khóa context `conversation_files`, tên test).
- Không thêm alias tên cũ (PoC): Template/run cũ phải seed lại (mục Tương thích).
- §3 không đổi: quy ước tên ở §1, quyền dùng tool (agent.execute ∩ bind), luồng effect/duyệt của Spec 022/054.

## §1. Quy ước đặt tên

1. **Tool id**: tiếng Anh, `<namespace>_<verb>[_<object>]`; namespace là dịch vụ hoặc tài nguyên (`knowledge`, `files`,
   `sandbox`, `metrics`, `calendar`, `fleet`, `drive`, `sheets`, `plan`, `skill`, `task`, `template`). Động từ chọn trong:
   `search, list, read, describe, export, get, create, update, delete, run, save, send, find, load, join, request`.
2. **Một tên xuyên suốt**: tool id = tên function model thấy = tên trong `tools.yaml` = span tracing `tool:<id>` = khóa
   nhãn hoạt động (`progress.tool.<id>` ở backend, map `BUILT_IN` ở `turnSummary.ts`).
3. **Đọc và ghi là tool riêng** (tier rủi ro riêng).
4. **Effect `kind: tool`** dùng đúng tool id làm `effect_type` (validator không cấm trùng tên tool/effect: grant tool sinh
   theo `tool.execute` trên tool id, grant effect theo `effect:<effect_type>`).
5. **Skill id**: tiếng Anh, kebab-case, dạng gerund (động từ + `-ing`); `name` hiển thị tiếng Anh. Mô tả tool và thân
   skill giữ tiếng Việt; chỉ đổi tên tool/skill được nhắc trong đó.
6. **Function điều khiển** giữ dạng động từ đứng đầu (`delegate`, `ask_requester`, `ask_member`, `ask_parent`,
   `answer_child`, `request_access`, `propose_effect`, `request_step_approval`, `open_debate`, `assess_debate`,
   `summarize_debate`, `final_answer`, `report_failure`), trừ hai built-in là tool: `plan_update`, `task_join`.

Lý do:

- Anthropic, *Writing effective tools for agents* (https://www.anthropic.com/engineering/writing-tools-for-agents):
  "namespacing tools by service (e.g., `asana_search`, `jira_search`)" và "by resource (e.g., `asana_projects_search`,
  `asana_users_search`)" giúp agent chọn đúng tool; "Make sure each tool you build has a clear, distinct purpose";
  tool trùng/chồng chức năng làm agent phân tán.
- Anthropic, *Skill authoring best practices* (https://platform.claude.com/docs/en/agents-and-tools/agent-skills/best-practices):
  "Consider using gerund form (verb + -ing) for Skill names" (`processing-pdfs`, `analyzing-spreadsheets`); `name` chỉ
  chữ thường, số, gạch nối, tối đa 64 ký tự; tránh "Inconsistent patterns within your skill collection".
- Claude Code đặt tên tool theo tài nguyên đứng trước (`TaskCreate`, `TaskUpdate`, `CronCreate`): cùng tài nguyên thì
  cùng tiền tố, danh sách tool tự nhóm theo tài nguyên.

### Bảng đổi tên đã áp dụng

Built-in (core):

| Cũ | Mới |
|---|---|
| `retrieve_evidence` | tách: `knowledge_search` + `knowledge_read` (§2) |
| `code_sandbox` | `sandbox_run` |
| `conversation_files` (op list/read/write/keep) | tách: `files_list`, `files_read`, `files_save` (§2) |
| `read_file` | bỏ — gộp vào `files_read` (§2) |
| `read_metrics` | `metrics_query` |
| `memory` | `memory` (giữ — theo schema tool memory của Claude) |
| `plan` (function `propose_plan`) | `plan_update` (cả tool id và function) |
| `load_skill` | `skill_load` |
| `join_task` (function, outcome kind, node graph) | `task_join` |
| `find_meeting_time` | `calendar_find_free_slots` |
| `template_change` | `template_request_change` |

MCP `fleet-db` (tool id Template = tên ở server; khóa miền trong DB giữ nguyên):

| Cũ | Mới |
|---|---|
| `describe_tinh_trang_xe` / `export_tinh_trang_xe` | `fleet_describe_vehicles` / `fleet_export_vehicles` |
| `chi_so_san_sang_xe` / `xe_chua_san_sang` | `fleet_get_readiness` / `fleet_list_unready_vehicles` |
| `describe_ha_tang_sac` / `export_ha_tang_sac` / `chi_so_tram_sac` | `fleet_describe_charging` / `fleet_export_charging` / `fleet_get_station_metrics` |
| `describe_nhu_cau_khu_vuc` / `export_nhu_cau_khu_vuc` / `chi_so_dap_ung_nhu_cau` | `fleet_describe_demand` / `fleet_export_demand` / `fleet_get_demand_fulfillment` |
| `describe_kpi` / `export_kpi` | `fleet_describe_kpi` / `fleet_export_kpi` |

MCP Google (tool id Template; tên ở server đổi cùng, trừ hai ngoại lệ ghi rõ):

| Cũ | Mới (tool id) | Tên ở server |
|---|---|---|
| `drive_list_folder` | `drive_list` | `drive_list` (họ cá nhân `personal_drive_list`) |
| `drive_search`, `drive_read` | giữ | giữ |
| `sheets_outline` | `sheets_describe` | `sheets_describe` |
| `sheets_read_rendered` | `sheets_read` | **giữ `sheets_read_rendered`**: server đã có `sheets_read` (giá trị ô thô, dùng ở trang Kết nối và test) |
| `sheets_update_values` / `sheets_append_values` | `sheets_update_cells` / `sheets_append_rows` | như tool id |
| `sheets_insert_rows` / `sheets_delete_rows` / `sheets_set_note` | giữ | giữ |
| `sheets_format_range` | `sheets_format_cells` | `sheets_format_cells` |
| `personal_calendar_list_events` / `_create_event` / `_update_event` / `_delete_event` | `calendar_list_events` / `calendar_create_event` / `calendar_update_event` / `calendar_delete_event` | **giữ `personal_calendar_*`**: cùng server có họ org `calendar_*` (tài khoản của org, Spec 032); tiền tố `personal_` là họ tài khoản |

Effect (`templates/green_sm_fleet/effects.yaml`):

| Cũ | Mới |
|---|---|
| `sheet_ghi_de_o`, `sheet_them_dong_cuoi`, `sheet_chen_dong`, `sheet_xoa_dong`, `sheet_dinh_dang`, `sheet_ghi_chu` | `sheets_update_cells`, `sheets_append_rows`, `sheets_insert_rows`, `sheets_delete_rows`, `sheets_format_cells`, `sheets_set_note` |
| `lich_hop_tao`, `lich_hop_doi`, `lich_hop_huy` | `calendar_create_event`, `calendar_update_event`, `calendar_delete_event` |
| `canh_bao_doi_xe` | `fleet_send_alert` |
| `giao_viec_xuong` | `task_assign` |

Skill (`templates/green_sm_fleet/skills/`, vẫn là file `.md` phẳng):

| Cũ | Mới | `name` |
|---|---|---|
| `lap-ke-hoach` | `planning-work` | Planning work and step cards |
| `conversation-files` | `managing-conversation-files` | Managing conversation files |
| `sandbox-data-analysis` | `analyzing-data` | Analyzing data in the sandbox |
| `phan-tich-nguyen-nhan` | `analyzing-kpi-root-causes` | Analyzing KPI root causes |
| `lap-lich-bao-duong` | `scheduling-maintenance` | Scheduling maintenance |
| `danh-gia-canh-bao` | `evaluating-shift-alerts` | Evaluating shift-start alerts |
| `chi-so-tinh-trang-xe` | `computing-vehicle-metrics` | Computing vehicle metrics |
| `chi-so-ha-tang-sac` | `computing-charging-metrics` | Computing charging metrics |
| `chi-so-nhu-cau` | `computing-demand-metrics` | Computing demand metrics |

Fixture test (`backend/tests/fixtures/templates/_sample*`): áp các đổi tên built-in; skill `conversation-files` /
`sandbox-data-analysis` của `_sample_sandbox` đổi như Template thật; id riêng của fixture (`ticket_lookup`,
`ticket_export`, `stock-review`, `ticket-triage`, `assign_task`…) và Template inline trong test (`meeting_create`,
`personal_calendar_*` của `_sample_b`/`test_meeting_flow`) giữ nguyên.

## §2. Hai lần tách tool

### `knowledge_search` + `knowledge_read` (thay `retrieve_evidence`)

- `knowledge_search(query, corpus_refs, filter_refs)`: tìm đoạn trích theo câu truy vấn trên corpus `indexed` được bind
  và được phép. Không nhận `section_refs`.
- `knowledge_read(section_refs)`: đọc nguyên văn section của corpus `outline` theo `section_ref` lấy từ mục lục.
- Cùng một router corpus (`KnowledgeRouter`), cùng `KnowledgeQuery` nội bộ, nên **quyền theo corpus, điểm dừng chờ duyệt
  của corpus `requires_approval`, nguồn/evidence** không đổi. Validator outcome từ chối `knowledge_search` có
  `section_refs` và `knowledge_read` không có `section_refs`.
- Template: agent bind corpus `outline` phải bind `knowledge_read` (thay điều kiện cũ "cần `retrieve_evidence`"); tạo
  agent mới chỉ gắn được `knowledge_search` khi có corpus `indexed`, `knowledge_read` khi có corpus `outline`.
- Luật evidence (`rules.yaml`): kết quả knowledge mọi chiến lược tính cho cả `tool: knowledge_search` và
  `tool: knowledge_read` (ADR 010 §2: agent không biết chiến lược nằm sau corpus).

### `files_list` / `files_read` / `files_save` (thay `conversation_files` và `read_file`)

- `files_list()`: op `list` cũ — file của hội thoại (gốc, khả dụng) và file của yêu cầu.
- `files_read(file_id | name, offset, limit)`: op `read` cũ **và** toàn bộ việc `read_file` làm: file văn bản đính kèm
  được đưa cho run (tin nhắn/reply của run, `input_refs`) đọc qua `FileReader` như cũ — quyền theo nguồn
  `file:<file_id>`, evidence `file:<file_id>`, không chép vào `/work`. File khác (`rf_…`, file hội thoại chưa đưa cho
  run, bảng/nhị phân) đi đường `conversation_files` cũ (lấy vào `/work`, bảng chỉ trả metadata). `file_id` nhận tới 64
  ký tự, có thể kèm tiền tố `file:` như `FileQuery` cũ.
- `files_save(name, content | file_id)`: có `content` = op `write` cũ (lưu text thành file mới của hội thoại); có `file_id`
  `rf_…` = op `keep` cũ. Vẫn không xóa/ghi đè, vẫn không qua effect (ngoại lệ 08/10/2026).
- Quyền dùng tool: `source.read` trên **chính tool** (`files_list`/`files_read`/`files_save`), sinh từ binding như trước.
  Kết quả mang `tool_id` theo tool; span tracing `tool:files_<op>`. Attachment `readable=true` khi agent bind
  `files_read`.

## Tương thích

- §3: migration 0060 (`template_blobs`), 0061 (`routines.weekdays`, `deleted_at`), 0062 (memory `owner_id`, path cũ vào
  `/memories/shared/`): `npm run db:migrate`. Template phải seed lại để skill thành thư mục và byte script vào kho blob
  (khởi động lại `npm run dev:all` hoặc seed tay như dưới). Run đã pin trước đó vẫn chạy (skill phẳng, không file kèm).

- Không có bảng alias. Template version cũ và run cũ đã pin snapshot không resolve được tên cũ. Loader/validator báo rõ
  tên built-in cũ: "tool `retrieve_evidence` đổi tên thành `knowledge_search`/`knowledge_read` (Spec 063)" (chỉ gợi ý,
  không chạy). Tên connector/effect/skill của Template không có gợi ý trong core (core không chứa tên riêng của kịch bản).
- `DERIVATION_VERSION` của policy tăng lên 16 (resource grant theo tên mới).
- Sau khi cập nhật: khởi động lại `npm run dev:all` (MCP server fleet-db/Google phải chạy code mới để discover tên
  mới; dev:all thấy file Template đổi thì tự seed version mới), hoặc seed tay
  `npm run template:seed -- templates/green_sm_fleet --org org-green-sm --people configs/environments/local/people-green-sm.yaml --force-new-version`;
  rồi `npm run dev:clear-chats` để bỏ run/hội thoại pin tên cũ.

## §3. Skill thư mục, skill văn phòng, thẻ tải xuống, routine, notify, memory (đã cài, chờ duyệt)

Phần này ghi lại đúng những gì đã cài trên nhánh làm việc (chưa merge). Các lựa chọn đã chốt với người phụ trách trong
trao đổi; chỗ còn là đề xuất ghi rõ "đề xuất".

Nguồn tham khảo:

- Anthropic, *Agent Skills — overview* (https://platform.claude.com/docs/en/agents-and-tools/agent-skills/overview):
  skill là thư mục có `SKILL.md` (front matter `name`, `description`) và file kèm (tài liệu tham khảo, script, tài
  nguyên); nạp theo ba mức (progressive disclosure): metadata luôn trong context, thân `SKILL.md` khi skill khớp việc,
  file kèm chỉ khi cần; script chạy được mà không cần đưa nội dung vào context.
- Anthropic, *Memory tool* (https://platform.claude.com/docs/en/agents-and-tools/tool-use/memory-tool): thư mục
  `/memories`, sáu lệnh view/create/str_replace/insert/delete/rename; ứng dụng tự quyết cách lưu và phạm vi.
- Claude Code: tool `CronCreate` (lịch chạy định kỳ do agent tạo khi người dùng yêu cầu) và `PushNotification` (agent
  gửi thông báo cho người dùng) — làm mẫu cho `routine_*` và `notify`.
- openai/skills (https://github.com/openai/skills, Apache-2.0): skill `spreadsheet`, `doc` được phỏng theo (giữ
  `LICENSE.txt`, ghi "phỏng theo …, đã sửa đổi"). Không dùng skill tài liệu của Anthropic (giấy phép source-available).

### §3.1 Skill là thư mục (C1)

- Layout: `templates/<t>/skills/<skill_id>/SKILL.md` (front matter như cũ: `skill_id`, `name`, `description`,
  `required_tools`) + tùy chọn `references/`, `scripts/`, `assets/`. File text khác ở gốc (vd `LICENSE.txt`) tính như
  `references/`. Skill phẳng cũ `skills/<skill_id>.md` vẫn đọc được; export luôn ghi dạng thư mục.
- Lưu trữ: SKILL.md và mọi file text ngoài `scripts/`/`assets/` nằm trong nội dung Template (`Skill.references`, version
  cùng Template, sửa được ở màn Template). Byte `scripts/`/`assets/` nằm trong kho blob của org (Spec 064, sha256); nội
  dung Template giữ manifest `Skill.files` `{path, sha256, size}`. Hai field rỗng thì không ghi (digest Template cũ giữ
  nguyên).
- Ghi version (`template.store._insert_version`): blob trước (`put`; Template dựng từ DB thì digest phải đã có trong kho,
  thiếu → từ chối, seed lại), rồi dòng `template_blobs(org_id, digest, template_version)` (migration 0060) cùng
  transaction với version. `BlobGarbageCollector` coi digest có dòng `template_blobs` là còn sống → run đã pin version cũ
  vẫn có file.
- Trần (đề xuất): một file ≤ `CAI_TEMPLATE_SKILL_FILE_MAX_BYTES` (1 MB), cả thư mục ≤ `CAI_TEMPLATE_SKILL_MAX_BYTES`
  (5 MB); kiểm ở `validate_template` (cả Template sửa ở màn Template). Tên file: `[A-Za-z0-9._-]`, ≤ 5 tầng, không file
  ẩn; `__pycache__`/`.pyc` bị bỏ qua; file ngoài `scripts/`/`assets/` phải là UTF-8. Script text được quét secret như
  thân skill.
- Trần token tổng SKILL.md của một agent (đề xuất, **đổi giá trị Project Lead đã duyệt 25/09/2026**): 6.000 → 12.000
  (`CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS`), vì prompt native chỉ còn danh sách skill (Spec 062 D24). Không nâng thì A01 của
  `green_sm_fleet` không bind được skill văn phòng + `remembering`.
- Pin: `RuntimeSnapshot.skill_files` (skill_id → text + manifest) chỉ ghi khi có skill bind mang file kèm.
- `skill_load(skill_id)` trả thân SKILL.md **kèm danh sách file kèm** (path, cỡ) và nhắc vị trí trong sandbox;
  `skill_load(skill_id, path)` trả một file text (`references/…` từ snapshot; `scripts/…` đọc từ kho blob), cắt ở 60.000
  ký tự; file nhị phân → lỗi có cấu trúc. Chỉ skill bind cho chính agent.
- Sandbox (backend docker): mỗi lần `sandbox_run`, `scripts/`/`assets/` của mọi skill bind cho agent gọi được chép (theo
  digest) vào `<CAI_SANDBOX_WORKSPACE_DIR>/.skills/<root_run_id>/<skill_id>/` và mount **chỉ đọc** ở
  `/work/skills/<skill_id>/` (container ghi label `cai.skills`; container cũ thiếu mount được tạo lại). Thư mục nằm ngoài
  run files area nên không bị harvest; dọn cùng container. Backend hosted (`openai_code_interpreter`) **chưa** mount file
  skill (file gắn phẳng vào container của provider, không đặt được đường dẫn) — hạn chế đã biết.
- Màn Template: SKILL.md và file text sửa tại chỗ (mục "Tệp kèm của kỹ năng"); `scripts/`/`assets/` liệt kê tên, cỡ, xem
  được nếu là text (`GET /api/v1/admin/template-config/skill-file`, cùng quyền `role.manage` như đọc cấu hình); đổi manifest
  → 422 `skill_files_locked` (sửa thư mục rồi seed lại).
- Đã chuyển sang thư mục (nội dung giữ nguyên): 9 skill của `green_sm_fleet`, skill của `_sample`, `_sample_b`,
  `_sample_sandbox`.

### §3.2 Skill văn phòng (C2)

Chạy trên `sandbox_run` (image sẵn có python-docx, python-pptx, openpyxl, pandas, matplotlib; không LibreOffice, không
Node, không tạo PDF). Thân tiếng Việt, id/tên tiếng Anh; mỗi skill kết thúc bằng: mở lại file kiểm cấu trúc rồi lưu bằng
`files_save` (file_id `rf_…`).

| skill_id | Nội dung | Nguồn |
|---|---|---|
| `creating-xlsx` | Quy tắc bảng tính (kiểu số/ngày, công thức, định dạng, sheet "Nguồn và giả định"), ví dụ openpyxl trong `references/` | phỏng theo openai `spreadsheet` (+ `LICENSE.txt`) + quy tắc của PR #143 |
| `creating-docx` | Bố cục Word (kết luận trước, heading, bảng số căn phải, mục "Nguồn và giả định"), `scripts/docx_helpers.py` | phỏng theo openai `doc`, bỏ bước render ảnh (+ `LICENSE.txt`) + PR #143 |
| `creating-pptx` | Một ý một slide, ≤ 6 gạch, `scripts/deck.py` (tiêu đề, gạch đầu dòng, bảng, ảnh biểu đồ, nguồn; 16:9) | tự viết (python-pptx), không PptxGenJS |
| `filling-document-templates` | Điền **bản sao** mẫu docx/xlsx requester gửi (`{{key}}`, ô có tên), `scripts/fill_template.py` | từ `xuat-file-theo-mau.md` của PR #143 |

Bỏ mọi tham chiếu `create_docx`/docgen MCP/`render_document`/`code_sandbox` (không tồn tại). Bind cho A01–A04 (agent có cả
`sandbox_run` và `files_save`; A05 không có `files_save`).

### §3.3 Thẻ tải xuống dưới câu trả lời (C3)

Mọi file lưu bằng `files_save` trong một yêu cầu (cả agent con) hiện thành thẻ "📄 tên · cỡ · Tải xuống" dưới **câu trả
lời cuối** của yêu cầu (`msg:<run gốc>:final`), dùng lại `Message.attachments` + `MessageAttachments` (không đổi contract).
`task_services.files.saved_file_cards` gom file `origin = agent` có `source_run_id` trong cây run gốc. Tin bị ẩn vì mất
quyền nguồn (hoặc chỉ hiện chữ đã chia sẻ) không có thẻ; tải về vẫn kiểm quyền ở `GET /files/{file_id}/content`. Panel file
hội thoại vẫn liệt kê mọi file.

### §3.4 Routine do agent tạo (C4)

- Built-in `routine_list` (đọc, không duyệt) và `routine_create`/`routine_update`/`routine_delete` (requester duyệt).
- Tạo/sửa/xóa là **effect của platform**: lời gọi function thành đề xuất effect (`proposal.action` = tool id,
  `recipient_ref = tool:<tool_id>`, `payload.fields` scalar — `weekdays` dạng `"1,2,3,4,5"`), đi đúng đường effect
  `kind: tool` (Spec 022): thẻ duyệt, chế độ Tự động qua bộ duyệt tự động (ADR 014), gate binding, receipt, audit
  `effect.intent`/`effect.result`, kết quả về context để agent làm tiếp. Catalog effect thêm effect này khi agent bind tool
  (không khai trong `effects.yaml`).
- Thực thi gọi đúng `RoutineServices.create`/`update`/`delete` dưới danh tính requester (cùng authorize/audit với
  `/routines`): chỉ routine của requester; cần `routine.configure` (owner rule) và `agent.execute` trên agent đích. Agent
  đích mặc định là agent gọi. Idempotency key = `effect_key`.
- Lịch: `HH:MM` + timezone + `weekdays` (ISO 1–7; trống = mọi ngày). Migration 0061: `routines.weekdays SMALLINT[]`,
  `routines.deleted_at` (xóa mềm: ẩn khỏi API, không chạy, giữ occurrence). Routine sinh từ trigger của Template không xóa
  được (tắt thay vì xóa). API `/routines` và form routine có `weekdays`. Không thêm route DELETE.

### §3.5 `notify` (C5)

- Built-in `notify(message)`: thông báo chuông kind `agent.message` ("<tên agent>: <nội dung>", bấm mở hội thoại của run).
- Người nhận **chỉ** là requester của run (`runs.initiator_id`; run con giữ requester của run gốc; run của routine =
  người tạo routine). Không có đối số người nhận; nhắn người khác vẫn chỉ qua effect đã duyệt. Không cần duyệt; trần
  `CAI_NOTIFY_MAX_PER_RUN` (mặc định 3) mỗi run; audit `agent.notify`.
- Routine: bỏ thông báo tự động khi chạy thành công ("Routine đã có kết quả…"); chạy lỗi (run gốc `failed`) vẫn tự báo người
  tạo (`routine.failed`, không trùng `request.failed` của worker).
- Green SM: A01 có `routine_*` + `notify` (instructions mục "Lịch chạy định kỳ"); A05 có `notify` (báo quy tắc chưa đánh giá
  được do thiếu dữ liệu).

### §3.6 Memory hai kho (C6)

- `/memories/shared/…` (kiến thức làm việc của agent, ai dùng agent cũng thấy) và `/memories/user/…` (sở thích của requester
  hiện tại; chỉ người đó và agent khi làm việc cho người đó; kể cả admin không thấy). Migration 0062: `owner_id` trên
  `memory_files`/`memory_file_revisions`, path cũ chuyển vào `/memories/shared/`.
- Chỉ mục đầu run: `MEMORY.md` của kho chung + của requester (cùng trần). Run con làm việc cho requester của run gốc.
- Kho riêng không thành evidence/nguồn cite. Tab Memory: hai nhóm; người xem chỉ thấy kho riêng của chính mình (cần
  `agent.execute`), kho chung theo `memory.read`/`memory.write` như cũ.
- Core chỉ còn một dòng trung tính; quy tắc khi nào ghi nằm ở skill Template `remembering` (Green SM). `memory` +
  `remembering` bind cho A01–A04.

## Acceptance criteria

- `BUILTIN_TOOL_DEFINITIONS`, function native, `tools.yaml` của Template, span `tool:<id>` và nhãn hoạt động dùng cùng
  tên trong bảng §1.
- Template `green_sm_fleet` và fixture `_sample*` validate với tên mới; tên built-in cũ bị từ chối kèm gợi ý.
- `knowledge_read` đọc section outline với cùng nguồn/quyền như `retrieve_evidence(section_refs)`; `files_read` đọc file
  đính kèm như `read_file` cũ.

- §3: skill dạng thư mục load/export đúng byte (trừ SKILL.md dựng lại), `skill_load(id, path)`, GC giữ blob mà Template
  version tham chiếu, skill phẳng cũ vẫn đọc được; routine tạo qua đề xuất → duyệt → occurrence đúng ngày trong tuần;
  `notify` chỉ tới requester/người tạo routine, routine thành công không tự báo, lỗi vẫn báo; kho memory riêng không lộ
  cho người khác (kể cả admin); thẻ tải xuống dưới câu trả lời cuối kèm file agent con; mỗi skill văn phòng chạy script
  trong image sandbox thật và mở lại file hợp lệ.

## Verification

`npm run build`, `npm test` (vitest chạy trong `apps/web`), `npm run test:api`, `npm run test:db` (DB test riêng). Kết quả
ghi trong báo cáo của lần cài đặt; E2E chưa chạy (kịch bản model đã đổi tên).
