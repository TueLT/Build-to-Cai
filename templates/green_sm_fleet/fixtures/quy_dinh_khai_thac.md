<!-- Bản chụp từ mock data Green SM (tinh_trang_xe/rules_quy_dinh_khai_thac.md trên Drive); dữ liệu tổng hợp. Cập nhật tay khi tài liệu gốc đổi. -->

# Quy định khai thác xe (giả định — cần xác nhận với Green SM)

## 1. Mức pin khi vào ca

- Taxi: SoC tối thiểu 80% khi giao ca.  
- Xe máy điện: SoC tối thiểu 70% khi giao ca.  
- Bắt buộc đi sạc khi SoC dưới 25%.  
- Xe có SoC dưới 30% đầu ca được đếm vào so_xe_soc_duoi_30.

## 2. Lịch bảo dưỡng

Hai quy tắc tách riêng (xem sheet rules_lich_bao_duong):

- Bảo dưỡng theo hãng: theo km hoặc tháng, mốc nào đến trước.  
- Kiểm tra nội bộ định kỳ 14 ngày: áp dụng cho mọi model. Trong bản seed chỉ có lịch sử kiểm tra của một số xe (V002, V012, V019).

Xe được tính "đến hạn trong N ngày" khi quãng đường còn lại tới mốc km chia cho km trung bình/ngày của xe (hoặc số ngày tới hạn kiểm tra nội bộ) nhỏ hơn hoặc bằng N.

## 3. Checklist trước ca

1. Đèn cảnh báo trên táp-lô (phanh, ABS, pin, túi khí).  
2. Lốp và áp suất lốp.  
3. Phanh, đèn, còi, gạt mưa.  
4. Nội thất sạch, điều hòa hoạt động.  
5. Camera ghi hình người lái và thiết bị giám sát hành trình hoạt động (taxi).  
6. Giấy tờ còn hạn: đăng kiểm, bảo hiểm, phù hiệu.

Mức độ phát hiện: khong / nhe (vẫn giao xe, ghi chú) / can_sua (lập lệnh sửa, giao xe nếu an toàn) / cam_chay (không giao xe).
