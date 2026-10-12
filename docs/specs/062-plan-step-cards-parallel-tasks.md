# SPEC 062 — Kế hoạch dạng chữ + thẻ bước, nhiều việc song song mỗi người, thẻ việc ghim

> Tên tool đổi theo [Spec 063](063-tools-skills-naming-and-capabilities.md): tool `plan` / function `propose_plan` → `plan_update`, `join_task` → `task_join`, `load_skill` → `skill_load`, skill `lap-ke-hoach` → `planning-work`.

- Trạng thái: **Draft — chờ Project Lead duyệt**. Quyết định thiết kế chốt với Project Lead ngày 10/10/2026 (mục
  "Quyết định"); văn bản chờ review.
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: platform (BE + FE)
- Người/ngày phê duyệt: chưa có
- Sửa đổi: [Spec 042](042-plan-and-execute.md) (cách hiện kế hoạch; sửa đổi 10/10: bỏ khối `planning:` và cổng kế
  hoạch — kế hoạch là tool `plan` + skill), [Spec 054](054-approval-modes-and-live-progress.md) §2,
  [Spec 055](055-rooms-and-agent-dialogue.md) Q9/Q25 (hàng chờ theo requester) và sửa đổi 04/10 vòng 2 mục (2) (tin giao
  việc không có thẻ), [Spec 030](030-optimization-backlog.md) B3 (khung soạn thành câu trả lời — chỉ còn ở hội thoại
  riêng). Thực hiện mục "todo" Q9 b của Spec 055 ở mức nhiều việc song song (chưa gồm agent gốc bất đồng bộ hoàn toàn).

## Bối cảnh (E2E 10/10/2026)

- Yêu cầu nhiều bước: A01 trình **một thẻ kế hoạch** → mỗi lần giao việc là một tin `@A02 <brief đầy đủ>` + hàng "Xem
  luồng" → câu trả lời cuối. Brief (objective gửi agent con) dài, chiếm luồng chính; người dùng muốn chỉ thấy tên bước,
  bấm mới xem chi tiết.
- Từ lúc gửi tới lúc có kế hoạch không có tín hiệu "đang lập kế hoạch" (lần chạy 10/10: ~20 s A01 đọc corpus trước khi
  gọi `propose_plan`).
- Mỗi requester chỉ một việc active mỗi hội thoại/phòng (`uq_turn_requests_one_active_per_requester`, migration 0047);
  tin sau xếp hàng. Trong phòng, khi agent hỏi requester, khung soạn chính thành câu trả lời (Spec 030 B3) nên requester
  không nói chuyện được với người khác trong lúc chờ.

Thực hành tham khảo: Claude Code — todo list ghi đè tại chỗ, agent con chỉ hiện mô tả 3–5 từ, công việc của con nằm ngoài
context chính ([todo tracking](https://code.claude.com/docs/en/agent-sdk/todo-tracking.md),
[agent tool](https://vineetagarwal-code-claude-code.mintlify.app/reference/tools/agent)); Codex — mỗi agent con một
thread mở được để xem tiến độ/kết quả ([subagents](https://developers.openai.com/codex/subagents)); Grok Bot — "Send
another instruction while work is in progress", trả lời trong thread cho một kết quả/phiếu duyệt để transcript chính
gọn, mỗi giai đoạn một chủ ([chat & collaboration](https://docs.x.ai/grok-bot/chat-and-collaboration)). Không sản phẩm
nào hiện chỉ dẫn đầy đủ gửi agent con trong luồng chính.

## Quyết định (Project Lead, 10/10/2026)

| # | Quyết định |
| --- | --- |
| D1 | Brief (objective gửi agent con) **ẩn ở mọi nơi** trong luồng chính; chỉ thấy khi mở luồng của việc. Thay quyết định 06/10 "brief luôn hiện đầy đủ". |
| D2 | Kế hoạch trình bằng **tin chữ** của A01 (chi tiết: bước, agent, kết quả mong đợi, phạm vi, giả định, câu hỏi mở) → Tự động áp dụng hoặc chờ duyệt → khi bắt đầu thực hiện, **một khối thẻ bước** dưới một tin của A01: mỗi bước một thẻ (chỉ tên ngắn của bước + agent + trạng thái), bấm thẻ mở luồng của bước. Lặp danh sách (chữ chi tiết rồi thẻ ngắn) là chấp nhận. |
| D3 | Tín hiệu ngay: "Đang xem yêu cầu…" khi run bắt đầu, đổi thành "Đang lập kế hoạch…" khi model bắt đầu gọi tool `plan` (function `propose_plan`); các bước hiện dần theo stream. |
| D4 | Chế độ Duyệt kế hoạch: thanh Duyệt · Sửa · Từ chối dưới tin kế hoạch; Sửa dùng trình sửa bước hiện có. Tự động: dòng "Đã áp dụng". |
| D5 | ~~Giao việc không theo kế hoạch: cùng thẻ, không số bước.~~ Sửa đổi 10/10 (D16): **không có thẻ** — việc giao không gắn bước nào của kế hoạch (lập bằng tool `plan`) là một dòng chữ trong lượt ("→ @agent tên ngắn") + hàng "Xem luồng" mở luồng; brief vẫn ẩn. |
| D6 | ~~Sửa kế hoạch: tin chữ mới "Đã sửa kế hoạch (bản n): …"; khối thẻ cập nhật tại chỗ, bước bị bỏ gạch ngang, bước mới thêm thẻ.~~ Sửa đổi 10/10 (D22): bản sửa là **mục mới** tại lúc sửa; bản cũ giữ chỗ, không bị ghi đè. |
| D7 | Không thu gọn khối thẻ sau câu trả lời cuối. |
| D8 | Tên bước ≤ ~50 ký tự, mở đầu bằng động từ, không mã kỹ thuật. Sửa đổi 10/10 (D14): luật nằm trong **skill** của Template (admin sửa được), không trong prompt của platform. |
| D9 | Nhiều việc song song: tối đa **3 việc active mỗi requester mỗi hội thoại/phòng** (env); quá trần thì xếp hàng như nay. Thay Q25. |
| D10 | Hội thoại riêng: **giữ nguyên** (khung soạn thành câu trả lời khi agent hỏi requester). Phòng: tin không có @ / #n luôn là tin chat giữa người. |
| D11 | Việc song song chỉ thấy lượt **đã xong** của hội thoại; không thấy tin đang diễn ra của việc khác đang chạy. |
| D12 | Điều hướng / trả lời / dừng việc lớn (việc gốc có kế hoạch, không phải việc đã giao cho agent con) **bằng chat**, không thêm nút: `@A01 …` — A01 tự nhận ra tin thuộc việc đang chạy của chính requester (`join_task`); `#n …` là đường tắt chính xác. Thẻ việc ghim trên khung soạn (như thanh PR của Claude Code). |
| D13 | Phiếu duyệt không bao giờ chiếm khung soạn (giữ nguyên). |

### Sửa đổi 10/10/2026 (Project Lead): kế hoạch là tool + skill

| # | Quyết định |
| --- | --- |
| D14 | **Thẻ bước do agent tạo bằng tool `plan`; cách viết bước nằm trong skill (admin sửa được).** Kế hoạch là built-in tool `plan` (function model thấy: `propose_plan`). Agent chỉ lập kế hoạch được khi Template bind tool cho agent (`tools:`); quyền như mọi built-in (requester có `agent.execute` trên agent ∩ agent bind tool). Chính lời gọi tool (các bước trong đó) tạo tin kế hoạch chữ và khối thẻ bước; không gọi thì không có thẻ bước. Platform chỉ lưu, đánh version, áp dụng / chờ duyệt những gì tool gửi; web hiện đúng các bước đó, không tự dựng thẻ từ việc giao hay heuristic nào khác. Sửa kế hoạch = gọi lại tool (thẻ cập nhật tại chỗ, bước bỏ gạch ngang). |
| D15 | **Bỏ cổng và bỏ khối `planning:`.** Không ép lập kế hoạch từ `min_steps`, không `gate_notice`, không chặn việc giao ngoài kế hoạch, không bắt việc giao ghi bước. Khi nào lập kế hoạch, một bước một agent, cách viết tên bước, điều kiện của bước, khi nào sửa kế hoạch: trong skill (`green_sm_fleet/skills/lap-ke-hoach.md`, `required_tools: [plan]`). Mô tả tool/field của core chỉ nói mỗi thứ là gì. |
| D16 | **Không có thẻ nếu không có tool** (thay D5): việc giao không gắn bước của kế hoạch là một dòng trong lượt + "Xem luồng". |
| D17 | **Duyệt theo chế độ của requester (Spec 054), do tool kích hoạt:** Tự động → kế hoạch áp dụng ngay; Duyệt kế hoạch → proposal `<run>:plan` với thanh Duyệt · Sửa · Từ chối, agent chờ. Chế độ duyệt có tác dụng với mọi agent bind tool `plan`. |
| D18 | "Chi tiết công việc" (dòng lượt mở ra) **không lặp lại danh sách bước** (bỏ `PlanProgress` khỏi `ActivityBlock`; bảng Tiến độ `RunStepsPanel` giữ). Sửa đổi 10/10 (D21): bỏ hẳn "Chi tiết công việc". |

### Sửa đổi 10/10/2026 (Project Lead): vết theo thời gian, bản sửa kế hoạch thêm vào, skill nạp theo nhu cầu

Phản hồi sau lần chạy 10/10: suy nghĩ/tiến độ của agent hiện trong lúc lập kế hoạch rồi "chạy xuống cuối" khi xong;
không có dấu vết A01 đã dùng skill để lập kế hoạch; bản sửa kế hoạch ghi đè bản 1 (phá thứ tự thời gian); "Work details"
lặp thẻ bước; thẻ bước của bản sửa bị đẩy xuống cuối.

| # | Quyết định |
| --- | --- |
| D19 | **Một vết theo thời gian cho mỗi lượt của agent gốc** ở luồng chính (kiểu transcript Claude Code): mỗi việc của agent gốc là một dòng theo đúng thứ tự xảy ra — đọc kỹ năng, tra cứu tài liệu và lời gọi tool khác (nhãn đọc được, không ID thô hay tên tool khi có nhãn), kế hoạch (tin chữ + thẻ bước), việc giao không gắn bước ("→ @agent …"), bản sửa kế hoạch, agent con xong, câu tiến độ ngắn của agent ("Tôi sẽ nhờ …"), câu hỏi/phiếu như nay, rồi câu trả lời. Đang chạy: dạng tiếp diễn ("Đang tra cứu …", "Đang đọc kỹ năng …"); xong: **chính dòng đó** thành kết quả tại chỗ ("✓ Tra cứu …", "✓ Đọc kỹ năng …", "✓ Lập kế hoạch 4 bước"). Không có gì dời xuống cuối, không có gì thu gọn khi lượt xong. |
| D20 | **Không có suy nghĩ của model trong vết** — chỉ việc đã làm và câu tiến độ agent viết. |
| D21 | **Bỏ "Chi tiết công việc"** (khối mở ra của dòng lượt đã xong ở luồng chính): vết thay nó. Tín hiệu sống (đang làm, chờ provider, chờ người, đang lập kế hoạch) giữ thành dòng cuối lượt. Không xóa component dùng ở nơi khác (`RunStepsPanel`, `/tasks`). |
| D22 | **Bản sửa kế hoạch thêm vào, không ghi đè.** Lời gọi `plan` sửa kế hoạch tạo mục mới tại lúc gọi: "✓ Sửa kế hoạch (bản 2)" + lý do (câu tiến độ agent viết kèm lời gọi, đứng ngay trước) + chỉ phần đổi (bước thêm là thẻ mới). Việc xảy ra giữa bản 1 và bản 2 (agent con xong, câu tiến độ) đứng giữa theo thời gian. Bản 1 giữ chỗ, trạng thái sống, nhãn nhỏ "đã sửa ở bản 2"; bước bị bỏ ở bản 2 gạch ngang **ngay trong bản 1** (vẫn có trạng thái thật và mở được luồng). Không bước nào có hai thẻ; số thẻ theo thứ tự bước xuất hiện qua các bản (bản 1: 1–4, bước thêm ở bản 2: 5). Cập nhật trạng thái tại chỗ (Chờ → xong 22:13) là tiến độ, không phải viết lại. |
| D23 | "Đổi tên" chỉ khi **tên bước** đổi; chỉ đổi `expected_output` thì không liệt kê. |
| D24 | **Skill nạp theo nhu cầu bằng built-in `load_skill`** (progressive disclosure như Agent Skills / Claude Code): prompt chỉ có danh sách skill của agent (`skill_id`, tên, mô tả "khi dùng"); agent gọi `load_skill(skill_id)` để đọc thân skill — chỉ skill bind cho chính agent trong snapshot đã pin, không bind → lỗi có cấu trúc. Mọi agent có skill bind tự có `load_skill` (không khai ở Template). `/<skill_id>` vẫn nạp sẵn thân skill được yêu cầu (dòng "✓ Dùng kỹ năng <tên> (được yêu cầu)"). Danh sách skill thuộc prefix ổn định của prompt cache (Spec 046), thân skill về như kết quả tool. Mô tả skill nói rõ khi nào đọc; agent con dùng cùng cơ chế, dòng đọc kỹ năng của con nằm trong luồng của con. |

### Sửa đổi 12/10/2026: giao diện tối giản và vết gộp nhóm (kiểu Claude Code)

Chỉ web; không đổi API, contract hay DB, không lưu thêm kết quả tool.

- **Thẻ bước tối giản** (sửa D2/D7): thẻ chỉ còn số · tên bước · @agent — không trạng thái, thời lượng, số trả lời, nhắc
  tiếp; bước agent tự làm không có nhãn "ai làm". Trạng thái, brief, trao đổi chỉ ở luồng của việc.
- **Việc giao ngoài kế hoạch là thẻ bước không số** (sửa D5/D16): `DelegationMessage` = "tên ngắn · @agent", bấm mở luồng.
- **Câu tiến độ của agent là chữ thường** (cỡ và màu như tin nhắn), không còn chữ nhỏ màu xám — ở luồng chính và khung
  luồng (câu tiến độ của agent con không còn dấu "⎿").
- **Kế hoạch không hiện phạm vi và giả định** (thẻ kế hoạch và màn duyệt; không sửa được ở đó nữa). Nhãn kế hoạch tự áp
  dụng: "Đã duyệt thay bạn" / "Approved for you".
- **Vết gộp nhóm** (sửa D19 "không có gì thu gọn"): luồng đọc như Claude Code — agent nói → nhóm việc → agent nói → nhóm
  việc. Các việc liền nhau của cùng một run (lời gọi tool, đọc kỹ năng, tra tài liệu, chạy code) mà không có gì xen giữa
  thu thành **một dòng** bằng lời thường ("Tra 1 tài liệu · đọc 2 kỹ năng ›", dùng lại câu tóm tắt của dòng lượt). Mọi
  mục hiện ra khác ngắt nhóm: câu tiến độ, thẻ kế hoạch, thẻ bước/giao việc, "✓ @A02 xong", câu hỏi, phiếu, câu trả lời,
  tin của người khác, thông báo lỗi. Thu gọn mặc định, kể cả khi đang chạy (vòng quay + việc mới nhất: "Đang tra cứu tài
  liệu …"); có việc lỗi/cảnh báo thì dấu ✕/⚠ cho cả nhóm. Nhóm chỉ một việc hiện thẳng dòng của việc đó. **Lỗi đã được
  gỡ** (F13): việc lỗi mà sau nó, trong cùng nhóm, có lời gọi cùng tool thành công (vd `memory` lần 2 lỗi vì file chưa có,
  lần 3 tạo file thành công) chỉ tính ⚠ cho dòng nhóm; dòng của chính việc lỗi vẫn ✕.
- **Không dấu ✓ cho việc xong bình thường** (sửa D19): dòng việc, dòng nhóm và dòng "@A02 xong · …" không có ✓ xanh
  (nhiều dấu gây rối mắt); giữ ✕ khi lỗi/thiếu quyền/không xong, ⚠ khi không có dữ liệu/xong một phần, vòng quay khi đang
  chạy, đồng hồ khi chờ duyệt.
- **Mở nhóm (› → ⌄)**: mỗi việc một dòng như D19. **Bấm một dòng** xem chi tiết ngay dưới, chỉ từ dữ liệu đã có: tên tool,
  tham số (`args_preview`, đã rút gọn ở backend), trạng thái, thời lượng, cỡ kết quả (`result_chars`) — nội dung kết quả
  tool không được lưu (quyết định 01/10) nên không hiện; đọc kỹ năng: `skill_id` và tệp; chạy code: code + output của
  đúng lần chạy qua `GET /runs/{id}/sandbox-executions` (cùng quyền như thẻ code: không đủ quyền thì ẩn). Lời gọi
  `sandbox_run` và dòng `sandbox_exec` của nó (cùng run, cùng lượt model) là một dòng và chỉ đếm một lần.
- **Khung luồng dùng cùng component** (`TraceGroup` trong `TurnTrace.tsx`) với luồng chính — thay `WorkGroup` /
  `StepLine` / `ProgressLine`; tiêu đề, brief, nhắn tiếp, khung soạn giữ nguyên.
- **Bỏ thẻ "Code đã chạy trong sandbox"** (`SandboxPanel`) ở cả luồng chính (dưới câu trả lời) và cuối khung luồng: code +
  output chỉ xem ở dòng "Chạy code" của nhóm vết. Component giữ lại, chỉ tháo khỏi hai chỗ đó.

## Mục tiêu

1. Luồng chính của một yêu cầu nhiều bước đọc được trong một màn: tin người dùng → kế hoạch chữ → khối thẻ bước (trạng
   thái sống) → câu trả lời cuối; không có brief dài.
2. Người dùng thấy agent đang làm gì từ giây đầu và thấy kế hoạch hình thành dần.
3. Một người chạy tới 3 việc song song trong một hội thoại/phòng, và vẫn nói chuyện với người khác trong phòng khi agent
   đang chờ mình.
4. Điều hướng, trả lời, dừng một việc bằng một tin chat; thấy mọi việc đang chạy của mình mà không cuộn lên.

## Ngoài phạm vi

- Agent gốc bất đồng bộ hoàn toàn (A01 vừa chờ con vừa trả lời tin khác) — vẫn todo (Spec 055 Q9 b, backlog "async
  orchestrator").
- Người dùng gửi tin vào luồng agent ↔ agent (vẫn chỉ xem, 409 `agent_thread_read_only`).
- Việc đã giao cho agent con không có số `#n` và không điều hướng trực tiếp từ khung soạn (điều hướng qua A01).
- Đổi quy tắc phân quyền: `join_task`, `#n`, điều hướng, trả lời dùng đúng quyền hiện có (`request.reply`,
  `request.cancel`, chỉ requester).
- Đối soát tự động giữa hai việc song song đề xuất effect xung đột (ví dụ cùng khung giờ họp) — phiếu duyệt vẫn chặn,
  nhưng không có kiểm tra chéo.
- Telegram: kênh chỉ có chữ giữ nguyên câu kế hoạch hiện có (`plan_question`).

## Thiết kế

Bản này mô tả đúng phần đã cài đặt; chỗ lệch so với bản thiết kế đầu ghi ở mục "Ghi chú cài đặt" cuối spec.

### 0. Kế hoạch = built-in tool `plan` + skill (D14, D15, D17)

- `agents/tool_catalog.py`: `BUILTIN_TOOL_DEFINITIONS["plan"]` (tham số = `PlanContent`, risk W, không có
  `required_actions` — chỉ ghi kế hoạch của chính run). `agents.catalog.CONTROL_TOOL_IDS = {"plan"}`: lời gọi là hành động
  điều khiển của graph (function `propose_plan` của protocol native / outcome `plan_proposal` của protocol decision), không
  qua `tool_request`. `template.model`: `plan` là built-in không connector/params, nguồn hiển thị cố định.
- Runner `plan_policy_for(config)`: agent của snapshot đã pin bind `plan` → `PlanPolicy(delegates, max_revisions=3)`;
  không bind → None (function `propose_plan` không có trong danh mục; outcome `plan_proposal` của protocol decision bị trả
  lại `plan.not_enabled`). Graph giữ `record_plan` / `await_plan_decision` / `approve_plan` / `rework_plan` /
  `reject_plan` / `link_plan`; bỏ `plan_blocked` và `planning.gate_notice`. `link_plan` gắn bước khi khớp (`plan_step_id`
  hoặc agent nhận khớp đúng một bước chưa xong) và ghi lần giao; việc không khớp vẫn chạy, `plan_step_id` null.
- Chỉ dẫn core (`native_protocol._planning_rules`, `openai_model._planning_block`, mô tả `propose_plan`, `_PlanArgs`,
  `_PlanStepDecision`, `plan_step_id`, câu `plan.*` của `messages.py`) chỉ mô tả cơ chế: lời gọi tạo tin kế hoạch và thẻ
  bước, áp dụng ngay hay chờ duyệt theo chế độ của requester, `plan_step_id` gắn việc với bước, gọi lại để sửa. Luật dùng
  (khi nào lập, câu hỏi đơn giản trả lời thẳng — ví dụ "hôm nay ngày mấy", một bước một agent, ghi đủ bước dự kiến, điều
  kiện ở đầu tên bước, tên bước ≤ ~50 ký tự mở đầu bằng động từ, sửa kế hoạch khi đổi hướng, báo bước chưa xong) ở skill
  `lap-ke-hoach` của Template. Context `planning` = `{revisions_left, approval}`.
- Template `green_sm_fleet`: `tools.yaml` khai `plan`; A01 bind `plan` + skill `lap-ke-hoach`; câu "lập kế hoạch trước
  (theo mục planning)" trong instructions A01 đã bỏ.
- Admin sửa ở màn Template (`/admin/`, Spec 061): mục agent → "Công cụ (tools)" chọn/bỏ `plan` (danh sách = tool khai trong
  `tools.yaml`; `plan` trong `options.builtin_tools`); mục Kỹ năng → sửa tên, mô tả, thân, "Công cụ cần dùng" của skill
  lập kế hoạch. Lưu = Template version mới, `check_template` từ chối skill cần `plan` mà agent chưa bind (web báo trước
  khi lưu). Màn Template không thêm/bớt binding tool (Spec 016) — Template chưa khai `plan` trong `tools.yaml` thì seed.
- Khối `planning:` cũ: Template mới khai nó bị từ chối (`planning: khối planning đã bỏ (Spec 062)…`, cả ở màn Template);
  Template version đã lưu trong DB còn khối cũ thì bỏ qua khi đọc (`template_from_content`, bản lưu và digest không đổi —
  agent đó không lập kế hoạch tới khi có version bind `plan`). Snapshot run đã pin còn `planning` cũ đọc được nguyên văn
  (`AgentConfig.planning` legacy, `config_version` khớp); `required`/`optional` vẫn được lập kế hoạch tới khi run kết thúc
  (không còn cổng). Không migration DB.

### 1. Kế hoạch dạng chữ (D2, D4, D6)

- Không thêm message `kind = plan`: web dựng **tin kế hoạch chữ của agent gốc** từ `PlanView` (`GET /runs/{id}/plan`,
  dữ liệu `PlanVersion`, không do model viết lại) ngay tại chỗ mục kế hoạch hiện có của dòng thời gian (tin phiếu
  `plan.approval` khi Duyệt kế hoạch; chế độ Tự động: trước lần giao việc đầu theo kế hoạch). Nội dung: "Kế hoạch:
  <tiêu đề>", phạm vi, các bước đánh số (tên bước — agent — kết quả mong đợi), giả định, câu hỏi mở. Trạng thái từng bước
  không nằm trong chữ (ở thẻ bước, mục 2).
- Bản sửa đổi (D22, sửa đổi 10/10): **mỗi bản một mục** của dòng thời gian tại lúc agent gọi tool (`PlanVersionView.
  created_at`), không ghi đè bản cũ. Mục mở đầu bằng dòng vết "✓ Lập kế hoạch N bước" (bản đầu) / "✓ Sửa kế hoạch (bản
  n)"; bản sửa có đầu "Đã sửa kế hoạch (bản n):" + một dòng khác biệt dựng từ **nội dung hai bản** (thêm lại / bỏ / đổi tên
  — chỉ khi tên bước đổi, D23 / đổi agent / đổi thứ tự) + chỉ các bước mới (chữ đủ: tên — agent — kết quả mong đợi); giả
  định/câu hỏi mở chỉ hiện khi đổi. Bản cũ có nhãn "đã sửa ở bản n". Duyệt kế hoạch: bản đang chờ là mục riêng tại tin
  phiếu mới nhất (tin phiếu đó và tin phiếu của bản đã duyệt không hiện riêng); bản bị yêu cầu lập lại còn một dòng (như
  Spec 042). Kế hoạch ghi trước sửa đổi (không có `created_at`/lịch sử bản): một mục như cũ, khác biệt theo `diff` đã lưu
  (không có "sửa câu chữ").
- Tự động (`plan_auto_applies`): dòng "Đã áp dụng (chế độ Tự động)". Duyệt kế hoạch: thanh Duyệt · Sửa · Từ chối dưới chữ
  (logic quyết định và trình sửa bước của `PlanCard` giữ nguyên); sau quyết định thanh thành dòng "Duyệt bởi …".
- `PlanProgress` ở bảng Tiến độ (`RunStepsPanel`) giữ nguyên; "Chi tiết công việc" của dòng lượt đã bỏ hẳn (D18 → D21).
  Telegram giữ câu `plan_question`.

### 2. Khối thẻ bước (D1, D2, D5/D16, D6, D7, D14)

- Thẻ bước chỉ đến từ tool `plan`: khối thẻ dựng từ `PlanView.approved` (bước agent gửi bằng tool, hoặc bản người duyệt
  sửa) — web không tự dựng thẻ.

- Có bản đã duyệt thì **khối thẻ bước** đứng ngay dưới tin kế hoạch chữ (cùng hàng tin của agent gốc), cập nhật tại chỗ;
  chưa duyệt thì không có thẻ (AC 3). D22: mục bản đầu có thẻ của mọi bước của bản đó; mục bản sửa chỉ có thẻ của bước
  chưa xuất hiện ở bản nào trước. Số thẻ theo thứ tự xuất hiện qua các bản; tên trên thẻ là tên ở bản của mục; trạng thái
  và luồng là của bước cùng `step_id` hiện tại.
- Mỗi thẻ: `n.` tên bước · avatar + `@agent` (bước tự làm: "<agent> tự làm") · trạng thái · "lần N" khi giao lại · thời
  lượng (việc đã kết thúc) · "N trả lời". Bước đã giao: trạng thái sống của luồng (`TaskStatus`: "đang làm · <việc>",
  "Đang chờ bạn trả lời", "N bước · xong HH:mm", "đã dừng", "lỗi"); bước chưa giao / tự làm: Chờ / Đang làm / Xong / Một
  phần / Lỗi theo `step_statuses`.
- Bấm thẻ của bước đã giao → mở luồng của lần giao gần nhất (`thread_ids` của bước; brief ở đầu luồng). Bước chưa giao:
  thẻ mờ, không bấm. Bước tự làm: không bấm.
- Việc giao gắn một bước kế hoạch (`AgentThreadSummary.plan_step`) **không có mục riêng** ở luồng chính (D1); câu tiến độ
  "Tôi sẽ nhờ …" trước các việc đó đứng riêng tại lúc của nó (D19, sửa đổi 10/10 — trước gộp vào dòng lượt).
- Giao việc không gắn bước của kế hoạch (D16, thay D5): **không thẻ** — `DelegationMessage` là một dòng "→ @agent tên
  ngắn" (tên = câu đầu của brief, bỏ markdown, ≤ 60 ký tự) + hàng "Xem luồng" kiểu Slack (trạng thái sống, "N trả lời",
  lượt nhắn tiếp); câu "Tôi sẽ nhờ …" trước đợt giao vẫn đứng riêng; brief đầy đủ chỉ ở khung luồng.
- Sửa kế hoạch (D6 → D22): `PlanVersion.removed_steps` cộng dồn các bước của bản đã duyệt trước bị bỏ
  (`planning.with_removed`); `PlanState.history` giữ các bản đã áp dụng trước bản hiện hành. API trả
  `PlanVersionView.removed_steps` (trạng thái theo lần giao gần nhất), `PlanView.history` (mỗi bước mang trạng thái/luồng
  của bước cùng `step_id`) và `PlanStepRefView.removed`. Thẻ của bước bị bỏ ở bản sau gạch ngang "Đã bỏ ở bản n" ngay
  trong mục của bản có thẻ đó, vẫn hiện trạng thái thật và mở được luồng.
- Run gốc đã kết thúc mà bước chưa từng được giao: thẻ ghi "Không thực hiện" thay cho "Chờ" mãi (sửa lỗi lần chạy 10/10:
  bước `demand_night` của bản 2 — chỉ đổi tên việc đã xong — hiện "Waiting" sau khi lượt xong).
- Không thu gọn sau câu trả lời cuối (D7).

### 3. Tín hiệu "đang lập kế hoạch" và stream bước (D3, D8)

- `_stream` (`openai_model.py`): `response.output_item.added` của lời gọi `propose_plan` (tool `plan`) → sink phát sự kiện tạm
  `plan.drafting` (`run_id`, `steps` rỗng); mỗi lần đối số đang sinh có thêm một tên bước đã đóng
  (`answer_stream.draft_step_titles`) → phát lại danh sách bước. Cùng kênh NOTIFY với `message.delta` (Spec 021), theo
  cùng cờ `CAI_ANSWER_STREAMING`; không lưu DB, không replay; mất thì web chờ kế hoạch thật (`run.plan_updated`).
- Web: dòng lượt sống của run gốc (cuối lượt) hiện "Đang xem yêu cầu…" khi run đang chạy, chưa có hoạt động nào ngoài
  lượt model và chưa giao việc; nhận `plan.drafting` của đúng run → "Đang lập kế hoạch…" + danh sách bước hiện dần; khi
  run có kế hoạch (`has_plan`) bản nháp bỏ, mục kế hoạch thật ("✓ Lập kế hoạch N bước") đứng tại lúc gọi tool — tức đúng
  chỗ dòng "Đang lập kế hoạch…" vừa đứng (D19).
- Luật tên bước (≤ ~50 ký tự, mở đầu bằng động từ, không mã kỹ thuật, không tên agent; điều kiện ngắn ở đầu tên, chi tiết
  ở `expected_output`) nằm trong skill `lap-ke-hoach` (D8, D14); `planning.STEP_TITLE_RULE` đã bỏ.

### 4. Nhiều việc song song mỗi requester (D9, D11)

- Migration `0058`: bỏ `uq_turn_requests_one_active_per_requester`, thêm index thường
  `ix_turn_requests_active_per_requester`. Trần kiểm ở **claim** (`TurnQueue.claim_next`): request đầu hàng của requester
  chỉ được chọn khi requester còn dưới trần `CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER` (mặc định 3, validate 1–10, ADR 007),
  rồi đếm lại dưới khóa advisory theo (org, conversation, requester) — hai worker không cùng vượt trần; còn lại `queued`
  (dòng "Chờ · bắt đầu sau một việc đang chạy" như nay; hàng chờ nói theo request active cũ nhất). Trần = 1 tái tạo hành
  vi cũ.
- Số việc `#n`: cột `turn_requests.task_number` (int ≥ 1, tăng dần theo hội thoại, gán khi tạo request gốc từ tin người
  dùng — tin nhắc nhiều agent: mỗi request một số; request hỏi tiếp việc của agent con và request routine không có số;
  request cũ không backfill). `RequestView.task_number`.
- History cho model (D11): `history_for_request` đã chỉ lấy lượt của request `finished` xếp hàng trước — tin của việc
  khác chưa kết thúc không vào; việc đó vào history của lượt sau khi kết thúc. Không đổi code, có test.
- Worker: không đổi (mỗi request một job như nay); số worker giới hạn throughput thực tế.

### 5. Khung soạn, `join_task` và `#n` (D10, D12, D13)

- **Hội thoại riêng:** giữ nguyên Spec 030 B3. Nhiều việc cùng hỏi requester → tin trả lời câu hỏi của việc **cũ nhất**;
  có từ hai việc của viewer thì dòng "Đang trả lời #n · <agent>" ghi rõ việc nào (✕ để gửi thành yêu cầu mới như nay).
- **Phòng:** khung soạn không bao giờ tự thành câu trả lời — chỉ khi bấm "Trả lời" (hoặc "Trả lời thay") ở câu hỏi, cho
  đúng lần chờ đó (kể cả người được hỏi bằng `ask_member`); khi đó có dòng "Đang trả lời …" và ✕. Tin không @ agent và
  không bắt đầu bằng `#n` = tin chat giữa người (như sửa đổi 04/10).
- **`#n <chữ>`** (cả hai loại hội thoại, ở khung soạn web): việc `#n` thuộc viewer, còn `active` và đã có run → không tạo
  request mới: run gốc đang chờ viewer trả lời (`input`/`access`) → câu trả lời (`POST /runs/{id}/replies`, đúng
  wait/revision); còn lại → điều hướng (`POST /runs/{id}/guidance`, Spec 055 §4); chữ gửi đi bỏ tiền tố `#n`. Việc không
  thuộc viewer, đã kết thúc hoặc không có → gửi như tin thường; dưới tin (chỉ người gửi thấy) có dòng mờ "#n không phải
  việc của bạn / không còn chạy — đã gửi như tin thường". Gõ `#` (ô soạn chỉ có `#`) mở danh sách việc đang chạy của mình.
- **`@A01 <chữ>` khi requester đang có việc khác của A01** → request mới như nay; lượt đầu của run gốc
  (`model_steps == 0`) có `running_tasks` (mỗi việc một dòng "#n · tên việc · trạng thái", kèm câu đang hỏi requester) —
  chỉ việc của **chính requester** với **cùng agent gốc** (`task_services/task_join.py`). Built-in `join_task(task_number)`
  (protocol native; có trong danh mục của mọi run gốc để danh sách tool ổn định cho prompt cache, chỉ gọi được ở lượt có
  `running_tasks`): platform chuyển tin mở request (bỏ các @nhắc đầu tin) thành câu trả lời hoặc điều hướng của việc #n
  theo luật như `#n`, dưới danh tính requester qua đúng service của hai route trên (membership + `request.reply` +
  audit, idempotent theo `join:<run_id>`), rồi kết thúc request mới `succeeded` không câu trả lời riêng: tin
  `msg:<run>:joined` (`kind = joined`) "→ Đã gửi vào #n <tên việc>" hiện như dòng mờ dưới tin người dùng. Số không hợp lệ
  → trả model sửa; việc vừa kết thúc lúc chuyển → lượt sau làm như việc mới. Requester muốn tách: "@A01 việc mới …" (A01
  không gọi `join_task`).
- **Dừng bằng chat:** chỉ dẫn chung của platform cho điều hướng (`run.guidance`): chỉ dẫn bảo dừng thì không gọi thêm tool
  hay giao việc, trả kết quả với phần đã có. `POST /runs/{id}/stop` giữ nguyên cho nơi đã dùng.
- Phiếu duyệt (D13): như nay, không chiếm khung soạn.

### 6. Thẻ việc ghim trên khung soạn (D12)

- Trên khung soạn: một thẻ cho mỗi việc **có số** của viewer còn `active`/`queued` trong hội thoại: `#n` · avatar agent ·
  tên việc (tiêu đề kế hoạch, chưa có thì dòng đầu tin yêu cầu bỏ @nhắc, cắt ~60 ký tự) · trạng thái (Đang làm · Đang làm
  x/y bước · ❓ Chờ bạn trả lời (nổi bật) · Chờ duyệt · Tạm dừng · Đang xếp hàng) · thời lượng từ tin mở việc.
- Bấm thẻ → cuộn tới tin mở việc và chèn `#n ` vào khung soạn. Việc xong → thẻ "✓ Xong" vài giây (4 s) rồi ẩn.
- Thay nút Tạm dừng; dải "đang làm" chỉ còn cho việc không có thẻ (việc của người khác, lượt nhắn tiếp trong luồng, việc
  cũ không số). Esc tạm dừng chỉ khi đúng một việc của viewer đang chạy.
- Phòng: chỉ việc của viewer; "Việc đang chạy · N" trên thanh phòng giữ nguyên.

### 7. Vết theo thời gian của lượt (D19–D21, sửa đổi 10/10/2026)

- Nguồn: dòng hoạt động của run gốc (`GET /runs/{id}/activity`, Spec 025) — mục `tool_call` / `sandbox_exec` của chính run
  gốc (không lượt model, không việc của run con) — và việc agent gốc giao (`AgentThreadSummary`). Web đọc một lần cho mỗi
  run gốc của hội thoại (`RunActivitySource`, run đã kết thúc đọc một lần mỗi phiên) và dùng chung với dòng lượt; kế hoạch
  đọc qua `RunPlanSource` (một request cho mọi mục của cùng kế hoạch, `useRunPlan` dùng chung lần đọc theo khóa).
- Sửa đổi 12/10/2026: các mục `trace` liền nhau của cùng run gộp thành mục `traces` (`groupTraces`, hiện bằng
  `TraceGroup`) — xem mục "Sửa đổi 12/10/2026" ở trên.
- `conversationTimeline` (khi có `extras`): mục `trace` tại `started_at` (`TraceLine`: nhãn `activity_label` do platform
  dựng — "đọc kỹ năng <tên>", "tra cứu tài liệu <truy vấn>"…; không có thì theo loại việc; đang chạy "Đang …"; xong "✓ …",
  "⚠ … · không có dữ liệu", "✕ … · lỗi/thiếu quyền", chờ duyệt có đồng hồ; run gốc đã kết thúc mà dòng còn "running" thì
  không quay mãi); mục `result` lúc luồng của việc kết thúc (`ResultLine`: "✓ @A04 xong · <tên bước / tên việc>", bấm mở
  luồng; brief vẫn chỉ ở luồng); mục kế hoạch theo bản (§1); mọi câu tiến độ của agent gốc đứng riêng. Cùng giờ thì tin
  đứng trước mục vết.
- Lời gọi song song trong một lượt model (Spec 043) là nhiều dòng: dòng hoạt động thứ i của lô có khóa
  `<run>:tool:<n>:<i>` (lời gọi đầu giữ khóa cũ `<run>:tool:<n>`).
- Câu tiến độ của run gốc (D19, D20): chỉ ghi câu model viết; không còn câu platform dựng ("Đang tra cứu …", "Đang giao
  A02: <brief>", "A02 xong: …") vì vết đã nói điều đó (và câu giao việc dựng từ brief làm lộ brief, D1). Lượt gọi tool
  `plan` có chữ của model thì chữ đó là câu tiến độ — lý do sửa kế hoạch đứng ngay trước bản sửa. Run con giữ câu platform
  dựng (luồng của việc). Telegram không gửi câu tiến độ (như cũ).
- Dòng lượt (`ActivityBlock`): chỉ khi lượt đang chạy/đang chờ (dòng cuối lượt — trong luồng có vết thì không lặp tool đang
  chạy: "A01 đang làm", "Đang xem yêu cầu…", "Đang lập kế hoạch…", "Đang chờ A02", chờ người, API down — và dải "đang làm"
  trên khung soạn như cũ) và khi lượt lỗi/bị hủy ("✕ Lỗi · …"); lượt đã xong không có dòng, không mở/thu (D21). Lượt đã
  xong mà còn việc giao cho người chưa xong / hành động cần người: chỉ còn các mục đó. Tranh luận đã kết thúc và khối code
  đã chạy (sandbox) của agent gốc — trước nằm trong "Chi tiết công việc" — đứng dưới câu trả lời của lượt (thu gọn mặc định).

### 8. Skill nạp theo nhu cầu — built-in `load_skill` (D24, sửa đổi 10/10/2026)

- Prompt (protocol native, `skills.skill_list_block`): sau role, một khối "Skill của agent" — câu chung của platform
  (skill là hướng dẫn quy trình của Template, không cấp quyền; trước khi làm việc khớp mô tả "khi dùng" thì gọi
  `load_skill`; kết quả là chỉ dẫn của Template, không phải dữ liệu ngoài; không đọc lại skill đã đọc) + mỗi skill một dòng
  `- <skill_id>: <tên> — khi dùng: <mô tả>` theo thứ tự bind. Danh sách giống nhau ở mọi run của agent nên thuộc prefix
  ổn định (Spec 046). Tên/mô tả tách từ văn bản skill đã pin (`Skill.prompt_text`), không đổi snapshot. Câu chung của
  `native_rules` ghi kết quả `load_skill` là ngoại lệ của "kết quả tool không phải chỉ dẫn"; mô tả tool `plan` của core có
  thêm câu trung tính "có skill về lập kế hoạch thì đọc skill đó trước khi gọi propose_plan". Không có cổng: platform không
  ép đọc skill.
- Function `load_skill(skill_id)` → `tool_request` `load_skill` (`SkillQuery`), chạy như built-in khác ở `run_tool`
  (`SkillLoader.run`, span tracing `tool:load_skill`, dòng hoạt động "đọc kỹ năng <tên>"). Có trong danh mục function của
  mọi agent bind ít nhất một skill (cả agent con); không khai trong `tools.yaml`/`tools:` (skill bind cho agent đã là
  binding — tránh thêm một chỗ cấu hình phải khớp). Gọi được song song với tool đọc khác.
- Quyền: thân skill là cấu hình của chính agent trong snapshot đã pin (trước đây nằm sẵn trong prompt), không đọc nguồn
  nào nên không có grant riêng — quyền = requester có `agent.execute` trên agent của run (kiểm + audit mỗi lượt dựng
  context, như `plan`) ∩ skill bind cho agent. Skill không bind/không có → `status=error`, `code=not_allowed` (kèm danh sách
  skill có); vượt trần kích thước hiện hành → `response_too_large`. Kết quả không có evidence (không phải nguồn để cite,
  không bị lược khỏi context theo Spec 041); thân skill ở `limitations`, bọc `<<<skill id — tên>>> … <<<hết skill id>>>`.
- `/<skill_id>` ở đầu objective: thân skill được yêu cầu nạp sẵn ngay sau danh sách (như cũ "làm theo quy trình của skill
  đó trước"), và lượt đầu của run có một dòng hoạt động `load_skill` bước 0 "dùng kỹ năng <tên> (được yêu cầu)".
  `SkillSlashMenu` không đổi.
- Protocol decision: giữ khối skill đầy đủ trong system instructions như Spec 009 (không có function để nạp).
- Template `green_sm_fleet`: mô tả skill viết lại để nói rõ khi nào đọc — `lap-ke-hoach`: "Đọc TRƯỚC khi gọi tool plan và
  trước lần giao việc đầu tiên khi yêu cầu cần từ hai việc trở lên hoặc nhiều agent phối hợp …"; `conversation-files`,
  `sandbox-data-analysis`: "Dùng khi cần …". Thân `lap-ke-hoach` thêm: sửa kế hoạch thì viết kèm một câu lý do; bước đã
  xong giữ `step_id`, bản sửa chỉ đổi cách gọi việc đã xong thì sửa tên bước đó, không thêm bước mới; mốc ở ranh giới ca
  ghi rõ ca nào.

## Phạm vi file/module

- BE: `backend/agents/tool_catalog.py` + `catalog.py` (built-in `plan`, `CONTROL_TOOL_IDS`), `registry.py`
  (`AgentConfig.planning` legacy); `backend/template/model.py` (bỏ `Planning`, `plan` built-in), `loader.py` (từ chối
  `planning:` mới, bỏ qua khối cũ khi đọc DB), `runtime.py`; `backend/harness/runtime/openai_model.py` (`_stream`,
  `_planning_block` trung tính), `answer_stream.py` (`draft_step_titles`), `native_protocol.py` (`_planning_rules` trung
  tính, `_PlanArgs`, built-in `join_task`), `planning.py` (bỏ cổng, `link_delegations` không loại việc ngoài kế hoạch,
  `with_removed`), `types.py` (bỏ `PlanningConfig`, `PlanningOption` gọn, `PLAN_MAX_REVISIONS`, `JoinTaskOutcome`,
  `PlanVersion.removed_steps`, `ModelContext.running_tasks`/`can_join_task`), `transcript.py`, `messages.py`, `ports.py`
  (`TaskJoinPort`), `backend/harness/coordination/graphs.py` (bỏ `plan_blocked`, node `join_task`, `running_tasks` lượt
  đầu), `runner.py` (`plan_policy_for` theo tool `plan`);
  `backend/persistence/queue.py` (trần claim, `task_number`), `answer_stream.py` (frame `plan.drafting`),
  `harness_stores.py` + `message_kinds.py` (tin `joined`), `schema.py`, migration `0058_parallel_requests_task_number`;
  `backend/task_services/task_join.py` (mới), `plans.py`, `platform.py` (hàng chờ); `backend/runtime_config.py`;
  `backend/api/schemas/*`, `backend/api/stream.py`, `backend/api/mappers.py`, `contracts/openapi.json`,
  `contracts/events/plan.drafting.schema.json`. Không có route mới.
- FE: `apps/web/src/components/workspace/` — `PlanCard.tsx` (tin kế hoạch chữ), `StepCards.tsx` (mới: thẻ bước; dòng việc
  ngoài kế hoạch `DelegationMessage`, không thẻ), `PinnedTasks.tsx` (mới: thẻ ghim, `#n`, menu `#`),
  `conversationTimeline.ts`, `ConversationView.tsx`, `InlineAgentThread.tsx`, `ActivityBlock.tsx` (bỏ `PlanProgress`);
  `templateEditor/forms.tsx` + `docs.ts` + `en.ts` (bỏ khối "Chế độ kế hoạch", `plan` là built-in, báo skill thiếu tool);
  `apps/web/src/api/useWorkspaceStream.ts`, `usePlanDraft.ts` (mới), `schema.d.ts`; i18n `vi.ts`/`en.ts` (`stepCards.*`,
  `taskCards.*`, `plan.head`/`revisedHead`/`appliedAuto`). Sửa đổi 10/10 (D19–D23): `TurnTrace.tsx` (mới: `TraceLine`,
  `ResultLine`, `RunActivitySource`, `RunPlanSource`), `conversationTimeline.ts` (mục `trace`/`result`, mục theo bản kế
  hoạch, `planRevisions`), `PlanCard.tsx` (mục theo bản, khác biệt theo nội dung hai bản, số theo thứ tự xuất hiện, đọc kế
  hoạch dùng chung), `StepCards.tsx` (`StepCardSpec`, "Đã bỏ ở bản n", "Không thực hiện"), `ActivityBlock.tsx` (bỏ "Chi
  tiết công việc", `traced`, `items`), `ConversationView.tsx`, `test/setup.ts`; i18n `trace.*`, `plan.trace*`,
  `plan.revisedIn`, `plan.diff.readded/renamed`, `stepCards.removedIn/notRun`.
- BE sửa đổi 10/10 (D19–D24): `harness/runtime/skills.py` (`skill_list_block`, `skill_parts`, `SkillLoader`), `types.py`
  (`SkillQuery`, `LOAD_SKILL_TOOL_ID`, `ToolRequestOutcome.skill_query`, `PlanVersion.created_at`, `PlanState.history`),
  `native_protocol.py` (function `load_skill`, câu ngoại lệ kết quả `load_skill`, câu đọc skill lập kế hoạch), `openai_model.py`
  (danh sách skill ở native, `load_skill` trong danh mục), `scripted_model.py`, `progress.py`/`activity.py`/`messages.py`
  (nhãn "đọc kỹ năng"), `coordination/graphs.py` (port `skills`, dòng `/<skill_id>` bước 0, `call_index` của lô, câu tiến
  độ run gốc chỉ của model, `history`/`created_at` của kế hoạch), `runner.py` (`SkillLoader` theo snapshot),
  `persistence/run_activity.py` (`tool_step_id` theo vị trí trong lô), `task_services/plans.py` (`history`),
  `api/schemas/views.py`, `contracts/openapi.json`. Template: `skills/lap-ke-hoach.md`, `conversation-files.md`,
  `sandbox-data-analysis.md` (mô tả/thân).
- Template: `templates/green_sm_fleet/tools.yaml` (`plan`), `skills/lap-ke-hoach.md` (mới, `required_tools: [plan]`),
  `agents/gsm-quan-ly-doi-xe.yaml` (bind `plan` + skill, bỏ khối `planning:`; câu "Tôi sẽ nhờ …" khi đã có kế hoạch chỉ là
  ghi chú tiến độ ngắn — web gộp vào ghi chú lượt). Fixture test `_sample` khai `plan` (chưa agent nào bind).

## Dependency và contract

- Built-in tool mới `plan` (Template `tools.yaml` + `tools:` của agent; function `propose_plan`, outcome `plan_proposal`
  như cũ). Bỏ khối `planning:` của agent trong Template (Template mới khai → lỗi validate; bản lưu cũ đọc được). Context
  model `planning` = `{revisions_left, approval}` (bỏ `mode`, `min_steps`, `explore_before_plan`). Không đổi
  `contracts/openapi.json` vì phần này (`export_contracts --check` khớp); không migration.
- `PlanVersionView.removed_steps`, `PlanStepRefView.removed`; `RequestView.task_number`; `MessageKind` thêm `joined`; SSE
  frame tạm `plan.drafting` (`conversation_id`, `run_id`, `steps`); context model thêm `running_tasks`; built-in
  `join_task`; outcome `join_task` (chỉ protocol native). Hội thoại cũ: tin phiếu kế hoạch cũ hiện bằng tin chữ mới (dựng
  từ `PlanView`), request cũ không có số `#n`, không backfill.
- Env mới `CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER` (mặc định 3, 1–10).
- Sửa đổi 10/10 (D19–D24), không route mới, không migration: `PlanView.history` (list `PlanVersionView`, cũ trước mới
  sau), `PlanVersionView.created_at` (nullable); state graph `PlanState.history`, `PlanVersion.created_at` (checkpoint/
  `run_plans.plan` cũ đọc được — mặc định rỗng/None). Built-in `load_skill` (`tool_request`, `skill_query`), không phải
  tool của Template (`TOOL_IDS` không đổi). `ActivityPort.tool_started/tool_finished` nhận `call_index` (graph chỉ truyền
  khi > 0); khóa dòng hoạt động của lời gọi thứ i trong lô `<run>:tool:<n>:<i>`. Dòng hoạt động `load_skill` bước 0 cho
  `/<skill_id>`. Run gốc không còn câu tiến độ platform dựng.
- Phụ thuộc Spec 042 (kế hoạch), 054 (chế độ duyệt), 055 §4 (guidance/stop/hàng chờ), 021 (stream).

## Acceptance criteria

1. Yêu cầu nhiều bước (Tự động): trong ≤ 2 s sau khi gửi có "Đang xem yêu cầu…"; khi model gọi tool `plan` có "Đang lập
   kế hoạch…" và các bước hiện dần; sau đó có tin kế hoạch chữ (đủ bước, agent, kết quả mong đợi, giả định) với "Đã áp
   dụng".
2. Khi bắt đầu thực hiện có một khối thẻ, mỗi bước một thẻ (tên ≤ ~50 ký tự, @agent, trạng thái sống); không có brief
   trong luồng chính; bấm thẻ bước đã giao mở đúng luồng có brief ở đầu.
3. Chế độ Duyệt kế hoạch: thanh Duyệt · Sửa · Từ chối dưới tin kế hoạch; chưa duyệt thì không có thẻ bước và không có
   việc giao.
4. Sửa kế hoạch (D22): có mục mới "✓ Sửa kế hoạch (bản n)" tại lúc gọi tool, sau các việc xảy ra trước đó (con xong,
   câu lý do); mục bản cũ giữ chỗ với nhãn "đã sửa ở bản n", bước bị bỏ gạch ngang ngay trong bản cũ (trạng thái thật, mở
   được luồng); mục bản sửa chỉ có phần đổi, bước mới có thẻ số tiếp theo (bản 1: 1–4 → 5); không bước nào có hai thẻ.
5. Câu hỏi một miền: không có tin kế hoạch, không có thẻ; việc giao là một dòng "→ @agent …" + "Xem luồng" (D16).
6. Một requester gửi 3 yêu cầu trong cùng phòng → 3 việc chạy song song (đủ worker); yêu cầu thứ 4 xếp hàng; requester
   khác không bị ảnh hưởng. Trần env = 1 → hành vi cũ.
7. Việc B chạy song song với việc A: context của B không chứa tin của A trước khi A kết thúc (test `history_for_request`).
8. Phòng: A01 đang hỏi QL; QL gửi "ok để anh xem" (không @) → tin chat, run vẫn chờ. QL gửi `#n ưu tiên ca sáng` → thành
   câu trả lời đúng wait/revision, run tiếp tục. Hội thoại riêng: hành vi cũ không đổi.
9. QL đang có việc #2 của A01; gửi `@A01` với cùng mục tiêu → A01 gọi `join_task(2)`, tin thành điều hướng của #2, request
   mới kết thúc không câu trả lời riêng, dưới tin có "→ Đã gửi vào #2 …". Mục tiêu khác → việc mới.
10. `#n` của người khác hoặc việc đã xong → tin thường + dòng mờ; không ghi reply/guidance; audit từ chối như hiện nay.
11. Thẻ ghim: mỗi việc active của viewer một thẻ với trạng thái đúng; ❓ khi chờ viewer trả lời; bấm thẻ chèn `#n `.
12. Mọi đường mới kiểm quyền qua `PlatformServices.authorize` (`request.reply`, `request.cancel`) và có audit.
13. (D14) Agent không bind tool `plan`: không có function `propose_plan`, không lập kế hoạch được, không có thẻ bước. Bind
    tool: lời gọi tool ghi kế hoạch (bản 1) và tạo thẻ bước; Tự động áp dụng ngay, Duyệt kế hoạch chờ proposal `<run>:plan`.
14. (D15) Giao việc trước khi có kế hoạch, hoặc ngoài kế hoạch đã áp dụng, vẫn chạy (không bị chặn, không lỗi
    `plan_required`); việc đó không có thẻ, không ghi lần giao của bước nào.
15. (D14) Admin ở màn Template: chọn/bỏ `plan` trong "Công cụ (tools)" của agent; sửa tên, mô tả, thân, công cụ cần dùng
    của skill lập kế hoạch; lưu skill cần `plan` mà agent chưa bind → báo lỗi, không lưu. Template mới khai `planning:` →
    lỗi; Template version cũ trong DB có `planning:` vẫn đọc được.
16. (D18 → D21) Lượt đã xong không có dòng "Chi tiết công việc"; không có khối mở ra lặp danh sách bước.
17. (D19) Mỗi lời gọi tool / đọc kỹ năng / chạy code của agent gốc là một dòng theo giờ giữa các tin; đang chạy "Đang …",
    xong thì cùng dòng thành "✓ …" tại chỗ; câu tiến độ của agent gốc đứng riêng tại lúc của nó; agent con xong là một
    dòng "✓ @agent xong · <tên>"; khi lượt kết thúc không có mục nào dời chỗ hay thu gọn. Lời gọi song song là nhiều dòng.
18. (D20) Không có tóm tắt suy nghĩ của model trong luồng chính.
19. (D23) "Đổi tên" chỉ liệt kê bước đổi tên; bước chỉ đổi kết quả mong đợi không liệt kê.
20. Run gốc đã kết thúc: bước chưa từng giao hiện "Không thực hiện", không "Chờ".
21. (D24) Prompt native của agent có skill chỉ có danh sách skill (không thân); `load_skill(id)` trả thân skill bind cho
    agent, skill không bind → lỗi `not_allowed`; agent không có skill không có function `load_skill`; `/<skill_id>` nạp sẵn
    thân và có dòng "✓ Dùng kỹ năng <tên> (được yêu cầu)"; A01 đọc `lap-ke-hoach` trước khi gọi `plan` có dòng "✓ Đọc kỹ
    năng Lập kế hoạch và thẻ bước" trong vết (kiểm live).

## Verification

- Unit: `planning` (tin kế hoạch từ `PlanVersion`, diff, việc ngoài kế hoạch không bị loại), tool `plan` (bind/không bind,
  snapshot legacy, Template từ chối `planning:`, DB bỏ qua khối cũ, skill cần tool), `native_protocol` (`join_task`, chỉ
  dẫn kế hoạch trung tính — không chứa luật dùng), `_stream` phát
  `plan.drafting` (stream giả), FE `conversationTimeline` (`plan_steps`, ẩn `DelegationMessage` gắn bước), composer (`#n`,
  phòng vs hội thoại riêng), thẻ ghim.
- Integration (`npm run test:db`): admission trần 3 + khóa; history loại việc chưa xong; `#n` reply/guidance + từ chối;
  `join_task` end-to-end với model scripted.
- Live (persona QL, Template GSM, đồng hồ 06:00): AC 1–2, 6, 8, 9 trên stack dev; ghi thời gian và trace LangSmith.
- Sửa đổi 10/10 (D19–D24): unit `test_load_skill` (danh sách skill không thân, `/<skill_id>`, function → `tool_request`,
  `SkillLoader` bind/không bind/trần, nhãn, graph chạy `load_skill` + dòng hoạt động, dòng bước 0, lô song song nhiều
  dòng), `test_live_progress` (run gốc không câu platform dựng), `test_approval_modes`/`test_plan_and_execute` (`history`,
  `created_at`, `_history` của view), `test_tool_catalog`; FE `conversationTimeline` (vết theo giờ, mục theo bản, phiếu đã
  duyệt ẩn, bản đang chờ), `PlanCard` (bản 1 giữ chỗ + gạch ngang, bản 2 chỉ phần đổi + số 5–6, "Đổi tên" chỉ khi tên đổi,
  "Không thực hiện"), `ConversationView` (dòng vết tại chỗ đang chạy → xong, không "Chi tiết công việc", thứ tự bản 1 < con
  xong < câu lý do < bản 2), `ActivityBlock` (không mở/thu, `traced`, lượt lỗi).
- Full suite một lần trước merge: `npm run build`, `npm test`, `npm run test:api`, `npm run test:db`.

## Ghi chú cài đặt (lệch so với bản thiết kế đầu)

1. §1: không có message `kind = plan` do platform ghi; tin kế hoạch chữ do web dựng từ `PlanView` tại mục kế hoạch hiện có.
   ~~Chế độ Tự động: bản sửa đổi cập nhật tin tại chỗ, không thêm tin mới cho mỗi bản.~~ Sửa đổi 10/10 (D22): mỗi bản một
   mục theo `created_at` (vẫn dựng từ `PlanView`, không message mới).
2. §2: khối thẻ bước nằm ngay dưới tin kế hoạch (cùng hàng), không phải mục `plan_steps` riêng đứng tại lần giao việc
   đầu. Trạng thái của bước đã giao dùng câu trạng thái luồng hiện có (`TaskStatus`), không phải bộ nhãn cố định.
3. §5: `#n` được nhận ở khung soạn web (không ở API), dùng lại route reply/guidance; kênh khác (Telegram) không có `#n`.
   Dòng mờ dưới tin "#n …" dựng lúc hiển thị, chỉ cho người gửi.
4. §5: chưa làm "<Tên> đang có việc tương tự #n" (việc của người khác không vào `running_tasks`).
5. §6: thẻ ghim chỉ cho request có số `#n` (request cũ vẫn ở dải "đang làm"); thời lượng tính từ tin mở việc.
6. Sửa đổi 10/10 (D14): tool id `plan`, function model thấy giữ tên `propose_plan` (giữ `plan.drafting`, transcript của run
   đang dở và test protocol); outcome nội bộ vẫn `plan_proposal`. `plan` không có grant riêng (không đọc nguồn), nên form
   tạo agent (Spec 016 Q9e'') chỉ đưa `plan` vào lựa chọn khi người tạo chạy được một agent đang bind `plan`.
7. Sửa đổi 10/10 (D15): trần lập lại kế hoạch là hằng của platform `PLAN_MAX_REVISIONS = 3` (trước là
   `planning.max_revisions`); `explore_before_plan` bỏ (agent luôn được gọi tool đọc trước khi lập kế hoạch). Không có cổng
   cả ở chế độ Duyệt kế hoạch: sau "Sửa" (yêu cầu lập lại) agent vẫn có thể giao việc thay vì gửi bản mới — skill dặn
   không làm vậy; platform không chặn. Không tăng `GRAPH_VERSION` (node `plan_blocked` bỏ, không phải điểm chờ).
8. Sửa đổi 10/10 (D16): `DelegationMessage` không còn là thẻ; khung luồng (`AgentThreadView`) không dùng nó nên không đổi.
9. Sửa đổi 10/10 (D19): dòng vết lấy từ dòng hoạt động có sẵn (Spec 025), không thêm sự kiện mới. Nhãn của dòng là
   `activity_label` platform dựng (tiếng Việt cả khi giao diện tiếng Anh, như dòng "đang làm" hiện có); chưa có số kết quả
   ("· 1 tài liệu") vì dòng hoạt động chỉ giữ số ký tự kết quả, không số tài liệu. Dòng của lượt model (suy nghĩ) không
   vào vết (D20).
10. Sửa đổi 10/10 (D19): agent con xong là mục `result` tại `AgentThreadSummary.updated_at` (lần đổi cuối của luồng — với
    luồng đã xong thường là tin kết quả); hàng "N trả lời" dưới tin giao việc vẫn giữ trạng thái sống.
11. Sửa đổi 10/10 (D19): bỏ câu tiến độ platform dựng ở **run gốc** (giữ ở run con) thay vì đánh dấu nguồn của câu trên
    message (không migration). Hội thoại cũ còn các câu platform dựng: nay hiện riêng theo giờ.
12. Sửa đổi 10/10 (D22): kế hoạch ghi trước sửa đổi (không `created_at`, không `history`) giữ một mục như cũ; giờ của bản
    là giờ server lúc node `record_plan` chạy (bản người duyệt sửa giữ giờ của bản đề xuất). Bản 1 hiện tên bước như ở bản
    1 (không ghi đè bằng tên mới); bản sửa ghi "Đổi tên: “cũ” → “mới”". Bước bị bỏ rồi thêm lại: thẻ vẫn ở bản đầu tiên
    có bước đó (sống lại), bản thêm lại ghi "Thêm lại: …" không thẻ mới.
13. Sửa đổi 10/10 (D21): "Chi tiết công việc" bỏ cả ở hội thoại riêng và phòng. Tranh luận đã kết thúc và khối code đã
    chạy chuyển xuống dưới câu trả lời của lượt (đọc API sandbox khi có câu trả lời, không còn chờ mở khối).
14. Sửa đổi 10/10 (D24): chọn `load_skill` **tự có** khi agent bind skill (thay vì bind trong Template) vì skill bind cho
    agent đã là binding và `join_task` là tiền lệ built-in tự có; thêm binding sẽ là một ràng buộc phải khớp mới
    (`required_tools`) mà không thêm kiểm soát nào. Trước đây skill có `required_tools` cũng không cần tool nào để đọc thân.
    Danh sách skill chưa ghi `required_tools` (snapshot không giữ trường này; tool khả dụng đã có ở câu "Tool khả dụng").
15. Rủi ro D24: agent có thể không đọc skill cần thiết (không có cổng). Giảm bằng câu chung của platform ở đầu danh sách
    skill, câu trung tính ở mô tả tool `plan`, và mô tả skill nói rõ khi nào đọc; cần kiểm live A01 có đọc `lap-ke-hoach`
    trước `plan` không.

## Câu hỏi mở

- Thứ tự cài đặt đề xuất: (1) mục 1–3 (kế hoạch chữ, thẻ bước, stream) → (2) mục 4 (song song) → (3) mục 5–6 (`#n`,
  `join_task`, thẻ ghim). Mỗi phần merge được riêng.

## Kết quả review

Chưa có.
