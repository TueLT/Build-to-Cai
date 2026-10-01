# SPEC 037 — Trao đổi giữa agent (agent thread), chỉ xem với con người

- Trạng thái: **Draft (đã cài đặt, chờ Project Lead duyệt)**. Project Lead chọn phương án 1: việc của agent con nằm trong
  trao đổi giữa agent; hội thoại của người chỉ còn tin của agent gốc, thẻ giao việc, và câu hỏi/phiếu duyệt của agent con.
  Project Lead đã trả lời Q37.1–Q37.5 (mục "Quyết định").
- Nhánh: chưa tạo.
- Quyết định nền: [Spec 015](015-unified-agent-graph.md) (graph hợp nhất, assignment cha → con),
  [Spec 025](025-run-activity-timeline.md) (dòng hoạt động của run), [basic-conversation-flows](../implementation/basic-conversation-flows.md)
  (history của model, reply đúng wait), [followup-delegation-flow](../implementation/followup-delegation-flow.md)
  (approval thuộc run con, root chờ children), policy decisions (mọi route qua `PlatformServices.authorize`).
- Tham khảo: xAI Grok Bot — bot nhắn nhau bất đồng bộ, người xem được phần bàn giao trong hội thoại, nhóm chat liệt kê
  trên sidebar cạnh bot.

## Mục tiêu

1. Khi agent giao việc cho agent khác, có một **trao đổi giữa hai agent**: việc giao (objective), câu hỏi của agent con và
   câu người trả lời, việc agent con giao tiếp (agent cháu có trao đổi riêng), kết quả hoặc lỗi. Con người chỉ xem.
2. Hội thoại của người gọn lại: tin của người, câu hỏi và câu trả lời cuối của agent gốc; mỗi lần giao việc là một thẻ
   "A01 giao việc cho A02 → Xem trao đổi" có trạng thái (đang làm / chờ người / xong / một phần / lỗi).
3. Câu hỏi (wait input/access) và phiếu duyệt của agent con **vẫn ở hội thoại chính**, ghi rõ agent nào hỏi
   ("A03 Hạ tầng sạc hỏi"); người trả lời như hiện nay (đúng wait/revision, resume cùng run con).
4. Trao đổi mở được từ sidebar (dưới hội thoại của nó, lồng theo cấp) và có URL riêng.

## Ngoài phạm vi

- Con người gửi tin vào trao đổi, hay agent cha gửi thêm tin cho agent con sau khi giao (harness hiện giao một lần).
- Đổi objective/payload của run con (giữ nguyên). History của agent gốc chỉ đổi đúng một điểm: không còn message của
  trao đổi (§3).
- Hiện từng lời gọi tool trong trao đổi: chi tiết ở dòng hoạt động (Spec 025), trang trao đổi có nút "Xem các bước".
- Trao đổi cho việc giao cho người (human task): vẫn là task (Spec 009 §3); trong trao đổi chỉ có mục trỏ tới.
- Chỉ báo "chưa đọc" lưu ở server.

## 1. Mô hình dữ liệu

**Quyết định:** trao đổi giữa agent là **assignment giao cho agent** (`assignments.assignee_kind = 'agent'`), suy ra lúc
đọc; `thread_id` = `assignment_id`. Không thêm bảng trao đổi, không thêm dòng `conversations` kiểu `agent_thread`.
Message dùng lại bảng `messages` với một cột mới chỉ định chỗ hiển thị.

| Cần | Lấy từ |
| --- | --- |
| Run cha → run con, việc giao, trạng thái giao | `assignments` (`parent_run_id`, `child_run_id`, `objective`, `status`, `result`) |
| Hội thoại của người (sidebar, quyền) | `runs.conversation_id` của run cha (run con cùng hội thoại) |
| Hai agent | `runs.agent_id` của run cha, `assignments.target_agent_id` |
| Trạng thái | run con (`waiting_human` + `wait_reason`, `failed`/`cancelled`) và `assignments.result` (`partial` của Spec 036) |
| Lồng nhau | trao đổi cha = assignment có `child_run_id` = `parent_run_id` của trao đổi này |
| Nội dung | `messages` của hội thoại có `run_id` = run con, hoặc `thread_id` = trao đổi |

Lý do không dùng dòng `conversations` kiểu `agent_thread`:

- Giữ message kết quả trong dãy `sequence` của hội thoại người là cách đơn giản nhất (một khóa hội thoại, ID ổn định,
  lineage nguồn và backfill như cũ); tách khỏi history bằng bộ lọc `thread_id IS NULL` (§3). Dòng `conversations` riêng
  sẽ cần dãy, khóa và đường đọc riêng.
- Mọi đường đọc/ghi hội thoại (danh sách, gửi tin, tải file, hàng chờ, membership, Telegram) sẽ phải chặn thêm kiểu mới.
- Suy ra từ assignment thì dữ liệu cũ có trao đổi ngay (§7), không có bản ghi thứ hai phải đồng bộ với assignment.

**Migration 0031** (`0031_agent_threads.py`): `messages.thread_id TEXT NULL` + index `(org_id, thread_id) WHERE
thread_id IS NOT NULL`. `thread_id` khác NULL = message **chỉ hiện trong trao đổi đó**; NULL = hội thoại chính như trước.
Không FK (bảng `assignments` không có unique `(org_id, assignment_id)`; `child_run_id` cũng không FK); service kiểm cùng
org. Số 0031 vì Spec 036 dùng 0030 trên nhánh khác; gộp hai nhánh thì đổi `down_revision` của 0031 thành `"0030"`.

## 2. Chỗ hiển thị

| Nội dung | Hội thoại chính | Trao đổi |
| --- | --- | --- |
| Tin người gửi, câu hỏi/câu trả lời cuối của agent gốc | Có | — |
| Việc agent cha giao (objective) | Thẻ giao việc + trạng thái | Mục đầu tiên (`handoff`, từ assignment) |
| Câu hỏi (input/access) của agent con | Có, nhãn "{agent} hỏi" + link trao đổi | Nhắc lại, "ở hội thoại chính" |
| Phiếu duyệt của agent con | Có, nhãn "{agent} xin duyệt" + nút mở phiếu như cũ | Nhắc lại |
| Câu người trả lời agent con | Có, nhãn "Trả lời {agent}" | Nhắc lại (`reply`) |
| Kết quả cuối của agent con | — | Có (`result`, giữ nguồn/citation) |
| Run con lỗi/bị hủy | Trạng thái trên thẻ | `failure` + mã lỗi |
| Agent con giao tiếp (agent cháu / người) | Dòng trong khối hoạt động | `delegation` trỏ trao đổi con / `human_task` trỏ task |

Ghi chỗ hiển thị: `PgRunStore._publish_message` (persistence) gắn `thread_id` = assignment của run con khi run con có
`parent_run_id` công bố kết quả cuối (`msg:<run>:final`). Câu hỏi, phiếu duyệt, reply không đổi. Không đổi harness/runner.

## 3. Trao đổi không vào history của model (Q37.3)

Quyết định của Project Lead: **message của trao đổi giữa agent không bao giờ vào history của bất kỳ model nào.**

- `history_for_request` (nguồn duy nhất dựng history từ message cho model; worker gọi khi nhận lượt mới) có bộ lọc tường
  minh `messages.thread_id IS NULL`. Lượt sau của agent gốc chỉ thấy message của hội thoại chính (tin của người, câu trả
  lời của agent gốc, câu hỏi/phiếu duyệt của agent con đã hiện ở hội thoại chính như trước).
- Agent gốc nhận kết quả của agent con **chỉ qua kênh kết quả con** (`ChildResult`: summary, citation, evidence) trong
  chính run đã giao việc, như Spec 015 Q15.12. Lượt sau không đọc lại kết quả con từ history.
- Agent con chỉ nhận objective/input_refs/scope (history rỗng). Khi tiếp tục cùng assignment (sau khi người trả lời câu
  hỏi của nó) nó chỉ thấy phần trao đổi của chính nó trong state của run con (câu nó hỏi + câu trả lời), không bao giờ
  thấy history của hội thoại người.
- Việc giao (`handoff`) đọc từ assignment, không ghi thành message.
- Đổi so với bản trước của spec: trước đây lượt sau của agent gốc còn nhận kết quả của agent con qua history (vì message
  kết quả mang `request_id` của lượt gốc). Nay không còn.
- Đã biết, giữ như trước: câu hỏi của agent con nằm ở hội thoại chính (`thread_id` NULL, mang `request_id` của lượt gốc)
  nên vẫn vào history lượt sau của agent gốc; câu người trả lời agent con không vào (không gắn request).

Cơ sở trong ngành: subagent của Claude Code chạy trong context riêng, agent cha chỉ nhận báo cáo cuối, transcript của
subagent lưu riêng (sidechain) — https://docs.claude.com/en/docs/claude-code/sub-agents ; hệ thống nghiên cứu nhiều agent
của Anthropic: agent con làm việc trong context riêng và chỉ trả kết quả đã cô đọng cho agent điều phối —
https://www.anthropic.com/engineering/multi-agent-research-system .

**Có nên vẫn lưu kết quả con trong dãy message của hội thoại người?** Lý do ban đầu (giữ history không đổi) không còn,
nhưng vẫn giữ vì đơn giản nhất: một bảng, một khóa hội thoại để đánh `sequence`, ID message ổn định và lineage nguồn
không đổi, event `message.created` và backfill như cũ; bộ lọc `thread_id IS NULL` đủ để tách khỏi history và khỏi
`GET .../messages`. Tách sang dãy/bảng riêng cần thêm khóa và đường đọc mà không đem lại gì thêm.

Test: `tests/integration/test_agent_threads.py` — lượt sau của agent gốc có history = chỉ message hội thoại chính (không
có kết quả của hai agent con), khớp `history_for_request`; lượt tổng hợp của agent gốc và của agent con nhận kết quả qua
`child_results`; agent con có history rỗng và đúng objective; agent con tiếp tục sau câu trả lời chỉ thấy câu nó hỏi + câu
trả lời.

## 4. API

Mỗi route đi qua `PlatformServices.authorize` (đọc hội thoại: thành viên + `conversation.read`, có audit) và có dòng trong
`backend/tests/route_authorization.py`. Service: `backend/task_services/agent_threads.py`.

- `GET /conversations/{conversation_id}/threads` → `AgentThreadPage` (`AgentThreadSummary`: `thread_id`,
  `parent_thread_id`, `depth`, `root_run_id`, `request_id`, `parent_run_id`, `child_run_id`, `from_agent_ref`,
  `to_agent_ref`, `objective_preview`, `status`, `wait_reason`, `message_count`, `created_at`, `updated_at`). Mọi cấp,
  theo thứ tự giao việc; phân trang theo T08 (mặc định 50, tối đa 100).
- `GET /conversations/{conversation_id}/threads/{thread_id}` → `AgentThreadView` = summary + `objective` + `items`
  (`AgentThreadItem`: `kind` ∈ `handoff | delegation | human_task | question | approval | reply | result | failure`,
  `author_ref`, `text`, `source_refs`, `attachments`, `in_main_conversation`, `to_agent_ref`, `sub_thread_id`, `task_id`,
  `failure_code`). Trao đổi không thuộc hội thoại này → 404. Nội dung dựa trên nguồn viewer không còn `source.read` bị ẩn
  như history.
- `POST /conversations/{conversation_id}/threads/{thread_id}/messages` → luôn **409 `agent_thread_read_only`** sau khi
  kiểm quyền đọc (người không đọc được hội thoại nhận 403/404 như GET). Không ghi gì.
- `ConversationView.thread_count`: số trao đổi của hội thoại (sidebar chỉ hiện nút mở khi > 0).
- `Message.kind` (`message | result | question | approval`, theo ID ổn định của message) và `Message.thread_id` (trao
  đổi của run con mà message thuộc về: câu hỏi/duyệt của agent con, câu người trả lời). `GET .../messages` không còn trả
  message có `messages.thread_id` (kết quả của run con).
- "Đang ở chỗ ai" (Q37.2): `with_state` + `with_ref`, suy ra từ trạng thái run cha/run con/assignment/wait, không lưu
  riêng: `working` (agent con đang làm), `delegating` (agent con chờ việc nó giao tiếp), `answer` (chờ requester trả lời,
  `with_ref` = requester), `approval` (chờ người duyệt của phiếu, `with_ref` = người duyệt nếu có), `synthesizing` (đã có
  kết quả/lỗi, run cha chưa kết thúc: chờ agent cha tổng hợp), `done`, `stopped` (lỗi/hủy và run cha đã kết thúc).
- `result_preview` (Q37.4): ≤ 160 ký tự đầu của kết quả cuối của agent con; None khi chưa có, hoặc khi viewer không còn
  `source.read` trên nguồn của kết quả (kiểm có audit như history).
- Trạng thái trao đổi: `waiting_human` khi run con chờ người; `failed` khi run con `failed`/`cancelled` hoặc kết quả con
  lỗi; `partial` khi kết quả con có `partial` (Spec 036); `done` khi có kết quả/run con `succeeded`; còn lại `working`.

## 5. Cập nhật (stream)

Không thêm event. `message.created`, `run.status_changed`, `assignment.completed` tăng `revision` của stream nên sidebar,
thẻ giao việc và trang trao đổi đọc lại; trang trao đổi còn đọc lại khi dòng hoạt động của cây run báo thay đổi (Spec
025, `subscribeActivity`). Stream lỗi (`fallback`) thì polling theo `VITE_CAI_POLL_INTERVAL_MS`. Stream vẫn dùng
`Last-Event-ID`.

## 6. Web

- **Sidebar:** hội thoại có trao đổi có nút ▸ ("Trao đổi giữa agent của hội thoại này (n)"); mở ra là danh sách lồng theo
  cấp "{agent cha} → {agent con}" + nhãn trạng thái + chấm "có cập nhật mới". Hội thoại đang xem tự mở. Danh sách chỉ
  tải khi mở. Chấm cập nhật so `updated_at` với lần xem cuối lưu trong `localStorage` của trình duyệt (lỗi storage thì
  bỏ qua).
- **URL:** `/conversations/<id>/threads/<thread_id>`.
- **Trang trao đổi:** tiêu đề "{A} → {B}", nhãn trạng thái, banner "Trao đổi giữa agent — chỉ xem" (câu hỏi/phiếu duyệt
  ở hội thoại chính), bản ghi kiểu chat (agent giao việc bên phải, agent nhận việc và người trả lời bên trái), mục giao
  tiếp có "Xem trao đổi →", mục ở hội thoại chính có link quay về, nút "Xem các bước của {B}" (dòng hoạt động của run con),
  nút "Trao đổi cấp trên" khi lồng. Không có khung soạn tin.
- **"Đang ở chỗ ai"** (Q37.2) trên dòng sidebar, thẻ giao việc và tiêu đề trang trao đổi: "A02 đang làm", "A02 đang chờ
  việc đã giao tiếp", "chờ bạn trả lời" / "chờ {người} trả lời", "chờ bạn duyệt" / "chờ {người} duyệt" / "chờ người
  duyệt", "chờ A01 tổng hợp", "xong", "đã dừng" ("bạn" khi `with_ref` là người đang xem).
- **Hội thoại chính:** khối hoạt động thay dòng kết quả của run con bằng thẻ giao việc + trạng thái + "Xem trao đổi →";
  câu hỏi/phiếu duyệt của agent con có nhãn "{agent} hỏi" / "{agent} xin duyệt" và link trao đổi; câu người trả lời có
  nhãn "Trả lời {agent}". Bảng "Tiến độ/Đầu ra" (Q37.4): mục "Kết quả của agent con" có một dòng mỗi trao đổi của yêu
  cầu gần nhất — agent, trạng thái, trích đoạn `result_preview`, "đang ở chỗ ai" — bấm để mở trao đổi; không chép toàn văn.
- vi/en đủ key (`threads.*`).

## 7. Dữ liệu cũ

Trao đổi suy ra từ assignment nên mọi cây run cũ có trao đổi ngay. Migration 0031 gắn `thread_id` cho kết quả cuối đã có
của run con (`msg:<run>:final` của run có `parent_run_id` và có assignment), nên hội thoại cũ cũng chỉ còn câu hỏi/duyệt
của agent con. Downgrade bỏ cột: kết quả của run con hiện lại ở hội thoại chính.

## 8. Kiểm chứng

- `backend/tests/integration/test_agent_threads.py`: trao đổi theo delegation (lồng hai cấp), kết quả con chỉ ở trao đổi,
  câu hỏi của run con ở hội thoại chính có nhãn/`thread_id`, reply resume đúng run con (không tạo request mới), phiếu duyệt
  của run con (không copy lên gốc) và quyết định resume run con, POST bị 409, quyền (không phải thành viên 403, trao đổi
  của hội thoại khác 404), history của model không chứa message của trao đổi (§3), "đang ở chỗ ai" và trích đoạn kết
  quả, backfill của migration.
- `backend/tests/unit/test_agent_threads.py` (trạng thái, "đang ở chỗ ai", loại message), route-coverage có 3 route mới.
- Web: `Sidebar.test.tsx` (danh sách lồng, trạng thái, "đang ở chỗ ai", chấm cập nhật, mở trao đổi),
  `AgentThreadView.test.tsx` (chỉ xem, không có khung soạn, thứ tự mục, link), `ConversationView.test.tsx` (nhãn agent
  hỏi, trả lời ai, thẻ giao việc + "chờ A01 tổng hợp"/"chờ bạn trả lời", dòng kết quả con trong bảng Tiến độ/Đầu ra).
- Model scripted, dữ liệu tổng hợp của Template mẫu; không phải bằng chứng chất lượng trả lời của model thật.

## Quyết định (Project Lead)

- Q37.1 (ai được xem): giữ như đã cài — người đọc được hội thoại (hiện là người tạo). Quản trị xem qua dashboard quản trị
  hiện có (Spec 013), không thêm quyền xem trao đổi riêng.
- Q37.2 (người phụ trách mỗi chặng): không thêm khái niệm/bảng; thêm nhãn suy ra "đang ở chỗ ai" (§4, §6).
- Q37.3 (history): message của trao đổi không bao giờ vào history của model; bộ lọc tường minh (§3).
- Q37.4 (bảng Tiến độ/Đầu ra): mỗi kết quả con một dòng (agent, trạng thái, trích đoạn) trỏ tới trao đổi (§6).
- Q37.5 (chưa đọc): giữ theo trình duyệt (`localStorage`).

## Đã biết

- Telegram chỉ nhận tin của hội thoại chính nên không còn nhận kết quả của agent con. Tạm chấp nhận (Project Lead).

## Hướng sau (ngoài phạm vi)

- Mẫu **handoff** kiểu OpenAI Agents SDK: hội thoại chuyển hẳn sang agent mới, agent đó nói chuyện trực tiếp với người
  dùng (khác delegation hiện tại, nơi agent gốc giữ hội thoại và agent con làm việc trong trao đổi riêng). Project Lead
  ghi nhận là tính năng có thể làm sau; chưa thiết kế.
- Agent cha gửi thêm tin cho agent con sau khi giao (follow-up): nếu làm, tin đó cũng là message của trao đổi nên theo §3
  không vào history của agent gốc.
