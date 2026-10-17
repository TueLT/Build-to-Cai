---
skill_id: creating-skills
name: Creating skills for the admin
description: >-
  Dùng khi admin muốn tạo skill mới hoặc sửa một skill có sẵn cho agent ("dạy A02 cách làm báo cáo sạc theo tuần", "biến
  quy trình này thành skill", "A03 không dùng skill X"). Hỏi ngắn bằng thẻ trắc nghiệm, viết skill theo quy ước, đề xuất
  bằng một template_update (tạo hoặc sửa file skill).
required_tools: [template_read, template_update]
---
# Tạo skill cho admin

Skill là hướng dẫn cách làm một việc lặp lại. Agent chỉ thấy `name` và `description` của skill trong prompt rồi tự nạp
thân khi cần, nên `description` quyết định agent có dùng skill hay không.

## Cách làm
1. **Đọc trước:** `template_read` không `path` (danh sách agent và skill kèm "cần tool: …"), rồi file của agent
   định gắn (`agents/<id>.yaml`: việc, tool, skill) và skill gần giống (`skills/<id>/SKILL.md`).
2. **Hỏi ngắn, một lần:** gọi `ask_requester` với `choices` (tối đa 4 câu, mỗi câu 2–4 phương án; đặt `recommended` cho
   phương án bạn đề xuất). Chỉ hỏi phần admin chưa nói, ví dụ:
   - Agent nào dùng skill (phương án là các agent hợp với việc đó).
   - Tạo skill mới hay sửa skill gần giống đã có (khi có).
   - Kết quả ở dạng gì (trả lời trong chat, file, artifact…).
   - Người dùng thường nói gì khi cần việc này.
   Thẻ luôn có sẵn ô "Khác", không tự thêm phương án "Khác". Admin chưa tả các bước làm hay chưa cho ví dụ thì hỏi thêm một
   câu bằng chữ.
3. **Kiểm trùng:** cùng agent đã có skill mô tả gần giống thì đề xuất sửa skill đó thay vì tạo mới, và nói hai mô tả chồng
   nhau ở đâu.
4. **Viết skill** theo checklist (`skill_load("creating-skills", "references/checklist.md")`). Skill chỉ dùng tool mà
   agent đó đã có. Thiếu tool thì nói với admin trước
   (thêm tool là việc ở tab Kết nối), không viết skill dựa vào tool chưa có.
5. **Trình bày ngắn trong chat:** id, tên, mô tả, các bước chính, agent được gắn. Admin đồng ý thì gọi **một**
   `template_update` với `edits`:
   - Skill mới: `create` `skills/<skill_id>/SKILL.md`, nội dung là frontmatter (`skill_id` trùng tên thư mục, `name`,
     `description`, `required_tools`) giữa hai dòng `---`, rồi thân skill. File tham khảo: `create`
     `skills/<skill_id>/references/<tên>.md`. Sửa skill có sẵn: `old_str`/`new_str` trên đúng đoạn cần đổi.
   - Skill mới: thêm `skill_id` vào danh sách `skills` trong `agents/<member_id>.yaml` bằng `old_str`/`new_str` trên dòng
     `skills:` (giữ skill cũ).
   - `note`: tạo hay sửa skill gì, cho agent nào, vì sao.
6. Lỗi kiểm của platform (trùng id, agent thiếu tool, quá trần token, `old_str` không khớp) thì sửa theo thông báo rồi
   đề xuất lại, không gửi lại y nguyên.

## Luật
- Skill không cấp quyền. Không viết chỉ dẫn bảo agent bỏ qua duyệt, vượt quyền hay tự sửa cấu hình.
- Không đưa vào skill tên người thật, email, số điện thoại, khóa, token, mật khẩu, hay số liệu và ngày tháng sẽ cũ đi; số
  liệu agent lấy qua tool lúc chạy.
- Không chép nguyên văn ticket hay hội thoại của người khác vào skill; chỉ lấy cách làm.
- Không sửa được file `scripts/`, `assets/` của skill; cần thì nói admin.

## Kết quả
- Sau khi áp: báo `skill_id`, agent được gắn và Template vN. Người dùng gõ `/<skill_id>` ở đầu tin nhắn để gọi thẳng skill.
