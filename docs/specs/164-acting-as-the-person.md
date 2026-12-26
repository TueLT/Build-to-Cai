# SPEC 164 — Agent làm việc bằng tài khoản của chính người hỏi: đồng ý theo từng agent

- Trạng thái: **Approved** 22/10/2026, quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026 cho vòng 1 của kế
  hoạch production (`/mnt/project-files/plans/streams/README.md`, quy tắc 1: Q&A của rule 6 được miễn; mọi quyết định ghi ở
  mục [Quyết định](#quyết-định)).
- Issue/PR: PR của thread "Platform features backlog" (bước 7 của kế hoạch).
- Owner và nhóm phối hợp: BE + FE; bước 6 giữ chuẩn connector (tài khoản cá nhân, thẻ Kết nối, trang Kết nối:
  [Spec 130](130-connector-standard.md), [Spec 131](131-google-connector-standard.md),
  [Spec 137](137-connect-card-in-conversation.md)); bước 8 giữ bố cục Cài đặt.
- Người/ngày phê duyệt: owner (Project Lead), chấp thuận chung 21/10/2026
- Bảng north-star (`/mnt/project-files/research/north-star/north-star-map.md`): AG-13 (một agent cho cả đội: trò chuyện
  riêng, **làm việc bằng quyền của người đang hỏi, mỗi người tự đồng ý**, trí nhớ chung và ghi chú riêng).
- Nền: [Spec 032](032-per-user-google-oauth.md) (binding `account: user`, header `X-Cai-Subject-Id` = initiator của run,
  không bao giờ dùng tài khoản của người khác hay của tổ chức thay thế), [Spec 130](130-connector-standard.md) (nhiều tài
  khoản mỗi người, `/connectors/my`), [Spec 137](137-connect-card-in-conversation.md) (thẻ trong hội thoại, "Làm tiếp"),
  [Spec 167](167-approvals-v2.md) (quy tắc duyệt), [policy decisions](../decisions/policy-framework-decisions.md) (quyền
  của run = requester ∩ agent ∩ task; delegation không tăng quyền).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `13f9803`. Hiện thực: [platform-core §66](../implementation/platform-core.md).

## Hiện trạng (trước spec này)

Phần lõi của AG-13 đã có:

- Tool có binding `account: user` (ví dụ `personal_drive_search` của Template khởi đầu, `calendar_*` cá nhân của GSM) gọi
  server bằng tài khoản riêng của **initiator của run** (`integrations/mcp_gateway.py`, `subject_of`); run con giữ initiator
  của run gốc. Server áp ACL của nhà cung cấp theo đúng người đó. Thiếu tài khoản → `user_account_not_connected` và thẻ
  "Kết nối" chỉ người hỏi thấy (Spec 137).
- Quyền cAI: `tool.execute` + `source.read` tính requester ∩ agent ∩ scope trước khi gọi.
- Audit `tool_call` ghi cả `agent_id` và `subject_id`.

Còn thiếu so với AG-13 và cách ngành làm:

1. **Người dùng không đồng ý theo từng agent.** Kết nối Google một lần (kể cả khi đăng nhập bằng Google) là mọi agent có
   tool `account: user` dùng được tài khoản đó, kể cả agent con người dùng không nói chuyện trực tiếp và routine chạy lúc
   không ai ngồi xem.
2. **Không có chỗ xem và thu hồi** agent nào đang được dùng tài khoản của mình.
3. **Người khác có thể duyệt thay** một việc ghi bằng tài khoản của bạn: Template cấp `approval.decide` theo role cho người
   khác thì một quản lý duyệt được việc ghi chạy bằng tài khoản riêng của nhân viên.

## Cách ngành làm

| Hệ thống | Tài khoản dùng khi agent làm việc | Đồng ý | Nguồn |
|---|---|---|---|
| Grok Bot, Team Bots | Ứng dụng OAuth dùng quyền của người hỏi; tài khoản kết nối "luôn làm việc với tư cách người mà Bot đang trả lời", không bao giờ dùng cho người khác | Thẻ **Allow** + tên ứng dụng: **Allow once**, **Always allow** (cho tin của bạn tới Bot này / tới mọi Team Bot), **Skip**; xóa ở Settings › General › Team Bots › Clear connector preferences. Thẻ duyệt trong nhóm chỉ người hỏi trả lời | [cursor.com/help/grok-bot/team-bots](https://cursor.com/help/grok-bot/team-bots.md), [docs.x.ai/grok-bot/team-bots](https://docs.x.ai/grok-bot/team-bots) |
| Microsoft Copilot Studio | "End-user credentials": agent nhắc người dùng đăng nhập rồi làm bằng tài khoản của họ; admin chặn được "maker-provided credentials" | Đăng nhập lúc cần; agent chạy theo lịch/tự động **thất bại** khi chặn credential của người làm agent, vì "mọi trigger phải có người dùng đang hoạt động" | [learn.microsoft.com … configure-no-maker-authentication](https://learn.microsoft.com/en-us/microsoft-copilot-studio/configure-no-maker-authentication) |
| Microsoft Entra Agent ID | On-behalf-of: agent đổi token của người dùng lấy token cho chính agent | Người dùng (hoặc admin cấp trước) đồng ý quyền delegated cho **danh tính của agent** | [learn.microsoft.com … agent-on-behalf-of-oauth-flow](https://learn.microsoft.com/en-us/entra/agent-id/agent-on-behalf-of-oauth-flow) |
| IETF draft "OAuth on-behalf-of user" | Token mang cả người dùng và agent (`act`) | Màn đồng ý **phải nêu tên agent**; quyền = giao của người dùng, agent và API | [WorkOS](https://workos.com/blog/oauth-on-behalf-of-ai-agents), [datatracker](https://datatracker.ietf.org/doc/draft-oauth-ai-agents-on-behalf-of-user/) |
| Per-user OAuth (Composio) | Token riêng mỗi người, mã hóa, model không thấy | Thu hồi theo từng người không làm hỏng agent của người khác; mọi hành động truy về một người | [composio.dev](https://composio.dev/blog/per-user-oauth-for-ai-agents) |

Điểm chung: (1) agent dùng tài khoản của chính người hỏi, không bao giờ của người khác; (2) **đồng ý nêu tên agent**, có lựa
chọn một lần và luôn luôn; (3) thu hồi được; (4) việc chạy không người (theo lịch) không được hỏi ai nên chỉ chạy khi đã có
đồng ý từ trước.

## Mục tiêu

1. Agent chỉ dùng tài khoản riêng của bạn khi **bạn đã đồng ý cho chính agent đó** (hoặc cho mọi agent).
2. Thẻ "Cho phép" trong hội thoại, ngay chỗ agent cần: Chỉ lần này / Luôn cho phép agent này / Luôn cho phép mọi agent /
   Bỏ qua. Chưa kết nối tài khoản thì cùng thẻ đó kết nối luôn.
3. Cài đặt › Kết nối liệt kê agent được dùng tài khoản của bạn, thu hồi từng dòng hoặc tất cả.
4. Việc ghi bằng tài khoản của bạn chỉ bạn duyệt.
5. Routine và việc chạy không người chỉ dùng đồng ý "luôn"; thiếu thì không gọi và báo lại.

## Thiết kế

```mermaid
flowchart TD
  toolcall["Agent gọi tool account: user"] --> gate["Gateway: quyền tool.execute ∩ source.read"]
  gate --> subj["Subject = initiator của run"]
  subj --> consent{"Đồng ý của subject cho agent này?"}
  grants[("connector_consents, RLS")] --> consent
  consent -->|"luôn: agent này hoặc mọi agent"| server["Server connector, X-Cai-Subject-Id"]
  consent -->|"một lần: cùng hội thoại, lượt kế tiếp do chính người đó gửi"| server
  consent -->|"không có"| deny["Không gọi server: user_consent_required, ghi audit"]
  deny --> card["Thẻ Cho phép dưới câu trả lời, chỉ người hỏi thấy"]
  card -->|"chọn và Cho phép"| grants
  card -->|"chưa kết nối"| link["Kết nối tài khoản riêng, cửa sổ con"]
  card -->|"Làm tiếp"| toolcall
  settings["Cài đặt › Kết nối: thu hồi"] --> grants
```

### §1 Đồng ý (consent)

- Một đồng ý = (người, connector, agent | mọi agent, phạm vi):
  - `always`: tới khi người đó thu hồi. `agent_id` null = mọi agent của tổ chức (cả agent thêm sau).
  - `once`: gắn với một hội thoại, hết hạn sau 30 phút nếu chưa dùng. Lượt đầu tiên **do chính người đó gửi** trong hội thoại
    đó (không phải routine) dùng nó thì nó gắn vào lượt ấy (`request_id`); mọi lời gọi trong cả cây run của lượt ấy được
    phép, lượt khác thì không. Giống "Allow once covers this reply and your next message" của Grok Bot.
- Đồng ý thuộc org hiện tại (space có bảng riêng như mọi dữ liệu org), không chuyển giữa org.
- Chỉ chính người đó tạo/thu hồi đồng ý của mình (`identity.link` / `identity.read` trên chính mình, như tài khoản cá nhân của
  Spec 032). Admin không đồng ý thay ai được.
- Ngắt tài khoản không xóa đồng ý (đồng ý là về agent, tài khoản là về kết nối); kết nối lại thì đồng ý cũ còn dùng.

### §2 Gateway (`integrations/mcp_gateway.py`)

Sau bước quyền tool và sau khi có subject (binding `account: user`), trước khi dựng kết nối tới server:

1. Không có kiểm tra đồng ý (`consent_of` không truyền vào gateway) → như cũ. Chỉ runner của agent truyền; làm mới thẻ HTML
   theo quyền người xem (Spec 068, `task_services/artifact_refresh.py`) là người đó tự bấm làm mới, không có agent quyết
   định gì, nên không cần.
2. `consent_of(run_id, agent_id, connector_id, subject_id)` → được / không (đọc đồng ý `always` của agent hoặc mọi agent,
   hoặc `once` hợp lệ cho lượt của run và gắn nó vào lượt).
3. Không được → không gọi server, audit `tool_call` `deny` mã `user_consent_required`, kết quả lỗi kèm `connection_needed`
   với `reason: consent`, `agent_id`, `agent_name`. Model thấy câu cố định do cAI viết (`CONSENT_NOTE`): người hỏi chưa cho
   agent này dùng tài khoản riêng; cAI hiện thẻ Cho phép dưới câu trả lời; nói ngắn gọn cần quyền gì, đừng thử lại trong
   lượt này.

Gateway chỉ kiểm đồng ý cho binding `directory:<id>` (có `connector_id`); binding `env:` (dev) không có tài khoản cá nhân.

### §3 Thẻ "Cho phép" (FE, cạnh thẻ Kết nối)

- Gom `connection_needed` có `reason: consent` từ dòng hoạt động của cả cây run như Spec 137; mỗi (connector, agent) một
  thẻ; chỉ người hỏi của lượt thấy. Đã trả lời → không vẽ: có đồng ý `always` cho agent đó hoặc mọi agent, hoặc một đồng ý
  `once` cho (connector, agent) trong hội thoại tạo sau lời gọi bị chặn (kể cả khi lượt sau đã dùng nó).
- Nội dung: "Cho phép **<agent>** dùng tài khoản <connector> của bạn?" và một câu: agent đọc/ghi bằng chính tài khoản của
  bạn, trong quyền của bạn; việc ghi vẫn chờ bạn duyệt. Chọn: Chỉ lần này (mặc định), Luôn cho phép <agent>, Luôn cho
  phép mọi agent. Nút **Cho phép** và **Bỏ qua**.
- Chưa có tài khoản dùng được → nút là **Kết nối và cho phép**: ghi đồng ý rồi mở cửa sổ đăng nhập như thẻ Kết nối.
- Xong → "Đã cho phép" kèm **Làm tiếp** (như Spec 137 §7: gửi agent một câu nhờ làm tiếp, không tự chạy lại).
- Bỏ qua → thẻ thu lại "Đã bỏ qua", không lưu consent và gửi một lượt mới cho agent đang trả lời: tiếp tục việc vừa rồi
  mà không dùng tài khoản đó, không gọi lại connector trong lượt này và nêu rõ phần không thể xác minh. Nếu thẻ nằm ở
  dòng hoạt động không có agent để gửi tiếp thì chỉ thu thẻ như cũ.

### §4 Cài đặt › Kết nối

Dưới phần tài khoản riêng: **Agent được dùng tài khoản của bạn** — mỗi connector một nhóm, mỗi dòng là agent (hoặc "Mọi
agent") kèm ngày cho phép và nút **Thu hồi**; **Thu hồi tất cả** để mọi agent hỏi lại. Đồng ý "một lần" không hiện (ngắn hạn).

### §5 Chỉ chính người đó duyệt việc ghi bằng tài khoản của mình

Đã đúng sẵn, không thêm code: tài khoản riêng là của **initiator của run** (`X-Cai-Subject-Id`, Spec 032), và mọi phiếu effect
có `approver_ref = run.initiator_id` (`persistence/approvals.py`); `POST /approvals/{id}/decisions` chỉ nhận từ đúng
`approver_ref`, người khác → 403 `forbidden` lý do `actor_not_approver` (kể cả khi role cho `approval.decide`; deny được audit). Vậy việc ghi
bằng tài khoản riêng chỉ chính chủ tài khoản duyệt. Spec này thêm test DB giữ điều đó (người khác trong org quyết định phiếu
ghi bằng tài khoản riêng → 403). Bộ duyệt tự động vẫn chạy theo chế độ và quy tắc của chính người đó (Spec 167).

### §6 Việc chạy không người

Lượt sinh ra từ routine (lịch, webhook, việc tiếp nối agent đề xuất — có `routine_occurrences.request_id`) không dùng được
đồng ý `once`. Thiếu đồng ý `always` → lời gọi bị từ chối như §2; câu trả lời của lượt nói cần cho phép và thẻ hiện trong
hội thoại của routine cho người tạo routine. Như Copilot Studio: không ai đồng ý hộ lúc không có người.

### §7 API

| Route | Quyền | Ghi chú |
|---|---|---|
| `GET /api/v1/connectors/my/consents?conversation_id=` | `identity.read` trên chính mình | `items`: đồng ý `always` của tôi (connector, agent, tên agent, ngày); `once`: đồng ý một lần của tôi trong hội thoại đó (đã dùng hay chưa, `used`) để thẻ đã trả lời không vẽ lại |
| `POST /api/v1/connectors/my/{connector_id}/consents` | `identity.link` trên chính mình | `{agent_id: str \| null, scope: once \| always, conversation_id?}`; `once` cần `conversation_id` của hội thoại mình đọc được và `agent_id`; agent phải có trong Template hiện hành; 201; Idempotency-Key; audit `connector.consent_granted` |
| `DELETE /api/v1/connectors/my/consents/{consent_id}` | `identity.link` | 204; audit `connector.consent_revoked` |
| `DELETE /api/v1/connectors/my/consents` | `identity.link` | thu hồi tất cả; 200 `{revoked: n}`; audit một dòng mỗi đồng ý |

`connection_needed` (dòng hoạt động, `GET /runs/{id}/activity`) thêm `reason: consent`, `agent_id`, `agent_name`.

### Dữ liệu

`connector_consents` (RLS theo org, `enable_org_rls`): `consent_id`, `org_id`, `principal_id`, `connector_id`, `agent_id`
(null = mọi agent), `scope` (`once` | `always`), `conversation_id`, `request_id` (lượt đã dùng `once`), `expires_at`,
`created_at`. Một đồng ý `always` mỗi (người, connector, agent | mọi agent). Không có token hay dữ liệu nhà cung cấp.

### Bảo mật

- Đồng ý chỉ thu hẹp: không đồng ý thì không gọi; có đồng ý thì vẫn qua mọi kiểm tra cũ (quyền tool, ACL nhà cung cấp, duyệt
  việc ghi, sàn duyệt của bước 3).
- Model không thấy và không tạo được đồng ý (route chỉ nhận người dùng; không có tool nào ghi đồng ý).
- Thẻ "Cho phép" do server quyết định có hiện (mã của gateway), FE chỉ vẽ; route ghi đồng ý kiểm lại agent và hội thoại.
- Audit: `connector.consent_granted` / `connector.consent_revoked`; `tool_call` `deny` `user_consent_required`.

## Quyết định

Quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026.

1. **Đồng ý theo agent, ba mức** (một lần, luôn cho agent này, luôn cho mọi agent) như Grok Bot; đồng ý nêu tên agent như
   IETF draft. Không có mức "luôn cho Template/space" riêng.
2. **Kiểm ở gateway, trước khi gọi server**, cùng chỗ với subject của Spec 032; tài khoản của người khác vẫn không bao giờ
   dùng thay.
3. **Thẻ Cho phép gộp bước kết nối** khi chưa có tài khoản, để người dùng không phải đi hai thẻ.
4. **"Một lần" = lượt kế tiếp do chính người đó gửi trong hội thoại, trong 30 phút.**
5. **Routine chỉ dùng đồng ý "luôn".**
6. **Việc ghi bằng tài khoản riêng chỉ chính người đó duyệt.**
7. **Đồng ý có sẵn cho người đã dùng trước spec này: không.** Lần đầu sau khi cập nhật, mỗi agent hỏi một lần. Cái giá là
   một thẻ thêm cho người dùng hiện có (ít người: chỉ Template khởi đầu và GSM có tool cá nhân); đổi lại không agent nào
   dùng tài khoản riêng mà người đó chưa thấy tên.
8. Sản phẩm khả dụng trước (owner 22/10): không có token mang danh tính agent phía nhà cung cấp (`act`, RFC 8693; Google và
   Meta chưa hỗ trợ), không có báo cáo đồng ý cho kiểm toán ngoài audit, không có admin đặt chính sách đồng ý cho cả tổ
   chức. Thêm sau không cần đổi bảng (cột `scope` mở rộng được).

## Tiêu chí chấp nhận

1. Agent gọi tool `account: user` khi người hỏi chưa đồng ý cho agent đó → server không được gọi, audit `deny`
   `user_consent_required`, thẻ "Cho phép" chỉ người hỏi thấy, nêu tên agent.
2. Chỉ lần này → lượt kế tiếp do người đó gửi chạy được (kể cả agent con là chính agent đã được phép), lượt sau nữa thì hỏi
   lại; routine không dùng được.
3. Luôn cho phép agent này / mọi agent → các lượt sau không hỏi; agent khác (khi chỉ cho agent này) vẫn hỏi.
4. Chưa kết nối → "Kết nối và cho phép" ghi đồng ý rồi kết nối; "Làm tiếp" chạy tool bằng tài khoản vừa kết nối. "Bỏ qua"
   không ghi consent và tạo lượt tiếp tục không dùng tài khoản đó khi thẻ gắn với câu trả lời của agent.
5. Cài đặt › Kết nối liệt kê đồng ý "luôn", thu hồi một và tất cả; sau khi thu hồi agent hỏi lại.
6. Người khác duyệt việc ghi bằng tài khoản riêng của người hỏi → 403 lý do `actor_not_approver` (luật có sẵn, test mới).
7. Người khác không đọc, tạo hay xóa được đồng ý của một người (404/403); admin không tạo hộ.

## Test

- Unit: gateway (`backend/tests/unit/test_mcp_subject_account.py`): thiếu đồng ý → không gọi server,
  `user_consent_required`, `connection_needed.reason = consent` kèm agent; có đồng ý → gọi; binding `env:` và binding của
  org không hỏi.
- DB: `backend/tests/integration/test_connector_consents_flow.py`: route (tự phục vụ, idempotency, audit, thu hồi, kiểm
  agent/hội thoại/connector), agent thật qua runner hỏi trước khi dùng tài khoản, "Chỉ lần này" dùng cho lượt kế tiếp rồi
  hỏi lại, quy tắc nhận `once` (lượt của routine, người khác, lượt trước khi cho phép, hội thoại/agent khác, hết hạn).
  `test_meeting_flow.py`: người khác duyệt việc ghi bằng lịch riêng → 403. Test của luồng trước spec này seed đồng ý
  `always` qua `tests/db_support.py: personal_accounts_allowed`.
- Web: `ConsentCard.test.tsx` (thẻ, Kết nối và cho phép, đã trả lời thì không vẽ, Bỏ qua tiếp tục không dùng tài khoản,
  phần Cài đặt › Kết nối).
- E2E: `tests/e2e/consent-card.spec.ts` (`@goal:H2 @ns:AG-13`); `tests/e2e/connect-card.spec.ts` cho phép trước qua API
  (thẻ Kết nối giữ nguyên) và thu hồi ở cuối.

## Việc của owner

Không có.

## Hạn chế

- Nhà cung cấp chỉ thấy người dùng, không thấy agent (OAuth hiện nay không có danh tính agent); cAI giữ cả hai trong audit.
- Đồng ý theo agent, không theo tool hay theo thao tác; việc ghi vẫn luôn qua duyệt.
- Thẻ không đồng bộ giữa các tab đang mở; Bỏ qua không lưu nên tải lại trang thì thẻ của lượt đó hiện lại.
- Thẻ ở lượt của routine vẫn có "Chỉ lần này", nhưng nó chỉ dùng cho lượt nhắn tới của người đó; lần chạy sau của routine cần
  "Luôn cho phép".
