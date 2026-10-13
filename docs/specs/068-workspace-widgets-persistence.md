# SPEC 068 — Lưu widget, bố cục và trạng thái thẻ của workspace ở server

- Trạng thái: **Draft** — chờ Project Lead duyệt, và chốt các câu hỏi Q1–Q7 (§9).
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

## Hiện trạng (code 13/10/2026, nhánh `feat/intelligent-workspace`)

| Phần | Đã có | Thiếu |
|---|---|---|
| Thẻ agent dựng | Tool `widget_render` lưu file `<slug>.widget.html` của hội thoại. Dòng đầu file là `<!--cai-widget {"title":…}-->` (`harness/runtime/types.py:821 widget_document`). Có kiểm HTML: rỗng, quá 60 000 ký tự, `<html>/<head>/<body>`, tham chiếu mạng, `fetch`, `localStorage` (`harness/runtime/conversation_files.py:96 widget_html_problem`). Metadata ở bảng `conversation_files` (`origin=agent`, `agent_id`, `source_run_id`), byte ở kho blob theo `sha256` (Spec 064). | Widget trên workspace là **bản chép HTML** trong trình duyệt, không trỏ về file. File bị xoá theo hội thoại (`dev:clear-chats`, xoá hội thoại). |
| Thẻ luna soạn | `POST /api/v1/widgets/compose` (`api/widgets.py:45`) trả `{title, html}`. | Server không lưu gì. |
| Bố cục + widget | `localStorage` khoá `cai.intelligentWorkspace.v1:<devUser>` gồm `pool[]`, `widgets[]` (có `html`, `cardState`). Xem `IntelligentWorkspaceView.tsx:50` và `WidgetAttachment.tsx:35 pinWidgetToWorkspace`. | Lưu server, version, nguồn gốc. |
| Trạng thái thẻ | Cầu `caiCard.saveState` → `cai-card:state` (chỉ nhận từ đúng iframe và nonce, tối đa 20 000 ký tự, `HtmlCard.tsx:94`). Lưu vào `cardState` của widget trong `localStorage`. | Lưu server, chống ghi đè giữa hai tab. |
| Thẻ mẫu, thẻ demo | `SAMPLE_CARDS` và `DEMO_TODO_CARD` nằm trong code web (`prototypeSamples.ts`). | Trái AGENTS.md: core chứa nội dung kịch bản GSM. Cần dời vào Template. |
| Kho blob | `persistence/blobs.py:221 blob_references()` liệt kê các bảng trỏ tới blob (`run_files`, `conversation_files`, `template_blobs`), GC và `clear-chats` chỉ xoá blob không còn dòng nào trỏ tới. | Bảng widget phải thêm vào đây, nếu không blob HTML của widget bị xoá khi dọn hội thoại. |
| Quyền cá nhân | Action `preference.read/write`, owner rule S2 (resource = principal của chính mình); `user_preferences` dùng `version` + `expected_version`. | — (dùng lại). |
| Template | Skill có file `scripts/`, `assets/` vào kho blob qua `template_blobs` (Spec 063 §3). | Mục `widgets/`. |
| `dev:clear-chats` | Đi theo foreign key từ `conversations` xuống, xoá mọi dòng con (`backend/scripts/clear_conversations.py`). | Bảng widget **không được** có FK về `conversations` hoặc `conversation_files`, nếu không widget bị xoá theo. |

## Đề xuất

### 1. Dữ liệu (migration `0065_workspace_widgets`)

Bốn bảng, cùng quy ước với schema hiện có (`org_id` trong khoá, `_same_org_fk` tới `principals`, `_created/_updated`).

**`workspace_widgets`**: thẻ cá nhân, một dòng mỗi thẻ.

| Cột | Kiểu | Ghi chú |
|---|---|---|
| `org_id`, `widget_id` | Text, PK | `widget_id` dạng `wg_<ulid>` |
| `owner_principal_id` | Text | FK `principals` cùng org |
| `current_version` | Integer | ≥ 1 |
| `archived_at` | Timestamp, null | Ẩn khỏi thư viện (xoá mềm) |
| `created_at`, `updated_at` | | |

**`workspace_widget_versions`**: bất biến (trigger chặn UPDATE/DELETE như `template_versions`).

| Cột | Kiểu | Ghi chú |
|---|---|---|
| `org_id`, `widget_id`, `version` | PK | FK `workspace_widgets` |
| `title` | Text ≤ 120 | |
| `html_sha256`, `size_bytes` | Text, BigInt | Byte HTML ở **kho blob** (Spec 064), khoá (org, sha256) |
| `source_kind` | Text | `widget_render` \| `compose` (§3, Q2) |
| `source_file_id`, `source_conversation_id`, `source_run_id`, `agent_id`, `prompt` | Text, null | **Chỉ để truy nguồn, không FK.** Hội thoại/file bị xoá thì widget vẫn còn. |
| `created_by` | Text | principal tạo version |
| `created_at` | | |

**`workspace_layouts`**: một dòng mỗi người.

| Cột | Kiểu | Ghi chú |
|---|---|---|
| `org_id`, `principal_id` | PK | |
| `items` | JSONB | `[{"ref": "platform:action" \| "user:<widget_id>" \| "template:<widget_key>", "size": "s"\|"m"\|"l"}]`, tối đa 50 mục, `ref` không trùng |
| `version` | Integer | Tăng mỗi lần lưu |
| `updated_at` | | |

Chưa có dòng nào thì dùng bố cục mặc định: các `platform:*` mặc định, cộng các widget Template có
`default_in_workspace: true` (§2).

**`workspace_widget_states`**: trạng thái thẻ theo (người, widget).

| Cột | Kiểu | Ghi chú |
|---|---|---|
| `org_id`, `principal_id`, `ref` | PK | `ref` như trên (`user:` hoặc `template:`) |
| `widget_version` | Integer / Text | Version (hoặc digest với thẻ Template) mà state thuộc về (Q1) |
| `state` | JSONB | ≤ 20 000 ký tự khi serialize (bằng `MAX_STATE_CHARS` của web) |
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
                  "default_in_workspace":false,"roles":["dieu-phoi","truong-ca"]}-->
  <style>…</style> … <script>…</script>
```

- Model: `TemplateWidget(widget_key, title, description, default_size, default_in_workspace, roles, file: SkillFile-like
  {path, sha256, size})`. `widget_key` lấy theo tên file (slug).
- Byte HTML ghi vào kho blob qua `template_blobs` như file `assets/` của skill. Nội dung Template chỉ giữ manifest, nên
  digest Template đổi khi HTML đổi.
- Loader và `check_template` chạy `widget_html_problem` trên từng thẻ. Thẻ vi phạm thì Template không seed được và báo
  đúng file.
- `roles` rỗng nghĩa là mọi member thấy. Có `roles` thì chỉ member giữ một trong các role đó thấy (Q3).
- Thẻ mẫu `SAMPLE_CARDS` và `DEMO_TODO_CARD` dời sang `templates/green_sm_fleet/widgets/`, rồi xoá khỏi
  `prototypeSamples.ts`.
- **Đưa thẻ cá nhân lên org:**
  - Trên thẻ cá nhân có nút "Đề xuất dùng chung". Nút này tạo ticket (Spec 065) đính kèm version thẻ.
  - Admin hoặc trợ lý quản trị dùng `template_update` thêm mục `widgets`. Thay đổi chỉ áp sau khi người duyệt thẻ diff
    (Spec 065 §6), kể cả ở chế độ Tự động.
  - Phần này cần mở rộng `template_update` để nhận nội dung file thẻ (Q5), nên tách thành giai đoạn 3.

### 3. Tạo thẻ cá nhân: mọi nguồn quy về file `.widget.html`

| Nguồn | Hiện nay | Theo spec này |
|---|---|---|
| Agent gọi `widget_render` | File hội thoại | `POST /me/workspace/widgets {file_id}`: server đọc file, kiểm quyền và HTML, ghi version 1 |
| Nút Ghim dưới câu trả lời | Chép HTML vào `localStorage` | Gọi cùng route trên |
| "Dựng lại" | Ghi đè HTML trong `localStorage` | `POST /me/workspace/widgets/{id}/versions {file_id}` → version mới; version cũ giữ nguyên |
| luna soạn (`/widgets/compose`) | Trả HTML, không lưu | Route compose ghi kết quả thành file `.widget.html` của hội thoại nguồn rồi trả `file_id` (Q2). Sau đó đi đúng đường trên. |
| Thẻ Template | Code web | Không tạo dòng; bố cục trỏ `template:<widget_key>` |

Server **không nhận HTML từ client**. HTML chỉ vào bảng widget qua file hội thoại đã có kiểm quyền, nguồn gốc và kiểm
`widget_html_problem`. Đây là điều kiện để thẻ không chứa nội dung tuỳ ý do client gửi.

### 4. API (`/api/v1`, router mới `api/workspace.py`, tag `workspace`)

| Method + path | Mô tả | Quyền |
|---|---|---|
| `GET /me/workspace` | `{layout: {items, version}, widgets: [{ref, title, version, html_sha256, size_bytes, source…}], template_widgets: [{ref, title, description, default_size}], states: {ref: {state, version}}}`. **Không** kèm HTML. | `preference.read` trên chính mình (S2) |
| `PUT /me/workspace/layout` | `{items, expected_version}`. Sai version → 409 `version_conflict` kèm bố cục hiện hành. `ref` không tồn tại hoặc không thuộc mình → 422. | `preference.write` (S2) |
| `POST /me/workspace/widgets` | `{file_id, add_to_layout?: true, size?: "m"}` → widget version 1. Có `add_to_layout` thì chèn đầu bố cục trong cùng transaction. | S2 + quyền đọc file như `GET /files/{id}/content` (`conversation.read` trên hội thoại của file). File không phải `.widget.html` → 422 `not_a_widget_file`. HTML vi phạm → 422 `widget_html_invalid`. |
| `POST /me/workspace/widgets/{widget_id}/versions` | `{file_id}` → version mới | Như trên. Widget của người khác → 404 (che sự tồn tại). |
| `GET /me/workspace/widgets/{ref}/content` | HTML của version hiện hành (`text/html; charset=utf-8`, `ETag` = sha256, `Cache-Control: private`, `Content-Security-Policy: default-src 'none'; sandbox`). Web lấy nội dung rồi đưa vào `HtmlCard`. | `user:`: chủ sở hữu. `template:`: member thấy được theo `roles`. |
| `PATCH /me/workspace/widgets/{widget_id}` | `{title?, archived?: bool}` | S2, 404 nếu không phải của mình |
| `PUT /me/workspace/states/{ref}` | `{state, widget_version, expected_version}` → 409 `version_conflict` kèm state hiện hành. Quá 20 000 ký tự → 413 `state_too_large`. | S2. `ref` phải là widget mình thấy được. |

- Mọi route gọi `PlatformServices.authorize` (audit tự ghi). Tên sự kiện audit: `workspace.widget_created`,
  `workspace.widget_versioned`, `workspace.widget_archived`. Không ghi nội dung HTML hay state vào audit.
- Mỗi route có dòng trong `backend/tests/route_authorization.py`:
  - Route chỉ đọc hoặc ghi dữ liệu của chính viewer: 200 kèm lý do owner rule S2 (như `/me/preferences`).
  - Route có `widget_id` hoặc `file_id` của người khác: 404 (`HIDDEN`).
- Giới hạn: tối đa 100 widget chưa lưu trữ mỗi người, 50 version mỗi widget (vượt thì 422 `too_many_versions`; Q6). HTML
  60 000 ký tự (đã có). State 20 000 ký tự.
- Sinh lại `contracts/openapi.json` và `apps/web/src/api/schema.d.ts`.

**Hai tab cùng mở:**
- Mỗi lần ghi gửi `expected_version`. Gặp 409 thì web lấy bản server trả về, áp lại thay đổi của mình rồi lưu lần nữa
  (với bố cục: gộp theo `ref`; với state: lấy bản mới nhất của server).
- Web gom các lần lưu state (debounce khoảng 800 ms) để tick liên tục không gọi API mỗi lần.

### 5. Web

- Thay `localStorage` bằng `useApiResource` cho `GET /me/workspace`. Kéo, thả, đổi cỡ, ẩn thì lưu qua
  `PUT /me/workspace/layout`: UI đổi ngay, API lỗi thì quay lại bản cũ và báo.
- `HtmlCard` lấy HTML qua route content (cache theo `html_sha256`). `initialState` lấy từ `states[ref]`;
  `onStateChange` gọi `PUT /me/workspace/states/{ref}` (debounce).
- `WidgetAttachment` (nút Ghim) gọi `POST /me/workspace/widgets {file_id, add_to_layout: true}`.
- Thư viện có thêm mục "Thẻ của tổ chức" (`template_widgets`).
- Lần đầu mở mà server chưa có bố cục:
  - Web nhập từ `localStorage` các mục `user:<cf_…>` (thẻ ghim từ file) bằng `POST /me/workspace/widgets {file_id}`, và giữ
    thứ tự, cỡ của các mục `platform:*`.
  - Thẻ chỉ có HTML trong trình duyệt (thẻ mẫu, thẻ demo, thẻ compose cũ) **không** được nhập, vì server không nhận HTML
    từ client (Q4).
  - Nhập xong thì xoá khoá `localStorage`.
- Bỏ `DEMO_HARDCODED_CREATE`. Prompt todo của bản demo thành "thêm thẻ Template `viec-can-lam-truoc-giao-ca`", hoặc gọi
  agent thật (Q7).
- Chữ mới trên UI có đủ i18n vi/en.

### 6. Giai đoạn

| Giai đoạn | Nội dung | Phụ thuộc |
|---|---|---|
| 1 | Bảng + migration, `blob_references`, route §4 (trừ thẻ Template), web §5 cho thẻ cá nhân, bố cục, state; route compose ghi file (nếu Q2 = có) | Spec này được duyệt |
| 2 | Mục `widgets/` của Template (model, loader, `check_template`, store + `template_blobs`, export), `template_widgets` trong API, dời thẻ mẫu khỏi code web | Giai đoạn 1 |
| 3 | "Đề xuất dùng chung": ticket + `template_update` nhận mục `widgets` | Q5, cập nhật Spec 065 |

## Phạm vi file/module

- Backend:
  - `persistence/schema.py`, `migrations/versions/0065_workspace_widgets.py`
  - `persistence/workspace.py` (mới, repository), `persistence/blobs.py` (`blob_references`)
  - `task_services/workspace.py` (mới), `task_services/widgets.py` (compose ghi file, Q2)
  - `api/workspace.py` (mới), `api/main.py`, `api/mappers.py`
  - `harness/runtime/conversation_files.py` (tách `widget_html_problem` và `parse_widget_document` ra module dùng chung nếu
    cần; không đổi hành vi)
  - Giai đoạn 2: `template/model.py`, `template/loader.py`, `template/store.py`, `template/validate.py`
  - Tests: `tests/unit/test_workspace_*.py`, `tests/integration/test_workspace_*.py`, `tests/route_authorization.py`
- Contracts: `contracts/openapi.json`, `apps/web/src/api/schema.d.ts`, `apps/web/src/api/client.ts`
- Web: `apps/web/src/components/workspace/intelligent/*`, `apps/web/src/i18n/locales/{vi,en}.ts`
- Template (giai đoạn 2): `templates/green_sm_fleet/widgets/*.widget.html`

Không sửa `scripts/clear_conversations.py`: script tự đi theo FK, và bảng widget không có FK về hội thoại. Integration test
(§Acceptance) xác nhận điều này.

## Dependency và contract

- Thêm route mới và schema `WorkspaceView`, `WorkspaceLayoutCommand`, `CreateWidgetCommand`, `WidgetVersionCommand`,
  `WidgetStateCommand`, `PatchWidgetCommand`. Không đổi route cũ, trừ `POST /widgets/compose` nếu Q2 = có (thêm `file_id`
  vào response; giữ `title`, `html` để tương thích).
- Không thêm action mới: dùng `preference.read/write` (S2) và `conversation.read` (đọc file nguồn).
- Template (giai đoạn 2): thêm mục tuỳ chọn `widgets`. Template không có thư mục `widgets/` thì nội dung và digest không đổi
  (giống `rooms.yaml`, `OMIT_WHEN_EMPTY`).
- Migration chỉ thêm bảng, không chuyển dữ liệu. Downgrade xoá bảng; blob HTML để GC dọn.

## Acceptance criteria

1. Ghim một thẻ `widget_render` rồi mở workspace ở **trình duyệt khác** (cùng người): thẻ, vị trí và cỡ giống hệt.
2. Tick hai việc và thêm một việc trong thẻ todo, rồi tải lại trang ở trình duyệt khác: thẻ hiện đúng trạng thái đó.
3. Chạy `npm run dev:clear-chats -- --org org-green-sm --yes` (xoá hội thoại và file nguồn của thẻ), rồi khởi động lại
   `npm run dev:all`: thẻ vẫn hiện và vẫn có HTML (blob không bị GC xoá).
4. "Dựng lại" tạo version 2. Bảng version có đủ 1 và 2, version 1 không sửa được (UPDATE/DELETE bị trigger từ chối). Web
   hiện version 2. State của version 1 xử lý theo Q1.
5. Hai tab cùng sửa bố cục: tab lưu sau nhận 409, tự gộp, lần lưu thứ hai thành công, không mất widget nào của tab kia.
6. Member khác:
   - Gọi route content, versions, PATCH hay state với `widget_id` của người khác → 404.
   - Gọi `POST /me/workspace/widgets` với `file_id` thuộc hội thoại họ không đọc được → 404 (giống `GET /files/{id}`).
   - `GET /me/workspace` không bao giờ trả widget của người khác.
7. `POST /me/workspace/widgets` với file không phải `.widget.html`, hoặc HTML có `fetch(`, `<link href=http…>`,
   `localStorage` → 422 kèm câu lỗi của `widget_html_problem`. State > 20 000 ký tự → 413. Route nào cũng không nhận
   trường `html` từ client (schema `extra=forbid`).
8. Route content trả `Content-Security-Policy: default-src 'none'; sandbox` và `X-Content-Type-Options: nosniff`. Mở thẳng
   URL đó trong trình duyệt không chạy script cùng origin với web.
9. Giai đoạn 2:
   - Template có `widgets/x.widget.html` hợp lệ: seed được, `GET /me/workspace` trả `template:x` cho member đúng role,
     không trả cho member khác role.
   - HTML vi phạm: `npm run template:seed` báo lỗi đúng file.
   - Template không có `widgets/`: digest không đổi.
   - `prototypeSamples.ts` không còn thẻ mẫu và thẻ demo.
10. Route coverage test pass với các dòng mới trong `route_authorization.py`.

## Verification

Dự kiến (chưa chạy):

- `npm run test:api`: unit cho repository, service (version bất biến, giới hạn, 409, S2, kiểm HTML), route coverage table.
- `npm run db:up && npm run db:migrate && npm run test:db`: integration cho acceptance 1–7 qua API thật, trong đó có ca
  `clear-chats` (acceptance 3) gọi đúng hàm của `scripts/clear_conversations.py` rồi đọc lại route content.
- `npm test`: web (workspace dùng API thay `localStorage`, nhập một lần từ `localStorage`, debounce state, gộp khi 409).
- `npm run build`; sinh lại contracts và kiểm `git diff` của `openapi.json`/`schema.d.ts` khớp route.
- Kiểm tay: hai trình duyệt khác nhau với cùng người mẫu; `dev:clear-chats` rồi `dev:all`.

## Câu hỏi cần chốt

| # | Câu hỏi | Đề xuất |
|---|---|---|
| Q1 | Dựng lại ra version mới thì state của version cũ thế nào? | State gắn với version (`widget_version`). Version mới bắt đầu với state rỗng, vì cấu trúc thẻ có thể đã khác. Thẻ Template gắn theo digest HTML. |
| Q2 | Thẻ luna soạn (`/widgets/compose`) có lưu được không? | Có: route compose ghi kết quả thành file `.widget.html` của hội thoại nguồn (`origin=agent`, `agent_id` = model soạn), để mọi nguồn đi chung một đường. Hoặc bỏ hẳn đường compose khi `widget_render` đã ổn. |
| Q3 | Thẻ Template giới hạn theo role? | Có trường `roles` tuỳ chọn, rỗng = mọi member. Thẻ chỉ chứa HTML tĩnh nên không cấp thêm quyền dữ liệu nào. |
| Q4 | Nhập dữ liệu `localStorage` cũ? | Chỉ nhập thẻ có `file_id` và bố cục `platform:*`. Thẻ chỉ có HTML trong trình duyệt thì bỏ (bản dựng thử). |
| Q5 | Đưa thẻ cá nhân lên org bằng đường nào? | Ticket + `template_update` có mục `widgets` (giai đoạn 3, sửa Spec 065). Không làm route ghi Template riêng. |
| Q6 | Giới hạn số widget và version? | 100 widget chưa lưu trữ mỗi người, 50 version mỗi widget, 50 mục bố cục. Có thể chuyển sang biến môi trường theo ADR 007. |
| Q7 | Bản demo "prompt → thẻ todo" sau khi có server? | Giai đoạn 2: prompt todo thêm thẻ Template `viec-can-lam-truoc-giao-ca`. Prompt khác gọi agent thật (`widget_render`) hoặc giữ thông báo "chưa hỗ trợ" đến khi luồng thật ổn định. |

## Kết quả review

Chưa có.
