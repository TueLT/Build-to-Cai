# SPEC 068 — Lưu widget, bố cục và trạng thái thẻ của workspace ở server

- Trạng thái: **Q1–Q7 đã chốt (mục "Câu hỏi đã chốt"); giai đoạn 1–2 đã triển khai** — chờ Project Lead duyệt spec. Giai đoạn 3 chưa làm.
- Issue/PR: bổ sung liên kết (nhánh dựng thử: `feat/intelligent-workspace`)
- Owner và nhóm phối hợp: bổ sung (BE + FE + Template)
- Người/ngày phê duyệt: chưa có
- Liên quan:
  - [Spec 064](064-storage-refactor.md): kho blob theo (org, sha256), `blob_references()`.
  - [Spec 063](063-tools-skills-naming-and-capabilities.md) §3: file của skill trong Template, `template_blobs`.
  - [Spec 065](065-tickets-and-admin-assistant.md) §6: `template_update`, luôn chờ người duyệt.
  - [Spec 067](067-html-dashboard-and-tracker-sheet.md): HTML do agent sinh, iframe sandbox + CSP.
  - [Spec 040](040-agent-pins.md) / [Spec 054](054-approval-modes-and-live-progress.md): `preference.read/write`, owner rule S2,
    `expected_version`.

## Mục tiêu

Workspace kiểu Intelligent UI (bản dựng thử) hiện lưu mọi thứ ở `localStorage` của trình duyệt. Kết quả là đổi trình
duyệt hoặc máy, mở bằng địa chỉ khác (`localhost` thay vì `127.0.0.1`), dùng cửa sổ ẩn danh hay xoá dữ liệu trang đều mất
widget. Spec này chuyển phần đó lên server, tách thành ba thứ:

1. **Thẻ widget của từng người** (HTML do agent sinh): lưu ở server, mỗi lần dựng lại là một **version mới bất biến**,
   ghi rõ nguồn gốc (ai sở hữu, agent nào dựng, từ hội thoại/run/file nào).
2. **Bố cục và trạng thái thẻ theo người**: thứ tự, cỡ widget, và `state` JSON thẻ gửi lên (việc đã tick, việc thêm, bộ
   lọc…). Mở ở máy khác vẫn thấy như cũ; hai tab không ghi đè lẫn nhau.
3. **Thẻ dùng chung cho cả org**: khai trong Template (`templates/<name>/widgets/`), seed cùng Template version, nên chạy
   lại project vẫn có cho mọi người. Đây là đúng nguyên tắc "cấu hình nằm trong Template, DB là nguồn sự thật sau khi
   seed".

Thẻ do agent dựng (tool `widget_render`, skill `rendering-widgets`) vẫn là **thẻ HTML tĩnh** render trong `HtmlCard`.
Widget platform làm sẵn (`platform:*`, dữ liệu sống của API) giữ nguyên; spec này chỉ lưu vị trí và cỡ của chúng.

Yêu cầu đi kèm: widget phải **còn sau khi** chạy lại project, `npm run dev:clear-chats`, xoá hội thoại nguồn, hay xoá file
nguồn.

## Ngoài phạm vi

- **Thẻ có dữ liệu sống** (thẻ hoặc platform gọi lại tool theo quyền người xem để làm mới số liệu). Phần này cần một route
  chạy tool và spec quyền riêng. UI bản dựng thử đã ghi "Tự cập nhật từ tool: sắp có".
- Đồng bộ tức thời giữa các tab qua SSE. Tab khác chỉ thấy thay đổi khi tải lại hoặc khi bị 409 (§4).
- Chia sẻ thẻ trực tiếp giữa hai người (ngoài đường đưa lên Template).
- Sửa HTML thẻ bằng tay trên UI.
- Widget platform (`platform:*`: Cần bạn xử lý, Tổng quan, Sơ đồ agent, Hội thoại gần đây) vẫn là component React của core.
  Spec này chỉ lưu vị trí và cỡ của chúng trong bố cục.
- Đổi cách render: vẫn `HtmlCard` (iframe `sandbox="allow-scripts"`, không `allow-same-origin`, CSP `default-src 'none'`).
- Dashboard đội xe (skill `building-dashboards`, file `.html` xem bằng `HtmlPreview`, Spec 067) không đổi.

## Hiện trạng trước khi triển khai (code 13/10/2026, nhánh `feat/intelligent-workspace`)

| Phần | Đã có | Thiếu |
|---|---|---|
| Thẻ agent dựng | Tool `widget_render` lưu file `<slug>.widget.html` của hội thoại. Dòng đầu file là `<!--cai-widget {"title":…}-->` (`harness/runtime/types.py widget_document`). Có kiểm HTML: rỗng, quá 60 000 ký tự, `<html>/<head>/<body>`, tham chiếu mạng, `fetch`, `localStorage` (`widget_html_problem`). Metadata ở bảng `conversation_files` (`origin=agent`, `agent_id`, `source_run_id`), byte ở kho blob theo `sha256` (Spec 064). | Widget trên workspace là **bản chép HTML** trong trình duyệt, không trỏ về file. File bị xoá theo hội thoại (`dev:clear-chats`, xoá hội thoại). |
| Thẻ luna soạn | `POST /api/v1/widgets/compose` (`api/widgets.py`) trả `{title, html}`. | Server không lưu gì. **Đã bỏ (Q2).** |
| Bố cục + widget | `localStorage` khoá `cai.intelligentWorkspace.v1:<devUser>` gồm `pool[]`, `widgets[]` (có `html`, `cardState`). | Lưu server, version, nguồn gốc. |
| Trạng thái thẻ | Cầu `caiCard.saveState` → `cai-card:state` (chỉ nhận từ đúng iframe và nonce, tối đa 20 000 ký tự, `HtmlCard.tsx`). Lưu vào `cardState` của widget trong `localStorage`. | Lưu server, chống ghi đè giữa hai tab. |
| Thẻ mẫu, thẻ demo | `SAMPLE_CARDS` và `DEMO_TODO_CARD` nằm trong code web (`prototypeSamples.ts`); `DEMO_HARDCODED_CREATE = true` tắt đường agent thật. | Trái AGENTS.md: core chứa nội dung kịch bản GSM. Cần dời vào Template. |
| Kho blob | `persistence/blobs.py blob_references()` liệt kê các bảng trỏ tới blob (`run_files`, `conversation_files`, `template_blobs`), GC và `clear-chats` chỉ xoá blob không còn dòng nào trỏ tới. | Bảng widget phải thêm vào đây, nếu không blob HTML của widget bị xoá khi dọn hội thoại. |
| Quyền cá nhân | Action `preference.read/write`, owner rule S2 (resource = principal của chính mình); `user_preferences` dùng `version` + `expected_version`. | — (dùng lại). |
| Template | Skill có file `scripts/`, `assets/` vào kho blob qua `template_blobs` (Spec 063 §3). | Mục `widgets/`. |
| `dev:clear-chats` | Đi theo foreign key từ `conversations` xuống, xoá mọi dòng con (`backend/scripts/clear_conversations.py`). | Bảng widget **không được** có FK về `conversations` hoặc `conversation_files`, nếu không widget bị xoá theo. |

## Đề xuất

### 1. Dữ liệu (migration `0065_workspace_widgets`)

Bốn bảng, cùng quy ước với schema hiện có (`org_id` trong khoá, `_same_org_fk` tới `principals`, `_created/_updated`).

**`workspace_widgets`**: thẻ cá nhân, một dòng mỗi thẻ.

| Cột | Kiểu | Ghi chú |
|---|---|---|
| `org_id`, `widget_id` | Text, PK | `widget_id` dạng `wg_<uuid hex>` (như `cf_…` của file hội thoại) |
| `owner_principal_id` | Text | FK `principals` cùng org |
| `current_version` | Integer | ≥ 1 |
| `title` | Text ≤ 120, null | Tên người dùng tự đặt (`PATCH`); null = tiêu đề của version hiện hành |
| `archived_at` | Timestamp, null | Ẩn khỏi thư viện (xoá mềm) |
| `created_at`, `updated_at` | | |

**`workspace_widget_versions`**: bất biến (trigger chặn UPDATE/DELETE như `template_versions`).

| Cột | Kiểu | Ghi chú |
|---|---|---|
| `org_id`, `widget_id`, `version` | PK | FK `workspace_widgets` |
| `title` | Text ≤ 120 | |
| `html_sha256`, `size_bytes` | Text, BigInt | Byte của **file thẻ** (cả dòng đầu `<!--cai-widget …-->`) ở **kho blob** (Spec 064), khoá (org, sha256) — cùng sha256 với file hội thoại nguồn |
| `source_kind` | Text | Chỉ `widget_render` (Q2: bỏ đường compose) |
| `source_file_id`, `source_conversation_id`, `source_run_id`, `agent_id`, `prompt` | Text, null | **Chỉ để truy nguồn, không FK.** Hội thoại/file bị xoá thì widget vẫn còn. |
| `created_by` | Text | principal tạo version |
| `created_at` | | |

**`workspace_layouts`**: một dòng mỗi người.

| Cột | Kiểu | Ghi chú |
|---|---|---|
| `org_id`, `principal_id` | PK | |
| `items` | JSONB | `[{"ref": "platform:action" \| "user:<widget_id>" \| "template:<widget_key>", "x", "y", "w", "h"}]` (số nguyên, ô trên lưới — xem "Lưới của bố cục" bên dưới), tối đa 50 mục, `ref` không trùng |
| `version` | Integer | Tăng mỗi lần lưu |
| `updated_at` | | |

Chưa có dòng nào thì dùng bố cục mặc định: các `platform:*` mặc định, cộng các widget Template có
`default_in_workspace: true` (§2). Khi đọc, mục không còn tồn tại (widget đã lưu trữ, thẻ Template đã gỡ hoặc người xem
hết role) bị bỏ khỏi bố cục trả về.

**Lưới của bố cục** (theo `gridPos` của dashboard Grafana: mỗi panel một ô `{x, y, w, h}`, panel dồn lên chỗ trống phía
trên):

- Lưới 12 cột. `x`, `w` tính theo cột; `y`, `h` tính theo hàng lưới. Biên (backend kiểm, sai → 422): `0 ≤ x`,
  `1 ≤ w ≤ 12`, `x + w ≤ 12`, `0 ≤ y ≤ 1200`, `1 ≤ h ≤ 24`. Trần `y` = 50 mục × 24 hàng, đủ cho mọi bố cục đã dồn lên.
- Một hàng cao 40px, khoảng cách giữa hai widget 16px (bằng `gap-4` của lưới cũ). Widget cao `h` hàng chiếm
  `h·40 + (h−1)·16` px; cao tối đa 24 hàng = 1328px (gần trần 1400px của thẻ HTML cũ).
- Dồn lên (float up): theo thứ tự hàng rồi cột, mỗi widget lên cao nhất còn trống; hai widget chồng nhau thì widget sau
  xuống ngay dưới widget trước. Server không từ chối bố cục chồng lấn; server và web đều dồn lên khi đọc
  (`compact_layout` ở backend, `verticalCompactor` của react-grid-layout ở web — cùng kết quả với bố cục không chồng lấn).
- **Cỡ khởi đầu** s/m/l vẫn dùng cho `default_size` của thẻ Template, `size` khi ghim thẻ và nút cỡ nhanh. Một bảng dùng
  chung, chép ở cả hai phía (`SIZE_GRID` trong `task_services/workspace.py` và `widgetSpec.ts`, mỗi bên có chú thích trỏ
  sang bên kia):

  | Cỡ | `w` (cột) | `h` (hàng) | Cỡ ở khung 1152px |
  |---|---|---|---|
  | `s` | 4 | 6 | ~373 × 320px |
  | `m` | 6 | 6 | ~568 × 320px |
  | `l` | 12 | 9 | 1152 × 488px |

- Bố cục mặc định xếp theo thứ tự từ cỡ khởi đầu (`pack_sizes` / `packSizes`): trái sang phải, hết chỗ trong hàng thì
  xuống hàng, rồi dồn lên. Platform: `action` (0,0,6,6), `overview` (6,0,6,6), `agents` (0,6,12,9); thẻ Template
  `default_in_workspace` nối sau theo `default_size`.
- Ghim thẻ mới (`add_to_layout`) hoặc bấm "Thêm" ở thư viện: widget vào góc trên bên trái với cỡ khởi đầu, mọi widget khác
  dời xuống đúng bằng chiều cao của nó rồi dồn lên (widget không nằm dưới nó quay về chỗ cũ).
- **Bố cục cũ** `{ref, size}` (lưu trước khi có lưới) đổi ngay khi đọc, không migration: bỏ mục không còn tồn tại, cỡ →
  bảng trên, vị trí xếp theo thứ tự đã lưu như lưới CSS cũ (`pack_sizes`). Lần lưu sau ghi dạng mới. Giá trị ngoài biên
  trong DB (sửa tay) bị kẹp vào lưới khi đọc thay vì làm hỏng response.

**`workspace_widget_states`**: trạng thái thẻ theo (người, widget).

| Cột | Kiểu | Ghi chú |
|---|---|---|
| `org_id`, `principal_id`, `ref` | PK | `ref` như trên (`user:` hoặc `template:`) |
| `widget_version` | Text | Version của thẻ cá nhân (dạng chuỗi) hoặc sha256 của thẻ Template mà state thuộc về (Q1) |
| `state` | JSONB, null | ≤ 20 000 ký tự khi serialize (bằng `MAX_STATE_CHARS` của web) |
| `version` | Integer | Chống ghi đè (§4) |
| `updated_at` | | |

Thêm `(workspace_widget_versions, "org_id", "html_sha256")` vào `blob_references()`. Nhờ vậy GC và `clear-chats` không xoá
blob HTML của widget, kể cả khi cùng sha256 với file hội thoại vừa bị xoá.

### 2. Thẻ dùng chung trong Template

Template có thêm thư mục tuỳ chọn `widgets/`. Mỗi thẻ là **một file `.widget.html` cùng định dạng file do `widget_render`
sinh**. Nhờ vậy một thẻ agent đã dựng có thể chép nguyên vào Template.

```text
templates/green_sm_fleet/widgets/viec-can-lam-truoc-giao-ca.widget.html
  <!--cai-widget {"title":"Việc cần làm trước giao ca","description":"…","default_size":"m",
                  "default_in_workspace":false,"roles":["quan-ly-doi-xe","giam-doc-van-hanh"]}-->
  <style>…</style> … <script>…</script>
```

- Dòng đầu là một dòng JSON, kết thúc bằng `-->`. Field: `title` (bắt buộc, ≤ 120), `description` (≤ 500), `default_size`
  (`s`/`m`/`l`, mặc định `m` — cỡ khởi đầu, đổi ra ô lưới theo bảng ở §1), `default_in_workspace` (mặc định `false`),
  `roles` (mặc định rỗng). Field lạ bị từ chối.
- Model: `TemplateWidget(widget_key, title, description, default_size, default_in_workspace, roles, file: {path, sha256,
  size})`. `widget_key` lấy theo tên file (slug), `file.path` = `widgets/<widget_key>.widget.html`.
- Byte của file thẻ ghi vào kho blob qua `template_blobs` như file `assets/` của skill. Nội dung Template chỉ giữ manifest,
  nên digest Template đổi khi HTML đổi. Template không có thư mục `widgets/` thì nội dung và digest không đổi.
- Loader và `check_template` chạy `widget_html_problem` trên từng thẻ, kiểm `roles` là role của Template và quét secret.
  Thẻ vi phạm thì Template không seed được và báo đúng file (`widgets/<file>: …`).
- `roles` rỗng nghĩa là mọi member thấy. Có `roles` thì chỉ member giữ một trong các role đó (ở Template hiện hành) thấy
  (Q3).
- Export ghi lại file thẻ đúng byte (từ kho blob của org khi Template đọc từ DB); màn so sánh Template version
  (`template_files`) liệt kê thẻ theo manifest.
- Thẻ mẫu `SAMPLE_CARDS` và `DEMO_TODO_CARD` đã dời sang `templates/green_sm_fleet/widgets/` (`nghen-tram-sac-st03`,
  `san-sang-doi-xe-ca-chieu`, `viec-can-lam-truoc-giao-ca`) và xoá khỏi web (`prototypeSamples.ts` đã xoá).
- **Đưa thẻ cá nhân lên org (giai đoạn 3, chưa làm):**
  - Trên thẻ cá nhân có nút "Đề xuất dùng chung". Nút này tạo ticket (Spec 065) đính kèm version thẻ.
  - Admin hoặc trợ lý quản trị dùng `template_update` thêm mục `widgets`. Thay đổi chỉ áp sau khi người duyệt thẻ diff
    (Spec 065 §6), kể cả ở chế độ Tự động.
  - Phần này cần mở rộng `template_update` để nhận nội dung file thẻ (Q5).

### 3. Tạo thẻ cá nhân: một đường duy nhất qua file `.widget.html`

| Nguồn | Trước | Theo spec này |
|---|---|---|
| Agent gọi `widget_render` | File hội thoại | `POST /me/workspace/widgets {file_id}`: server đọc file, kiểm quyền và HTML, ghi version 1 |
| Nút Ghim dưới câu trả lời | Chép HTML vào `localStorage` | Gọi cùng route trên |
| Tạo widget bằng prompt ở workspace | Giả lập (`DEMO_HARDCODED_CREATE`) | Agent thật chạy trong hội thoại riêng; kết quả cuối có file `.widget.html` → route trên kèm `prompt`. Không có file thẻ → thẻ đang dựng báo "agent chưa dựng thẻ" kèm nút mở hội thoại / thử lại; **không** có lượt model soạn thẻ thứ hai |
| "Dựng lại" | Ghi đè HTML trong `localStorage` | Hỏi lại agent trong đúng hội thoại nguồn, rồi `POST /me/workspace/widgets/{id}/versions {file_id}` → version mới; version cũ giữ nguyên |
| luna soạn (`/widgets/compose`) | Trả HTML, không lưu | **Bỏ hẳn** (Q2): route, `WidgetComposer`, `CAI_WIDGET_MODEL` đã xoá |
| Thẻ Template | Code web | Không tạo dòng; bố cục trỏ `template:<widget_key>` |

Server **không nhận HTML từ client**. HTML chỉ vào bảng widget qua file hội thoại agent đã lưu (`origin = agent`, đuôi
`.widget.html`) có kiểm quyền, nguồn gốc và `widget_html_problem`. File người dùng tải lên không ghim được (422
`not_a_widget_file`). Đây là điều kiện để thẻ không chứa nội dung tuỳ ý do client gửi.

### 4. API (`/api/v1`, router mới `api/workspace.py`, tag `workspace`)

| Method + path | Mô tả | Quyền |
|---|---|---|
| `GET /me/workspace` | `{layout: {items, version}, widgets: [{ref, widget_id, title, version, revision, html_sha256, size_bytes, source{kind, file_id, conversation_id, run_id, agent_id, prompt}, archived, created_at, updated_at}], template_widgets: [{ref, widget_key, title, description, default_size, default_in_workspace, revision, html_sha256, size_bytes}], states: {ref: {state, version, widget_version}}}`. **Không** kèm HTML. `revision` là giá trị gửi ở `widget_version` khi lưu state (version dạng chuỗi / sha256). | `preference.read` trên chính mình (S2) |
| `PUT /me/workspace/layout` | `{items: [{ref, x, y, w, h}], expected_version}`; lưu đúng như gửi (web gửi bố cục đã dồn lên). Sai version → 409 `version_conflict` kèm `current` (bố cục hiện hành, dạng lưới). `ref` không tồn tại, không thuộc mình hoặc trùng → 422 `layout_invalid`. Ô ngoài biên (§1), thiếu `x/y/w/h` hoặc còn gửi `size` → 422 (kiểm schema). | `preference.write` (S2) |
| `POST /me/workspace/widgets` | `{file_id, add_to_layout?: true, size?: "m", prompt?}` → 201 `{widget, layout}` (version 1). Có `add_to_layout` thì đặt thẻ vào góc trên bên trái với cỡ khởi đầu `size` (bảng §1), widget khác dời xuống, trong cùng transaction (đầy 50 mục → 422 `layout_full`). Ghim lại đúng file đó trả widget đã có. | S2 + quyền đọc file như `GET /files/{id}/content` (thành viên + `conversation.read`, file agent theo câu trả lời đã chia sẻ); không đọc được → **404** (che sự tồn tại). File không phải `.widget.html` của agent → 422 `not_a_widget_file`. HTML vi phạm → 422 `widget_html_invalid` (message = lỗi của `widget_html_problem`). |
| `POST /me/workspace/widgets/{widget_id}/versions` | `{file_id, prompt?}` → 201 `{widget}` (version mới; cùng file với version hiện hành thì không tạo thêm) | Như trên. Widget của người khác hoặc đã lưu trữ → 404. Quá 50 version → 422 `too_many_versions`. |
| `GET /me/workspace/widgets/{ref}/content` | HTML (đoạn nội dung, đã bỏ dòng đầu) của version hiện hành: `text/html; charset=utf-8`, `ETag` = sha256 (`If-None-Match` khớp → 304), `Cache-Control: private, no-cache`, `Content-Security-Policy: default-src 'none'; sandbox`, `X-Content-Type-Options: nosniff`. Byte không còn trong kho → 410 `widget_content_missing`. | `user:`: chủ sở hữu (thẻ chưa lưu trữ). `template:`: member thấy được theo `roles`. Còn lại → 404. |
| `PATCH /me/workspace/widgets/{widget_id}` | `{title?, archived?: bool}`. `archived: true` gỡ thẻ khỏi bố cục; `false` khôi phục (kiểm trần 100). | S2, 404 nếu không phải của mình |
| `PUT /me/workspace/states/{ref}` | `{state, widget_version, expected_version}`. Sai `expected_version` → 409 `version_conflict`; `widget_version` cũ (thẻ đã dựng lại) → 409 `widget_version_conflict`; cả hai kèm `current` (state hiện hành). Quá 20 000 ký tự → 413 `state_too_large`. | S2. `ref` phải là widget mình thấy được (widget platform không có state) → không thì 404. |

- Mọi route gọi `PlatformServices.authorize` (audit tự ghi). Sự kiện audit: `workspace.widget_created`,
  `workspace.widget_versioned`, `workspace.widget_archived`, `workspace.widget_restored`. Không ghi nội dung HTML hay state
  vào audit.
- `POST` nhận `Idempotency-Key` theo quy ước mutation; gọi lại cùng `file_id` trả widget đã có. `PUT` bố cục/state và
  `PATCH` lưu đè có `expected_version` (hoặc vốn idempotent) nên không bắt header này.
- Mỗi route có dòng trong `backend/tests/route_authorization.py`:
  - `GET /me/workspace`, `PUT /me/workspace/layout`: 200 kèm lý do owner rule S2 (như `/me/preferences`).
  - Route có `widget_id`, `ref` hoặc `file_id` của người khác: 404 (`HIDDEN`).
- Giới hạn (Q6, hằng số trong `task_services/workspace.py`): tối đa 100 widget chưa lưu trữ mỗi người (422
  `too_many_widgets`), 50 version mỗi widget, 50 mục bố cục. HTML 60 000 ký tự (đã có). State 20 000 ký tự.
- Sinh lại `contracts/openapi.json` và `apps/web/src/api/schema.d.ts` bằng `api.export_contracts` + `gen:types`.

**Hai tab cùng mở:**
- Mỗi lần ghi gửi `expected_version`. Bố cục: gặp 409 thì web gộp theo từng `ref`: ô (vị trí hoặc cỡ) tab mình có đổi
  thì giữ ô của tab mình, không thì lấy ô của server; bỏ mục tab kia đã gỡ; thêm mục tab kia vừa thêm với ô của nó (thắng
  khi trùng chỗ, vì thẻ mới ghim nằm góc trên trái); rồi dồn lên và lưu lần nữa. State: gặp 409 thì lấy bản mới nhất của
  server, dựng lại thẻ với bản đó và báo người dùng.
- Web gom các lần lưu state (debounce 800 ms, mỗi thẻ một lần lưu tại một thời điểm) để tick liên tục không gọi API mỗi
  lần; rời workspace hoặc ẩn tab thì lưu ngay phần còn chờ.

### 5. Web

- Thay `localStorage` bằng `useApiResource` cho `GET /me/workspace` (`useWorkspace.ts`). Kéo, thả, đổi cỡ, ẩn thì lưu qua
  `PUT /me/workspace/layout`: UI đổi ngay, API lỗi thì quay lại bản server và báo.
- `HtmlCard` lấy HTML qua route content (cache theo `ref` + `html_sha256`). `initialState` lấy từ `states[ref]` khi
  `widget_version` khớp `revision`; `onStateChange` gọi `PUT /me/workspace/states/{ref}` (debounce).
- `WidgetAttachment` (nút Ghim) gọi `POST /me/workspace/widgets {file_id, add_to_layout: true}`.
- Thư viện có thêm mục "Thẻ của tổ chức" (`template_widgets`).
- Không nhập dữ liệu `localStorage` của bản dựng thử (Q4: bắt đầu mới); khoá cũ `cai.intelligentWorkspace.v1:<người>` được
  xoá khi mở workspace.
- Bỏ `DEMO_HARDCODED_CREATE` và màn dựng giả. Tạo widget bằng prompt chạy agent thật (Q7). Prompt nhắc trọn tiêu đề một thẻ
  của tổ chức (so khớp bỏ dấu) thì thêm thẻ đó vào bố cục và cho chọn "Vẫn nhờ agent dựng thẻ mới" — với GSM, prompt todo
  của bản demo thêm thẻ Template `viec-can-lam-truoc-giao-ca`. Câu gợi ý dưới ô prompt là câu chung của platform (i18n),
  không còn câu của kịch bản GSM.
- Việc agent đang dựng chỉ giữ trong bộ nhớ của trang (còn khi chuyển trang trong app); tải lại trang thì việc vẫn chạy
  trong hội thoại và thẻ ghim được từ đó.
- Chữ mới trên UI có đủ i18n vi/en.

**Lưới có kéo đổi cỡ** (thay cỡ cố định s/m/l; thư viện `react-grid-layout` 2.2.4, hỗ trợ React 18+):

- Lưới 12 cột × hàng 40px, cách nhau 16px (§1). Kéo widget bằng tay nắm ở tiêu đề (`draggableHandle`), nên thao tác bên
  trong widget (chọn agent trên sơ đồ, tick việc trong thẻ) không dời widget. Kéo góc dưới phải để đổi cỡ cả ngang lẫn
  dọc, bám theo ô; nhỏ nhất 3 cột × 3 hàng trên UI. Khi kéo/đổi cỡ, ô giữ chỗ (viền đứt, token màu của app) cho thấy chỗ
  widget sẽ nằm. Bố cục chỉ lưu một lần khi thả (kéo/đổi cỡ xong), không lưu mỗi lần di chuột.
- Nội dung trong ô: header luôn thấy, thân widget chiếm phần còn lại và cuộn khi dài hơn ô. `HtmlCard` ở chế độ `fill`:
  iframe cao bằng ô, thẻ cuộn bên trong, bỏ qua `cai-card:height` (thẻ dưới câu trả lời trong hội thoại vẫn cao theo nội
  dung). Widget platform nhận cỡ trình bày theo bề ngang ô: `w ≤ 4` → `s`, `w ≤ 8` → `m`, còn lại `l`.
- Thêm: bấm "Thêm" ở thư viện (góc trên trái, cỡ khởi đầu), hoặc kéo từ thư viện vào lưới (ô giữ chỗ đúng cỡ khởi đầu, thả
  đâu nằm đó; widget đang hiện thì giữ cỡ và dời tới ô mới), hoặc thả vào ô cuối dưới lưới (thêm vào cuối). Ẩn: nút ×,
  hoặc kéo widget sang thư viện rồi thả (lưới đo vị trí con trỏ lúc thả).
- Nút cỡ nhanh nhỏ/vừa/lớn đặt ô theo bảng §1 (giữ hàng của widget, widget vướng dời xuống); đây cũng là đường bàn phím.
  "Sắp xếp gọn" đưa mọi widget đang hiện về cỡ khởi đầu và xếp kín từng hàng (platform → thẻ tổ chức → thẻ cá nhân) rồi
  dồn lên; "Bố cục mặc định" như backend.
- Màn hẹp (dưới breakpoint `md`, 768px theo màn như lưới cũ): một cột, widget xếp theo hàng rồi cột, giữ chiều cao, tắt
  kéo/đổi cỡ/thả. Không đo theo bề ngang khung: laptop 1366px mở cả sidebar lẫn thư viện thì khung chỉ còn khoảng 730px,
  đo theo khung sẽ tắt kéo thả đúng lúc đang mở thư viện.
- Thẻ agent đang dựng hiện ở hàng riêng phía trên lưới (chưa có ô); dựng xong thì ghim vào góc trên trái.

### 6. Giai đoạn

| Giai đoạn | Nội dung | Trạng thái |
|---|---|---|
| 1 | Bảng + migration, `blob_references`, route §4 (trừ thẻ Template), web §5 cho thẻ cá nhân, bố cục, state; bỏ route compose (Q2) | Đã triển khai |
| 2 | Mục `widgets/` của Template (model, loader, `check_template`, store + `template_blobs`, export), `template_widgets` trong API, dời thẻ mẫu khỏi code web | Đã triển khai |
| 3 | "Đề xuất dùng chung": ticket + `template_update` nhận mục `widgets` | Chưa làm — cần Q5 và cập nhật Spec 065 |

## Phạm vi file/module

- Backend:
  - `persistence/schema.py`, `migrations/versions/0065_workspace_widgets.py`
  - `persistence/workspace.py` (mới, repository), `persistence/blobs.py` (`blob_references`)
  - `task_services/workspace.py` (mới); `task_services/admin.py` (`template_files` liệt kê thẻ)
  - `api/workspace.py`, `api/schemas/workspace.py` (mới), `api/main.py`
  - `harness/runtime/types.py`: `widget_html_problem` dời từ `conversation_files.py` sang đây (dùng chung cho tool, route
    và Template; không đổi hành vi) + `parse_widget_header`
  - Xoá: `api/widgets.py`, `task_services/widgets.py`, `tests/unit/test_widget_composer.py`
  - Giai đoạn 2: `template/model.py`, `template/loader.py`, `template/store.py`, `template/validate.py`
  - Tests: `tests/unit/test_template_widgets.py`, `tests/integration/test_workspace_widgets.py`,
    `tests/integration/test_migrations.py`, `tests/integration/test_route_authorization_coverage.py`,
    `tests/route_authorization.py`, `tests/unit/test_api_v1_routes.py`
- Contracts: `contracts/openapi.json`, `apps/web/src/api/schema.d.ts`, `apps/web/src/api/client.ts`
- Web: `apps/web/src/components/workspace/intelligent/*` (mới: `useWorkspace.ts`, `workspaceLayout.ts`; xoá:
  `prototypeSamples.ts`), `apps/web/src/i18n/locales/{vi,en}.ts`
- Lưới bố cục: `backend/api/schemas/workspace.py` (`LayoutItem`), `backend/task_services/workspace.py` (`SIZE_GRID`,
  `compact_layout`, `pack_sizes`, `normalize_layout`, `pin_to_top`), `backend/tests/unit/test_workspace_layout.py`;
  web `widgetSpec.ts`, `workspaceLayout.ts`, `IntelligentWorkspaceView.tsx`, `HtmlCard.tsx`, `useWorkspace.ts`,
  `apps/web/src/styles.css` (màu ô giữ chỗ, tay đổi cỡ), `apps/web/package.json` (`react-grid-layout`)
- Template (giai đoạn 2): `templates/green_sm_fleet/widgets/*.widget.html`; skill `rendering-widgets` thay ví dụ mang mã
  kịch bản bằng ví dụ chung và ghi cách dùng `caiCard.state` / `saveState`.

Không sửa `scripts/clear_conversations.py`: script tự đi theo FK, và bảng widget không có FK về hội thoại. Integration test
xác nhận điều này.

## Dependency và contract

- Thêm route mới và schema `WorkspaceView`, `WorkspaceLayoutView`, `LayoutItem`, `UserWidgetView`, `TemplateWidgetView`,
  `WidgetStateView`, `WorkspaceLayoutCommand`, `CreateWidgetCommand`, `WidgetVersionCommand`, `WidgetStateCommand`,
  `PatchWidgetCommand`, `WidgetCreatedView`, `WidgetChangedView`, `LayoutConflictBody`, `StateConflictBody`.
- Bỏ `POST /widgets/compose` và schema `ComposeWidgetCommand`, `ComposedWidgetView`, `WidgetUsageView` (Q2).
- Không thêm action mới: dùng `preference.read/write` (S2) và quyền đọc file hội thoại sẵn có.
- Template (giai đoạn 2): thêm mục tuỳ chọn `widgets`. Template không có thư mục `widgets/` thì nội dung và digest không đổi
  (giống `rooms.yaml`, `OMIT_WHEN_EMPTY`).
- Migration chỉ thêm bảng, không chuyển dữ liệu. Downgrade xoá bảng; blob HTML để GC dọn.
- Lưới bố cục: `LayoutItem` đổi từ `{ref, size}` sang `{ref, x, y, w, h}` (contract sinh lại). Không migration: bố cục cũ
  trong JSONB đổi khi đọc (§1). Web thêm dependency `react-grid-layout` 2.2.4 (ghim đúng version; kéo theo
  `react-draggable`, `react-resizable`). Chỉ import CSS của `react-grid-layout`; CSS của `react-resizable` không cần vì
  tay đổi cỡ được vẽ lại hoàn toàn bằng token của app.

## Acceptance criteria

1. Ghim một thẻ `widget_render` rồi mở workspace ở **trình duyệt khác** (cùng người): thẻ, vị trí và cỡ giống hệt.
2. Tick hai việc và thêm một việc trong thẻ todo, rồi tải lại trang ở trình duyệt khác: thẻ hiện đúng trạng thái đó.
3. Chạy `npm run dev:clear-chats -- --org org-green-sm --yes` (xoá hội thoại và file nguồn của thẻ), rồi khởi động lại
   `npm run dev:all`: thẻ vẫn hiện và vẫn có HTML (blob không bị GC xoá).
4. "Dựng lại" tạo version 2. Bảng version có đủ 1 và 2, version 1 không sửa được (UPDATE/DELETE bị trigger từ chối). Web
   hiện version 2. State của version 1 không dùng cho version 2 (Q1).
5. Hai tab cùng sửa bố cục: tab lưu sau nhận 409, tự gộp, lần lưu thứ hai thành công, không mất widget nào của tab kia.
6. Member khác:
   - Gọi route content, versions, PATCH hay state với `widget_id` của người khác → 404.
   - Gọi `POST /me/workspace/widgets` với `file_id` thuộc hội thoại họ không đọc được → 404 (`GET /files/{id}/content` trả
     403 cho cùng trường hợp; route workspace che sự tồn tại).
   - `GET /me/workspace` không bao giờ trả widget của người khác.
7. `POST /me/workspace/widgets` với file không phải `.widget.html` của agent, hoặc HTML có `fetch(`, `<link href=http…>`,
   `localStorage` → 422 kèm câu lỗi của `widget_html_problem`. State > 20 000 ký tự → 413. Route nào cũng không nhận
   trường `html` từ client (schema `extra=forbid`).
8. Route content trả `Content-Security-Policy: default-src 'none'; sandbox` và `X-Content-Type-Options: nosniff`. Mở thẳng
   URL đó trong trình duyệt không chạy script cùng origin với web.
9. Giai đoạn 2:
   - Template có `widgets/x.widget.html` hợp lệ: seed được, `GET /me/workspace` trả `template:x` cho member đúng role,
     không trả cho member khác role.
   - HTML vi phạm: `npm run template:seed` báo lỗi đúng file.
   - Template không có `widgets/`: digest không đổi.
   - `prototypeSamples.ts` không còn thẻ mẫu và thẻ demo (file đã xoá).
10. Route coverage test pass với các dòng mới trong `route_authorization.py`.
11. Lưới bố cục:
    - Kéo góc dưới phải đổi được cả ngang lẫn dọc, bám theo ô; kéo tay nắm đổi chỗ; khi kéo có ô giữ chỗ; widget dồn lên
      chỗ trống phía trên. Thả xong mới lưu (một `PUT`), tải lại trang ở trình duyệt khác thấy đúng ô.
    - Nội dung dài hơn ô thì cuộn trong ô, ô không tự cao lên.
    - Bố cục cũ `{ref, size}` trong DB hiện thành lưới theo thứ tự cũ (cỡ theo bảng §1); lần lưu sau ghi dạng mới.
    - Ghim thẻ mới: thẻ ở góc trên trái, widget khác dời xuống. Ô ngoài biên → 422.
    - Màn hẹp: một cột, không kéo/đổi cỡ.

## Câu hỏi đã chốt

| # | Câu hỏi | Quyết định |
|---|---|---|
| Q1 | Dựng lại ra version mới thì state của version cũ thế nào? | State gắn với version (`widget_version`). Version mới bắt đầu với state rỗng. Thẻ Template gắn theo sha256 của file thẻ. |
| Q2 | Thẻ luna soạn (`/widgets/compose`) có lưu được không? | **Bỏ hẳn đường compose.** Một đường duy nhất: agent dựng thẻ bằng `widget_render`. Kết quả không có file thẻ → báo rõ, mở hội thoại nguồn; không gọi model lần hai. |
| Q3 | Thẻ Template giới hạn theo role? | Có trường `roles` tuỳ chọn, rỗng = mọi member. Thẻ chỉ chứa HTML tĩnh nên không cấp thêm quyền dữ liệu nào. |
| Q4 | Nhập dữ liệu `localStorage` cũ? | **Không nhập — bắt đầu mới.** Workspace không còn lưu trong `localStorage`; khoá cũ bị xoá. |
| Q5 | Đưa thẻ cá nhân lên org bằng đường nào? | Ticket + `template_update` có mục `widgets` (giai đoạn 3, sửa Spec 065). Không làm route ghi Template riêng. Chưa triển khai. |
| Q6 | Giới hạn số widget và version? | 100 widget chưa lưu trữ mỗi người, 50 version mỗi widget, 50 mục bố cục (hằng số; có thể chuyển sang biến môi trường theo ADR 007). |
| Q7 | Bản demo "prompt → thẻ todo" sau khi có server? | Prompt nhắc tên thẻ Template (GSM: `viec-can-lam-truoc-giao-ca`) thì thêm thẻ đó; prompt khác gọi agent thật (`widget_render`). |

## Ghi chú triển khai

Đã làm (giai đoạn 1–2):

- Migration `0065_workspace_widgets` (4 bảng như §1, trigger bất biến `workspace_widget_versions_immutable`, không FK về
  hội thoại/file) + bảng tương ứng trong `persistence/schema.py`; `alembic check` sạch.
- `persistence/workspace.py` (repository), `task_services/workspace.py` (quyền S2, đọc file qua `FileServices.content`,
  kiểm file/HTML, trần Q6, gộp/409, audit), `api/workspace.py` + `api/schemas/workspace.py`; contract sinh lại.
- Template: `TemplateWidget`, loader đọc `widgets/`, `check_template` kiểm HTML/role/secret, store ghi blob + `template_blobs`,
  export ghi lại đúng byte; GSM có 3 thẻ Template (thẻ mẫu cũ của web).
- Web: `useWorkspace.ts` (đọc qua `useApiResource`, bố cục lạc quan + quay lại khi lỗi, gộp sau 409, state debounce 800 ms,
  409 state → lấy bản server), `workspaceLayout.ts` (gộp, bố cục mặc định, khớp prompt với thẻ của tổ chức),
  `IntelligentWorkspaceView` viết lại trên API, nút Ghim dùng API; `ApiError.details` mang `current` của 409.
- Đường compose đã xoá (backend, route authorization, test, client web).

Khác với bản đề xuất ban đầu:

- `widget_id` là `wg_<uuid hex>` (repo không có ULID).
- `workspace_widgets` thêm cột `title` (tên tự đặt) để `PATCH {title}` không phải tạo version mới.
- `POST` từ file người khác trả 404 (bản đề xuất ghi "giống `GET /files/{id}`", nhưng route đó trả 403).
- Route content dùng `Cache-Control: private, no-cache` + `ETag`/304 để trình duyệt hỏi lại mỗi lần, đọc lại rẻ.
- `template_widgets` trả thêm `default_in_workspace`, `revision`, `html_sha256`, `size_bytes` (web cần để dựng bố cục mặc
  định và cache HTML).
- Thêm sự kiện audit `workspace.widget_restored` cho `PATCH {archived: false}`.

Chưa làm: giai đoạn 3; thẻ dữ liệu sống; đồng bộ SSE giữa tab.

## Verification

- Unit (`npm run test:api`): repository/route contract không cần DB (`extra=forbid`, 413), Template `widgets/` (load,
  digest, lỗi đúng file, export), GSM có 3 thẻ Template, route coverage table.
- Integration (`backend/tests/integration/test_workspace_widgets.py`, `test_route_authorization_coverage.py`,
  `test_migrations.py`) trên DB test: acceptance 1–9 qua API thật, gồm `clear-chats` (gọi đúng
  `scripts/clear_conversations.main`) rồi đọc lại route content, version bất biến, 409 hai tab, 404 người khác, kiểm
  file/HTML/state, header route content, thẻ Template theo role.
- Web (`npm test`): `useWorkspace` (không `localStorage`, lưu lạc quan + quay lại, gộp sau 409, debounce state, 409 state),
  `workspaceLayout`, `WidgetAttachment` (ghim qua API), `IntelligentWorkspaceView` (thẻ từ server, prompt khớp thẻ của tổ
  chức, prompt khác chạy agent).
- Lưới bố cục: unit backend `test_workspace_layout.py` (bảng cỡ, đổi bố cục cũ, kẹp + dồn lên, bố cục mặc định, ghim
  vào góc trên trái, biên của `PUT` layout); integration `test_workspace_widgets.py` (bố cục cũ trong DB đọc ra dạng lưới
  rồi lưu dạng mới, ghim ở góc trên trái); web `workspaceLayout.test.ts` (dồn lên, kẹp, mặc định, thêm/thả/ẩn/cỡ nhanh,
  gộp 409, sắp xếp gọn), `useWorkspace.test.ts`, `HtmlCard.test.tsx` (`fill`), `IntelligentWorkspaceView.test.tsx` (ô
  đúng px ở khung 1200px, đổi cỡ/kéo/kéo sang thư viện/thả từ thư viện qua callback của lưới, cỡ nhanh, màn hẹp).
- Kiểm tay (người dùng): hai trình duyệt khác nhau với cùng người mẫu (acceptance 1, 2, 5); `dev:clear-chats` rồi
  `dev:all` (acceptance 3); mở thẳng URL route content trong trình duyệt (acceptance 8); kéo/đổi cỡ trên lưới bằng chuột
  thật, kéo từ thư viện vào lưới và ra thư viện, màn hẹp (acceptance 11).

Đã chạy khi triển khai (DB test của compose, không đụng DB dev):

- `npm run test:api`: 2194 passed, 3 skipped (gồm sửa 4 test hỏng từ PR #157: pin tool/skill của A01 trong
  `test_green_sm_template.py`, ví dụ mang mã kịch bản trong skill `rendering-widgets`, id test quá dài của
  `test_widget_render.py` vượt giới hạn biến môi trường của Windows).
- `npm run test:db`: 938 passed (gồm `test_workspace_widgets.py` 11, route coverage, migration 0065 + `alembic check`).
- `npm test`: 74 file, 652 passed. `npm run build`: đạt. `api.export_contracts --check`: khớp.
- Chưa kiểm: các bước kiểm tay ở trên; luồng agent thật dựng thẻ bằng model thật (test dùng hội thoại/file tổng hợp).

Đã chạy khi đổi sang lưới bố cục:

- `npm test`: 80 file, 697 passed. `npm run build`: đạt. `npm run test:api`: 2245 passed, 3 skipped.
  `api.export_contracts --check`: khớp.
- `tests/integration/test_workspace_widgets.py` trên DB test của compose: 12 passed (gồm test mới đổi bố cục cũ). Không
  chạy lại toàn bộ `npm run test:db`.
- Chưa kiểm: kéo/đổi cỡ bằng chuột thật trong trình duyệt (test gọi callback của lưới), kéo thả từ thư viện trên Firefox.

## Kết quả review

Chưa có.
