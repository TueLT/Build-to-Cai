<!-- Từ điển dữ liệu miền hạ tầng sạc (A03) của DB mock đội xe fleet_mock (Spec 028, bộ sinh v3 — Spec 035), soạn từ
tools/fleet_db/schema/001_schema.sql và quy tắc nhả dữ liệu ở 011_platform_access.sql. Dữ liệu tổng hợp. Bản nháp để team
AI tinh chỉnh; tool fleet_describe_charging trả cùng thông tin từ DB lúc chạy. -->

# Từ điển dữ liệu — miền hạ tầng sạc (tool fleet_export_charging)

Quy ước tính toán (ca, ngưỡng, trạng thái sẵn sàng, phút miễn trừ…) nằm ở `quy_uoc` của kết quả describe, không lặp lại trong skill.

Quy ước chung: thời gian xuất CSV dạng ISO giờ Việt Nam; ngày/giờ theo giờ Việt Nam. View chỉ trả dữ liệu đã biết tới
`sim_now`. Ô trống = chưa biết.

Miền này chỉ có **dữ liệu động**. Danh mục ổn định liên quan là Google Sheet trên Drive (đọc bằng tool Drive, không qua
fleet-db): `raw__tram_sac` (trạm, khu vực, giờ mở), `raw__cong_sac` (cổng, trạm, công suất), `raw__geo` (điểm ↔ khu vực).

| View | Cột thời gian (lọc) | Bắt buộc khung | Nhả dữ liệu | Nội dung |
| --- | --- | --- | --- | --- |
| cong_sac_status_log | ts | không | available_at ≤ sim_now | 1 dòng = 1 lần cổng đổi tình trạng |
| phien_sac | ts_den | có | xe đã đến (ts_den ≤ sim_now); mốc sau sim_now để trống | 1 dòng = 1 phiên sạc |
| summary_tram_theo_gio | ngay | có | chỉ giờ đã kết thúc | 1 dòng = 1 trạm × 1 giờ |
| planning_capacity | ngay | không | kế hoạch, luôn thấy | 1 dòng = 1 trạm × 1 giờ của các ngày tới |

## Cột

- **cong_sac_status_log**: `port_id`; `ts`; `trang_thai` (hoat_dong | loi). Cổng chưa có dòng nào = hoạt động. Chỉ ghi
  khi đổi tình trạng.
- **phien_sac**: `session_id`; `vehicle_id`; `station_id`; `port_id`; `ts_den` (xe đến); `ts_bat_dau`; `ts_ket_thuc`;
  `ts_roi_tram`; `kwh`. Chờ = ts_bat_dau − ts_den; đỗ quá giờ = ts_roi_tram − ts_ket_thuc. Phiên đang diễn ra có mốc sau
  `sim_now` (và `kwh` khi chưa kết thúc) để trống.
- **summary_tram_theo_gio**: `station_id`; `ngay`; `gio` (0–23); `so_cong_hoat_dong`; `ty_le_lap_day` (%, 0–100);
  `so_xe_cho`; `phut_cho_tb` (trống = không có phiên).
- **planning_capacity**: `station_id`; `ngay`; `gio`; `so_cong_san_sang`; `luot_den_nen` (lượt đến nền, chưa tính tải
  thêm của phương án); `phut_phuc_vu` (phút phục vụ một lượt).

## Thời điểm công bố

Phiên sạc hiện khi xe đến trạm; mốc bắt đầu/kết thúc/rời trạm hiện khi tới mốc. Summary của giờ h ngày d hiện lúc
d h+1:00. Log cổng hiện lúc available_at. Kế hoạch năng lực sạc biết trước.
