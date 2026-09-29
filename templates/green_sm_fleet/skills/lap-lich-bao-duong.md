---
skill_id: lap-lich-bao-duong
name: Lập lịch bảo dưỡng phù hợp nhu cầu
description: >-
  Dùng khi quản lý yêu cầu đề xuất lịch bảo dưỡng/đăng kiểm cho các xe đến hạn trong một giai đoạn (ví dụ trùng dịp nhu
  cầu tăng). Theo playbook câu hỏi chuẩn loại 2 (lap_lich_bao_duong) của team AI; kết thúc bằng phê duyệt của quản lý.
required_tools: [run_scenario]
---

1. Xác định scope (toàn đội hoặc khu vực) và window (từ hôm nay đến hết giai đoạn cần xét, tối đa 14 ngày). Thiếu thì
   hỏi lại requester.
2. Giao việc song song trước khi mô phỏng:
   - gsm-tinh-trang-xe → get_maintenance_snapshot(scope, window): xe đến hạn bảo dưỡng/đăng kiểm, năng lực xưởng theo
     ngày, xe có thể dời (max_defer_days), xe đang nằm xưởng.
   - gsm-nhu-cau-khu-vuc → get_regional_demand(areas, window): xe cần theo điểm × ca đã áp hệ số ngày lễ/sự kiện.
   - gsm-ha-tang-sac → get_charging_snapshot(stations, window): năng lực trạm theo giờ, cổng lỗi.
3. Lập 2–3 phương án (plan_id, version = 1). Mỗi phương án là danh sách hành động {vehicle_id, action (bao_duong |
   dang_kiem | dieu_chuyen), ngay, xuong_id hoặc diem_id}. Gọi run_scenario với CHỈ phương án (options là chuỗi JSON);
   không chép số liệu vào tham số.
4. Đọc ScenarioComparison: baseline, thiếu xe theo điểm × ca (so với baseline), quá tải xưởng, hàng chờ sạc dự báo, vi
   phạm ràng buộc cứng, điểm, hạng, recommended_option.
5. Vòng điều chỉnh: nếu có thiếu xe do phương án, quá tải xưởng hoặc nghẽn sạc, giao lại agent liên quan để hỏi ràng buộc
   nào nới được, lập version mới và mô phỏng lại. Dừng khi có phương án đạt tiêu chí hoặc hết so_vong_dieu_chinh_toi_da
   (trong kết quả run_scenario / tham số mô phỏng). Hết vòng mà chưa khả thi → trình các phương án tốt nhất hiện có kèm
   vi phạm.
6. Vòng xác nhận trước khi trình: giao song song phần phương án liên quan:
   - gsm-tinh-trang-xe → validate_plan_vehicle (danh sách hành động).
   - gsm-ha-tang-sac → validate_plan_charging (tải sạc thêm theo trạm/khu vực × ngày × ca; không gửi danh sách xe/SoC).
   - gsm-nhu-cau-khu-vuc → validate_plan_demand (số xe rút và số xe còn lại theo điểm × ngày × ca, lấy từ run_scenario).
   Có VETO → quay lại bước 5.
7. Trình bằng effect trinh_phuong_an (FleetRecommendation): phương án đề xuất, phương án bị loại kèm lý do, ràng buộc từ
   agent (verdict + lý do), tác động dự kiến, giả định, rủi ro. Quyết định thuộc quản lý.
