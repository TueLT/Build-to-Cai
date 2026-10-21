# SPEC 161 — Xuất và nhập Template và space

- Trạng thái: **Approved** 21/10/2026, quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026 cho vòng 1 của kế
  hoạch production (`/mnt/project-files/plans/streams/README.md`, quy tắc 1). Ý tưởng 2 trong danh sách của owner
  (16/10/2026, "wait for new template architecture"); kiến trúc đó đã merge (Spec 087, ADR 016), bản nháp thô
  `/mnt/project-files/specs/drafts/idea-2-export-import-template.md` chỉ còn là lịch sử.
- Issue/PR: cùng PR với [Spec 160](160-skill-export-import.md)
- Owner và nhóm phối hợp: BE + FE + Template
- Người/ngày phê duyệt: owner (Project Lead), chấp thuận chung 21/10/2026
- Quyết định nền: [ADR 030](../decisions/030-portable-bundles.md) (gói `cai-bundle`), [ADR 016](../decisions/016-template-definitions-and-child-orgs.md)
  và [Spec 087](087-template-definitions-and-spaces.md) (định nghĩa, slot, `org:self`, space), Spec 016 (danh mục connector,
  `connector.manage`).
- Journey của kế hoạch: **J7** "admin xuất một Template và nhập vào org khác".

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `5e0a2f1`.

## Bối cảnh

- Spec 087 tách Template thành **định nghĩa** (không có `org_id`, giá trị theo nơi dùng là `slot:NAME`, resource là
  `org:self`) và **bản dựng** cho từng org. Định nghĩa đã mang đi được: `npm run template:export -- --org <org> [--template
  <id>] <dir>` ghi thư mục định dạng 3, `template:seed --definition-only` nạp nó vào org gốc khác.
- Cả hai chỉ có ở CLI trên máy chủ. Admin không tự làm được, và không có xem trước.
- Space là org con ghim Template@version + giá trị slot + người (Spec 087 §6). Không có cách mang cấu hình một space sang
  org khác.

## Cách ngành làm

| Hệ thống | Gói | Secret / kết nối | Nhập |
|---|---|---|---|
| Dify DSL | app + workflow | API key trong node không bao giờ export | thành app mới; báo khi DSL cũ hơn platform |
| n8n | workflow | credential chỉ là stub, điền sau khi pull | không xóa thứ đã có trên instance |
| Power Platform solution | thành phần + connection reference + biến môi trường | giá trị theo môi trường điền riêng | update hoặc upgrade; chặn hạ version |
| Salesforce | metadata | — | `deploy validate` rồi `deploy quick` áp đúng thứ đã validate |

Điểm chung: gói tách khỏi phần gắn với nơi dùng (kết nối, secret, người); kết nối là tên để map khi nhập; định dạng có
version; nhập là validate → xem trước → áp đúng thứ đã validate.

Nguồn: https://docs.dify.ai/en/use-dify/workspace/app-management ;
https://docs.n8n.io/source-control-environments/using/push-pull/ ;
https://learn.microsoft.com/en-us/power-platform/alm/solution-concepts-alm ;
https://learn.microsoft.com/en-us/power-platform/alm/conn-ref-env-variables-build-tools ;
https://developer.salesforce.com/docs/platform/salesforce-cli-reference/guide/cli_reference_project_deploy_validate.html

## Mục tiêu

1. Admin tải một Template org sở hữu (Template org đang dùng, hoặc định nghĩa cho space) xuống thành một file `.zip`.
2. Admin của org khác (hoặc cùng org) nhập file đó: xem trước, rồi áp thành **định nghĩa** org sở hữu (Template mới, hoặc
   version mới của định nghĩa đã có), dùng để mở space hoặc chuyển org sang dùng nó (Spec 162).
3. Admin org gốc tải cấu hình một space xuống (Template ở version space đang ghim, tên, và tùy chọn giá trị slot, người),
   và nhập ở org gốc khác: định nghĩa được cài, form "Mở space" điền sẵn.
4. Gói không chứa credential; người và giá trị slot chỉ có khi người xuất chọn.

## Ngoài phạm vi

- Nội dung corpus, chunk, embedding; dữ liệu chạy (hội thoại, run, ticket, memory, file). Xuất dữ liệu org là việc của
  bước 3 (B6).
- Ghi đè Template org gốc **đang chạy** bằng gói (xem Quyết định 3).
- Đồng bộ hai chiều với git; giữ comment YAML (file dựng lại từ model như `template:export`).

## Quyết định

Quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026.

1. **Gói = thư mục định nghĩa định dạng 3** dưới `template/` + `cai-bundle.yaml` (ADR 030). Không có người, không có giá
   trị slot (slot vẫn là `slot:NAME`), resource là `org:self`.
2. **Nhập luôn thành định nghĩa org gốc sở hữu**, như `template:seed --definition-only`:
   - `template_id` chưa có ở org → Template mới (version 1);
   - đã có và org không chạy nó → version mới của định nghĩa đó (xem trước có diff theo file); space đang ghim version cũ
     giữ nguyên tới khi admin nâng ở tab Spaces;
   - cùng digest với version mới nhất → "không đổi", không ghi gì.
3. **Template org đang chạy không bị ghi đè bằng gói** (`409 template_in_use`): org gốc thay đổi Template đang chạy qua
   màn Template hoặc trợ lý quản trị (có người, người giám sát, khóa của Spec 014/061). Xem trước gợi ý "nhập thành bản
   sao" với id khác (`<id>-2`), rồi chuyển org sang Template đó bằng thư viện (Spec 162).
4. **Nhập thành bản sao:** người nhập đổi được `template_id` (slug) trước khi áp, cho mọi trường hợp.
5. **Quyền:** `role.manage` trên org (như màn Template); thêm `connector.manage` khi gói có binding tool `mcp` (bật tool
   connector cho org là việc của `connector.manage`, Spec 016). Xuất space cần `space.manage` (như tab Spaces).
6. **Kết nối:** binding `mcp` phải trỏ tới connector có trong danh mục của deployment (`server_ref: directory:<id>`); validate
   (discover manifest như seed) báo lỗi chặn khi thiếu hoặc không gọi được. Xem trước liệt kê connector cần và org đã kết
   nối tài khoản chưa (chỉ là thông tin).
7. **Id agent** của gói không được trùng id **người** của org nhập (người của space là người của org gốc, Spec 087 §7);
   trùng → lỗi chặn `agent_id_taken`. Trùng id agent của Template org đang chạy thì được (agent của định nghĩa chỉ chạy
   trong space).
8. **Space:** `space.yaml` có `name`, `template_id`, `template_version` (của nguồn); `slot_values` khi chọn "kèm giá trị
   slot" (id thư mục Drive của org nguồn, thường vô nghĩa ở org khác); `members` (`principal_id`, `display_name`, `role_ids`,
   không email) khi chọn "kèm người". Nhập = cài định nghĩa như Template, rồi web mở form "Mở space" điền sẵn tên, version
   vừa cài, giá trị slot, và người trùng `principal_id` với người `user` active của org nhập (người khác được liệt kê là bỏ
   qua). Mở space vẫn đi qua `SpaceServices.open` (quyền, slot bắt buộc, hàng rào Q2).
9. **Áp đúng thứ đã xem:** lệnh áp gửi lại file với `expected_bundle_digest` (và `expected_definition_version` khi là version
   mới); lệch → `409`. Không lưu file tạm ở server.
10. **Môi trường:** như màn Template: ghi và đọc chỉ ở `local`/`test`/`demo` cho tới khi bước 3 mở màn Template ở production.

## Thiết kế

### 1. Route

| Route | Quyền | Việc |
|---|---|---|
| `GET /admin/template-config/export?template_id=&version=` | `role.manage` | zip `kind: template`: Template org đang dùng (định nghĩa đang ghim) hoặc định nghĩa org sở hữu (`version` mặc định mới nhất). Audit `template.exported`. |
| `POST /admin/template-config/import/preview` | `role.manage` | multipart `file` (+ `as_template_id`): xem trước. |
| `POST /admin/template-config/import` | `role.manage` (+ `connector.manage` khi có `mcp`) | multipart `file` + `options` JSON; cần `Idempotency-Key`. Audit `template.imported`. |
| `GET /admin/spaces/{org_id}/export?include_slot_values=&include_people=` | `space.manage` ở org gốc | zip `kind: space`. Audit `space.exported` ở org gốc. |

Mọi route có dòng trong `backend/tests/route_authorization.py`.

### 2. Xem trước

```json
{
  "bundle_digest": "…", "kind": "template | space",
  "template_id": "green_sm_fleet", "source_template_id": "green_sm_fleet", "name": "…", "description": "…",
  "mode": "new | new_version | unchanged | in_use",
  "current_version": 3, "next_version": 4,
  "summary": {"agents": [{"agent_id": "…", "name": "…", "disabled": false}], "skills": ["…"], "roles": ["…"],
              "slots": [{"name": "…", "type": "drive_folder", "required": true, "description": "…"}],
              "connectors": [{"server_ref": "directory:google-workspace", "available": true, "tools": 4}],
              "corpora": 7, "artifacts": 2, "triggers": 1, "has_scripts": false},
  "files": [{"path": "agents/a01.yaml", "change": "add|update|remove", "diff": "…"}],
  "issues": [{"file": "…", "path": "…", "message": "…"}],
  "needs_connector_manage": true,
  "space": {"name": "…", "slot_values": {}, "members": [{"principal_id": "…", "display_name": "…", "role_ids": [],
            "match": "ok | not_in_org | space_manager"}]}
}
```

- `issues` không rỗng → không áp được (lỗi validate có file + trường như seed).
- `files` chỉ có ở `new_version` (so với version mới nhất của định nghĩa, cùng bản dựng chuẩn như thẻ `template_update`).

### 3. Áp

- Kiểm lại toàn bộ như xem trước trong transaction có `lock_org`; ghi byte skill/artifact vào kho blob của org, rồi
  `append_definition` (không ghim, không dựng). Kết quả `{template_id, version, created}`.

### 4. Web

- Màn Template: ở đầu trang cạnh bộ chọn Template, nút "Xuất" (tải zip Template đang xem) và "Nhập Template" (hộp thoại:
  chọn file → xem trước tóm tắt, diff, cảnh báo, lỗi; ô "Nhập thành bản sao với id" → "Nhập"). Xong thì bộ chọn chuyển sang
  Template vừa nhập.
- Tab Spaces: mỗi dòng có "Xuất" (hộp thoại hai lựa chọn kèm giá trị slot / kèm người); đầu bảng có "Nhập space" (xem trước
  như trên + người khớp) → cài định nghĩa → form "Mở space" điền sẵn.
- vi/en.

## Phạm vi file/module

Như Spec 160, cộng `backend/task_services/spaces.py` (xuất space), `apps/web/src/components/workspace/SpacesTab.tsx`.

## Dependency và contract

- Không đổi bảng; không migration. Dùng `append_definition`, `store_template_blobs`, `load_definition_dir`,
  `definition_files`, `export_definition_dir` sẵn có.
- Lỗi: như Spec 160 + `409 template_in_use`, `422 agent_id_taken` (trong `issues`), `403` khi thiếu `connector.manage`.
- Liên quan bước 6: định nghĩa connector theo danh mục; gói không mang `auth_ref` mới (binding `directory:` đọc `auth_ref`
  từ danh mục, Spec 087 §8).

## Acceptance criteria

1. **J7:** admin org A xuất Template org A sở hữu → admin org B nhập: xem trước "mới", áp ra định nghĩa v1 của org B cùng
   digest; mở được space ở org B từ nó.
2. Nhập lại cùng file → "không đổi"; nhập bản đã sửa → "version mới" kèm diff, áp ra v2; space đang ghim v1 vẫn ở v1.
3. Nhập Template org đang chạy → `in_use`, không áp được; đổi id → áp thành Template mới.
4. Gói có binding `mcp` mà người nhập thiếu `connector.manage` → 403; connector không có trong danh mục → lỗi chặn.
5. Agent id trùng id người của org → lỗi chặn `agent_id_taken`.
6. Gói hỏng, sai `format_version`, sha256 lệch, đường dẫn lạ → 422 rõ; không ghi gì.
7. Xuất space không chọn gì → không có `slot_values`, `members`; chọn cả hai → có, không có email.
8. Nhập space → định nghĩa được cài, form "Mở space" điền sẵn; người không thuộc org bị bỏ qua và được báo.
9. Route mới có dòng trong `route_authorization.py`; người không có quyền → 403.

## Verification

- Unit (`npm run test:api`): manifest, đọc gói, route + quyền.
- Integration (`npm run test:db`): xuất → nhập giữa hai org (cùng digest), version mới, `in_use`, bản sao, id agent trùng,
  space xuất/nhập.
- Vitest: hộp thoại nhập Template, xuất/nhập space.
- Browser (Playwright, cloud, model scripted): J7 trọn vẹn với ảnh chụp.

## Kết quả review

Điền khi merge.
