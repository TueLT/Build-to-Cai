# SPEC 102 — Cổng email: template vi/en, outbox có thử lại, SES

- Trạng thái: **Approved** — phê duyệt thường trực của owner ngày 21/10/2026 cho vòng 1 kế hoạch production
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: BE, DEVOPS; bên dùng: bước 3 (lời mời, AD-2), bước 7 (thông báo email, Spec 168)
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026
- Spec cha: [Spec 100](100-aws-production-infrastructure.md) §3.7 (SES, DNS, configuration set); preference thông báo và
  ngôn ngữ người nhận: [Spec 140](140-commercial-grade-ux.md) §5.

## Mục tiêu

Mọi bước gửi email cho người dùng qua một cổng chung:

1. Email ghi cùng transaction với thay đổi nghiệp vụ: không mất email khi worker/SES lỗi, không gửi email cho thay đổi đã
   rollback.
2. Gửi lại tự động khi lỗi tạm; email hỏng hẳn thì báo owner (cảnh báo `email-dead-letters`) và gửi lại được bằng một lệnh.
3. Mỗi email có bản vi và en; gửi theo ngôn ngữ của người nhận.
4. Local không cần AWS: email in ra console (mặc định) hoặc ghi file `.eml`.

## Ngoài phạm vi

Nội dung lời mời và luồng nhận lời mời (bước 3), thông báo email theo nhóm và nút hủy đăng ký một chạm (bước 7, Spec 168),
email marketing, file đính kèm, theo dõi mở/nhấp.

## Phạm vi file/module

`backend/mailer/` (templates, backends, outbox, CLI), migration `0078_email_outbox`, bảng `email_outbox` trong
`persistence/schema.py`, bước `email dispatch`/`email purge` và metric trong `harness/coordination/runner.py`, Terraform
`modules/platform/services.tf` (backend `disabled` khi môi trường chưa có domain gửi, quyền SES cho task admin).

## 1. Luồng

```mermaid
flowchart LR
  subgraph TX["Transaction của thay đổi nghiệp vụ"]
    BIZ["API/worker: lời mời, thông báo"] --> ENQ["enqueue_email /<br/>enqueue_for_principal"]
    ENQ --> T["render template vi/en"]
    T --> ROW[("email_outbox<br/>pending")]
  end
  ROW -->|"claim SKIP LOCKED + lease"| D["EmailDispatcher<br/>(mọi worker)"]
  D -->|"send"| B{"CAI_EMAIL_BACKEND"}
  B --> C["console / file (local)"]
  B --> SES["SES v2 + configuration set"]
  SES -->|"bounce, complaint"| SNS["SNS, suppression list"]
  D -->|"sent / thử lại / dead / skipped"| ROW
  ROW -->|"EmailOutboxPending, EmailOutboxDead"| CW["CloudWatch, cảnh báo"]
```

## 2. Template

- File `backend/mailer/templates/<tên>.toml`, mỗi ngôn ngữ (`vi`, `en`) có `subject`, `text`, `html`; `_layout.toml` bọc
  phần html (style inline) và thêm chân email. Biến viết `$tên` (`string.Template`: không có truy cập thuộc tính, biểu
  thức hay vòng lặp nên template không chạy được mã). Giá trị đi vào html được escape; biến tên `*_url` phải là URL
  http(s); tiêu đề gộp về một dòng (không chèn header được).
- Render lúc enqueue: thiếu biến là lỗi của caller, thấy ngay trong test của bước gọi; email đã xếp hàng không đổi khi
  template đổi về sau.
- Template có sẵn: `invite` (bước 3), `notification` (bước 7), `test_message` (kiểm cấu hình). Thêm loại email = thêm
  file; test bắt mỗi template có đủ vi/en với cùng bộ biến.
- Ngôn ngữ: `user_preferences.locale` của người nhận, null → `vi` (Spec 140 §5).

## 3. Backend (`CAI_EMAIL_BACKEND`)

| Giá trị | Dùng ở | Hành vi |
| --- | --- | --- |
| `console` (mặc định) | local | In cả email ra stderr (lấy link khi phát triển) |
| `file` | E2E, local | Ghi `.eml` (RFC 5322, multipart text + html) vào `CAI_EMAIL_FILE_DIR` (mặc định `<CAI_DATA_DIR>/mail`) |
| `ses` | AWS có domain gửi | `SendEmail` của SES v2 từ `CAI_EMAIL_FROM`, configuration set `CAI_EMAIL_SES_CONFIGURATION_SET`, tag `template` |
| `disabled` | AWS chưa có domain gửi | Không gửi; email chuyển `skipped` |

- SES: domain có Easy DKIM, MAIL FROM riêng (SPF/DMARC khớp), configuration set bắt buộc TLS, bật suppression theo bounce
  và complaint, đẩy bounce/complaint/reject vào SNS, metric gửi vào CloudWatch (Terraform `modules/email`, Spec 100 §3.7).
  Địa chỉ trong suppression list: SES nhận rồi không gửi, nên app không phải tự giữ danh sách chặn.
- Thiếu `CAI_EMAIL_FROM` khi `ses`, hoặc giá trị lạ → worker từ chối khởi động.

## 4. Outbox

- Bảng `email_outbox` (một dòng một email): org, người nhận (nếu là người trong org), template, ngôn ngữ, địa chỉ, tiêu
  đề, thân text/html, `dedupe_key` (duy nhất theo org), trạng thái `pending | sent | dead | skipped`, số lần thử, hạn thử
  kế tiếp, lease, mã lỗi cuối (chỉ mã, không có nội dung), id của SES.
- API cho bước khác: `enqueue_email(conn, org_id, to_address, template, locale, context, principal_id?, dedupe_key?)` và
  `enqueue_for_principal(conn, org_id, principal_id, template, context, kind?, dedupe_key?)`. Cả hai chạy trong
  transaction của caller. Bản theo người lấy địa chỉ từ `google_identities`, bỏ qua người bị khóa hoặc không có email, và
  khi có `kind` thì chỉ gửi khi `notification_preferences.allows(..., "email")` (Spec 140 §5). Địa chỉ sai (xuống dòng,
  nhiều địa chỉ, quá 254 ký tự) bị từ chối lúc enqueue.
- Gửi: mọi worker, mỗi lượt, claim tối đa 20 email tới hạn bằng `FOR UPDATE SKIP LOCKED` và lease 5 phút (tăng
  `attempts`), gửi ngoài transaction, ghi kết quả chỉ khi `attempts` còn khớp (fencing: worker chậm không ghi đè kết
  quả của lần claim sau). Ít nhất một lần: worker chết giữa lúc SES nhận email và lúc ghi kết quả thì email đi lại khi
  lease hết hạn; với email giao dịch, trùng hiếm có rủi ro thấp hơn mất email.
- Lỗi: `MessageRejected`, `BadRequestException` (email sai) → `dead` ngay. Giới hạn tốc độ, lỗi mạng/5xx, tài khoản SES
  tạm dừng gửi, domain chưa xác thực → thử lại sau 1, 5, 15, 30, 60, 120, 240 phút (±20 %), tối đa 8 lần (khoảng 8 giờ),
  rồi `dead`. AWS khuyên chờ tới 10 phút khi vượt hạn mức gửi; boto3 cũng tự thử lại 3 lần.
- Dữ liệu: thân email xóa khi `sent`/`skipped` (link lời mời không nằm lại trong DB); `dead` giữ thân để gửi lại. Dòng xong
  việc xóa sau 30 ngày (leader, cùng nhịp dọn sandbox).
- RLS (bước 3, Spec 110): bảng có `org_id`, nhận policy như mọi bảng của org; dispatcher đọc mọi org theo phạm vi worker.

## 5. Metric và cảnh báo

Worker leader ghi `EmailOutboxPending` (chưa gửi, kể cả chờ thử lại) và `EmailOutboxDead` (hỏng trong 24 giờ qua) mỗi
phút. Cảnh báo `email-dead-letters` khi `EmailOutboxDead > 0`; `ses-bounce-rate` theo dõi reputation của SES (Spec 100).

## 6. Vận hành

- `python -m mailer send-test --to <địa chỉ> [--locale en]`: gửi thẳng qua backend đang cấu hình (không qua outbox), in mã
  lỗi nếu có. Trên AWS: `python -m scripts.aws_release run-task admin -- python -m mailer send-test --to <địa chỉ>`.
- `python -m mailer stats`: số email theo trạng thái. `python -m mailer requeue-dead [--org] [--since-hours]`: sau khi sửa
  nguyên nhân (SES sandbox, domain, quyền), đưa email hỏng về hàng đợi, tính lại từ lần thử đầu.
- Runbook: `docs/deployment/aws/alarms.md` (dòng `email-dead-letters`).

## Quyết định (vòng 1, dưới phê duyệt thường trực của owner)

| Quyết định | Chọn | Lý do ngắn |
| --- | --- | --- |
| Giao email | Transactional outbox trong PostgreSQL | Không cần hàng đợi riêng; atomic với thay đổi nghiệp vụ; worker sẵn có |
| Render | Lúc enqueue, `string.Template` | Lỗi biến thấy ngay; không thêm Jinja; template không chạy mã |
| Template | File TOML trong repo, vi + en | Review được trong PR; test bắt thiếu ngôn ngữ; không cần template SES |
| API SES | `SendEmail` v2, nội dung Simple | Không cần MIME tự dựng; configuration set cho bounce/complaint |
| Lặp | Ít nhất một lần, fencing theo `attempts` | Mất email tệ hơn trùng hiếm; SES không có idempotency key |
| AWS chưa có domain | Backend `disabled` (email `skipped`) | `console` sẽ ghi link lời mời vào CloudWatch |
| Hủy đăng ký một chạm | Để bước 7 | Gmail chỉ bắt buộc cho thư marketing/đăng ký của bulk sender; email giao dịch không cần |

## Acceptance criteria

1. Mỗi template có vi và en cùng bộ biến; html escape giá trị; URL không phải http(s) và biến thiếu bị từ chối; tiêu đề
   một dòng.
2. Backend console in email; file ghi `.eml` đọc được cả hai phần; SES gửi đúng request (kiểm bằng Stubber theo model của
   API) và phân loại lỗi thử lại/vĩnh viễn; cấu hình sai bị từ chối.
3. Trên PostgreSQL thật: email gửi một lần và xóa thân; rollback không để lại email; `dedupe_key` theo org; lỗi tạm hẹn lại
   rồi gửi được; lỗi vĩnh viễn và hết lượt thành `dead`, `requeue-dead` đưa về; `disabled` → `skipped`; ba dispatcher song
   song không gửi trùng; lease hết hạn được claim lại và kết quả muộn bị bỏ; theo người: đúng địa chỉ, ngôn ngữ,
   preference, bỏ người bị khóa/không có email; purge chỉ xóa dòng xong việc quá 30 ngày; metric đếm đúng.
4. Worker chạy bước gửi mỗi lượt, ghi metric, dọn dòng cũ; local không đổi (mặc định `console`).

## Verification

`npm run build`, `npm test`, `npm run test:api`, `npm run test:db`; `tests/unit/test_mailer.py`,
`tests/integration/test_email_outbox.py`; Terraform fmt/validate/tflint/checkov.

## Nguồn

- Transactional outbox: https://microservices.io/patterns/data/transactional-outbox.html
- SES v2 `SendEmail` và mã lỗi: https://docs.aws.amazon.com/ses/latest/APIReference-V2/API_SendEmail.html
- Vượt hạn mức gửi, chờ tới 10 phút rồi thử lại: https://docs.aws.amazon.com/ses/latest/dg/manage-sending-quotas-errors.html
- Suppression list (SES nhận nhưng không gửi tới địa chỉ bị chặn): https://docs.aws.amazon.com/ses/latest/dg/sending-email-suppression-list.html
- Yêu cầu người gửi của Gmail (hủy đăng ký một chạm chỉ cho thư marketing/đăng ký): https://support.google.com/a/answer/81126
