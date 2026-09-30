<!-- Từ điển dữ liệu miền kpi (A05) của DB mock đội xe fleet_mock (Spec 028), soạn từ chú thích cột của
tools/fleet_db/schema/001_schema.sql (team AI). Dữ liệu tổng hợp. Bản nháp để team AI tinh chỉnh. -->

# Từ điển dữ liệu — bảng KPI chung (tool export_kpi)

`kpi_snapshot` (view `api_shared.kpi_snapshot`): job KPI ghi lúc 06:00, 14:00, 22:00 (giờ Việt Nam), cấp điểm và cấp khu
vực. Chỉ snapshot có `ts` ≤ `sim_now` được trả. Bắt buộc khung thời gian (`ts`). Tỷ lệ theo % (0–100).

| Cột | Ý nghĩa |
| --- | --- |
| ts | Mốc snapshot (ISO giờ VN) |
| pham_vi | diem \| khu_vuc — luôn lọc theo pham_vi trước khi so sánh |
| scope_id | Mã điểm khi pham_vi = diem; mã khu vực khi pham_vi = khu_vuc |
| ca | Ca gắn với snapshot. Dữ liệu mock hiện có: 06:00 ghi `dem`, 14:00 ghi `sang`, 22:00 ghi `chieu` (ca vừa kết thúc) — team AI xác nhận quy ước |
| kpi | ty_le_san_sang, so_xe_cho_phu_tung, so_xe_cho_sac, ty_le_dap_ung_nhu_cau, so_xe_khoa_phap_ly |
| gia_tri | Giá trị KPI |

Cấp khu vực đã tính sẵn trong bảng (không tự cộng/trung bình từ cấp điểm). Không có dữ liệu xe, trạm hay nhu cầu ở miền
này.
