# Follow-up → coordinator → specialist

> **Legacy / tham khảo GSM v0.** Tài liệu này mô tả flow giai đoạn GSM v0 (trước Spec 009). Nội dung GSM (agent, policy, fixture trong `configs/`, headline, handoff HR, luật T10, đường cấu hình file-based) đã bị gỡ khỏi `main` ở Spec 009 Phase F và còn ở nhánh `legacy/full-scope`. Tên file, lệnh và ID nêu dưới đây có thể không còn tồn tại. Cơ chế hiện hành: [platform-core.md](platform-core.md).

Trạng thái: implementation cho F03/F04/F05, Spec 002/003/005. Fixture/scripted model trong test không phải dữ liệu hay kết quả kiểm chứng connector thật.

## Flow

Human hỏi tiếp trong conversation của `agent-headline`. Worker nạp các turn đã hoàn tất của cùng conversation/agent sau kiểm quyền. Headline gửi objective tự đủ nghĩa và source reference liên quan cho `agent-coordinator`; không sao chép toàn history. Coordinator tạo hai assignment cho SharePoint/KB specialist theo config hiện tại, tổng hợp kết quả rồi trả final, hỏi thêm hoặc đề xuất approval tùy yêu cầu.

Mỗi run có checkpoint/thread riêng. Child giữ nguyên initiator, conversation và scope bằng hoặc hẹp hơn parent. `supervisor_agent_id` giữ headline ở vai trò specialist; `delegate_agent_ids` giới hạn tuyến được gọi. Harness kiểm allowlist và chặn vòng delegation; config/prompt không thay thế policy hiện hành.

## Human wait và kết quả

Approval/input thuộc run coordinator con, không sao chép proposal sang run headline. Root giữ `waiting_children`. Human quyết định đúng child run/revision; khi child terminal, assignment ghi kết quả rồi root được resume và queue được giải phóng. Headline kết thúc bằng trạng thái chuyển tiếp, không gọi model viết lại report/approval. Coordinator con có `output.publish_to_conversation=true`; root relay có `output.suppress_conversation_message=true`. Store/UI dùng metadata do harness tạo để hiện đúng conversation và tránh report trùng.

Nested child chỉ nhận objective/input_refs/scope; kết quả metrics/evidence được giữ qua assignment để kiểm lineage. Không dùng quyền coordinator để mở rộng quyền của human hoặc headline.

## Wiring

Runner dựng `build_coordinator_graph(..., relay_child_result=True)` cho root specialist có supervisor; coordinator thông thường dùng graph cũ. Dùng mapping `nested_coordinators` chung khi tạo Coordinator và truyền `allowed_delegate_agent_ids` từ registry. Specialist leaf vẫn chạy specialist graph; cần hỗ trợ ngang phải trả yêu cầu về coordinator. Publish/notification/history và kiểm current access thuộc Task Services/persistence, không do model quyết định.

## Kiểm chứng và giới hạn

`tests/unit/test_followup_delegation.py` kiểm nested dispatch, không chia toàn history, thu hẹp scope, human input, approval/reject/revise, chống dispatch sai tuyến, kết thúc không buộc HR và không lặp effect/model summary. PostgreSQL/API/FE do suite tích hợp kiểm riêng. Không có real SharePoint/RAG hoặc fixture metric chính thức trong thay đổi này. Recovery tổng quát sau crash ở giữa assignment dispatch và checkpoint vẫn là phần riêng; không tuyên bố exactly-once toàn hệ thống.

Thiết kế resume giữ cùng `thread_id` và tách side effect khỏi node chứa interrupt theo [LangGraph interrupt](https://reference.langchain.com/python/langgraph/types/interrupt).

## Wiring đã bổ sung

Runner dựng nested coordinators từ config. Coordinator con công bố report và approval/input đúng conversation; message gắn root request để context lượt sau đọc lại được. Root relay không tạo report trùng. FE tải cây child_refs, mở đúng proposal của child và tiếp tục theo dõi sau decision/reply. Tool fixture vẫn qua evaluator hiện hành; cấp quyền chạy target agent cũng được kiểm trước delegation.

## Cập nhật Spec 037

Mỗi assignment giao cho agent là một trao đổi giữa agent (chỉ xem với con người), lồng theo cây run. Kết quả cuối của run
con chỉ hiện trong trao đổi; approval/input của run con vẫn ở hội thoại chính (approval vẫn thuộc run con, root vẫn
`waiting_children`, không copy proposal ID lên root). Không đổi payload/history của child; message của trao đổi không
vào history của agent gốc. Chi tiết:
[Spec 037](../specs/037-agent-threads.md), [platform-core §33](platform-core.md#33-trao-đổi-giữa-agent-chỉ-xem-với-con-người-spec-037).

## Cập nhật Spec 055 §5 — trao đổi con ↔ cha và trí nhớ của con

- **Con hỏi cha:** run con (không phải bên tranh luận, protocol native) có function `ask_parent`; graph interrupt
  `waiting_parent` (wait `<run con>:ask_parent:<n>`, tối đa `MAX_PARENT_QUESTIONS` = 3 câu mỗi run). Orchestrator
  (`_ask_parent`) chuyển run con sang `waiting_parent` (`wait_reason = parent`; tin `msg:<run con>:ask_parent:<n>`,
  `thread_id` = assignment, `addressed_to` = `agent:<cha>`) rồi đánh thức cha bằng CAS `waiting_children → running` và
  resume `await_children` với câu hỏi.
- **Lượt trả lời của cha** (`answer_turn`, phase `answer_child`, tính vào ngân sách cây): chỉ `answer_child` cho đúng việc
  đang hỏi hoặc `ask_requester`; không giao việc mới (sai → sửa một lần, vẫn sai/hết ngân sách → câu platform
  `ask_parent.no_answer` để con không treo). Cha chờ lại đúng các delegation cũ (`waiting_delegations`, không ghi lại
  assignment); câu trả lời đi trong lần chờ đó và orchestrator giao cho con bằng CAS `waiting_parent → running` theo đúng
  lần hỏi (tin `msg:<run cha>:answer_child:<assignment>:<n>` cùng transaction). Cha hỏi requester → câu người trả lời
  được chuyển cho con (`relay_answer`).
- **Nhiều con hỏi cùng lúc:** cha đang bận (lượt trả lời khác, chờ requester) thì câu sau chờ; cha về `waiting_children`
  thì quét lại (`_wake_parent`). Lượt chết giữa chừng: `tree_settled`/`interrupted_step` coi run con `waiting_parent` dưới
  cha `waiting_children` là việc dở, worker gọi `resume_parent_questions` (câu đã trả lời trong checkpoint của cha thì giao
  lại, không gọi lượt trả lời lần nữa). Cha kết thúc trước khi trả lời → con `failed` (`parent_ended`).
- **Trí nhớ của con:** state đầu vào của run con có `history` = `PlatformServices.history_for_child` — tin của các việc
  đã xong trước đó của chính agent đó trong hội thoại (tin gửi @agent hoặc do agent viết; câu hỏi/duyệt ở hội thoại chính
  và câu người trả lời của run con đó), kiểm lại quyền nguồn theo requester, cùng trần history. History của run gốc
  (`history_for_request`) không đổi.
- **Liên kết việc:** `assignments.reference_assignment_ids` (migration 0048) — `PgAssignmentStore.create` điền việc đã
  xong gần nhất của cùng agent đích trong hội thoại; API trao đổi trả field này, trạng thái `waiting_parent` (holder
  `parent_answer`) và mục `ask_parent`/`answer_child`.
- **Hỏi tiếp trong việc đã xong (thread của web):** `POST /conversations/{id}/messages` nhận `follow_up_assignment_id`
  (migration 0051, `turn_requests.follow_up_assignment_id`). Kiểm (`PlatformServices._checked_follow_up`): việc thuộc hội
  thoại (404 `follow_up_not_found`), giao cho agent và đúng `target_agent_id` (422 `follow_up_agent_mismatch`), đã xong —
  assignment `completed` hoặc run con succeeded/failed/cancelled (409 `follow_up_not_finished`), người gửi đọc được việc
  (`conversation.read` có audit; kết quả "xem riêng" của người khác → 403 `follow_up_not_readable`). Request mới là request
  thường giao thẳng agent đó dưới quyền người gửi (requester ∩ agent ∩ task, không mở rộng quyền). History của run gốc mở đầu
  bằng trao đổi của việc cũ (`_follow_up_history`: luật như trí nhớ của con — tin giao việc + kết quả + hỏi/đáp, kiểm quyền
  nguồn; việc trước Spec 055 thiếu tin giao việc thì lấy objective của assignment), rồi tới history thường. Liên kết cho web:
  `RequestView.follow_up_assignment_id` và `Message.follow_up_assignment_id` trên mọi tin của request đó (`thread_id` vẫn
  None). Không tạo assignment mới; lần giao việc sau cho cùng agent không mang lượt hỏi tiếp vào trí nhớ của con.
- **Giới hạn:** protocol `decision` không có `ask_parent`/`answer_child` (envelope `_Decision` không đổi). Kiểm bằng model
  scripted (`tests/unit/test_child_parent_dialogue.py`, `tests/integration/test_child_parent_dialogue_flow.py`), chưa
  kiểm với model thật.
