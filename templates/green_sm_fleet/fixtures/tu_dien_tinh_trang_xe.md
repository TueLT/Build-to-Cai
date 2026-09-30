<!-- Từ điển dữ liệu miền tình trạng xe (A02) của DB mock đội xe fleet_mock (Spec 028), soạn từ chú thích cột của
tools/fleet_db/schema/001_schema.sql (team AI) và quy tắc nhả dữ liệu của connector fleet-db. Dữ liệu tổng hợp. Bản nháp
để team AI tinh chỉnh; tool describe_tinh_trang_xe trả cùng thông tin từ DB lúc chạy. -->

# Từ điển dữ liệu — miền tình trạng xe (tool export_tinh_trang_xe)

Quy ước chung: thời gian lưu `timestamptz`, xuất CSV dạng ISO giờ Việt Nam (`YYYY-MM-DDTHH:MM:SS+07:00`); ngày, giờ,
ca hiểu theo giờ Việt Nam. `sim_now` = giờ của đồng hồ mô phỏng; view chỉ trả dữ liệu hệ thống đã biết tới `sim_now`.
Ô trống = không có giá trị / chưa biết (không phải 0). Chỉ có taxi điện.

| View | Cột thời gian (lọc) | Bắt buộc khung | Nhả dữ liệu | Nội dung |
| --- | --- | --- | --- | --- |
| vehicle_master | — | không | tĩnh | 1 dòng = 1 xe (400 taxi) |
| thong_so_model | — | không | tĩnh | 1 dòng = 1 model |
| lich_bao_duong | — | không | tĩnh | 1 dòng = 1 model × hạng mục bảo dưỡng |
| nang_luc_xuong | — | không | tĩnh | 1 dòng = 1 xưởng |
| vehicle_status_log | ts | có | available_at ≤ sim_now | 1 dòng = 1 lần đổi trạng thái |
| vehicle_live_snapshot | ts | có | available_at ≤ sim_now | telematics mỗi giờ, 1 dòng = 1 xe × 1 giờ |
| lenh_sua_chua | ts_vao | không | phiên bản mới nhất ≤ sim_now | 1 dòng = 1 lệnh (bản mới nhất) |
| ton_kho_phu_tung | cap_nhat_luc | không | phiên bản mới nhất ≤ sim_now | 1 dòng = 1 mã phụ tùng |
| ho_so_phap_ly | cap_nhat_luc | không | phiên bản mới nhất ≤ sim_now | 1 dòng = 1 xe (hồ sơ mới nhất) |

## Cột

- **vehicle_master**: `vehicle_id`; `loai_xe` (luôn taxi); `model`; `diem_goc_id` (điểm vận hành gốc — dùng tính KPI theo
  điểm); `ngay_khai_thac` (ngày đưa vào khai thác; mốc bảo dưỡng theo ngày khi xe chưa có lệnh bảo dưỡng).
- **thong_so_model**: `model`; `tam_hoat_dong_km` (tầm hoạt động khi đầy pin); `phut_sac_10_70` (phút sạc nhanh 10→70%);
  `nguon_thong_so` (research | gia_dinh).
- **lich_bao_duong**: `model` (hoặc ALL); `hang_muc`; `loai` (theo_hang | kiem_tra_noi_bo | dang_kiem); `chu_ky_km`,
  `chu_ky_ngay` (mốc nào đến trước thì làm; đăng kiểm lấy hạn từ ho_so_phap_ly); `gio_xu_ly` (giờ nằm xưởng); `mo_ta`.
- **nang_luc_xuong**: `xuong_id`; `khu_vuc_id`; `so_khoang` (xe nằm xưởng cùng lúc); `cong_suat_xe_ngay` (xe nhận mỗi
  ngày); `gio_mo`, `gio_dong`; `ngay_lam_viec` (ISO 1 = thứ Hai … 7 = Chủ nhật, dạng `{1,2,…}`).
- **vehicle_status_log**: `event_id`; `vehicle_id`; `ts` (lúc đổi trạng thái); `trang_thai` (9 trạng thái: NGUNG_KHAI_THAC,
  KHOA_PHAP_LY, SUA_CHUA, BAO_DUONG, CHO_SAC, DANG_SAC, DIEU_CHUYEN, SAN_SANG, DANG_CHAY); `trang_thai_con` (chỉ với
  SUA_CHUA: cho_chan_doan, cho_phu_tung, dang_sua, cho_ban_giao; với KHOA_PHAP_LY: het_dang_kiem, het_bao_hiem,
  het_phu_hieu); `diem_id` (điểm quản lý của xe lúc đổi trạng thái). Nguồn trạng thái xe duy nhất. Dòng đến trễ
  (available_at > ts) chỉ hiện khi tới available_at.
- **vehicle_live_snapshot**: `vehicle_id`; `ts` (mỗi giờ); `diem_id_gan_nhat` (vị trí ở mức điểm); `soc_pct` (mức pin %,
  trống = thiếu dữ liệu); `odo_km` (luôn tăng). Không có trạng thái.
- **lenh_sua_chua**: `wo_id`; `vehicle_id` (có thể không tồn tại trong vehicle_master — lỗi dữ liệu, báo trong hạn chế);
  `loai` (dinh_ky_km | kiem_tra_2_tuan | sua_chua); `xuong_id`; `ts_vao`; `trang_thai_con` (cho_chan_doan | cho_phu_tung |
  dang_sua | cho_ban_giao | hoan_thanh); `ma_phu_tung` (khi chờ phụ tùng); `ngay_du_kien_xong`; `ts_hoan_thanh` (chỉ khi
  hoan_thanh); `mo_ta` (chỉ để hiển thị); `cap_nhat_luc` (lúc hệ thống biết phiên bản này).
- **ton_kho_phu_tung**: `ma_phu_tung`; `ten`; `ton_kho`; `lead_time_ngay` (ngày chờ hàng về); `cap_nhat_luc`.
- **ho_so_phap_ly**: `vehicle_id`; `han_dang_kiem`; `han_bh_tnds`; `han_phu_hieu`; `cap_nhat_luc`. Hạn trước ngày đang
  xét → xe bị khóa pháp lý.

## Thời điểm công bố

Log và telematics công bố ngay lúc xảy ra (trừ lỗi dữ liệu trễ cài sẵn). Mỗi lần đổi trạng thái lệnh sửa chữa, tồn kho
hoặc gia hạn hồ sơ thêm một phiên bản; view lấy phiên bản mới nhất đã công bố. KPI chung nằm ở miền kpi (không thuộc
miền này).
