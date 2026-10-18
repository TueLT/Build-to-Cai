---
skill_id: scheduling-maintenance
name: Scheduling maintenance
description: >-
  Dùng khi quản lý yêu cầu đề xuất lịch bảo dưỡng/đăng kiểm cho các xe đến hạn trong một giai đoạn (ví dụ trùng dịp nhu
  cầu tăng). Playbook loại 2 (lap_lich_bao_duong): lập 2–3 phương án, kết thúc bằng phê duyệt của quản lý.
required_tools: [sandbox_run]
---
# Lập lịch bảo dưỡng

Lập 2–3 phương án lịch, xác nhận với agent chuyên môn rồi trình quản lý.

## Cách làm
1. Xác định scope (toàn đội hoặc khu vực) và window (từ ngày hiện tại của dữ liệu — `sim_now` — đến hết giai đoạn, tối đa 14 ngày). Thiếu thì hỏi lại requester.
2. Giao việc song song trước khi lập phương án cho agent sở hữu từng miền trong danh sách agent được giao việc (chọn theo phần trách nhiệm; mỗi agent tính trong sandbox trên dữ liệu miền mình, trả bảng gọn + công thức + `sim_now`/`data_as_of`). Objective ghi mã phạm vi đã xác nhận (khu vực kèm danh sách điểm/trạm) để agent không phải tra lại danh mục:
   - Agent tình trạng xe: xe đến hạn trong window (bảng tính sẵn `maintenance_due`: hạn, muộn nhất phải vào xưởng, số giờ nằm xưởng, xưởng, dời được hay không; bổ sung từ Sheet lịch bảo dưỡng/hồ sơ pháp lý trên Drive khi cần), xe đang nằm xưởng (`lenh_sua_chua`), suất xưởng theo ngày (Sheet năng lực xưởng: ngày làm việc, `cong_suat_xe_ngay` trừ xe đang chiếm khoang), số ngày tối đa dời được mà không quá hạn.
   - Agent nhu cầu khu vực: xe cần theo điểm × ngày × ca (`so_xe_can` của các ngày dự báo), tối thiểu theo kế hoạch.
   - Agent hạ tầng sạc: năng lực sạc kế hoạch theo giờ (`planning_capacity`) và cổng lỗi trong window.
3. Lập 2–3 phương án (plan_id, version = 1): danh sách {vehicle_id, hành động (bao_duong | dang_kiem), ngày, xưởng}. Dùng `sandbox_run` của bạn để so sánh phương án trên bảng số các agent đã trả (được đọc file con đã export để kiểm lại khi cần):
   - thiếu xe theo điểm × ca = max(0, xe cần − (xe có − xe rút đi trong ca đó));
   - quá tải xưởng = số xe xếp vào ngày × xưởng vượt suất;
   - vi phạm ràng buộc cứng: xe quá hạn bảo dưỡng hoặc hết hạn đăng kiểm trong window mà không được xếp.

   Tham số giả định (km/ngày, số vòng điều chỉnh tối đa) lấy từ thư mục kế hoạch - phương án trên Drive: quy trình (corpus gsm-ke-hoach, tìm bằng knowledge_search và cite đoạn trích) và Sheet tham số / tiêu chí đánh giá nằm cạnh (tìm theo tên bằng drive_search, đọc bằng sheets_describe rồi sheets_read); nêu là giả định.

   Năng lực xưởng không đủ cho mọi hạng mục là trường hợp thường gặp, không phải lý do từ chối lập lịch: xếp trước mọi hạng mục không dời được (`can_defer = false`, ví dụ đăng kiểm) theo hạn muộn nhất phải vào xưởng; phần suất còn lại cho hạng mục dời được theo hạn gần nhất; hạng mục dời được còn lại đề xuất dời (ghi ngày dời tới và hạn mới nhất còn hợp lệ). Ghép xe → điểm bằng `diem_id` trong `vehicle_status_asof` tại `sim_now` (giao agent tình trạng xe nếu cần), không kết luận "chưa ghép được xe vào điểm" khi chưa hỏi.
4. Vòng điều chỉnh: có thiếu xe dưới tối thiểu, quá tải xưởng hoặc nghẽn sạc → giao lại agent liên quan hỏi ràng buộc nào nới được, lập version mới và so sánh lại. Dừng khi có phương án không vi phạm ràng buộc cứng hoặc hết số vòng tối đa; hết vòng mà chưa khả thi → vẫn trình phương án tốt nhất hiện có kèm vi phạm và việc cần quản lý quyết (ví dụ tăng suất xưởng, thuê ngoài); không kết thúc bằng "chưa thể lập lịch" khi dữ liệu đủ để xếp phần không dời được.
5. Vòng xác nhận trước khi trình: giao song song phần phương án liên quan để agent kiểm trên dữ liệu miền mình và trả OK / OK_WITH_NOTE / VETO kèm lý do:
   - Agent tình trạng xe: danh sách hành động (xe đang ở xưởng, suất xưởng, hạn bảo dưỡng/đăng kiểm).
   - Agent hạ tầng sạc: tải sạc thêm theo trạm/khu vực × ngày × ca (không gửi danh sách xe/SoC).
   - Agent nhu cầu khu vực: số xe rút và số xe còn lại theo điểm × ngày × ca.

   Có VETO → quay lại bước 4.

## Luật
- Quyết định thuộc quản lý; chỉ khi quản lý yêu cầu giao việc cho xưởng mới đề xuất effect task_assign.

## Kết quả
- Trả lời quản lý (FleetRecommendation trong câu trả lời cuối, theo cấu trúc "Câu trả lời cuối" trong chỉ dẫn của bạn): phương án đề xuất, phương án bị loại kèm lý do, ràng buộc từ agent (kết quả xác nhận + lý do), tác động dự kiến (công thức so sánh ở bước 3), giả định, rủi ro.
- Cite nguồn con (`sandbox:`, export) và lần chạy code so sánh của bạn.
