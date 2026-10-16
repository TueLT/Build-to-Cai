# SPEC 068 — Lưu widget, bố cục và trạng thái thẻ của workspace ở server

> **Đổi tên theo [Spec 084](084-artifact-naming.md):** thẻ HTML gọi là **artifact** (tool `artifact_render`, thư mục
> Template `artifacts/`, bảng `artifacts`/`artifact_*`, route `/api/v1/me/artifacts`); "widget" chỉ còn là ô trên lưới
> workspace. Nội dung bên dưới giữ tên cũ lúc viết.

- Trạng thái: **Q1–Q7 đã chốt (mục "Câu hỏi đã chốt"); giai đoạn 1–2 đã triển khai** — chờ Project Lead duyệt spec. Giai đoạn 3 chưa làm.
  Bổ sung 14/10/2026: §7 thẻ có số liệu làm mới được (giai đoạn 4, Q8–Q11 theo mặc định đề xuất), đã triển khai.
  Bổ sung 14/10/2026: §8 dashboard thành thẻ widget, mặt thẻ gọn, Dựng lại giữ bố cục (giai đoạn 5, Q12–Q13 do Project Lead
  chọn), đang triển khai.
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

- ~~**Thẻ có dữ liệu sống**~~ → bổ sung 14/10/2026 ở §7 dưới dạng **làm mới bằng nút** (platform gọi lại tool đã lưu theo
  quyền người xem). Vẫn ngoài phạm vi: tự cập nhật theo lịch hoặc SSE, và thẻ tự gọi tool.
- Đồng bộ tức thời giữa các tab qua SSE. Tab khác chỉ thấy thay đổi khi tải lại hoặc khi bị 409 (§4).
- Chia sẻ thẻ trực tiếp giữa hai người (ngoài đường đưa lên Template).
- Sửa HTML thẻ bằng tay trên UI.
- Widget platform (`platform:*`: Cần bạn xử lý, Tổng quan, Sơ đồ agent, Hội thoại gần đây) vẫn là component React của core.
  Spec này chỉ lưu vị trí và cỡ của chúng trong bố cục.
- Đổi cách render: vẫn `HtmlCard` (iframe `sandbox="allow-scripts"`, không `allow-same-origin`, CSP `default-src 'none'`).
- ~~Dashboard đội xe (skill `building-dashboards`, file `.html` xem bằng `HtmlPreview`, Spec 067) không đổi.~~ → bổ sung
  14/10/2026 ở §8: dashboard thành thẻ Template, agent hiện bằng `widget_render widget_key`.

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
| 4 | §7: nguồn số liệu của thẻ (`widget_render` `data`, `sources` của thẻ Template), route làm mới, snapshot theo người xem, cầu `caiCard.onData`, nút Làm mới; kèm nút giao việc trong thẻ ở hội thoại | Đã triển khai |
| 5 | §8: `widget_render widget_key`, thẻ Template dashboard đội xe (bỏ trang `.html`), mặt thẻ gọn + menu ⋯, Dựng lại giữ bố cục, skill thẻ chỉ có số liệu | Đã triển khai |

### 7. Thẻ có số liệu làm mới được (bổ sung 14/10/2026)

Thẻ hiện số liệu **lấy thẳng từ kết quả tool**, không phải số model gõ lại vào HTML. Bấm "Làm mới" thì platform gọi lại
đúng các tool đó, với đúng args, theo quyền của **người xem**. Không gọi model, bố cục thẻ giữ nguyên, state của thẻ giữ
nguyên. Đây không phải dữ liệu sống: không tự cập nhật theo thời gian, không SSE.

**Chuẩn ngành:**

| Sản phẩm | Cách làm | Rút ra cho cAI |
|---|---|---|
| ChatGPT Intelligent UI (GPT-6, 07/10/2026) | UI do model viết. Số liệu gắn theo ID kết quả tool, server điền giá trị thật. UI **không** gọi tool: chỉ `issueNewTurn` (gửi lượt mới), copy, mở link. Không có làm mới, muốn số mới thì hỏi lại. | HTML do model sinh không được tự gọi tool; số phải đến từ kết quả tool |
| OpenAI Apps SDK, MCP Apps (SEP-1865) | Widget gọi tool qua host (`window.openai.callTool`, `tools/call`) | Widget ở đây do **nhà phát triển** viết và review, không áp được cho HTML model sinh từng lượt |
| Grafana | Panel là một truy vấn đã lưu; làm mới = chạy lại truy vấn với quyền datasource của người xem | Lưu "công thức" lấy dữ liệu (tool + args), không lưu code tự gọi |

cAI lưu danh sách nguồn (tool + args) đã kiểm lúc dựng thẻ; platform chạy lại khi người xem bấm. Phương án "thẻ tự gọi tool"
(`caiCard.callTool`) bị loại: HTML do model viết nên prompt injection (kết quả tool, tài liệu Drive) có thể khiến thẻ gọi mọi
tool đọc dưới quyền người xem.

Nguồn: [OpenUI — How ChatGPT's Intelligent UI works](https://www.openui.com/blog/how-chatgpt-intelligent-ui-works),
[MCP SEP-1865 — MCP Apps](https://modelcontextprotocol.io/seps/1865-mcp-apps-interactive-user-interfaces-for-mcp),
[Alpic — Inside OpenAI's Apps SDK](https://alpic.ai/blog/inside-openai-s-apps-sdk-how-to-build-interactive-chatgpt-apps-with-mcp).

#### 7.1 Nguồn số liệu của thẻ agent dựng

- `widget_render` thêm field tuỳ chọn `data: [{key, source_id}]`, tối đa 8 mục. `key` khớp `^[a-z][a-z0-9_]{0,31}$`,
  không trùng. `source_id` là citation `mcp:<tool_id>:<call_id>` mà agent đã thấy trong lượt này, của chính run hoặc của
  run con.
- Lúc chạy `widget_render`, harness kiểm từng nguồn:
  - Lời gọi nằm trong **cây run của lượt** (run gốc + run con qua `assignments`). Đọc `tool_results` theo cùng cách
    `EvidenceServices._tool_result_source` (`task_services/evidence.py:199`).
  - Lời gọi `status: ok`, `truncated: false`, có `args` (Spec 050).
  - Tool là tool connector đọc gọi trực tiếp: nằm trong `McpGateway.bound_tools(<agent của run gọi tool>)`, không phải tool
    ghi, binding không phải `result: file`.
  - Excerpt parse được thành JSON (object hoặc array), tối đa 20 000 ký tự mỗi nguồn và 50 000 ký tự cho cả `data`.
  - Sai một điều kiện → tool trả lỗi có cấu trúc `widget_data_invalid`, nêu nguồn nào và vì sao, để model sửa. Không lưu
    file.
- File `.widget.html` mang công thức và số liệu đầu ở dòng đầu:
  `<!--cai-widget {"title": …, "sources": [{"key", "agent_id", "tool_id", "args"}], "data": {"<key>": <json>}, "data_as_of": "<ISO>"}-->`.
  `agent_id` là agent của run đã gọi tool. `data_as_of` là thời điểm chạy `widget_render`. Thẻ không có `data` giữ đúng định
  dạng cũ (header chỉ có `title`).
- Ghim (`POST /me/workspace/widgets`, `…/versions`): server đọc header, kiểm lại `sources` (schema; `agent_id` là agent của
  Template hiện hành; `tool_id` bind cho agent đó, là tool đọc, không `result: file`), rồi lưu vào cột mới
  `workspace_widget_versions.data_sources` (JSONB, null khi không có nguồn; bất biến như cả dòng). Header sai → 422
  `widget_html_invalid`.

#### 7.2 Thẻ Template có nguồn

- Header thẻ Template (§2) thêm field tuỳ chọn `sources` cùng schema `[{key, agent_id, tool_id, args}]`. Không có `data`: thẻ
  Template chưa có số cho tới lần làm mới đầu của từng người xem. Web tự làm mới một lần khi thẻ hiện mà người xem chưa có
  snapshot.
- `check_template` kiểm `sources`: `agent_id` có trong Template, `tool_id` bind cho agent đó, là tool đọc, không
  `result: file`, `args` là object. Sai thì báo đúng file (`widgets/<file>: sources[<i>]: …`). Args kiểm theo inputSchema
  lúc làm mới (manifest đã pin của server).
- GSM: chuyển một thẻ có "Số liệu mẫu" sang số thật. Đề xuất `san-sang-doi-xe-ca-chieu` đọc `fleet_get_readiness` (A02
  `gsm-tinh-trang-xe`, args không có `moc` = mốc hiện tại của dữ liệu); bỏ chữ "Số liệu mẫu" khỏi `description`.

#### 7.3 Làm mới

`POST /me/workspace/widgets/{ref}/refresh` (`ref` = `user:<widget_id>` hoặc `template:<widget_key>`), body rỗng. Gọi lại
nghĩa là làm mới lần nữa, nên không bắt `Idempotency-Key`.

- Quyền: thấy được thẻ như route content (§4), không thì 404. Thẻ không có nguồn → 422 `widget_not_refreshable`.
- Từng nguồn, chạy tuần tự:
  1. **Quyền chạy agent.** Người xem có `agent.execute` trên agent dựng thẻ (thẻ cá nhân: `agent_id` của version hiện hành)
     và trên agent nguồn, qua `PlatformServices.authorize` (có audit). Thẻ Template chỉ cần agent nguồn. Thiếu → nguồn đó
     lỗi `denied`, các nguồn khác vẫn chạy.
  2. **Scope như delegation.** `prepare_execution_scope(người xem, agent dựng thẻ)`; agent nguồn khác agent dựng thì thu hẹp
     như `narrow_child_scope` → quyền = người xem ∩ agent dựng thẻ ∩ agent nguồn. Thẻ Template: người xem ∩ agent nguồn.
  3. **Run neo, không model.** Một dòng `runs` cho mỗi agent nguồn trong một lần làm mới: `initiator_id` = người xem,
     `agent_id` = agent nguồn, `objective` = "Làm mới thẻ <tiêu đề>", không `conversation_id`, kết thúc ở `succeeded` hoặc
     `failed`. Tiền lệ: `task_services/template_changes.py:378`. Run neo dùng cho audit lời gọi tool (`ToolCallAudit.run_id`)
     và subject của binding `account: user`. Worker không nhận các run này (không bao giờ `queued`).
  4. **Gọi tool qua đúng gate.** `McpGateway.call_tool` dựng trên **Template hiện hành** (không phải version lúc dựng thẻ),
     args đã lưu: binding, inputSchema đã pin, `tool.execute` + `source.read`, phạm vi tài nguyên (Spec 039), egress,
     credential. Không dùng memo (Spec 052). Tool đã gỡ hoặc không còn là tool đọc → `source_unavailable`.
  5. Excerpt → JSON như §7.1. Lỗi ghi `{key, code, message}`; `code` ∈ `denied`, `source_unavailable`, `tool_error`,
     `not_json`, `too_large`, `truncated`.
- Bảng mới **`workspace_widget_data`**, snapshot theo người xem (cùng thẻ, người khác quyền khác thì số khác):

  | Cột | Kiểu | Ghi chú |
  |---|---|---|
  | `org_id`, `principal_id`, `ref` | PK | `ref` như bố cục |
  | `widget_version` | Text | Như `workspace_widget_states`; dựng lại thẻ thì snapshot cũ bỏ |
  | `data` | JSONB | Theo `key`; key lỗi giữ giá trị của snapshot trước |
  | `errors` | JSONB | Lỗi của lần làm mới gần nhất |
  | `fetched_at` | Timestamp | Thời điểm làm mới |

  Ghi đè mỗi lần, không giữ lịch sử. Không FK về hội thoại (như §1).
- Trả 200 `{data, data_as_of, errors}`. Mọi nguồn đều lỗi vẫn trả 200, kèm `errors` và `data` của snapshot trước.
- Bấm dồn: cùng (người xem, ref) trong 5 giây → 429 `refresh_too_soon` kèm `retry_after`.
- Audit `workspace.widget_refreshed` (`ref`, số nguồn ok/lỗi). Không ghi số liệu vào audit. Lời gọi tool đã được gateway
  audit.
- Chạy đồng bộ trong request: tool đọc nhanh, trần thời gian theo timeout của gateway. Không qua worker.

`GET /me/workspace/widgets/{ref}/data` → `{data, data_as_of, errors}`: snapshot mới nhất của người xem; chưa có thì `data` +
`data_as_of` của header (thẻ cá nhân) hoặc `data: null` (thẻ Template). Quyền như route content. `GET /me/workspace` thêm
`refreshable: bool` cho mỗi widget và thẻ Template (không kèm số liệu).

#### 7.4 Cầu thẻ (`HtmlCard`)

- `window.caiCard.data`: object theo `key`, null khi thẻ không có nguồn. `caiCard.dataAsOf`: chuỗi ISO.
- `caiCard.onData(fn)`: gọi `fn(data, {dataAsOf, errors})` ngay khi đăng ký nếu đã có số liệu, và sau mỗi lần làm mới.
- Trang cha gửi `cai-card:data {data, data_as_of, errors, nonce}` vào đúng iframe của thẻ; **không dựng lại iframe**, nên
  state và tab đang mở trong thẻ giữ nguyên.
- Cầu không có lệnh gọi tool hay gọi API.

#### 7.5 Web

- Header widget có `refreshable` trên workspace: nút Làm mới (icon), dòng nhỏ "Số liệu lúc HH:MM ngày DD/MM" theo
  `data_as_of`. Đang làm mới thì icon quay. Có lỗi nguồn thì hiện dấu cảnh báo, tooltip liệt kê lỗi (chữ theo `code`, i18n
  vi/en). 429 → nút tạm khoá tới `retry_after`.
- Thẻ dưới câu trả lời trong hội thoại: hiện số liệu đầu từ header kèm "Số liệu lúc …"; không có nút Làm mới (ghim vào
  workspace để làm mới).
- Thẻ Template có nguồn mà người xem chưa có snapshot: tự làm mới một lần khi thẻ hiện.
- **Sửa kèm, nút giao việc trong thẻ ở hội thoại:** `WidgetAttachment` không truyền `onAction` cho `HtmlCard`
  (`WidgetAttachment.tsx:81`), nên nút `data-cai-action` trong hội thoại không làm gì (chỉ chạy sau khi ghim). Nối vào hội
  thoại đó: gửi câu giao việc như người dùng gõ ở ô soạn, tới agent đã dựng thẻ; phòng nhóm kèm mention agent (như sửa lỗi
  Dựng lại 14/10, `askAgain` trong `widgetRuns.ts`).

#### 7.6 Skill `rendering-widgets`

Thêm mục "Số liệu làm mới được":

- Gắn `data` cho con số lấy từ tool chỉ số trả JSON. Không gắn cho số tính trong `sandbox_run` hay từ export CSV: những số
  đó không làm mới được.
- Để trống tham số mốc thời gian khi muốn làm mới ra mốc mới nhất (tool GSM: `moc` rỗng = mốc hiện tại của dữ liệu).
  Người dùng hỏi đúng một mốc cũ thì vẫn ghi mốc đó; làm mới sẽ ra lại mốc ấy.
- Số có nguồn **phải** vẽ từ `caiCard.data` trong `caiCard.onData` (gán `textContent`), không gõ vào HTML. Kèm một ví dụ
  ngắn.

#### Ngoài phạm vi của §7

- Tự làm mới theo lịch, SSE.
- Chạy lại `sandbox_run` hoặc export CSV (chuỗi Spec 067).
- Thẻ tự gọi tool (`caiCard.callTool`).
- Tham số người xem chọn (drill-down theo trạm, ngày): để sau, khi có use case. Hướng an toàn là tham số agent khai sẵn
  kèm danh sách giá trị cho phép.
- Lịch sử snapshot.

**Ghi chú demo:** số liệu fleet chỉ đổi khi đồng hồ dữ liệu chạy (`sim.clock_control.mode`,
`tools/fleet_db/schema/010_platform_clock.sql`). `frozen`, hoặc `real` khi đã chạm `data_end`, thì làm mới ra cùng số;
muốn thấy số đổi giữa hai lần bấm thì dùng `accelerated`.

### 8. Dashboard thành thẻ widget, mặt thẻ gọn (bổ sung 14/10/2026)

**Vấn đề (thử 14/10, org-green-sm):**

- Yêu cầu "widget dashboard hằng ngày": skill `building-dashboards` lấy số bằng `fleet_get_dashboard` (`result: file`)
  rồi lưu trang `.html`. File không làm nguồn §7 được, nên thẻ A01 dựng thêm là thẻ tĩnh (lần `widget_render` có `data`
  bị từ chối, lần sau không có nguồn). Trang `.html` không ghim được (chỉ `.widget.html`).
- "Dựng lại" gửi agent câu "Dựng lại thẻ … với số liệu mới nhất" mà agent không thấy HTML cũ, nên mỗi lần ra một bố cục mới.
- Mặt thẻ nhiều chữ thừa: dòng phụ (prompt · agent), chân thẻ ("Số liệu chụp lúc dựng thẻ", "Version 2", "Tự cập nhật từ
  tool: sắp có", "Nguồn: câu trả lời của agent"), ghi chú khuyên việc và nút giao việc agent tự thêm. Nút Làm mới (§7.5) là
  icon nhỏ ở dòng phụ, cạnh icon Dựng lại gần giống.

**Chuẩn ngành:** OpenAI Apps SDK và MCP Apps (SEP-1865) tách **khung UI dựng sẵn** khỏi **kết quả tool**: tool khai template
UI (`openai/outputTemplate`, resource `ui://`), host render template đó với `structuredContent` của lần gọi tool; model không
viết lại UI mỗi lượt. Grafana: panel là truy vấn đã lưu + cách vẽ cố định. §8 làm đúng như vậy: thẻ Template là khung, kết
quả tool là dữ liệu (nguồn như §7).

**Yêu cầu của Project Lead (14/10/2026):**

1. Dashboard đội xe trông đúng như mockup đã duyệt ([Widget Card Kit](https://claude.ai/artifact/2pVcrE2qCKwbLkYf8dXJsE),
   version 3).
2. Artifact trong hội thoại đẹp và dùng được cho nhiều use case, không chỉ dashboard.
3. Widget trên workspace **là** artifact đó (cùng renderer, cùng giao diện, cùng tương tác), chỉ khác chỗ hiện.

#### 8.0 Bộ component của thẻ (platform)

- `HtmlCard` nhúng sẵn vào **mọi** thẻ (trong hội thoại và trên workspace) một bộ component do platform viết: CSS + JS của
  platform, không tính vào trần 60 000 ký tự của thẻ. Model không viết code vẽ.
- Component là custom element dùng trong HTML của thẻ, vẽ đúng như mockup:

| Component | Dùng cho | Thuộc tính chính |
|---|---|---|
| `<k-stats>` > `<k-stat>` | 2–4 con số chính | `label`, `bind`/`value`, `unit`, `decimals`, `of` (tổng: "100/400 xe"), `compare`, `compare-label`, `better="up\|down"` (màu ▲/▼ theo nghĩa), `sub` (mẫu `{path}`) |
| `<k-bars>` | So sánh các mục cùng loại | `bind` (mảng), `label`, `value`, `unit`, `decimals`, `max`, `flag="min\|max"`, `sub`; ≤ 8 thanh, tự sắp xếp |
| `<k-breakdown>` | Các phần của một tổng | `bind`, `label`, `value`, `unit`; ≤ 6 phần, tự tính %, màu theo thang của theme |
| `<k-trend>` > `<k-series>` | Xu hướng theo thời gian | `labels`, `unit`, `decimals`, `height` (mặc định 220px); `<k-series name bind>` ≤ 4, chuỗi đầu là chính; tooltip khi rê chuột |
| `<k-table>` > `<k-col>` | Vài dòng nhiều trường | `bind`; `<k-col key label num unit decimals text chips>`; ≤ 6 dòng, ≤ 5 cột, cột trạng thái dùng chip cố định |
| `<k-section title>`, `<k-cols>` | Tiêu đề phần, hai cột tự xuống dòng | — |

- `bind` là đường dẫn trong `caiCard.data` (`readiness.moc.ty_le_san_sang`). Component tự vẽ lại sau mỗi lần Làm mới
  (`caiCard.onData`), nên thẻ dùng component làm mới được mà model không viết script. `value` (số gõ tay) vẫn nhận cho thẻ
  không có nguồn.
- Màu chỉ đến từ nghĩa (`better`, `flag`, chip trạng thái) và token theme sáng/tối; số giữ màu chữ thường, chỉ dòng ▲/▼ có màu.
- HTML tự do và bộ class `k-*` cũ vẫn dùng được: thẻ checklist, công cụ tính, giải thích khái niệm… Component là đường mặc định
  cho thẻ số liệu, không bắt buộc.
- Mockup (file nguồn của artifact trên) là tham chiếu giao diện; renderer trong mockup là bản tham khảo cho component.

#### 8.1 Agent hiện thẻ Template trong hội thoại (`widget_render` `widget_key`)

- `widget_render` thêm field tuỳ chọn `widget_key`. Có đúng một trong hai: `html` hoặc `widget_key` (cả hai hoặc không cái
  nào → `invalid_args`). `title` tuỳ chọn khi có `widget_key` (mặc định tiêu đề thẻ Template).
- Có `widget_key`:
  - Thẻ là thẻ Template của **Template run đã pin**, và requester thấy được theo `roles` (như `GET /me/workspace`). Không có
    hoặc không thấy → `widget_not_found` (không nói thẻ có tồn tại hay không).
  - Thẻ phải có `sources` (§7.2); `data` bắt buộc và tập `key` **đúng bằng** tập `key` của `sources`. Mỗi nguồn kiểm như
    §7.1, thêm: `tool_id` của lời gọi = `tool_id` khai ở thẻ, agent của run gọi tool = `agent_id` khai ở thẻ. Sai →
    `widget_data_invalid`, không lưu file.
  - File `.widget.html` mới của hội thoại = HTML thẻ Template **chép nguyên byte** (đọc từ kho blob, `template_blobs`) + header
    `{title, widget_key, sources, data, data_as_of}`. `sources` lấy `args` của **lời gọi thật** (vd `ngay` agent đã truyền).
  - Ghim, làm mới, state: như thẻ cá nhân §7. Bố cục luôn đúng thẻ Template vì HTML không do model viết.
- Platform, không gắn kịch bản: Template nào có thẻ có `sources` đều dùng được.

#### 8.2 Dashboard đội xe là thẻ Template (Template GSM)

- Thẻ mới `templates/green_sm_fleet/widgets/dashboard-doi-xe.widget.html`: `title` "Dashboard đội xe", `default_size` `l`,
  `roles` `[giam-doc-van-hanh, quan-ly-doi-xe]`, `sources: [{key: "dashboard", agent_id: "gsm-quan-ly-doi-xe", tool_id:
  "fleet_get_dashboard", args: {}}]`.
  - Bố cục đúng thẻ "Dashboard đội xe" của mockup đã duyệt, viết bằng component §8.0: `<k-stats>` 4 ô (Tỷ lệ sẵn sàng
    kèm "300/400 xe", Xe sẵn sàng `of` tổng xe, Chờ sạc, Đáp ứng nhu cầu; so với "hôm qua"); `<k-trend>` toàn bề ngang cao 300px
    (toàn đội + từng khu vực, 7 ngày lúc 06:00); `<k-cols>` gồm `<k-breakdown>` "Theo lý do" và `<k-table>` "Theo khu vực".
    `bind` trỏ vào JSON của `fleet_get_dashboard` (đổi tên đường dẫn theo đúng output của tool).
  - Không Chart.js hay CDN (thẻ không có mạng). ≤ 60 000 ký tự, qua `widget_html_problem`.
- `tools.yaml`: `fleet_get_dashboard` bỏ `result: file`, kết quả JSON vào context. Kết quả phải **không bị cắt**: ≤
  `CAI_MCP_MAX_OUTPUT_CHARS` (mặc định 8 000) và ≤ 20 000 ký tự (§7.1). Đo trên fixture cỡ dữ liệu thật; vượt thì gọn output
  của tool ở `tools/mcp_fleet_db/server.py` (vd bỏ phần tóm tắt trùng với spec), không nâng trần env.
- Skill `building-dashboards` viết lại: `fleet_get_dashboard` một lần (`ngay` chỉ khi requester nêu ngày; để trống thì Làm
  mới ra mốc mới nhất) → `widget_render {widget_key: "dashboard-doi-xe", data: [{key: "dashboard", source_id}]}` → câu trả lời
  3–5 dòng. Không `sandbox_run`, không `files_save`, không tự viết HTML. `required_tools: [fleet_get_dashboard,
  widget_render]`. Chỉ dẫn A01 (`agents/gsm-quan-ly-doi-xe.yaml`) sửa theo.
- Bỏ trang `.html` của dashboard: xoá `skills/building-dashboards/scripts/build_dashboard.py`, `assets/dashboard.html` và
  test chỉ kiểm hai file đó; test khác dùng dashboard (`test_green_sm_flow`, `test_office_skills_sandbox`,
  `test_fleet_db_server`) sửa theo. Cơ chế xem file HTML của Spec 067 §1 (`HtmlPreview`) giữ nguyên cho file HTML khác.
- Thẻ trong thư viện: chưa có snapshot thì tự làm mới lần đầu (§7.5), như `san-sang-doi-xe-ca-chieu`.

#### 8.3 Mặt thẻ gọn (web)

Mặt thẻ chỉ còn tiêu đề và nội dung. Thông tin phụ vào menu ⋯ của thẻ.

| Phần | Trước | Sau |
|---|---|---|
| Dòng phụ dưới tiêu đề (prompt · agent) | Hiện | Bỏ |
| Chân thẻ (`WidgetSource`: chụp lúc dựng, Version n, "sắp có", Nguồn) | Hiện | Bỏ |
| Làm mới (thẻ có nguồn) | Icon nhỏ ở dòng phụ | Icon ở góc phải header (chỗ Dựng lại cũ), cạnh đó mốc ngắn "HH:MM DD/MM" của `data_as_of` và dấu lỗi nguồn (tooltip như §7.5) |
| Dựng lại (thẻ cá nhân) | Icon ở góc phải header | Mục trong menu ⋯ của thẻ, nhãn vẫn "Dựng lại" (giữ bố cục, §8.4) |
| Menu ⋯ của thẻ (mới) | — | Dựng lại, Mở hội thoại nguồn (thay link "Nguồn"), dòng chú thích "Version n · <agent>" |
| Thư viện: ô "Dữ liệu sống – Sắp có", chip "Tự cập nhật từ tool: sắp có" | Hiện | Bỏ |

- Thẻ dưới câu trả lời trong hội thoại (`WidgetAttachment`) **cùng khung với thẻ trên workspace** (yêu cầu 3): tiêu đề, mốc
  số liệu, nút Ghim, menu ⋯; không prompt, agent, version hay chữ "sắp có". Rộng bằng cột câu trả lời (bỏ trần 720px nếu
  cột rộng hơn). Cùng `HtmlCard`, cùng component, nên thẻ đã ghim trông và tương tác y như trong hội thoại.
- Thẻ Template: không có Dựng lại; menu ⋯ chỉ có mục áp dụng được.

#### 8.4 Dựng lại giữ bố cục

- Câu Dựng lại (`intelligentWs.rebuildPrompt`, `widgetRuns.ts`) kèm `file_id` file thẻ của version hiện hành: agent đọc thẻ
  cũ bằng `files_read`, giữ nguyên bố cục, các phần và cách trình bày, chỉ thay số liệu; thẻ có `widget_key` thì gọi lại
  `widget_render` với đúng `widget_key` đó.
- File nguồn đã bị xoá (`dev:clear-chats`) thì agent không đọc được thẻ cũ, dựng như câu cũ. Ghi nhận, không xử lý thêm.

#### 8.5 Skill `rendering-widgets`: component, mẫu đã duyệt, thẻ chỉ có số liệu

- Thẻ số liệu dựng bằng component §8.0. Skill có **mẫu bố cục đã duyệt** chép từ mockup (đặt ở `references/`, không tính vào
  trần token): "chỉ số + so sánh" (Sẵn sàng đội xe), "chỉ số + phân rã" (Xe chưa sẵn sàng), "chỉ số + bảng" (Trạm sạc),
  "chỉ số + xu hướng" (Xu hướng sẵn sàng). Agent chọn mẫu gần nhất, chỉ đổi nhãn và `bind`; HTML tự do chỉ khi yêu cầu cần
  thứ component không có.
- Chữ ít: tiêu đề 2–6 từ; nhãn không lặp đơn vị ("Sửa chữa", không "Xe sửa chữa"); tiêu đề phần không lặp tiêu đề thẻ ("Theo
  khu vực"); một nhãn so sánh cho cả thẻ ("hôm qua"); tổng đặt cạnh số bằng `of`, không viết "trên 400 xe".
- Thẻ gồm: con số chính, so sánh, danh sách hoặc bảng ngắn, mốc dữ liệu. **Không** ghi chú khuyên việc, **không** nút giao
  việc (`data-cai-action`), trừ khi người dùng yêu cầu rõ. Kết luận và đề xuất viết ở câu trả lời trong hội thoại.
- Thiếu số liệu: ghi "chưa có số liệu" ngay tại ô đó (`.k-hint`), câu trả lời nói rõ thiếu gì; không thêm `.k-note.warn`.
- Số trên thẻ lấy trong **chính lượt này** từ tool chỉ số trả JSON (A01 giao A02–A04) và gắn `data` (§7.6); không lấy số
  từ câu trả lời trước, export CSV hay dashboard. Yêu cầu dashboard → skill `building-dashboards` (§8.2).
- Bỏ phần hướng dẫn nút giao việc và `.k-note` khuyên việc trong skill; ví dụ chỉ có số. Tổng skill của A01 vẫn ≤ 12 000
  token (`DEFAULT_AGENT_SKILLS_MAX_TOKENS`); `check_template` pass.
- Cơ chế `data-cai-action` (§7.5) giữ nguyên cho thẻ cần nút (vd thẻ Template `san-sang-doi-xe-ca-chieu`).

#### Ngoài phạm vi của §8

- Làm mới theo lịch (dashboard "hằng ngày" = bấm Làm mới, hoặc routine hỏi lại agent mỗi sáng).
- Thẻ Template do người dùng chọn tham số (ngày, khu vực).
- Đổi thẻ Template khác sang khung + dữ liệu.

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
- Giai đoạn 4 (§7):
  - Backend: migration `0067_widget_data` (cột `workspace_widget_versions.data_sources`, bảng `workspace_widget_data`) +
    `persistence/schema.py`; `harness/runtime/types.py` (`WidgetRenderQuery.data`, header `sources`/`data`/`data_as_of`);
    harness `widget_render` (kiểm nguồn trong cây run); `persistence/workspace.py`, `task_services/workspace.py` (kiểm
    `sources` khi ghim, làm mới, run neo, snapshot), `api/workspace.py`, `api/schemas/workspace.py`; `template/model.py`,
    `template/loader.py`, `template/validate.py` (`sources` của thẻ Template).
  - Tests: `tests/unit/test_widget_render.py`, `tests/unit/test_template_widgets.py`,
    `tests/integration/test_workspace_widgets.py`, `tests/integration/test_migrations.py`, `tests/route_authorization.py`.
  - Contracts: `contracts/openapi.json`, `apps/web/src/api/schema.d.ts`, `apps/web/src/api/client.ts`.
  - Web: `HtmlCard.tsx` (cầu `caiCard.data` / `onData`, `cai-card:data`), `WidgetAttachment.tsx` (số liệu đầu, `onAction`),
    `IntelligentWorkspaceView.tsx` / `useWorkspace.ts` (nút Làm mới, snapshot), i18n vi/en, nơi `WidgetAttachment` được
    dùng (`FileAttachments.tsx`, `ConversationView.tsx`) để nối `onAction`.
  - Template: skill `rendering-widgets` (§7.6); `widgets/san-sang-doi-xe-ca-chieu.widget.html` (§7.2).
- Giai đoạn 5 (§8):
  - Backend: `harness/runtime/types.py` (`WidgetRenderQuery.widget_key`, header `widget_key`), `harness/runtime/widget_data.py`
    và `conversation_files.py` (kiểm nguồn khớp `sources` của thẻ Template, chép HTML thẻ), `harness/coordination/graphs.py`
    (mở `WidgetDataContext` khi có `widget_key`), `harness/coordination/runner.py` (`template_cards_for`: thẻ Template của version
    run đã pin theo roles của requester, đưa vào `ConversationFilesTool`), `harness/runtime/native_protocol.py`, tool catalog
    (`widget_render` mô tả field mới).
  - Tests: `tests/unit/test_widget_render_data.py`, `tests/unit/test_widget_render_graph.py`, `tests/unit/test_green_sm_template.py`,
    `tests/unit/test_fleet_db_server.py`, `tests/unit/test_building_dashboards_skill.py` (xoá hoặc thay),
    `tests/integration/test_green_sm_flow.py`, `tests/integration/test_office_skills_sandbox.py`,
    `tests/integration/test_workspace_widgets.py`.
  - Web: `HtmlCard.tsx` + `cardKit.js` + `cardKitCss.ts` (bộ component §8.0: CSS + JS nhúng vào mọi thẻ), `WidgetFrameParts.tsx`
    (mốc, Làm mới, menu ⋯ dùng chung), `IntelligentWorkspaceView.tsx`
    (header, menu ⋯ của thẻ, bỏ `WidgetSource` và ô "Dữ liệu sống"), `WidgetAttachment.tsx` (cùng khung với workspace),
    `widgetRuns.ts` (câu Dựng lại kèm `file_id`), i18n vi/en, test đi kèm.
  - Template: `widgets/dashboard-doi-xe.widget.html` (mới), `tools.yaml` (`fleet_get_dashboard` bỏ `result: file`), skill
    `building-dashboards` (viết lại, xoá `scripts/build_dashboard.py`, `assets/dashboard.html`), skill `rendering-widgets`
    (§8.5), `agents/gsm-quan-ly-doi-xe.yaml`; `tools/mcp_fleet_db/server.py` nếu cần gọn output (§8.2).
  - Docs: Spec 067 §2 ghi chú dashboard chuyển sang thẻ (Spec 068 §8).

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
- Giai đoạn 4 (§7):
  - Route mới: `POST /me/workspace/widgets/{ref}/refresh`, `GET /me/workspace/widgets/{ref}/data`, mỗi route một dòng
    trong `route_authorization.py`.
  - Schema mới: `WidgetDataSource`, `WidgetDataView`; field mới: `refreshable` trên `UserWidgetView` và
    `TemplateWidgetView`; `WidgetRenderQuery.data` của tool.
  - Template: field tuỳ chọn `sources` trong header thẻ `widgets/`. Thẻ không có `sources` thì nội dung và digest
    Template không đổi.
  - Migration `0067_widget_data` chỉ thêm cột (nullable) và bảng. Downgrade xoá cả hai.
  - Không thêm action mới: `preference.read/write` (S2), `agent.execute` và gate `tool.execute`/`source.read` sẵn có.
- Giai đoạn 5 (§8):
  - Tool `widget_render`: field mới `widget_key` (tuỳ chọn, loại trừ với `html`), mã lỗi mới `widget_not_found`. Không đổi
    route API. Header file thẻ có thêm `widget_key`.
  - Binding `fleet_get_dashboard` của Template GSM đổi từ `result: file` sang kết quả vào context (đổi digest Template).
  - Không thêm action, không migration.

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
12. Số liệu của thẻ (§7.1):
    - Agent dựng thẻ có `data` trỏ tới kết quả `fleet_get_readiness` của A02 (run con): file có `sources` + `data`; thẻ
      trong hội thoại hiện số từ `caiCard.data` kèm "Số liệu lúc …".
    - `source_id` ngoài cây run, của tool ghi, của binding `result: file`, kết quả bị cắt hoặc không phải JSON →
      `widget_render` trả `widget_data_invalid`, không có file.
13. Làm mới (§7.3):
    - Thẻ đã ghim, bấm Làm mới: một `POST`, tool được gọi lại với args đã lưu, audit lời gọi tool mang run neo. Thẻ nhận
      `cai-card:data`, iframe không dựng lại (việc đã tick vẫn còn), "Số liệu lúc" đổi.
    - Đồng hồ dữ liệu `accelerated`: số đổi giữa hai lần làm mới cách nhau đủ lâu.
14. Người xem không có `agent.execute` trên agent nguồn: nguồn đó lỗi `denied`, nguồn khác vẫn cập nhật, số của nguồn lỗi
    không lộ ra.
15. Thẻ Template có `sources`: member đúng role thấy thẻ và thẻ tự làm mới lần đầu. `check_template` từ chối tool không bind,
    tool ghi, binding `result: file`, kèm lỗi đúng file. Template không có `sources` nào: digest không đổi.
16. Làm mới hai lần trong 5 giây → 429. Thẻ không có nguồn → 422 `widget_not_refreshable`. `ref` của người khác → 404.
17. Cầu `HtmlCard` không có lệnh gọi tool hay API; HTML thẻ có `fetch(` vẫn bị từ chối như cũ.
18. Nút `data-cai-action` trong thẻ ở hội thoại giao được việc cho agent đã dựng thẻ (phòng nhóm: kèm mention agent).
19. Dashboard (§8.2): hỏi A01 "dashboard đội xe" → `fleet_get_dashboard` (kết quả JSON, không phải file, không bị cắt) →
    `widget_render widget_key` → thẻ trong hội thoại có đúng HTML của thẻ Template `dashboard-doi-xe` và số từ `data`. Không có
    `sandbox_run`, `files_save` hay file `.html`. Ghim rồi Làm mới: bố cục không đổi, số và mốc đổi theo dữ liệu.
20. `widget_render widget_key` (§8.1): thẻ không có / requester không thấy theo `roles` → `widget_not_found`; thiếu hoặc thừa
    `key`, nguồn khác `tool_id` hoặc khác `agent_id` khai ở thẻ → `widget_data_invalid`; có cả `html` lẫn `widget_key` →
    `invalid_args`. Không lưu file trong mọi trường hợp lỗi.
21. Thẻ `dashboard-doi-xe` trong thư viện: member đúng role thấy, tự làm mới lần đầu; thẻ không tải gì từ mạng (biểu đồ
    SVG inline), qua `widget_html_problem`; `check_template` pass.
22. Mặt thẻ (§8.3): không còn dòng phụ prompt · agent, chân thẻ `WidgetSource`, chữ "sắp có" (thẻ, thư viện, hội thoại).
    Thẻ có nguồn: Làm mới ở góc phải header kèm mốc; thẻ cá nhân: Dựng lại và Mở hội thoại nguồn nằm trong menu ⋯.
23. Dựng lại (§8.4): câu gửi agent có `file_id` của version hiện hành và yêu cầu giữ bố cục; thẻ có `widget_key` thì câu nêu
    `widget_key`.
24. Skill (§8.5): thẻ A01 dựng (scripted) không có `data-cai-action` hay `.k-note` khuyên việc khi người dùng không yêu
    cầu; tổng skill của A01 ≤ 12 000 token.
25. Component (§8.0): thẻ chỉ có `<k-stats>`, `<k-bars>`, `<k-breakdown>`, `<k-trend>`, `<k-table>` với `bind` vẽ đúng số từ
    `caiCard.data`; Làm mới (`cai-card:data`) vẽ lại số mà không dựng lại iframe; theme sáng/tối đổi màu đúng token. Thẻ HTML
    cũ dùng class `k-*` vẫn hiện như trước.
26. Cùng một thẻ trong hội thoại và trên workspace: cùng khung (tiêu đề, mốc, menu ⋯), cùng nội dung và tương tác.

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
| Q8 | Làm mới chạy theo quyền ai? | **Người xem** (người xem ∩ agent dựng thẻ ∩ agent nguồn, như delegation). Không dùng quyền của người dựng thẻ: thẻ Template và thẻ dùng chung sau này không được cho người xem thấy số họ không có quyền đọc. Mặc định 14/10, chờ duyệt. |
| Q9 | Snapshot chung hay theo người? | **Theo người xem**, vì quyền mỗi người khác nhau. Mặc định 14/10, chờ duyệt. |
| Q10 | Chạy trong request hay qua worker? | **Trong request** (tool đọc nhanh, tối đa 8 nguồn, tuần tự). Qua worker khi có nguồn chậm. Mặc định 14/10, chờ duyệt. |
| Q11 | Template version khi làm mới? | **Version hiện hành**. Tool đã gỡ hoặc đổi thành tool ghi thì nguồn lỗi `source_unavailable`, không gọi theo version cũ. Mặc định 14/10, chờ duyệt. |
| Q12 | Dashboard là trang `.html` hay thẻ widget? | **Thẻ widget** (Project Lead, 14/10/2026): skill dashboard ra thẻ ghim và làm mới được; khung dựng sẵn (thẻ Template), agent chỉ đưa dữ liệu (§8.1–8.2). Bỏ trang `.html` của dashboard. |
| Q14 | Mọi thẻ phải theo một schema cố định? | **Không.** Component §8.0 là đường mặc định cho thẻ số liệu; HTML tự do vẫn dùng được cho use case khác (Project Lead, 14/10/2026). |
| Q13 | Mặt thẻ hiện gì? | **Chỉ tiêu đề và nội dung** (Project Lead, 14/10/2026): bỏ dòng prompt · agent, chân thẻ, chữ "sắp có", ghi chú khuyên việc và nút agent tự thêm; Làm mới ở góc phải; Dựng lại vào menu và giữ bố cục (§8.3–8.5). |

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

Đã làm (giai đoạn 4, §7 — `data` của `widget_render`, `sources` của thẻ Template, làm mới, cầu thẻ, web):

- Migration `0067_widget_data` (cột `workspace_widget_versions.data_sources` nullable + bảng `workspace_widget_data`, PK
  (org, người xem, ref), không FK về hội thoại) + `persistence/schema.py`; `alembic check` sạch, hạ cấp xoá cả hai.
- Harness: `WidgetRenderQuery.data` / `ConversationFilesQuery.data` (≤ 8 mục, `key` `^[a-z][a-z0-9_]{0,31}$`), function
  `widget_render` (strict, `data` nullable); `harness/runtime/widget_data.py` (đọc JSON object/array ≤ 20 000 ký tự mỗi nguồn,
  ≤ 50 000 cả thẻ; kiểm nguồn trong cây run); `ConversationFilesTool._widget` ghi `sources` + `data` + `data_as_of` vào dòng đầu
  file, lỗi → `widget_data_invalid` (thêm vào `ToolCallError.code`) và không lưu file. Kết quả tool của **chính run** lấy từ state
  graph (`graphs.py` truyền `WidgetDataContext`), của run con từ `assignments.result` (`PgRunConversationFiles.tree_tool_calls`,
  mỗi lời gọi quy về run sâu nhất đã gọi). Gate "tool đọc gọi trực tiếp, binding không `result: file`" là một luật
  `template.validate.widget_source_problem`, dùng chung cho `check_template`, lúc ghim, `McpToolGateway.source_problem` và làm mới.
- Template: `TemplateWidget.sources` (`WidgetSource{key, agent_id, tool_id, args}`), `check_template` báo `widgets/<file>:
  sources[<i>]: …`; không khai `sources` thì manifest và digest không đổi (test).
- Ghim (`POST /me/workspace/widgets`, `…/versions`) kiểm lại `sources` với Template hiện hành rồi lưu `data_sources`; sai → 422
  `widget_html_invalid`. `UserWidgetView` / `TemplateWidgetView` thêm `refreshable`.
- Làm mới: `task_services/widget_refresh.py` (`WidgetRefresher`: `agent.execute` trên agent dựng thẻ và agent nguồn, scope =
  `prepare_execution_scope` rồi `narrow_child_scope`, một run neo `running` → `succeeded`/`failed` cho mỗi agent nguồn,
  `McpToolGateway.call_tool` trên Template hiện hành, không memo, từng nguồn tuần tự, lỗi theo `code`);
  `WorkspaceServices.refresh` / `data` (404 → 422 `widget_not_refreshable` → 429 `refresh_too_soon` kèm `retry_after` và header
  `Retry-After`, snapshot `workspace_widget_data`, audit `workspace.widget_refreshed` không có số liệu); route
  `POST …/widgets/{ref}/refresh`, `GET …/widgets/{ref}/data`; dòng `route_authorization.py`; contract sinh lại.
- Web: `HtmlCard` (`caiCard.data` / `dataAsOf` / `errors` / `onData`, `cai-card:data` không dựng lại khung, gửi sau khi khung tải
  xong, cầu không có lệnh gọi tool/API), `useWidgetData.ts` (snapshot, làm mới, tự làm mới một lần thẻ Template chưa có snapshot,
  khoá nút theo `retry_after`), header widget (nút Làm mới, "Số liệu lúc HH:MM ngày DD/MM", dấu cảnh báo + tooltip theo `code`),
  `WidgetAttachment` (số đầu từ header + "Số liệu lúc …", không nút Làm mới), i18n vi/en.
- Sửa kèm: `WidgetAttachment` truyền `onAction` cho `HtmlCard`; `ConversationView` gửi câu giao việc như gõ ở ô soạn tới agent
  tác giả câu trả lời mang thẻ (`onSendMessage(text, ['agent:<id>'])`), phòng nhóm kèm `@<tên agent>`.
- Template GSM: skill `rendering-widgets` thêm mục "Số liệu làm mới được" (§7.6) + `references/live-data.md`; thẻ
  `san-sang-doi-xe-ca-chieu` đọc `fleet_get_readiness` của A02 qua `sources` + `caiCard.onData`, bỏ chữ "Số liệu mẫu"; thẻ vẽ đúng
  JSON tool trả nên bỏ ô "Nhu cầu dự báo" (tool không trả số này) và thêm ô "So với hôm trước" từ `chenh_lech`.

Khác với bản đề xuất (giai đoạn 4):

- Thêm module `harness/runtime/widget_data.py`, `task_services/widget_refresh.py` và hook `useWidgetData.ts` thay vì nhét hết vào
  `task_services/workspace.py` / `useWorkspace.ts` (`workspace.py` giữ ghim, snapshot, 429, audit). Schema `WidgetDataSource` của
  §Dependency là model `WidgetSource` ở `template/model.py` (không lộ qua API); thêm `WidgetDataError`, `RefreshTooSoonBody`.
- Gate tool của "Làm mới" dựng riêng (`McpToolGateway(Template hiện hành, permits theo run neo, audit, subject_of)`), không dùng
  `runner.tool_gateway`: factory đó gắn `PgToolMemos` (spec cấm memo) và kéo cả runner (OpenAI, worker) vào tiến trình API.
- Quyền route: `refresh` dùng `preference.write`, `data` dùng `preference.read` (owner rule S2); spec chỉ nói "như route content".
- Chống bấm dồn: kiểm `fetched_at` của snapshot (DB) **và** bộ nhớ tiến trình API (giữ cả lúc lần trước còn đang chạy hoặc mọi
  nguồn lỗi, khi không bump `fetched_at`); chạy nhiều tiến trình API thì phần bộ nhớ chỉ chặn trong từng tiến trình.
- Mọi nguồn lỗi: snapshot giữ số và mốc `fetched_at` cũ, chỉ `errors` đổi (không dán nhãn "mới" lên số cũ); chưa có snapshot thì số
  đầu ở header (thẻ cá nhân) là "số trước". Snapshot rỗng (`data: {}`) vẫn tính là đã có snapshot nên thẻ Template không tự làm
  mới lại mỗi lần mở.
- Agent nguồn bị tắt, hoặc tool đã gỡ/không còn là tool đọc ở Template hiện hành → `source_unavailable` (spec chỉ nêu trường hợp
  tool); thẻ cá nhân không ghi `agent_id` → mọi nguồn `source_unavailable`. Nguồn `source_unavailable` vẫn tạo run neo (`failed`).
- Run neo chỉ kết thúc `succeeded` khi có ít nhất một nguồn của agent đó ra số; còn lại `failed` (`failure.code` = mã lỗi nguồn).
- SKILL.md của `rendering-widgets` giữ mục §7.6 ngắn (tổng skill của A01 đã sát cap 12 000 token: còn 2 token); ví dụ và chi tiết
  nằm ở `references/live-data.md` (không tính vào cap, đọc bằng `skill_load`). Để đủ chỗ, bỏ ô thứ hai và dòng `.k-note` của "Ví dụ
  ngắn"; mục "Khi nào dựng" và `description` không đổi.
- Web: chân thẻ cá nhân ("Số liệu chụp lúc dựng thẻ", "Tự cập nhật từ tool: sắp có") ẩn khi thẻ có nguồn — đã có dòng "Số liệu
  lúc …" và nút Làm mới ở đầu thẻ.
- Số đầu `data` ở dòng đầu file không được kiểm lại lúc ghim (chỉ `sources` được kiểm): file `.widget.html` do `files_save` ghi tay
  có thể mang số đầu giả cho tới lần làm mới đầu tiên; sau đó số luôn từ tool.

Đã làm (giai đoạn 5, §8 — `widget_render widget_key`, dashboard thành thẻ Template, mặt thẻ gọn, Dựng lại giữ bố cục):

- Bộ component §8.0: `cardKit.js` (script chạy trong khung, nhập thô bằng `?raw`) + `cardKitCss.ts` (CSS), `HtmlCard` nhúng vào **mọi** thẻ (ngoài `CARD_KIT_CSS` cũ, không tính vào trần 60 000 ký tự của thẻ). Component là phần tử `k-*` thường (không `customElements`): script đọc thuộc tính một lần rồi vẽ lại phần tử mỗi lần `caiCard.onData`, nên `cai-card:data` không dựng lại khung; chỉ DOM API + `textContent`, số định dạng vi-VN, màu chỉ qua token (`--c2…--c4`, `--card` thêm vào `readTokens`) và nghĩa (`better`, `flag`, chip `good|warn|bad`), số giữ màu chữ, chỉ dòng ▲/▼ có màu. Class nội bộ có tiền tố `kc-` nên bộ class `k-*` cũ giữ nguyên. Cầu thẻ không thêm lệnh nào (test quét mã: không gọi tool/API).
- `widget_render widget_key` §8.1: `ConversationFilesQuery.widget_key` + `WidgetRenderQuery` (`html`/`title` tuỳ chọn, đúng một trong `html`/`widget_key`) + `_WidgetRenderArgs` (strict, mọi field nullable); `widget_data.TemplateCard`/`CardSource` + `resolve_widget_data(card=…)` (tập `key` của `data` đúng bằng tập `key` thẻ khai, đúng `tool_id` và agent thẻ khai, sau đó kiểm như §7.1); `ConversationFilesTool._widget_from_template` (file = HTML thẻ chép nguyên + header `{title, widget_key, sources (args của lời gọi thật), data, data_as_of}`; `title` mặc định là tiêu đề thẻ Template); mã lỗi mới `widget_not_found` (một câu cho "không có" và "không thấy theo roles") và `invalid_args` cho "cả hai"/"không cái nào"/html thiếu `title`. Thẻ Template của **version run đã pin** đến từ `runner.template_cards_for(engine, template, org, version)` (roles theo requester của run ở version đó, HTML đọc từ kho blob) qua `ConversationFilesTool.with_template_cards`; `graphs.py` chỉ mở `WidgetDataContext` khi có `widget_key`. Không route, không migration.
- Template GSM §8.2: thẻ `dashboard-doi-xe` (4 `k-stat`, `k-trend` cao 300px, `k-cols` gồm `k-breakdown` + `k-table`; đúng bố cục mockup đã duyệt), `fleet_get_dashboard` bỏ `result: file`, skill `building-dashboards` viết lại (hai lời gọi, 3–5 dòng), xoá `scripts/build_dashboard.py` + `assets/dashboard.html` + `test_building_dashboards_skill.py` + hai test sandbox của dashboard, sửa `test_fleet_db_server`/`test_fleet_db_metrics`/`test_green_sm_template`; A01 và `planning-work` sửa một dòng.
- §8.3: `WidgetFrameParts.tsx` (`CardStamp`: dấu lỗi nguồn + mốc ngắn "HH:MM DD/MM" + nút Làm mới; `CardMenu`: menu ⋯ vẽ vào `document.body`) dùng chung cho `WidgetFrame` (workspace) và `WidgetAttachment` (hội thoại); bỏ dòng phụ prompt · agent, `WidgetSource`, chân thẻ Template, ô thư viện "Dữ liệu sống – Sắp có", `SizePicker` và nút Dựng lại/Ẩn nổi khi rê chuột (vào menu); chú thích "Version n · agent".
- §8.4: `rebuildPrompt` (widgetRuns.ts) + `intelligentWs.rebuild*`; `PendingRun.message` (câu thật sự gửi agent, "Thử lại" gửi lại đúng câu đó) tách khỏi `prompt` (câu người dùng gõ, ghi cho version mới).
- §8.5: skill `rendering-widgets` viết lại quanh component; bốn mẫu bố cục ở `references/mau-chi-so-*.html` (không tính vào trần token; A01 tổng 11 806 / 12 000 token); `references/live-data.md` thêm cách dùng component.

Khác với bản đề xuất (giai đoạn 5):

- **Đầu ra `fleet_get_dashboard` đổi dạng.** Bản cũ trả spec trình bày (`kpis`/`charts`/`tables`) cho `build_dashboard.py`; thẻ cần JSON dữ liệu để `bind`, nên `dashboard_spec` thành `dashboard_data` (`data_as_of`, `snapshot_so_sanh`, `moc`, `so_sanh`, `dap_ung`, `khu_vuc[]`, `ly_do[]`, `xu_huong{ngay, toan_doi, khu_vuc[{id, values}]}`, `dinh_nghia`), bỏ `spec`, `structuredContent` và `DASHBOARD_META_MAX_CHARS`. Đo trên fixture cỡ demo (12 điểm, 3 khu vực, 8 snapshot): **2 091 ký tự** (trần 8 000 của `CAI_MCP_MAX_OUTPUT_CHARS`, 20 000 của §7.1); không nâng trần env. Ô "Đáp ứng nhu cầu" là khu vực thấp nhất (snapshot không có số chuyến nên không có số toàn đội), nhãn phụ do tool trả (`dap_ung.nhan`).
- Bộ component nằm ở hai file riêng (`cardKit.js`, `cardKitCss.ts`) thay vì trong `HtmlCard.tsx`; CSS là chuỗi TS vì Vitest thay file `.css` bằng chuỗi rỗng khi nhập `?raw`.
- Component có thêm so với bảng §8.0: `name-bind` của `k-series` (tên chuỗi theo dữ liệu, thẻ dashboard không cố định mã khu vực), đường dẫn có dấu chấm cho `label`/`value`/`key` trong từng dòng (`moc.ty_le_san_sang`), `of`/`compare`/`max` nhận đường dẫn hoặc số gõ tay, `chips="giá trị:good|warn|bad"`, `names="mã:Tên hiện"` của `k-col` (chữ hiện thay mã/true-false; bổ sung khi review, `fleet_get_readiness` cũng thêm `nhan` đọc được cho từng dòng `phan_ra_chua_san_sang` để mẫu "Xe chưa sẵn sàng" không hiện mã `SUA_CHUA`), `step`/`title` của `k-trend`, nhãn trục x thưa dần khi khung hẹp, mẫu `{path:n}` (n chữ số thập phân), ô nháy sáng khi số đổi. Chữ cố định của component theo `lang` của giao diện (vi/en).
- Dựng lại, thẻ có `widget_key`: web **không biết** `widget_key` của thẻ cá nhân đã ghim (header file không đi qua API, không có cột lưu và spec cấm migration), nên câu Dựng lại ở workspace dặn agent "nếu dòng đầu file thẻ có `widget_key` thì gọi lại `widget_render` với đúng key đó"; thẻ dưới câu trả lời (biết key từ dòng đầu file) nêu thẳng key.
- Mục "Khi nào dựng" của skill `rendering-widgets` giữ nguyên, chỉ đổi một vế ("nêu rõ thiếu gì ở `.k-note.warn`" → "ghi 'chưa có số liệu' ngay ô đó") vì mâu thuẫn với §8.5; `description` không đổi.
- Menu ⋯ của thẻ dưới câu trả lời chỉ có "Dựng lại" (khoá khi không có `onAction`): thẻ ở hội thoại không có cỡ/ẩn/version. Dựng lại ở đó gửi câu như nút `data-cai-action` (qua `onAction`).
- Mặt thẻ Template cũng bỏ chân thẻ "Thẻ của tổ chức, khai trong Template" (chuyển vào chú thích của menu ⋯); `html` của `widget_render` nay bắt buộc có `title` (`invalid_args` nếu thiếu).
- Bốn mẫu bố cục ở `references/` dùng đường dẫn của JSON thật của tool (`fleet_get_readiness`, `fleet_get_station_metrics`, `fleet_get_dashboard`) chứ không phải JSON giả của mockup, nên mẫu "Xe chưa sẵn sàng" gắn nhãn theo trường `trang_thai` (mã của tool) và mẫu "Trạm sạc" không có cột chip (trường `nghen` là logic); chỉ mẫu xu hướng được test bind tự động (nhờ hàm `dashboard_data`).

Chưa làm: giai đoạn 3; đồng bộ SSE giữa tab.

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
- Số liệu làm mới được (§7, acceptance 12–18): unit `test_widget_render_data.py` (nguồn trong cây run, tool ghi / `result: file`,
  bị cắt, không phải JSON, quá trần, header `sources`/`data`/`data_as_of`, thẻ không `data` giữ dạng cũ),
  `test_widget_render_graph.py` (graph thật + gateway thật `_sample_b`: số lấy từ kết quả tool của chính run),
  `test_template_widgets.py` (`sources` của thẻ Template: nạp, digest không đổi khi không có, lỗi đúng file),
  `test_green_sm_template.py` (thẻ `san-sang-doi-xe-ca-chieu`), `test_api_v1_routes.py`; integration
  `test_workspace_widgets.py` (ghim kiểm `sources`, làm mới qua gate thật: run neo, audit `tool_call` mang run neo, scope người
  xem ∩ agent dựng ∩ agent nguồn, `denied` từng nguồn, lỗi theo `code`, giữ số khi nguồn lỗi, 429, 422, 404, Template đổi →
  `source_unavailable`, một test chạy fixture MCP server thật), `test_conversation_files_store.py` (`tree_tool_calls` quy về run
  sâu nhất, port thật trên PostgreSQL), `test_migrations.py` (0067); web `HtmlCard.test.tsx` (`cai-card:data` không dựng lại
  khung, chạy script cầu thật với `window`/`parent` giả: không lệnh gọi tool/API), `useWidgetData.test.ts` (tự làm mới thẻ
  Template, 429, lỗi), `IntelligentWorkspaceView.test.tsx` (nút Làm mới, "Số liệu lúc", dấu lỗi, 429),
  `WidgetAttachment.test.tsx` (số đầu, không nút Làm mới, `onAction`), `ConversationView.test.tsx` (nút giao việc: hội thoại
  riêng, phòng kèm `@agent`), `gsmReadinessCard.test.ts` (script của thẻ GSM vẽ đúng JSON tool trả).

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

Đã chạy khi làm giai đoạn 4 (§7; DB test của compose, không đụng DB dev):

- `uv run --directory backend python -m api.export_contracts --check`: khớp (contract sinh lại, kèm `apps/web/src/api/schema.d.ts`).
- `npm run test:api`: 2292 passed, 3 skipped. `npm run build`: đạt. `npm test`: 82 file, 739 passed.
- `npm run test:db`: 981 passed, 1 rớt không ổn định — `test_tool_error_boundary_flow.py::test_tool_exception_and_crashed_child_do_not_crash_the_request`
  (không đụng phần đã sửa; chạy riêng file đó hai lần đều pass, lần hai cùng `test_conversation_files_store.py`, gồm hai test mới
  của `tree_tool_calls`, thêm sau khi `test:db` đã thu thập test). `test_workspace_widgets.py` 21 passed (9 test mới), migration
  0067 + `alembic check` pass. Không chạy lại toàn bộ `test:db`.
- Lần chạy `npm test` đầu có 1 test của `WidgetAttachment.test.tsx` rớt (test bắn tin `cai-card:action` trước khi effect đăng ký nghe
  của thẻ chạy xong); đã sửa test (chờ effect), lặp lại file đó và bộ web: pass.
- Không chạy: `npm run test:e2e` (cần browser, cổng 8000/5173 và backend riêng).
- Chưa kiểm: model thật gọi `widget_render data` (test dùng model scripted/graph tổng hợp, `call_tool` thay bằng server giả trả
  JSON hoặc fixture MCP text); bấm Làm mới và nút giao việc bằng chuột thật trong trình duyệt (test bắn `message` vào đúng khung);
  làm mới thẻ GSM với fleet DB thật và đồng hồ `accelerated` (số đổi giữa hai lần bấm: acceptance 13 phần thứ hai); thẻ GSM chỉ
  được kiểm bằng JSON mẫu đúng dạng tool trả.

Giai đoạn 5 (§8, acceptance 19–26):

- Unit: `test_widget_render_template_card.py` + `test_widget_render_graph.py` (`widget_key`: chép nguyên byte HTML thẻ, header, args của lời gọi thật, `widget_not_found`, `invalid_args`, `widget_data_invalid` — thiếu/thừa key, khác tool, khác agent, không nguồn; không lưu file ở mọi lỗi), `test_widget_render_data.py` (schema strict mới), `test_fleet_db_server.py` (`dashboard_data`: toàn đội = cộng điểm, lý do chia hết, xu hướng; **kích thước JSON 2 091 ký tự ≤ 8 000 và ≤ 20 000**), `test_green_sm_template.py` (thẻ `dashboard-doi-xe`: roles, nguồn, chỉ component, `bind` khớp JSON thật của tool; skill `building-dashboards`; A01 ≤ 12 000 token; bốn mẫu bố cục + luật §8.5).
- Integration: `test_workspace_widgets.py` (`template_cards_for` theo roles của requester trên DB, đọc HTML từ blob; file `widget_key` từ port file thật → ghim → HTML thẻ ghim = HTML thẻ Template → Làm mới ra số mới, bố cục không đổi), `test_fleet_db_metrics.py` (dashboard trên DB mock test).
- Web: `HtmlCard.test.tsx` (component render/bind/làm mới không dựng lại phần tử/theme chỉ token/class cũ/không HTML từ số liệu/en), `IntelligentWorkspaceView.test.tsx` (mặt thẻ gọn, menu ⋯, Dựng lại gửi file_id, Ẩn, thẻ Template), `WidgetAttachment.test.tsx` (cùng khung, cùng kit, Dựng lại), `widgetRuns.test.ts` (`rebuildPrompt`).
- Kiểm hình bằng Chromium headless (Playwright, tài liệu khung dựng bằng `buildCardDocument` với JSON dashboard tổng hợp; file tạm đã xoá): bố cục thẻ dashboard khớp mockup ở 1100px và 420px, sáng và tối; sửa nhãn trục x chồng nhau ở khung hẹp.

Đã chạy khi làm giai đoạn 5 (DB test của compose, không đụng DB dev, DB fleet dev hay đồng hồ):

- `npm run test:api`: 2298 passed, 3 skipped. `npm test`: 82 file, 766 passed (lần chạy đầu có 1 test mới của `WidgetAttachment.test.tsx` rớt vì chưa chờ file thẻ tải xong — lỗi của test, đã sửa; file đó chạy lại 3 lần đều pass, rồi chạy lại toàn bộ). `npm run build`: đạt. `api.export_contracts --check`: khớp (tool `widget_render` không đổi contract API).
- `npm run test:db`: 982 passed, 2 rớt khi chạy song song — `test_conversation_files_store.py::test_run_once_cleans_idle_stopped_tree_when_it_finishes` (container idle của test khác trong DB dùng chung) và `test_routine_followup_runner.py::test_template_flow_through_actual_runner[_sample]` (lịch sử lượt sau); hai file này chạy riêng lại: pass hết. Không đụng phần đã sửa.
- Không chạy: `npm run test:e2e`; test sandbox docker (`test_office_skills_sandbox.py` chỉ còn skill văn phòng).
- Chưa kiểm: model thật chọn `widget_key`/dựng thẻ bằng component theo skill mới; Dựng lại giữ bố cục với agent thật; ứng dụng chạy thật trong trình duyệt (kéo thả, menu ⋯, hai khung `fill`/không `fill`); dashboard với DB fleet dev thật và đồng hồ `accelerated`; mẫu bố cục `readiness`/`stations` chưa có test bind tự động.

## Kết quả review

Chưa có.
