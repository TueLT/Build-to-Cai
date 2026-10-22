# SPEC 171 — Máy tính của agent: xem trực tiếp, tiếp quản, đăng nhập riêng, mật khẩu đã lưu, giao bước cho người

- Trạng thái: **Approved** — decided under the owner's standing approval of 21/10 (round 1 kế hoạch production, bước 5)
- Issue/PR: PR của thread bước 5
- Owner và nhóm phối hợp: BE (API, phiên), FE (panel máy tính, thẻ), bước 8 (đánh bóng UI)
- Người/ngày phê duyệt: owner (Project Lead), 21/10/2026, phê duyệt chung cho round 1
- Quyết định nền: [ADR 032](../decisions/032-agent-computer-architecture.md), [Spec 170](170-agent-computer-sessions-and-tools.md),
  [Spec 054](054-approval-modes-and-live-progress.md) (thẻ duyệt bước)

## Bối cảnh

Check G3: người dùng xem phiên trực tiếp, tiếp quản và trả quyền; đăng nhập trong lúc tiếp quản; model không bao giờ
thấy người gõ gì; dùng lại mật khẩu đã lưu cần xác nhận. Hành trình J8: agent làm việc trong trình duyệt, người xem,
tiếp quản để đăng nhập, trả quyền và duyệt bước submit cuối.

## Cách ngành làm

- dots: mở máy tính không trao quyền điều khiển; **Take over** để dùng chuột/phím, **Return control** để dot làm tiếp;
  đăng nhập riêng qua form gửi thẳng vào trình duyệt từ xa, "outside the conversation", hoặc "Take over to sign in";
  **Save to Passwords** tùy chọn; mật khẩu đã lưu dùng lại cần xác nhận; phiên đăng nhập giữ tới khi đăng xuất hoặc
  site hết hạn (https://learn.chatgpt.com/codex/dots/computers-and-apps).
- Grok Bot: xem màn hình trực tiếp khi mở máy tính từ hội thoại (thấy click, gõ, điều hướng); Bot nhờ người với mật
  khẩu/passkey, mã 2 lớp, CAPTCHA, thanh toán, xác minh danh tính: "complete only the blocked step, then tell the Bot
  to continue. Don't paste passwords or codes into chat" (https://docs.x.ai/grok-bot/computer-and-apps).
- AgentCore Browser: live view cho người xem và tương tác trực tiếp với phiên
  (https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/browser-tool.html).

## Quyết định (decided under the owner's standing approval of 21/10)

### 1. Panel "Máy tính" trong hội thoại

- Mỗi run có dùng máy tính hiện một thẻ nhỏ trong dòng hoạt động ("Máy tính của <agent>: <tiêu đề trang>", ảnh nhỏ mới
  nhất, nút **Xem**). **Xem** mở panel bên phải hội thoại (màn hẹp: toàn màn) với khung hình trực tiếp, URL/tiêu đề,
  trạng thái (Agent đang điều khiển / Bạn đang điều khiển / Đã kết thúc), và các nút **Tiếp quản**, **Trả quyền**,
  **Kết thúc phiên**.
- Chỉ `principal_id` của phiên xem và tiếp quản được. Admin org (quyền `connector.manage`) thấy danh sách phiên đang sống
  của org và kết thúc được, không xem khung hình (khung hình có thể chứa dữ liệu riêng của người dùng).
- Xem trực tiếp không trao quyền; ảnh nhỏ trong dòng hoạt động là ảnh trace (Spec 172 §7).

### 2. Live view và tiếp quản

- **Vé live view:** websocket không mang header danh tính/org như fetch, nên quyền kiểm khi cấp vé
  `POST /api/v1/computer/sessions/{id}/live-ticket` (chủ phiên, phiên còn sống). Vé mã hoá (envelope purpose
  `computer.live`) gắn với phiên + người + org, sống một phút. Websocket `GET /api/v1/computer/sessions/{id}/live?ticket=`
  kiểm vé, `Origin` cùng site, và nếu có cookie phiên thì cookie phải là cùng người.
- Server gửi khung hình JPEG (nhị phân) và mỗi giây (và khi đổi) một tin `{"type": "state", "status", "controller",
  "url", "title", "waiting_for_user"}`. `url`/`title` theo **tab đang hiện** (CDP `Target.getTargetInfo`), nên trang
  người mở lúc tiếp quản hiện đúng ngay. Client gửi sự kiện chuột/phím/chữ JSON; server chỉ nhận khi người này đang điều
  khiển (đọc lại trạng thái một lần trước khi từ chối, vì vừa bấm Tiếp quản), không thì trả
  `{"type": "error", "code": "not_in_control"}`.
- Mã đóng websocket: `4401` vé sai/hết hạn (client xin vé mới), `4403` `Origin` lạ hoặc cookie khác người (dừng, "không
  có quyền"), `4404` phiên đã kết thúc (dừng hẳn), `4429` quá 3 người xem, `1011` máy không phản hồi. Mã khác: nối lại với
  vé mới sau 0,5 → 1 → 2 → 4 → 8 giây ("Đang nối lại"); hết lượt thì "Không kết nối được" và các bước sửa (§7).
- Nguồn khung hình: loại browser dùng CDP `Page.startScreencast` (JPEG chất lượng 60, ack từng khung). Screencast chỉ gửi
  khi trang vẽ lại, nên sau một giây không có khung (trang tĩnh, tab nền) server gửi một ảnh chụp `Page.captureScreenshot`
  để người xem không kẹt ở "Đang kết nối". Người mở khung lúc agent vừa gọi máy (phiên còn `starting`, task Fargate có
  thể mất tới một phút): server gửi `{"type": "state", "status": "starting"}` mỗi giây và chiếu ngay khi máy `ready`;
  quá 90 giây thì đóng `1011` để client nối lại theo nhịp trên. Loại desktop dùng luồng khung hình của `sessiond` (chụp X root khi có thay
  đổi, tối đa 4 khung/giây). Giới hạn 3 người xem mỗi phiên.
- `POST /api/v1/computer/sessions/{id}/control` `{"action": "take" | "return"}`:
  - `take`: `controller = user`. Call tool của agent trong lúc này chờ tối đa 60 giây rồi trả lỗi `computer_busy` ("Người
    dùng đang điều khiển máy tính; đợi họ trả quyền"). Nếu run đang dừng ở thẻ đăng nhập/giao bước của phiên, thẻ vẫn
    mở.
  - `return`: `controller = agent`; ghi khoảng thời gian tiếp quản; kết quả tool kế tiếp của agent kèm ghi chú "Người
    dùng đã điều khiển máy tính từ … tới …; trang có thể đã đổi" — không kèm nội dung người gõ.
- Input lúc tiếp quản: chuột (move/down/up/wheel theo toạ độ khung hình), phím (`keydown`/`keyup` với `key`, `code`,
  phím bổ trợ) cho phím điều khiển, và chữ (`text`, `insertText`, gồm cả IME tiếng Việt) cho mọi ký tự in được — client
  không gửi ký tự in được dưới dạng phím, nên không gõ trùng. Loại browser: CDP `Input.dispatchMouseEvent` /
  `dispatchKeyEvent` (`rawKeyDown`/`keyUp`) / `insertText`; riêng Enter có thêm sự kiện `char` "\r" để gửi form như người
  gõ, Tab thì không (thêm `char` "\t" là nhảy hai ô). Loại desktop: API input của `sessiond` (xdotool).
- **Không lưu, không gửi model:** khung hình lúc người điều khiển, sự kiện phím/chuột của người. Trace ghi một dòng
  `take_over` / `return_control` (ai, lúc nào, bao lâu), không ghi nội dung.

### 3. Đăng nhập riêng

- Agent gọi `browser_request_sign_in(reason, site?)` → platform tạo thẻ duyệt bước (`kind: computer.sign_in`, luôn là
  người) trong hội thoại: "<agent> cần bạn đăng nhập vào <domain>: <lý do>", ảnh trang hiện tại, và các lựa chọn:
  - **Đăng nhập riêng**: form trong thẻ. API đọc ô đăng nhập hiện có trên trang (`POST .../sign-in/fields`): chỉ nhãn và
    loại ô (tài khoản, mật khẩu, mã xác minh, khác), không đọc giá trị. Người điền; `POST .../sign-in` gõ giá trị vào
    đúng ô qua CDP (`DOM.focus` + `Input.insertText`), tuỳ chọn bấm nút đăng nhập. Ô **Lưu vào Mật khẩu** tuỳ chọn.
    Đăng nhập nhiều bước (tài khoản → mật khẩu → mã): **Làm mới ô** đọc lại trang.
  - **Tiếp quản để đăng nhập**: như §2, kèm nút **Xong, tiếp tục**.
  - **Dùng mật khẩu đã lưu cho <domain> (user•••@…)** khi có (§4) — chính lần bấm này là xác nhận.
  - **Huỷ**: agent nhận "Người dùng không đăng nhập".
- Duyệt thẻ (Xong, tiếp tục) → run chạy tiếp; kết quả tool của agent: "Người dùng đã đăng nhập (hoặc: đã gửi form đăng
  nhập). Chụp màn hình để tiếp tục." Model không nhận giá trị, độ dài hay ảnh chụp trong lúc điền.
- Giá trị form đi qua API một lần trong bộ nhớ, không ghi log (request body bị loại khỏi log/trace), không vào DB trừ khi
  người chọn lưu (mã hoá, §4).
- Hồ sơ phiên giữ cookie (Spec 170 §4) nên lần sau thường không phải đăng nhập lại.

### 4. Mật khẩu đã lưu

- Bảng `computer_saved_logins`: `id`, `org_id`, `agent_id`, `principal_id`, `origin` (scheme + host), `username_hint`
  (che: 2 ký tự đầu + `•••` + phần domain email nếu có), `sealed` (envelope purpose `computer.login` chứa
  `{username, password}`), `created_at`, `last_used_at`.
- Chỉ dùng lại khi: cùng `(org, agent, người)`, cùng `origin` với trang hiện tại, và người bấm chọn trong thẻ đăng nhập.
  Không bao giờ tự điền.
- Quản lý: Cài đặt › Máy tính › Mật khẩu đã lưu: danh sách (agent, site, tài khoản đã che, lần dùng cuối), **Xoá**.
  `GET /api/v1/computer/saved-logins`, `DELETE /api/v1/computer/saved-logins/{id}` — chỉ của chính người dùng.

### 5. Giao bước cho người (CAPTCHA, xác minh, thanh toán)

- Agent gọi `browser_handoff` / `computer_handoff(reason, kind)`; platform cũng **bắt buộc** giao bước khi agent định gõ
  vào ô mật khẩu, ô thẻ thanh toán, hoặc thao tác trong khung CAPTCHA (Spec 172 §2): call bị từ chối với hướng dẫn gọi
  `request_sign_in` / `handoff`.
- Thẻ duyệt bước (`kind: computer.handoff`, luôn là người): "<agent> cần bạn: <lý do>", ảnh trang, **Tiếp quản**,
  **Xong, tiếp tục**, **Dừng**. Xong → run chạy tiếp với ghi chú như §2.
- Site chặn trình duyệt cloud: agent báo người trong câu trả lời; thử máy tính cá nhân là việc sau (Spec 170 §12).

### 6. API

| Route | Quyền | Ghi chú |
| --- | --- | --- |
| `GET /api/v1/computer/sessions` | người dùng (phiên của mình); admin `connector.manage` (cả org) | danh sách phiên sống |
| `GET /api/v1/computer/sessions/{id}` | chủ phiên | trạng thái, URL, tiêu đề, controller |
| `POST /api/v1/computer/sessions/{id}/live-ticket` | chủ phiên, phiên còn sống | vé một phút, §2 |
| `WS /api/v1/computer/sessions/{id}/live?ticket=` | vé hợp lệ | §2 |
| `GET /api/v1/computer/sessions/{id}/actions` | chủ phiên; admin `connector.manage` | trace, Spec 172 §7 |
| `GET /api/v1/computer/actions/{id}/screenshot` | chủ phiên; admin `connector.manage` | ảnh của một bước |
| `POST /api/v1/computer/sessions/{id}/control` | chủ phiên | §2 |
| `POST /api/v1/computer/sessions/{id}/sign-in/fields` | chủ phiên, có thẻ đăng nhập đang mở | §3 |
| `POST /api/v1/computer/sessions/{id}/sign-in` | chủ phiên, có thẻ đăng nhập đang mở | §3; body không log |
| `POST /api/v1/computer/sessions/{id}/sign-in/saved` | chủ phiên, có thẻ đăng nhập đang mở | §4 |
| `POST /api/v1/computer/sessions/{id}/end` | chủ phiên; admin `connector.manage` | lưu hồ sơ rồi kết thúc |
| `GET /api/v1/computer/saved-logins`, `DELETE …/{id}` | chính người dùng | §4 |
| `POST /api/v1/computer/agents/{agent_id}/reset` | chính người dùng | đặt lại máy của mình (§7), tuỳ chọn xoá mật khẩu đã lưu |
| `GET`/`PUT /api/v1/computer/policy`, `POST /api/v1/computer/admin/reset` | admin `connector.manage` | Spec 172 §4 |

Thiếu khóa chủ mã hoá (`CAI_KMS_KEY_ID` / `CAI_LOCAL_ENVELOPE_KEY`): vé live view, đăng nhập riêng có lưu và dùng mật khẩu
đã lưu trả 503 `computer_unavailable`; mở phiên cũng vậy (hồ sơ, token và mật khẩu đều cần khóa).

Mỗi route có dòng trong `backend/tests/route_authorization.py`. Mọi hành động ghi audit (`computer.take_over`,
`computer.return_control`, `computer.sign_in`, `computer.saved_login_used`, `computer.saved_login_deleted`,
`computer.session_ended`) — không có giá trị bí mật.

### 7. FE

- Thành phần trong `apps/web/src/components/workspace/computer/`: `ComputerStripLine` (dòng "<agent> đang dùng máy tính ·
  <trang> · Xem" trên dải của hội thoại), `ComputerPanel` (khung cạnh chat; điện thoại toàn trang, chừa chỗ các nút nổi),
  `ComputerLiveView` + `ComputerScreen` (canvas khung hình, thanh trạng thái, Tiếp quản/Trả quyền, bàn phím ảo trên điện
  thoại) với hook `useComputerLive` (vé, websocket, nối lại), `ComputerStepCard` (thẻ máy tính trong phiếu duyệt: hành
  động chờ duyệt có ảnh và khung phần tử, đăng nhập, giao bước), `SignInForm` (đăng nhập riêng, mật khẩu đã lưu có xác
  nhận), `ComputerTrace` + `ComputerScreenshot` (hoạt động trên máy tính, ảnh từng bước), `ComputerFixSteps`. Cài đặt:
  `ComputerSettings` (Cá nhân › Máy tính của agent) và `ComputerPolicySettings` (Tổ chức › Mạng máy tính agent).
- **Các bước sửa (ER-4, như Grok Bot)**, thứ tự cố định, bước sau mạnh tay hơn bước trước: **Thử lại** (nối lại live view,
  chỉ khi đang không kết nối được) → **Mở lại** (đọc lại phiên, vé mới) → **Cập nhật** (tải lại cAI) → **Khôi phục** (kết
  thúc phiên; bước kế của agent mở máy mới, giữ đăng nhập) → **Đặt lại** (xoá hồ sơ của máy, tuỳ chọn cả mật khẩu đã
  lưu, có xác nhận). Luôn có trong "Máy tính không phản hồi?" của panel; khi mất kết nối thì hiện thành một hàng nút đánh
  số trên khung hình. Phiên đã kết thúc thì ẩn.
- Truy cập: nút có nhãn, panel nhận focus khi tiếp quản (bàn phím đi vào phiên; `Esc` hai lần hoặc nút Trả quyền để
  thoát), thông báo `aria-live` khi đổi người điều khiển, khung hình có mô tả thay thế (URL + tiêu đề).
- Chuỗi vi + en trong i18n hiện có.

## Kiểm thử

- API: quyền từng route (chủ phiên, người khác cùng org, admin), websocket từ chối khi không tiếp quản mà gửi input,
  `Origin` lạ bị từ chối, phiên còn `starting` thì báo "đang khởi động" rồi chiếu khi sẵn sàng.
- Tích hợp: đăng nhập riêng gõ đúng ô, transcript/trace không chứa mật khẩu (tìm chuỗi), mật khẩu đã lưu mã hoá (DB
  không có plaintext), dùng lại chỉ sau lựa chọn.
- J8 (Playwright, `tests/e2e/computer.spec.ts`): xem → tiếp quản → đăng nhập trong live view → trả quyền → duyệt submit →
  site fixture nhận đúng một lần; chụp màn hình từng bước. Cùng file: đăng nhập riêng có lưu, phiên giữ qua máy mới, site
  hết hạn phiên thì dùng mật khẩu đã lưu có xác nhận; các bước sửa khi mất kết nối; quản trị chặn site và đặt lại; điện
  thoại (chạm, bàn phím ảo). Site fixture chạy trên `shop.localhost:8779` (`tools/e2e/computer_site.py`).
