# SPEC 160 — Xuất và nhập skill

- Trạng thái: **Approved** 21/10/2026, quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026 cho vòng 1 của kế
  hoạch production (`/mnt/project-files/plans/streams/README.md`, quy tắc 1: Q&A của rule 6 được miễn; mọi quyết định ghi ở
  mục [Quyết định](#quyết-định)). Ý tưởng 1 trong danh sách của owner (16/10/2026); bản nháp thô
  `/mnt/project-files/specs/drafts/idea-1-export-import-skills.md` chỉ còn là lịch sử.
- Issue/PR: PR của thread "Platform features backlog" (bước 7 của kế hoạch), cùng PR với
  [Spec 161](161-template-space-export-import.md)
- Owner và nhóm phối hợp: BE + FE + Template
- Người/ngày phê duyệt: owner (Project Lead), chấp thuận chung 21/10/2026
- Quyết định nền: [ADR 030](../decisions/030-portable-bundles.md) (gói `cai-bundle`), ADR 003 + ADR 009 (skill là dữ liệu
  Template, không cấp quyền, không mang credential), Spec 063 §3 (skill dạng thư mục), [Spec 061](061-template-config-editor.md)
  (màn Template), [Spec 087](087-template-definitions-and-spaces.md) §5 (bộ chọn Template).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `5e0a2f1`.

## Bối cảnh

- Skill là thư mục `skills/<skill_id>/` (`SKILL.md` + `references/` text + `scripts/`/`assets/` trong kho blob theo org,
  `backend/template/loader.py` `_read_skill_dir`). Front matter của cAI có đúng 4 khóa: `skill_id`, `name`, `description`,
  `required_tools` (`backend/template/model.py` `Skill`).
- Màn Template sửa được `SKILL.md` và file text, nhưng đổi file `scripts/`/`assets/` bị chặn `422 skill_files_locked`
  (`backend/task_services/template_config.py` `_guard_locked`): skill có script chỉ vào được bằng seed lại thư mục.
- Không có cách tải một skill xuống hay đưa skill từ ngoài (Anthropic, Codex, GitHub) vào org mà không cần shell.

## Cách ngành làm

| Hệ thống | Đơn vị | Front matter | Trùng tên | An toàn |
|---|---|---|---|---|
| Agent Skills (chuẩn mở) | thư mục skill; API nhận zip | `name` (≤ 64, chữ thường/số/gạch nối, trùng tên thư mục), `description` (≤ 1024), tùy chọn `license`, `compatibility`, `metadata` (map chuỗi → chuỗi), `allowed-tools` (thử nghiệm) | version là snapshot đầy đủ; `name` giữ nguyên giữa các version | "chỉ dùng skill từ nguồn tin cậy" |
| Claude Code | thư mục skill hoặc plugin | bỏ qua khóa lạ | skill của plugin có namespace | managed settings giới hạn nguồn |
| OpenAI Codex | thư mục skill | như trên | installer dừng nếu thư mục đã có | — |

Nghiên cứu về chợ skill công khai thấy khoảng 13–26% skill có vấn đề bảo mật (prompt injection, script gọi mạng, credential
viết cứng). Điểm chung: thư mục skill là đơn vị trao đổi, khóa riêng của sản phẩm đặt dưới `metadata`, skill nhập vào là dữ
liệu không tin cậy cho tới khi con người xem.

Nguồn: https://agentskills.io/specification ;
https://platform.claude.com/docs/en/build-with-claude/skills-guide ;
https://platform.claude.com/docs/en/agents-and-tools/agent-skills/enterprise ;
https://code.claude.com/docs/en/skills ; https://developers.openai.com/codex/skills ;
https://research.snyk.io/blog/agent-skills-threat-landscape/ ; https://arxiv.org/pdf/2601.10338

## Mục tiêu

1. Admin tải một hoặc nhiều skill của một Template org sở hữu xuống thành một file `.zip` (kèm `references/`, `scripts/`,
   `assets/`), đọc được bằng mọi công cụ theo chuẩn Agent Skills.
2. Admin nhập một file (gói skill của cAI, zip skill theo chuẩn Agent Skills, hoặc một file `SKILL.md`) vào Template org
   sở hữu: xem trước từng skill, chọn cách xử lý khi trùng, chọn agent để gắn, rồi lưu thành **một** Template version mới.
3. Skill nhập vào không tự cấp quyền, không tự thêm tool, không chạy được trước khi admin xem và lưu; mặc định không gắn
   cho agent nào.

## Ngoài phạm vi

- Thư viện skill dùng chung giữa các Template (Spec 087 §12, giai đoạn 3); xem [Spec 162](162-template-library.md).
- Nhập skill qua chat với trợ lý quản trị (đính zip trong chat); làm sau nếu cần.
- Ký số và allowlist nguồn nhập theo deployment.

## Quyết định

Quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026.

1. **Mục đích:** cả chuyển skill giữa org/deployment và mang skill từ ngoài vào; một định dạng zip phục vụ cả hai.
2. **Xuất theo chuẩn Agent Skills**, khóa riêng của cAI dưới `metadata` (giá trị là chuỗi theo chuẩn):

   ```yaml
   ---
   name: analyzing-data              # = skill_id
   description: Dùng khi …
   metadata:
     cai-name: Phân tích dữ liệu đội xe
     cai-required-tools: fleet_query files_read   # cách nhau bằng dấu cách; bỏ khi rỗng
   ---
   ```

3. **Nhập nhận cả hai dạng front matter.** Có `skill_id` → dạng cAI (parse như loader). Không có → dạng chuẩn: `name` →
   `skill_id`; `metadata.cai-name` (hoặc `name` viết hoa chữ đầu, gạch nối thành dấu cách) → `name`;
   `metadata.cai-required-tools` → `required_tools`. `allowed-tools` **không** thành quyền hay binding, chỉ hiện ở xem trước.
   `license` được giữ thành `LICENSE.txt` khi skill chưa có file license; `compatibility` chỉ hiện ở xem trước.
   Id không hợp lệ theo slug của cAI được đổi thành slug gần nhất và báo ở xem trước.
4. **Cho nhập `scripts/`** kèm cảnh báo rõ ở xem trước (script chỉ chạy trong sandbox khi agent có tool chạy code). Quét
   secret như loader; có secret → chặn.
5. **Trùng `skill_id`:** chọn ghi đè (xem diff `SKILL.md`), đổi tên (id mới do admin nhập, mặc định `<id>-2`), hoặc bỏ qua.
   Mặc định của skill trùng là bỏ qua; skill mới mặc định thêm.
6. **Gắn agent:** mặc định không gắn. Admin tick agent; agent phải có đủ `required_tools` (validate như màn Template). Gắn là
   sửa agent nên cần `agent.configure` trên agent đó như màn Template. Ghi đè skill đang gắn cho agent: xem trước liệt kê
   các agent đang dùng skill đó (hành vi đổi ở run mới).
7. **Quyền:** dùng lại `role.manage` trên `org:<org>` (như đọc/sửa màn Template), không thêm action. Admin bấm Lưu sau khi
   xem trước chính là bước duyệt (như lưu ở màn Template; không dựng luồng duyệt riêng).
8. **Đơn vị:** một file chứa một hoặc nhiều skill; không có "gói skill" có tên riêng.
9. **Môi trường:** như màn Template. Từ [Spec 112](112-sign-in-sessions-and-request-hardening.md) §9 màn Template chạy ở
   mọi môi trường theo quyền + audit (`require_demo_environment` đã bỏ), nên nhập/xuất cũng vậy.
10. **Nguồn gốc:** không ghi `cai-source` vào skill; audit `skill.imported` ghi digest của gói và id skill.

## Thiết kế

### 1. Xuất

- `GET /api/v1/admin/template-config/skills/export?skill_ids=a,b[&template_id=]` → `application/zip`
  (`Content-Disposition: attachment; filename="<template_id>-skills.zip"`). Template mặc định là Template org đang dùng;
  `template_id` chọn định nghĩa org sở hữu (Spec 087 §5). Skill không có → 404.
- Nội dung: `cai-bundle.yaml` (`kind: skills`, `skills`, `files`) + mỗi skill một thư mục `<skill_id>/` ở gốc. Byte
  `scripts/`/`assets/` đọc từ kho blob của org (`default_blob_store`).
- Quyền `role.manage` (như `GET /admin/template-config`); audit `skill.exported`, mỗi skill một dòng (resource `skill`).

### 2. Xem trước nhập

`POST /api/v1/admin/template-config/skills/import/preview` (multipart: `file`; field `template_id` tùy chọn) →

```json
{
  "bundle_digest": "…", "template_id": "starter-x", "template_version": 7,
  "skills": [{
    "skill_id": "pdf-processing", "source_id": "pdf-processing", "name": "Pdf processing", "description": "…",
    "status": "new | conflict | unchanged | invalid",
    "required_tools": [], "files": [{"path": "scripts/run.py", "size": 120}],
    "has_scripts": true, "notes": ["allowed-tools bị bỏ qua: …"], "issues": [],
    "diff": "…unified diff SKILL.md khi trùng…", "bound_agents": ["a01"]
  }],
  "agents": [{"agent_id": "a01", "name": "…", "tools": ["…"]}]
}
```

- Đọc gói an toàn theo ADR 030 (trần riêng cho gói skill: ≤ 25 MB nén, ≤ 100 MB giải nén, ≤ 2000 file).
- Mỗi skill được kiểm bằng `check_template` trên Template hiện hành cộng đúng skill đó (token, kích thước, secret,
  `required_tools` đã binding); lỗi → `invalid` kèm `issues` (file + trường + câu).
- `unchanged`: cùng nội dung với skill hiện có (không có gì để lưu).

### 3. Lưu

`POST /api/v1/admin/template-config/skills/import` (multipart: `file` + field `options` JSON):

```json
{"expected_bundle_digest": "…", "expected_template_version": 7, "template_id": null, "note": "…",
 "skills": [{"source_id": "pdf-processing", "action": "add|overwrite|rename|skip", "skill_id": "pdf-processing-2",
             "bind_agents": ["a01"]}]}
```

- Cần `Idempotency-Key`. Digest gói khác `expected_bundle_digest` → `409 bundle_changed`; version khác → `409` như màn
  Template.
- Ghi byte `scripts/`/`assets/` vào kho blob của org **trước**, rồi lưu bằng đúng `TemplateConfigServices.save` (mục
  `skills`, và `agents` khi gắn), với khóa `skill_files_locked` mở **chỉ** cho các skill đang nhập. Một version, audit
  `template_config.saved` + `skill.imported` từng skill. Lỗi bất kỳ → không ghi version nào (blob thừa do GC dọn).
- `note` mặc định "Nhập skill: a, b".

### 4. Web

- Màn Template, nhóm "Kỹ năng" ở menu trái: nút "Nhập skill" và "Xuất skill" (hộp chọn skill, tải zip). Nhập mở hộp thoại:
  chọn file → bảng xem trước (trạng thái, cảnh báo, chọn ghi đè/đổi tên/bỏ qua, chọn agent) → "Lưu thành vN". Không làm khi
  còn thay đổi chưa lưu. Space (do org cha quản lý): không có nút nhập.
- Chuỗi vi/en theo i18n của màn Template.

## Phạm vi file/module

- `backend/template/bundle.py` (mới: đọc/ghi zip an toàn, manifest, map front matter), `backend/task_services/bundles.py`
  (mới: xuất, xem trước, lưu), `backend/task_services/template_config.py` (`save` nhận danh sách skill được đổi file),
  `backend/api/bundles.py` (mới), `backend/api/schemas/bundles.py` (mới), `backend/api/main.py` (gắn router),
  `backend/tests/route_authorization.py`.
- `apps/web/src/api/client.ts`, `apps/web/src/components/workspace/templateEditor/` (hộp thoại xuất/nhập), i18n.
- `contracts/openapi.json`, `apps/web/src/api/schema.d.ts` sinh lại.

## Dependency và contract

- Không đổi model `Skill` hay digest của Template hiện có. Không thêm action (không tăng `DERIVATION_VERSION`).
- Route mới có dòng trong `route_authorization.py`. Lỗi: `422 bundle_invalid` (zip hỏng, đường dẫn lạ, symlink, trùng
  tên, thiếu `SKILL.md`), `413 bundle_too_large`, `422 bundle_version_unsupported`, `422 bundle_corrupt` (sha256 lệch),
  `409 bundle_changed`, `422 invalid_configuration`, `409 template_managed_by_parent`.

## Acceptance criteria

1. Xuất 2 skill của `_sample` → zip có `cai-bundle.yaml` và 2 thư mục; `SKILL.md` theo chuẩn (`name` = id, `metadata.cai-*`),
   byte `scripts/` trùng sha256 với kho blob.
2. Nhập zip vừa xuất vào `_sample_b` → xem trước "mới"; lưu ra đúng một version mới; skill không gắn agent nào; skill có
   `scripts/` có đủ byte trong kho blob của org đích.
3. Nhập skill trùng id → mặc định bỏ qua; chọn ghi đè thấy diff và lưu; chọn đổi tên thành id mới.
4. Nhập zip theo chuẩn Agent Skills của bên ngoài (front matter `name`, `description`, `license`, `allowed-tools`) → map đúng;
   `allowed-tools` không thành binding; `LICENSE.txt` được tạo khi chưa có.
5. Zip có `../x`, đường dẫn tuyệt đối, symlink, file > trần, tỉ lệ nén bất thường, secret giả, `required_tools` chưa binding
   → bị chặn với mã lỗi rõ; không ghi blob hay version nào khi lưu bị chặn.
6. Version Template đổi giữa xem trước và lưu → `409`; file khác bản đã xem → `409 bundle_changed`.
7. Người không có `role.manage` → 403 ở cả 3 route; gắn agent khi thiếu `agent.configure` → 403; route-coverage test xanh.
8. Space → `409 template_managed_by_parent` khi lưu.

## Verification

- Unit (`npm run test:api`): đọc zip an toàn, map front matter hai chiều, manifest; route + quyền.
- Integration (`npm run test:db`): xuất → nhập giữa hai org, byte blob, version, 409, khóa file chỉ mở cho skill nhập.
- Vitest: hộp thoại nhập (xem trước, lựa chọn, lỗi).
- Browser (Playwright, cloud, model scripted): xuất skill, nhập vào org khác, thấy skill ở màn Template; ảnh chụp.

## Kết quả review

Điền khi merge.
