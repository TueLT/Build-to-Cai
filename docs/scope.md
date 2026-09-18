# Phạm vi nền tảng

> Bản nháp chờ Project Lead duyệt. Danh mục tổng hợp từ trao đổi để review; không phải xác nhận đã triển khai hoặc kiểm thử.

## Liên kết với roadmap

[Roadmap](../roadmap.md) bổ sung danh mục F01–F34 và kế hoạch đến demo cuối để review. Deadline tuần 1 đã xác nhận là **22/09/2026**; ưu tiên số 1 là hoàn thiện tài liệu scope cho toàn bộ feature. Danh mục dưới đây là overview, chưa thay thế đặc tả hành vi từng Fxx. Bổ sung behavior, boundary, permission, dependency, acceptance và câu hỏi mở theo checklist trong roadmap; chi tiết kỹ thuật liên kết qua spec. Không tự coi mọi chi tiết trong bản nháp là đã được duyệt.

## Mục tiêu

Xây dựng nền tảng dùng chung cho nhóm trong doanh nghiệp: người dùng giao việc cho agent, agent phối hợp trong phạm vi quyền được cấp, dùng knowledge và integration, yêu cầu con người tham gia khi cần, trả kết quả có thể kiểm tra.

Nền tảng không cố định vào một domain. Fleet operations là ngữ cảnh đã được thảo luận cho demo, chưa phải hero flow được chọn.

## Phạm vi cuối cùng và thứ tự triển khai

Final PoC trình bày toàn bộ nền tảng với danh mục tính năng được duyệt. Tuần này ưu tiên một hero flow cho lần review đầu tuần tới, sau đó tiếp tục các phần còn lại. Hero flow chưa được chọn; không suy ra các tính năng ngoài flow đó bị loại.

Không tự đặt ngày cụ thể, số lượng case hoặc ngưỡng acceptance. Khi chọn hero flow, mô tả acceptance criteria và bằng chứng trong spec tương ứng.

## Danh mục tính năng để duyệt

| Nhóm | Nội dung |
| --- | --- |
| Workspace và conversation | Workspace dùng chung; hiển thị agent và trạng thái; chat với agent; conversation theo quyền truy cập; group chat/lounge nội bộ; handoff chat chỉ đọc đối với con người. |
| Task và routine | Giao việc; theo dõi tiến độ, kết quả và lịch sử; routine theo lịch; pause/resume, retry, cancel và recovery. |
| Agent và team template | Tạo/cấu hình agent; chọn và điều chỉnh team template; quản lý role, instruction, skill, tool và permission; cấu hình qua conversation. |
| Agent Studio | Chỉnh sửa trực quan agent, hierarchy và quan hệ. |
| Harness đa agent | Coordinator giao việc cho specialist; specialist phối hợp qua coordinator; context handoff có giới hạn; checkpoint và run state bền vững. |
| Context và memory | Context Builder; conversation/session history; compaction; facts, lessons và preferences; kiểm soát việc ghi/đọc persistent memory. |
| Skills | Lưu và sử dụng skill; tổng hợp skill từ execution trace, validation và human review trước khi phát hành. Phạm vi cả hai hướng đã được xác nhận. |
| RAG | Ingestion nội dung được chọn, chunking, embedding, semantic retrieval, nguồn dẫn chứng và kiểm soát quyền. SharePoint là một demo source đã xác nhận. |
| Integration | Real connector với dữ liệu demo; external read/action theo quyền. Danh sách connector ngoài SharePoint chưa chốt. |
| Teams gateway | Prompt và nhận phản hồi qua Microsoft Teams; không gồm tự động theo dõi group chat. |
| Governance | SSO, RBAC, agent permission, configurable human approval/input, credential controls và audit. |
| Kết quả và evidence | Xem output, source và công việc được delegate; liên hệ kết luận với bằng chứng được phép xem. |
| Observability và vận hành | Trace, lỗi, latency, model usage/cost; theo dõi và hỗ trợ recovery. |
| Evaluation | Harness; prompt template; agent/team template; retrieval quality và grounded answer. Prompt/template/config cần version để so sánh được. |

Danh mục này được đưa ra để duyệt cùng bộ tài liệu. Chi tiết UX, hành vi và acceptance của từng feature được bổ sung qua spec, không suy ra từ tên feature.

## Những phần đã loại khỏi phạm vi trong trao đổi

- Shared execution VM và computer-use path.
- Teach-by-demonstration.
- Teams group-chat monitoring/secretary intake.

Việc loại teach-by-demo không loại skill synthesis từ trace. Việc loại group-chat monitoring không loại Teams prompt/reply gateway hoặc group conversation trong cAI.

**SharePoint embedding không còn thuộc danh sách loại trừ:** người dùng đã xác nhận real SharePoint chứa tài liệu tổng hợp, với fetching, embedding và retrieval thực tế.

## Dữ liệu demo

Connector hoạt động thật, nội dung demo là dữ liệu tổng hợp. Với SharePoint, tài liệu được đặt trên site thật, sau đó được lấy và xử lý qua pipeline thật. Không dùng dữ liệu công ty thật theo mặc định. Site, tập tài liệu, quyền truy cập, tài khoản demo và các nguồn bổ sung sẽ được xác định khi chuẩn bị integration.

## Acceptance của milestone

Điều kiện hoàn thành chung theo CONTRIBUTING đã được xác nhận. Acceptance của từng iteration sẽ gắn với feature/spec được duyệt, gồm kết quả mong đợi và cách kiểm chứng. Không xem feature checklist hoặc sơ đồ là bằng chứng final PoC đã hoàn thành.
