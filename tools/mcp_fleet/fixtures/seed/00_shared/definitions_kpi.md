# Định nghĩa KPI (đã chốt)

Mọi tỷ lệ lưu theo % (0–100), làm tròn đến số nguyên.

## Tỷ lệ sẵn sàng (ty\_le\_san\_sang)

ty\_le\_san\_sang \= (SAN\_SANG \+ DANG\_CHAY \+ DANG\_SAC) / (tổng số xe − NGUNG\_KHAI\_THAC) × 100

- Đo tại thời điểm đầu mỗi ca: sáng 06:00, chiều 14:00, đêm 22:00.  
- Tính theo điểm quản lý của xe (vehicle\_master.diem\_goc\_id).  
- CHO\_SAC không được tính là sẵn sàng, để tắc nghẽn hạ tầng sạc hiện ra trong số liệu.

## Tỷ lệ đáp ứng nhu cầu (ty\_le\_dap\_ung\_nhu\_cau) — đề xuất

ty\_le\_dap\_ung\_nhu\_cau \= số chuyến thực hiện / (số chuyến thực hiện \+ số yêu cầu thất bại) × 100

## Xe sẵn sàng khác xe khai thác được

Một xe sẵn sàng nhưng không có tài xế thì không tạo ra chuyến. Vì vậy tỷ lệ sẵn sàng cao nhưng tỷ lệ đáp ứng thấp là tín hiệu thiếu tài xế (dữ liệu của NHU\_CAU\_KHU\_VUC), không phải thiếu xe.

## Các KPI số lượng

- so\_xe\_cho\_phu\_tung: số xe ở trạng thái SUA\_CHUA, trạng thái con cho\_phu\_tung.  
- so\_xe\_cho\_sac: số xe ở trạng thái CHO\_SAC.  
- so\_xe\_sua\_chua, so\_xe\_bao\_duong, so\_xe\_khoa\_phap\_ly, so\_xe\_san\_sang: đếm theo trạng thái tương ứng.

## Nguồn tính

kpi\_snapshot do job tính KPI (code tất định) sinh ra từ vehicle\_status\_log và summary cung–cầu. Không agent nào ghi vào kpi\_snapshot.