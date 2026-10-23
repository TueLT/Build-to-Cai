# SPEC 168 — Thông báo ngoài app: web push và email, công tắc theo agent

- Trạng thái: **Approved** 22/10/2026, quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026 cho vòng 1 của kế
  hoạch production (`/mnt/project-files/plans/streams/README.md`, quy tắc 1: Q&A của rule 6 được miễn; mọi quyết định ghi ở
  mục [Quyết định](#quyết-định)).
- Issue/PR: PR của thread "Platform features backlog" (bước 7 của kế hoạch).
- Owner và nhóm phối hợp: BE + FE; bước 8 giữ Cài đặt › Thông báo (Spec 140 §5) và chuông; bước 2 giữ cổng email
  (Spec 102).
- Người/ngày phê duyệt: owner (Project Lead), chấp thuận chung 21/10/2026
- Bảng north-star (`/mnt/project-files/research/north-star/north-star-map.md`): AC-5 (báo khi agent xong việc hoặc cần
  bạn; công tắc theo agent), AC-6 (không báo thứ bạn đang nhìn; điện thoại chỉ khi chưa trả lời).
- Nền: [Spec 096](096-todo-list-and-notification-lifecycle.md) (thông báo tự đóng),
  [Spec 102](102-email-port-and-outbox.md) (outbox email), [Spec 140](140-commercial-grade-ux.md) §5 (preference kênh ×
  nhóm, thông báo trình duyệt khi tab đang mở), [Spec 110](110-row-level-security-and-tenant-isolation.md) (RLS).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `13f9803`.

## Hiện trạng (trước spec này)

- Thông báo là dòng `notifications` (người nhận, `kind`, `target_ref`, `summary`, `read_at`); chuông và "Cần bạn xử lý"
  đọc chúng. Thông báo có việc đi kèm tự đóng khi việc đóng (Spec 096).
- Preference kênh × nhóm (`backend/persistence/notification_preferences.py`, Spec 140 §5): `in_app` luôn bật, `email` và
  `browser` bật/tắt theo kênh và theo sáu nhóm; `decide`/`allows` là chỗ hỏi.
- Kênh `browser` chỉ là thông báo hệ thống khi **tab cAI đang mở** (`apps/web/src/lib/browserNotifications.ts`,
  `BrowserNotifier`); đóng tab hoặc điện thoại khóa màn hình thì không có gì. Kênh `email`: cổng email (Spec 102) có
  template `notification` nhưng chưa ai gửi.
- Không có thông báo "agent đã trả lời bạn" hay "agent đang hỏi bạn" trong hội thoại riêng (chỉ có `room.question` cho câu
  hỏi đích danh trong phòng, `access.requested`, `request.failed`).
- Server không biết người dùng có đang dùng cAI không, nên không thể bớt báo khi họ đang xem.

## Cách ngành làm

| Hệ thống | Kênh | Định tuyến / trễ | Theo nguồn |
|---|---|---|---|
| Slack ([Guide to Slack notifications](https://slack.com/help/articles/360025446073)) | desktop, mobile, email | báo tới thiết bị bạn không dùng; mobile "as soon as you're inactive on desktop" hoặc "after an additional delay"; email là dự phòng khi không hoạt động | theo kênh |
| Linear ([Notifications](https://linear.app/docs/notifications)) | inbox, desktop, mobile, email | mobile/desktop tức thì; email "only if you haven't already read the Linear inbox notification" | theo loại |
| Grok Bot (bảng north-star, b3) | trong app, desktop, điện thoại | điện thoại sau khoảng 3 phút nếu chưa trả lời; không báo cuộc trò chuyện đang mở | công tắc Notifications theo từng Bot |
| Apple web push ([Sending web push notifications](https://developer.apple.com/documentation/usernotifications/sending-web-push-notifications-in-web-apps-and-browsers)) | Push API chuẩn (VAPID, RFC 8030) | iOS 16.4+ chỉ cho web app đã thêm vào Màn hình chính; xin quyền từ thao tác người dùng; không cho push ẩn; `TTL`, `Urgency`; 410 = hết hạn | — |
| Dịch vụ push của trình duyệt ([pushpad](https://pushpad.xyz/blog/what-are-the-browser-push-services/)) | Chrome `fcm.googleapis.com`, Firefox `updates.push.services.mozilla.com`, Safari `*.push.apple.com`, Edge `*.notify.windows.com` | — | — |

Chuẩn dùng: [RFC 8030](https://www.rfc-editor.org/rfc/rfc8030) (giao thức push: `TTL`, `Urgency`, 404/410),
[RFC 8291](https://www.rfc-editor.org/rfc/rfc8291) (mã hóa payload `aes128gcm`), [RFC 8292](https://www.rfc-editor.org/rfc/rfc8292)
(VAPID: JWT ES256 + khóa công khai).

Bài học: (1) trong app luôn có, kênh ngoài app là dự phòng khi người dùng **không** ở app; (2) email chỉ khi thông báo
**chưa đọc** sau một khoảng trễ; (3) điện thoại trễ vài phút khi người dùng đang hoạt động ở máy khác; (4) không báo thứ
đang xem; (5) công tắc theo nguồn (Bot/agent); (6) web push là kênh chuẩn duy nhất tới điện thoại cho web app (iOS cần thêm
vào Màn hình chính).

## Mục tiêu

1. **Báo khi agent xong hoặc cần bạn** (AC-5): `request.finished` (agent trả lời xong lượt bạn giao) và `request.question`
   (agent hỏi chính bạn trong hội thoại của bạn).
2. **Web push**: thiết bị bật kênh "Trình duyệt" nhận thông báo cả khi đã đóng cAI (máy tính, Android, iPhone/iPad khi thêm
   cAI vào Màn hình chính).
3. **Email** cho thông báo vẫn chưa đọc sau 15 phút, theo preference sẵn có.
4. **Định tuyến** (AC-6): thứ bạn đang xem tự đóng nên không đi ra ngoài; đang dùng cAI ở thiết bị khác thì push đợi
   3 phút và chỉ gửi nếu vẫn chưa đọc.
5. **Công tắc theo agent**: tắt thông báo ngoài app (push và email) từ một agent; chuông trong app vẫn có.

Ngoài phạm vi: gom nhiều thông báo vào một email (digest), SMS/Zalo, badge số trên icon app, app di động gốc, đổi bố cục
Cài đặt (bước 8; spec này chỉ thêm phần thiết bị và agent đã tắt vào mục Thông báo sẵn có).

## Thiết kế

```mermaid
flowchart LR
  subgraph Web["Web (tab cAI)"]
    pres["usePresence: heartbeat 60 giây khi tab hiện và có focus"]
    bridge["OutOfAppNotifications: đăng ký service worker và thiết bị"]
    sw["Service worker /sw.js"]
    link["/notifications/:id"]
  end
  pres -->|"PUT /presence"| pp[("principal_presence")]
  bridge -->|"POST /push/subscriptions"| ps[("push_subscriptions")]
  run["Run gốc: trả lời xong / hỏi requester"] -->|"cùng transaction với tin"| ntf[("notifications + source_agent_id")]
  disp["NotificationDispatcher (worker leader, 15 giây)"] --> ntf
  disp --> pp
  disp --> pref["preference kênh × nhóm, agent đã tắt"]
  disp --> del[("notification_deliveries")]
  disp -->|"VAPID + aes128gcm, host cho phép"| push["Dịch vụ push của trình duyệt"]
  push --> sw
  sw -->|"bấm"| link
  disp -->|"enqueue_for_principal"| out[("email_outbox")]
  out -.->|"link trong email"| link
```

### §1 Loại thông báo mới

- `request.finished`: run **gốc** (`parent_run_id IS NULL`) công bố tin kết quả (`final`) → một thông báo cho requester
  (`initiator_id`), id `ntf:finished:<run_id>`, `target_ref` = hội thoại, `summary` = "`<tên agent>`: `<đoạn đầu câu trả lời>`"
  (bỏ cú pháp markdown, tối đa 160 ký tự). Lần chạy routine xong **không** báo (Spec 063 §3: routine chạy thành công chỉ báo
  khi agent gọi `notify`; routine lỗi vẫn là `routine.failed`).
- `request.question`: run gốc chờ input (`wait_reason = input`) **không** hỏi người khác (`wait_addressee IS NULL`) → thông
  báo cho requester, id `ntf:question:<run_id>:<wait_id>:<revision>`, `summary` = "`<tên agent>` hỏi bạn: `<câu hỏi>`". Câu
  hỏi đích danh người khác vẫn là `room.question` của người được hỏi.
- Cả hai ghi cùng transaction với tin của agent (`PgRunStore._publish_message` → `_attention_notice`), kèm sự kiện
  `notification.created` như các thông báo khác; replay không ghi trùng.
- **Tự đóng (Spec 096)**: `request.finished` đóng khi requester đã xem hội thoại sau lúc có thông báo
  (`conversation_reads.read_at ≥ created_at`; web gửi "đã đọc" khi hội thoại đang mở trên tab đang hiện). `request.question`
  đóng khi không còn run nào của requester trong hội thoại chờ input không đích danh (đã trả lời, đã hủy). Thông báo đã
  đóng không đi ra ngoài app: đây là cách "không báo thứ bạn đang xem" (AC-6).
- Nhóm preference: `request.finished` thuộc "Kết quả" (email tắt sẵn, trình duyệt bật sẵn), `request.question` thuộc "Câu
  hỏi và việc giao cho bạn" (email và trình duyệt bật sẵn). Web: nhãn ở chuông, mở hội thoại; `request.question` là việc
  "trả lời" trong "Cần bạn xử lý" (bỏ trùng với dòng hội thoại đang chờ).

### §2 Hiện diện

- Bảng `principal_presence (org_id, principal_id, device_id, seen_at)`: một dòng mỗi tab/trình duyệt; `device_id` là id
  ngẫu nhiên web tự sinh và giữ ở `localStorage` (không phải dấu vết thiết bị).
- `PUT /api/v1/presence {device_id, active}` (204): `active` ghi đè `seen_at`; `false` xóa dòng. Web
  (`apps/web/src/lib/presence.ts`) gửi `active` ngay khi mở và mỗi 60 giây khi tab hiện và có focus; rời tab quá 15 giây
  hoặc đóng trang (`pagehide`, `keepalive`) thì gửi `false`.
- "Đang dùng cAI" = có dòng `seen_at` trong 90 giây (`PRESENCE_FRESH_SECONDS`). Dòng cũ hơn một ngày bị dọn.

### §3 Điều phối (`backend/notify/dispatcher.py`)

- `NotificationDispatcher.run_once` chạy ở thread riêng của worker (`cai-notifications`), chỉ khi worker giữ leader, mỗi
  15 giây. Mỗi kênh (push nếu bật, email) chọn thông báo **chưa đọc**, tạo trong 6 giờ (cũ hơn thì chỉ còn ở chuông), không
  phải `template_change.*`, chưa có dòng `notification_deliveries` của kênh đó, và **tới hạn**:
  - push: người nhận không đang dùng cAI (§2), hoặc thông báo đã tạo `CAI_NOTIFY_PUSH_DELAY_SECONDS` (mặc định 180, tối
    đa 3600);
  - email: thông báo đã tạo `CAI_NOTIFY_EMAIL_DELAY_SECONDS` (mặc định 900, tối đa 6 giờ).
- Theo từng người nhận (tối đa 50 người mỗi vòng, cũ nhất trước): chạy `close_resolved_notifications` trước (việc đã xong thì
  không báo), đọc lại, rồi xét theo thứ tự: người bị khóa/rời org → `skipped/inactive`; preference kênh × nhóm tắt →
  `skipped/preference`; agent nguồn bị tắt (§6) → `skipped/agent_muted`; push không có thiết bị → `skipped/no_device`; email
  không có địa chỉ → `skipped/no_email`.
- Email: `mailer.enqueue_for_principal(template="notification", context={title, summary, open_url, settings_url},
  dedupe_key="notification:<id>")` cùng transaction với dòng `sent`: mỗi thông báo tối đa một email. `open_url` =
  `<CAI_APP_BASE_URL>/notifications/<id>`, `settings_url` = `/settings/notifications`. Tiêu đề theo kind và ngôn ngữ của
  người nhận (`backend/notify/texts.py`, cùng chữ với nhãn ở chuông).
- Push: gửi ngoài transaction tới mọi thiết bị của người nhận rồi mới ghi kết quả (`sent` nếu tới ít nhất một thiết bị,
  không thì `failed` + mã lỗi). Worker chết giữa hai bước thì vòng sau gửi lại; cùng `tag` nên thiết bị thay thông báo cũ.
- `notification_deliveries (org_id, notification_id, channel)`: `status` ∈ sent/skipped/failed, `reason`. Giữ 30 ngày
  (`purge_once` cùng lượt dọn của email).

### §4 Web push (`backend/notify/push.py`)

- Khóa VAPID của deployment: `CAI_VAPID_PUBLIC_KEY`, `CAI_VAPID_PRIVATE_KEY` (secret), `CAI_VAPID_SUBJECT`
  (`mailto:` hoặc `https://`). Không đặt cả hai = tắt web push (`GET /push/config` → `enabled: false`; web ẩn phần thiết
  bị; kênh trình duyệt vẫn hiện thông báo khi tab mở). Đặt một nửa, khóa sai dạng, khóa công khai không khớp khóa bí mật →
  từ chối khởi động (ADR 007). Tạo cặp khóa: `uv run --directory backend python -m notify vapid-keys`.
- Gửi: `POST <endpoint>` với `Authorization: vapid t=<JWT ES256 aud=origin của endpoint, exp 12 giờ, sub>, k=<khóa công
  khai>`, `Content-Encoding: aes128gcm`, `TTL: 86400`, `Urgency: high` cho nhóm phê duyệt/câu hỏi, `normal` cho nhóm khác.
  Body mã hóa bằng `http-ece` (MIT; kiểm đúng vector của RFC 8291 phụ lục A); payload JSON `{title, body, url, tag}` ≤ 3000
  byte (thân cắt 180 ký tự). Không theo redirect, timeout 10 giây. 404/410 → thiết bị đã hủy, xóa dòng; lỗi khác ghi
  `last_error`.
- Chống SSRF: endpoint phải là `https` (http loopback chỉ ở `CAI_ENV` local/test), không userinfo, host thuộc
  `CAI_PUSH_ALLOWED_HOSTS` (mặc định bốn dịch vụ push lớn ở bảng trên, `*.` = host con). Kiểm khi đăng ký; server chỉ POST
  tới endpoint đã qua kiểm.
- Thiết bị: `push_subscriptions (subscription_id, org_id, principal_id, endpoint, p256dh, auth, label, created_at,
  last_sent_at, last_error)`, duy nhất theo `(org_id, endpoint)`: đăng ký lại cùng endpoint cập nhật dòng cũ (đổi người
  trên cùng trình duyệt thì endpoint thuộc người đăng ký sau cùng). Tối đa 10 thiết bị mỗi người; thêm thiết bị thứ 11 bỏ
  thiết bị cũ nhất. API không bao giờ trả endpoint hay khóa; bản xuất dữ liệu của org (Spec 113) bỏ ba cột đó.
- Route (đều là owner rule S2 trên resource = chính viewer, mọi decision có audit):
  `GET /push/config`, `GET /push/subscriptions`, `POST /push/subscriptions` (201; 409 `push_disabled`; 422
  `push_endpoint_invalid`; audit `push.subscribed`), `DELETE /push/subscriptions/{id}` (204; 404 khi không phải của mình;
  audit `push.unsubscribed`).
- Web: `apps/web/public/sw.js` chỉ nghe `push` (hiện thông báo, `tag` = id thông báo, cùng tag với `BrowserNotifier` nên
  hệ điều hành thay chứ không hiện hai cái) và `notificationclick` (tab cAI đang mở → đưa lên trước và điều hướng trong
  trang; không có → mở `url`). Không cache, không chặn request. `apps/web/src/lib/webPush.ts` đăng ký với dịch vụ push bằng
  khóa của server (khóa server đổi thì hủy đăng ký cũ, đăng ký lại), gửi endpoint + khóa thiết bị, nhớ `subscription_id`
  để biết "thiết bị này". `OutOfAppNotifications` (gắn trong App) giữ thiết bị này trong danh sách khi kênh trình duyệt
  bật và trình duyệt đã cho phép (đăng ký lại mỗi lần tải trang), trừ khi người dùng đã gỡ thiết bị này. Đăng xuất gỡ thiết
  bị này khỏi tài khoản vừa đăng xuất (máy dùng chung).
- iPhone/iPad: Safari chỉ có Push API khi cAI đã thêm vào Màn hình chính (manifest `display: standalone` sẵn có); Cài đặt
  nói cách thêm.

### §5 Mở thông báo từ push và email

- `/notifications/:id` (web): `POST /notifications/{id}/read` (idempotent, trả thông báo) rồi mở đúng chỗ như bấm trong
  chuông; URL được thay bằng trang chủ nên Back không quay lại link. Thông báo của người khác hoặc của space khác → "Không
  tìm thấy trang". Chưa đăng nhập → đăng nhập rồi quay lại link.

### §6 Agent tắt thông báo ngoài app

- Bảng `agent_notification_mutes (org_id, principal_id, agent_id, created_at)`; không FK tới agent (agent sống trong
  Template version, như `agent_sidebar_hidden`). `GET/PUT /api/v1/muted-agents` (lưu đè cả danh sách, tối đa 200, không
  trùng; owner rule S2).
- `notifications.source_agent_id`: agent gây ra thông báo, ghi ở mọi chỗ tạo thông báo từ agent (`request.finished`,
  `request.question`, `approval.requested`, `access.requested`, `agent.message`, `routine.failed`, `request.failed`). Thông
  báo không có agent nguồn (ticket, hạn mức, xuất dữ liệu) không tắt được theo agent.
- Web: công tắc "Thông báo ngoài app" trong hồ sơ agent (tab Hồ sơ); Cài đặt › Thông báo liệt kê agent đã tắt, bật lại được.
  Chuông trong app luôn báo (nguyên tắc sản phẩm 2: chỗ con người quyết định phải nổi rõ).

### Dữ liệu

Migration `0095_push_and_presence`: bốn bảng mới, đều `enable_org_rls`; cột `notifications.source_agent_id`; index một phần
`ix_notifications_unread_created_at (created_at) WHERE read_at IS NULL` cho câu chọn của bộ điều phối.

### Bảo mật và riêng tư

- Endpoint và khóa thiết bị là capability của trình duyệt: không trả qua API, không log, không vào bản xuất; digest audit
  chỉ chứa digest của endpoint.
- Push mang tiêu đề loại và đoạn đầu (≤ 180 ký tự) của thông báo, mã hóa đầu-cuối tới trình duyệt (dịch vụ push không đọc
  được). Ai không muốn nội dung trên màn hình khóa thì tắt kênh hoặc tắt nhóm.
- Bộ điều phối là `system_entry` (quét mọi org) với lý do ghi ở `backend/tests/rls_system_scopes.py`; ghi theo từng người
  nhận và chỉ đụng dòng của org/người đó.

## Quyết định

Quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026:

1. **Web push chuẩn, không dùng dịch vụ trung gian** (OneSignal, Firebase SDK): Push API + VAPID chạy trên mọi trình duyệt
   lớn, không thêm tài khoản bên thứ ba, không gửi dữ liệu người dùng cho bên khác. Mã hóa dùng `http-ece` (MIT, thư viện
   tham chiếu của RFC 8188/8291); JWT VAPID ký bằng `cryptography` sẵn có thay vì thêm `py-vapid`/`pywebpush`.
2. **Hiện diện theo thiết bị bằng heartbeat**, không suy từ luồng SSE: SSE mở cả khi tab ẩn, còn "đang xem" cần biết tab
   hiện và có focus.
3. **Không báo thứ đang xem = tự đóng khi đã xem** (Spec 096) thay vì so URL đang mở ở server: một quy tắc cho chuông và kênh
   ngoài app, không cần web báo trang đang mở.
4. **Trễ mặc định 3 phút (push khi đang dùng cAI ở nơi khác) và 15 phút (email)**, theo Grok Bot và Slack; cấu hình được
   theo deployment, chưa theo người.
5. **Không báo lần chạy routine xong** (giữ Spec 063 §3): routine chạy định kỳ sẽ thành tiếng ồn; agent gọi `notify` khi
   có điều đáng báo.
6. **Công tắc theo agent chỉ tắt kênh ngoài app**, không tắt chuông.
7. **Đăng xuất gỡ thiết bị này** khỏi tài khoản vừa đăng xuất: máy dùng chung không nhận thông báo của người trước.
8. Sản phẩm khả dụng trước (owner 22/10): không digest email, không trễ theo người, không gửi song song nhiều worker (một
   leader, 50 người mỗi vòng 15 giây là đủ cho khách hàng nhỏ); thiết kế không chặn thêm các phần đó sau.

## Tiêu chí chấp nhận

1. Run gốc trả lời xong → `request.finished` cho requester một lần; hỏi requester → `request.question`; run con, câu hỏi
   đích danh người khác, lần chạy routine xong → không có.
2. Requester mở hội thoại sau khi agent trả lời → thông báo tự đóng, không có push hay email.
3. Không đang dùng cAI → push ở vòng điều phối kế tiếp; đang dùng ở thiết bị khác → đợi `CAI_NOTIFY_PUSH_DELAY_SECONDS`; đã
   đọc trước đó → không gửi.
4. Email một lần cho thông báo vẫn chưa đọc sau `CAI_NOTIFY_EMAIL_DELAY_SECONDS`, link mở đúng chỗ.
5. Preference tắt, agent đã tắt, người bị khóa, không thiết bị, không email → có dòng `skipped` với lý do, không gửi.
6. Thiết bị trả 404/410 → bị xóa; lỗi khác → `last_error` hiện ở Cài đặt.
7. Endpoint ngoài danh sách host hoặc không https → 422, không lưu; server không bao giờ POST tới đó.
8. Bấm push hoặc link email → đánh dấu đọc và mở đúng chỗ; link của người khác → "Không tìm thấy trang".

## Test

- Unit: `backend/tests/unit/test_notify_push.py` (vector RFC 8291, giải mã lại, JWT VAPID kiểm bằng khóa công khai, endpoint,
  khóa thiết bị, payload, kết quả gửi, không theo redirect, cấu hình).
- DB: `backend/tests/integration/test_notification_channels.py` (thông báo mới và tự đóng, thiết bị, agent đã tắt, hiện
  diện, bộ điều phối với dịch vụ push giả và outbox email); route coverage (`backend/tests/route_authorization.py`).
- Web: `apps/web/src/lib/webPush.test.ts`, `apps/web/src/lib/presence.test.ts`,
  `apps/web/src/components/settings/notifications.test.tsx`, `NotificationLink.test.tsx`, `AgentHierarchy.test.tsx`
  (công tắc trong hồ sơ).
- E2E: `tests/e2e/notifications-push.spec.ts` (`@goal:H2 @ns:AC-5 @ns:AC-6`, model scripted
  `tests/e2e/model-scripts/notifications-push.json`): dịch vụ push giả trên loopback nhận và giải mã push; không push cho
  hội thoại đang xem; rời cAI thì câu hỏi tới thiết bị; link mở đúng câu hỏi; tắt agent trong hồ sơ thì không push nữa;
  Cài đặt có thiết bị và agent đã tắt. Chromium headless không đăng ký được với dịch vụ push thật, nên thiết bị đăng ký qua
  API bằng khóa test.

## Việc của owner

- Tạo khóa VAPID cho production (`uv run --directory backend python -m notify vapid-keys`), thêm `CAI_VAPID_PUBLIC_KEY`,
  `CAI_VAPID_PRIVATE_KEY` và `CAI_VAPID_SUBJECT` vào secret JSON `<tên>/app` trên AWS (Spec 101 §2), hoặc vào `.env` của
  VPS hiện tại. `CAI_APP_BASE_URL` (origin cho link trong email) Terraform đã đặt; VPS lấy origin của
  `CAI_GOOGLE_SIGNIN_REDIRECT_URI` nếu không đặt.
- Thử trên điện thoại thật: Android Chrome (bật kênh Trình duyệt) và iPhone (thêm cAI vào Màn hình chính rồi bật).

## Hạn chế

- Email mỗi thông báo một thư (chưa gom); trễ là của deployment, chưa chỉnh theo người.
- Người dùng nhiều space: link mở trong space đang chọn; thông báo của space khác báo "Không tìm thấy trang" tới khi đổi
  space.
- iPhone/iPad cần thêm cAI vào Màn hình chính (giới hạn của Safari).
