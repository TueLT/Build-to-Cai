# Quy định vận hành trạm sạc

## 1\. Phí đỗ quá giờ (research, áp dụng tại trạm V-Green từ 26/8/2025)

- Miễn phí 10 phút sau khi phiên sạc kết thúc.  
- Sau 10 phút: 1.000 đồng/phút.  
- Công thức trong mock: phut\_do\_qua\_gio \= max(0, (ts\_roi\_tram − ts\_ket\_thuc) − 10 phút).  
- Trạm depot (ST03) không tính phí đỗ quá giờ.

## 2\. Giờ hoạt động

Theo cột gio\_mo, gio\_dong trong sheet tram\_sac. Trạm V-Green hoạt động 24/7; depot Hà Đông 05:00–23:00.

## 3\. Trạng thái cổng

- Cổng không có dòng nào trong cong\_sac\_status\_log được coi là hoat\_dong từ đầu kỳ dữ liệu.  
- Trạng thái của một cổng tại thời điểm t \= dòng log gần nhất có ts ≤ t.  
- Cổng loi hoặc bao\_tri không được tính vào năng lực.

## 4\. Các chỉ số tính từ phiên sạc

- phut\_cho \= ts\_bat\_dau − ts\_den  
- phut\_sac \= ts\_ket\_thuc − ts\_bat\_dau  
- ty\_le\_lap\_day theo giờ \= số phút cổng có xe sạc / (số cổng hoạt động × 60), tính theo %

## 5\. Phạm vi của HA\_TANG\_SAC

Agent này chỉ trả lời phía cung (trạm, cổng, công suất, thời gian chờ). Không nhận và không suy luận về mức pin của xe. Cột vehicle\_id trong phien\_sac chỉ dùng để tham chiếu.

Nguồn: [https://www.dnse.com.vn/senses/tin-tuc/v-green-thong-bao-dieu-chinh-thoi-gian-tinh-phi-do-qua-gio-voi-tai-xe-xanh-sm-tai-tram-sac-xe-dien-vinfast-35117565](https://www.dnse.com.vn/senses/tin-tuc/v-green-thong-bao-dieu-chinh-thoi-gian-tinh-phi-do-qua-gio-voi-tai-xe-xanh-sm-tai-tram-sac-xe-dien-vinfast-35117565)