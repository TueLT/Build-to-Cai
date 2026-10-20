# SPEC 095 — Cảnh báo quyền chưa đủ trên thẻ duyệt thay đổi Template

- Trạng thái: **Approved** 20/10/2026. Owner duyệt hướng đề xuất ("yes to all") và yêu cầu triển khai, merge, deploy.
- Issue/PR: #232
- Owner và nhóm phối hợp: BE (template_update, policy), FE (thẻ duyệt), Template (skill trợ lý quản trị)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, 20/10/2026 (trong thread)
- Quyết định nền: [ADR 010](../decisions/010-knowledge-retrieval-strategies.md) (quyền theo corpus, `readers`),
  [Spec 016](016-google-workspace-mcp-and-connector-directory.md) §4 (`agent.execute` cấp tool của agent và delegate),
  [Spec 065](065-tickets-and-admin-assistant.md), [Spec 090](090-admin-assistant-template-files.md) (thẻ duyệt diff theo
  file).
- Nghiên cứu: `/mnt/project-files/specs/drafts/ux-r228-spec-notes.md` §4 (Power Apps sharing, GCP Policy Troubleshooter,
  AWS policy simulator và access preview).

## Bối cảnh

UX test trên prod sau PR #228 (finding 4): ticket T-1 xin cho Trưởng xưởng dùng A03. Trợ lý quản trị thêm
`agent.execute` trên A03 cho role `truong-xuong`, admin duyệt, space được nâng. Trưởng xưởng dùng được A03 nhưng vẫn không
đọc được tài liệu của A03, vì `agent.execute` chỉ kéo theo tool (`template/policy.py`), còn corpus chỉ cấp qua `readers`
(ADR 010). Thẻ duyệt chỉ có diff theo file; không gì báo quyền mới chỉ hiệu lực một phần. Skill `handling-tickets` và
`administering-template` không nhắc `readers`.

Sản phẩm khác giữ quyền dữ liệu tách khỏi quyền dùng app/agent, nhưng khi chia sẻ thì liệt kê nguồn dữ liệu đi kèm và
nhắc cấp luôn; công cụ IAM tính quyền hiệu lực theo từng tài nguyên và nêu lớp chặn.

## Mục tiêu

1. Giữ `readers` tách khỏi `agent.execute` (ADR 010 không đổi).
2. Thẻ duyệt `template_update` có mục cảnh báo khi thay đổi tạo ra khoảng hở mới: role chạy được agent nhưng không đọc
   được corpus của agent đó.
3. Trợ lý quản trị biết kiểm `readers` khi cấp `agent.execute` và hỏi admin có cấp luôn không.

## Ngoài phạm vi

- Cảnh báo chỉ là thông tin, không chặn duyệt hay lưu.
- Màn sửa Template, tab Role config, màn Agent: chưa thêm cảnh báo.
- Không xem trước quyền hiệu lực tổng quát (công cụ kiểu policy troubleshooter).

## 1. Tính khoảng hở

- Hàm thuần `access_gaps(template) -> set[(role_id, agent_id, corpus_id)]` (đặt cạnh `template/policy.py`): với mỗi role,
  mỗi agent role có `agent.execute` trực tiếp (`resource: agent:<id>`), mỗi corpus trong `agent.corpora` mà role không có
  trong `corpus.readers` → một khoảng hở. Agent tắt (`disabled`) bỏ qua.
- `plan_update` (`backend/task_services/template_update.py`): `warnings = access_gaps(candidate) - access_gaps(base)`;
  `UpdatePlan.access_warnings` là danh sách sắp xếp ổn định, mỗi mục `role_id`, `role_title`, `agent_id`, `agent_name`,
  `corpus_id`, `corpus_description`. `preview()` mang `access_warnings` (bỏ khi rỗng).
- Kết quả của lần đề xuất trả cho model (chỗ trả "đã tạo thẻ duyệt") kèm một câu nêu các khoảng hở, để trợ lý nói với
  admin.

## 2. Thẻ duyệt

- `TemplateUpdateView` thêm `access_warnings` (mặc định rỗng); `TemplateUpdateCard.tsx` hiện khối cảnh báo phía trên diff:
  "Sau thay đổi, {role} dùng được {agent} nhưng chưa đọc được tài liệu: {corpus}. Muốn cấp, thêm role vào `readers` của
  corpus trong `corpora.yaml`."

## 3. Skill của trợ lý quản trị (`templates/starter`)

- `handling-tickets` và `administering-template`: khi thêm `agent.execute` cho một role, đọc `corpora.yaml`, so `readers`
  của các corpus trong `corpora` của agent đó; nếu thiếu, hỏi admin có thêm role vào `readers` luôn trong cùng đề xuất.
- `onboarding-teams` đã nhắc khoảng hở này; sửa câu cho khớp (cấp `readers` khi admin đồng ý thay vì luôn bỏ).

## Phạm vi file/module

`backend/template/policy.py` (hoặc module mới cạnh đó), `backend/task_services/template_update.py`, chỗ trả kết quả đề
xuất cho model, `backend/api/schemas/views.py` + `mappers.py` (view thẻ duyệt), `contracts/openapi.json`,
`apps/web/src/api/schema.d.ts` (sinh lại), `apps/web/src/components/workspace/TemplateUpdateCard.tsx`,
`apps/web/src/i18n/locales/vi.ts`, `en.ts`, `templates/starter/skills/{handling-tickets,administering-template,onboarding-teams}/SKILL.md`,
test tương ứng.

## Dependency và contract

- `TemplateUpdateView.access_warnings` (tùy chọn). Không migration. Proposal cũ không có field → không có cảnh báo.

## Acceptance criteria

1. Đề xuất thêm `agent.execute` trên agent có corpus mà role không là reader → preview có đúng một cảnh báo cho mỗi
   (role, agent, corpus); thẻ duyệt hiện khối cảnh báo.
2. Đề xuất thêm luôn role vào `readers` → không cảnh báo.
3. Khoảng hở đã có trước thay đổi không được báo lại.
4. Định nghĩa org không dùng (`template_id`, Spec 087 §11) cũng có cảnh báo.
5. Cảnh báo không chặn duyệt; áp vẫn qua `TemplateConfigServices.save` như cũ.

## Verification

- Unit: `access_gaps`; test `template_update` (cảnh báo mới, không báo lại, định nghĩa không dùng); Vitest cho thẻ.
- Browser pass (Playwright): thẻ duyệt có khối cảnh báo (dữ liệu tạo qua API hoặc model scripted).

## Kết quả review

Triển khai ở PR #232.

- §1 làm đúng như spec; câu cho model nằm ở kết quả sau khi áp (`template_update_effect_caller`), vì lần đề xuất dừng run
  chờ duyệt nên không có kết quả riêng trả model lúc đó. Admin thấy cảnh báo trên thẻ trước khi duyệt.
- §2: khối cảnh báo gộp theo (role, agent), liệt kê id corpus, mô tả corpus ở tooltip.
- §3: `administering-template` sát cap 2000 token, câu mới viết ngắn và bỏ hai cụm trùng ý để vừa cap.
- Delegate của agent không tính vào khoảng hở (spec chỉ tính `agent.execute` trực tiếp và `corpora` của chính agent).
