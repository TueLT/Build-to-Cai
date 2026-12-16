<!-- Từ điển dữ liệu miền tình trạng xe (A02) của DB mock đội xe fleet_mock (Spec 028, bộ sinh v3 — Spec 035), soạn từ
tools/fleet_db/schema/001_schema.sql và quy tắc nhả dữ liệu ở 011_platform_access.sql. Dữ liệu tổng hợp. Bản nháp để team
AI tinh chỉnh; tool fleet_describe_vehicles trả cùng thông tin từ DB lúc chạy. -->

# Từ điển dữ liệu — miền tình trạng xe (tool fleet_export_vehicles)

Quy ước tính toán (ca, ngưỡng, trạng thái sẵn sàng, phút miễn trừ…) nằm ở `quy_uoc` của kết quả describe, không lặp lại trong skill.

Quy ước chung: thời gian xuất CSV dạng ISO giờ Việt Nam (`YYYY-MM-DDTHH:MM:SS+07:00`); ngày, giờ, ca hiểu theo giờ Việt
Nam. `sim_now` = giờ của đồng hồ mô phỏng; view chỉ trả dữ liệu hệ thống đã biết tới `sim_now`. Ô trống = không có giá
trị / chưa biết (không phải 0). Chỉ có taxi điện.

Miền này chỉ có **dữ liệu động**. Danh mục ổn định liên quan là Google Sheet trên Drive (đọc bằng tool Drive, không qua
fleet-db): `raw__vehicle_master` (xe, điểm gốc, model), `raw__thong_so_model`, `raw__lich_bao_duong`,
`raw__nang_luc_xuong`, `raw__ho_so_phap_ly` (có cột `available_at`: chỉ dùng phiên bản có `available_at` ≤ `sim_now`),
`raw__geo` (điểm ↔ khu vực).

| View | Cột thời gian (lọc) | Bắt buộc khung | Nhả dữ liệu | Nội dung |
| --- | --- | --- | --- | --- |
| vehicle_status_log | ts | có | available_at ≤ sim_now | 1 dòng = 1 lần đổi trạng thái |
| vehicle_live_snapshot | ts | có | available_at ≤ sim_now | telematics, 1 dòng = 1 xe × 1 mốc (mỗi giờ) |
| bien_ban_giao_nhan | ts_du_kien | không | từ ts_du_kien; kết quả khi đã giao nhận | 1 dòng = 1 lần giao/nhận xe |
| lenh_sua_chua | ts_vao | không | phiên bản mới nhất ≤ sim_now | 1 dòng = 1 lệnh (bản mới nhất) |
| ton_kho_phu_tung | cap_nhat_luc | không | phiên bản mới nhất ≤ sim_now | 1 dòng = 1 mã phụ tùng |
| maintenance_due | as_of | không | as_of ≤ sim_now | 1 dòng = 1 xe × 1 hạng mục sắp đến hạn |
| vehicle_status_asof (view ảo) | ts (mốc = time_to) | chỉ time_to | như vehicle_status_log | 1 dòng = 1 xe: trạng thái tại mốc |

## Cột

- **vehicle_status_log**: `event_id`; `vehicle_id`; `ts` (lúc đổi trạng thái); `trang_thai` (SAN_SANG, DANG_CHAY, CHO_SAC,
  DANG_SAC, SUA_CHUA, KHOA_PHAP_LY…); `trang_thai_con` (SUA_CHUA: dang_sua, cho_phu_tung, cho_ban_giao; KHOA_PHAP_LY:
  het_dang_kiem; CHO_SAC: xep_hang); `diem_id` (điểm của xe lúc đổi trạng thái). Nguồn trạng thái xe. Dòng đến trễ
  (available_at > ts) chỉ hiện khi tới available_at.
- **vehicle_status_asof** (view ảo của server, không phải bảng): cùng cột với vehicle_status_log; mỗi xe một dòng = lần đổi trạng thái gần nhất có `ts` ≤ mốc `time_to`, xét **toàn lịch sử** (xe đổi trạng thái lần cuối từ nhiều ngày trước vẫn có), chỉ trong dữ liệu đã biết tới `sim_now`. `ts` = lúc bắt đầu trạng thái đang có tại mốc. `filters` lọc trên trạng thái tại mốc. Dùng cho "trạng thái/số xe/tỷ lệ sẵn sàng tại mốc t"; dựng lại từ log trong một khung ngắn sẽ mất xe. File export có thêm cột `as_of` = mốc đã áp (sau khi kẹp theo `sim_now`) ở mọi dòng; view có khung thời gian có thêm cột `time_from`, `time_to` = khung đã áp — dùng các cột này (hoặc args/meta của file) để biết file thuộc mốc nào.
- **vehicle_live_snapshot**: `vehicle_id`; `ts`; `diem_id_gan_nhat` (vị trí ở mức điểm); `soc_pct` (mức pin %, trống =
  thiếu dữ liệu); `odo_km`. Không có trạng thái.
- **bien_ban_giao_nhan**: `handover_id`; `vehicle_id`; `diem_id`; `ca`; `loai` (giao | nhan); `ts_du_kien`; `ts_thuc_te`
  (trống = chưa giao nhận); `checklist_dat` (true/false); `loi_phat_hien`.
- **lenh_sua_chua**: `wo_id`; `vehicle_id`; `loai` (kiem_tra_2_tuan | sua_chua); `xuong_id`; `ts_vao`; `trang_thai_con`
  (dang_sua | cho_phu_tung | cho_ban_giao | hoan_thanh); `ma_phu_tung` (khi chờ phụ tùng); `ts_du_kien_xong`;
  `ts_hoan_thanh` (chỉ khi hoan_thanh); `mo_ta` (chỉ để hiển thị); `cap_nhat_luc` (lúc hệ thống biết phiên bản này).
- **ton_kho_phu_tung**: `ma_phu_tung`; `ten`; `model_ap_dung` (ALL = mọi model); `ton_kho`; `muc_toi_thieu`;
  `lead_time_ngay` (ngày chờ hàng về); `cap_nhat_luc`.
- **maintenance_due** (bảng tính sẵn): `vehicle_id`; `as_of` (mốc tính); `hang_muc` (bao_duong_dinh_ky | dang_kiem);
  `due_at` (hạn); `latest_start` (muộn nhất phải vào xưởng); `duration_hours`; `xuong_id`; `can_defer` (dời được hay không).

## Nhãn cho người đọc

Câu trả lời cho người dùng ghi nhãn, không ghi mã (report giữ mã kèm nhãn). Trạng thái phụ ghi sau dấu "–", ví dụ
"Sửa chữa – chờ phụ tùng".

| Mã | Nhãn |
| --- | --- |
| SAN_SANG / DANG_CHAY / DANG_SAC | Sẵn sàng / Đang chạy / Đang sạc |
| CHO_SAC (xep_hang) | Chờ sạc (đang xếp hàng) |
| SUA_CHUA | Sửa chữa: cho_chan_doan = chờ chẩn đoán, dang_sua = đang sửa, cho_phu_tung = chờ phụ tùng, cho_ban_giao = chờ bàn giao, hoan_thanh = đã xong |
| BAO_DUONG | Bảo dưỡng |
| KHOA_PHAP_LY | Khóa pháp lý: het_dang_kiem = hết hạn đăng kiểm, het_bao_hiem = hết hạn bảo hiểm, het_phu_hieu = hết hạn phù hiệu |
| DIEU_CHUYEN / NGUNG_KHAI_THAC | Đang điều chuyển / Ngừng khai thác |
| kiem_tra_2_tuan / sua_chua (loại lệnh) | Kiểm tra định kỳ 2 tuần / Sửa chữa |
| bao_duong_dinh_ky / dang_kiem (hạng mục) | Bảo dưỡng định kỳ / Đăng kiểm |

## Thời điểm công bố

Log và telematics công bố ngay lúc xảy ra (trừ lỗi dữ liệu trễ cài sẵn). Mỗi lần đổi trạng thái lệnh sửa chữa hoặc tồn
kho thêm một phiên bản; view lấy phiên bản mới nhất đã công bố. Bảng bảo dưỡng đến hạn công bố lúc `as_of`. KPI chung nằm
ở miền kpi (không thuộc miền này).
