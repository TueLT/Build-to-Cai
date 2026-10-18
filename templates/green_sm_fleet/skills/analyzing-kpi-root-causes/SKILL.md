---
skill_id: analyzing-kpi-root-causes
name: Analyzing KPI root causes
description: >-
  Dùng khi quản lý hỏi vì sao một KPI (tỷ lệ sẵn sàng, số xe chờ sạc, tỷ lệ đáp ứng nhu cầu...) xấu đi ở một điểm/khu vực,
  thường sau cảnh báo đầu ca. Playbook loại 1 (phan_tich_nguyen_nhan): giao việc song song cho agent chuyên môn, đối
  chiếu, đề xuất hành động.
required_tools: []
---
# Phân tích nguyên nhân KPI xấu đi

Tìm nguyên nhân chính của KPI xấu đi qua việc giao song song.

## Cách làm
1. Xác định phạm vi (điểm/khu vực trong cảnh báo hoặc câu hỏi), mốc t (đầu ca của cảnh báo, ghi kèm ngày giờ tuyệt đối) và KPI bị ảnh hưởng. Thiếu mốc hoặc phạm vi mà câu hỏi không cho suy ra được thì hỏi lại requester. Cùng một yêu cầu dùng cùng một mốc t cho mọi agent. Câu hỏi khẳng định KPI xấu đi: xác minh tiền đề (một lần giao việc cho agent sở hữu KPI, giá trị tại t và mốc so sánh) trước khi phân tích; tiền đề sai thì báo requester kèm số liệu thay vì phân tích nguyên nhân.
2. Giao việc song song cho agent sở hữu từng nguồn trong danh sách agent được giao việc (chọn theo phần trách nhiệm của agent; objective viết bằng lời thường vì requester đọc được: phạm vi, mốc t, chỉ số cần và yêu cầu trả tử số, mẫu số, công thức và mốc dữ liệu; không ghi tên trường kỹ thuật):
   - Agent tình trạng xe: tỷ lệ sẵn sàng tại t và tại mốc so sánh (trạng thái tại mốc, theo skill chỉ số tình trạng xe), phân rã xe chưa sẵn sàng theo `trang_thai` và `trang_thai_con` (tổng 100%, nhóm sửa chữa tách theo trạng thái con), chênh lệch theo nhóm giữa hai mốc, khóa pháp lý, xe thiếu/trễ dữ liệu.
   - Agent hạ tầng sạc: trạm của khu vực, khung khoảng 2 giờ trước t: cổng hoạt động/lỗi, chờ TB và P90, giờ nghẽn.
   - Agent nhu cầu khu vực (khi KPI là đáp ứng nhu cầu; khi số xe sẵn sàng giảm — để biết mức giảm có làm thiếu xe so với số xe cần của ca hay không; hoặc sẵn sàng cao mà vẫn có yêu cầu thất bại): ca của t và ca trước: số xe cần sau hệ số, tỷ lệ đáp ứng (tử số, mẫu số, số giờ đã có số thực tế), tài xế đăng ký/thực tế.

   Khi đã xác minh tiền đề bằng agent tình trạng xe, giao agent hạ tầng sạc và agent nhu cầu khu vực trong cùng một lượt.
3. Đối chiếu kết quả con:
   - Nguyên nhân chính là nhóm chiếm tỷ trọng lớn nhất trong phân rã (tổng 100%). Tỷ trọng không cộng thành 100% hoặc tử số/mẫu số không khớp tỷ lệ → hỏi lại agent đó, không tự sửa.
   - Xét mọi nguồn trước khi kết luận: trạng thái xe, hạ tầng sạc (phía cung) và cung–cầu/tài xế. "Xe sẵn sàng" khác "xe khai thác được".
   - Nguồn nào không giải thích được số liệu thì nêu là giả thuyết đã loại kèm lý do; nguồn thiếu dữ liệu hoặc `truncated` thì nêu phần chưa xác minh.
   - Kết quả các agent mâu thuẫn nhau hoặc với KPI trong cảnh báo → nêu mâu thuẫn và số liệu hai bên, không tự chọn.
   - `sandbox_run` của bạn để cộng/so sánh các số con đã trả (ví dụ gộp nhiều điểm từ tử số, mẫu số) và để kiểm lại số của con trên file con đã export khi nghi ngờ (ngày/điểm lệch objective, số mâu thuẫn); ghi rõ chỗ kết quả kiểm lại khác số con báo.

## Luật
- Không gửi cho agent này dữ liệu hay kết luận của agent khác.

## Kết quả
- Báo cáo FleetAssessment: scope, mốc t, observed_metric (tử số, mẫu số, công thức, `sim_now`/`data_as_of`), cause_breakdown, primary_cause, evidence (cite nguồn con: `sandbox:` và kết quả export), limitations, status.
- Khuyến nghị (FleetRecommendation hoặc phần đề xuất của báo cáo): mỗi nguyên nhân chính có ít nhất một hành động cụ thể làm được trong ca — đối tượng (xe/nhóm xe/trạm/điểm, số lượng từ phân rã), việc làm, bộ phận thực hiện, điều kiện hoặc ngưỡng kích hoạt, kết quả kỳ vọng lên KPI. "Chờ thêm dữ liệu" chỉ khi nguyên nhân chính chưa xác định; khi đó nêu dữ liệu còn thiếu, cách lấy và hành động tạm trong lúc chờ.
