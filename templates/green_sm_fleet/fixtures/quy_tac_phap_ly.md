<!-- Bản chụp từ mock data Green SM (tinh_trang_xe/rules_phap_ly.md trên Drive); dữ liệu tổng hợp. Cập nhật tay khi tài liệu gốc đổi. -->

# Quy tắc pháp lý phương tiện (research — cần đọc văn bản gốc trước khi dùng làm quy tắc chính thức)

## 1. Chu kỳ kiểm định (Thông tư 47/2024/TT-BGTVT, hiệu lực từ 01/01/2025)

Áp dụng cho ô tô chở người đến 8 chỗ có kinh doanh vận tải:

- Chu kỳ đầu tiên: 24 tháng.  
- Các chu kỳ sau: 12 tháng nếu xe sản xuất đến 5 năm; 6 tháng nếu xe sản xuất trên 5 năm.

Trong mock: xe máy điện để trống han_dang_kiem (không áp dụng kiểm định định kỳ trong phạm vi seed).

## 2. Điều kiện kinh doanh taxi (Nghị định 158/2024/NĐ-CP, thay Nghị định 10/2020)

- Taxi phải có phù hiệu "XE TAXI".  
- Xe kinh doanh vận tải phải lắp thiết bị giám sát hành trình và thiết bị ghi hình người lái.  
- Hạn phù hiệu trong mock là giả định.

## 3. Bảo hiểm bắt buộc (Nghị định 67/2023/NĐ-CP, đã sửa đổi bởi Nghị định 220/2026/NĐ-CP)

- Bảo hiểm bắt buộc trách nhiệm dân sự áp dụng cho cả ô tô và xe máy điện.  
- Cần rà bản sửa đổi năm 2026 trước khi chốt quy tắc.

## 4. Quy tắc khóa xe (đã chốt)

Xe có một trong các điều kiện sau chuyển sang KHOA_PHAP_LY (ưu tiên 2), bất kể tình trạng kỹ thuật:

- han_dang_kiem < ngày đánh giá → trạng thái con het_dang_kiem.  
- han_bh_tnds < ngày đánh giá → het_bao_hiem.  
- Taxi có han_phu_hieu < ngày đánh giá → het_phu_hieu.

Cảnh báo sớm: xe hết hạn đăng kiểm trong 30 ngày tới được đếm vào so_xe_het_han_dk_30d.

## 5. Nguồn

- [https://baochinhphu.vn/chu-ky-kiem-dinh-xe-co-gioi-ap-dung-tu-1-1-2025-102241218171445732.htm](https://baochinhphu.vn/chu-ky-kiem-dinh-xe-co-gioi-ap-dung-tu-1-1-2025-102241218171445732.htm)  
- [https://luatvietnam.vn/dau-tu/nghi-dinh-158-2024-nd-cp-cua-chinh-phu-quy-dinh-ve-hoat-dong-van-tai-duong-bo-381392-d1.html](https://luatvietnam.vn/dau-tu/nghi-dinh-158-2024-nd-cp-cua-chinh-phu-quy-dinh-ve-hoat-dong-van-tai-duong-bo-381392-d1.html)  
- [https://lsvn.vn/muc-phi-bao-hiem-bat-buoc-trach-nhiem-dan-su-cua-chu-xe-co-gioi-1694100134-a134944.html](https://lsvn.vn/muc-phi-bao-hiem-bat-buoc-trach-nhiem-dan-su-cua-chu-xe-co-gioi-1694100134-a134944.html)
