# Green SM Fleet Intelligence — mock data (bản seed)

Bộ dữ liệu này bám theo spec v3. Đây là **bản seed thu nhỏ**: đủ cấu trúc và đủ 4 kịch bản K1–K4 để dựng MCP server fleet, job KPI và eval. Bộ quy mô đầy đủ (12 điểm, 700 xe, 90 ngày) sẽ được sinh bằng script theo cùng schema.

## 1\. Phạm vi seed

- 1 vùng (HN), 3 khu vực (KV01 Cầu Giấy, KV02 Hà Đông, KV03 Long Biên), 6 điểm vận hành (D01–D06).  
- 24 xe: 16 taxi (VF e34, VF 5 Plus, VF 8, Limo Green) và 8 xe máy điện (model XM-E giả định).  
- 3 trạm sạc (ST01, ST02 V-Green; ST03 depot), 3 xưởng (X01, X02 nội bộ; X03 thuê ngoài).  
- Ngày phân tích: thứ Hai 28/12/2026. Snapshot đầu ca sáng 06:00 và đầu ca đêm 22:00. Dự báo nhu cầu cho 31/12/2026 (đêm giao thừa) và 01/01/2027 (Tết Dương lịch).

## 2\. Cấu trúc folder

| Folder | Agent | File |
| :---- | :---- | :---- |
| 00\_shared | Dùng chung | geo, calendar, kpi\_snapshot, definitions\_trang\_thai\_xe, definitions\_kpi |
| tinh\_trang\_xe | A02 | vehicle\_master, thong\_so\_model, vehicle\_status\_log, vehicle\_live\_snapshot, loi\_ky\_thuat, bien\_ban\_giao\_nhan, lenh\_sua\_chua, nang\_luc\_xuong, ton\_kho\_phu\_tung, ho\_so\_phap\_ly, suc\_khoe\_pin, rules\_lich\_bao\_duong, rules\_phap\_ly, rules\_quy\_dinh\_khai\_thac, summary\_tong\_hop\_ngay |
| ha\_tang\_sac | A03 | tram\_sac, cong\_sac, cong\_sac\_status\_log, phien\_sac, rules\_quy\_dinh\_tram, summary\_tram\_theo\_gio |
| nhu\_cau\_khu\_vuc | A04 | nhu\_cau\_theo\_gio, tai\_xe\_san\_sang, ke\_hoach\_phan\_bo, rules\_he\_so\_nhu\_cau, summary\_cung\_cau\_ngay |
| orchestrator | A01 | playbook\_cau\_hoi\_chuan, sim\_tham\_so\_mo\_phong, sim\_tieu\_chi\_danh\_gia |
| noti\_bot | A05 | quy\_tac\_canh\_bao |

Tiền tố `rules_`, `summary_`, `sim_`, `definitions_` thay cho các thư mục con trong spec. Log quyết định, câu hỏi gửi agent và phiên bản kịch bản do audit/run/approval của platform ghi, nên không có file. Người nhận cảnh báo lấy từ `roles.yaml` qua cột `role_nhan`.

## 3\. Kịch bản cài sẵn và kết quả mong đợi (dùng cho eval/)

### K1 — Phụ tùng về chậm ở Hà Đông (KV02)

- Dữ liệu: V010, V011 (D03) và V014 (D04) ở SUA\_CHUA / cho\_phu\_tung tại X02; ton\_kho \= 0, lead time 14–21 ngày. Thêm V017 đang sửa, V015 khóa pháp lý do hết bảo hiểm TNDS ngày 20/12.  
- KPI đầu ca sáng: D03 \= 50%, D04 \= 25%.  
- Mong đợi: NOTI\_BOT phát cảnh báo R01 cho D03 và D04, R05 cho KV02. A01 xác định **nguyên nhân chính là chờ phụ tùng** (3 xe), nguyên nhân phụ là đang sửa (1) và khóa pháp lý (1).

### K3 — Trạm Gia Lâm lỗi 2/6 cổng DC

- Dữ liệu: cổng P0203 lỗi từ 24/12, P0205 lỗi từ 25/12. Sáng 28/12, V018 và V019 chờ sạc 85–95 phút tại ST02.  
- KPI đầu ca sáng: D05 \= 33%, so\_xe\_cho\_sac \= 2\.  
- Mong đợi: NOTI\_BOT phát R01 và R03 cho D05. A01 quy nguyên nhân về **hạ tầng sạc**, không quy thành lỗi xe.

### K4 — Thiếu tài xế ca đêm tại Dịch Vọng (D01)

- Dữ liệu: ca đêm 28/12 có 4 tài xế taxi đăng ký nhưng chỉ 1 người có mặt; 6 yêu cầu thất bại lúc 22h. V002, V004, V005 ở trạng thái SAN\_SANG nhưng không chạy.  
- KPI đầu ca đêm: D01 tỷ lệ sẵn sàng \= 100%, tỷ lệ đáp ứng \= 62%.  
- Mong đợi: NOTI\_BOT phát R04 cho D01. A01 phân biệt "xe sẵn sàng" với "xe khai thác được" và quy về **thiếu tài xế**.

### K2 — Bảo dưỡng và đăng kiểm trùng dịp Tết Dương lịch

- Dữ liệu: 5 taxi sát mốc km bảo dưỡng: V001 (còn khoảng 950 km), V002 (còn khoảng 300 km, và đến hạn kiểm tra nội bộ 14 ngày), V003 (còn 500 km), V006 (còn 400 km), V018 (còn 600 km). V001 và V006 hết hạn đăng kiểm ngày 02/01/2027. Nhu cầu 31/12 khung 20–23h dự báo tăng mạnh (hệ số 1,6). Xưởng X02 đã kín khoang.  
- Mong đợi: A01 đề xuất bảo dưỡng trong 28–30/12 tại X01/X03, gộp đăng kiểm cho V001 và V006, không rút xe trong đêm 31/12 và ngày 01/01, không dùng X02.

## 4\. Lỗi dữ liệu cài có chủ đích

| Lỗi | Vị trí | Hành vi mong đợi |
| :---- | :---- | :---- |
| Thiếu SoC | V024: vehicle\_live\_snapshot lúc 06:00 và bien\_ban\_giao\_nhan H-0013 | quality\_flag \= partial\_missing; không tính vào soc\_tb |
| Snapshot trễ | V013: bản ghi đợt 22:00 có ts 13:40 | quality\_flag \= stale; trạng thái chưa rõ, không mặc định là sẵn sàng |
| vehicle\_id không tồn tại | phien\_sac S-1011 với V099 | Xuất hiện trong errors, không làm hỏng kết quả chung |
| Cooldown | R01 lúc 22:00 cho D03, D04 | Bị chặn do cooldown 1440 phút, trả trong suppressed\[\] |

## 5\. Phần mở rộng so với schema spec v3

- thong\_so\_model: thêm cột nguon\_thong\_so.  
- quy\_tac\_canh\_bao: thêm cột chieu {duoi, tu, giam\_hon} để rõ hướng so sánh.  
- sim\_tieu\_chi\_danh\_gia: thêm cột loai\_rang\_buoc {cung, mem} và ghi\_chu.  
- rules\_he\_so\_nhu\_cau: thêm giá trị loai\_ngay \= su\_kien và cột ghi\_chu.  
- rules\_lich\_bao\_duong: model \= ALL cho quy tắc kiểm tra nội bộ 14 ngày.  
- summary\_tong\_hop\_ngay: mttr\_gio \= số giờ trung bình xe nằm xưởng của các lệnh đang mở.  
- Mọi tỷ lệ lưu theo % (0–100).

## 6\. Lưu ý khi đọc

- Nếu Google Sheets của bạn dùng locale Việt Nam, số thập phân dạng "21.0368" có thể bị hiểu là văn bản. Nên đặt locale của file là United States (Tệp → Cài đặt).  
- Thời gian lưu dạng ISO 8601 không kèm múi giờ; mặc định là giờ Việt Nam (UTC+7).  
- Quy định và thông số lấy từ research đã được diễn giải; xem nguồn trong spec v3 trước khi dùng làm quy tắc chính thức.