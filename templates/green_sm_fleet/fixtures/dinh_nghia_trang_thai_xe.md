<!-- Bản chụp từ mock data Green SM (00_shared/definitions_trang_thai_xe.md trên Drive); dữ liệu tổng hợp. Cập nhật tay khi tài liệu gốc đổi. -->

# Định nghĩa trạng thái xe (đã chốt)

Mỗi xe tại một thời điểm có đúng một trạng thái. Khi nhiều điều kiện cùng xảy ra, lấy trạng thái có thứ tự ưu tiên cao nhất (số nhỏ nhất). Nhờ vậy tổng tỷ trọng các nguyên nhân luôn bằng 100%.

| Ưu tiên | Trạng thái | Trạng thái con / ghi chú | Tính là sẵn sàng? |
| :---- | :---- | :---- | :---- |
| 1 | NGUNG_KHAI_THAC | Tai nạn chờ giám định, chờ thanh lý | Loại khỏi mẫu số |
| 2 | KHOA_PHAP_LY | het_dang_kiem, het_bao_hiem, het_phu_hieu | Không |
| 3 | SUA_CHUA | cho_chan_doan, cho_phu_tung, dang_sua, cho_ban_giao | Không |
| 4 | BAO_DUONG | Bảo dưỡng theo km, hoặc kiểm tra nội bộ định kỳ | Không |
| 5 | CHO_SAC | Đang xếp hàng tại trạm | Không |
| 6 | DANG_SAC |  | Có |
| 7 | DIEU_CHUYEN | Đang di chuyển giữa các điểm | Không |
| 8 | SAN_SANG / DANG_CHAY |  | Có |

Ghi chú:

- "Pin thấp" là thuộc tính của xe (soc_pct), không phải trạng thái.  
- Xe mất kết nối hoặc dữ liệu quá hạn: trạng thái chưa rõ, không được mặc định là sẵn sàng.  
- Trong vehicle_status_log, cột diem_id là điểm quản lý của xe (điểm gốc). Vị trí thực tế nằm ở vehicle_live_snapshot (diem_id_gan_nhat).
