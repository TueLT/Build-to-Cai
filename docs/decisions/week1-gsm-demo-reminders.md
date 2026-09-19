# Lưu ý cần raise khi triển khai hero flow GSM tuần 1

Trạng thái: ghi nhận yêu cầu nhắc theo công việc của Project Lead; không phải nhắc định kỳ. Ngày 18/09/2026.

## Bối cảnh

Project Lead đã đưa kịch bản tuần 1: Agent 1 theo dõi headline VnExpress theo routine 9h, báo anomaly; trưởng phòng vận hành GSM hỏi tình hình tương tự tại GSM; Agent 1 chuyển coordinator, coordinator giao hai specialist lấy dữ liệu SharePoint và KB; tổng hợp có nguồn rồi xin human approval trước khi escalate sang trưởng phòng nhân lực. Người dùng xác nhận tạm dùng số liệu fixture để xây kịch bản; các con số không phải sự kiện thật đã xác minh. Đã chốt SharePoint cho số liệu, KB cho diễn giải và evidence; schema/chỉ số và acceptance chi tiết còn đang trao đổi.

## Khi nào phải nhắc lại

Trước khi thiết kế/seed dataset demo, viết prompt diễn giải tình hình tài xế, hoặc xây acceptance/eval cho hero flow này, raise trực tiếp với Project Lead các điểm dưới đây và chốt ngữ nghĩa trước khi triển khai phần phụ thuộc. Không cần nhắc hằng ngày.

- Phân biệt nghỉ việc, nghỉ làm và không hoạt động. Không suy từ số tài xế không hoạt động trong ngày thành số tài xế nghỉ việc.
- Xác nhận chỉ số nguồn, khoảng thời gian và điều kiện nào đủ để kết luận tương ứng. Không tự chọn ngưỡng hoặc định nghĩa nghiệp vụ.
- Mưa lụt chỉ là giả thuyết nguyên nhân nếu chưa có bằng chứng xác nhận; prompt và expected output của eval không được biến giả thuyết thành kết luận.
- Kiểm tra citation có thực sự hỗ trợ phát biểu. Chưa coi các con số minh họa và URL trong kịch bản là bằng chứng thực tế.

Đây là kịch bản demo cụ thể, không giới hạn toàn bộ platform vào một domain.

## Cập nhật đã xác nhận

- Tạm dùng số liệu fixture để dễ xây kịch bản. Ghi rõ mô phỏng; không dùng citation VnExpress thật để chứng minh sự kiện fixture. Cách cung cấp bài tin fixture và có cần truy cập website trực tiếp trong iteration này chưa chốt.
- Sau human approval: thực sự tạo task và gửi notification đến tài khoản trưởng phòng nhân lực trong cAI, rồi dừng demo. Trưởng phòng nhân lực không xử lý tiếp; task mới không tự đánh dấu hoàn thành.
- Việc dùng fixture không thay đổi quyết định trước đó: SharePoint là real connector với dữ liệu tổng hợp; RAG phải thực sự ingest/embed/retrieve.

## Phân chia nguồn — đã được Project Lead đồng ý

- SharePoint: bảng dữ liệu tổng hợp về tình trạng hoạt động tài xế theo ngày/khu vực, gồm dữ liệu nền và ngày bất thường. Specialist dùng bảng để tính số lượng/chênh lệch; chưa chốt chỉ số, schema, định dạng hoặc ngưỡng.
- KB: tài liệu nghiệp vụ định nghĩa trạng thái, hướng dẫn phân tích bất thường và chuyển việc cho nhân lực; có thể thêm bản tin vận hành/thời tiết fixture theo ngày/khu vực để tìm evidence cho giả thuyết. Specialist tìm ngữ nghĩa và trích nguồn; tài liệu về mưa lụt chưa chứng minh quan hệ nhân quả.
- Coordinator kết hợp số liệu từ SharePoint và evidence từ KB; không hardcode kết luận 2.000 tài xế hoặc nguyên nhân mưa lụt vào prompt. Fixture phải hỗ trợ phép tính/kết luận được chọn sau khi chốt ngữ nghĩa.
- SharePoint là nguồn lưu trữ; KB là lớp ingestion/index/retrieval. Tài liệu được index vào KB cũng có thể nằm trên SharePoint; hai nhánh khác cách truy xuất, không bắt buộc hai nơi lưu vật lý riêng.


## Cập nhật hiệu lực 19/09/2026

Theo [ADR 004](004-week1-contract-alignment.md), fixture headline adapter/Web app, A01–A06, queue FIFO và UI cấu hình agent/delegation/routine tuần 1 đã duyệt. Những câu lịch sử ở trên nói cách cấp fixture hoặc acceptance chưa chốt được thay ở phạm vi này. Metric/window/baseline/ngưỡng, bằng chứng mưa lụt, fixture list, timezone và thông số vẫn mở; tiếp tục raise trước dataset/prompt/eval. Không tự áp dụng ví dụ số liệu hoặc metric từ đề xuất nghiên cứu.
