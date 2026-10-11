# SPEC 054 — Chế độ duyệt theo người dùng, tiến độ trực tiếp và câu trả lời đầy đủ trong chat

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): tool `plan` / function `propose_plan` → `plan_update`.

> Bị thay một phần bởi [Spec 062](062-plan-step-cards-parallel-tasks.md) (sửa đổi 10/10/2026): §2 — chế độ duyệt áp cho
> agent bind tool `plan` (thay "agent bật `planning`"); ở `auto` không còn cổng `required`/`min_steps`; cách hiện kế hoạch.

- Trạng thái: **Approved — Project Lead chốt hướng và mọi câu hỏi mở ngày 03/10/2026 (grilling Q1–Q25); cài theo 3 slice (§9).**
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công.
- Người/ngày phê duyệt: chưa có.
- Quyết định nền: [Spec 042](042-plan-and-execute.md) (kế hoạch, `planning` của Template), [Spec 045](045-pause-and-redirect.md)
  (tạm dừng/đổi hướng), [Spec 025](025-run-activity-timeline.md) (dòng hoạt động), [Spec 040](040-agent-pins.md) (preference
  theo người dùng), [ADR 009 — sửa đổi 02/10/2026](../decisions/009-platform-first-scope-reset.md#sửa-đổi-02102026--agent-chỉ-xin-duyệt-bước-rủi-ro)
  (agent chỉ xin duyệt bước rủi ro), [policy decisions](../decisions/policy-framework-decisions.md) (chỉ con người duyệt; duyệt
  không cấp quyền), [ADR 014](../decisions/014-approval-classifier-auto-mode.md) (bộ duyệt tự động duyệt effect thay requester ở
  chế độ Tự động), [review 03/10](../reviews/agent-answer-quality-2026-10-03.md) (R-07).

## Bối cảnh — quan sát 03/10/2026 (S1, vai quản lý đội xe)

Câu S1: "Sáng nay 29/09 tỷ lệ xe sẵn sàng của khu vực Cầu Giấy lúc 06:00 giảm mạnh… Tìm nguyên nhân chính và đề xuất phương
án xử lý cho ca sáng nay."

1. ~90 giây chỉ thấy "A01 đang xử lý…" trong lúc A01 giao A02 xác minh tiền đề; người dùng không biết đang làm gì.
2. Thẻ kế hoạch + một tin nhắn lặp toàn bộ kế hoạch bằng chữ, mở đầu bằng `agent_id` ("gsm-quan-ly-doi-xe đề xuất kế hoạch…");
   hai chỗ để duyệt.
3. Sau khi duyệt, tin "xin bạn duyệt / Cần bạn duyệt" vẫn hiện như đang chờ.
4. Câu trả lời cuối: chat chỉ hiện câu đầu; phân tích đầy đủ chỉ nằm trong phiếu duyệt (một khối dài không cấu trúc).
5. Duyệt khuyến nghị (effect `trinh_phuong_an`) tạo task từ quản lý cho chính quản lý ("Quản lý → Quản lý, Chờ nhận"); workspace
   hiện "Needs action (23)" toàn task tự giao. Người dùng: "i have no idea what im approving here".
6. Tổng ~8 phút, 2 lần duyệt cho một phân tích chỉ đọc.
7. (Project Lead, ảnh chụp S1 03/10/2026) A01 không nói đang làm gì: hơn 5 phút mà người dùng chỉ nhận 3 tin của A01 (không
   tính câu trả lời cuối bị gói vào phiếu duyệt).
8. (Project Lead) Thẻ kế hoạch và khối "A01 đã làm việc với 3 agent" bị ghim ở đầu hội thoại thay vì nằm theo dòng thời gian
   từ trên xuống.

## Hiện trạng

- **Cổng kế hoạch theo Template, không theo người dùng.** `planning` khai ở agent (`template/model.py:89-105`), bỏ khi `off`
  (`template/runtime.py:84`), pin vào snapshot và thành `PlanPolicy` (`harness/coordination/runner.py:379-385`, truyền vào
  graph ở `runner.py:705`). `planning.gate_notice` (`harness/runtime/planning.py:167-198`) chặn việc giao/effect từ đơn vị thứ
  `min_steps` khi `mode: required`; graph định tuyến ở `harness/coordination/graphs.py:2087-2093` và `plan_blocked`
  (`graphs.py:1849-1853`). Kế hoạch luôn chờ proposal `plan.approval` (`harness/runtime/types.py:282`). Graph được dựng một lần
  theo cấu hình agent, không có thông tin về người giao việc.
- GSM: A01 `planning: {mode: required, min_steps: 2}` (`templates/green_sm_fleet/agents/gsm-quan-ly-doi-xe.yaml:24-26`). Parent
  đang đổi tạm sang `off` cho tới khi có chế độ theo người dùng (thay đổi Template, ngoài spec này).
- **Không có preference chung của người dùng.** Chỉ có agent ghim (Spec 040): bảng `agent_pins(org_id, principal_id, …)`
  (`persistence/schema.py:1147-1156`, migration 0032), route `GET/PUT /agent-pins` (`api/v1.py:846-858`), quyền owner rule S2
  `preference.read`/`preference.write` (`governance/auth/actions.py:78-79`). Migration mới nhất 0042.
- **Tin nhắn kế hoạch dùng `agent_id` và lặp kế hoạch.** `plan_question` ghép `agent_id` vào câu (`harness/runtime/planning.py:104-110`,
  mẫu `plan.question` ở `harness/runtime/messages.py:88`, gọi ở `graphs.py:1788`) kèm toàn bộ bước và câu nhắc
  `plan.question_hint` (`messages.py:95`). Web chỉ giữ dòng đầu khi có thẻ kế hoạch (`ConversationView.tsx:707,747`) — dòng đầu
  chính là câu có `agent_id`. Hook đổi id → tên `useHumanizeRefs` (`identityDisplay.tsx:52-61`) không dùng trong `ConversationView`.
- **Tin chờ duyệt cứng chữ "đang chờ".** Message phiếu duyệt ghi sẵn "Đang chờ bạn xem xét đề xuất trong phiếu approval."
  vào nội dung (`backend/persistence/harness_stores.py:133`); nhãn "xin {tên} duyệt" hiện bất kể trạng thái
  (`ConversationView.tsx:730-733`); "Cần bạn duyệt" phụ thuộc `runs[message.run_id]` còn `waiting_human/approval`
  (`ConversationView.tsx:695-698,741-744`) — 03/10 vẫn hiện sau khi duyệt, nguyên nhân (run trong state web chưa cập nhật)
  chưa xác minh.
- **Câu trả lời cuối là chữ ghép.** `_publish_message` (`harness_stores.py:105-135`): kết quả = `summary` + mọi
  `report.observations[].statement` + "Giả thuyết: …" + "Giới hạn: …" nối `\n` thành chữ thường; summary thường đã nhắc lại
  observation nên bị lặp, và giới hạn nổi ngang kết luận. Chờ duyệt effect = question (effect không có) + observation/giả
  thuyết/giới hạn + câu "đang chờ" — **không có `summary`**; phân tích chỉ ở `payload.summary` trong phiếu, hộp cuộn
  `max-h-48` (`ApprovalDialog.tsx:231-232`).
- **Effect tự giao.** `trinh_phuong_an` có `recipient_role: quan-ly-doi-xe` (`templates/green_sm_fleet/effects.yaml:23-27`),
  nên người duyệt (requester) cũng là người nhận task. Platform không kiểm người nhận trùng requester. Parent đang thay bằng
  role `truong-xuong` + effect `giao_viec_xuong` (thay đổi Template, ngoài spec này).
- **Tiến độ.** Event hoạt động có sẵn: `run.step_started/finished`, `tool.call_started/finished`, `sandbox.exec`,
  `assignment.dispatched` (`backend/persistence/run_activity.py:189-273`, contract `api/schemas/events.py`), đọc lại qua
  `GET /runs/{id}/activity` (`api/v1.py:591`). Dòng tiêu đề `ActivityBlock` khi chưa có trao đổi/kế hoạch rơi về
  `activity.working` = "{tên} đang xử lý…" (`ActivityBlock.tsx:127-143`, `i18n/locales/vi.ts:1026`); chi tiết từng bước chỉ
  có trong `RunTimeline` khi mở rộng. Không có event khi kế hoạch đổi (web đọc lại kế hoạch theo thay đổi của run,
  `PlanCard.tsx:59-70`).

## Đề xuất

### 1. Chế độ duyệt theo người dùng

| Chế độ | Giá trị | Hành vi |
| --- | --- | --- |
| **Tự động** (mặc định) | `auto` | Như Claude Code auto mode: phân tích chỉ đọc và giao việc chạy không cần duyệt; kế hoạch (nếu có) tự áp dụng thành checklist chỉ xem (bộ duyệt tự động không xét kế hoạch); **effect do bộ duyệt tự động duyệt hoặc chặn thay requester** (§7, ADR 014), trừ effect luôn cần người duyệt. Agent điều phối nêu giả định thay vì hỏi lại, trừ khi yêu cầu mơ hồ giữa các lựa chọn cho kết quả khác nhau. Không ngưỡng chi phí/số agent. |
| **Duyệt kế hoạch trước** | `plan_first` | Hành vi hiện nay của Spec 042: kế hoạch chờ duyệt trước khi giao việc; mọi effect chờ chính requester. |

Không có chế độ thứ ba ("Thủ công": không duyệt kế hoạch nhưng mọi effect hỏi người) — Project Lead loại 03/10/2026 (Q18).

- **Ai duyệt effect:** `plan_first` → requester. `auto` → bộ duyệt tự động (§7); bị chặn hoặc không có kết luận → về requester.
  **Effect luôn cần người duyệt** (Template đánh dấu, §7) → requester ở mọi chế độ, như ask rule của Claude Code. Giữ ở mọi chế
  độ (người duyệt): approval rule của Template (corpus nhạy cảm, giao việc cho role — ADR 009) và duyệt bước rủi ro của agent
  (ADR 009 sửa đổi 02/10/2026). Cổng "có điều tra không?" (`investigate_gate`, Spec 009 §6) bỏ qua ở `auto` (Q3).
- **Chuyển chế độ:** chip cạnh ô nhập (đổi nhanh như Shift+Tab, lưu theo người) và mục trong Settings (Q6). Template không ép
  được duyệt kế hoạch (Q2); **admin org tắt được `auto` cho cả org** (thiết lập org của Spec 033; tắt thì mọi người trong org
  chạy `plan_first`, chip hiện lý do) (Q14).
- **Lưu theo người dùng:** bảng `user_preferences(org_id, principal_id PK, approval_mode, version, updated_at)` (migration
  0043), FK như `agent_pins`. Không có dòng = `auto`. Route `GET /api/v1/me/preferences`, `PUT /api/v1/me/preferences`
  (`{approval_mode, expected_version}` + Idempotency-Key), quyền `preference.read`/`preference.write` owner rule S2 qua
  `PlatformServices.authorize`, audit `preference.updated`, dòng mới trong `tests/route_authorization.py`. Không có thiết
  lập org/hội thoại.
- **Pin theo request:** lúc tạo request, đọc chế độ của requester và ghi `turn_requests.approval_mode` (migration 0043). Cả cây
  run của request dùng giá trị này (đọc qua request gốc như `PgPauseGate` của Spec 045); đổi chế độ áp dụng cho request kế
  tiếp. Đổi chế độ không bao giờ tự duyệt phiếu đang chờ. `RequestView.approval_mode` để web hiện nhãn; trace LangSmith ghi
  `approval_mode` vào metadata.
- **Routine (A05):** luôn chạy `auto` (không có người tương tác) (Q4); effect qua bộ duyệt tự động — cảnh báo cho chính người
  giám sát của routine được tự duyệt; cảnh báo cho người khác Template đánh dấu luôn cần người duyệt (Q13).

### 2. Quan hệ với Template `planning`, Spec 042, Spec 045, ADR 009

Template `planning.mode` khai **agent có lập kế hoạch không** và sàn khi lập; chế độ người dùng quyết định **kế hoạch có chờ
duyệt không**.

| Template `planning.mode` | `auto` | `plan_first` |
| --- | --- | --- |
| `off` (không khai) | Không kế hoạch; checklist dựng từ hoạt động (§3) | Như `auto` (agent không lập kế hoạch nên không có gì để duyệt); web ghi "agent này không lập kế hoạch" |
| `optional` | Agent lập khi thấy cần → tự áp dụng | Agent lập khi thấy cần → chờ duyệt (như nay) |
| `required` | Từ `min_steps` vẫn bắt có kế hoạch (cổng giữ, để có checklist) nhưng **tự áp dụng**, không chờ | Như nay: chặn tới khi duyệt |

- **Tự áp dụng (`auto`):** `plan_proposal` không tạo proposal/wait; `PlanState` ghi bản đó là `approved` với
  `approval: "auto"`, audit `plan.auto_applied`; luật gắn bước, trạng thái bước của Spec 042 §3, §5 giữ nguyên. Không có tin
  nhắn kế hoạch trong chat; thẻ kế hoạch thành checklist chỉ xem.
- **Bản sửa đổi (Spec 042 §4):** `auto` → áp dụng ngay, checklist hiện diff; `plan_first` → như nay (đổi bước/agent phải duyệt lại).
- **Đổi hướng ở `auto`:** Tạm dừng/Esc + chỉ dẫn (Spec 045; Spec 049 khi có) là cách lái; agent lập lại kế hoạch theo chỉ dẫn
  và bản mới tự áp dụng. Không thêm cơ chế mới.
- **ADR 009 bước rủi ro:** không đổi; bước chỉ đọc vẫn bị trả lại (không tạo phiếu) ở mọi chế độ.
- `planning_option` trong context lượt model (`planning.py:315-322`) thêm `approval: auto|required` để chỉ dẫn platform nói
  đúng "kế hoạch sẽ được áp dụng ngay" hay "chờ duyệt".

### 3. Tiến độ trực tiếp (checklist)

Mỗi request có một khối tiến độ, **thu gọn mặc định thành một dòng trạng thái hiện tại**, mở ra thành checklist:

- **Xác minh trước kế hoạch:** việc giao trước khi có kế hoạch (ví dụ xác minh tiền đề) là một mục: objective rút gọn
  (`objective_preview` của `assignment.dispatched`), trạng thái, và khi xong là câu đầu của `summary` kết quả con. Không có
  nhận diện "tiền đề" riêng — mọi việc giao trước kế hoạch hiện như nhau (core không có logic kịch bản).
- **Các bước kế hoạch** đánh dấu theo `step_statuses` (pending/in_progress/done/partial/failed) của Spec 042.
- **Mỗi agent con đang chạy một dòng:** "{tên hiển thị}: {việc đang làm}", ví dụ "A03: đang xuất trạng thái cổng 04–06h".
  Nguồn: tool đang chạy (`tool.call_started`) hoặc lượt model đang chạy. Để có câu đọc được, lời gọi tool mang trường tùy
  chọn `activity_label` (≤ 80 ký tự, model viết, như `description` của Bash/`activeForm` của todo ở Claude Code); thiếu thì
  dùng tên tool trong danh mục + `args_preview`. Nhãn chỉ để hiển thị, không vào context/evidence.
- **Dòng thu gọn** = mục đang chạy sâu nhất (ví dụ "Bước 2/4 · A03: đang xuất trạng thái cổng 04–06h"); chờ người thì nói chờ
  ai, chờ provider giữ hiển thị Spec 051.
- **Event:** dùng lại event hoạt động hiện có; thêm field `activity_label` (nullable) vào `tool.call_started/finished`; thêm
  event `run.plan_updated {run_id, root_run_id, revision, status, approval}` (retained, chỉ ID) khi kế hoạch được ghi/tự áp
  dụng/đổi trạng thái — kế hoạch tự áp dụng không đổi trạng thái run nên `run.status_changed` không đủ. Web vẫn đọc lại qua
  `GET /runs/{id}/plan` và `/activity` (SSE `Last-Event-ID` + polling dự phòng).

### 3b. Agent điều phối nói đang làm gì (như Claude Code)

Project Lead 03/10/2026: sau khi giao việc, người dùng vẫn hiểu agent đang làm gì — như Claude Code viết một câu ngắn giữa các
lần gọi tool ("Đang kiểm tra…", "Xong, tiền đề đúng — giao 3 agent song song").

- Mỗi lượt của agent gốc có lời gọi tool/giao việc thì kèm **một câu tiến độ** cho người dùng (≤ 160 ký tự): đang làm gì và vì
  sao, hoặc kết quả vừa có ("Tiền đề đúng: 116/136 → 100/136. Đang giao A02, A03, A04 song song."). Protocol native: text
  model trả cùng function call được dùng làm câu tiến độ; nếu model không trả text thì platform dựng câu từ event (giao việc
  cho ai, việc gì; con nào xong kèm câu đầu kết quả).
- Câu tiến độ hiện trong dòng thời gian của hội thoại như tin nhắn nhẹ của agent (không phải tin kết quả, không có nút), cùng
  vị trí theo thời gian với checklist (§3c); không vào history của lượt sau, không vào context/evidence.
- Agent con không nói trực tiếp với người dùng; dòng "{tên}: {việc đang làm}" của §3 là đủ.
- Platform thêm quy tắc chung (không theo use case): lượt có lời gọi tool kèm một câu tiến độ ngắn cho người dùng.

### 3c. Dòng thời gian theo thứ tự (không ghim)

- Câu tiến độ là message loại `progress` lưu trong hội thoại (hiện lại khi tải trang), không vào history của model, không là
  nguồn (Q8). Model đã viết câu cho bước thì platform không dựng thêm câu từ event cho bước đó (Q9).
- Tạm dừng/tiếp tục (Spec 045): khối hoạt động kết thúc tại lúc dừng, chỉ dẫn của người dùng hiện tiếp theo, khối hoạt động mới
  bắt đầu bên dưới (Q10).

- Mọi mục của một request — tin người dùng, câu tiến độ, mục xác minh, thẻ kế hoạch (nếu có), khối hoạt động/checklist, thẻ
  duyệt, câu trả lời cuối — nằm theo **thứ tự thời gian xảy ra**, từ trên xuống; mục mới luôn ở dưới cùng. Không ghim thẻ kế
  hoạch hay khối "đã làm việc với N agent" ở đầu hội thoại hoặc đầu request.
- Khối hoạt động đang chạy nằm ngay dưới mục mới nhất và đi xuống theo tiến độ; xong thì thu gọn tại chỗ.
- Hiện trạng cần ghi rõ ở bước cài: vì sao thẻ kế hoạch/khối hoạt động đang render ở đầu (thứ tự render trong
  `ConversationView.tsx` theo request thay vì theo thời gian).

### 4. Câu trả lời cuối trong chat

- Message kết quả = **`summary` render markdown đầy đủ**, không thu về một câu, không ghép observation/giả thuyết/giới hạn vào
  chữ. Observation, giả thuyết, giới hạn và nguồn hiện trong mục thu gọn **"Chi tiết & nguồn"** dưới tin (dữ liệu cấu trúc trả
  kèm message, ví dụ `MessageView.report`), không phải chữ nối.
- Chờ duyệt effect: tin hiện câu trả lời giống hệt (summary + "Chi tiết & nguồn"); phiếu duyệt chỉ mô tả hành động (§5). Bỏ câu
  cứng "Đang chờ bạn xem xét…" khỏi nội dung (trạng thái chờ do web hiện theo run).
- Hình dạng câu trả lời theo hướng dẫn output của Claude Code: kết luận trước, văn ngắn không mất số liệu, danh sách/bảng cho
  mục liệt kê được, chỉ caveat ảnh hưởng quyết định, nói rõ điều chưa kiểm được, chi tiết thu gọn. Platform thêm đoạn này vào
  chỉ dẫn chung của platform (không theo use case); chỉ dẫn Template do parent đổi riêng.

### 5. Phiếu duyệt nói rõ việc sẽ xảy ra

- Phiếu effect liệt kê cụ thể khi bấm "Duyệt": task nào giao cho ai (tên hiển thị người/role nhận), ghi gì vào đâu (diff Sheet
  hiện có của effect tool), thông báo gửi ai — dựng từ effect catalog + payload, không từ `summary`.
- **Effect tự giao:** platform không chặn (Project Lead Q5 — nhắc việc cho chính mình là hợp lệ); Template tránh khai effect mà
  người nhận trùng requester khi không có ý nghĩa (GSM đã thay `trinh_phuong_an` bằng `giao_viec_xuong`). Câu trả lời chỉ phân
  tích kết thúc không có phiếu.

### 6. Sửa UI

- Tin nhắn agent (kể cả câu do platform dựng) hiện tên hiển thị, không `agent_id`: `plan_question` dùng tên agent từ registry,
  web áp `useHumanizeRefs` cho text message như `ApprovalPanel`.
- Tin chờ duyệt/chờ trả lời đổi ngay khi có quyết định: nhãn "xin … duyệt" thành "đã duyệt/đã từ chối bởi …" theo run/proposal,
  web cập nhật run từ `approval.decided`/`run.status_changed`.
- Có thẻ kế hoạch thì không có tin nhắn lặp kế hoạch; `output.question` đầy đủ chỉ gửi kênh chỉ có chữ (Telegram).

### 7. Bộ duyệt tự động (slice 3, ADR 014)

- **Khi nào:** request `auto`, agent đề xuất effect không đánh dấu luôn cần người duyệt. Effect tool (ghi Sheet) và task/thông
  báo như nhau.
- **Đầu vào:** tin nhắn của requester trong hội thoại (yêu cầu + giới hạn người dùng nói, như "đừng giao việc cho ai"), thẻ
  effect như người duyệt thấy (hành động, người nhận, payload, diff xem trước), một câu lý do của agent. **Không** có kết quả
  tool hay nội dung tài liệu (chống prompt injection) (Q19).
- **Chặn khi:** effect vượt phạm vi yêu cầu (S1 "tìm nguyên nhân và đề xuất" → tự giao việc cho xưởng là vượt), trái giới hạn
  người dùng đã nói, người nhận/đích lạ so với yêu cầu, hoặc có dấu hiệu bị nội dung đọc được dẫn dắt.
- **Kết quả:** duyệt → effect chạy, audit "approved by classifier for <requester>" + lý do, dòng thời gian có mục "Đã tự duyệt:
  … — lý do: …" (không có nút hủy) (Q20). Chặn hoặc không có kết luận → thành phiếu duyệt cho requester như `plan_first`, kèm lý do
  chặn (Q15). 3 lần chặn liên tiếp hoặc 20 lần trong một request → mọi effect còn lại của request về requester (Q21).
- **Model:** model mạnh, mặc định lớp điều phối (`gpt-5.6-terra`), cấu hình trong model catalog của platform (`configs/models.json`,
  không theo Template) (Q22). Lời gọi tính vào usage của request.
- **Template:** effect thêm `always_ask_human: true` (mặc định false); `requires_approval` vẫn bắt buộc như nay và nghĩa là "người
  hoặc bộ duyệt tự động tùy chế độ" (Q12).

### 8. Reasoning effort theo agent (slice 2, Q25)

- Hiện trạng: `reasoning_effort` chỉ có ở mục model catalog (`backend/agents/registry.py:31-33`, gửi `reasoning.effort`); admin
  chỉ chọn được model cho agent.
- Agent config thêm `reasoning_effort` tùy chọn (`minimal`/`low`/`medium`/`high`; trống = theo catalog) — khai được trong Template
  (`agents/*.yaml`) và sửa trong trình sửa agent bởi người có `agent.configure`; lưu, version, audit như các field cấu hình agent
  khác; pin vào snapshot của run như model. Model không nhận `reasoning.effort` thì giữ cơ chế bỏ tham số hiện có (AB-19).
- Bộ duyệt tự động dùng effort của mục catalog của nó.

## Chuẩn ngành (đã tra cứu)

- Claude Code permission modes: `default` (Manual, chỉ đọc chạy không hỏi), `acceptEdits`, `plan`, `auto`, `dontAsk`,
  `bypassPermissions`; Shift+Tab đổi mode trong phiên; mặc định đặt bằng `permissions.defaultMode`, mức người dùng ở
  `~/.claude/settings.json`; "Deny rules block in every mode, including `bypassPermissions`"; managed settings có thể tắt
  auto (`disableAutoMode`) — https://code.claude.com/docs/en/permission-modes . Agent SDK permissions:
  https://platform.claude.com/docs/en/api/agent-sdk/permissions (chưa đọc lại trang này, link do parent cung cấp).
- OpenAI Codex CLI: suggest / auto-edit / full-auto; "writes" mode — tool `readOnlyHint` chạy không hỏi, còn lại cần duyệt
  (https://codex.danielvaughan.com/2026/07/20/writes-mode-permission-primitive-codex-cli-approval-least-privilege/ ;
  https://www.promptlayer.com/glossary/codex-approval-mode — trang sau chưa đọc lại).
- Claude Code todo tracking: todo đi pending → in_progress → completed; `activeForm` hiện khi mục đang `in_progress` —
  https://code.claude.com/docs/en/agent-sdk/todo-tracking . Việc hiện lời gọi tool kèm mô tả ngắn trong lúc chạy là hành vi
  sản phẩm quan sát được, chưa tìm thấy trang docs riêng.
- Claude Code output style Concise: "the first sentence of a response states what happened or what the answer is", bỏ lead-in,
  tường thuật, tóm tắt cuối; vẫn đầy đủ với thông tin cần để hành động an toàn — https://code.claude.com/docs/en/output-styles .

## Ngoài phạm vi

- Chỉ dẫn/skill/effect của Template GSM (A01 `planning: off` tạm, role `truong-xuong`, effect `giao_viec_xuong`, chỉ dẫn hình
  dạng câu trả lời) — parent làm riêng.
- Ngưỡng chi phí/số agent cho `auto`; chế độ "Thủ công" (Q18); Template ép duyệt kế hoạch (Q2); nút hủy effect đã tự duyệt
  (Q20); bộ duyệt tự động xét kế hoạch (Q23); `bypassPermissions` (effect chạy không ai xét).
- Thiết lập chế độ theo org/hội thoại; `/plan` cho một tin nhắn; Spec 049 (gõ để đổi hướng).
- Đổi graph node/edge hay `GRAPH_VERSION`; đổi luật evidence/citation.

## Phạm vi file/module

- Backend: `harness/runtime/planning.py`, `types.py`, `messages.py`, `activity.py`; `harness/coordination/graphs.py`,
  `runner.py`, `orchestrator.py`; `persistence/harness_stores.py`, `run_activity.py`, `schema.py`, preference store mới
  (`persistence/user_preferences.py`); migration 0043+ (chế độ người dùng, `turn_requests.approval_mode`, message `progress`,
  cấu hình agent `reasoning_effort` nếu lưu ở bảng); `template/model.py`, `template/validate.py` (`always_ask_human`, agent
  `reasoning_effort`); `agents/registry.py`; module bộ duyệt tự động mới (slice 3); thiết lập org (Spec 033) cho công tắc tắt
  `auto`; `api/v1.py`, `api/schemas/events.py`, mappers/contract sinh lại; `tests/route_authorization.py`.
- Web: `ConversationView.tsx`, `ActivityBlock.tsx`, `RunTimeline.tsx`, `PlanCard.tsx`, `ApprovalDialog.tsx`, `ApprovalPanel.tsx`,
  composer/`SettingsView.tsx` (nút chọn chế độ — Q1), `api/client` (types sinh lại), `i18n/locales`.
- `templates/`: chỉ thêm `always_ask_human` cho effect cần (slice 3) và test Template tương ứng; không đổi chỉ dẫn GSM.

## Acceptance criteria

1. Người dùng chưa từng chọn chế độ có `approval_mode = auto` (`GET /me/preferences`). S1 (dữ liệu tổng hợp/model scripted) ở
   `auto`: request kết thúc với **0 phiếu duyệt** khi không đề xuất effect, câu trả lời đầy đủ (markdown) là tin cuối trong chat.
2. `plan_first`: cùng kịch bản tái hiện luồng Spec 042 (thẻ kế hoạch chờ duyệt; không việc giao nào vượt ngưỡng trước khi duyệt).
3. `plan_first` + effect: proposal chờ requester. `auto` + effect (slice 3): bộ duyệt tự động duyệt → effect chạy, audit "approved by
   classifier", mục "Đã tự duyệt" trong hội thoại; chặn/không kết luận → phiếu duyệt cho requester kèm lý do; effect
   `always_ask_human` luôn về requester; approval rule Template (corpus nhạy cảm) vẫn chờ người ở `auto`. Slice 2 (chưa có bộ
   duyệt): effect ở `auto` chờ requester.
4. Chế độ lưu theo người: đổi ở phiên/thiết bị A, đọc ở phiên/thiết bị B thấy cùng giá trị; người khác không đọc/ghi được (403);
   PUT sai `expected_version` → 409; có audit `preference.updated`.
5. Đổi chế độ khi request đang chạy không đổi `turn_requests.approval_mode` của request đó và không tự duyệt phiếu đang chờ.
6. `auto` + Template `required`: vượt `min_steps` mà chưa có kế hoạch vẫn bị chặn; kế hoạch được ghi `approval: auto`, không có
   proposal `plan.approval`, có event `run.plan_updated` và audit `plan.auto_applied`.
7. Checklist: mục xác minh trước kế hoạch có objective + câu đầu kết quả; bước kế hoạch đổi trạng thái theo run con; mỗi run con
   đang chạy có một dòng "{tên}: {activity_label hoặc tool}"; mặc định thu gọn một dòng.
8. Không message/nhãn nào trong hội thoại chứa `agent_id` của agent có trong danh bạ.
9. Sau quyết định, tin chờ duyệt không còn "Cần bạn duyệt"/nút duyệt và hiện người quyết định, không cần tải lại trang.
10. Có thẻ kế hoạch thì không có tin nhắn lặp các bước kế hoạch.
11. Tin kết quả và tin chờ duyệt effect không chứa observation/giới hạn nối chữ; chúng nằm trong "Chi tiết & nguồn".
12. Phiếu effect liệt kê người nhận/việc ghi cụ thể; câu trả lời chỉ phân tích không có phiếu.
13. S1 (scripted): mỗi lượt có giao việc/tool của agent gốc tạo đúng một câu tiến độ trong hội thoại (text model hoặc câu
    platform dựng khi model không trả text); câu tiến độ không xuất hiện trong history của request sau.
14. Thứ tự hiển thị trong hội thoại = thứ tự thời gian của các mục (tin người dùng < câu tiến độ < thẻ kế hoạch < checklist <
    câu trả lời cuối); request thứ hai trong cùng hội thoại nằm hoàn toàn bên dưới request thứ nhất; không mục nào bị ghim đầu.

15. Bộ duyệt tự động (slice 3, model scripted): đầu vào không chứa kết quả tool/tài liệu; 3 lần chặn liên tiếp hoặc 20 lần trong
    request → effect còn lại về requester; S1 "tìm nguyên nhân" + agent tự đề xuất giao việc → bị chặn thành phiếu cho requester.
16. Admin org tắt `auto` → request mới của mọi người trong org chạy `plan_first`; chip hiện lý do.
17. Agent có `reasoning_effort` → lời gọi model của run gửi đúng `reasoning.effort`; đổi trong trình sửa agent có version + audit;
    run cũ giữ giá trị đã pin.
18. Tạm dừng rồi tiếp tục: khối hoạt động tách quanh chỉ dẫn của người dùng theo thứ tự thời gian; câu tiến độ còn sau khi tải lại.

## Verification (dự kiến, chưa chạy)

- Unit: `tests/unit/test_plan_and_execute.py` (bảng §2, tự áp dụng, sửa đổi ở `auto`), `test_approval_modes.py` (mới: pin theo
  request, routine `auto`, effect/approval rule ở `auto`, effect tự giao), `test_run_activity.py` (`activity_label`,
  `run.plan_updated`), `test_harness_stores` hoặc `test_message_sources.py` (body = summary, report tách), `test_api_v1_routes.py`,
  `test_route_authorization_table.py`.
- Integration (PostgreSQL): `tests/integration/test_user_preferences.py` (mới, theo `test_agent_pins.py`),
  `test_plan_and_execute_flow.py` (luồng `auto` vs `plan_first`), migration 0043 lên/xuống.
- Web Vitest: `ConversationView.test.tsx` (tên hiển thị, tin chờ duyệt đổi sau quyết định, không lặp kế hoạch, câu trả lời đầy
  đủ + "Chi tiết & nguồn"), `ActivityBlock`/`RunTimeline.test.tsx` (checklist, dòng thu gọn), `PlanCard.test.tsx` (checklist
  tự áp dụng), `ApprovalDialog.test.tsx` (mô tả hành động), `SettingsView.test.tsx` (chọn chế độ).
- Lệnh: `npm run test:api`, `npm run test:db` (cần `npm run db:up`, `npm run db:migrate`), `npm test`, `npm run build`; e2e
  `tests/e2e/chat-approval-task.spec.ts` mở rộng cho `auto` qua `npm run test:e2e`.
- Model scripted và dữ liệu tổng hợp không chứng minh chất lượng câu trả lời của model thật; S1 với model thật kiểm lại bằng tay.

## Câu hỏi mở

Không còn. Project Lead chốt 03/10/2026 (grilling): Q1 chế độ Tự động như Claude Code auto mode (ADR 014); Q2 Template không ép
duyệt kế hoạch; Q3 bỏ `investigate_gate` ở `auto`; Q4 routine luôn `auto`; Q5 không chặn effect tự giao ở platform; Q6 chip +
Settings; Q7 approval rule Template giữ ở mọi chế độ; Q8 câu tiến độ lưu trong hội thoại; Q9 câu của model thắng câu dựng từ event;
Q10 tạm dừng tách khối hoạt động; Q11–Q16, Q19–Q23 bộ duyệt tự động (§7); Q17 ADR 014; Q18 hai chế độ; Q24 thứ tự slice; Q25
reasoning effort theo agent nằm trong spec này (§8).

## 9. Thứ tự cài (slice)

1. **Điều người dùng thấy:** dòng thời gian theo thứ tự (§3c), câu tiến độ (§3b), checklist (§3), câu trả lời đầy đủ + "Chi tiết &
   nguồn" (§4), phiếu mô tả hành động (§5), sửa UI (§6). Không đổi governance.
2. **Chế độ và thiết lập:** chế độ theo người + pin theo request, kế hoạch tự áp dụng, bỏ `investigate_gate` ở `auto`, công tắc org,
   routine `auto`, chỉ dẫn nêu giả định thay vì hỏi ở `auto`, reasoning effort theo agent (§8). Ở slice này `auto` chưa có bộ duyệt
   tự động: effect vẫn chờ requester.
3. **Bộ duyệt tự động** (§7, ADR 014): `always_ask_human`, duyệt/chặn, ngưỡng, mục "Đã tự duyệt", audit.

## Kết quả review

Chưa review.
