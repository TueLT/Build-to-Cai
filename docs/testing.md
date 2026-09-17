# Kiểm thử và evaluation

> Bản nháp. Điều kiện hoàn thành chung đã xác nhận; cách phân tầng dưới đây là đề xuất để duyệt.

## Mức kiểm chứng đề xuất

| Mức | Nội dung cần kiểm chứng |
| --- | --- |
| Unit | Logic của module: validation, state transition, context selection và policy decision. |
| Contract/integration | API/event/tool schema giữa nhóm; lỗi và response của real connector. |
| End-to-end | Người dùng gửi task, agent xử lý, nhận kết quả; các nhánh approval, delegation và failure liên quan. |
| Harness evaluation | Chọn bước tiếp theo, tool use, delegation, pause/resume, checkpoint, retry/recovery và giới hạn execution. |
| Template evaluation | Prompt riêng lẻ và toàn bộ agent/team template; ghi version để so sánh thay đổi. |
| RAG evaluation | Retrieval đúng tài liệu, grounded answer, nguồn dẫn chứng và không lấy nội dung vượt quyền. |
| Skill validation | Draft sinh từ trace được kiểm tra và human review trước khi phát hành; skill cũ có regression check phù hợp. |

Developer kiểm chứng phần thay đổi của mình; TESTING xác nhận flow và báo defect; AI tập trung benchmark/evaluation. Chi tiết runner và phân công từng bộ case cần review.

## Điều kiện hoàn thành đã xác nhận

Acceptance criteria đạt, test/check liên quan pass, cả Project Lead và team lead approve, tài liệu bị ảnh hưởng cập nhật. Không đặt số lượng case, pass rate hoặc latency/cost threshold khi chưa thống nhất.

## Dữ liệu và evidence

Dùng dữ liệu tổng hợp cho demo. SharePoint connector, ingestion, embedding và retrieval phải chạy thật trong case integration liên quan; có unit mock không có nghĩa thay thế bài kiểm chứng integration này.

Đề xuất evidence của evaluation ghi case ID, expected outcome/rubric, template/prompt/skill/config version, model, dataset version, kết quả và trace tham chiếu. Không ghi raw credential vào log/evidence. Hành vi không ổn định cần được nhận diện khi thiết kế số lần chạy; chưa chốt số lần.

## Lệnh thực thi

Repo chưa có code hoặc test runner. BE, FE, AI và DEVOPS bổ sung lệnh thực tế cho phần của mình khi scaffold được duyệt. TESTING bổ sung hướng dẫn chạy flow. Không tạo check chỉ in “pass” để thay kiểm chứng.

CI và required checks chưa được cấu hình. Việc kiểm tra Markdown/link của PR tài liệu không xác nhận ứng dụng, RBAC, RAG hay recovery đã hoạt động.
