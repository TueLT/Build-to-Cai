# SPEC 121 — Khóa API riêng của org (BYOK) cho OpenAI và Anthropic

- Trạng thái: **Approved** — quyết định dưới sự phê duyệt thường trực của owner ngày 21/10/2026 ("Approve everything for
  me while executing the plan"); đã viết code.
- Issue/PR: PR của nhánh `claude/project-thread-jwvgsh` (bước 4 vòng 1, PR 2)
- Owner và nhóm phối hợp: BE (API, lưu khóa), AI (worker, router), FE (Cài đặt › Nhà cung cấp model, ô chọn model)
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026
- Bước trong kế hoạch: bước 4 "Models and agent runtime" của `/mnt/project-files/plans/cai-production-plan.md`, check C3;
  hàng north star AD-9. Nền: [Spec 120](120-provider-layer-and-failover.md) (router, circuit breaker theo credential).
- Phối hợp: module mã hóa `backend/governance/crypto.py` dùng chung với bước 5 (hồ sơ trình duyệt, đăng nhập đã lưu,
  phiên máy tính), mỗi loại một `purpose` riêng.

Đường dẫn code tính từ gốc repo.

## Mục tiêu

1. Admin của org gốc nhập khóa API OpenAI và/hoặc Anthropic của chính tổ chức; agent của org (và mọi space của org) gọi
   model bằng khóa đó, chi phí tính vào tài khoản provider của org.
2. Khóa được kiểm với provider trước khi lưu, lưu mã hóa phong bì (KMS ở AWS), không bao giờ hiện lại (chỉ 4 ký tự cuối).
3. Khóa của org hỏng thì provider đó tắt cho org, admin thấy lỗi trên trang cài đặt; ô chọn model đánh dấu model org chưa
   gọi được.
4. Khóa nằm trong lớp provider của Spec 120: mạch (circuit) và bucket TPM riêng theo khóa, dự phòng giữa provider vẫn
   chạy.

## Ngoài phạm vi

- Khóa cho endpoint tương thích OpenAI (model tự host): endpoint vẫn lấy khóa từ biến `api_key_env` của deployment.
- Khóa theo space hoặc theo agent: khóa thuộc org gốc (như tài khoản connector, Spec 087 §8).
- Đo token/chi phí và trần chi phí: Spec 122 (bản ghi chi phí sẽ ghi nguồn khóa `deployment` hay `byok`).
- Xoay khóa KMS: KMS tự xoay (bản mã mang id khóa); xoay khóa chủ local: §2.

## Thiết kế

```mermaid
flowchart LR
    admin[Admin org gốc] -->|PUT khóa| api[API /settings/provider-keys]
    api -->|models.list miễn phí| prov[(OpenAI / Anthropic)]
    api -->|seal org + purpose| env[governance.crypto]
    env -->|GenerateDataKey| kms[(AWS KMS)]
    api --> db[(org_provider_keys: bản mã, data key bọc, 4 ký tự cuối)]
    worker[Worker] --> ring[ProviderKeyring, cache 60 s]
    ring --> db
    ring -->|Decrypt| kms
    ring --> view[OrgProviders: router nhìn từ org]
    view -->|khóa org| prov
    view -->|không có khóa org| dep[Khóa deployment]
    view -. 401/403 lúc chạy .-> mark[Đánh dấu khóa hỏng]
    mark --> db
```

### §1 Lưu trữ (`backend/persistence/provider_keys.py`, migration `0080`)

- Bảng `org_provider_keys`, khóa chính `(org_id, provider)`, provider `openai | anthropic`, `ON DELETE CASCADE` theo org.
- Cột: `ciphertext`, `wrapped_key`, `kms_key_id` (ba phần của `Sealed`), `key_last4`, `key_fingerprint` (12 ký tự hex
  đầu của sha256 khóa, chỉ để phân biệt khóa; khóa API có entropy cao nên không dò ngược được), `status`
  (`active | invalid`), `validated_at`, `last_error`, `updated_by`, `created_at`, `updated_at`. Không có cột khóa rõ.
- Dòng thuộc org gốc; space đọc khóa của org gốc (`root_org`).
- Row-level security (Spec 110): policy `tenant_isolation` bật ngay trong migration tạo bảng; cây tenant gồm org gốc
  và mọi space, nên lượt của space đọc được khóa của org gốc mà không cần phạm vi hệ thống.

### §2 Mã hóa phong bì (`backend/governance/crypto.py`)

- Mỗi secret một data key AES-256 riêng; nội dung mã hóa AES-256-GCM. Ngữ cảnh `{cai:org, cai:purpose}` là AAD của GCM
  và là `EncryptionContext` của KMS, nên bản mã chép sang org khác hoặc mục đích khác không mở được. Purpose của khóa
  provider: `provider-key:<provider>`; bước 5 dùng `browser-profile`, `saved-login`, `computer-session`.
- `KmsEnvelope`: `CAI_KMS_KEY_ID` (Terraform đặt cho API và worker); IAM chỉ cho `GenerateDataKey` và `Decrypt` khi ngữ
  cảnh có đúng các khóa `cai:org`, `cai:purpose` (`infra/terraform/modules/platform/services.tf`).
- `LocalEnvelope` cho dev/test: `CAI_LOCAL_ENVELOPE_KEY` (base64 của 32 byte, cùng giá trị cho API và worker).
  `CAI_ENV=production` từ chối khóa local. Xoay khóa: khóa cũ ở `CAI_LOCAL_ENVELOPE_KEY_PREVIOUS` (base64, cách nhau
  dấu phẩy) vẫn mở bản mã cũ theo `key_id`; bản mã mới dùng khóa hiện hành.
- `CAI_ENV=local` không đặt khóa: tạo (lần đầu, quyền 0600) và dùng file `CAI_LOCAL_ENVELOPE_KEY_FILE` (mặc định
  `.local/envelope.key` ở gốc repo, đã gitignore), để API và worker trên cùng máy dev dùng chung mà không cần cấu hình.
  Môi trường khác thiếu khóa → `CryptoUnavailable` nêu tên biến.
- Lỗi không bao giờ chứa secret hay data key.

### §3 API (`backend/api/v1.py`, `backend/task_services/provider_keys.py`)

| Route | Việc |
|---|---|
| `GET /api/v1/settings/provider-keys` | Danh sách cho mỗi provider: `provider`, `label`, `configured`, `status` (`active \| invalid \| not_configured`), `last4`, `validated_at`, `last_error`, `updated_by`, `updated_at`, `platform_key` (deployment có khóa của provider đó) |
| `PUT /api/v1/settings/provider-keys/{provider}` | Body `{api_key}`, header `Idempotency-Key`; kiểm rồi lưu (thay khóa cũ); trả danh sách |
| `DELETE /api/v1/settings/provider-keys/{provider}` | Header `Idempotency-Key`; gỡ khóa; trả danh sách |

- Quyền `connector.manage` trên `org:<org_id>` (admin). Chỉ ở org gốc: gọi từ space → 403 `provider_keys_root_only`.
  Kiểm quyền trước mọi lời gọi provider.
- Kiểm khóa: một lời gọi miễn phí liệt kê model (`GET /v1/models` của OpenAI; Anthropic `limit=1`), timeout 10 giây,
  không retry. 401/403 → khóa sai; lỗi khác (mạng, 429, 5xx) → không kết luận được, không lưu.
- Khóa không qua ràng buộc Pydantic (lỗi validate của FastAPI in lại input); service kiểm độ dài 20..512 ký tự, không
  khoảng trắng bên trong, cắt khoảng trắng hai đầu. OpenAPI đánh dấu `format: password`, `writeOnly`.
- Mỗi org tối đa 10 lần kiểm khóa mỗi giờ (đếm audit `saved` + `rejected`), để route không thành công cụ thử khóa.
- Idempotency qua bảng `idempotency_keys` (thao tác `provider_key.save:<provider>` / `provider_key.remove:<provider>`):
  digest gắn org, thao tác và sha256 của khóa; cùng Idempotency-Key, cùng khóa → trả kết quả cũ, không kiểm lại; khóa
  khác → 409.
- Audit `org.provider_key.saved | rejected | removed`, `reason_code` = `<provider>:…<4 ký tự cuối>`.

### §4 Mã lỗi

| HTTP | Mã | Khi nào |
|---|---|---|
| 403 | `provider_keys_root_only` | Gọi từ space |
| 422 | `provider_key_malformed` | Khóa rỗng, quá ngắn/dài, có khoảng trắng |
| 422 | `provider_key_invalid` | Provider từ chối khóa (401/403) |
| 429 | `provider_key_rate_limited` | Quá 10 lần kiểm mỗi giờ |
| 502 | `provider_key_unverified` | Không kiểm được (mạng, 429, 5xx); `retryable: true` |
| 503 | `provider_keys_unavailable` | Deployment chưa cấu hình KMS/khóa local |

### §5 Worker (`backend/harness/coordination/runner.py`, `providers/router.py`, `openai_model.py`)

- `ProviderKeyring.credentials(org)` giải mã khóa của org gốc, cache `CAI_PROVIDER_KEY_CACHE_SECONDS` (mặc định 60,
  0..3600): thay/gỡ khóa có hiệu lực sau tối đa chừng đó giây.
- `ProviderRouter.for_org` trả `OrgProviders`: provider có khóa org dùng client của khóa đó (cache LRU 256 client);
  không có khóa org dùng khóa deployment.
- **Fail closed:** khóa org `invalid` hoặc không giải mã được → provider đó tắt cho org (model không nằm trong chuỗi),
  không dùng khóa deployment thay. Lý do: org đã chọn trả tiền bằng tài khoản của mình; chạy âm thầm trên khóa nền tảng
  làm sai chi phí và vượt trần free tier (Spec 122). Dự phòng sang provider khác vẫn chạy theo Spec 120.
- Mạch: `route_key@byok:<org gốc>:<fingerprint>`; bucket TPM: `byok:<org gốc>:<provider>` (không chứa gì suy ra từ khóa).
- Lúc chạy chỉ 401/403 đánh dấu khóa `invalid` (kèm lỗi); hết quota, model không tồn tại thì không (mạch vẫn mở theo Spec
  120). Lần đánh dấu muộn của khóa cũ không đè khóa mới (so fingerprint).
- Lượt có sandbox hosted (container của OpenAI gắn với khóa deployment) và lời gọi phụ của nền tảng (phân loại duyệt, tóm
  tắt, rerank, embedding) dùng khóa deployment.
- Ô chọn model (cấu hình model, sửa agent, tạo agent) nhận `model_unavailable`: `{model_ref: provider_key_invalid |
  provider_not_configured}`; FE tắt lựa chọn đó và nói cần khóa ở Cài đặt › Nhà cung cấp model, model đang dùng vẫn giữ.
  API cần `ANTHROPIC_API_KEY` trong env (như worker) để biết nền tảng có khóa Anthropic.

### §6 Giao diện (`apps/web/src/components/settings/ProviderKeySettings.tsx`)

- Cài đặt › nhóm Tổ chức › "Nhà cung cấp model", chỉ hiện với người có quyền (probe GET).
- Mỗi provider một thẻ: trạng thái (Khóa của tổ chức ··last4 / Khóa bị từ chối ··last4 / Dùng khóa của nền tảng / Chưa có
  khóa), câu giải thích, thời điểm kiểm; ô mật khẩu xóa ngay khi gửi (đạt hay không); nút "Lưu và kiểm tra", "Gỡ khóa"
  (hộp xác nhận nói model nào sẽ tắt hoặc quay về khóa nền tảng). Lỗi theo mã §4 hiện tại thẻ (`role=alert`).

## Quyết định và lý do (dưới phê duyệt thường trực 21/10/2026)

1. **Khóa theo org gốc, không theo space:** cùng chỗ với tài khoản connector; một tài khoản thanh toán cho cả tổ chức.
2. **Kiểm khi lưu bằng lời gọi liệt kê model:** miễn phí, không tốn token; Vercel AI Gateway cũng có bước "Test Key" trước
   khi thêm khóa.
3. **Fail closed thay vì rơi về khóa nền tảng:** Vercel AI Gateway mặc định thử lại bằng khóa hệ thống, Merge Gateway cho
   tắt việc đó; cAI chọn tắt vì chi phí phải đúng tài khoản và trần free tier phải giữ (§5).
4. **Không hiện lại khóa:** như OpenRouter (khóa mã hóa lúc lưu, API không bao giờ trả khóa rõ).
5. **Mã hóa phong bì với ngữ cảnh org + purpose** thay vì một khóa chung: ràng buộc bản mã với org ngay ở lớp mật mã và ở
   IAM của KMS.

## Acceptance criteria

1. Chỉ admin org gốc xem/lưu/gỡ; giáo viên hoặc space → 403; quyền kiểm trước khi gọi provider.
2. Khóa sai → 422, không lưu; không kiểm được → 502 retryable, không lưu; khóa hỏng định dạng → 422 và không in lại khóa.
3. Khóa đúng → lưu mã hóa (không có khóa rõ trong DB), API chỉ trả 4 ký tự cuối, audit có provider + 4 ký tự cuối.
4. Lặp lại cùng Idempotency-Key không kiểm lại; khóa khác cùng Idempotency-Key → 409; quá 10 lần kiểm mỗi giờ → 429.
5. Lượt agent của org (và của space) gọi provider bằng khóa của org; mạch và bucket TPM riêng theo khóa.
6. Khóa org hỏng (đánh dấu hoặc không giải mã được) → provider tắt cho org, không dùng khóa deployment.
7. Provider trả 401 với khóa org lúc chạy → khóa bị đánh dấu `invalid`, lượt chuyển sang model dự phòng.
8. Ô chọn model tắt model org chưa gọi được.
9. Thiếu KMS/khóa local → 503 khi lưu; production từ chối khóa local; khóa local cũ vẫn mở bản mã cũ sau khi xoay.

## Verification

Đã chạy trong cloud (provider giả, không có khóa thật):

- Unit: `tests/unit/test_crypto_envelope.py` (local + KMS qua moto, sai org/purpose, sửa bản mã, xoay khóa, file khóa
  dev), `tests/unit/test_model_byok.py` (router theo org, bucket riêng, fail closed, 401 đánh dấu và chuyển, sandbox dùng
  khóa deployment) — tiêu chí 5–7, 9.
- DB: `tests/integration/test_provider_keys.py` trên PostgreSQL + HTTP thật — tiêu chí 1–4, 6, 8, 9.
- FE: `apps/web/src/components/settings/providerKeys.test.tsx`.
- Trình duyệt: `npm run test:e2e:failover`, `tests/e2e-failover/provider-keys.spec.ts` (`@goal:C3 @ns:AD-9`): admin mở
  Cài đặt › Nhà cung cấp model, khóa sai bị từ chối, khóa đúng được lưu và chỉ hiện ··4242, quản lý hỏi agent và provider
  Anthropic giả ghi nhận request dùng đúng khóa đó, gỡ khóa quay về khóa nền tảng.

Chờ owner (không chặn merge): chạy một lần với khóa thật của một org thử trên AWS sau khi KMS của bước 2 có (Terraform đã
khai `CAI_KMS_KEY_ID`, không cần thêm việc).

## Nguồn

- OpenAI List models (`GET /v1/models`): https://platform.openai.com/docs/api-reference/models/list (tra 21/10/2026).
- Anthropic List Models (`GET /v1/models`, `limit` 1..1000): https://platform.claude.com/docs/en/api/models/list (tra
  21/10/2026).
- AWS KMS encryption context (AAD, ràng buộc bản mã, điều kiện `kms:EncryptionContext:*`):
  https://docs.aws.amazon.com/kms/latest/developerguide/encrypt_context.html (tra 21/10/2026).
- AWS KMS envelope encryption: https://docs.aws.amazon.com/kms/latest/developerguide/kms-cryptography.html#enveloping.
- OWASP Secrets Management Cheat Sheet: https://cheatsheetseries.owasp.org/cheatsheets/Secrets_Management_Cheat_Sheet.html.
- Vercel AI Gateway BYOK (Test Key, thử lại bằng khóa hệ thống): https://vercel.com/docs/ai-gateway/byok (tra 21/10/2026).
- OpenRouter BYOK (mã hóa lúc lưu, không trả khóa rõ): https://openrouter.ai/docs/guides/overview/auth/byok.md.
- Merge Gateway BYOK (fallback tắt được): https://docs.merge.dev/merge-gateway/capabilities/byok/overview.

## Kết quả review

Điền khi merge.
