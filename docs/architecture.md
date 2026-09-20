# Architecture tổng quan

> Bản nháp chờ duyệt. Các khối là trách nhiệm logic; chưa chốt process, deployment unit hoặc vị trí thư mục code.

## Luồng tổng thể

Người dùng → Web app hoặc Teams gateway → Task Services → Harness → Integration/knowledge → Kết quả.

Governance kiểm soát quyền và approval xuyên suốt. Platform storage lưu dữ liệu nền tảng; observability thu thập bằng chứng vận hành; evaluation đo hành vi và chất lượng.

## Trách nhiệm các phần

| Phần | Trách nhiệm |
| --- | --- |
| Web app | Giao diện React cho workspace, task, conversation, agent và review. Tooling đã chốt: TypeScript + Vite + npm và UI library Tailwind (ADR 006); chưa chọn router. |
| Task Services | API FastAPI; tiếp nhận request, routine và human reply/approval; quản lý task/conversation, agent configuration và contract dùng chung. |
| Coordination | Auth Request và vòng đời Start/Resume/Wait; điều phối execution, checkpoint, delegation và recovery bằng LangGraph. |
| Agent Runtime | Context Builder → Model Call → Check/Record/Route Output. Chạy cả coordinator agent và specialist agent. |
| Integration | Thực thi tool/connector theo quyền; truy cập external system; trả kết quả và thông tin lỗi có cấu trúc. |
| RAG knowledge base | Ingestion nội dung được chọn; chunking/embedding/index; retrieval có nguồn và quyền truy cập. |
| Platform storage | PostgreSQL lưu dữ liệu nền tảng, run/session state, cấu hình và memory. Cách tổ chức schema, artifact storage và vector storage chưa chốt. |
| Governance | Quyết định/enforce quyền, approval, audit và credential boundary. Role chuyên môn của agent không tự cấp quyền. |
| Observability và evaluation | Theo dõi execution và đánh giá harness, prompt, team template, retrieval. Evaluation không thay thế permission enforcement. |

**Harness gồm Coordination và Agent Runtime.** Integration là dependency. Coordinator agent suy luận và đề xuất giao việc; Coordination giữ trạng thái và thực thi điều phối. Không coi LLM là cơ chế bảo đảm checkpoint hoặc permission.

## Luồng execution

Task Services gửi request cùng danh tính và phạm vi → Coordination kiểm tra admission → Runtime xây context và gọi model → Check/Record/Route kiểm tra output/action, ghi trạng thái và chọn bước tiếp theo. Có thể trả lời, gọi tool, chờ con người, delegate hoặc kết thúc.

Trước khi dispatch delegation, lưu liên kết và pending intent của công việc. Specialist cần hỗ trợ gửi về coordinator; coordinator đề xuất specialist phù hợp. Child run nhận mục tiêu và context cần thiết trong quyền được phép, không mặc định sao chép toàn bộ history hoặc hợp nhất quyền của các agent.

Quyền thực thi đã chốt là giới hạn bởi quyền hiện tại của requester, agent và phạm vi task; delegation giữ initiator, không tăng quyền. Kiểm access trước context/model. Approval chỉ dành cho human, chuyển về human trực tiếp giao task qua chuỗi giao việc; chỉ escalate cấp trên khi human chủ động yêu cầu. Approval không tự cấp quyền còn thiếu. Cách enforce tại nguồn, role matrix và phạm vi công bố kết quả còn cần thiết kế; xem [policy decisions](decisions/policy-framework-decisions.md).

## Context và memory

- **Runtime context:** agent config/version, instructions, skill và tool definitions được phép.
- **State:** task hiện tại, conversation/session history, summary, progress, tool result và human response.
- **Store:** facts, lessons và preferences có scope và nguồn.

Context Builder lấy phần phù hợp cho lượt xử lý; không mặc định nạp toàn bộ lịch sử. Compaction cập nhật summary/session state; không tự biến summary thành persistent fact. Ghi memory hoặc skill phải qua kiểm tra phạm vi, nguồn và quy trình review tương ứng.

## SharePoint RAG

Real SharePoint với tài liệu tổng hợp → lấy nội dung và metadata/quyền → chunk → embedding → index → truy vấn phù hợp → context có nguồn dẫn chứng.

SharePoint là nguồn tài liệu gốc; index/chunk/embedding là bản dẫn xuất. Cần thiết kế đồng bộ khi tài liệu hoặc quyền thay đổi/xóa. Model embedding, vector storage, lịch đồng bộ và chính sách retention chưa chọn.

Agent dùng retrieval khi cần tra cứu knowledge; không mặc định gọi RAG cho mọi lượt chat. Quy tắc lựa chọn và bộ kiểm chứng sẽ được chốt trong spec.

## Hợp đồng và ranh giới triển khai

BE điều phối API/event/tool contract với các nhóm sử dụng. Đề xuất dùng một schema source chính và sinh biểu diễn khác khi phù hợp, tránh nhiều bản định nghĩa sửa tay. Database schema nội bộ không tự trở thành API contract.

Framework đã xác nhận nằm trong [ADR 001](decisions/001-core-stack.md). Folder layout, queue/worker topology, identity setup, isolation và hosting cụ thể chưa được chốt bởi tài liệu này. Không có Shared VM hoặc teach-by-demo trong luồng hiện tại.

## Lát cắt demo tuần 1

[GSM — review 22/09](decisions/week1-gsm-demo-reminders.md): routine Agent 1 lúc 9h báo headline fixture → trưởng phòng hỏi trong conversation → Agent 1 chuyển coordinator → hai specialist lấy bảng số liệu SharePoint và evidence KB → coordinator tổng hợp và xin human approval → tạo task/notification nhân lực rồi dừng. Nhân lực không xử lý tiếp; task mới không được coi là hoàn thành. Dữ liệu mô phỏng nhưng SharePoint fetch và RAG ingest/embed/retrieve phải thật; fixture adapter và A01–A06 đã chốt; metric, fixture cụ thể và cấu hình môi trường còn mở. Không thay diagram hoặc giới hạn final PoC vào flow này.


Chi tiết flow và contract hiện hành nằm trong [Spec 002–007](specs/README.md), theo [ADR 004](decisions/004-week1-contract-alignment.md). Hướng tuần 1: FIFO PostgreSQL, LangGraph checkpoint, durable effect/outbox và SSE replay; caller authority tách recipient access. UI/API cấu hình showcase thuộc tuần 1. Đây là thiết kế mục tiêu, chưa khẳng định implementation đã có; physical schema/worker và thông số còn mở.
