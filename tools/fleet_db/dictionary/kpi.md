<!-- Từ điển dữ liệu miền kpi (A05) của DB mock đội xe fleet_mock (Spec 028, bộ sinh v3 — Spec 035), soạn từ
tools/fleet_db/schema/001_schema.sql. Dữ liệu tổng hợp. Bản nháp để team AI tinh chỉnh. -->

# Từ điển dữ liệu — bảng KPI chung (tool fleet_export_kpi)

Quy ước tính toán (ca, ngưỡng, trạng thái sẵn sàng, phút miễn trừ…) nằm ở `quy_uoc` của kết quả describe, không lặp lại trong skill.

`kpi_snapshot` (view `api_noti_bot.kpi_snapshot`): snapshot đầu mỗi ca lúc 06:00, 14:00 và 22:00 (giờ Việt Nam) mỗi ngày,
cấp điểm và cấp khu vực. Chỉ snapshot có `ts` ≤ `sim_now` được trả. Bắt buộc khung thời gian (`ts`). Tỷ lệ theo % (0–100).

| Cột | Ý nghĩa |
| --- | --- |
| ts | Mốc snapshot (ISO giờ VN) |
| pham_vi | diem \| khu_vuc — luôn lọc theo pham_vi trước khi so sánh |
| scope_id | Mã điểm khi pham_vi = diem; mã khu vực khi pham_vi = khu_vuc |
| ca | Ca bắt đầu tại snapshot: sang (06:00), chieu (14:00), dem (22:00) |
| kpi | ty_le_san_sang, so_xe_san_sang, so_xe_sua_chua, so_xe_cho_phu_tung, so_xe_bao_duong, so_xe_cho_sac, so_xe_khoa_phap_ly, ty_le_dap_ung_nhu_cau |
| gia_tri | Giá trị KPI. Số xe theo trạng thái tại mốc snapshot; ty_le_dap_ung_nhu_cau là của ca vừa kết thúc |

Nhãn cho người đọc: ty_le_san_sang = tỷ lệ sẵn sàng, so_xe_san_sang = số xe sẵn sàng, so_xe_sua_chua = số xe sửa chữa,
so_xe_cho_phu_tung = số xe chờ phụ tùng, so_xe_bao_duong = số xe bảo dưỡng, so_xe_cho_sac = số xe chờ sạc,
so_xe_khoa_phap_ly = số xe khóa pháp lý, ty_le_dap_ung_nhu_cau = tỷ lệ đáp ứng nhu cầu; ca sang/chieu/dem = ca sáng/chiều/
đêm.

Cấp khu vực đã tính sẵn trong bảng (không tự cộng/trung bình từ cấp điểm). Quy tắc cảnh báo (R01–R08: ngưỡng, chiều,
biên độ, mức độ, nhắc lại sau số ca) là Google Sheet `raw__quy_tac_canh_bao` trên Drive, không qua fleet-db. Không có dữ
liệu xe, trạm hay nhu cầu ở miền này.
