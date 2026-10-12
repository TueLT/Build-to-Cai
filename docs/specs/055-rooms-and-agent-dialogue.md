# SPEC 055 — Phòng nhiều người và nhiều agent, trao đổi giữa agent, điều hướng, tóm tắt hội thoại

- Trạng thái: **Implemented — Project Lead chốt Q1–Q32 ngày 04/10/2026; 5 slice cài song song và đã merge (§Kết quả review).
  Còn mở: Q33 (trần ngưỡng compaction cho model cửa sổ 1M), Q34 (trưởng xưởng gọi A01 trong phòng).**
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công.
- Người/ngày phê duyệt: Project Lead, 04/10/2026 (trong trao đổi grilling); văn bản chờ review PR.
- Quyết định nền: [ADR 015](../decisions/015-rooms-and-visible-agent-dialogue.md) (thay hướng "trao đổi giữa agent chỉ xem"
  của Spec 037 và "hội thoại chính sạch" của Spec 040), [Spec 015](015-unified-agent-graph.md) (agent như tool, child không
  nhận history), [Spec 037](037-agent-threads.md), [Spec 040](040-clean-main-conversation.md), [Spec 045](045-pause-and-redirect.md)
  (tạm dừng/đổi hướng cả cây), [Spec 049](049-type-to-redirect.md) (todo), [Spec 050](050-source-handles.md) (handle nguồn,
  trần history), [Spec 054](054-approval-modes-and-live-progress.md) (câu tiến độ, dòng thời gian, chế độ duyệt),
  [ADR 014](../decisions/014-approval-classifier-auto-mode.md), [policy decisions](../decisions/policy-framework-decisions.md).
- Wireframe đã duyệt (Q32): https://claude.ai/artifact/LkgMPrAxVfoEnwe9yedsD1 (riêng tư, của Project Lead).

## Bối cảnh

Project Lead (04/10/2026): hội thoại người ↔ agent điều phối ổn, nhưng agent ↔ agent không hợp hướng UX. Bốn điểm (Q1):

1. Không thấy: việc giao nằm trong một khối hoạt động gập ở cuối dòng thời gian.
2. Cấu trúc: trao đổi giữa agent là trang riêng chỉ xem, mở từ sidebar.
3. Agent không thật sự trao đổi: giao một lần (objective vào, kết quả ra); con không hỏi được cha, cha không gửi thêm được.
4. Muốn một **nhóm chat** nhiều agent + một hoặc nhiều người, lấy cảm hứng từ xAI Grok Bot. Ví dụ của Project Lead:
   A01 "@A02 tìm số xe có mặt sáng nay" → A02 "@A01 đang làm, mình bắt đầu từ sheet trên Drive" → người dùng điều hướng
   "@A02 đừng xem sheet, tìm bảng dữ liệu đội xe".

**Hướng UX (Project Lead, 04/10/2026):** trải nghiệm là sự pha trộn của **xAI Grok Bot** ở tầng platform (phòng/nhóm chat
người + agent, `@`, thấy bàn giao giữa agent, agent là đồng nghiệp có tên trên sidebar) và **Claude Code** ở trải nghiệm
inline trong một hội thoại (dòng việc gọn có dòng trạng thái "⎿" sống, hoạt động tool gập, bấm dòng việc để xem agent đang
làm gì, luồng chính gọn). Đây là tiêu chí phân xử khi spec chưa nói rõ một chi tiết UI.

## Hiện trạng (khảo sát 04/10/2026)

- **Trao đổi = view trên `assignments`**, không có bảng thread; `thread_id = assignment_id`
  (`backend/task_services/agent_threads.py:1-16`). Một trao đổi cho mỗi lần giao; giao lại cùng key thành `key#n`, run con
  mới (`harness/coordination/graphs.py:844-866`).
- **Child nhận** objective, `input_refs`, scope thu hẹp, `history: []` (`harness/coordination/orchestrator.py:379-392`); kết
  quả về cha qua `ChildResult` (`orchestrator.py:887-915`, `harness/runtime/types.py:914-947`); cha `waiting_children` tới
  khi mọi con xong.
- **Không có kênh con ↔ cha.** Con chỉ hỏi được *con người* (`ask_requester`/`request_access`, `graphs.py:1504-1511`); câu
  hỏi nằm ở hội thoại chính (`messages.thread_id = NULL`, `persistence/harness_stores.py:179-187`). Cha không gửi thêm tin
  cho con (Spec 037 ngoài phạm vi).
- **Con không nhớ qua các lượt**; history của model loại `thread_id IS NOT NULL` (`task_services/platform.py:594-665`) —
  gốc rễ R-04 (review 03/10).
- **Con người chỉ xem**: `POST /conversations/{id}/threads/{thread_id}/messages` luôn 409 `agent_thread_read_only`
  (`api/v1.py:303-315`). Tạm dừng/hủy chỉ theo cả request (`api/v1.py:318-396`, Spec 045).
- **Child chạy inline trong lượt cha** (`orchestrator.py:597-623`) — lỗi tool của con làm sập cả cây (R-02, ngoài spec này).
- **Hội thoại một người**: `conversations.created_by` là thành viên duy nhất (`platform.py:339`, `:544`); reply/hủy chỉ
  requester (`platform.py:748`, `:823`). DB bảo đảm **một request active mỗi hội thoại**
  (`persistence/schema.py`, index `uq_turn_requests_one_active_per_conversation`).
- **Trần history**: 40 message / 40.000 ký tự (`platform.py:616-617`, env `CAI_CONTEXT_HISTORY_MESSAGES`/`_CHARS`). Ngày
  04/10 Project Lead nâng env local lên 200 / 160.000 (Q24 a). Chưa có compaction.
- **Web**: `conversationTimeline.ts` chia segment theo tin người dùng, mỗi segment một `ActivityBlock`; `InlineAgentThread`
  là dòng gập; trang trao đổi `AgentThreadView.tsx` chỉ xem, không có khung soạn.
- Migration mới nhất 0045. Danh mục model `configs/models.json` (provider + model, chưa có kích thước context).

## Chuẩn ngành (đã tra cứu 04/10/2026)

| Sản phẩm | Điều lấy |
| --- | --- |
| xAI Grok Bot ([chat & collaboration](https://docs.x.ai/grok-bot/chat-and-collaboration), [giới thiệu](https://x.ai/news/introducing-grok-bot)) | Nhóm 2–6 bot; `@Bot` định tuyến, không nhắc tên thì bot tự quyết; bot nhắn bot bất đồng bộ, "You can see the handoff in the conversation"; "Send another instruction while work is in progress"; "Stop now" không hoàn tác việc đã làm; reply trong thread cho một kết quả/phiếu duyệt để transcript chính gọn; mỗi bot nhớ riêng |
| Claude Code subagents ([docs](https://code.claude.com/docs/en/sub-agents)) | Con chạy context mới với brief rõ; dòng trạng thái từng con; mở transcript của con, gõ vào con đang chạy; `SendMessage` nối lại con đã xong với history của nó; con không hỏi thẳng người, quyền nổi lên kèm tên con |
| Codex subagents ([docs](https://learn.chatgpt.com/docs/agent-configuration/subagents)) | Mỗi con một thread; người/cha điều hướng, dừng con; phiếu duyệt từ thread khác ghi rõ thread nguồn |
| Google A2A ([life of a task](https://a2a-protocol.org/latest/topics/life-of-a-task/)) | Trạng thái `input-required`; việc đã kết thúc không mở lại — việc tiếp theo là Task mới cùng `contextId`, `referenceTaskIds`; kết quả là Artifact, không phải tin chat |
| Slack agent của Customer.io ([docs](https://docs.customer.io/ai/agent/slack/)) | Nhiều người hỏi cùng thread: mỗi request chạy dưới quyền người hỏi; tin của người khác chỉ là tham khảo, "someone else can't redirect your request" |
| Microsoft Copilot trong group chat Teams ([topedia](https://blog-en.topedia.com/2026/05/adding-copilot-as-a-participant-in-teams-chats/)) | Trả lời theo nguồn của người hỏi; câu trả lời trích nguồn mà không phải ai cũng đọc được → người hỏi xem riêng trước rồi chọn chia sẻ |
| Compaction: Claude Code ([morphllm](https://www.morphllm.com/claude-code-auto-compact)), Anthropic API ([docs](https://platform.claude.com/docs/en/build-with-claude/compaction)), OpenAI Responses ([docs](https://developers.openai.com/api/docs/guides/compaction)) | Ngưỡng tính trên **tổng input**; vượt ngưỡng thì tóm tắt **chặn, trong lượt** — không ai cắt bớt history. Claude Code tự tóm tắt gần ~95%, cảnh báo từ ~75–80%; API: ngưỡng do người dùng đặt (Anthropic tối thiểu 50k). Nghiên cứu [Context Rot](https://research.trychroma.com/context-rot), [Lost in the Middle](https://arxiv.org/abs/2307.03172): chất lượng giảm khi input dài, khác nhau theo model — không có con số chung |

## Quyết định (grilling 04/10/2026)

| # | Quyết định |
| --- | --- |
| Q1 | Vấn đề: không thấy, cấu trúc, không trao đổi, không can thiệp được; muốn nhóm chat kiểu Grok Bot |
| Q2/Q6 | Phòng là view chung; **context làm việc của mỗi agent vẫn hẹp**: tin nhắc @nó, tin của chính nó trong phòng, brief. Không agent nào đọc cả phòng |
| Q3/Q21 | Người điều hướng một agent đang chạy bằng nút **Điều hướng** trên dòng việc (hoặc trong khung việc); tin chat thường = việc mới |
| Q5 | Con kẹt thì hỏi **cha** trước; cha trả lời hoặc hỏi tiếp requester |
| Q7 | ~~Tin không nhắc @ → agent chính (lead) của phòng/hội thoại~~ — **thay bởi sửa đổi 04/10/2026** (§Sửa đổi 04/10/2026): việc chỉ bắt đầu khi @ một agent |
| Q8 | Agent @ agent chỉ trong `delegates` — mỗi lần là một lần giao việc, qua admission và thu hẹp scope như hiện nay |
| Q9/Q22/Q23 | Agent chính làm **một việc mỗi requester mỗi phòng/hội thoại riêng**, nhiều requester song song; con không giới hạn (trong budget cây). Agent chính bất đồng bộ hoàn toàn: **todo** |
| Q10.1/Q13 | Phòng khai trong Template (`rooms.yaml`): role, agent, lead; thành viên = người đang giữ role (sống, mất role là mất phòng), vẫn cần `conversation.read`. Hội thoại riêng giữ nguyên |
| Q10.2 | Người @ agent → request mới dưới quyền **người đó** (chế độ duyệt, scope của họ) |
| Q10.3/Q14 | Chỉ requester điều hướng việc của mình; tin của người khác là tham khảo, requester có nút **Áp dụng**. Phải thấy rõ agent đang làm cho ai: chip "cho <Người>", huy hiệu requester trên avatar agent, lọc theo người |
| Q10.4 | Câu trả lời trích nguồn mà một thành viên không đọc được → requester **xem riêng trước**, chọn "Chia sẻ với nhóm" hoặc "Giữ riêng" |
| Q10.5 | Request sau trong phòng thấy các lượt trước của phòng, kiểm lại quyền theo requester hiện tại |
| Q10.6 | Phiếu duyệt hiện cho cả phòng; chỉ người duyệt (rule Template hoặc bộ duyệt tự động của requester) thao tác; người khác thấy "Chờ <tên> duyệt" |
| Q10.7/Q15/Q31 | Agent được @ một người khác requester: người đó phải là thành viên phòng; run chờ như `ask_requester`; requester trả lời thay hoặc bỏ chờ được; câu trả lời là input (không cấp quyền, không là duyệt); không cần duyệt; tối đa **3** câu mỗi request (env) |
| Q12 | Phòng gọn kiểu Claude Code: mỗi việc của agent là một dòng; bấm vào xem agent đang làm gì (bước, tin) |
| Q16 | Câu tiến độ của con: chữ của model, platform bổ sung khi model không viết (như Spec 054 §3b) |
| Q17/Q26 | `@A02 …` ở khung chat chính = việc mới giao thẳng A02 (cần `agent.execute` trên A02), không phải điều hướng |
| Q18 | **Dừng** một con: chỉ con đó dừng, cha nhận `partial` với `failure: stopped_by_user` và làm tiếp |
| Q19 | Cha giao lại cho cùng con ở lượt sau → việc mới **liên kết** việc cũ (`referenceTaskIds`); con mang theo trao đổi cũ của nó trong phòng. **Đã thay bởi [Spec 066](066-task-context-and-parent-messages.md) (sửa đổi 12/10/2026, đã triển khai, chờ duyệt)**: việc mới mặc định ngữ cảnh sạch; chỉ tiếp nối khi cha chỉ rõ `continue_task` (cùng luồng); run pin trước Spec 066 giữ hành vi cũ |
| Q20 | Thuật ngữ: **Phòng**, **Hội thoại riêng**, **Việc của agent** |
| Q24 | Trần history: env 200 / 160.000 ngay (đã làm); trong spec: ngân sách theo token + compaction |
| Q25 | Tin mới khi việc của chính mình đang chạy → **xếp hàng** ("Chờ · bắt đầu sau việc hiện tại") |
| Q27–Q30 | `context_window_tokens` theo model; ngưỡng trên **tổng input** của lượt: mềm 50%, cứng 75% (điểm xuất phát, chỉnh theo đo); tóm tắt nền bằng `gpt-5.6-luna`; chưa xong thì gửi history đầy đủ tới ngưỡng cứng, quá ngưỡng cứng thì **chờ** tóm tắt — không bao giờ cắt; dòng tóm tắt gắn handle nguồn + requester, kiểm quyền từng dòng; mốc "Đã tóm tắt N lượt" xem được, không sửa; eval hội thoại dài làm acceptance |

## Đề xuất

### 1. Phòng và hội thoại riêng (slice 4)

- **Template** thêm `rooms.yaml` (tùy chọn):
  ```yaml
  - id: dieu-hanh-doi-xe
    name: "Điều hành đội xe"
    roles: [quan-ly-doi-xe, truong-xuong]
    agents: [gsm-quan-ly-doi-xe, gsm-tinh-trang-xe, gsm-tram-sac, gsm-cung-cau]
    lead: gsm-quan-ly-doi-xe
  ```
  Validation: role/agent tồn tại trong Template; `lead ∈ agents`; mỗi agent trong `agents` mà lead giao được phải nằm trong
  `delegates` của lead (không bắt buộc ngược lại). Template không có `rooms.yaml` vẫn hợp lệ.
- **`conversations`** thêm `kind` (`direct` | `room`, mặc định `direct`) và `room_id` (NULL với `direct`). Hội thoại phòng có
  ID xác định theo `(org, room_id)`, tạo lười lần đầu thành viên mở phòng; `created_by` = principal hệ thống của org;
  `target_agent_id` = lead.
- **Thành viên** (`_read_conversation`, `is_conversation_member`): `direct` như cũ (`created_by`); `room` = người đang giữ
  một role của phòng theo Template hiện hành, **và** grant `conversation.read` như cũ (hai tầng). Không có bảng participant:
  mất role là mất phòng ngay ở lần kiểm sau.
- **Route mới**: `GET /rooms` (phòng người gọi là thành viên, kèm `conversation_id` nếu đã mở), `POST /rooms/{room_id}/open`
  (bảo đảm hội thoại phòng tồn tại, trả `conversation_id`). Thêm dòng `backend/tests/route_authorization.py`.
- **Sidebar**: nhóm "Phòng" trên danh sách hội thoại riêng.

### 2. Tin nhắn có người nhận và việc của agent (slice 1 sở hữu contract)

- **`messages`** thêm `addressed_to` (JSONB, mặc định `[]`): danh sách ref (`agent:<id>`, `user:<id>`) được @. Người gửi
  composer gửi `mentions`; server chỉ nhận ref là agent của phòng/hội thoại hoặc thành viên phòng.
- **Tin giữa agent** đều có `thread_id = assignment_id` (giữ tên cột; nghĩa mới: tin thuộc **việc của agent** nào) và
  `addressed_to`:
  | Tin | ID ổn định | Tác giả → người nhận |
  | --- | --- | --- |
  | Giao việc | `msg:<run cha>:delegation:<assignment>` | cha → @con, chữ = objective |
  | Câu tiến độ của con | `msg:<run con>:progress:<n>` (mẫu Spec 054 áp cho run con) | con → @cha |
  | Con hỏi cha | `msg:<run con>:ask_parent:<n>` | con → @cha |
  | Cha trả lời con | `msg:<run cha>:answer_child:<assignment>:<n>` | cha → @con |
  | Điều hướng | `msg:<run>:guidance:<n>` | người → @agent |
  | Kết quả của con | `msg:<run con>:final` (đã có) | con → @cha |
- `GET /conversations/{id}/messages` trả cả tin có `thread_id` (kèm `thread_id`, `addressed_to`, `author_ref`); web tự xếp.
  Tin hội thoại chính cũ (`thread_id = NULL`) không đổi.
- **History của model không đổi ở slice 1**: vẫn loại `thread_id IS NOT NULL` và câu tiến độ.

### 3. Giao diện phòng (slice 1)

Theo wireframe đã duyệt:
- Dòng thời gian một cột theo thứ tự: tin người, tin agent chính, **dòng việc của agent** tại lúc giao
  ("● A01 → @A02 Tình trạng xe · <objective>" + dòng phụ "⎿ đang chạy · <tool hiện tại> · N bước" / "⎿ Xong · <câu đầu> ·
  thời lượng" / "⎿ API status: down …" khi backoff), câu hỏi con ↔ cha, tin điều hướng, kết quả của con, phiếu duyệt.
- **Câu tiến độ của con**: nhiều câu liên tiếp của cùng một con gộp thành câu mới nhất trong phòng; mọi câu nằm trong khung việc.
- **Khung việc của agent** (bên phải trên desktop, toàn trang trên điện thoại; thay trang `AgentThreadView`): brief, giao bởi
  ai, cho ai, trạng thái, các bước tool (như dòng hoạt động Spec 025), mọi tin của việc; việc lồng mở được.
- **Cho ai**: chip "cho <Người>" theo màu requester trên dòng việc và tin agent; huy hiệu chữ đầu tên requester trên avatar
  agent đang làm (nhiều huy hiệu khi agent chính làm cho nhiều người); bộ lọc "Lọc theo người" ở đầu phòng. Hội thoại riêng
  ẩn chip (một requester).
- `ActivityBlock` cuối còn một dòng trạng thái chung; không còn liệt kê việc con bên trong.
- Hội thoại cũ hiển thị theo cách mới từ dữ liệu sẵn có (assignment → dòng việc); không backfill message.

### 4. Điều hướng, Dừng, hàng đợi theo requester, giao thẳng (slice 2)

- **Điều hướng**: `POST /runs/{run_id}/guidance` `{text, expected_version}` — chỉ requester của request chứa run; run phải
  thuộc cây đang chạy. Lưu tin `guidance` (addressed_to agent của run), đặt cờ cho **riêng run đó**; runner đưa chỉ dẫn vào
  context ở **bước kế tiếp** của run (không ngắt lời gọi đang chạy — như Spec 045). Run đang chờ con thì chỉ dẫn được giữ tới
  khi run tiếp tục. Dùng lại cơ chế chỉ dẫn của Spec 045 nhưng phạm vi một run.
- **Dừng**: `POST /runs/{run_id}/stop` — run con: dừng ở điểm an toàn kế tiếp, kết thúc `partial` với
  `failure: stopped_by_user`; cha nhận như kết quả con và làm tiếp. Run gốc: như hủy request hiện có.
- **Hàng đợi theo requester (Q9/Q25)**: index unique "một request active" đổi từ `(org, conversation)` sang
  `(org, conversation, requester_id)`. Tin thường khi request của chính mình đang active → request `queued`, web hiện
  "Chờ · bắt đầu sau việc hiện tại". Request của requester khác chạy song song.
- **Giao thẳng (Q17/Q26)**: tin có `@<agent>` (một agent của phòng/hội thoại) → `target_agent_id` = agent đó; cần
  `agent.execute` trên agent đó; history của request = history của agent đó (như hội thoại riêng với agent đó hôm nay).
  ~~Nhắc nhiều agent trong một tin → lỗi 422 `multiple_agent_mentions` ở v1 (mỗi tin một agent).~~ Sửa đổi 04/10/2026: mỗi
  agent được nhắc một request (§Sửa đổi 04/10/2026).
- **Tin của người khác gửi agent đang làm việc cho requester khác (Q10.3)**: lưu như tin phòng thường (không thành chỉ dẫn,
  không tạo request); web của requester hiện **Áp dụng** → gọi route Điều hướng với chữ đó (tác giả chỉ dẫn là requester,
  ghi nguồn tin gốc).

### 5. Trao đổi con ↔ cha và trí nhớ của con (slice 3)

- **Con hỏi cha (Q5)**: tool điều khiển mới `ask_parent(question)` chỉ có ở run con (run gốc không thấy). Run con chuyển
  `waiting_parent`; cha (đang `waiting_children`) được đánh thức một **lượt trả lời** với câu hỏi và context của cha; cha gọi
  `answer_child(assignment, answer)` (chỉ dùng được trong lượt trả lời) → run con tiếp tục với câu trả lời; hoặc cha gọi
  `ask_requester` (hiện có) — câu trả lời của người được chuyển cho con. Lượt trả lời tính vào budget bước của cây. Cha không
  được giao việc mới trong lượt trả lời.
- **Prompt**: hướng dẫn con dùng `ask_parent` thay vì `ask_requester` khi câu hỏi là về phạm vi/ý định của việc được giao;
  `ask_requester` của con vẫn còn cho câu cần chính người (giữ hành vi cũ, câu hỏi hiện kèm tên con).
- **Trí nhớ của con (Q6/Q19)** — *đã thay bởi [Spec 066](066-task-context-and-parent-messages.md) §1–2 (sửa đổi 12/10/2026, đã triển khai, chờ duyệt): mặc định không mang việc cũ; tiếp nối đúng một việc bằng `continue_task`, cùng luồng; ở phòng chỉ tiếp nối việc của cùng requester. Đoạn dưới chỉ còn đúng với run pin snapshot trước Spec 066.*
  Hành vi cũ: history của run con = các tin trong cùng phòng/hội thoại có `addressed_to` chứa con hoặc tác
  giả là con, thuộc các việc **đã xong** trước đó, kiểm lại quyền nguồn theo requester hiện tại, cùng ngân sách history
  (§7). Không có tin của việc khác, không có cả phòng.
- **Liên kết việc**: `assignments` thêm `reference_assignment_ids` (JSONB `[]`); cha giao cho con đã từng làm trong hội thoại
  → platform điền việc gần nhất của cùng agent đích; web hiện "tiếp nối việc trước". *Spec 066 (sửa đổi 12/10/2026): run
  mới chỉ có liên kết khi cha đặt `continue_task`; tự điền chỉ còn ở run pin trước Spec 066.*

### 6. Nhiều người trong phòng (slice 4)

- **Quyền theo người hỏi (Q10.2)**: request trong phòng mang `requester_id` = người gửi; chế độ duyệt pin theo người đó
  (Spec 054); mọi kiểm quyền như hội thoại riêng.
- **History của phòng (Q10.5)**: `history_for_request` trong phòng lấy lượt trước của cùng agent đích **của mọi requester**,
  kiểm nguồn theo requester hiện tại (đã có), **bỏ** tin đang "xem riêng" của người khác (§6 tiếp).
- **Xem riêng trước (Q10.4)**: khi lưu câu trả lời/kết quả trong phòng, tính thành viên không đọc được ít nhất một nguồn trong
  `source_refs`. Có người như vậy → `messages.visibility = 'private'` (cột mới, mặc định `room`): chỉ requester thấy, kèm
  "Chia sẻ với nhóm" / "Giữ riêng". Người khác thấy một dòng "A01 đã trả lời riêng cho <Người>". `POST
  /messages/{id}/share` (chỉ requester) → `room`. Kiểm lúc chia sẻ (thành viên có thể đã đổi).
  **Sửa đổi 06/10/2026 (issue #109, đề xuất — chờ Project Lead duyệt, thay cho câu hỏi U-01):** chia sẻ là quyết định tiết
  lộ của requester. Có thành viên không đọc được nguồn → request phải có `acknowledge_disclosure = true` (thiếu → 409; web
  hỏi xác nhận trước). Sau khi chia sẻ `messages.shared_by`/`shared_at` được ghi (migration 0054) và audit `message.share`
  ghi người chia sẻ cùng danh sách người được đọc dù thiếu quyền nguồn; những người đó đọc được **chữ** của câu trả lời
  nhưng nguồn, báo cáo, file vẫn ẩn theo quyền từng người (`sources_withheld`, web hiện dòng giải thích). Tin chưa chia sẻ
  và quy tắc đưa vào model (history bỏ tin có nguồn requester hiện tại không đọc được) giữ nguyên.
- **Phiếu duyệt (Q10.6)**: thành viên phòng đọc được phiếu; chỉ người duyệt thao tác (giữ `approval_not_member`).
- **Agent hỏi một thành viên (Q10.7/Q15/Q31)**: tool `ask_member(member, question)`; `member` phải là thành viên phòng
  (không phải requester — requester dùng `ask_requester`); run chờ như `ask_requester`, wait có `addressee`; route trả lời
  cho phép `addressee` **hoặc** requester; requester bỏ chờ được. Câu trả lời là input dữ liệu, ghi "Trả lời của <Người>";
  không cấp quyền, không là duyệt; không đi qua bộ duyệt tự động. Tối đa `CAI_MAX_MEMBER_QUESTIONS` (mặc định 3) mỗi request;
  vượt → lỗi tool model thấy được "đã hỏi đủ 3 người; hỏi requester". Người được hỏi nhận thông báo.
- **Thông báo**: người được @ trong phòng nhận thông báo (hệ thống thông báo hiện có).

### 7. Ngân sách history và tóm tắt hội thoại (slice 5)

- `configs/models.json`: mỗi model thêm `context_window_tokens`. `org_model_settings` thêm `compaction_soft_pct` (mặc định
  50) và `compaction_hard_pct` (mặc định 75); admin sửa ở màn cài đặt model hiện có.
- **Ước lượng tổng input của lượt** (system + tools + thẻ outline + history) bằng bộ đếm token sẵn có hoặc ký tự/hệ số
  cấu hình; ghi rõ cách ước lượng trong code.
- **Sau khi một lượt xong**, ước lượng cho lượt kế tiếp vượt ngưỡng mềm → xếp job tóm tắt nền (`model-history-summarizer`,
  `gpt-5.6-luna`, thêm vào `models.json`) cho `(conversation, agent đích)`: tóm các lượt cũ nhất cho tới khi phần còn lại
  dưới ngưỡng mềm.
- **Khi lượt mới bắt đầu**: có bản tóm tắt → history = bản tóm tắt (đã lọc theo quyền) + các lượt sau nó. Chưa có và tổng
  ≤ ngưỡng cứng → gửi history đầy đủ. Chưa có và > ngưỡng cứng → **chờ** tóm tắt (web: "Đang tóm tắt hội thoại…"). Tóm tắt
  lỗi → Spec 051 (thử lại/park); vẫn lỗi → chạy với history đầy đủ tới giới hạn thật của model, quá nữa thì request lỗi rõ
  `history_too_long`. **Không bao giờ cắt lượt cũ.** Trần đếm message (`CAI_CONTEXT_HISTORY_MESSAGES`) bỏ khi bật compaction.
- **Bản tóm tắt** (bảng mới `conversation_summaries`: org, conversation, agent đích, `covers_through_sequence`, `lines`
  JSONB, model, thời điểm): mỗi dòng `{text, source_refs, requester_ref}`; kiểu dòng: hỏi → kết luận, quyết định, việc còn
  mở. Khi đưa vào model: dòng có nguồn requester hiện tại không đọc được thì bỏ; dòng là tin "xem riêng" của người khác thì bỏ.
- **Web**: mốc "Đã tóm tắt N lượt trước · Xem bản tóm tắt" ở vị trí lượt cuối được tóm; xem được, không sửa. Tin gốc vẫn
  trong phòng và audit.
- **Eval hội thoại dài**: script `backend/scripts/eval_long_history.py` (chạy tay, model thật): dựng history 10/25/50/75%
  cửa sổ từ hội thoại tổng hợp, hỏi câu xuyên lượt (dạng S10), chấm đúng/sai theo đáp án; báo cáo kèm số token. Dùng để
  chỉnh ngưỡng mềm. Không đưa vào CI.

### 8. Hành vi không đổi

- Admission, thu hẹp scope, cấm vòng, `delegates` allowlist; "delegation không tăng quyền".
- Approval thuộc run con, không copy proposal lên gốc; chế độ duyệt pin theo request; ADR 014.
- `ChildResult` vẫn là kênh kết quả của con cho cha (Spec 052 artifact).
- Child chạy inline trong lượt cha (R-02 để spec khác).

## Ngoài phạm vi

- Agent chính bất đồng bộ hoàn toàn (Q9 b, todo).
- `@everyone`. (Nhiều agent trong một tin: đã làm — sửa đổi 04/10/2026.)
- Agent tự quyết ai trả lời khi không có @ (Grok). Sửa đổi 04/10/2026: không @ agent thì không agent nào nhận việc.
- Telegram cho phòng; người ngoài org; phòng tạo tay không qua Template.
- R-02 (lỗi tool của con làm sập cây), R-03, R-05.

## Phạm vi file/module (theo slice)

| Slice | Backend | Web | Migration |
| --- | --- | --- | --- |
| 1 Giao diện phòng | `persistence/harness_stores.py`, `persistence/message_kinds.py`, `api/schemas/views.py`, `api/mappers.py`, `task_services/agent_threads.py`, `harness/coordination/graphs.py` (câu tiến độ của con, tin giao việc), `harness/coordination/orchestrator.py` (tin giao việc) | `components/workspace/ConversationView.tsx`, `conversationTimeline.ts`, `ActivityBlock.tsx`, `InlineAgentThread.tsx`, khung việc mới, `AgentThreadView.tsx`, `liveStatus.ts`, `runTree.ts`, `i18n` | 0046 `messages.addressed_to` |
| 2 Điều hướng | `api/v1.py`, `task_services/platform.py` (guidance/stop/queue/mention), `persistence/request_waits.py`, `harness/coordination/runner.py`, `orchestrator.py`, `graphs.py` (đọc chỉ dẫn theo run, dừng con) | nút Điều hướng/Dừng, khung soạn chỉ dẫn, "Chờ · bắt đầu sau…", composer `@` | 0047 index active theo requester, cột cờ chỉ dẫn/dừng theo run |
| 3 Trao đổi con ↔ cha | `harness/runtime/native_protocol.py`, `types.py`, `graphs.py`, `orchestrator.py`, `platform.py` (history của con) | dòng hỏi/đáp con ↔ cha | 0048 `assignments.reference_assignment_ids`, trạng thái `waiting_parent` |
| 4 Phòng nhiều người | `template/model.py`, template loader/validator, `task_services/platform.py` (membership, history phòng, share), route `/rooms`, `ask_member`, thông báo | Sidebar "Phòng", chip/huy hiệu/lọc theo người, xem riêng/chia sẻ, Áp dụng, "Chờ <tên> duyệt" | 0049 `conversations.kind/room_id`, `messages.visibility`, `addressee` của wait |
| 5 Tóm tắt | `configs/models.json`, `task_services/platform.py` (`history_for_request`), job tóm tắt (worker), `org_model_settings`, `backend/scripts/eval_long_history.py` | mốc "Đã tóm tắt", "Đang tóm tắt…", cài đặt ngưỡng | 0050 `conversation_summaries`, cột ngưỡng |

Mỗi slice viết migration với `down_revision = "0045"`; parent nối lại chuỗi 0046 → 0050 khi merge. Cột/tên trong bảng trên
là contract chung — slice không đổi tên cột của slice khác.

## Acceptance criteria

**Slice 1**
1. Khi A01 giao A02, dòng việc "A01 → @A02 <tên> · <objective>" xuất hiện ngay tại vị trí thời gian giao, không nằm trong
   khối cuối; nhiều con song song = nhiều dòng liên tiếp.
2. Dòng việc hiện trạng thái sống (tool hiện tại, số bước), "API status: down" khi backoff, "Xong · <câu đầu> · thời lượng"
   khi xong; bấm mở khung việc với brief, bước, tin.
3. Con viết câu tiến độ → hiện "A02 → @A01 …" trong phòng (gộp câu liên tiếp) và đủ trong khung việc; con không viết →
   platform bổ sung một dòng.
4. Hội thoại cũ (trước migration) vẫn hiện dòng việc từ assignment.
5. History của model không đổi (test hiện có của `history_for_request` vẫn xanh).

**Slice 2**
6. Requester bấm Điều hướng trên A02 đang chạy, gửi "đừng dùng sheet…" → bước kế tiếp của **A02** có chỉ dẫn; A01 và
   con khác không nhận; tin hiện "điều hướng việc của A02".
7. Người không phải requester gọi route điều hướng → 403/404 có audit.
8. Dừng A02 → A02 kết thúc `partial`/`stopped_by_user`, A01 tổng hợp tiếp với con còn lại.
9. Requester gửi tin thường khi việc của mình đang chạy → request `queued`, chạy sau; requester khác trong cùng phòng chạy
   song song.
10. `@A02 …` trong khung chính → request mới `target_agent_id = A02`; thiếu `agent.execute` → 403.

**Slice 3**
11. Con gọi `ask_parent` → tin "A02 → @A01 …" hiện trong phòng, A01 trả lời (`answer_child`) → A02 chạy tiếp với câu trả
    lời; hoặc A01 hỏi requester và câu trả lời tới A02.
12. Lượt trả lời của cha tính vào budget cây; cha không giao việc mới trong lượt đó.
13. Lượt sau A01 giao lại A02 → A02 thấy trao đổi cũ của nó (đã kiểm quyền), `reference_assignment_ids` trỏ việc cũ; S10
    "cùng nguyên nhân" không còn thiếu nguồn vì A02 không nhớ (kiểm bằng model thật, ghi kết quả).

**Slice 4**
14. Template có `rooms.yaml` → người giữ role thấy phòng trong sidebar; người không giữ role → 404 có audit; mất role → mất
    quyền ở lần đọc sau.
15. Hai người hỏi A01 trong cùng phòng → hai request song song, mỗi request dưới quyền người hỏi; chip/huy hiệu/lọc đúng người.
16. Câu trả lời trích nguồn mà thành viên khác không đọc được → chỉ requester thấy, có Chia sẻ/Giữ riêng; người khác thấy
    dòng "đã trả lời riêng"; history của request người khác không chứa nó.
17. A01 `ask_member(Trưởng xưởng)` → Trưởng xưởng nhận thông báo, trả lời được; requester trả lời thay được; câu hỏi thứ 4
    trong request → lỗi tool.
18. Thành viên không phải người duyệt thấy phiếu "Chờ <tên> duyệt", không thao tác được.

**Slice 5**
19. `context_window_tokens` có cho mọi model trong `models.json`; ngưỡng mềm/cứng đọc từ `org_model_settings` (mặc định
    50/75).
20. Hội thoại vượt ngưỡng mềm → job tóm tắt chạy nền sau lượt; lượt kế tiếp dùng bản tóm tắt + lượt mới.
21. Vượt ngưỡng cứng khi chưa có bản tóm tắt → lượt chờ, web "Đang tóm tắt hội thoại…"; không lượt nào bị cắt (test).
22. Dòng tóm tắt có nguồn requester hiện tại không đọc được → không vào model (test).
23. Mốc "Đã tóm tắt N lượt" hiện và mở xem được.
24. `eval_long_history.py` chạy được và in bảng đúng/sai theo % cửa sổ + token.

## Verification (dự kiến, chưa chạy)

- Trong lúc làm: chỉ test bị ảnh hưởng. Trước merge (parent): `npm run test:api`, `npm run test:db`, `npm test`,
  `npm run build`, từng suite một.
- Test mới mỗi slice: unit (message kinds, history của con, ước lượng ngưỡng, tóm tắt lọc quyền), integration (guidance/stop/
  queue theo requester, ask_parent, phòng + membership theo role, share, ask_member, compaction chặn), Vitest (dòng việc,
  khung việc, chip/lọc, xem riêng, mốc tóm tắt).
- Kiểm tay với model thật trên stack local: S1 trong phòng "Điều hành đội xe" với hai người mẫu.

## Câu hỏi mở

- Eval hội thoại dài (§7) là việc của platform hay team AI (AGENTS.md: "Eval runner do team AI làm")? Spec giữ một script
  chạy tay tối thiểu làm acceptance theo Q28; đổi chủ khi Project Lead quyết.

## 10. Thứ tự cài (slice)

Năm slice cài **song song** (Project Lead, Q11) trên worktree riêng; parent merge theo thứ tự 1 → 2 → 3 → 4 → 5, nối lại
migration, giải xung đột (`graphs.py`, `orchestrator.py`, `platform.py`, `ConversationView.tsx` dùng chung).

## Kết quả review

Merge 04/10/2026 (5 slice, migration 0046 → 0050, một head). Suite đầy đủ chạy một lần trên checkout chính sau merge:
`npm run test:api` 1699 passed, 3 skipped; `npm run test:db` 627 passed; `npm test` 332 passed (47 file); `npm run build`
OK. `App.test.tsx` lỗi timeout một lần trong lượt chạy theo file, chạy lại riêng file 9/9.

Lệch so với spec (đã chấp nhận khi merge):
- Tin giao việc ghi ở `PgRunActivity.delegation_dispatched` (cùng transaction với `assignment.dispatched`), không ở `orchestrator.py`.
- Chip/huy hiệu/lọc theo người chỉ hiện khi `conversation.kind = 'room'`, màu theo `color_index` của thành viên.
- Dừng run con: run `succeeded` + `partial.reason = stopped_by_user` (không có `failure`); dừng run gốc đang chạy → cả cây dừng
  êm, request kết thúc với câu trả lời một phần.
- `ask_parent` tối đa 3 lần mỗi run con (hằng số); con chờ cha mà cha kết thúc → `failed` `parent_ended`.
- `rooms.yaml` có khóa gốc `rooms:`; người tạo hội thoại phòng là principal `system:<org>`.
- Compaction: thêm bảng `conversation_summary_jobs`, cột `turns_covered`, `run_usage.first_input_tokens`; env
  `CAI_HISTORY_COMPACTION` (mặc định bật); khi bật, bỏ cả trần ký tự và trần số message.

Chưa kiểm/còn thiếu:
- Acceptance 13 (S10 với model thật) và `eval_long_history.py` với model thật chưa chạy.
- `models.json`: cửa sổ 1.050.000 token → ngưỡng 50% ≈ 525k token, compaction gần như không kích hoạt (Q33).
- Trưởng xưởng chỉ có `agent.execute` trên A02 → gửi tin cho A01 trong phòng bị 403 (Q34).
- File đính kèm trong phòng bị từ chối (quyền file theo `created_by`); Dừng không hủy việc giao cho người của run con.
- TaskPanel mở toàn trang (route cũ) không có thông tin phòng nên ẩn chip "cho …".

## Sửa đổi 04/10/2026 — việc chỉ bắt đầu khi @ một agent (thay Q7)

Project Lead quyết định 04/10/2026, thay Q7 ("tin không nhắc @ → lead") và luật "mỗi tin một agent" của §4:

- **Phòng:** agent nhận việc là các `agent:<id>` trong `mentions` (ở bất kỳ vị trí nào trong chữ). Mỗi agent được nhắc →
  **một request riêng** (thứ tự nhắc), cùng trỏ **một** tin (`turn_requests.message_id`; `messages.request_id` = request
  đầu tiên). Mỗi request theo luật hàng chờ theo requester, `agent.execute` trên từng agent (403), agent bị tắt (409),
  agent ngoài phòng → 422 `agent_not_in_room`. Bỏ 422 `multiple_agent_mentions`.
- **Không nhắc agent nào và không hỏi tiếp → tin chỉ được lưu và hiện** (người nói chuyện với nhau), không request, không
  về lead. `@người` vẫn thông báo. Người gửi chỉ cần là thành viên phòng có `conversation.read` (audit kèm digest của tin);
  tin tạo request vẫn cần `conversation.write` như cũ.
- `PostMessageCommand.target_agent_id` thành tùy chọn: phòng chỉ dùng cùng `follow_up_assignment_id` (hỏi tiếp trong
  luồng, luật cũ); hội thoại riêng vẫn bắt buộc (thiếu → 422 `target_agent_required`), có agent được nhắc thì các agent đó
  là đích như trước.
- `AcceptedRequest`: `request_id` = request đầu tiên hoặc None, thêm `request_ids` (mọi request, thứ tự nhắc), `status`
  `"queued"` | `"posted"` (chỉ lưu tin). Idempotency-Key giữ cả bộ: gửi lại trả đúng bộ request đó.
- History: tin nhắc nhiều agent vào history của **từng** agent đó đúng một lần (join theo `turn_requests.message_id`).
  Trả lời câu hỏi của agent vẫn qua route trả lời wait (không đổi; không phụ thuộc lead).
- `rooms.yaml` vẫn khai `lead` (hiển thị, `conversations.target_agent_id` của phòng); không còn là đích mặc định.
- Test: `tests/integration/test_rooms.py::test_room_message_starts_work_only_for_mentioned_agents`,
  `test_run_steering_flow.py::test_direct_mention_targets_the_agent_and_needs_agent_execute`, `tests/unit/test_api_schemas.py`.
