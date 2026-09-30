---
skill_id: phan-tich-nguyen-nhan
name: Phân tích nguyên nhân KPI đội xe
description: >-
  Dùng khi quản lý hỏi vì sao một KPI (tỷ lệ sẵn sàng, số xe chờ sạc, tỷ lệ đáp ứng nhu cầu...) xấu đi ở một điểm/khu
  vực, thường sau cảnh báo đầu ca. Theo playbook câu hỏi chuẩn loại 1 (phan_tich_nguyen_nhan) của team AI; bản nháp
  theo mô hình export dữ liệu + sandbox (Spec 028).
required_tools: []
---

1. Xác định phạm vi (điểm/khu vực trong cảnh báo hoặc câu hỏi), mốc t (đầu ca của cảnh báo, giờ VN) và KPI bị ảnh
   hưởng. Thiếu mốc hoặc phạm vi mà câu hỏi không cho suy ra được thì hỏi lại requester. Cùng một yêu cầu dùng cùng
   một mốc t cho mọi agent.
2. Giao việc song song (objective nêu phạm vi, mốc t, chỉ số cần và yêu cầu trả tử số, mẫu số, công thức, `sim_now`,
   `data_as_of`):
   - gsm-tinh-trang-xe: tỷ lệ sẵn sàng tại t, phân rã nguyên nhân xe chưa sẵn sàng (tổng 100%), khóa pháp lý, xe
     thiếu/trễ dữ liệu.
   - gsm-ha-tang-sac: trạm của khu vực, khung khoảng 2 giờ trước t: cổng hoạt động/lỗi, chờ TB và P90, giờ nghẽn.
   - gsm-nhu-cau-khu-vuc (khi KPI là đáp ứng nhu cầu, hoặc sẵn sàng cao mà vẫn có yêu cầu thất bại): ca của t và ca
     trước: tỷ lệ đáp ứng (tử số, mẫu số, số giờ đã có số thực tế), tài xế đăng ký/thực tế, xe cần sau hệ số.
   Không gửi cho agent này dữ liệu hay kết luận của agent khác.
3. Đối chiếu kết quả con:
   - Nguyên nhân chính là nhóm chiếm tỷ trọng lớn nhất trong phân rã (tổng 100%). Tỷ trọng không cộng thành 100% hoặc
     tử số/mẫu số không khớp tỷ lệ → hỏi lại agent đó, không tự sửa.
   - Xét mọi nguồn trước khi kết luận: trạng thái xe, hạ tầng sạc (phía cung) và cung–cầu/tài xế. "Xe sẵn sàng" khác
     "xe khai thác được".
   - Nguồn nào không giải thích được số liệu thì nêu là giả thuyết đã loại kèm lý do; nguồn thiếu dữ liệu hoặc
     `truncated` thì nêu phần chưa xác minh.
   - Kết quả các agent mâu thuẫn nhau hoặc với KPI trong cảnh báo → nêu mâu thuẫn và số liệu hai bên, không tự chọn.
   - `code_sandbox` của bạn để cộng/so sánh các số con đã trả (ví dụ gộp nhiều điểm từ tử số, mẫu số) và để kiểm lại
     số của con trên file con đã export khi nghi ngờ (ngày/điểm lệch objective, số mâu thuẫn); ghi rõ chỗ kết quả kiểm
     lại khác số con báo.
4. Báo cáo FleetAssessment: scope, mốc t, observed_metric (tử số, mẫu số, công thức, `sim_now`/`data_as_of`),
   cause_breakdown, primary_cause, evidence (cite nguồn con: `sandbox:` và kết quả export), limitations, status. Số tính
   trong sandbox là phân tích thăm dò: nói rõ, và không coi là số chính thức khi thiếu dữ liệu.
5. Không tuyên bố đã thực thi thay đổi nào trong vận hành thật.
