# Định nghĩa trạng thái xe (đã chốt)

Mỗi xe tại một thời điểm có đúng một trạng thái. Khi nhiều điều kiện cùng xảy ra, lấy trạng thái có thứ tự ưu tiên cao nhất (số nhỏ nhất). Nhờ vậy tổng tỷ trọng các nguyên nhân luôn bằng 100%.

| Ưu tiên | Trạng thái | Trạng thái con / ghi chú | Tính là sẵn sàng? |
| :---- | :---- | :---- | :---- |
| 1 | NGUNG\_KHAI\_THAC | Tai nạn chờ giám định, chờ thanh lý | Loại khỏi mẫu số |
| 2 | KHOA\_PHAP\_LY | het\_dang\_kiem, het\_bao\_hiem, het\_phu\_hieu | Không |
| 3 | SUA\_CHUA | cho\_chan\_doan, cho\_phu\_tung, dang\_sua, cho\_ban\_giao | Không |
| 4 | BAO\_DUONG | Bảo dưỡng theo km, hoặc kiểm tra nội bộ định kỳ | Không |
| 5 | CHO\_SAC | Đang xếp hàng tại trạm | Không |
| 6 | DANG\_SAC |  | Có |
| 7 | DIEU\_CHUYEN | Đang di chuyển giữa các điểm | Không |
| 8 | SAN\_SANG / DANG\_CHAY |  | Có |

Ghi chú:

- "Pin thấp" là thuộc tính của xe (soc\_pct), không phải trạng thái.  
- Xe mất kết nối hoặc dữ liệu quá hạn: trạng thái chưa rõ, không được mặc định là sẵn sàng.  
- Trong vehicle\_status\_log, cột diem\_id là điểm quản lý của xe (điểm gốc). Vị trí thực tế nằm ở vehicle\_live\_snapshot (diem\_id\_gan\_nhat).