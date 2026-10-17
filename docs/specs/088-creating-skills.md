# SPEC 088 — Skill tạo skill cho trợ lý quản trị (`creating-skills`)

- Trạng thái: **Đã duyệt, đã triển khai**
- Issue/PR: bổ sung tính năng (ý tưởng 6 trong danh sách của owner: "skill to create skills")
- Owner và nhóm phối hợp: Template
- Người/ngày phê duyệt: owner (Hoang Phong), 16/10/2026: "just make a simple skill to create skills, no need to test the
  newly created skill". Owner bỏ các phần đã bàn trước đó (khung thử skill nháp trước khi duyệt, người dùng thường gửi nháp
  skill qua ticket) vì quá phức tạp.
- Quyết định nền: ADR 009 bổ sung "skill thuộc Template" (F17; F18 tổng hợp skill từ trace vẫn legacy),
  [Spec 063](063-tools-skills-naming-and-capabilities.md) §1.5 (quy ước tên skill), [Spec 065](065-tickets-and-admin-assistant.md) §5–6
  (trợ lý quản trị, `template_update` luôn chờ người duyệt thẻ diff), [Spec 086](086-choice-questions-card.md) (thẻ trắc
  nghiệm), Spec 087 §3 (PR #209) (skill vẫn nằm trong định nghĩa Template tới giai đoạn 3).

## Mục tiêu

Admin nói với trợ lý quản trị "tạo skill để A02 làm X" hoặc "sửa skill Y" và nhận một skill đúng quy ước qua **một thẻ
diff** (skill + gắn skill cho agent). Không đổi core: skill là dữ liệu Template, chỉ dùng tool đã có.

Cách làm của skill: đọc `agents` và `skills` → hỏi ngắn bằng `ask_requester` có `choices` (Spec 086) → kiểm trùng trên
cùng agent → viết theo checklist (`references/checklist.md`) → trình bày ngắn → một `template_update` gồm mục `skills` và
mục `agents` của agent được gắn.

> Sửa đổi 17/10/2026 ([Spec 090](090-admin-assistant-template-files.md)): `template_update` sửa file; skill mới là tạo
> `skills/<id>/SKILL.md` và thêm id vào `skills` trong `agents/<id>.yaml`, vẫn một thẻ diff.

## Ngoài phạm vi

- Thử skill nháp trước khi duyệt (owner bỏ, 16/10).
- Người dùng thường tự viết nháp skill. Họ vẫn gửi nhu cầu bằng ticket `new_capability` (skill `filing-tickets`); admin
  xử lý ticket và dùng skill này nếu cần.
- Tạo skill từ trace hay từ hội thoại (F18, legacy).
- File `scripts/`, `assets/` của skill (trợ lý quản trị không ghi được, `skill_files_locked`).

## Phạm vi file/module

- `templates/green_sm_fleet/skills/creating-skills/SKILL.md`, `references/checklist.md` (mới).
- `templates/green_sm_fleet/agents/gsm-admin-assistant.yaml`: thêm `creating-skills` vào `skills`, một dòng trong
  `instructions`.
- `templates/green_sm_fleet/skills/administering-template/SKILL.md`: một dòng trỏ sang skill mới.
- `backend/tests/unit/test_green_sm_template.py`: danh sách skill của trợ lý quản trị.

## Dependency và contract

- Contract hiện có của `template_update` (mục `skills`, `agents`). Không đổi tool, API hay DB.
- Thẻ trắc nghiệm cần Spec 086. Khi chưa có `choices`, trợ lý vẫn hỏi được bằng chữ.
- Trần token: skill khoảng 1 000 token (ước lượng 3 ký tự/token); tổng 4 skill của trợ lý quản trị khoảng 4 600, dưới trần
  12 000.

## Acceptance criteria

- Template Green SM qua kiểm của test (`test_green_sm_template.py`), trợ lý quản trị có đủ `template_read` và
  `template_update` mà skill cần.
- Thử tay trên `local` (chưa chạy): admin xin "tạo skill để A02 lập báo cáo theo tuần" → trợ lý hỏi bằng thẻ trắc nghiệm →
  một thẻ diff gồm skill mới và danh sách skill mới của A02 → duyệt → Template version mới.
- Yêu cầu trùng skill có sẵn của cùng agent → trợ lý đề xuất sửa skill đó.
- Không có thay đổi nào áp khi admin chưa duyệt thẻ diff, kể cả chế độ Tự động (luật có sẵn của `template_update`).

## Verification

- `uv run --directory backend pytest tests/unit/test_green_sm_template.py` và `npm run test:api`.
- `npm run template:validate` cần MCP server của Green SM đang chạy nên chưa chạy ở cloud.
- Trình duyệt (Chromium, cloud, Template Green SM seed vào DB tạm, model scripted): trang Kỹ năng của Template editor có
  "Creating skills for the admin" với `template_read`, `template_update`, thân và `references/checklist.md`. Admin chat với
  trợ lý quản trị: `skill_load("creating-skills")` và `skill_load(..., "references/checklist.md")` đều trả nội dung
  ("Đọc 2 kỹ năng"), thẻ trắc nghiệm hai câu, gửi `choice_answers` và run chạy tiếp. Model scripted chỉ chứng minh luồng
  platform, không chứng minh model thật làm đúng skill.
- Chưa thử tay với model thật.

## Kết quả review

Chưa có.
