<!-- Bản chụp từ mock data Green SM (00_shared/definitions_kpi.md trên Drive); dữ liệu tổng hợp. Cập nhật tay khi tài liệu gốc đổi. -->

# Định nghĩa KPI (đã chốt)

Mọi tỷ lệ lưu theo % (0–100), làm tròn đến số nguyên.

## Tỷ lệ sẵn sàng (ty_le_san_sang)

ty_le_san_sang = (SAN_SANG + DANG_CHAY + DANG_SAC) / (tổng số xe − NGUNG_KHAI_THAC) × 100

- Đo tại thời điểm đầu mỗi ca: sáng 06:00, chiều 14:00, đêm 22:00.  
- Tính theo điểm quản lý của xe (vehicle_master.diem_goc_id).  
- CHO_SAC không được tính là sẵn sàng, để tắc nghẽn hạ tầng sạc hiện ra trong số liệu.

## Tỷ lệ đáp ứng nhu cầu (ty_le_dap_ung_nhu_cau) — đề xuất

ty_le_dap_ung_nhu_cau = số chuyến thực hiện / (số chuyến thực hiện + số yêu cầu thất bại) × 100

## Xe sẵn sàng khác xe khai thác được

Một xe sẵn sàng nhưng không có tài xế thì không tạo ra chuyến. Vì vậy tỷ lệ sẵn sàng cao nhưng tỷ lệ đáp ứng thấp là tín hiệu thiếu tài xế (dữ liệu của NHU_CAU_KHU_VUC), không phải thiếu xe.

## Các KPI số lượng

- so_xe_cho_phu_tung: số xe ở trạng thái SUA_CHUA, trạng thái con cho_phu_tung.  
- so_xe_cho_sac: số xe ở trạng thái CHO_SAC.  
- so_xe_sua_chua, so_xe_bao_duong, so_xe_khoa_phap_ly, so_xe_san_sang: đếm theo trạng thái tương ứng.

## Nguồn tính

kpi_snapshot do job tính KPI (code tất định) sinh ra từ vehicle_status_log và summary cung–cầu. Không agent nào ghi vào kpi_snapshot.
