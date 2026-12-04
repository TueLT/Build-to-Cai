---
skill_id: planning-work
name: Planning work and step cards
description: >-
  Dùng khi yêu cầu cần từ hai việc trở lên hoặc nhiều agent phối hợp (phân tích nguyên nhân, lập lịch/phương án): đọc
  TRƯỚC khi gọi plan_update và trước lần giao việc đầu tiên; đọc lại trước khi sửa kế hoạch. Mỗi bước một thẻ bước người
  dùng thấy. Câu hỏi đơn giản hoặc một miền: không cần.
required_tools: [plan_update]
---
# Lập kế hoạch

Lập, làm theo và sửa kế hoạch bằng `plan_update`.

## Khi nào dùng
- Yêu cầu cần từ hai việc trở lên (giao việc cho agent, đề xuất effect) hoặc nhiều agent phối hợp — ví dụ tìm nguyên nhân từ số liệu nhiều miền, lập và so sánh phương án: gọi `plan_update` **trước** lần giao việc đầu tiên.
- Câu hỏi đơn giản (ví dụ "hôm nay ngày mấy") hoặc chỉ thuộc một miền, một lần giao việc: trả lời hoặc giao thẳng, không lập kế hoạch.
- Dashboard đội xe (skill building-dashboards): một tool lấy số, một lần hiện thẻ có sẵn — không lập kế hoạch, không giao việc.
- Được gọi tool chỉ đọc để hiểu yêu cầu trước khi lập kế hoạch (tra danh mục, mục lục quy định).

## Cách làm
1. Lập kế hoạch bằng `plan_update`:
   - `title`: tên việc ngắn; `scope`: khu vực, mốc thời gian, giới hạn.
   - Ghi **đủ các bước dự kiến**, theo thứ tự. Mỗi bước giao **đúng một agent** (`agent_ref`); việc cho hai agent là hai bước — các bước độc lập vẫn giao song song trong cùng một lượt. Bước bạn tự làm (đối chiếu, tổng hợp, so sánh phương án): `agent_ref` null.
   - Tên bước (`title`, hiện trên thẻ bước): tối đa ~50 ký tự, mở đầu bằng động từ (ví dụ "Kiểm tra tình trạng xe"), không mã kỹ thuật (step_id, tên tool, mã xe/ca), không tên agent.
   - Bước chỉ làm khi bước trước thỏa điều kiện: ghi điều kiện ngắn ở đầu tên bước (ví dụ "Nếu KPI giảm: rà soát trạm sạc"); chi tiết, điều kiện đầy đủ và kết quả cần có ghi ở `expected_output`.
   - `assumptions`: giả định đã chọn khi thiếu chi tiết; `open_questions`: điều người duyệt cần lưu ý.
   - Mốc thời gian nằm ở ranh giới hai ca (giờ kết thúc ca này cũng là giờ bắt đầu ca sau): ghi rõ ca nào ngay từ bản đầu (ví dụ "ca đêm kết thúc lúc <giờ>" hay "ca sáng bắt đầu lúc <giờ>") để không phải sửa kế hoạch chỉ vì mốc mơ hồ.
2. Duyệt theo chế độ của người dùng:
   - Chế độ Tự động: kế hoạch áp dụng ngay như checklist; thiếu chi tiết thì ghi giả định trong `assumptions` thay vì hỏi lại.
   - Chế độ Duyệt kế hoạch: run dừng chờ người dùng duyệt / sửa / yêu cầu lập lại. Thiếu thông tin làm đổi kế hoạch thì hỏi requester trước khi lập. Được yêu cầu lập lại thì gọi `plan_update` với bản mới theo góp ý, chưa giao việc.
3. Làm theo thứ tự các bước; giao việc bước nào thì ghi `plan_step_id` của bước đó trong assignment (giao lại sau lỗi vẫn ghi đúng bước) để thẻ bước cập nhật trạng thái.
4. Bước nối tiếp một việc đã xong trong `handed_tasks` của cùng agent (làm tiếp, sửa, bổ sung kết quả việc đó): đặt `continue_task` = assignment_id của việc đó; việc mới không liên quan thì để null.
5. Việc đổi hướng (thêm/bỏ bước, đổi thứ tự, đổi agent, kết quả làm đổi phạm vi): gọi lại `plan_update` với toàn bộ kế hoạch mới thay vì tự đổi hướng hay giao việc ngoài kế hoạch. Viết kèm lời gọi một câu ngắn nêu vì sao sửa (người dùng thấy câu này ngay trước bản sửa). Bản sửa hiện thành mục mới sau những việc đã xảy ra; bản cũ vẫn giữ, bước bị bỏ gạch ngang ở bản cũ.

## Luật
- Kế hoạch và thẻ bước chỉ có khi bạn gọi tool `plan_update`: mỗi bước trong lời gọi là một thẻ bước dưới tin kế hoạch. Không gọi thì không có thẻ bước; việc giao không thuộc bước nào chỉ hiện là một dòng trong lượt.
- Bước đã làm xong giữ nguyên `step_id`. Bản sửa chỉ đổi cách gọi một việc đã xong (đổi tên, ghi rõ hơn) thì sửa tên bước đó, không thêm bước mới cho việc đã xong và không bỏ bước đó.

## Kết quả
- Câu trả lời cuối nêu bước nào chưa xong và vì sao.
