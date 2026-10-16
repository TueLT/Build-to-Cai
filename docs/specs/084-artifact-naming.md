# SPEC 084 — Đổi tên: thẻ HTML là artifact, widget là ô trên workspace

- Trạng thái: **Q1–Q6 đã chốt với owner; đã triển khai** trên nhánh `claude/project-thread-u7dbjp` (chồng lên PR #197).
  Q7 chờ Project Lead (mục [Câu hỏi còn mở](#câu-hỏi-còn-mở)).
- Issue/PR: bổ sung liên kết
- Owner và nhóm phối hợp: BE + FE + AI/Template
- Người/ngày phê duyệt: owner (Hoang Phong), 16/10/2026 cho Q1–Q6
- Phụ thuộc: PR #197 (Spec 068 §7–§8, nhánh `feat/spec068-widget-cards`) merge trước. PR đó thêm nhiều tên "widget" và
  migration `0067_widget_data`.
- Liên quan: [Spec 068](068-workspace-widgets-persistence.md) (workspace, thẻ HTML), Spec 052 B3 (file của nhánh con),
  [Spec 063](063-tools-skills-naming-and-capabilities.md) (tiền lệ đổi tên built-in). Spec kiến trúc Template (bản nháp,
  chưa đánh số) làm sau và dùng tên mới.

## Bối cảnh

- **"Widget" đang chỉ hai thứ khác nhau.**
  - Ô platform viết bằng React trên màn workspace: `platform:action|overview|agents|recent`.
  - Thẻ HTML chạy trong iframe sandbox (`HtmlCard`). Thẻ có ba nguồn: agent dựng trong chat bằng tool `widget_render`
    (file hội thoại `.widget.html`), người dùng lưu lại (`workspace_widgets`), Template dựng sẵn (`widgets/`).
  - Thẻ HTML hiện dưới câu trả lời trong chat trước khi được ghim. Ở chỗ đó, gọi nó là "widget" là sai.
- **UI tiếng Việt trộn "widget" và "thẻ".** Từ "thẻ" còn dùng cho thẻ duyệt và thẻ diff.
- **"Artifact" đã có nghĩa khác trong code, và model thấy nghĩa đó.** Spec 052 B3 gọi file mà nhánh con sinh ra là artifact
  (`ArtifactRef`, `ChildResult.artifacts`, `run_artifacts`, chữ trong prompt và agent GSM). Đổi thẻ HTML thành "artifact" mà
  không đổi phần này thì model gặp hai nghĩa cho cùng một từ.

## Mục tiêu

1. **Mỗi khái niệm một tên**, giống nhau trong code, API, DB, UI, chữ model đọc và tài liệu:
   - **Artifact:** một thẻ HTML tự chứa, có version, chạy trong iframe sandbox; do agent dựng trong chat, người dùng lưu,
     hoặc Template dựng sẵn.
   - **Widget:** một ô trên lưới workspace (mục bố cục `{ref, x, y, w, h}`): ô platform (React) hoặc artifact được đặt lên.
2. **Với model, "artifact" chỉ có một nghĩa.** File của nhánh con đổi thành `files`.
3. **Dữ liệu người dùng không mất:** file hội thoại, artifact đã lưu, state, bố cục.
4. **Hành vi giữ nguyên:** quyền, giới hạn, bố cục, làm mới số liệu (Spec 068 §7).

## Ngoài phạm vi

- Thay đổi hành vi, tính năng mới; chia sẻ artifact cho cả org (Spec 068 giai đoạn 3).
- Chuyển artifact dựng sẵn vào thư viện (spec kiến trúc Template).
- **Hợp đồng runtime trong HTML:** `window.caiCard`, message `cai-card:*`, class `k-*`, tên `HtmlCard`. HTML đã lưu gọi đúng
  các tên này.
- **Ref bố cục** `platform:` / `user:` / `template:` và tiền tố id `wg_`: nằm trong `workspace_layouts` đã lưu, là chuỗi mờ.
- Viết lại lịch sử và byte file: audit, decisions, dòng hoạt động, tin nhắn, evidence, byte file trong kho blob, state
  checkpoint LangGraph (xem §5, migration 0069).
- "Contract artifacts" của `backend/api/export_contracts.py` (model không thấy, không liên quan).
- Tài liệu lịch sử; `docs/domain-model.md` (tài liệu nền, cần Project Lead duyệt — Q7).

## Quyết định

- **Q1 (owner, 16/10):** UI tiếng Việt dùng "artifact" làm từ mượn, như "widget".
- **Q2 (owner, 16/10):** ô platform vẫn là widget; widget là mọi ô trên workspace.
- **Q5 (owner, 16/10):** đổi tên trước, sau đó mới làm spec kiến trúc Template; triển khai ngay.
- **Q3 (owner, 16/10):** file của nhánh con tên `files`.
- **Q4 (owner, 16/10):** route artifact ở `/api/v1/me/artifacts`.
- **Q6 (owner, 16/10):** dữ liệu cũ chuyển hết sang tên mới (migration 0069), không giữ hai tên song song.
- PR chồng lên PR #197 (owner, 16/10).
- Thư viện bên phải vẫn tên "Thư viện widget": nó chứa cả ô platform lẫn artifact, và là nơi chọn ô đặt lên workspace.

## Thiết kế

### 1. Từ vựng

```mermaid
flowchart LR
  A["Agent dựng trong chat"] --> R["Artifact: thẻ HTML có version"]
  T["Template dựng sẵn"] --> R
  R -->|"đặt lên workspace"| W["Widget: một ô trên lưới workspace"]
  P["Ô platform viết bằng React"] --> W
```

- Chữ người dùng và model đọc: thẻ HTML là "artifact"; "widget" chỉ dùng cho ô trên workspace. "Thẻ" vẫn dùng cho thẻ
  duyệt, thẻ diff…

### 2. Spec 052: file của nhánh con (commit riêng, làm trước)

| Cũ | Mới |
|---|---|
| `ArtifactRef` | `ChildFileRef` |
| `ChildResult.artifacts` | `ChildResult.files` |
| `run_artifacts`, `_ARTIFACT_ORIGINS` | `run_tree_files`, `_CHILD_FILE_ORIGINS` |
| "child_results có artifacts = …" | "child_results có files = …" |

- Sửa chữ model đọc (`openai_model.py`, `native_protocol.py`, `REUSE_HINT` của `persistence/sandbox.py`, agent GSM).
- `ChildResult` đã lưu (`assignments.result`) đổi key `artifacts` → `files` ở migration 0069; ghi chỉ dùng `files`. Field
  `files` vẫn nhận alias `artifacts` khi đọc (`AliasChoices`) cho state checkpoint LangGraph của run đang dở lúc nâng cấp
  (migration không viết lại checkpoint).

### 3. Tool và file hội thoại

| Cũ | Mới |
|---|---|
| tool `widget_render`, `WIDGET_RENDER_TOOL_ID`, `WidgetRenderQuery` | `artifact_render`, `ARTIFACT_RENDER_TOOL_ID`, `ArtifactRenderQuery` |
| tham số `widget_key`, op file hội thoại `"widget"` | `artifact_key`, `"artifact"` |
| đuôi `.widget.html`, dòng đầu `<!--cai-widget ` | `.artifact.html`, `<!--cai-artifact ` |
| `widget_document`, `parse_widget_header`, `widget_html_problem`, `WIDGET_*` | tên tương ứng với `artifact` |
| `harness/runtime/widget_data.py`, `task_services/widget_refresh.py` | `artifact_data.py`, `artifact_refresh.py` |

- Mô tả tool: "Dựng một artifact (thẻ HTML nhỏ) hiện dưới câu trả lời; người dùng ghim được lên workspace thành widget".
  Kết quả tool, lỗi trả model và nhãn tiến độ đổi theo.
- **File hội thoại cũ:** migration 0069 đổi tên `.widget.html` → `.artifact.html`; chỉ đuôi mới là artifact. Byte file giữ
  nguyên (kho blob theo sha256, citation kiểm sha256), nên file dựng trước khi đổi tên vẫn mang dòng đầu
  `<!--cai-widget {…, "widget_key": …}`: `parse_artifact_header` (BE) và `parseArtifactDocument` (FE) đọc nó như dòng đầu
  mới (`widget_key` → `artifact_key`). File mới chỉ ghi dòng đầu mới.
- **Không có alias tool.** `widget_render` vào `RENAMED_BUILTIN_TOOLS` như các tên của Spec 063: Template hay cấu hình còn
  tên cũ bị từ chối kèm câu "tool `widget_render` đổi tên thành `artifact_render` (Spec 084)". Lý do: `ToolBinding` từ chối
  built-in không biết. Template version và cấu hình run đã pin lưu trước khi đổi tên được migration 0069 chuyển sang tên
  mới (không cần seed lại hay tạo request mới); chỉ thư mục Template trên đĩa còn tên cũ mới bị từ chối.
- **Policy:** resource của grant `source.read` đổi theo tên mới; `DERIVATION_VERSION` 18 → 19.

### 4. Template

| Cũ | Mới |
|---|---|
| thư mục `widgets/`, file `*.widget.html` | `artifacts/`, `*.artifact.html` |
| `WIDGETS_DIR`, `WidgetFile`, `WidgetSource`, `TemplateWidget` | `ARTIFACTS_DIR`, `ArtifactFile`, `ArtifactSource`, `TemplateArtifact` |
| `Template.widgets`, `widget_key`, `widget_blob_digests` | `Template.artifacts`, `artifact_key`, `artifact_blob_digests` |
| skill `rendering-widgets` | `rendering-artifacts` (`skill_id`, `name`, `required_tools`, tiêu đề, từ khóa) |

- `WidgetSize` giữ tên: đó là cỡ khởi đầu của ô trên lưới.
- Thư mục Template còn `widgets/` thì bị từ chối kèm câu "đổi tên thành artifacts/ và đuôi file .widget.html thành
  .artifact.html (Spec 084)". Không tăng `format_version`.
- Template không có artifact giữ nguyên digest (key `artifacts` rỗng bị bỏ khi serialize).
- GSM: 4 file trong `artifacts/`, skill `rendering-artifacts`, agent `gsm-quan-ly-doi-xe`, `tools.yaml`, skill
  `building-dashboards`.

### 5. DB

#### Migration `0068_artifact_naming`: đổi tên schema

Chỉ `ALTER … RENAME`, không chuyển dữ liệu.

| Cũ | Mới |
|---|---|
| `workspace_widgets`, `workspace_widget_versions` | `artifacts`, `artifact_versions` |
| `workspace_widget_states`, `workspace_widget_data` | `artifact_states`, `artifact_data` |
| cột `widget_id`, `widget_version` | `artifact_id`, `artifact_version` |
| constraint/index `pk_/ck_/fk_/ix_workspace_widget*` | theo naming convention của bảng mới |
| trigger `workspace_widget_versions_immutable`, function `prevent_workspace_widget_version_mutation()` | `artifact_versions_immutable`, `prevent_artifact_version_mutation()` |

- `source_kind`: CHECK nhận cả `artifact_render` và `widget_render`; 0069 chuyển dòng cũ rồi chỉ nhận tên mới.
- `workspace_layouts` và ref không đổi.
- Downgrade đổi tên ngược; dòng `artifact_render` về `widget_render` (tắt trigger trong lúc đổi) để CHECK cũ còn đúng.

#### Migration `0069_artifact_data`: chuyển dữ liệu đã lưu (Q6)

```mermaid
flowchart LR
  subgraph M["Chuyển sang tên mới"]
    TV["template_versions: nội dung + digest"] --> RS["run_config_snapshots + runs: snapshot, digest Template, config_version"]
    AV["artifact_versions.source_kind"]
    CF["conversation_files.name"]
    AS["assignments.result"]
  end
  subgraph K["Giữ nguyên văn"]
    B["Byte file trong kho blob"]
    H["Lịch sử: audit, decisions, run_steps, tin nhắn, evidence"]
    C["Checkpoint LangGraph của run đang dở"]
  end
  B -->|"dòng đầu cũ"| P["parse_artifact_header / parseArtifactDocument đọc cả hai"]
  C -->|"key artifacts"| A["ChildResult nhận alias artifacts"]
```

| Dữ liệu | Đổi |
|---|---|
| `template_versions` (mọi version) | key `widgets` → `artifacts`; trong mọi key và chuỗi: `widget_render`, `widget_key`, mã lỗi `widget_data_invalid` / `widget_not_found`, skill `rendering-widgets`, đuôi `.widget.html`, dòng đầu `<!--cai-widget`, đường dẫn `widgets/<key>.artifact.html` → tên mới; `digest` tính lại như `template_digest` |
| `run_config_snapshots`, `runs` | snapshot đổi như trên, `template.digest` theo digest mới; `config_version` tính lại ở cả hai bảng (run đang chờ chạy tiếp được) |
| `artifact_versions.source_kind` | `widget_render` → `artifact_render`; CHECK chỉ còn `artifact_render` |
| `conversation_files.name` | `*.widget.html` → `*.artifact.html` |
| `assignments.result` (`ChildResult`) | key `artifacts` → `files`; `tool_results[].tool_id` và mã lỗi |

- Chỉ dòng mang tên cũ bị sửa; dòng khác giữ nguyên, kể cả digest. Chữ thường ("thẻ widget") trong instructions/skill
  không đổi. Trigger bất biến của ba bảng version tắt trong lúc đổi (đổi tên, không đổi nghĩa) rồi bật lại.
- Giữ nguyên văn:
  - Byte file: nội dung theo sha256, citation kiểm sha256; đổi byte là đổi phiên bản nguồn.
  - Lịch sử ghi đúng điều đã xảy ra: audit, decisions, `run_steps`, tin nhắn và output run, evidence, lần chạy sandbox,
    `run_files`.
  - Nội dung người hay agent tự viết: memory, routine, ticket, tóm tắt hội thoại.
  - State checkpoint LangGraph (PostgresSaver tự quản lý, nhị phân); chỉ run đang dở lúc nâng cấp còn đọc nó.
- Downgrade đổi ngược đúng các chỗ trên; CHECK `source_kind` về như 0068. File dựng sau khi nâng mang dòng đầu mới mà code
  cũ không đọc được tiêu đề.

### 6. API (`/api/v1`)

Artifact sống cả trong chat, nên không còn nằm dưới workspace.

| Cũ | Mới |
|---|---|
| `POST /me/workspace/widgets` | `POST /me/artifacts` |
| `POST /me/workspace/widgets/{widget_id}/versions` | `POST /me/artifacts/{artifact_id}/versions` |
| `PATCH /me/workspace/widgets/{widget_id}` | `PATCH /me/artifacts/{artifact_id}` |
| `GET /me/workspace/widgets/{ref}/content` | `GET /me/artifacts/{ref}/content` |
| `GET /me/workspace/widgets/{ref}/data` | `GET /me/artifacts/{ref}/data` |
| `POST /me/workspace/widgets/{ref}/refresh` | `POST /me/artifacts/{ref}/refresh` |
| `PUT /me/workspace/states/{ref}` | `PUT /me/artifacts/{ref}/state` |
| `GET /me/workspace`, `PUT /me/workspace/layout` | không đổi |

- Schema: `UserWidgetView` → `ArtifactView`, `TemplateWidgetView` → `TemplateArtifactView`, command/view/state/data đổi
  tương tự. `WorkspaceView.widgets` / `template_widgets` → `artifacts` / `template_artifacts`; kết quả tạo/sửa trả
  `artifact` thay `widget`; field `widget_*` → `artifact_*`.
- `WidgetRef` vẫn là ref của ô bố cục (có `platform:`). `ArtifactRef` mới chỉ nhận `user:` / `template:`: ref
  `platform:…` gửi tới route artifact nhận 422 thay vì 404 như trước (ô platform không có HTML hay state; tồn tại của nó
  không cần che).
- Mã lỗi: `not_a_widget_file`, `widget_html_invalid`, `too_many_widgets`, `widget_content_missing`,
  `widget_version_conflict`, `widget_data_invalid`, `widget_not_found`, `widget_not_refreshable` → `artifact_*`
  (`not_an_artifact_file`).
- Audit: event `workspace.widget_*` → `artifact.*`, `resource_type="artifact"`; operation `workspace.widget_*` →
  `artifact.*`; action vẫn `preference.read` / `preference.write`. Dòng audit cũ giữ tên cũ.
- Đường dẫn cũ không giữ alias (FE là client duy nhất, đổi cùng PR); gọi đường cũ nhận 404.

### 7. FE

- Đổi tên khi chỉ thẻ HTML: `ArtifactAttachment` (`data-testid="artifact-attachment"`), `artifactRuns.ts`,
  `useArtifactHtml`, `useArtifactData`, `ArtifactWidget` (artifact đã đặt lên workspace), hàm client `createArtifact`,
  `addArtifactVersion`, `patchArtifact`, `saveArtifactState`, `fetchArtifactContent`, `getArtifactData`, `refreshArtifact`.
- Giữ "widget" khi chỉ ô: `PlatformWidgets`, `AgentsWidget`, `widgetSpec.ts`, `WidgetFrame`, `WidgetFrameParts`,
  `WidgetLibraryPanel`, `DRAG_TYPE`, `workspaceLayout.ts`.
- Chữ FE gửi model khi tạo/dựng lại: "dựng một artifact bằng artifact_render theo skill rendering-artifacts", "Dựng lại
  artifact …".
- i18n `intelligentWs.*` (vi/en): chữ nói về thẻ HTML dùng "artifact" (vd "Tạo artifact bằng prompt", "Xóa artifact",
  "Artifact của tổ chức", "Chưa dựng được artifact.", lỗi `too_many_artifacts`); chữ nói về ô giữ "widget" ("Thư viện
  widget", "Cỡ widget", "Widget đang hiện", "Ghim vào workspace"). Nút menu ⋯ dùng chung cho ô và artifact: "Thao tác".

### 8. Tài liệu

- Spec 068: một dòng ở đầu file trỏ về spec này; nội dung giữ tên cũ.
- `docs/test-plans/intelligent-workspace.md`: đổi tên trong các bước.

## Phạm vi file/module

- Backend: `backend/harness/runtime/`, `backend/harness/coordination/`, `backend/persistence/`,
  `backend/migrations/versions/0068_artifact_naming.py`, `0069_artifact_data.py`, `backend/agents/tool_catalog.py`,
  `backend/template/`,
  `backend/task_services/`, `backend/api/workspace.py`, `backend/api/schemas/workspace.py`, `backend/api/main.py`,
  `tools/mcp_fleet_db/server.py`, `backend/tests/`.
- Contract: `contracts/openapi.json`, `apps/web/src/api/schema.d.ts`.
- Template: `templates/green_sm_fleet/`.
- FE: `apps/web/src/components/workspace/intelligent/`, `FileAttachments.tsx`, `ConversationView.tsx`,
  `apps/web/src/api/client.ts`, `apps/web/src/i18n/locales/`.
- Tài liệu: mục 8.

## Dependency và contract

- PR #197 merge trước.
- API đổi không tương thích (đường dẫn, field, mã lỗi); FE đổi cùng PR.
- Tool schema model đọc đổi: `artifact_render`, `artifact_key`, skill `rendering-artifacts`.
- DB: migration đổi tên (0068) và chuyển dữ liệu (0069), đều có downgrade. Thư mục Template: `artifacts/`. Policy:
  `DERIVATION_VERSION` 19.

## Acceptance criteria

1. `rg -i widget backend apps/web/src templates` (trừ `.venv`) chỉ còn trúng: ô platform, bố cục, lưới và thư viện widget;
   `WidgetRef`, `WidgetSize`, `DRAG_TYPE`; câu báo đổi tên (`RENAMED_BUILTIN_TOOLS`, thư mục cũ `widgets/` trong lỗi
   loader); dòng đầu cũ trong byte file; migration cũ, 0068, 0069; test của các điểm đó.
2. Tool catalog, prompt, skill và agent GSM không còn dùng "artifact" cho file của nhánh con; `ChildResult` dump ra `files`.
3. Dữ liệu cũ chuyển sang tên mới (0069): Template version có nội dung và digest đúng như app tính; cấu hình run đã pin
   đọc được (`load_snapshot`); file hội thoại cũ tên `.artifact.html`, byte giữ dòng đầu cũ vẫn hiện và ghim được;
   version artifact cũ mang `artifact_render`; `ChildResult` đã lưu dùng `files`. Artifact, state, bố cục giữ nguyên.
4. Migration 0068 và 0069 upgrade → downgrade → upgrade giữ số dòng và nội dung; tên constraint/index/trigger/function
   đúng; trigger bất biến vẫn bật (`test_migrations`).
5. GSM sau khi seed: 4 artifact trong `artifacts/`, skill `rendering-artifacts`; Template có `widgets/` hay `widget_render`
   bị từ chối kèm câu chỉ cách đổi.
6. Route-coverage test xanh với đường dẫn mới; đường dẫn cũ trả 404.
7. UI vi/en: "artifact" chỉ thẻ HTML, "widget" chỉ ô trên workspace.

## Verification

Chạy trên nhánh `claude/project-thread-u7dbjp` (cloud container, PostgreSQL 16 + pgvector cục bộ, Node 24.14.1):

- `npm run test:api` (unit): 2355 pass, 3 skip (gồm test mới: thư mục `widgets/` cũ, đường cũ 404, ref `platform:` 422,
  `ChildResult` key cũ, byte file có dòng đầu cũ đọc ra `artifact_key`).
- `npm run test:db`: 972 pass, 12 skip, 5 fail khi chạy song song; chạy riêng thì 4 pass (`test_template_platform`,
  `test_debate_flow`, `test_agent_threads`, `test_child_parent_dialogue_flow`). `test_queue.py::test_parallel_claims_never_exceed_cap`
  fail cả khi chạy riêng, và fail y hệt trên commit trước thay đổi này với DB mới, nên không do Spec 084. Gồm test mới:
  migration 0068, `test_0069_moves_stored_data_to_artifact_names_and_back` (nâng rồi hạ 0069 trên Template có artifact,
  run đã pin, kết quả nhánh con, file hội thoại), file đã chuyển giữ byte cũ vẫn ghim được.
- Thử 0069 trên Template GSM trước khi đổi tên: nội dung sau khi nâng validate với code mới, có đủ 4 artifact.
- `npm run build`: xanh. `npm test`: 837/837 pass.
- Chưa chạy: `npm run test:e2e` (cần thread local), thử tay dựng/ghim/làm mới artifact với model thật, 0069 trên DB local
  của owner.

## Câu hỏi còn mở

7. **`docs/domain-model.md`** đang dùng "Artifact" để chỉ nội dung lưu trữ nói chung; đề xuất đổi thành "Nội dung lưu trữ"
   và thêm hai mục Artifact, Widget. Cần Project Lead duyệt.

## Nguồn tham khảo ngành

- Claude artifacts: nội dung "stands on its own without needing extra context from the conversation", người dùng muốn
  "edit, iterate on, or reuse outside the conversation".
  https://support.claude.com/en/articles/9487310-what-are-artifacts-and-how-do-i-use-them
- Grafana library panels: panel dùng lại trên nhiều dashboard, sửa một lần là mọi nơi đổi (đọc qua trích đoạn tìm kiếm).
  https://grafana.com/docs/grafana/latest/visualizations/dashboards/build-dashboards/manage-library-panels/
- Microsoft Loop components: nội dung "portable", đồng bộ ở mọi nơi được chia sẻ.
  https://support.microsoft.com/en-us/loop/get-to-know-loop-components
- Cả ba đặt tên cho nội dung tách khỏi chỗ nội dung được đặt (ô dashboard, tin nhắn), khớp quyết định của owner.
