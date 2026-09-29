<!-- Bản chụp từ mock data Green SM (ha_tang_sac/rules_quy_dinh_tram.md trên Drive); dữ liệu tổng hợp. Cập nhật tay khi tài liệu gốc đổi. -->

# Quy định vận hành trạm sạc

## 1. Phí đỗ quá giờ (research, áp dụng tại trạm V-Green từ 26/8/2025)

- Miễn phí 10 phút sau khi phiên sạc kết thúc.  
- Sau 10 phút: 1.000 đồng/phút.  
- Công thức trong mock: phut_do_qua_gio = max(0, (ts_roi_tram − ts_ket_thuc) − 10 phút).  
- Trạm depot (ST03) không tính phí đỗ quá giờ.

## 2. Giờ hoạt động

Theo cột gio_mo, gio_dong trong sheet tram_sac. Trạm V-Green hoạt động 24/7; depot Hà Đông 05:00–23:00.

## 3. Trạng thái cổng

- Cổng không có dòng nào trong cong_sac_status_log được coi là hoat_dong từ đầu kỳ dữ liệu.  
- Trạng thái của một cổng tại thời điểm t = dòng log gần nhất có ts ≤ t.  
- Cổng loi hoặc bao_tri không được tính vào năng lực.

## 4. Các chỉ số tính từ phiên sạc

- phut_cho = ts_bat_dau − ts_den  
- phut_sac = ts_ket_thuc − ts_bat_dau  
- ty_le_lap_day theo giờ = số phút cổng có xe sạc / (số cổng hoạt động × 60), tính theo %

## 5. Phạm vi của HA_TANG_SAC

Agent này chỉ trả lời phía cung (trạm, cổng, công suất, thời gian chờ). Không nhận và không suy luận về mức pin của xe. Cột vehicle_id trong phien_sac chỉ dùng để tham chiếu.

Nguồn: [https://www.dnse.com.vn/senses/tin-tuc/v-green-thong-bao-dieu-chinh-thoi-gian-tinh-phi-do-qua-gio-voi-tai-xe-xanh-sm-tai-tram-sac-xe-dien-vinfast-35117565](https://www.dnse.com.vn/senses/tin-tuc/v-green-thong-bao-dieu-chinh-thoi-gian-tinh-phi-do-qua-gio-voi-tai-xe-xanh-sm-tai-tram-sac-xe-dien-vinfast-35117565)
