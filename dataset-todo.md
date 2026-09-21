# Dataset TODO — demo tuần 1

Cập nhật: 21/09/2026.

**Đã xác nhận:** demo tuần 1 dùng mock data cho các dataset dưới đây. Danh sách này ghi nhận phần cần chuẩn bị và chờ duyệt; chưa phê duyệt nội dung, số liệu hoặc tạo thêm dataset. Dùng mock data không tự đồng nghĩa bỏ yêu cầu connector/RAG thật.

## Dataset cần chuẩn bị

| ID | Dataset | Nội dung cần có | Trạng thái / phần cần chốt |
|---|---|---|---|
| D01 | Tin tức / headline | Tiêu đề, nội dung, thời điểm, nguồn mô phỏng; sự kiện khiến Agent 1 gửi alert | Chưa chốt bài và số liệu. 30.000 vẫn là số minh họa. |
| D02 | Hoạt động tài xế GSM | Ngày, khu vực, trạng thái hoạt động, số lượng; định danh giả nếu cần kiểm tới từng dòng | Chưa chốt cấu trúc và số liệu. 2.000 chưa phải số chính thức. |
| D03 | Dữ liệu lịch sử để so sánh | Cùng chỉ số theo các ngày trước, phục vụ xác định mức bình thường và biến động | Chưa chốt khoảng thời gian, baseline và ngưỡng bất thường. |
| D04 | Định nghĩa chỉ số trong KB | Phân biệt không hoạt động, nghỉ làm, nghỉ việc; đơn vị, công thức và cách đếm | Chưa chốt định nghĩa nghiệp vụ. |
| D05 | Bằng chứng giải thích biến động | Thông tin mưa/ngập hoặc sự kiện liên quan theo thời gian, khu vực và mức độ xác thực | Chưa chốt. Mưa lụt vẫn là giả thuyết, chưa phải nguyên nhân được xác nhận. |
| D06 | Quy trình xử lý và chuyển HR trong KB | Khi nào điều tra thêm, thông tin cần chuyển, trách nhiệm của vận hành và HR | Đã chốt human approval → tạo task/notification HR → dừng. Nội dung quy trình chưa chốt. |
| D07 | Danh mục tham chiếu chung | Mã khu vực, ngày/múi giờ, mã trạng thái, source ID/version và citation để các nguồn khớp nhau | Timezone đã chốt Asia/Ho_Chi_Minh; các mapping còn lại chưa chốt. |
| D08 | Bộ đáp án kỳ vọng cho testing/eval | Kết quả tính đúng, nguồn cần tìm, kết luận được phép, giả thuyết cần nêu và nội dung đề xuất HR | Chưa chốt; phụ thuộc các dataset trên. |

## Cấu hình demo đi kèm

Đây là cấu hình hệ thống, tách khỏi dataset nghiệp vụ.

- **Users / agents:** đã có cấu hình demo vận hành, HR, headline, coordinator và hai specialist.
- **Policy / grants:** đã có grants demo; policy doanh nghiệp chi tiết chưa chốt. Không dùng mock data để bỏ qua kiểm quyền.
- **Routine:** đã chốt 09:00, Asia/Ho_Chi_Minh và chạy thử thủ công.
- **Approval / task / notification:** sinh trong lúc chạy flow, không cần seed sẵn kết quả.

## Lưu ý khi chốt dữ liệu

- Tin giả phải citation tới nguồn fixture có nhãn mô phỏng; không gắn sự kiện giả vào bài VnExpress thật.
- Không suy từ dữ liệu tài xế không hoạt động thành số người nghỉ việc. Raise lại điểm này với Project Lead khi làm dataset, prompt hoặc eval.
- Mưa lụt chỉ được trình bày là nguyên nhân khi có bằng chứng phù hợp; nếu chưa có, giữ dưới dạng giả thuyết cần xác minh.
- Fixture kỹ thuật hiện có không phải dataset nghiệp vụ đã được duyệt. Không tự chốt ngày, khu vực, metric, số liệu hoặc ngưỡng từ file mẫu.
