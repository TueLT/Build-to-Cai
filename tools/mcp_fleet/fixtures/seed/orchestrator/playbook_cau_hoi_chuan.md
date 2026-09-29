# Playbook câu hỏi chuẩn của A01 QUAN\_LY\_DOI\_XE

A01 bắt buộc chạy đủ các bước dưới đây cho từng loại kịch bản. Mọi delegate và lần gọi tool được platform ghi vào audit/run.

## Loại 1 — phan\_tich\_nguyen\_nhan (use case 5.1: K1, K3, K4)

Kích hoạt: quản lý yêu cầu sau cảnh báo của NOTI\_BOT.

Delegate song song:

| Bước | Agent | Tool | Tham số | Câu hỏi |
| :---- | :---- | :---- | :---- | :---- |
| 1 | A02 TINH\_TRANG\_XE | get\_vehicle\_snapshot | scope \= khu vực/điểm trong cảnh báo; at \= mốc đầu ca của cảnh báo | Xe chưa sẵn sàng là những xe nào, phân rã nguyên nhân theo trạng thái ưu tiên, pin, khóa pháp lý |
| 2 | A03 HA\_TANG\_SAC | get\_charging\_snapshot | stations \= trạm trong khu vực; window \= 2 giờ quanh mốc cảnh báo | Cổng hoạt động/lỗi, thời gian chờ, giờ tắc nghẽn |
| 3 (điều kiện) | A04 NHU\_CAU\_KHU\_VUC | get\_regional\_demand | areas \= khu vực; window \= ca của cảnh báo; day\_type theo calendar | Chỉ gọi khi cảnh báo là ty\_le\_dap\_ung\_nhu\_cau, hoặc tỷ lệ sẵn sàng cao nhưng vẫn có yêu cầu thất bại |

Đối chiếu:

- Nguyên nhân chính \= nhóm trạng thái chiếm tỷ trọng lớn nhất trong cause\_breakdown.  
- Nếu CHO\_SAC chiếm lớn và ChargingSnapshot có cổng lỗi → quy về hạ tầng sạc (K3), không quy thành lỗi xe.  
- Nếu tỷ lệ sẵn sàng cao nhưng tỷ lệ đáp ứng thấp và driver\_supply thiếu → quy về thiếu tài xế (K4).  
- Báo cáo phải có tử số, mẫu số, data\_as\_of và các contract có quality\_flag khác ok.

## Loại 2 — lap\_lich\_bao\_duong (use case 5.2: K2)

| Bước | Agent / tool | Nội dung |
| :---- | :---- | :---- |
| 1 | A02 → get\_maintenance\_snapshot | scope \= toàn đội hoặc khu vực; window \= từ hôm nay đến hết giai đoạn nhu cầu tăng. Hỏi: xe đến hạn bảo dưỡng/đăng kiểm, năng lực xưởng theo ngày, xe có thể dời |
| 2 | A04 → get\_regional\_demand | Số xe cần theo điểm × ca trong window, đã áp hệ số ngày lễ/sự kiện |
| 3 | A03 → get\_charging\_snapshot | Năng lực trạm theo giờ trong window |
| 4 | A01 → run\_scenario | Lập 2–3 phương án (chỉ truyền phương án, không chép dữ liệu) |
| 5 | Vòng điều chỉnh | Nếu có thiếu xe hoặc nghẽn sạc: delegate lại agent liên quan để hỏi ràng buộc có thể nới, lập phiên bản mới, chạy lại. Tối đa so\_vong\_dieu\_chinh\_toi\_da vòng |
| 6 | Vòng xác nhận | Delegate plan\_part cho A02 (validate\_plan\_vehicle), A03 (validate\_plan\_charging), A04 (validate\_plan\_demand). Có VETO → quay lại bước 5 |
| 7 | Approval | Trình quản lý: phương án đề xuất, phương án bị loại kèm lý do, ràng buộc từ agent, giả định |

## Quy tắc chung

- Không tự tính số; mọi con số lấy từ contract của tool.  
- Contract có status khác OK hoặc quality\_flag khác ok phải được nêu trong báo cáo.  
- Không tuyên bố đã thực thi bất kỳ thay đổi nào trong vận hành thật.