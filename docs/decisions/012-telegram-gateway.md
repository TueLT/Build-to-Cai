# ADR 012 — Telegram gateway: kênh chat ngoài vào platform

- Trạng thái: **Legacy** (owner, 16/10/2026): Telegram gateway đã tháo khỏi app, code giữ để tham khảo; xem
  [Spec 027](../specs/027-telegram-gateway.md). Trạng thái cũ: **Proposed** — decision kiến trúc chốt trong buổi grilling với người yêu cầu 29/09/2026; chờ Project Lead review khi mở PR
- Ngày soạn: 29/09/2026
- Decision owner: Project Lead (theo `docs/teams.md` — RBAC/governance; integrations do DEVOPS sở hữu, BE hỗ trợ)
- Người/ngày phê duyệt: chưa có
- Spec liên quan: [Spec 027](../specs/027-telegram-gateway.md); [ADR 009](009-platform-first-scope-reset.md); [ADR 011](011-tool-platform-and-connector-framework.md); [ADR 008](008-google-workspace-demo-source.md) §7 (F23 pause); `docs/module-contracts.md` (Teams gateway contract, legacy)

## Bối cảnh

Cần một kênh chat ngoài (Telegram) để truy cập platform: Bot cho DM và group chat, RBAC chặt — mỗi telegram user id phải liên kết với tài khoản platform. Hiện trạng liên quan:

- ADR 009 reset scope: platform-first, Template chỉ chứa dữ liệu; thêm **connector type** là ngoại lệ duy nhất được sửa core. AGENTS.md ghi integrations "chưa chốt thiết kế"; F23 (Teams gateway) là Legacy, ADR 008 §7 hoàn undecided Slack/Zalo. ADR này và Spec 027 là quyết định riêng cho Telegram theo quy trình đó.
- Chưa có bất kỳ kênh inbound nào: ingress duy nhất là REST API (`POST /conversations`, `POST .../messages`, `POST /runs/{id}/replies`, `POST /approvals/{id}/decisions`). Contract gateway cũ (Teams) đã định hướng: gateway **không bypass Task Services/Governance**.
- Identity: `principals` có `external_ref` (unique theo org) thiết kế cho SSO (T05); chưa có bảng binding kênh ngoài, chưa có API self-service cho định danh ngoài. Auth hiện tại chỉ có dev identity `X-Dev-User` (local/test/demo).
- Conversation membership hiện chỉ có người tạo; "group conversation" là bước 7 Scope §5 (hoãn).
- Process model đã có precedent: API, worker, 3 MCP server là các process riêng (`docker-compose.container-local.yml`, `tools/dev/start-all.mjs`).

## Phương án đã xem xét

| Câu hỏi | Phương án | Chọn |
| --- | --- | --- |
| Gateway chạy ở đâu | (a) process riêng gọi REST API; (b) webhook route trong FastAPI; (c) module in-process gọi thẳng task_services | (a) — đúng contract "gateway là client của Task Services", deploy độc lập, không thêm route public ra ngoài; ADR 004 D11 có tinh thần "không thêm webhook vào API" |
| Gateway xác thực với API thế nào | (a) mượn dev identity của user được liên kết, demo-only; (b) dựng service-principal auth thật trong core | (a) — nhất quán với FE hiện tại, không tự chế auth mới; (b) đụng core auth đang chờ T05, hoãn |
| Lưu binding ở đâu | (a) bảng `channel_identities` mới + code flow self-service; (b) reuse `principals.external_ref`; (c) khai trong people.yaml | (a) — `external_ref` để dành cho SSO và single-valued; (c) không self-service |
| Group chat | (a) thread riêng theo (chat, user), mention-only; (b) thread chung cả group (cần participants); (c) DM-only | (a) — RBAC sạch (requester = người gửi), không đụng bước 7 đang hoãn |
| Outbound | (a) polling runs/messages; (b) SSE per user; (c) SSE + `message.delta` progressive edit | (c) — platform đã có SSE + delta (Spec 021), giữ quy tắc fallback polling khi stream lỗi |

## Quyết định

- **D1 — Gateway là process riêng, client của Task Services.** `backend/gateways/telegram/` long-polling Telegram Bot API (không thêm SDK), gọi REST API v1 hiện có với `X-Dev-User` của user được liên kết. Mọi authorize, approval, audit xảy ra ở platform; gateway không ghi DB platform. Precedent: worker, MCP servers.
- **D2 — RBAC qua liên kết tài khoản, không qua bot.** Binding `channel_identities` (`channel`, `external_id` ↔ `principal_id`, unique toàn cục — một telegram user chỉ liên kết một account/org). Unlinked user không tạo được gì. Tin nhắn luôn đi vào platform với requester = principal được liên kết; quyền run = requester ∩ agent ∩ task như web.
- **D3 — Linking self-service bằng code một-lần.** User tạo code trên web (TTL 10 phút, lưu hash, single-use) → `/start <code>` trong DM → gateway xác nhận qua route mới; route authorize `identity.link` dưới **context của chủ code** (code possession = bằng chứng kiểm soát cả hai phía tài khoản Telegram và tài khoản platform).
- **D4 — Action mới `identity.read` / `identity.link`** trên `ResourceType.IDENTITY` (`resource_id = principal_id`), thêm vào owner rule S2: mọi principal tự quản liên kết của mình, không cần role. Route resolve binding cho gateway yêu cầu `admin.view` trên org (caller là principal gateway riêng `user-telegram-gateway` khai trong people.yaml).
- **D5 — Dev identity, demo-only.** Gateway chỉ chạy `local`/`test`/`demo` (từ chối khởi động trên `production` hoặc khi dev identity tắt); production chờ SSO T05 rồi mới có service identity thật.
- **D6 — Group = thread riêng theo (chat, user), mention-only.** Không có ngữ cảnh chung giữa các member trong group; attribution bằng reply vào tin nhắn trigger. Thread chung cả group đợi bước 7 (participants).
- **D7 — Waits relay, approval notify-only.** `waiting_human` reason `input|access` relay hai chiều qua `POST /runs/{id}/replies` (initiator = user liên kết); approval chỉ thông báo + hướng dẫn lên web — quyết định proposal vẫn ở web để giữ revision/digest binding rõ ràng. Chỉ con người phê duyệt; bấm nút qua Telegram (nếu làm sau này) vẫn là con người nhưng cần spec riêng.
- **D8 — Outbound SSE per linked user + delta progressive edit**, `Last-Event-ID`, fallback polling khi stream lỗi (đúng quy tắc SSE hiện hành của FE). Idempotency: `Idempotency-Key` suy từ `update_id` → at-least-once không nhân bản.
- **D9 — Một bot phục vụ một org** (hệ quả của binding unique toàn cục + `org_of_user` single-org). Chạy nhiều org cần nhiều bot process với token riêng.

## Bổ sung 29/09 — gỡ liên kết chéo org (sau smoke Telegram thật)

Smoke với bot Green SM (org khác bot ban đầu) lộ vòng lặp chết: binding unique **toàn cục** (D2/D9) nhưng resolve của gateway chỉ trong org của mình (D4) — telegram account còn giữ liên kết với org cũ thì `/start` trên bot mới báo 409 "đã liên kết account khác" còn `/unlink` báo "chưa liên kết", và không có cách nào gỡ qua bot. Bổ sung hai điểm, không đổi D9:

- **D10 — `/unlink` đi qua route theo external id, authorize dưới context của principal đang giữ binding.** Route `DELETE /api/v1/telegram/identities/{external_id}` tra binding toàn cục và authorize `identity.link` như chủ binding — cùng nền tảng possession với D3: sở hữu tài khoản Telegram là bằng chứng kiểm soát tài khoản platform đang giữ binding, bất kể org; audit ghi đúng chủ binding. D9 vẫn nguyên tắc **phục vụ**: bot chỉ chạy conversation cho org của mình; route này chỉ là lối thoát của chủ tài khoản, không mở quyền đọc/serve chéo org. Chủ binding bị disable thì không dựng được context → 404 (giới hạn đã ghi trong Spec 027).
- **Confirm không đốt code khi xung đột.** Tiêu thụ code và ghi binding nằm trong cùng một transaction; 409 (`external_id` đã có chủ) làm rollback nên code dùng lại được sau khi gỡ liên kết cũ.

## Hệ quả và rủi ro

- Core thay đổi tối thiểu và nằm ở seam đã duyệt: action/resource mới + owner rule (không phải use-case logic); bảng mới qua migration; route mới có entry route-coverage. Không đụng conversation/run/effect.
- Gateway tin vào dev identity: ai giữ được `CAI_TELEGRAM_BOT_TOKEN` (secret deployment) là có thể xác nhận code; threat model demo, ghi rõ trong Spec 027. Khi SSO (T05) lên, gateway chuyển sang service identity — binding `channel_identities` giữ nguyên.
- Bảo mật Telegram: nội dung tin nhắn đi qua hạ tầng Telegram; log gateway chỉ metadata. Secrets không vào repo (people.yaml chỉ chứa principal tổng hợp).
- F23/Teams sau này tái dùng mô hình này (gateway client + `channel_identities` + code flow) thay cho scaffold cũ.

## Quan hệ

- Không mâu thuẫn ADR 011 D14 (MCP gateway cấm) — đây là kênh chat inbound, không phải proxy tool.
- Bổ sung cho ADR 008 §7: Telegram trở thành kênh chat đã chọn (Slack/Zalo tiếp tục undecided).
- Không mở bước 7 (group conversation): D6 cố tình tránh.
