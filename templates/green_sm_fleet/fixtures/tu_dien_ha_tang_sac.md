<!-- Từ điển dữ liệu miền hạ tầng sạc (A03) của DB mock đội xe fleet_mock (Spec 028), soạn từ chú thích cột của
tools/fleet_db/schema/001_schema.sql (team AI) và quy tắc nhả dữ liệu của connector fleet-db. Dữ liệu tổng hợp. Bản nháp
để team AI tinh chỉnh; tool describe_ha_tang_sac trả cùng thông tin từ DB lúc chạy. -->

# Từ điển dữ liệu — miền hạ tầng sạc (tool export_ha_tang_sac)

Quy ước chung: thời gian xuất CSV dạng ISO giờ Việt Nam; ngày/giờ theo giờ Việt Nam. View chỉ trả dữ liệu đã biết tới
`sim_now`. Ô trống = chưa biết. Miền này là phía cung: không có xe, không có mức pin.

| View | Cột thời gian (lọc) | Bắt buộc khung | Nhả dữ liệu | Nội dung |
| --- | --- | --- | --- | --- |
| tram_sac | — | không | tĩnh | 1 dòng = 1 trạm (8 trạm) |
| cong_sac | — | không | tĩnh | 1 dòng = 1 cổng sạc ô tô (khoảng 60) |
| cong_sac_status_log | ts | không | available_at ≤ sim_now | 1 dòng = 1 lần cổng đổi tình trạng |
| phien_sac | ts_den | có | xe đã đến (ts_den ≤ sim_now); mốc sau sim_now để trống | 1 dòng = 1 phiên sạc |
| summary_tram_theo_gio | ngay | có | chỉ giờ đã kết thúc | 1 dòng = 1 trạm × 1 giờ |

## Cột

- **tram_sac**: `station_id`; `ten`; `khu_vuc_id`; `gio_mo`, `gio_dong` (trạm 24/7: 00:00–24:00).
- **cong_sac**: `port_id`; `station_id`; `cong_suat_kw` (60 hoặc 120).
- **cong_sac_status_log**: `port_id`; `ts`; `trang_thai` (hoat_dong | loi). Cổng chưa có dòng nào = hoạt động. Chỉ ghi
  khi đổi tình trạng (không phải nhịp báo sống).
- **phien_sac**: `session_id`; `port_id`; `ts_den` (xe đến); `ts_bat_dau`; `ts_ket_thuc`; `ts_roi_tram`. Chờ =
  ts_bat_dau − ts_den; đỗ quá giờ = ts_roi_tram − ts_ket_thuc (miễn phí 10 phút). Phiên đang diễn ra có mốc sau
  `sim_now` để trống.
- **summary_tram_theo_gio** (job ghi mỗi giờ): `station_id`; `ngay`; `gio` (0–23); `so_cong_hoat_dong`; `ty_le_lap_day`
  (%, 0–100); `so_xe_cho`; `phut_cho_tb`. Thiếu dòng của giờ trước = trạm dữ liệu cũ (nhịp báo sống).

## Thời điểm công bố

Phiên sạc hiện khi xe đến trạm; mốc bắt đầu/kết thúc/rời trạm hiện khi tới mốc. Summary của giờ h ngày d hiện lúc
d h+1:00. Log cổng hiện lúc available_at.
