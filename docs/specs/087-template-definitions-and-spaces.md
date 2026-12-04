# SPEC 087 — Một Template cho nhiều org: định nghĩa, org con (space) và thư viện

- Trạng thái: **Approved** 16/10/2026, cùng [ADR 016](../decisions/016-template-definitions-and-child-orgs.md) (thay mục
  "Một cấp" của [ADR 009 §2](../decisions/009-platform-first-scope-reset.md)). Owner đã trả lời mọi câu hỏi thiết kế (mục
  [Đã chốt](#đã-chốt-với-owner-16102026)). Giai đoạn 1 đã merge (PR #209); giai đoạn 2: bước 1 (danh tính nhiều org) và
  bước 2 (Spaces) đã merge (PR #213), bước 3 (kết nối, ticket, làm mới corpus của space) đã merge (PR #214). Bổ sung
  17/10/2026 (owner yêu cầu trong thread): GSM khai slot thư mục Drive và có space "Ban Quản lý đội xe" mở sẵn ở dev local
  (§11). Bộ chọn Template trong trình sửa (§5): owner yêu cầu làm ngày 18/10/2026, đã làm (kèm `template:seed
  --definition-only` để org gốc sở hữu Template nó không dùng). Sửa 19/10/2026 (owner, trong thread): org gốc chỉ chạy
  Template quản trị, GSM là định nghĩa, mọi việc đội xe chạy trong space "Ban Quản lý đội xe" (§11).
- Issue/PR: PR #209 (spec + ADR + code giai đoạn 1, migration 0071); giai đoạn 2: PR #213 cho danh tính nhiều org (§7,
  migration 0073) và Spaces (§6), PR #214 cho kết nối và ticket (§8–§9, migration 0074); một PR sau cho bộ chọn
  Template (§5)
- Owner và nhóm phối hợp: BE + FE + AI/Template
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, 16/10/2026 (trong thread)
- Bước trong Scope: bước 4 (Template, member, assignment). Theo AGENTS.md, bước này cần spec được duyệt trước khi code.
- Phụ thuộc:
  - [Spec 084](084-artifact-naming.md) (đã merge, PR #205): spec này dùng tên mới (`artifacts/`, `TemplateArtifact`).
  - Phần danh tính của Spec 072 (PR #200, chưa merge): spec này tự đưa phần đó vào, kèm bản sửa cho các lỗi đã ghi khi
    review PR #200 (§7). Spec này **thay** Spec 071 (tạo Template = tạo org) và không lấy Spec 073 (clone).
- Thay bản nháp `/mnt/project-files/specs/drafts/template-architecture.md` (chỉ còn là lịch sử).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `05c1af6`.

## Bối cảnh

Hiện nay một Template gắn với đúng một org, và nội dung của nó trộn phần định nghĩa với giá trị riêng của nơi dùng.

- **Template = org.**
  - `template_versions` và `template_current` lấy `org_id` làm khóa (`backend/persistence/schema.py:132-163`).
  - Mọi lần ghi version đều đi qua `_insert_version`, hàm này lấy org từ chính nội dung Template (`template.org_id`,
    `backend/template/store.py:115-138`).
- **Giá trị riêng của nơi dùng nằm trong nội dung Template:**
  - `org_id` (`TemplateMeta.org_id`, `backend/template/model.py:759`).
  - Resource dạng `org:org-green-sm` ở 8 dòng của `templates/green_sm_fleet/roles.yaml`. Validate chỉ nhận đúng org của
    Template (`backend/template/validate.py:268-270`, `:296-305`). Evaluator đòi
    `context.org_id == resource.org_id == policy.org_id` (`backend/governance/auth/evaluator.py:106`).
  - Id thư mục Drive khai dạng `env:GSM_DRIVE_*` trong `connector_scopes` của agent và `source.params` của corpus. Giá trị
    `env:` đọc từ môi trường của deployment (`backend/integrations/mcp_client.py:224-239`,
    `backend/integrations/tool_scopes.py:94`, `backend/knowledge/drive_corpus.py:117-120`), nên mọi org trên cùng một
    deployment dùng chung một giá trị.
  - Mỗi tool binding chép `auth_ref: env:…` từ danh mục connector vào nội dung (`templates/green_sm_fleet/tools.yaml`;
    `backend/task_services/connectors.py:358-381`). Đó là tham chiếu credential nằm trong Template.
- **Mỗi người chỉ ở một org.**
  - Khóa chính của `principals` là `principal_id` (`backend/persistence/schema.py:166-181`).
  - Agent cũng là principal, nên id agent là duy nhất trên toàn hệ thống. Seed Template sang org khác gặp
    `PrincipalConflict` (`backend/template/store.py:204-208`).
  - `google_identities` có `UNIQUE(email)` và `UNIQUE(sub)` trên toàn hệ thống (`schema.py:1281-1297`).
  - `org_of_user(verified_user_id)` trả đúng một org (`backend/persistence/identity.py:89`).
- **Kết nối Google gắn theo org.**
  - Token store của MCP Google dùng key `org_id` cho tài khoản org và `<org_id>/<subject>` cho tài khoản cá nhân
    (`tools/mcp_google/oauth.py:121-126`).
  - Header `X-Cai-Org-Id` dựng ở một chỗ (`backend/integrations/mcp_client.py:71`, `:279-280`); org lấy từ
    `template.org_id` hoặc `run.org_id` ở các nơi gọi liệt kê ở §8.
- **Skill và artifact dựng sẵn được copy vào từng version.** Thân skill nằm trong JSON của version. Byte của `scripts/`,
  `assets/` và artifact nằm trong kho blob, phân theo org, không dùng chung giữa các org
  (`backend/persistence/blobs.py:6`, `backend/template/store.py:93-112`).

**Ví dụ.** Một trường đại học dạy môn IT101, mỗi giảng viên cần một không gian riêng. Các không gian giống nhau về agent,
role và skill, chỉ khác thư mục Drive và người. Hôm nay mỗi giảng viên cần một bản copy Template và một org riêng, và mỗi
lần sửa IT101 phải sửa lại từng bản copy.

## Mục tiêu

1. **Một Template dùng cho nhiều org.** Template không còn `org_id`. Giá trị riêng của nơi dùng trở thành **slot** do nơi
   dùng điền.
2. **Org cha mở org con.** Admin org cha mở org con (space) từ một Template và một version cụ thể, điền slot rồi gắn
   người. Org con giữ nguyên version đó cho đến khi admin nâng.
3. **Thư viện của org cha.** Skill và artifact dựng sẵn có version bất biến, và Template ghim từng version.
4. **Đăng nhập một lần.** Admin đăng nhập Google một lần cho kết nối org, và mỗi người đăng nhập một lần cho mọi space của
   mình.
5. **Một người ở nhiều space.**
6. **Runtime giữ nguyên.** Org con vẫn đọc một Template version của chính nó, đúng định dạng hiện nay. Policy, run
   pinning, routine, corpus và gateway không đổi cách đọc.
7. **GSM chạy như cũ.** GSM là org gốc dùng Template của chính nó; admin sửa Template với trải nghiệm như hiện nay.
8. **Dữ liệu cũ chuyển sang mô hình mới** bằng migration, không bắt seed lại (cùng hướng owner chọn ở Spec 084 Q6).

## Ngoài phạm vi

- Nhiều hơn hai cấp. Chỉ có org gốc và org con; IT101 chỉ là tên Template.
- Sửa cấu hình riêng trong một org con (override cục bộ). Giảng viên muốn đổi gì thì gửi ticket.
- Admin org cha đọc nội dung trong org con (chat, run, task, file, knowledge).
- Tách các lớp học trong cùng một space. Role phủ cả space.
- Dùng chung byte blob giữa các org. Bản dựng copy byte sang org con; dedup để sau.
- Kho blob S3/MinIO.
- Màn Thư viện riêng, và tạo Template mới bằng UI (Scope §6).
- Ghim "latest" trong thư viện.
- Chia sẻ Template hoặc thư viện giữa hai org gốc. Export/import vẫn là cách duy nhất.
- Telegram cho người ở nhiều org (Telegram đã ngừng dùng).
- Template trường đại học trong `templates/`. Quan hệ cha/con chỉ kiểm bằng fixture test.

## Đã chốt với owner (16/10/2026)

- Org con là org thật, có `org_id` riêng. 66/69 bảng đã có `org_id`, không thêm cột "space".
- Mỗi giảng viên có một org con. Chỉ admin mở org con. Giảng viên giữ role tương đương `quan-ly-doi-xe` của GSM: dùng và
  giám sát agent, không có `agent.configure`, muốn đổi gì thì gửi ticket.
- Hai cấp: trường, rồi space của giảng viên.
- Org con ghim version; admin nâng version một cách chủ động.
- Admin org cha không đọc được dữ liệu không phải cấu hình trong org con; chỉ quản lý và xem số tổng.
- Các lớp của một giảng viên dùng chung một space.
- Thư viện dùng tham chiếu kèm version ghim; byte lưu trên đĩa local qua kho blob của Spec 064.
- Thẻ HTML là **artifact**; widget là ô trên workspace (Spec 084, đã làm).
- Hai loại kết nối như hiện nay: kết nối org do admin làm, kết nối cá nhân do từng người làm. Mỗi người đăng nhập một lần
  là dùng được ở mọi space. Template giữ quyền dùng tool; kết nối chỉ giữ tài khoản.
- Ticket tạo trong space đi vào hàng đợi của trường, kèm trích đoạn chat do người gửi tự chọn (§9).
- Chỉ admin thêm, bớt người trong space. Giảng viên cần thêm người thì gửi ticket.
- Không dựng Template trường đại học; chỉ chuyển GSM sang kiến trúc mới.
- Spec này tự đưa phần danh tính của Spec 072 vào (§7).
- Thành viên space luôn là thành viên trường (nêu với owner 16/10, không bị phản đối).
- Làm giai đoạn 1 và 2 trước; thư viện (giai đoạn 3) để sau, thiết kế §12 giữ nguyên (Q1).
- Hàng rào cứng: admin trường không được tự thêm mình vào space (Q2).

## Thiết kế

### 1. Mô hình

```mermaid
flowchart TB
  subgraph DEP["Deployment"]
    D1["Code tool, danh mục connector, kho blob, model catalog"]
  end
  subgraph ROOT["Org gốc: trường hoặc GSM"]
    TD["Template: định nghĩa có version, khai slot"]
    LIB["Thư viện: skill, artifact có version"]
    CON["Kết nối: tài khoản Google org và cá nhân"]
    PPL["Người: mọi thành viên"]
  end
  subgraph CHILD["Org con: space của giảng viên"]
    REC["Bản ghi org: cha, Template@version, giá trị slot"]
    EFF["Template hiệu lực: bản dựng, định dạng hiện nay"]
    RT["Dữ liệu runtime: chat, run, file, knowledge"]
  end
  TD -- "ghim version" --> REC
  LIB -- "Template ghim item@version" --> TD
  REC -- "render" --> EFF
  EFF --> RT
  CON -. "gateway gửi org gốc" .-> RT
  PPL -. "thành viên space là tập con" .-> REC
```

| Nằm ở | Gồm | Thay đổi khi |
|---|---|---|
| Org gốc | Template, thư viện, kết nối, người | Mỗi lần sửa tạo một version bất biến |
| Org con: bản ghi org | Template@version, giá trị slot, thành viên và role | Admin org cha mở, điền slot, nâng version |
| Org con: Template hiệu lực | Bản dựng từ dòng trên | Dựng lại khi mở, nâng version hoặc đổi slot |

**Org gốc dùng Template của chính nó** (như GSM) là trường hợp đặc biệt của cùng mô hình: org đó vừa sở hữu vừa ghim
Template, và không có cha.

**Cách các nền tảng khác làm** (trích dẫn ở [mục cuối](#nguồn-tham-khảo-ngành)): định nghĩa đi trong gói, giá trị điền theo
từng nơi dùng (Power Platform environment variables, Helm values); gói chỉ tên connector, nơi dùng gắn kết nối thật (Power
Platform connection references, n8n credential placeholders); ghim version module hoặc skill (Terraform, Claude Skills);
thành viên ở cấp tổ chức, workspace là tập con (Slack Enterprise Grid, GitHub Enterprise).

### 2. Dữ liệu (migration mới, số theo head lúc làm)

- **`orgs`**
  - Cột: `org_id` PK, `parent_org_id` (NULL = org gốc, FK về `orgs`), `name`, `template_owner_org_id`, `template_id`,
    `template_version`, `slot_values` JSONB, `status` (`active|disabled`), `created_by`, `version`, `created_at`,
    `updated_at`.
  - Cha phải là org gốc, để giữ đúng hai cấp.
  - Org con chỉ ghim được Template do cha sở hữu. Org gốc chỉ ghim được Template của chính nó.
- **`template_defs`**
  - Cột: `owner_org_id`, `template_id`, `version`, `content` JSONB, `digest`, `created_by`, `note`, `created_at`.
  - PK `(owner_org_id, template_id, version)`. Bất biến bằng trigger, giống `template_versions`.
  - Byte của skill và artifact trong định nghĩa: bảng `template_def_blobs` (`owner_org_id`, `template_id`, `version`,
    `digest`), thêm vào `blob_references()` (`backend/persistence/blobs.py:222-228`) để GC giữ lại byte.
- **`library_items`, `library_blobs`** (giai đoạn 3, §12)
  - `library_items`: `owner_org_id`, `kind` (`skill|artifact`), `item_id`, `version`, `content` JSONB, `digest`,
    `created_by`, `created_at`. PK `(owner_org_id, kind, item_id, version)`. Bất biến. Lưu lại nội dung có cùng digest thì
    dùng lại version cũ.
  - `library_blobs`: `owner_org_id`, `digest`, `kind`, `item_id`, `version`; thêm vào `blob_references()`.
- **`tickets.source_org_id`** (giai đoạn 2, §9).
- **Không đổi:** `template_versions`, `template_current`, `template_blobs`, `corpora` và mọi bảng runtime. Org con vẫn có
  `template_versions` của riêng nó, chứa bản dựng.

**Chuyển dữ liệu cũ** (cùng migration; mặc định tôi chọn theo hướng owner chọn ở Spec 084 Q6, không bắt seed lại):

- Mỗi org có dòng `template_current` được một dòng `orgs` là org gốc, sở hữu và ghim Template của chính nó.
- Version hiện hành của org đó được chép thành `template_defs` version 1: bỏ `org_id`, đổi `org:<org_id>` của chính org
  thành `org:self`, giữ nguyên các giá trị `env:` (vẫn hợp lệ, §3). Digest tính lại bằng `domain.canonical.content_digest`.
- `template_versions` không bị sửa: bản dựng lại từ định nghĩa này trùng nội dung với version hiện hành, nên render đầu
  tiên không tạo version mới (§4, idempotent).
- Hạ cấp xóa các bảng mới; `template_versions` còn nguyên nên runtime cũ chạy tiếp.

### 3. Định dạng Template (`templates/<name>/`, `format_version: 3`)

- **`template.yaml`:** bỏ `org_id`, thêm `slots`.

  ```yaml
  format_version: 3
  template_id: it101
  name: Trợ giảng IT101
  slots:
    course_folder: {type: drive_folder, required: true, description: Thư mục Drive của giảng viên}
    roster_sheet: {type: drive_file, required: false, description: Danh sách sinh viên}
  ```

- **Kiểu slot:** `drive_folder`, `drive_file`, `text`.
  - Giá trị là id Drive dạng literal (theo `DRIVE_REF_PATTERN`, `backend/template/connectors.py:60-61`), hoặc `env:NAME`
    khi dev local.
  - Kiểm theo kiểu khi điền. Sai kiểu → `422 slot_invalid`.
- **Chỗ được dùng `slot:NAME`:** `connector_scopes.read/write` của agent, `source.params.folder_id` và `file_ids` của
  corpus, `params.allowed_folders` của tool binding.
  - Validate kiểm slot đã khai và kiểu khớp với field.
  - Khai trực tiếp `env:NAME` vẫn hợp lệ, để tương thích ngược.
- **Resource:** dùng `org:self` thay cho `org:<org_id>`. Định nghĩa khai một org cụ thể thì validate báo lỗi.
- **Mọi Template trong repo** (`green_sm_fleet`, các fixture `_sample*`) chuyển sang `format_version: 3` trong cùng thay
  đổi. Loader chỉ đọc thư mục ở định dạng 3; gặp định dạng 2 thì báo cách đổi (như Spec 084 làm với `widgets/`). Nội dung
  của `template_versions` (bản dựng) giữ nguyên dạng hiện nay, vẫn có `org_id`.
- **Skill và artifact** ở giai đoạn 1–2 vẫn nằm trong định nghĩa như hiện nay. Giai đoạn 3 chuyển chúng sang thư viện (§12).

### 4. Dựng Template hiệu lực (render)

`render(org_id)` chạy trong một transaction và giữ `lock_org`:

1. **Đọc nguồn:** dòng `orgs`, `template_defs` ở version được ghim (và các `library_items` được ghim, giai đoạn 3). Byte
   đọc từ kho blob của org sở hữu.
2. **Thay giá trị:** `slot:NAME` → giá trị của org, `org:self` → `org_id`. Đặt `org_id`. Kết quả là model `Template` hiện
   nay.
3. **Validate** bằng `backend/template/validate.py`. Thiếu slot bắt buộc → `422 slot_missing`, không ghi gì.
4. **Ghi version** với cùng các side effect mà `seed` làm cho một org đã tồn tại (`backend/template/store.py:145-171`):
   - `_insert_version`;
   - copy byte vào kho blob của org đích và ghi `template_blobs`;
   - ghi các dòng `corpora`;
   - đảm bảo principal cho mọi agent (cần §7 ở org con);
   - chép profile và membership từ version trước của chính org đó;
   - tắt agent đã bị bỏ;
   - `_sync_routines`.
5. **Làm mới corpus Drive** theo kiểu best-effort, giống CLI seed (`backend/template/cli.py:74-84`). Lỗi thì corpus ở
   trạng thái `pending`, như hiện nay.

Render là idempotent: cùng digest định nghĩa, cùng giá trị slot (và cùng digest thư viện) thì không tạo version mới.

Render chạy khi: mở org con; nâng version; đổi giá trị slot; org gốc sửa Template mà chính nó đang ghim (§5).

Run đang chạy vẫn giữ snapshot cũ (`backend/agents/snapshot.py:118-151`, migration 0007).

```mermaid
flowchart LR
  E["Sửa Template ở org sở hữu"] --> V["template_defs version mới"]
  V -- "org gốc tự ghim" --> R1["render org gốc"]
  V -. "chờ admin nâng" .-> R2["render org con"]
  S["Admin mở hoặc nâng space, điền slot"] --> R2
  R1 --> TV["template_versions của org"]
  R2 --> TV
  TV --> RUN["Runtime đọc như hiện nay"]
```

### 5. Sửa Template

- **Chỉ org sở hữu mới sửa được định nghĩa.** Thay đổi nằm ở tầng store, để các service hiện có giữ nguyên lời gọi:
  - `TemplateStore.append_edited_version` (`backend/template/store.py:301-348`) ghi một `template_defs` version mới từ
    Template vừa sửa (bỏ `org_id`, đổi `org:<org_id>` thành `org:self`, thay giá trị slot trở lại `slot:NAME`), cho org
    tự ghim version đó, rồi render.
  - Các nơi gọi hiện có: `task_services/template_config.py:150`, `role_config.py:112,138,163,209`,
    `agent_lifecycle.py:200,262`, `agent_configuration.py:278`, `connectors.py:381,445`; gián tiếp qua
    `template_update.py:391-405` (effect `template_update`, gọi từ `ticket_tools.py:243`) và `template_changes.py:606`
    (Spec 058, gọi từ `harness/coordination/worker.py:585`).
  - Đổi giá trị đã render trở lại `slot:NAME` chỉ cần khi org có slot; GSM sau migration không có slot (§2), nên lượt đầu
    chỉ là bỏ `org_id` và đổi `org:self`.
- **Đổi người không đổi định nghĩa.** `append_people_version` (`store.py:350-373`), gọi từ
  `task_services/template_config.py:214` và `member_admin.py:141`, vẫn ghi `template_versions` của chính org với nội dung
  hiện hành: người thuộc org, không thuộc Template.
- **Org gốc đang ghim chính Template vừa sửa** (GSM): lưu → version định nghĩa mới → org tự ghim → render ngay. Trải
  nghiệm như hiện nay.
- **Chọn Template để sửa:** `GET/PUT /admin/template-config` nhận thêm `template_id` (mặc định Template mà org đang ghim).
  Trường sở hữu IT101 nhưng tự nó không dùng IT101, nên editor cần bộ chọn Template (giai đoạn 2).
- **Validate Template mà chính org không dùng:** dựng thử với giá trị giả đúng kiểu cho từng slot.
- **Org con:** mọi đường ghi định nghĩa trả `409 template_managed_by_parent`; editor ở chế độ chỉ đọc, ghi "Do <tên org
  cha> quản lý".
- **Đã làm (bộ chọn Template, 18/10/2026):**
  - Org gốc có Template nó không dùng bằng `template:seed -- <dir> --org <org> --definition-only`: ghi `template_defs` (và
    byte skill/artifact vào kho blob của org), không ghim, không dựng, không cần people/slot; seed lại cùng nội dung không
    ghi gì; Template org đang dùng bị từ chối (seed lại bằng `--force-new-version`). `template:export -- --org <org>
    --template <id> <dir>` ghi định nghĩa đó. Không có nút tạo Template trên UI (Spec 071/073 không lấy).
  - `GET /admin/template-config` trả `templates` (Template org đang dùng, rồi các định nghĩa org sở hữu; kèm số space đang
    hoạt động ghim từng cái), `in_use` và `slots` (tên, kiểu, giá trị đang hiện ở chỗ dùng slot). `GET` (và
    `/skill-file`) nhận `template_id`; `PUT` nhận `template_id` trong body. Space chỉ có Template của chính nó; `template_id`
    khác → 404.
  - Template org không dùng: màn sửa nhận bản dựng thử cho org sở hữu (`org:self` → org, slot → `cai-slot-<tên>`);
    `template_version` là version định nghĩa (`expected_template_version` so với version định nghĩa mới nhất, lệch → 409).
    Lưu dựng lại định nghĩa từ bản dựng thử (giá trị giả → `slot:NAME`, org → `org:self`), validate như đường sửa hiện có
    (`check_template`, `definition_issues`, khóa agent/tool như Spec 061), ghi version định nghĩa mới, audit
    `template_definition.saved` (resource `template`, id là `template_id`); không ghim, không dựng, space chỉ đổi khi admin
    nâng version. Không có mục người (`people` → 422). Sửa agent chỉ cần `role.manage`: agent của Template đó không chạy ở
    org sở hữu, nên không có grant `agent.configure` theo agent.
  - Web: bộ chọn ở đầu màn Template (tên Template, "Org đang dùng" / "N space đang dùng"), khóa khi còn thay đổi chưa lưu.
    Template org không dùng có băng ghi chú kèm danh sách slot và giá trị giả; ẩn mục người, "Thêm agent", vùng bật/tắt
    agent và số liệu 24 giờ. Mở mục từ chỗ khác (chip skill, ma trận Policy) quay về Template org đang dùng.

### 6. Org con và màn Spaces của org cha (giai đoạn 2)

- **Quyền mới:** action `space.manage`, khai trên `org:self` của org cha, thêm vào `ORG_SCOPED_ACTIONS`
  (`backend/template/validate.py:67-71`).
  - Kiểm quyền chạy trong context của org cha. Sau khi qua kiểm quyền, service mới ghi vào org con. Audit ghi ở cả hai
    org, actor là admin.
  - Admin không có hàng principal hay role trong org con, nên các kiểm tra thành viên hiện có tự chặn admin đọc nội dung
    (`_require_member`, `backend/task_services/platform.py:629`; `_task_visible`, `:2017`).
  - Hàng rào cứng (Q2): route thành viên của Spaces từ chối thêm người đang giữ `space.manage` ở org cha vào org con.
- **Route mới** dưới `/api/v1/admin/spaces`; mỗi route có dòng trong `backend/tests/route_authorization.py`; chỉ chạy ở
  `local`/`test`/`demo` (`require_demo_environment`, `backend/task_services/template_writes.py:29-31`).

| Route | Việc |
|---|---|
| `GET /admin/spaces` | Danh sách org con: tên, Template@version, version mới nhất, số thành viên, trạng thái, số tổng (số yêu cầu, số run, lần hoạt động gần nhất). Chỉ có số đếm, không có nội dung. |
| `POST /admin/spaces` | Mở org con: `{name, template_id, version, slot_values, members}`, cần `Idempotency-Key`. |
| `PATCH /admin/spaces/{org_id}` | Đổi tên, giá trị slot (→ render) hoặc trạng thái. |
| `POST /admin/spaces/{org_id}/upgrade` | `{version, slot_values?, expected_version}`. Thiếu slot bắt buộc → `422 slot_missing`. |
| `PUT /admin/spaces/{org_id}/members` | Thêm, bớt hoặc đổi role, theo quy tắc của `backend/task_services/member_admin.py`. |
| `POST /admin/spaces/{org_id}/corpora/refresh` | Làm mới corpus của org con. Org con không có ai giữ `connector.manage`. |

- **FE:** tab "Spaces" trong `/admin` (`apps/web/src/components/workspace/AdminView.tsx`): danh sách, form mở hoặc nâng
  version, các ô slot. Bộ chuyển workspace liệt kê các org mà người đó là thành viên.
- **Đã làm (bước 2 của giai đoạn 2):**
  - Action `space.manage` (resource `space`, kind effect) trên `org:self`; `DERIVATION_VERSION` 20. `org-admin` của GSM, của
    Template khởi đầu (Spec 089) và của fixture `_sample` có quyền này. DB local đã seed trước đó cần thêm quyền ở tab Role & quyền (resource
    `org:<org_id>`), hoặc seed lại.
  - `backend/task_services/spaces.py` + `backend/api/spaces.py`: `GET`/`POST /admin/spaces`, `PATCH /admin/spaces/{org_id}`
    (tên, trạng thái, `version`, `slot_values`; nâng version đi qua `PATCH` thay cho route `upgrade` riêng),
    `PUT /admin/spaces/{org_id}/members`. Mọi route kiểm `space.manage` ở org gốc của caller; gọi từ một space →
    `403 space_requires_root_org` (space không mở space). Route ghi cần `Idempotency-Key`, chỉ `local`/`test`/`demo`,
    có `expected_template_version` (lệch → 409). Audit `space.opened` / `space.updated` / `space.members_changed` ở cả hai org.
  - Id space là `<org gốc>-<slug tên>` (trùng thì thêm `-2`, `-3`…). Bản dựng của space: render định nghĩa của org cha với
    giá trị slot của space, copy blob từ store của org cha, không ghi `template_defs` (`record=False`); thiếu slot bắt
    buộc → `422 slot_missing`, không ghi gì.
  - Người của space phải là người `user` active của org cha; người giữ `space.manage` ở org cha → `409` (Q2). Agent không
    có ai giữ role giám sát của nó trong space thì tắt trong space (trả trong `disabled_agents`); routine của agent tắt
    không được tạo. Người giám sát: giữ người đang giám sát nếu còn hợp lệ, nếu không lấy id nhỏ nhất trong số người giữ
    role giám sát.
  - Space bị tắt (`status = disabled`) không còn trong `/auth/memberships` và `org_of_user`, nên không ai vào được.
  - `GET /admin/template-config` trả `managed_by` (tên org cha) cho space; trình sửa Template hiện băng "Do … quản lý", chỉ
    xem, không thêm/tắt/mở khóa agent. Mọi đường ghi định nghĩa trong space trả `409 template_managed_by_parent`.
  - Bước 3: đổi người trong space (`/admin/members`, phần người của `PUT /admin/template-config`) và đặt/gỡ email Google
    trong space cũng trả `409 template_managed_by_parent`, kể cả khi role của space có `role.manage`. Người của space chỉ
    đổi ở tab Spaces của org cha, nên người giữ `role.manage` trong space không thêm được người quản lý space vào (Q2).
  - Web: tab "Spaces" trong `/admin` (`apps/web/src/components/workspace/SpacesTab.tsx`): bảng space (Template@version,
    giá trị slot, người, agent tắt, số yêu cầu/lượt chạy), form mở space (tên, Template, version, slot, người + role),
    nâng version, sửa người, tắt/bật.
  - Làm mới corpus của space (bước 3): `POST /admin/spaces/{org_id}/corpora/refresh` (cần `space.manage` ở org gốc, có
    dòng trong `route_authorization.py`) nạp lại mọi corpus Drive của bản dựng hiện hành của space bằng kết nối của org gốc
    (§8), chỉ trả tóm tắt từng corpus (số tài liệu, mã lỗi), audit `space.corpora_refreshed` ở cả hai org. Nút "Làm mới
    corpus" ở mỗi dòng của tab Spaces. Mở hoặc nâng space không tự làm mới corpus (bản dựng ghi trong lock org, không gọi
    mạng trong lock); corpus của space ở `pending` tới khi admin bấm làm mới.
  - Bộ chọn Template trong trình sửa: xem "Đã làm" ở §5.

### 7. Danh tính (giai đoạn 2)

- **Khóa ghép:** `principals` có khóa `(org_id, principal_id)` như Spec 072. Agent của các org con dùng chung id (vd
  `tro-giang`), nên bắt buộc phải có khóa này. Mọi khóa ngoại vào `principals` đã là `(org_id, principal_id)`.
- **Chọn org của request:** header `X-CAI-Org` và `org_of_user(user, hint)` như Spec 072. Thiếu header thì dùng org gốc của
  người đó.
- **Sửa các lỗi đã thấy khi review PR #200** (đây là điều kiện acceptance, §Acceptance 7):
  - Mọi `ON CONFLICT (principal_id)` đổi sang `(org_id, principal_id)` (`backend/task_services/rooms.py`,
    `backend/persistence/identity.py`, test helper).
  - Mọi truy vấn `principals` theo `principal_id` phải lọc `org_id`: `template/repository.py` (`load_members`),
    `rooms.py` (`display_name`, `notify_mentions`), `member_admin.py` (`reactivate_or_reject`), `template/store.py`
    (cập nhật `display_name`, kiểm cùng kind).
  - `coordinator_for_agent` hiện tìm org theo id agent (`backend/harness/coordination/runner.py:1181-1186`); đổi sang org
    của request.
- **Thành viên org con luôn là thành viên org cha.**
  - Mỗi người có một hàng principal ở org cha, có thể không có role nào. Org cha trả lời "người này có tồn tại không";
    space là tập con (Slack Enterprise Grid, GitHub Enterprise).
  - `google_identities` giữ nguyên bảng, chỉ ghi ở org gốc (`backend/task_services/google_identity.py`). Mỗi người có một
    dòng, nên `UNIQUE(email)` và `UNIQUE(sub)` vẫn đúng. Đăng nhập Google tìm ra người, org mặc định là org gốc, rồi chọn
    space bằng bộ chuyển workspace.
  - Ticket từ org con có `created_by` hợp lệ ở org cha (§9).
- **People seed file** cho phép một người thuộc nhiều org: `memberships: [{org_id, role_ids}]`. Dạng cũ `org_id` +
  `role_ids` vẫn được nhận.
- **Đã làm (bước 1 của giai đoạn 2):**
  - Migration 0073 đổi khóa chính `principals` sang `(principal_id, org_id)`; giữ unique `(org_id, principal_id)` mà mọi
    khóa ngoại dùng. Hạ cấp khi đã có id ở nhiều org thì giữ khóa ghép, không xóa dòng.
  - Middleware `backend/api/org_context.py` đọc `X-CAI-Org` vào ContextVar (`backend/task_services/org_context.py`);
    `PlatformServices.viewer(user, org_id=None)` lấy org truyền thẳng, rồi ContextVar, rồi org gốc. Org người dùng không là
    thành viên active → `403 org_not_member`, có audit `authorization:identity`.
  - Worker đặt org của run cho cả lượt (`acting_in_org`: lượt xử lý request, pass của run, áp thay đổi Template, routine,
    đánh thức theo guidance), nên requester được dựng ở đúng org của run chứ không về org gốc. `coordinator_for_agent`
    nhận `(org_id, agent_id)`.
  - `GET /auth/memberships` trả các org người dùng là thành viên (org gốc trước, `current` theo header). Header chỉ org đã
    rời thì route này vẫn trả danh sách để web quay về org gốc.
  - Bổ sung 29/11/2026 theo owner: `GET /auth/dev-personas` vẫn chỉ tạo một nhóm cho org gốc, nhưng mỗi người gồm cả
    role ở space đang active theo nhãn `Tên space · Tên role`. Nhờ đó người chỉ giữ role nghiệp vụ trong space không bị
    màn đăng nhập ghi sai là “Chưa có role”; space vẫn được chọn sau khi đăng nhập như thiết kế ban đầu.
  - Thêm người qua `/admin/members`: id đã là người của cây org này (org gốc và space của nó) thì thêm được; id chỉ có ở cây
    org khác, hoặc là agent trong cây, là `409`.
  - Web: menu tài khoản có nhóm chọn org khi người dùng ở từ hai org; thẻ tài khoản ghi org đang làm việc; org đang chọn
    nhớ trong `sessionStorage` (F5 giữ, tab mới về org gốc) và gửi trong `X-CAI-Org`.

### 8. Kết nối (giai đoạn 2)

- **Kết nối nằm ở org gốc.** "Org kết nối" của org X là `parent_org_id` của X, hoặc chính X nếu X là org gốc.
- **Mọi nơi truyền org cho MCP dùng org kết nối** (header dựng ở `backend/integrations/mcp_client.py:279-280`):
  - `backend/integrations/mcp_gateway.py:397` (`preview_write_tool`) và `:526` (`_invoke`); gateway dựng ở
    `backend/harness/coordination/runner.py:605` và `backend/task_services/artifact_refresh.py:96`.
  - `backend/integrations/mcp_account.py:83-89` (`_target`), dùng bởi `account_status`, `linked_subjects`, `start_link`,
    `freebusy`, `unlink`; gọi từ `backend/task_services/connectors.py` và `backend/integrations/meeting_time.py:224,230`.
  - `backend/integrations/mcp_probe.py:96`, gọi từ `connectors.py:149` và `backend/task_services/admin.py:591`.
  - `backend/knowledge/drive_corpus.py:122` (org từ `:331`).
  - `backend/task_services/connectors.py:176` (`_discover`).
- **Kết quả:**
  - Token org dùng key là org gốc; token cá nhân dùng key `<org gốc>/<người>`. Mỗi người đăng nhập một lần cho mọi space.
  - Bước nối tiếp sau khi đăng nhập Google (`backend/task_services/connectors.py:249-274`) kiểm theo org kết nối.
  - MCP server Google không cần đổi.
- **Bật connector** (`connector.manage`) chỉ làm ở org gốc, ghi binding và manifest vào định nghĩa (§5).
- **Phạm vi thư mục là hàng rào giữa các space.** Một token org đọc được mọi thư mục mà tài khoản trường đọc được, nên
  cách ly giữa các space dựa hoàn toàn vào phạm vi: `connector_scopes` của bản dựng giao với `allowed_folders` của binding
  (`backend/integrations/tool_scopes.py:74-106`). Slot do admin điền, nên giảng viên không trỏ được sang thư mục của space
  khác. Acceptance 2 kiểm điều này.
- **Template giữ quyền dùng tool, kết nối chỉ giữ tài khoản.** Binding không chép `auth_ref` từ danh mục nữa; gateway đọc
  `auth_ref` từ mục danh mục khi binding có `server_ref: directory:<id>` (`backend/integrations/mcp_client.py:199-214`,
  `:272-278`). Binding dùng URL `env:` kiểu cũ giữ nguyên.
- **Đã làm (bước 3 của giai đoạn 2):** "org kết nối" = `root_org(conn, org)` (`backend/persistence/orgs.py`).
  - `McpToolGateway` nhận `connection_org` (mặc định `template.org_id`); `runner.tool_gateway` và
    `artifact_refresh._default_gateway` truyền org gốc. Hai lời gọi `resolve_server` của gateway dùng org này.
  - `ConnectorServices` (danh sách, kết nối tài khoản org, tài khoản cá nhân, bước nối tiếp sau đăng nhập Google, gỡ liên
    kết, `_discover`), probe của `/admin/connectors`, `meeting_time` (`linked_subjects`, `freebusy`) và
    `drive_corpus.refresh_corpus` gọi MCP bằng org gốc. Người, chia sẻ rảnh/bận và audit vẫn theo org của run. Snapshot và
    trạng thái corpus vẫn theo org của space.
  - `google_identities`: `identities_of` và `invitees` đọc email ở org gốc (người mời được vẫn là người active của org
    đang làm việc).
  - Bật/tắt connector vẫn chỉ ở org gốc (trong space là ghi định nghĩa → `409`).

### 9. Ticket từ org con (giai đoạn 2)

- Org con không có ai giữ `ticket.manage`, và admin không phải thành viên org con. Vì vậy ticket tạo trong org con lưu ở
  hàng đợi của org cha: `tickets.org_id` = org cha, `tickets.source_org_id` = org con.
- `ticket.create` vẫn kiểm trên `org:self` của org con. Người xử lý là người giữ `ticket.manage` ở org cha, kèm trợ lý quản
  trị của org cha (Spec 065).
- **Dữ liệu đi sang org cha:** chỉ trích đoạn chat do người gửi tự chọn. Đây là lối duy nhất để nội dung của org con tới
  admin, và người gửi chọn mở lối đó.
- **Giảng viên xem ticket của mình** ngay trong space: service đọc ticket ở org cha có `created_by` = mình và
  `source_org_id` = space hiện tại.
- **Đã làm (bước 3 của giai đoạn 2):** migration 0074 thêm `tickets.source_org_id` (nullable) và index
  `(org_id, source_org_id)`.
  - `TicketServices`: tạo trong space → `org_id` = org gốc, `source_org_id` = space, số `T-n` theo bộ đếm org gốc;
    `ticket.create` kiểm ở space, `area` theo Template của space; audit `ticket.created` ở cả hai org; người có
    `ticket.manage` ở org gốc nhận chuông.
  - Trong space không ai có `ticket.manage` (kể cả khi role của space khai quyền này): người gửi chỉ thấy, đọc và bình luận
    ticket của mình do chính space đó gửi; đổi trạng thái → `403 ticket_managed_by_parent` (có audit). Ở org gốc, người
    không có `ticket.manage` chỉ thấy ticket gửi từ org gốc.
  - Thông báo cho người gửi đi vào space đã gửi (bấm chuông mở đúng ticket trong space); thông báo cho người xử lý ở org
    gốc. Tên agent của space viết thay người gửi ("qua …") lấy trong cây org.
  - API: `source_org_id`, `source_org_name` trong `TicketSummaryView`; web hiện "Từ space …" cho người xử lý; tool
    `ticket_list`/`ticket_read` của trợ lý quản trị có `from_space`. Link `cai:` tới ticket trong tin của agent ở space
    chỉ giữ khi ticket do space đó gửi (`persistence/app_links.py`).

### 10. Artifact dựng sẵn và workspace

- Bản dựng vẫn có `artifacts`, nên `backend/task_services/workspace.py:235-275` (`_template_artifacts`, lọc theo role,
  `default_in_workspace`) không đổi.
- `TemplateArtifact.sources` (`ArtifactSource{key, agent_id, tool_id, args}`, `backend/template/model.py:696-716`) trỏ tới
  agent và tool của Template, nên thuộc về Template. Ở giai đoạn 3, thư viện chỉ giữ HTML, tiêu đề, mô tả; Template ghim
  kèm phần thuộc nơi dùng: `artifacts: [{artifact_key, version, roles, sources, default_size, default_in_workspace}]`.
- Artifact cá nhân (`artifacts`, `artifact_versions`, `artifact_states`, `artifact_data`) là dữ liệu runtime của từng org,
  không đổi.

### 11. Seed, export và dữ liệu demo

- **`template:seed -- <dir> --org <org> [--slots <file>]`**
  - `--org` là org sở hữu; bỏ kiểm tra `org_id` trong `template.yaml` (`backend/template/cli.py:51-53`).
  - Tạo version định nghĩa mới nếu digest đổi. Org gốc ghim Template vừa seed, lấy giá trị slot từ file, rồi render.
- **`template:export -- --org <owner> --template <id> <dir>`:** (giai đoạn 1: `--org <org>`, ghi định nghĩa org đang
  ghim) ghi Template ở định dạng 3 (giai đoạn 3: vendor skill và
  artifact được ghim vào `skills/` và `artifacts/`), để thư mục đó seed được sang org gốc khác.
- **File org theo môi trường** (giai đoạn 2, đã làm dạng hai file, 17/10/2026): giá trị slot của org gốc là file
  `--slots` (`configs/environments/local/slots-<x>.yaml`), khai trong `CAI_DEV_SEED` dạng `dir=org=file slot`; org con
  khai ở `configs/environments/local/spaces-<x>.yaml` (`parent`, `actor` giữ `space.manage`, mỗi space: tên, Template,
  version, file slot, người + role). `npm run space:open -- <file> [--skip-existing]` (`backend/scripts/open_spaces.py`)
  mở từng space bằng đúng `SpaceServices.open` của tab Spaces dưới quyền `actor` rồi thử làm mới corpus; `dev:all` (chỉ
  `local`) chạy nó với `--skip-existing` sau bước seed (`CAI_DEV_SPACES`, mặc định file của GSM; `off` để tắt). Dùng cùng
  people file.
- **GSM** (owner đổi ngày 17/10/2026, thay quyết định "không có org con, không khai slot" của bản duyệt 16/10):
  - `green_sm_fleet` khai 10 slot `drive_folder` bắt buộc cho thư mục Drive theo phòng ban (`drive_root`, `quy_dinh_chung`,
    `doi_xe`, `ky_thuat`, `tram_sac`, `dieu_phoi`, `canh_bao`, `ke_hoach`, `phuong_an`, `bao_cao`), dùng ở
    `connector_scopes` của 5 agent và `folder_id` của 7 corpus. Mỗi space mở từ Template này điền thư mục của nó.
  - Org gốc `org-green-sm` (owner đổi ngày 19/10/2026, thay bản 17/10 "org gốc ghim GSM, người demo giữ role ở cả hai"):
    org gốc chỉ là nơi giữ Template và quản trị. Nó chạy Template quản trị (Template khởi đầu `templates/starter`, Spec
    089: role `org-admin` + Admin assistant) và sở hữu `green_sm_fleet` làm định nghĩa (không ghim). Nó vẫn giữ người,
    kết nối Google và admin (`user-fleet-admin`). Tổng giám đốc, Quản lý đội xe, Trưởng xưởng là thành viên org gốc
    không role (`people-green-sm.yaml`); role GSM của họ khai trong `spaces-green-sm.yaml`.
  - Space "Ban Quản lý đội xe" (`org-green-sm-ban-quan-ly-doi-xe`): nơi duy nhất chạy GSM. Thư mục Drive của nó là
    `slots-green-sm.yaml` (`env:GSM_DRIVE_*`). Không có space thử riêng: sửa ở org gốc rồi nâng version của space.
  - **Vào thẳng space:** org mặc định của người dùng (request không header `X-CAI-Org`) và bộ chuyển org chỉ gồm các org
    họ giữ role ở version Template hiện hành (`persistence/identity.py` `working_orgs`); không giữ role ở đâu thì mọi org
    như cũ. Header vẫn chọn được org gốc (vẫn là thành viên).
  - **Admin assistant sửa Template của space:** `template_read` / `template_update` nhận `template_id` của một định nghĩa
    org sở hữu mà không chạy. Đọc/sửa bằng giá trị slot thử (`probe_values`), không có `people.yaml`. Áp = version định
    nghĩa mới qua đúng `TemplateConfigServices.save` (`template_id`), org gốc không đổi; tạo, bật/tắt agent được (id không
    trùng principal của org gốc; người giám sát lấy từ người của space khi mở/nâng). Thẻ duyệt ghi tên Template và nhắc
    nâng version ở tab Spaces. Danh sách file của `template_read` liệt kê Template khác của org kèm số space dùng.
  - **Chuyển org đã có:** `org:create -- --org <org> --name <tên> --people <file> --skip-existing --replace-template
    <template_id>`: org gốc đang chạy `<template_id>` thì seed Template quản trị (`template_id` = id org bỏ `org-`) thành
    version mới; Template cũ ở lại làm định nghĩa, agent của nó tắt ở org gốc, không xóa dữ liệu nào (hội thoại cũ ở org
    gốc mở bằng header). Org đã chạy Template khác thì bỏ qua.
  - **dev:all:** `CAI_DEV_SEED` mặc định `templates/green_sm_fleet=org-green-sm=definition`. Thứ tự: `org:create
    --replace-template green_sm_fleet` (tạo org gốc lần đầu hoặc chuyển org gốc cũ), seed GSM `--definition-only` khi file
    đổi, org trống `org-new`, rồi `space:open --skip-existing`, thêm `--upgrade` khi vừa seed version định nghĩa mới
    (nâng space đã có lên version mới nhất bằng đúng `SpaceServices.update` của tab Spaces).
  - Ngoài phạm vi lần sửa này: UI export/import Template và space, tự mở space đầu tiên cho org mới (Spec 089 vẫn dựng
    trong org gốc). Template GSM vẫn khai `org-admin` và trợ lý quản trị GSM (tắt trong space vì không ai giữ role).
- **Fixture (chỉ cho test):** chuyển `_sample*` sang định dạng 3. Thêm `_sample_parent` sở hữu Template `_sample_space`,
  kèm hai org con khác thư mục và khác người.

### 12. Thư viện (giai đoạn 3)

- Thư mục `skills/<id>/` và `artifacts/` vẫn nằm trong thư mục Template, dưới dạng bản vendored (như `charts/` của Helm).
  Khi seed, skill và artifact đi vào thư viện của org sở hữu theo digest, và định nghĩa chỉ lưu
  `skills: [{skill_id, version}]` cùng danh sách artifact ghim (§10). `AgentMember.skills` giữ nguyên, vẫn bind theo
  `skill_id`.
- Sửa skill trong editor: một lần lưu tạo version thư viện mới và version định nghĩa mới ghim nó. Template khác (hoặc org
  con chưa nâng) đang ghim version cũ không bị ảnh hưởng.
- Render thay các mục ghim bằng nội dung đầy đủ, nên bản dựng giữ đúng định dạng hiện nay.

### 13. Giai đoạn

Mỗi giai đoạn merge riêng và để `main` chạy được.

| Giai đoạn | Gồm | Kết quả thấy được |
|---|---|---|
| 1. Định nghĩa | `orgs`, `template_defs`, định dạng 3 (slot, `org:self`), render, đường ghi qua định nghĩa (§5), chuyển dữ liệu cũ (§2) | GSM chạy và sửa như cũ; Template không còn `org_id` |
| 2. Space | danh tính nhiều org (§7), `/admin/spaces` và tab Spaces (§6), kết nối theo org gốc (§8), ticket từ org con (§9), editor chỉ đọc và bộ chọn Template, fixture cha/con | Mở hai space từ một Template; mỗi người đăng nhập một lần |
| 3. Thư viện | `library_items`, `library_blobs`, skill và artifact ghim version (§12), export vendor | Sửa skill không đổi space chưa nâng |

Owner chọn làm giai đoạn 1 và 2 trước, giai đoạn 3 để sau (Q1).

## Phạm vi file/module (dự kiến)

- **Backend:**
  - `backend/persistence/schema.py`, `backend/migrations/versions/`, `backend/persistence/blobs.py`,
    `backend/persistence/identity.py`
  - `backend/template/` (model, loader, validate, store, cli, people, repository; mới: `render.py`, `library.py`)
  - `backend/task_services/` (template_config, role_config, agent_lifecycle, agent_configuration, connectors,
    template_update, template_changes, member_admin, tickets, ticket_tools, google_identity, auth, admin, corpora,
    artifact_refresh, rooms; mới: `spaces.py`)
  - `backend/api/` (template_config; mới: `spaces.py`)
  - `backend/integrations/` (mcp_gateway, mcp_client, mcp_account, mcp_probe, meeting_time)
  - `backend/knowledge/drive_corpus.py`, `backend/harness/coordination/runner.py`, `backend/governance/auth/actions.py`
  - `backend/tests/route_authorization.py`, cùng test
- **Template và cấu hình:** `templates/green_sm_fleet/`, `backend/tests/fixtures/templates/`,
  `backend/tests/fixtures/people/`, `configs/environments/local/`, `tools/dev/start-all.mjs`
- **FE:** `apps/web/src/components/workspace/AdminView.tsx` (tab Spaces),
  `apps/web/src/components/workspace/templateEditor/` (bộ chọn Template, chế độ chỉ đọc), bộ chuyển workspace, chuỗi i18n
- **Tài liệu (đã cập nhật khi ADR 016 được duyệt):** ADR 009 §2 (mục "Một cấp"), `docs/scope.md:32`,
  `docs/specs/009-platform-core.md:44`, `docs/domain-model.md:28`
- **Không đổi:** `tools/mcp_google/`, danh mục connector, run snapshot, policy derivation.

## Dependency và contract

- **Spec 072 (PR #200):** phần danh tính đưa vào giai đoạn 2, kèm các bản sửa ở §7. Phần "tạo Template = tạo org" (Spec
  071) và clone (Spec 073) không lấy.
- **ADR 016** thay mục "Một cấp" của ADR 009 §2 (đã đánh dấu trong ADR 009, 16/10/2026).
- **API mới:** `/admin/spaces/*`; `template_id` trên `/admin/template-config`; lỗi `409 template_managed_by_parent`,
  `422 slot_missing`, `422 slot_invalid`. `contracts/openapi.json` và `apps/web/src/api/schema.d.ts` sinh lại.
- **Policy:** action mới `space.manage`; `DERIVATION_VERSION` tăng nếu đổi cách dẫn grant từ `org:self`.
- **DB:** `orgs`, `template_defs`, `template_def_blobs` (giai đoạn 1); khóa ghép `principals`, `tickets.source_org_id`
  (giai đoạn 2); `library_items`, `library_blobs` (giai đoạn 3).
- **Tương thích:** nội dung `template_versions` giữ nguyên dạng; dữ liệu cũ chuyển bằng migration (§2); thư mục Template
  định dạng 2 không còn đọc được (báo cách đổi).

## Acceptance criteria

1. **Chuyển dữ liệu cũ:** sau migration, mỗi org cũ có dòng `orgs` và `template_defs` v1; render lần đầu không tạo
   `template_versions` mới; run đã pin chạy tiếp.
2. **GSM ở định dạng 3:** sau khi seed, chạy như hiện nay; test hiện có pass; editor của GSM lưu rồi áp ngay như trước.
3. **Hai org con từ cùng một Template**, khác `course_folder`: mỗi org có agent, corpus và routine riêng; phạm vi thư mục
   gửi cho MCP là thư mục của đúng org đó; tool của space A gọi vào thư mục của space B bị từ chối; người ở space A không
   thấy chat của space B.
4. **Nâng version độc lập:** nâng org con A lên v2 thì B vẫn ở v1. Run đang chạy ở A giữ snapshot v1.
5. **Thiếu slot bắt buộc:** mở hoặc nâng org con khi thiếu slot bắt buộc → `422 slot_missing`, không có version nào được
   ghi.
6. **Org con không sửa được Template:** mọi đường ghi định nghĩa trong org con trả `409 template_managed_by_parent`.
7. **Danh tính nhiều org:** một người ở hai space chuyển space được, đăng nhập Google một lần, kết nối cá nhân làm một lần
   dùng được ở cả hai (header org gửi cho MCP là org gốc). Mở phòng, @nhắc trong phòng, thêm lại người, đổi tên người ở một
   org không lỗi và không đụng org khác; policy của org có approval rule vẫn dựng được khi một thành viên ở hai org.
8. **Admin không đọc được nội dung org con:** admin org cha gọi API đọc hội thoại, task hoặc file của org con thì bị từ
   chối; `GET /admin/spaces` chỉ trả số đếm; thêm người giữ `space.manage` vào org con bị từ chối.
9. **Ticket từ org con** vào hàng đợi org cha, chỉ kèm trích đoạn người gửi chọn; giảng viên thấy ticket của mình trong
   space.
10. **Thư viện ghim version** (giai đoạn 3): Template ghim `skill-a@3`; sửa skill tạo `@4` và version định nghĩa mới; org
    con chưa nâng vẫn chạy với `@3`. Export rồi seed sang org gốc mới cho ra cùng digest.
11. **Route mới** đều có dòng trong `route_authorization.py`; route-coverage test xanh.

## Verification (dự kiến, chưa chạy)

- **Unit:** thay slot và `org:self`; validate slot (khai, kiểu, field được phép); render idempotent; chuyển định nghĩa
  ngược từ bản dựng (§5); ghim thư viện và dùng lại version khi cùng digest.
- **Integration** (`npm run test:db`): migration chuyển dữ liệu cũ và hạ cấp; mở và nâng org con; cách ly giữa các space
  (gồm phạm vi thư mục); header org của gateway; `409` trong org con; ticket từ org con; Google một lần cho hai space;
  các lỗi danh tính ở §7.
- **Lệnh:** `npm run test:api`, `npm run test:db`, `npm test` (tab Spaces, editor chỉ đọc), `npm run build`,
  `npm run test:e2e` ở máy local (mở space, chuyển space, chat).

## Nguồn tham khảo ngành

Mở lại từng trang ngày 16/10/2026.

- **Định nghĩa trong gói, giá trị theo nơi dùng.**
  - Power Platform environment variables
    (https://learn.microsoft.com/en-us/power-apps/maker/data-platform/environmentvariables): "Environment variable
    definitions should be included in your solution but the values should be provided for the target environment during
    deployment." và "When the application publisher publishes updates to the application, the value set by the customer
    isn't overwritten." Khớp với slot giữ giá trị khi nâng version.
  - Helm values (https://helm.sh/docs/chart_template_guide/values_files/): values.yaml mặc định bị ghi đè bởi file values
    và `--set` của từng lần `helm install`/`helm upgrade`.
- **Gói chỉ tên connector, nơi dùng gắn kết nối thật.**
  - Power Platform connection references
    (https://learn.microsoft.com/en-us/power-apps/maker/data-platform/create-connection-reference): "During solution
    import into a target environment, a connection is provided for all the connection references." Lưu ý: kết nối được
    gắn theo từng environment.
  - n8n packages (https://docs.n8n.io/build/manage-workflows/n8n-packages và trang con `how-import-works`): "A workflow
    using a placeholder credential is never published". Cùng tinh thần với `422 slot_missing`.
- **Ghim version.**
  - Terraform (https://developer.hashicorp.com/terraform/language/modules/syntax): "We recommend explicitly constraining
    the acceptable version numbers to avoid unexpected or unwanted changes."
  - Claude Skills (https://platform.claude.com/docs/en/build-with-claude/skills-guide): "For production: pin a specific
    version, so Skill updates never change your deployed behavior." và "A new version is a complete snapshot".
- **Thành viên ở cấp tổ chức, workspace là tập con.**
  - Slack Enterprise Grid (https://docs.slack.dev/enterprise/): "These users have the same identity and profile across all
    workspaces within an organization." Lưu ý: ở Slack, mỗi thành viên tự kết nối tài khoản trong từng workspace; Slack
    không có kết nối dùng chung từ org. Kết nối org dùng chung ở §8 là lựa chọn của spec này, không có tiền lệ trực tiếp.
  - GitHub Enterprise Cloud
    (https://docs.github.com/en/enterprise-cloud@latest/admin/managing-accounts-and-repositories/managing-users-in-your-enterprise/abilities-of-roles-in-an-enterprise):
    "Enterprise owners do not have access to organization settings or content by default, but they can gain access by
    joining any organization." Đây là hàng rào mềm; spec này chọn hàng rào cứng (Q2).

## Giả định

- Thư viện chỉ dùng trong phạm vi một org gốc.
- Org con không có Template của riêng mình.
- Render copy byte sang kho blob của org con. Dedup để sau.
- "Số tổng" của admin chỉ là số đếm: yêu cầu, run, thành viên, lần hoạt động gần nhất.
- Các route ghi của Spaces chỉ chạy ở `local`/`test`/`demo`, giống quản lý member hiện nay.
- Org gốc tự nâng version ngay khi sửa Template mà nó đang ghim.
- Người giữ `space.manage` ở org cha không đồng thời là thành viên của một space. Một admin cũng là giảng viên cần tài
  khoản riêng cho vai trò giảng viên.

## Câu hỏi mở

Owner đã trả lời ngày 16/10/2026:

- **Q1: làm giai đoạn nào trước?** Giai đoạn 1 và 2; thư viện (giai đoạn 3) để sau. Lý do đã nêu: demo chỉ có GSM, mỗi org
  gốc hiện chỉ có một Template, nên skill trong một version định nghĩa đã bất biến và đã được ghim theo version đó. Thư viện
  chỉ có lợi khi hai Template cùng dùng một skill.
- **Q2: admin trường có được tự thêm mình vào một space không?** Không (hàng rào cứng, §6). Phương án mềm như GitHub (được
  vào, có audit, hiện trong danh sách thành viên) không chọn vì trái với câu "admin không đọc được dữ liệu trong space".

Project Lead (owner) duyệt spec này và ADR 016 ngày 16/10/2026. Không còn câu hỏi mở.
