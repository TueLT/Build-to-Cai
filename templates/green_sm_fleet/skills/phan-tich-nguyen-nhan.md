---
skill_id: phan-tich-nguyen-nhan
name: Phân tích nguyên nhân KPI đội xe
description: >-
  Dùng khi quản lý hỏi vì sao một KPI (tỷ lệ sẵn sàng, số xe chờ sạc, tỷ lệ đáp ứng nhu cầu...) xấu đi ở một điểm/khu
  vực, thường sau cảnh báo đầu ca. Theo playbook câu hỏi chuẩn loại 1 (phan_tich_nguyen_nhan) của team AI.
required_tools: []
---

1. Xác định phạm vi (điểm/khu vực trong cảnh báo hoặc câu hỏi), mốc đầu ca của cảnh báo và KPI bị ảnh hưởng. Thiếu mốc
   hoặc phạm vi mà câu hỏi không cho suy ra được thì hỏi lại requester.
2. Giao việc song song:
   - gsm-tinh-trang-xe: get_vehicle_snapshot với scope = phạm vi, at = mốc đầu ca. Hỏi: xe chưa sẵn sàng là những xe
     nào, phân rã nguyên nhân theo trạng thái ưu tiên, pin, khóa pháp lý; dữ liệu nào thiếu/cũ.
   - gsm-ha-tang-sac: get_charging_snapshot với stations = trạm của khu vực, window = khoảng 2 giờ quanh mốc. Hỏi: cổng
     hoạt động/lỗi, thời gian chờ, giờ nghẽn.
   - gsm-nhu-cau-khu-vuc (khi KPI liên quan đáp ứng nhu cầu, hoặc tỷ lệ sẵn sàng cao mà vẫn có yêu cầu thất bại):
     get_regional_demand với areas = phạm vi, window = ca của cảnh báo. Hỏi: xe cần, tài xế, yêu cầu thất bại, tỷ lệ
     đáp ứng.
3. Đối chiếu các contract:
   - Nguyên nhân chính là nhóm chiếm tỷ trọng lớn nhất trong cause_breakdown; tỷ trọng đã phân bổ theo thứ tự ưu tiên
     nên tổng là 100%.
   - Xét mọi nguồn trước khi kết luận: trạng thái xe, hạ tầng sạc (phía cung) và cung–cầu/tài xế. "Xe sẵn sàng" khác
     "xe khai thác được" (định nghĩa KPI).
   - Nguồn nào không giải thích được số liệu thì nêu là giả thuyết đã loại kèm lý do; nguồn thiếu dữ liệu thì nêu phần
     chưa xác minh.
   - Nếu contract của các agent mâu thuẫn nhau hoặc với KPI trong cảnh báo, nêu mâu thuẫn và số liệu hai bên, không tự
     chọn một bên.
4. Báo cáo FleetAssessment: scope, observed_metric (tử số, mẫu số, data_as_of), cause_breakdown, primary_cause, evidence
   (cite source của contract), limitations (contract có status khác OK hoặc quality_flag khác ok), status.
5. Không tự tính số mới; không tuyên bố đã thực thi thay đổi nào trong vận hành thật.
