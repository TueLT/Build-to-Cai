# Ghi nhận quyết định về policy framework

Ngày: 18/09/2026. Đây là ghi nhận các quyết định đã xác nhận trong hội thoại, chưa phải policy đầy đủ, ADR được duyệt hay lệnh triển khai. Người dùng yêu cầu ưu tiên framework; tạm hoãn role matrix, edge case và policy chi tiết.

## Nguyên tắc đã xác nhận

- Quyền thực thi bị giới hạn bởi quyền hiện tại của người giao task, quyền agent và phạm vi task. Agent không được đọc dữ liệu ngoài quyền người giao việc để tổng hợp lại cho họ.
- Delegation giữ người khởi tạo ban đầu và không mở rộng quyền. Specialist cần specialist khác phải qua coordinator.
- Kiểm tra access trước khi dữ liệu vào context/model, áp dụng với retrieval, tools, memory và conversation. Routine bị giới hạn bởi quyền hiện tại của người tạo.
- Chỉ human được approve. Coordinator agent có thể chuyển tiếp yêu cầu, không được tự approve.
  - *Sửa đổi 03/10/2026 ([ADR 014](014-approval-classifier-auto-mode.md)):* ở chế độ duyệt Tự động, bộ duyệt tự động (model
    riêng) được duyệt effect thay requester; audit ghi "approved by classifier for `<requester>`" kèm lý do. Effect luôn cần
    người duyệt và approval rule của Template vẫn chờ con người; bộ duyệt chặn hoặc không kết luận thì về con người. Agent
    làm việc vẫn không được tự approve.
- Approval chuyển về human trực tiếp giao task qua chuỗi giao việc. Chỉ escalate lên cấp trên khi human đó chủ động yêu cầu; chức vụ hoặc việc giao task không tự sinh quyền duyệt.
- Khi thiếu quyền, agent tạm dừng phần công việc bị chặn và yêu cầu human xử lý. Approval không tự vượt quyền dữ liệu. Cơ chế cấp quyền bổ sung còn mở, chưa chọn quy trình riêng hay integration cấp quyền.

## Bổ sung — quyền dùng tool theo agent (Spec 016, Q9e/Q9e'/Q9e'')

Project Lead chốt trong trao đổi Spec 016 ([Spec 016](../specs/016-google-workspace-mcp-and-connector-directory.md) §4); cài đặt ở [platform core §18](../implementation/platform-core.md#18-google-drivesheets-qua-mcp-và-danh-mục-connector-spec-016).

- Tool gắn với agent. Quyền dùng tool của requester = có `agent.execute` trên agent của run (và chuỗi delegate dẫn tới agent gọi tool) + tool được bind cho agent gọi nó. Không khai grant tool theo role phía requester nữa.
- Áp cho mọi tool: tool connector và built-in như `read_metrics`. Corpus giữ `readers` / `knowledge.retrieve` (ADR 010).
- Nguyên tắc requester ∩ agent ∩ task không đổi: gate `tool.execute` vẫn chạy mỗi lần gọi (binding, quyền hiện hành, egress, drift, audit); phía requester giờ sinh từ `agent.execute`.
- Tạo agent (Spec 014): người tạo chỉ gắn được tool mà mình đã `agent.execute` được trên ít nhất một agent đang có tool đó. Chỉ `connector.manage` (trên `org:<org_id>`) đưa tool mới vào org, và chỉ chọn trong danh mục connector của deployment.
- Connector dùng một tài khoản chung của org (service account): nó thấy gì thì mọi người chạy được agent có tool đó thấy nấy; quyền cAI là cổng duy nhất. Chỉ share cho tài khoản đó dữ liệu dành cho agent, tách theo audience.

## Bổ sung 02/10/2026 — citation vẫn sai sau lượt sửa: trả kết quả một phần (Q1)

- Trạng thái: Accepted — Project Lead chốt trong trao đổi ngày 02/10/2026.
- Output có claim không nguồn hợp lệ (hoặc đề xuất effect không hợp lệ) vẫn được trả lỗi cho model sửa **đúng một lần**.
  Sau lượt sửa mà vẫn sai, run **không `failed`** nữa: claim trỏ nguồn không hợp lệ bị bỏ, kết quả kèm limitation, run kết
  thúc `succeeded` với kết quả một phần (`partial`); lý do hiển thị `model_output_invalid` (không thêm giá trị enum API).
- Thay quy tắc ngày 19/09/2026 (T08 trong [todo](../../todo.md)): "trả lỗi validation cho model sửa 1 lần, vẫn sai thì run
  `failed` (`unsupported_claim`)". Phần "sửa đúng một lần" giữ nguyên; chỉ đổi kết cục sau lượt sửa.
- Không nới kiểm bằng chứng: claim không nguồn vẫn không tới người dùng, chỉ phần còn lại có nguồn được trả.
- Đã cài đặt trước khi ghi nhận: [platform core §38 — kết thúc mềm thay cho `failed`](../implementation/platform-core.md#kết-thúc-mềm-thay-cho-failed-ab-14).

## Bổ sung 08/10/2026 — ghi chỉ tạo file mới trong cAI không cần duyệt (Q3)

- Trạng thái: Accepted — Project Lead chốt khi review PR 132 (Spec 031 §1).
- Ngoại lệ tường minh của quy tắc "ghi (tier W/X) chỉ chạy qua effect có con người duyệt" (Spec 022, ADR 011 D5): thao
  tác ghi **chỉ tạo một file mới bên trong cAI** — không chạm hệ thống ngoài, không ghi đè, không xóa — được agent gọi
  trực tiếp, không cần duyệt. Áp dụng hiện tại: built-in `conversation_files` op `write`/`keep` (lưu file vào hội thoại).
- Ai dùng lại file theo membership của hội thoại; file agent tạo trong phòng chỉ tới tay thành viên khác sau khi requester
  chia sẻ câu trả lời đã sinh ra nó (Q20, 08/10/2026). Mỗi lần lưu có audit (`file.agent_saved`) và trần byte/số file.
- Ghi/sửa/xóa dữ liệu hệ thống ngoài, gửi nội dung ra ngoài, ghi đè hay xóa dữ liệu trong cAI vẫn cần approval như mục
  "Mặc định đã đồng ý" dưới.

## Mặc định đã đồng ý — đầu vào cho policy sau này

- Đọc/tìm kiếm dữ liệu đã có quyền, phân tích và tạo bản nháp: tự thực hiện.
- Delegation trong phạm vi được phép: tự thực hiện.
- Ghi/sửa/xóa dữ liệu hệ thống ngoài hoặc gửi nội dung ra ngoài: cần approval.
- Publish skill/template hoặc áp dụng thay đổi cấu hình agent: cần approval.
- Người giao task có thể yêu cầu thêm điểm duyệt, ví dụ duyệt kế hoạch.
- Human có thể yêu cầu chỉnh sửa để agent sửa và xin duyệt lại, hoặc từ chối và dừng phần việc đó. Agent không tự thử đường khác để thực hiện cùng hành động đã bị từ chối.

## Đề xuất cũ đã bị thay thế

- Routing đến nhóm approver và một người nhận xử lý đã được thay bằng routing theo chuỗi giao việc. Không coi timeout tự escalate là đã chốt cho cơ chế mới.
- POLICY.md trong Downloads là Proposed; cơ chế agent dùng quyền độc lập ở system mode không phù hợp quyết định mới. Kiểm tra initiator có EXECUTE agent thôi chưa đủ chứng minh quyền trên dữ liệu/tool action.
- Chưa sửa hoặc phê duyệt toàn bộ POLICY.md và các D1–D6/ADR mà attachment dẫn chiếu.

## Chưa chốt / tạm hoãn

- Quyền xem conversation/task/result, group audience và access mặc định của quản lý: câu hỏi chưa được trả lời.
- Danh mục role/action/resource cụ thể; mapping human approver và chuỗi giao việc; timeout, người vắng mặt, tự duyệt và ngoại lệ.
- Cơ chế cấp thêm quyền và enforcement tại nguồn ngoài.
- SLA thu hồi, policy engine/library, schema, endpoint và chi tiết triển khai.

## Hướng làm việc tiếp theo

Thiết kế framework cho trusted execution context, khai báo action/resource, policy evaluation, enforcement tại module boundary, approval routing/lifecycle và audit/versioning. Đây là phân rã đề xuất để review, không phải lựa chọn công nghệ hoặc service topology. Giữ rule nghiệp vụ là cấu hình riêng; không tiếp tục hỏi từng edge case trước khi thống nhất framework.
