# SPEC 086 — Câu hỏi trắc nghiệm trên thẻ câu hỏi của agent

- Trạng thái: **Đã duyệt, đã triển khai**
- Issue/PR: bổ sung tính năng (tách từ ý tưởng "skill tạo skill": phỏng vấn ngắn bằng trắc nghiệm là người dùng đầu tiên)
- Owner và nhóm phối hợp: BE (harness, API, persistence) + FE
- Người/ngày phê duyệt: owner (Hoang Phong), 16/10/2026 ("ok build it"). Owner yêu cầu viết spec cùng ngày: "create a spec
  to create a tool to create mcq card, similar to how claude does it".
- Quyết định nền: [Spec 055](055-rooms-and-agent-dialogue.md) §5–6 (hỏi requester, `ask_member` trong phòng),
  [Spec 019](019-moderated-debate.md) (phân xử tranh luận: tiền lệ duy nhất của câu trả lời có cấu trúc),
  [Spec 005](005-policy-framework.md) §3 (digest của reply), [Spec 081](081-approval-decision-status-line.md) (thẻ câu
  hỏi `ask-card`).

## Bối cảnh

Hôm nay agent chỉ hỏi được bằng một chuỗi chữ, người trả lời bằng chữ tự do:

1. **Tool.** `ask_requester` nhận đúng `question: str` (`backend/harness/runtime/native_protocol.py:164-165`);
   `ask_member` thêm `member` (`:168-170`). Cả hai sinh `HumanRequestOutcome` với `wait_reason = input`
   (`backend/harness/runtime/types.py:1044-1065`). Args sai → `NativeOutputError` (`native_protocol.py:480-497`) → lượt
   sửa như mọi control tool.
2. **Chờ.** `prepare_input`/`await_input` (`backend/harness/coordination/graphs.py:2033-2060`) mở
   `interrupt` với `wait_id = <run>:input:<rev>` (hoặc `<run>:member:<rev>`). Orchestrator ghi
   `runs.output = {"question": …}` (`orchestrator.py:1111-1129`). Tin câu hỏi có id
   `msg:<run>:wait:<wait_id>:<rev>`, loại `question`, chữ lấy từ `output.question` (`persistence/harness_stores.py:170-172`).
3. **Trả lời.** `POST /api/v1/runs/{run_id}/replies` (`backend/api/v1.py:587-621`), thân `RunReplyCommand`
   (`backend/api/schemas/commands.py:92-98`: `wait_id`, `wait_revision`, `text` ≥ 1 ký tự, `attachment_refs`, `judgment`
   chỉ cho tranh luận). Digest bind theo `reply_payload` (`task_services/platform.py:132-141`); field tùy chọn chỉ vào
   digest khi có mặt.
4. **Model thấy gì.** Kết quả của control call là ghi chú cố định `HANDLED` (`runtime/transcript.py:63-64, 242`); câu
   hỏi và câu trả lời vào **history** thành hai tin (`graphs.py:2050-2060`). Trong phòng, câu trả lời được bọc
   `member.answer` / `member.answer_by_requester` (`runtime/messages.py:390-393`).
5. **Web.** Thẻ `ask-card` (`apps/web/src/components/workspace/ConversationView.tsx:1175-1283`): câu hỏi dạng Markdown,
   nút "Trả lời" gắn wait vào ô soạn (`armReply`, `:677-681`); trong phòng có "Trả lời thay" và "Bỏ qua". Nút trả lời
   nhanh chỉ có ở cổng điều tra (`:920-931`) và chỉ gửi chữ cố định. `DebatePanel.tsx:109-220` là mẫu gần nhất: nút gửi
   `text` kèm `judgment`.
6. **Telegram** đã sang legacy (owner 16/10/2026): gateway tháo khỏi app, spec này không làm gì cho Telegram.

Không có chỗ nào có câu hỏi kèm phương án.

## Chuẩn ngành (nghiên cứu web)

| Hệ thống | Cách làm |
|---|---|
| Claude Agent SDK / Claude Code `AskUserQuestion` | Tool riêng. `questions` 1–4 câu; mỗi câu có `question`, `header` (≤ 12 ký tự, hiện thành chip), `options` 2–4 phương án `{label, description}`, `multiSelect`. Ứng dụng luôn thêm "Other" nhận chữ tự do; giá trị trả về là chữ người gõ, không phải chữ "Other". Trả lời là map `câu hỏi → nhãn` (nhiều lựa chọn: mảng nhãn hoặc nối ", "). Có `response` tự do khi người bỏ thẻ và gõ câu khác. Tùy chọn `preview` (Markdown/HTML) cho từng phương án. Không dùng được trong subagent. |
| MCP elicitation (spec 2025-06-18) | Server xin client một form có `requestedSchema` (JSON Schema phẳng, kiểu nguyên thủy, `enum` cho trắc nghiệm). Ba kết quả: `accept` (kèm `content`), `decline`, `cancel`. Hai bên nên validate theo schema; không được xin thông tin nhạy cảm. |
| Adaptive Cards `Input.ChoiceSet` (Teams, Copilot Studio) | `isMultiSelect`; kiểu `compact` (dropdown), `expanded` (radio/checkbox), `filtered` (tìm kiếm). |
| Slack Block Kit | `radio_buttons`, `checkboxes` (≤ 10 phương án) trong tin; bấm sinh payload `block_actions`. |

Điểm chung: phương án có **nhãn ngắn + mô tả**; luôn có lối thoát chữ tự do; số phương án ít (2–4 với agent, ≤ 10 với
chat app); câu trả lời trả về có cấu trúc và được validate theo đúng câu hỏi đã hỏi.

Nguồn:
- [Claude Agent SDK — Handle approvals and user input](https://code.claude.com/docs/en/agent-sdk/user-input) (đã đọc trang
  gốc: định dạng câu hỏi, giới hạn 1–4 câu và 2–4 phương án, `header` ≤ 12 ký tự, "Other", `answers`, `response`, `preview`)
- [MCP specification — Elicitation (2025-06-18)](https://modelcontextprotocol.io/specification/2025-06-18/client/elicitation)
  (trích đoạn tìm kiếm)
- [Adaptive Cards — Input.ChoiceSet](https://vnext.adaptivecards.io/explorer/Input.ChoiceSet.html) (trích đoạn)
- [Slack — Block elements](https://api.slack.com/reference/block-kit/block-elements) (trích đoạn)

## Mục tiêu

1. Agent hỏi được **1–4 câu trắc nghiệm trong một thẻ**, mỗi câu 2–4 phương án có nhãn và mô tả, chọn một hoặc nhiều.
2. Người trả lời bằng **một cú bấm** khi chỉ có một câu chọn một; nhiều câu thì đi từng câu, thẻ ghi "n/N"; luôn có
   phương án "Khác: …" để gõ chữ; vẫn trả lời được bằng ô soạn như hôm nay.
3. Câu trả lời đi qua **đúng route reply hiện có**, được server kiểm khớp với câu đã hỏi, và model nhận một câu trả lời rõ
   ràng ("Câu → phương án").
4. Phòng (Spec 055 §6) và người xem lại hội thoại vẫn đọc được câu hỏi và câu trả lời.

## Ngoài phạm vi

- `preview` cho phương án (Markdown/HTML) như Claude; có thể dùng lại artifact sandbox sau.
- Telegram: kênh đã sang legacy (owner 16/10/2026); không làm bản chữ hay nút cho Telegram.
- Form tổng quát (ô số, ngày, chữ có validate) kiểu MCP elicitation.
- Đổi thẻ phân xử tranh luận (Spec 019) và nút cổng điều tra sang thẻ mới.
- Hỏi agent cha (`ask_parent`) bằng trắc nghiệm: đó là trao đổi giữa agent.
- Câu trả lời trắc nghiệm không cấp quyền, không là phê duyệt (như câu trả lời chữ hôm nay).

## Thiết kế đề xuất

```mermaid
sequenceDiagram
  participant M as Model
  participant H as Harness (native protocol, graph)
  participant DB as DB (runs, messages, run_replies)
  participant W as Web (ask-card)
  M->>H: ask_requester(question, choices)
  H->>H: validate args (1-4 câu, 2-4 phương án)
  H->>DB: run waiting_human, output.question + output.choices
  H->>DB: tin question kèm messages.choices
  DB-->>W: thẻ có nút phương án và nút Khác
  W->>DB: POST replies (choice_answers)
  DB->>DB: kiểm choice_answers khớp output.choices, server dựng text
  DB->>H: resume cùng run
  H->>M: history: câu hỏi đã render + "Câu → phương án"
```

### 1. Tool: thêm `choices` vào `ask_requester` và `ask_member`

Không thêm tool mới (quyết định 1). Hai tool hỏi người nhận thêm field tùy chọn:

```text
choices: list[ChoiceQuestion] | null   (1–4 phần tử)
ChoiceQuestion:
  header: str        (1–16 ký tự; chip ngắn, vd "Đối tượng")
  question: str      (câu hỏi đầy đủ, một dòng, ≤ 300 ký tự)
  options: list[ChoiceOption]  (2–4 phần tử, nhãn không trùng trong một câu)
  multi_select: bool (mặc định false)
ChoiceOption:
  label: str         (1–40 ký tự, 1–5 từ)
  description: str   (≤ 120 ký tự; hệ quả hoặc đánh đổi của phương án)
  recommended: bool  (mặc định false; tối đa một phương án mỗi câu)
```

- `question` cũ vẫn bắt buộc và thành **câu dẫn** của thẻ (vd "Mình cần chốt ba điểm trước khi viết skill.").
- Platform luôn thêm phương án cuối **"Khác: …"** (en "Other: …") có ô nhập chữ; model **không** tự viết phương án
  "Khác"/"Other" (mô tả field nói rõ; nhãn trùng các từ đó bị từ chối).
- Mô tả field: dùng `choices` khi câu trả lời là một lựa chọn trong vài phương án rõ ràng; câu hỏi mở (tên, số, mô tả)
  thì chỉ hỏi bằng chữ. Phương án đề xuất đặt đầu và bật `recommended`.
- Args sai giới hạn → `NativeOutputError` → lượt sửa (cơ chế sẵn có). Field nullable để giữ schema strict.
- `ask_member` cùng field; số câu hỏi thành viên vẫn theo `CAI_MAX_MEMBER_QUESTIONS` (một thẻ tính là một câu hỏi).

### 2. Lưu

- `HumanRequestOutcome` thêm `choices` (cùng model, validate lại ở trusted adapter). `prepare_input` lưu
  `input_choices` vào state; `await_input` đưa `choices` vào payload `interrupt`; orchestrator ghi
  `runs.output.choices` cạnh `question`.
- Tin câu hỏi: cột mới `messages.choices jsonb NULL` (migration 0072), điền khi `_publish_message`
  ghi tin `wait:` có `output.choices`. `Message` view thêm `choices: list[ChoiceQuestionView] | None` (None với mọi tin
  khác, tin cũ và tin bị ẩn vì quyền). Chữ tin (`text`) vẫn chỉ là câu dẫn để web không hiện hai lần.
- Model, kiểm và dựng chữ nằm ở module thuần `backend/domain/choices.py`. `render_choices_text(question, choices)` dựng bản chữ: câu dẫn + từng câu với phương án đánh số
  `1.`, `2.`… kèm mô tả. Dùng cho history của model (§4), để câu trả lời gõ tay (vd "1, 3") vẫn có ngữ cảnh.

### 3. Trả lời: `choice_answers` trên route reply hiện có

```text
RunReplyCommand
  text: str | null          (đổi: bắt buộc khi không có choice_answers)
  choice_answers: list[ChoiceAnswer] | null
ChoiceAnswer:
  question_index: int       (0-based, mỗi câu đúng một lần, đủ mọi câu)
  selected: list[int]       (chỉ số phương án; một phần tử nếu chọn một)
  other_text: str | null    (≤ 500 ký tự; chữ của "Khác: …")
```

- Server (`reply_to_run`) đọc `runs.output.choices` của đúng wait và kiểm: wait có `choices`; đủ câu, không trùng câu;
  chỉ số trong khoảng; câu chọn một có đúng một lựa chọn (một phương án **hoặc** `other_text`); câu chọn nhiều có ít nhất
  một (phương án và/hoặc `other_text`). Sai → 422 `invalid_choice_answer`; wait/revision lệch → 409 như hôm nay.
- Server **dựng `text`** từ `choice_answers` (client không gửi `text` kèm): mỗi câu một dòng `<header>: <nhãn>[, <nhãn>]`
  hoặc chữ của "Khác: …" (chữ thường, vì tin của người không render Markdown). Tin của người trong hội thoại là chữ này,
  nên web và người xem lại đọc cùng một nội dung; model đọc bản ở §4.
- Gửi `text` **hoặc** `choice_answers`, không cả hai (sai → 422 validation); `choice_answers` không dùng cùng `judgment`.
- Digest: reply trên thẻ bind `choice_answers` đúng như người gửi **thay cho** `text` (`reply_payload`), vì chữ do server
  dựng từ `choice_answers` và phương án cố định của wait. Nhờ vậy replay cùng Idempotency-Key tính lại được digest sau khi
  run đã chạy tiếp; digest của reply bằng chữ không đổi. `run_replies` lưu `choice_answers` đúng như người gửi (cột jsonb
  mới, cùng migration); worker tính lại digest từ đó và chuyển `choice_answers` vào giá trị resume.
- Trả lời bằng ô soạn (chữ tự do, kể cả "1, 3") vẫn hợp lệ: không có `choice_answers`, model tự hiểu theo history.

### 4. Model thấy gì

- History tin câu hỏi: `render_choices_text(…)` thay cho `input_question` thuần, nên một câu trả lời chữ "1, 3" vẫn có
  ngữ cảnh. Lượt sau trong cùng hội thoại cũng vậy: history đọc từ DB (`history_for_request`, bản tóm tắt hội thoại) dựng
  lại câu hỏi từ `messages.choices`.
- History tin trả lời: chữ server dựng ở §3, mỗi dòng "<câu hỏi> → <nhãn>" (bản cho model ghi đầy đủ câu hỏi thay cho
  `header`). Trong phòng vẫn bọc `member.answer` / `member.answer_by_requester`.
- Không đổi `HANDLED`; không thêm tool result có cấu trúc.

### 5. Web

- `ask-card` có `message.choices` và wait đang mở: dưới câu dẫn là **một câu mỗi lần**. Đầu khối: bộ đếm **"n/N"**
  (vd "1/3", chỉ hiện khi N > 1) và chip `header`; rồi câu hỏi và các phương án dạng hàng bấm được (nhãn đậm, mô tả chữ
  phụ; radio cho chọn một, checkbox cho chọn nhiều; badge "Đề xuất"). Hàng cuối luôn là **"Khác: [ô nhập]"**.
- **Một câu, chọn một:** bấm phương án là gửi luôn.
- **Nhiều câu:** câu chọn một → bấm là sang câu kế; câu chọn nhiều hoặc "Khác: …" → nút "Tiếp". Có "Quay lại". Sau câu cuối
  là bước xem lại: mỗi dòng `header` → câu trả lời (bấm để sửa câu đó) và nút "Gửi". Chỉ một reply cho cả thẻ.
- Ô soạn vẫn dùng được: dòng phụ "Hoặc trả lời bằng chữ" gắn wait như nút "Trả lời" hiện có.
- Sau khi trả lời (wait đóng hoặc đổi revision): thẻ thành chỉ đọc, gọn lại thành câu dẫn; tin trả lời của người hiện ngay
  dưới (chữ do server dựng).
- Phòng: người được hỏi và requester cùng thấy nút; requester vẫn có "Bỏ qua" như hôm nay; người khác chỉ xem.
- Gửi lỗi 409/422: báo lỗi trên thẻ, giữ lựa chọn để gửi lại.
- Bàn phím: Tab/Enter/Space. Câu chọn nhiều dùng checkbox chuẩn; câu chọn một là nút `aria-pressed` có dấu tròn (không
  dùng radio thật vì phím mũi tên đổi lựa chọn của radio, sẽ gửi hoặc sang câu khi người dùng chỉ đang di chuyển). Phím số
  chọn nhanh để sau.

### 6. Quyền, audit, trace

- Không route mới, không đổi dòng trong `backend/tests/route_authorization.py`. `REQUEST_REPLY` và kiểm ai được trả lời
  giữ nguyên (`platform.py:1860-1887`); `choice_answers` nằm trong digest nên audit ghi đúng thứ đã gửi.
- Trace hiện `choices` trong args của control call như các args khác.

## Phạm vi file/module

- BE: `harness/runtime/native_protocol.py` (args, mô tả), `harness/runtime/types.py` (`HumanRequestOutcome.choices`),
  domain mới cho model choice và `render_choices_text`, `harness/coordination/graphs.py` (`prepare_input`, `await_input`),
  `harness/coordination/orchestrator.py` (`output.choices`), `persistence/harness_stores.py` (`messages.choices`),
  `api/schemas/commands.py`, `api/schemas/views.py`, `task_services/platform.py` (`reply_payload`, kiểm `choice_answers`,
  dựng text), `persistence/replies.py`, migration mới; test unit cho validate/render,
  test API reply, integration DB (`test:db`) cho cột mới.
- FE: `components/workspace/ConversationView.tsx` (ask-card), component mới `ChoiceCard.tsx`, `api/useConversation.ts` và
  `api/client.ts` (`choice_answers`), `api/schema.d.ts` (sinh lại), i18n vi/en, test Vitest.

## Dependency và contract

- Đổi tool schema của `ask_requester`/`ask_member` (thêm field tùy chọn). Đổi system prompt chỉ qua mô tả tool.
- Đổi API: `RunReplyCommand.text` thành tùy chọn khi có `choice_answers` (client cũ không ảnh hưởng: vẫn gửi `text`);
  `Message.choices` mới. Sinh lại `schema.d.ts`.
- Migration: `messages.choices`, `run_replies.choice_answers` (jsonb, NULL). Tin và reply cũ không backfill.
- Run cũ không đổi (không có `choices`). Không đụng snapshot cấu hình.
- Migration 0072, nối sau 0071 của Spec 087 (PR #209).

## Acceptance criteria

- Model gọi `ask_requester` với 1 câu, 3 phương án, chọn một: web hiện thẻ có 3 hàng + "Khác: …"; bấm một hàng → một reply
  với `choice_answers`; tin của người là "<header>: <nhãn>"; run chạy tiếp và history có câu đã render + "câu → nhãn".
- 3 câu, một câu chọn nhiều: "Gửi" chỉ bật khi đủ cả ba; gửi đúng một reply.
- 3 câu: thẻ ghi "1/3", "2/3", "3/3"; bấm phương án ở câu chọn một sang câu kế; bước xem lại sửa được từng câu.
- "Khác: mỗi tuần một lần": câu trả lời là chữ đó, không phải chữ "Khác".
- `choices` có 5 câu, 1 phương án, nhãn trùng hoặc nhãn "Khác": control call bị từ chối, model sửa lại.
- `choice_answers` thiếu câu, chỉ số ngoài khoảng, hai lựa chọn ở câu chọn một, hoặc gửi cho wait không có `choices`: 422
  `invalid_choice_answer`; wait cũ: 409.
- Trả lời bằng ô soạn "2" vẫn được nhận; model thấy câu hỏi đã render.
- Phòng: người được hỏi bấm được; requester "Trả lời thay" và "Bỏ qua" như cũ; người khác không có nút.
- Người không có quyền trả lời: 403 như hôm nay.

## Verification

Đã chạy (cloud, PostgreSQL 16 + pgvector tạm), trên `main` đã có migration 0070 (Spec 085):
- `npm run test:api`: 2380 pass, 3 skip (gồm `tests/unit/test_choice_questions.py`: kiểm `choices`, kiểm `choice_answers`,
  chữ tin trả lời, bản cho model, function native, lệnh reply, digest, graph chờ input).
- `npm run test:db` toàn bộ (trước khi merge Spec 085): 967 pass, 12 skip, 2 lỗi: `test_debate_flow` (tree budget giữa
  tranh luận) cũng lỗi trên `main`; `test_routine_followup_runner` (`_sample`) chỉ lỗi khi chạy song song, chạy riêng ba
  lần đều pass. Sau khi merge Spec 085: `test_migrations.py`, `test_choice_questions_flow.py`,
  `test_effect_task_result_turn.py`, `test_route_authorization_coverage.py`, `test_basic_chat.py` (316 pass). Test mới:
  `tests/integration/test_choice_questions_flow.py` (route reply, 422/409, lượt sau đọc câu hỏi kèm phương án) và
  `test_0072_choice_questions_columns`.
- `npm test`: 853 test pass (`ChoiceCard.test.tsx`, khối thẻ trắc nghiệm của `ConversationView.test.tsx`,
  `useConversation.test.ts`); `npm run build` pass.

- Trình duyệt (Chromium, model scripted): `tests/e2e/choice-card.spec.ts` (2 test, kịch bản
  `tests/e2e/model-scripts/choice-card.json`) pass. Một câu: bấm "Kho B" là gửi `choice_answers: [{question_index: 0,
  selected: [0]}]`, tin người dùng "Kho: Kho B", run chạy tiếp tới final. Hai câu: chọn một → sang câu 2, chọn nhiều kèm
  "Khác", "Quay lại" giữ lựa chọn, màn xem lại, gửi một reply. Ảnh chụp từng bước không thấy lỗi giao diện. Kịch bản
  scripted phải điền đủ `multi_select`, `description`, `recommended` vì schema strict của function native bắt buộc các
  field này (model thật luôn gửi đủ).
- Sau khi merge Spec 087 (migration 0071): `npm run test:api` 2394 pass; `npm run test:db` 978 pass, 12 skip, 2 lỗi chỉ
  khi chạy song song (`test_queue.py::test_parallel_claims_never_exceed_cap`, `test_meeting_flow.py`), chạy riêng đều
  pass; `npm test` 853 pass; `npm run build` pass.

Chưa kiểm chứng: thử tay `npm run dev:all` với model thật (key chỉ có ở máy owner) để xem model có dùng `choices` đúng
lúc không.

## Giả định

- Model hiện tại (gpt-5.6-terra) tuân schema lồng 2 cấp với strict mode; chưa kiểm.
- Một thẻ tối đa 4 câu đủ cho phỏng vấn của ý tưởng 6 (3–5 câu thành 1–2 thẻ).

## Quyết định (owner, 16/10/2026)

1. Thêm field `choices` vào `ask_requester`/`ask_member`, không thêm tool mới.
2. Tối đa 4 câu mỗi thẻ; luôn có phương án "Khác: …" (owner: *there should be an "other: " choice*).
3. Một câu chọn một: bấm là gửi. Thẻ nhiều câu ghi **"n/N"** để người trả lời biết thẻ có mấy câu (owner).
4. Có badge "Đề xuất" (`recommended`, tối đa một mỗi câu).
5. Telegram sang legacy; spec không làm gì cho Telegram.
6. Mặc định (đổi được): đi từng câu kèm "Quay lại" và bước xem lại trước "Gửi"; `header` tối đa 16 ký tự.

## Câu hỏi mở

Không còn.
