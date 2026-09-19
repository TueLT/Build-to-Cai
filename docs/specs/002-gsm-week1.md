# SPEC 002 — Showcase GSM tuần 1

> v0.2 · 19/09/2026 · Project Lead đã duyệt flow và A01–A06; hướng kỹ thuật theo [ADR 004](../decisions/004-week1-contract-alignment.md). Review demo 22/09/2026; metric/môi trường và field implementation còn mở, chưa có bằng chứng chạy.

## Mục tiêu và điểm dừng

Giám đốc vận hành GSM nhận cảnh báo, hỏi tình hình nội bộ, xem kết quả từ nhiều agent có nguồn, rồi quyết định chuyển việc sang trưởng phòng nhân lực. “Giám đốc/trưởng phòng vận hành” trong trao đổi là cùng actor nghiệp vụ; chức danh không tự cấp quyền hệ thống.

Sau approve phải **tạo task và notification thật trong cAI cho nhân lực**, rồi dừng showcase. Task nhân lực còn mở, không có agent/human nhân lực xử lý tiếp. Final PoC vẫn là toàn platform; flow này là ưu tiên tuần 1.

## Actor, input và output

| Actor | Trách nhiệm | Đầu vào/đầu ra |
| --- | --- | --- |
| Giám đốc vận hành | Nhận tin, hỏi, duyệt hoặc yêu cầu sửa | Conversation, report có evidence, approval |
| Agent 1 | Routine 9h theo dõi headline, báo anomaly; chuyển yêu cầu điều tra cho coordinator | Headline fixture có nhãn; alert có citation tới fixture |
| Coordinator agent | Phân công, tổng hợp và đề xuất chuyển việc | Hai kết quả specialist → report và draft chuyển HR |
| SharePoint specialist | Đọc bảng số liệu và tính chỉ số được duyệt | Source/version + phép tính; không đếm bằng semantic search |
| KB specialist | Tìm định nghĩa/quy trình/evidence liên quan | Passage/source/version; phân biệt bằng chứng và giả thuyết |
| Trưởng phòng nhân lực | Nhận task/notification | Không có bước xử lý tiếp trong demo |

## Flow và bằng chứng quan sát

| Bước | Human/harness thực hiện | Kết quả phải quan sát |
| --- | --- | --- |
| 1 | Routine của Agent 1 đến 9h; owner và timezone được cấu hình | Occurrence/run và headline fixture được sử dụng; không hardcode alert trên UI |
| 2 | Agent 1 báo tin bất thường | Notification của vận hành mở đúng conversation; tin ghi là mô phỏng, citation mở đúng fixture |
| 3 | Vận hành hỏi “Điều tương tự có xảy ra với GSM không?” trong conversation đó | Request liên hệ đúng alert/history, không nạp mọi history/nguồn ngoài quyền |
| 4 | Agent 1 chuyển coordinator; coordinator giao SharePoint và KB specialist | Parent/child linkage, mục tiêu và context giới hạn; không specialist gọi ngang |
| 5 | Hai nhánh đọc nguồn thật và trả kết quả | Số liệu có phép tính/source; KB có retrieved evidence; từng nhánh có trạng thái rõ |
| 6 | Coordinator tổng hợp và đề xuất chuyển HR | Số liệu đúng fixture; nguyên nhân mưa lụt chỉ là giả thuyết nếu chưa được chứng minh |
| 7 | Hệ thống tạo approval gửi human giao task | Có nội dung report/draft, recipient và revision cần duyệt; chưa tạo task/notification HR |
| 8 | Human approve; hệ thống kiểm lại quyền và ghi effect | Task HR có ID, recipient, nội dung đã duyệt; notification trỏ task; có thể đọc lại sau refresh |
| 9 | Kết thúc execution chuyển việc | Báo đã chuyển với task ref; task HR không tự `completed` hoặc dispatch sang agent HR |

Coordinator có thể phát report vào conversation dùng chung theo quyền; Agent 1 không được phát lại cùng final report thành hai thông báo. Cơ chế single publication đã chọn trong [003](003-execution-state.md).

## Nhánh cơ bản cần kiểm

- **Reject:** không tạo task/notification HR; dừng hành động bị từ chối, không thử đường khác để thực hiện nó.
- **Yêu cầu sửa:** sửa draft, tạo revision mới, xin duyệt lại; approval cũ không áp dụng cho nội dung mới.
- **Thiếu quyền:** chặn trước fetch/retrieval/context tương ứng, lưu wait và xin human xử lý; approval không tự mở quyền dữ liệu. Không yêu cầu triển khai cơ chế cấp quyền mới tuần 1.
- **Thiếu evidence:** trình bày số liệu được xác minh và phần chưa biết; không tự bịa nguyên nhân/citation. Nếu thiếu một nhánh, không quảng bá là đã xác minh đầy đủ; cách cho phép chuyển báo cáo thiếu cần review.
- **Gửi approval lặp:** không tạo thêm task hoặc notification logic cho cùng nội dung đã duyệt.

## Acceptance A01–A06 đã duyệt

| Mã | Điều kiện kiểm chứng | Evidence |
| --- | --- | --- |
| A01 | Routine/alert → follow-up cùng conversation hoạt động | Occurrence/run/message/notification refs |
| A02 | Đúng đường delegation và giới hạn requester/agent/task | Parent-child links, policy decisions, context refs an toàn |
| A03 | Fetch SharePoint và ingest/embed/retrieve KB thật trên fixture | Source hashes/versions, phép tính tham chiếu, chunk/index/query refs |
| A04 | Report đúng số liệu và nguồn, không đánh đồng trạng thái tài xế hoặc khẳng định nhân quả thiếu bằng chứng | Claim–source mapping, human review và eval report |
| A05 | Approve/reject/revision chi phối effect, không chỉ đổi UI | Decision binding, task/notification records hoặc bằng chứng không tạo effect |
| A06 | Demo dừng khi HR đã nhận task/notification, HR task vẫn mở | Đọc lại bằng tài khoản HR được cấp access; không có HR execution tiếp |

## Boundary và prerequisite

**Fixture, fixture headline adapter, Web app và SharePoint/RAG thật đã chốt.** Format file, timezone và metric chưa chốt. Không yêu cầu crawler/live news hoặc Teams cho hero flow; Teams giữ trong final scope. Không gán sự kiện fixture 30.000/2.000 cho URL tin thật.

**Phải raise trước dataset/prompt/eval:** nghĩa nghỉ việc/nghỉ làm/không hoạt động, metric/window/baseline/ngưỡng, và bằng chứng mưa lụt. [Lưu ý đã lưu](../decisions/week1-gsm-demo-reminders.md). Các số minh họa không phải acceptance bắt buộc.

Không thuộc showcase này: HR xử lý tiếp, Shared VM/computer use, teach-by-demo, thêm connector mới hoặc mọi edge case production. Memory/skill synthesis và feature platform khác vẫn theo roadmap; không tự gắn thành dependency của demo.

## Cấu hình và robustness bổ sung tuần 1

Set routine/schedule profile và các màn hình cấu hình phục vụ showcase là yêu cầu tuần 1; seed/setup không thay tính năng. Phạm vi và C01–C04 ở [Spec 007](007-week1-configuration.md).

Bổ sung evidence: queue FIFO vẫn nhận reply/approval cho run hiện tại; config pin/recheck quyền; caller mất quyền sau approve; HR thiếu quyền trước/sau handoff; SSE disconnect hoặc crash sau DB commit vẫn đọc đúng handoff status, không tạo effect trùng. Không chỉ xác nhận UI hiện thông báo; assert durable records và access của từng viewer.

## Bàn giao kỹ thuật

FE: `apps/web/`; BE: API/task services/persistence; AI: harness/configs/evals; DEVOPS: integrations/knowledge source và môi trường; TESTING: integration/E2E evidence. Mỗi task thu hẹp allowed paths theo [folder map](../repository-layout.md), không lấy spec này làm quyền sửa toàn repo. Dùng [003](003-execution-state.md), [004](004-api-events.md), [005](005-policy-framework.md), [006](006-demo-data.md) cùng version; không tự chọn contract khác theo nhóm.
