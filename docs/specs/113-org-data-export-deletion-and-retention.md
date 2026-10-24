# SPEC 113 — Quyền dữ liệu của tổ chức: xuất dữ liệu, xóa tổ chức, lưu giữ và xuất audit

- Trạng thái: **Approved** — quyết định theo phê duyệt thường trực của owner ngày 21/10/2026 (plan production, bước 3,
  check B6; hàng north-star AD-14, AV-10, AD-18, DA-1, DA-2; hành trình J6).
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: BE (API, worker), FE (Cài đặt › Dữ liệu, nút xuất ở tab Audit), vận hành (backup 35 ngày ở
  AWS, bước 2)
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026 ("Approve everything for me while executing
  the plan")
- Phạm vi sau quyết định của owner ngày 22/10/2026 ("for the first customer which is my own small business, we dont need
  to conform to any legal document yet"; "focus on a viable product first"): xuất dữ liệu, xuất audit và xóa tổ chức vẫn
  làm vì là tính năng sản phẩm. **Hoãn**: lịch lưu giữ (§4), chứng minh backup tự hết hạn, trang công khai
  `/legal/data-deletion` (§3.6, F2), báo cáo sự cố trong 72 giờ (§7) và mọi chỗ viện dẫn Nghị định 356 / Luật 91/2025.
  Code giữ chỗ cho các phần này (bản ghi xóa §3.4, cấu hình ân hạn) để làm sau không phải sửa lớn.
- Nền: [Spec 064](064-storage-refactor.md) (kho blob theo org), [Spec 087](087-template-definitions-and-spaces.md)
  (org gốc và space), [Spec 101](101-s3-blob-store-and-secrets.md) (S3), [Spec 102](102-email-port-and-outbox.md) (email),
  [Spec 110](110-row-level-security-and-tenant-isolation.md) (RLS), [Spec 140](140-commercial-grade-ux.md) §4 và §9 (registry
  Cài đặt, hợp đồng API đã thống nhất với bước 8), [Spec 130](130-connector-standard.md) (`forget_org` thu hồi token
  connector)

## Bối cảnh

Một doanh nghiệp dùng cAI phải lấy được toàn bộ dữ liệu của mình ra và xóa được tổ chức khi ngừng dùng. Hiện tại:

- Không có đường xuất dữ liệu nào cho khách. Xuất Template/space (Spec 161) chỉ là cấu hình, không có hội thoại, file,
  memory hay audit.
- Không xóa được tổ chức. Xóa hội thoại chỉ là xóa mềm (migration 0066): tin nhắn, run, file vẫn còn.
- Tab Audit của quản trị có bộ lọc nhưng không xuất được.
- Không có văn bản nào nói dữ liệu nào được giữ bao lâu, và cái gì còn lại sau khi xóa.

Luật Bảo vệ dữ liệu cá nhân (Luật 91/2025/QH15) và Nghị định 356/2025/NĐ-CP có hiệu lực từ 01/01/2026. Khách hàng của cAI
là bên kiểm soát dữ liệu của người dùng của họ; cAI là bên xử lý. Bên kiểm soát phải đáp ứng được yêu cầu xem, cung cấp và
xóa dữ liệu của chủ thể, nên cAI phải cho họ công cụ làm việc đó.

## Nghiên cứu

- Nghị định 356/2025/NĐ-CP (tóm tắt của DFDL): yêu cầu xóa dữ liệu cá nhân phải được phản hồi trong 2 ngày làm việc và
  thực hiện xong trong 20 ngày (30 ngày nếu có bên xử lý hoặc bên thứ ba); yêu cầu cung cấp dữ liệu thực hiện trong 10 ngày
  (15 ngày nếu có bên xử lý); có thể gia hạn theo độ phức tạp.
  <https://www.dfdl.com/insights/legal-and-tax-updates/vietnam-personal-data-protection-2026-what-foreign-organizations-need-to-know/>,
  văn bản: <https://english.luatvietnam.vn/decree-no-356-2025-nd-cp-dated-december-31-2025-of-the-government-detailing-a-number-of-articles-and-measures-for-the-implementation-of-the-law-on-p-422896-doc1.html>
- Google Workspace, *Export all your organization's data*: chỉ super admin xuất được; bản xuất gồm mọi dữ liệu của tổ chức
  (cả dữ liệu của từng người); mọi super admin nhận email khi bắt đầu và khi xong; bản xuất tự xóa sau 60 ngày.
  <https://knowledge.workspace.google.com/admin/migrate/export-all-your-organizations-data>
- Slack, *Delete a workspace*: chỉ Primary Owner xóa được, phải tích xác nhận và nhập mật khẩu; xóa là vĩnh viễn, Slack
  khuyên xuất dữ liệu trước. <https://slack.com/help/articles/204067366>
- GitHub, *Deleting an organization account*: chỉ owner; phải gõ đúng tên tổ chức; không hoàn tác được; tên bị khóa 90
  ngày. <https://docs.github.com/en/organizations/managing-organization-settings/deleting-an-organization-account>
- Atlassian, *Delete a managed account*: 14 ngày ân hạn, tài khoản bị khóa trong thời gian đó và admin hủy được; hết hạn
  thì xóa vĩnh viễn. <https://support.atlassian.com/user-management/docs/delete-a-managed-account/>
- AWS: RDS giữ backup tự động tối đa 35 ngày (`backup_retention_days`, production 35, Spec 100 §3.3); bucket blob bật
  versioning, bản cũ hết hạn sau `noncurrent_retention_days` = 35 ngày (`infra/terraform/modules/storage`).

Rút ra: người xóa/xuất là người có quyền cao nhất của tổ chức; xác nhận bằng cách gõ tên; báo qua thông báo khi bản xuất
xong; bản xuất có hạn; có ân hạn ngắn trước khi xóa vĩnh viễn để sửa nhầm lẫn; backup tự hết hạn theo lịch cố định.

## Mục tiêu

1. Quản trị viên org gốc yêu cầu bản xuất toàn bộ dữ liệu của tổ chức (org gốc và mọi space): một file zip gồm JSON của
   mọi bảng và mọi file, không có secret. Được báo khi xong, tải về trong 7 ngày.
2. Quản trị viên org gốc lên lịch xóa tổ chức (gõ đúng tên), hủy được trong 14 ngày ân hạn. Hết hạn, job xóa sạch dòng
   DB, file trong kho blob, vector, checkpoint và thu hồi token connector; chỉ còn một bản ghi không có dữ liệu cá nhân.
3. Lịch lưu giữ dữ liệu viết rõ, khớp với cấu hình thật (code và Terraform).
4. Quản trị viên xuất audit theo bộ lọc của tab Audit ra CSV hoặc JSONL.
5. Trang Cài đặt › Dữ liệu (`/settings/data`) cho hai việc trên; checklist rút quyền/offboarding và xử lý sự cố.

## Ngoài phạm vi

- Xuất/xóa dữ liệu của **một người** trong tổ chức (yêu cầu của chủ thể dữ liệu): bên kiểm soát (khách) dùng bản xuất cả
  tổ chức và công cụ quản trị hiện có; công cụ theo từng người để vòng sau.
- Lưu giữ nội dung theo thiết lập của từng org (tự xóa hội thoại cũ hơn N ngày): cần xóa cứng một hội thoại cùng run, file,
  duyệt của nó, chưa có. Vòng này chỉ có lịch lưu giữ của platform (§4).
- Dòng audit chảy liên tục ra SIEM (streaming): vòng sau.
- Hóa đơn và chứng từ kế toán (phải giữ theo luật kế toán): bước 4 chưa có hóa đơn; khi có sẽ ghi ở spec của nó.
- Xóa dữ liệu đã ra khỏi cAI theo hành động đã duyệt (email đã gửi, bài đăng Meta, file Drive do agent tạo): nằm trong tài
  khoản của khách, khách tự xóa (nói rõ ở trang Xóa dữ liệu, §3.6).

## Quyết định

### 1. Ai làm, trên phạm vi nào

- Quyền: `role.manage` trên org gốc. Người có `role.manage` tự cấp được mọi quyền khác, nên đó đã là quyền "chủ tổ chức";
  thêm một action riêng không thêm ranh giới bảo mật nào mà buộc mọi Template đang chạy phải sửa. Mọi route kiểm qua
  `PlatformServices.authorize` (bind digest của thao tác, có audit), có dòng trong `route_authorization.py`.
- Chỉ ở org gốc: gọi từ ngữ cảnh một space → 403 `root_org_only`.
- Phạm vi là **cả tenant**: org gốc và mọi space. Space không có ai giữ `role.manage` (hàng rào Q2 của Spec 087), và org gốc
  là nơi ký hợp đồng.
- Bản xuất **có cả nội dung của space**. Đây là quyết định có cân nhắc: Spec 087 Q2 chặn quản trị viên đọc dữ liệu của
  space trong app, nhưng khách hàng (bên kiểm soát dữ liệu theo Luật 91/2025) phải lấy ra được toàn bộ dữ liệu của mình và
  đáp ứng yêu cầu của chủ thể. Hàng rào Q2 vẫn đúng cho việc xem trong app; bản xuất là công cụ pháp lý, có audit
  (`org.export_requested`, `org.export_downloaded` ghi id các space trong phạm vi), và trang Quyền riêng tư nói rõ quản trị
  viên tổ chức xuất được dữ liệu của tổ chức. Ghi vào owner-actions để owner xem lại.

### 2. Xuất dữ liệu

API (hợp đồng Spec 140 §9):

- `POST /api/v1/org/exports` → 202 `{export_id, status: "queued"}`; đang có bản xuất `queued`/`running` → 409
  `export_in_progress`. Không cần `Idempotency-Key`: ràng buộc một bản đang chạy mỗi tenant đã chặn gửi trùng (như `/me/sessions`).
- `GET /api/v1/org/exports` → `{items: [{export_id, status, requested_by, created_at, finished_at, size_bytes,
  download_url, expires_at, error_code}]}`, mới nhất trước, 20 bản gần nhất. `status`: `queued` | `running` | `ready` |
  `failed` | `expired`. `download_url` chỉ có khi `ready`: `/api/v1/org/exports/{export_id}/download`.
- `GET /api/v1/org/exports/{export_id}/download` → `application/zip`, `Content-Disposition: attachment;
  filename="cai-export-<org>-<YYYYMMDD>.zip"`, stream từ kho blob. Hết hạn → 410 `export_expired`; chưa xong → 409
  `export_not_ready`; không có → 404 `export_not_found`. Audit `org.export_downloaded`.
- Đang có lịch xóa vẫn xuất được (người dùng cần lấy dữ liệu ra trước khi xóa).

Job (worker, thread riêng như tóm tắt hội thoại để không chặn vòng claim request):

- Bảng `org_exports` (RLS theo `org_id` = org gốc): `export_id`, `org_id`, `status`, `requested_by`, `created_at`,
  `started_at`, `finished_at`, `lease_until`, `attempts`, `archive_digest`, `size_bytes`, `expires_at`, `error_code`,
  `manifest` (JSONB: số dòng mỗi bảng, số file). Unique một phần: một bản `queued`/`running` mỗi org.
- Claim bằng `FOR UPDATE SKIP LOCKED` dưới phạm vi hệ thống; lease 30 phút, gia hạn sau mỗi bảng/lô file; worker chết thì
  worker khác nhận lại. Quá 3 lần → `failed` (`export_failed`), báo người yêu cầu.
- Dựng archive dưới `tenant_scope(org gốc)`: RLS chặn thêm một lớp, kể cả khi điều kiện `WHERE` có lỗi.
- Archive zip (deflate), ghi ra file tạm rồi đưa vào kho blob của org gốc bằng `BlobStore.put_file` (mới, stream được file
  lớn; S3 dùng multipart upload):
  - `manifest.json`: định dạng `cai-org-export` phiên bản 1, `export_id`, org gốc, danh sách org (id, tên, org cha), thời
    điểm, số dòng mỗi bảng, số file, bảng bị bỏ và cột bị bỏ kèm lý do.
  - `README.txt` (vi + en): cấu trúc thư mục, cách đọc.
  - `tables/<bảng>.jsonl`: mỗi dòng một bản ghi JSON, mọi bảng có cột `org_id`/`owner_org_id` thuộc tenant. Thời gian ISO
    8601, `bytea` base64, JSONB giữ nguyên.
  - `files/<org_id>/<sha256>`: mọi blob của từng org trong tenant (file hội thoại, file run, file skill, artifact). Tên
    file gốc nằm ở dòng tương ứng trong `tables/` (`conversation_files.name`…). Bản xuất cũ không nằm trong bản xuất mới.
- Không xuất (danh sách trong code, `persistence/org_export.py`):
  - Secret: `org_provider_keys.ciphertext`, `wrapped_key`, `kms_key_id`, `key_fingerprint` (giữ nhà cung cấp, 4 ký tự
    cuối, trạng thái); `user_sessions.token_hash`; `routines.webhook_token_hash` (Spec 165, giữ `webhook_token_hint` 4 ký tự
    cuối); bảng `identity_link_codes`; máy tính của agent (Spec 170–172): `computer_sessions.token_sealed`,
    `computer_sessions.endpoint` (địa chỉ nội bộ), `computer_saved_logins.sealed` (mật khẩu đã lưu), hồ sơ trình duyệt
    (`computer_profiles.digest` và blob của nó; manifest ghi ở `skipped_files`).
  - Dữ liệu vận hành nội bộ, không phải dữ liệu của khách: `idempotency_keys`, `outbox_events`, `email_outbox`,
    `tool_call_memos`, `org_exports`, `org_deletions`.
  - Vector embedding (`knowledge_chunks.embedding`): tính lại được từ văn bản (văn bản có trong bản xuất).
  - Checkpoint LangGraph: trạng thái máy nội bộ; nội dung hội thoại đã có ở `messages`, `runs`, `run_steps`.
- Test phân loại: mọi bảng có cột org phải có mặt trong danh sách xuất hoặc danh sách bỏ (kèm lý do). Thread khác thêm bảng
  mà quên phân loại thì test fail, như test RLS.
- Xong: `ready`, `expires_at` = lúc xong + 7 ngày; thông báo `org.export_ready` cho người yêu cầu (target_ref =
  `export_id`). Lỗi: `failed` + thông báo `org.export_failed`. Audit `org.exported` (số dòng, số file, kích thước).
- Hết hạn: job xóa blob archive, `status = expired`, `archive_digest = NULL`. `org_exports.archive_digest` nằm trong
  `blob_references()` nên GC không xóa archive còn hạn.

### 3. Xóa tổ chức

API (hợp đồng Spec 140 §9, ân hạn đổi từ 30 thành 14 ngày):

- `GET /api/v1/org/deletion` → `{status: "none" | "scheduled", scheduled_for, requested_by, requested_by_name,
  requested_at, org_name, grace_days}` (`org_name`, `grace_days`, `requested_by_name` thêm cho hộp thoại và thẻ cảnh báo).
- `POST /api/v1/org/deletion {confirm_org_name}` → 202 cùng dạng; tên không khớp (so sau khi bỏ khoảng trắng hai đầu,
  phân biệt hoa thường như GitHub) → 422 `confirm_name_mismatch`; đã có lịch → 409 `deletion_scheduled`.
- `DELETE /api/v1/org/deletion` → 204; không có lịch → 409 `no_deletion_scheduled`; job đã nhận lịch → 409
  `deletion_in_progress`.

#### 3.1 Ân hạn 14 ngày

`CAI_ORG_DELETION_GRACE_DAYS` (mặc định 14, khoảng 1–30). 14 ngày như Atlassian. Trong ân hạn tổ chức chạy bình thường (như Google Workspace trước khi hủy gói): người dùng còn lấy
được dữ liệu ra, và nhầm lẫn thì chỉ cần hủy lịch. Không khóa tổ chức trong ân hạn, vì khóa thì không ai xuất được nữa.

#### 3.2 Thông báo

Lên lịch và hủy lịch gửi thông báo `org.deletion_scheduled` / `org.deletion_cancelled` cho **mọi thành viên** của tenant
(org gốc và mọi space; target_ref = org gốc): họ sắp mất dữ liệu và cần biết để lấy ra. Audit `org.deletion_scheduled`,
`org.deletion_cancelled`.

#### 3.3 Job xóa

Luồng riêng `cai-org-deletions` của worker (không nằm trong vòng dọn dẹp của leader, vì xóa một tenant lớn có thể lâu và
không được chặn các việc dọn khác) nhận lịch `scheduled` đã tới hạn bằng `FOR UPDATE SKIP LOCKED`, đặt `status = purging`
(không hủy được nữa; API trả `scheduled` cho tới khi xong), lease 30 phút, `attempts` là fence. Lỗi thì thử lại sau 5 phút;
quá 5 lần → `error_code = purge_failed`, người vận hành sửa nguyên nhân rồi `npm run org:deletion -- retry`. Thứ tự:

1. Khóa tenant: tập org = `org_ids` đã lưu ∪ org gốc và mọi space hiện có (space tạo trong ân hạn cũng bị xóa). Xóa mọi
   phiên đăng nhập và đặt mọi principal người dùng về `disabled`, để không ai ghi thêm dữ liệu trong lúc xóa.
2. Thu hồi token connector: `forget` cho từng org (Spec 130, token nằm ở server connector, không ở DB của cAI). Server lỗi
   → ghi lỗi theo origin vào `connectors`, việc xóa vẫn tiếp tục; leader thử lại (`retry_connector_forgets`) sau 1, 2, 4…
   giờ, trần 24 giờ, tối đa 10 lần rồi ghi log lỗi.
3. Xóa checkpoint LangGraph của mọi run trong tenant (`thread_id` = `run_id`).
4. Bỏ ghim `orgs.template_*` (tránh vòng khóa ngoại `orgs` ↔ `template_defs`).
5. Xóa dòng: mọi bảng có cột org (trừ `org_deletions` và `model_usage_hourly`), theo `metadata.sorted_tables` đảo ngược,
   dưới `tenant_scope(org gốc)` và `cai.purge_org`. Bảng append-only/immutable (audit, decisions, snapshot cấu hình, version
   Template/artifact) có trigger từ chối mọi DELETE; trigger cho DELETE đi qua chỉ khi `cai.purge_org` chứa org VÀ org
   thuộc một lịch `purging` (`cai_purge_allows`, migration 0093). UPDATE vẫn luôn bị từ chối.
6. Kiểm lại: còn dòng nào của tenant (ví dụ một request lọt vào giữa bước 1 và 5) → lỗi, thử lại sau 5 phút.
7. Xóa mọi blob của từng org (`BlobStore.iter_digests` → `delete`), kể cả bản xuất. Sau dòng, để lần chạy lại không còn dòng
   trỏ tới blob đã mất.
8. Xóa các space rồi org gốc; `status = purged`, `summary` (số dòng theo bảng, số blob). Log `org.purged` (không ghi audit
   vào org vừa xóa).

Job chết giữa chừng thì lần sau chạy lại từ đầu: mọi bước lọc theo org nên chạy lại không sai.

Người vận hành (khách không còn đăng nhập được, hoặc yêu cầu xóa ngay): `npm run org:deletion -- list | schedule | cancel
| expedite | retry` (`task_services/org_deletion_admin.py`); `expedite` dời `scheduled_for` về bây giờ và audit
`org.deletion_expedited`.

Gỡ một thành viên (`DELETE /members/{id}`) giờ cũng thu hồi mọi phiên của người đó ở org, cùng lý do với bước 1.

#### 3.4 Bản ghi còn lại

`org_deletions` (không có khóa ngoại tới `orgs`, nên không bị xóa theo): `deletion_id`, `org_id`, danh sách id org trong
tenant, `requested_at`, `scheduled_for`, `cancelled_at`, `purged_at`, số dòng/blob đã xóa, kết quả thu hồi connector. Khi
purge xong, `requested_by` và `cancelled_by` bị đặt `NULL`: bản ghi chỉ chứng minh việc xóa, không còn dữ liệu cá nhân.
`model_usage_hourly` (sổ chi phí model theo giờ: org, model, số token, chi phí; không có id người hay nội dung) cũng được
giữ để đối soát chi phí của nền tảng.

#### 3.5 Cái gì còn lại sau khi xóa (DA-2)

| Dữ liệu | Còn ở đâu | Bao lâu |
|---|---|---|
| Bản ghi xóa (§3.4): id tổ chức, ngày, số lượng | DB của cAI | không hạn (không có dữ liệu cá nhân) |
| Sổ chi phí model theo giờ (§3.4) | DB của cAI | không hạn (không có id người, không có nội dung) |
| Backup DB (RDS PITR) và bản cũ của file (S3 versioning) | AWS | tự hết hạn sau tối đa 35 ngày |
| Log ứng dụng (id kỹ thuật, không có nội dung tin nhắn, secret bị che) | CloudWatch | 365 ngày |
| Kết quả của hành động đã duyệt (email đã gửi, bài đăng, file Drive, chiến dịch quảng cáo) | tài khoản của khách ở Google, Meta, TikTok | do khách quản lý |
| Dữ liệu đã gửi model provider để chạy agent | OpenAI / Anthropic | theo chính sách API của provider (không dùng để huấn luyện) |

#### 3.6 Trang công khai (hoãn theo quyết định 22/10)

`/legal/data-deletion` (F2) giải thích cách xóa tổ chức, ân hạn, bảng §3.5 và cách gửi yêu cầu xóa khi không còn đăng nhập
được (email hỗ trợ). Trang Meta và Google yêu cầu khi duyệt app trỏ tới đây.

### 4. Lịch lưu giữ (DA-1, hoãn theo quyết định 22/10)

Bảng dưới ghi hiện trạng; chưa có job nào áp hạn lưu giữ ngoài các hạn đã có sẵn (bản xuất, phiên, bộ đếm).

| Dữ liệu | Giữ | Nguồn |
|---|---|---|
| Nội dung của tổ chức (hội thoại, file, memory, audit…) | tới khi tổ chức bị xóa | quyết định này |
| Hội thoại người dùng xóa | ẩn ngay, nội dung giữ tới khi xóa tổ chức (xóa mềm) | migration 0066 |
| Bản xuất dữ liệu | 7 ngày (`CAI_ORG_EXPORT_RETENTION_DAYS`, 1–30) | §2 |
| Phiên đăng nhập | 7 ngày, hoặc hết hạn khi không dùng | Spec 112 |
| Email trong hàng gửi | dọn theo Spec 102 | Spec 102 |
| Bộ đếm giới hạn tần suất (HMAC, không có IP thô) | 2 ngày | Spec 112 §7 |
| Backup DB, bản cũ của file | 35 ngày | Spec 100 |
| Log ứng dụng | 365 ngày | Spec 103 / Terraform |

### 5. Xuất audit (AD-14)

`GET /api/v1/admin/audit/export?format=csv|jsonl` + đúng bộ lọc của `GET /api/v1/admin/audit` (`action`, `actor_id`,
`decision`, `since`, `until`, `scope`). Quyền `admin.view` như tab Audit, trên org hiện hành. Stream theo lô (không nạp hết vào
bộ nhớ), tối đa 100 000 dòng mỗi lần (`X-CAI-Truncated: true` khi chạm trần), mới nhất trước. CSV mã hóa UTF-8 có BOM để
Excel đọc đúng tiếng Việt; ô bắt đầu bằng `=`, `+`, `-`, `@` được thêm dấu `'` (chống CSV injection theo OWASP). Audit
`audit.exported` (bộ lọc, số dòng).

### 6. Trang Cài đặt › Dữ liệu

`/settings/data`, trong registry `apps/web/src/components/settings/sections.tsx`, hiện khi `GET /api/v1/org/deletion` trả
200. Hai thẻ:

- **Xuất dữ liệu**: nút "Xuất toàn bộ dữ liệu", danh sách bản xuất (trạng thái, thời điểm, kích thước, hạn, nút tải); đang
  chạy thì tự làm mới.
- **Xóa tổ chức**: giải thích cái gì bị xóa và cái gì còn lại (§3.5), hộp thoại gõ đúng tên tổ chức; khi đã có lịch thì
  hiện ngày xóa (`scheduled_for`) và nút hủy.

Tab Audit thêm nút "Xuất" (CSV / JSONL) theo bộ lọc đang chọn.

### 7. Checklist (AV-10, AD-18)

`docs/guides/offboarding-and-incident.md`: (a) rút quyền một người rời tổ chức (gỡ role, phiên đăng nhập, tài khoản
connector cá nhân, task đang giao, routine của họ); (b) khách ngừng dùng (xuất, xóa, thu hồi token); (c) xử lý sự cố dữ liệu
(khoanh vùng, thu hồi phiên/token, ghi lại). Báo cáo cơ quan nhà nước trong 72 giờ hoãn theo quyết định 22/10.

## Phạm vi file/module

- Backend: `persistence/org_export.py`, `persistence/org_deletion.py` (mới), `persistence/blobs.py` (`put_file`,
  `blob_references`), `persistence/schema.py`, migration mới, `task_services/data_rights.py` (mới), `api/data_rights.py`
  (mới), `api/admin.py` + `task_services/admin.py` (xuất audit), `harness/coordination/runner.py` (thread job),
  `runtime_config.py`, `backend/tests/route_authorization.py`.
- Web: `components/settings/` (mục Dữ liệu), tab Audit, `api/client.ts`, i18n.
- Docs: spec này, `docs/guides/offboarding-and-incident.md`, `docs/implementation/platform-core.md`, `.env.example`.

## Dependency và contract

- Hợp đồng API như §2, §3, §5 (đã gửi bước 8 ngày 22/10, gồm hai điểm đổi: ân hạn 14 ngày, cổng `role.manage` ở org gốc).
- Bước 2: `BlobStore.put_file` thêm vào cả `LocalBlobStore` và `S3BlobStore`; backup 35 ngày giữ như Spec 100.
- Bước 7: `forget_org` (Spec 130) cho token connector.
- Migration: số kế tiếp trên main lúc mở PR, một head.
- Env mới: `CAI_ORG_EXPORT_RETENTION_DAYS`, `CAI_ORG_DELETION_GRACE_DAYS` (sai → từ chối khởi động, ADR 007).

## Thứ tự làm (mỗi phần một PR)

1. Spec này, xuất dữ liệu (§2), xuất audit (§5), trang Dữ liệu phần xuất (§6).
2. Xóa tổ chức (§3), trang Dữ liệu phần xóa, checklist (§7), hành trình J6.

## Acceptance criteria

- Bản xuất của một tenant có dòng của mọi bảng có cột org (của org gốc và space), mọi blob, manifest đúng số lượng; không
  có dòng nào của tenant khác; không có giá trị secret nào (test tìm chuỗi secret đã gieo trong archive).
- Mọi bảng có cột org được phân loại xuất/bỏ (test).
- Một bản đang chạy mỗi tenant (409); worker chết giữa chừng thì bản xuất vẫn xong; quá 3 lần thì `failed` và có thông
  báo.
- Tải bản xuất cần `role.manage` ở org gốc; người của tenant khác 404/403; hết hạn 410 và blob bị xóa.
- Lên lịch xóa sai tên 422; hủy được; hết ân hạn thì job xóa mọi dòng của tenant (mọi bảng), mọi blob, checkpoint, gọi
  `forget_org` cho từng org; tenant khác không đổi một dòng nào; chạy lại job sau khi chết giữa chừng vẫn xong; bản ghi còn
  lại không có id người.
- Xuất audit CSV/JSONL theo bộ lọc, chống CSV injection, có trần dòng.
- Browser: J6 (xuất → tải → lên lịch xóa → hủy → lên lịch lại → job chạy → không đăng nhập vào tổ chức được nữa), axe sạch.
- Ngoài job xóa, bảng append-only vẫn từ chối UPDATE/DELETE như cũ (test).

## Verification

### PR 1: xuất dữ liệu, xuất audit, trang Dữ liệu phần xuất

Chạy local trên PostgreSQL 16 + pgvector, API/worker dưới RLS, trên main `ea65860` rồi `04d8cec`:

- `tests/integration/test_org_export.py` (6 test, goal B6): bản xuất của admin org gốc có dòng của org gốc và hai space,
  đủ blob, manifest khớp số dòng; không có dòng/file của tenant khác; không có secret đã gieo (khóa API, hash token phiên,
  kể cả dạng base64); người không phải chủ org gốc và người gọi từ space bị 403; worker chết thì worker khác nhận lại sau
  lease, quá 3 lần thì `failed` + thông báo `org.export_failed`; bản hết hạn bị xóa blob, tải về 410; mọi bảng có cột
  org được phân loại và cột giống secret được duyệt; xuất audit CSV (BOM, chặn CSV injection) và JSONL theo bộ lọc, trần
  dòng. Bỏ bước bỏ qua `token_hash` thì hai test fail (đã thử).
- Unit: `put_file` stream file 9 MB theo sha256 cho kho local và S3 (moto); `csv_cell`; validate
  `CAI_ORG_EXPORT_RETENTION_DAYS`; bảng phân quyền route; system scope đã khai.
- `npm run test:api` (unit) 2972 test, `npm run test:db` (integration) 1601 test pass (bỏ qua 18 + 12 test cần dịch vụ
  ngoài). `npm test` 120 file, 1039 test pass; `npm run typecheck`, `npm run build` pass; `export_contracts --check` khớp.
  Bộ đầy đủ chạy trên main `ea65860`; sau rebase lên `04d8cec` chạy lại phần liên quan, chỉ
  `test_migrations.py::test_0069_…` fail giống hệt trên main sạch (FK `conversation_reads` mới của #275).
- Browser (Playwright + Chromium): `settings-data.spec.ts` tạo bản xuất ở Cài đặt › Dữ liệu, worker E2E tạo archive thật,
  dòng chuyển "Sẵn sàng" kèm dung lượng và hạn tải, tải về file zip có `manifest.json` và `tables/orgs.jsonl`, thông báo
  "Bản xuất dữ liệu đã sẵn sàng" mở lại Cài đặt › Dữ liệu; tab Audit lọc `admin.view`, hộp thoại Xuất tải CSV chỉ gồm dòng
  khớp bộ lọc. Axe sạch ở cả hai màn; `a11y.spec.ts` thêm `/settings/data`.
- Toàn bộ `npx playwright test`: 56 pass, 3 bỏ qua (hành trình còn trong `journeys-pending.spec.ts`).

Chưa kiểm chứng: `put_file` với S3 thật (chưa có bucket AWS, bước 2); archive rất lớn (vài GB) chưa đo thời gian.

### PR 2: xóa tổ chức, hướng dẫn offboarding, J6

Chạy local (container cloud, PostgreSQL 16 + pgvector, API/worker dưới RLS) trên main `13f9803`:

- `tests/integration/test_org_deletion.py` (6 test, goal B6): chủ org gốc lên lịch (tên sai 422, trùng 409), mọi thành viên
  của org gốc và space nhận thông báo, hủy (409 khi không có lịch), audit; job xóa sạch mọi dòng có cột org của tenant
  (quét `information_schema` mọi cột text tên có "org"), blob, checkpoint, kể cả space tạo trong ân hạn, tenant khác không
  đổi một dòng, bản ghi còn lại (cả lịch đã hủy trước đó) không có id người; job chết sau khi xóa dòng rồi chạy lại vẫn
  xong, worker chết thì worker khác nhận sau lease, quá 5 lần `purge_failed`; ngoài job, bảng append-only vẫn từ chối
  UPDATE/DELETE kể cả khi tự đặt `cai.purge_org`; server connector lỗi thì thử lại lùi dần rồi bỏ; CLI `list`, `schedule`,
  `expedite`, `cancel`, `retry`. Bỏ `cai.purge_org` khỏi job thì test xóa fail (đã thử).
- `tests/integration/test_org_deletion_every_table.py` (goal B6, từ buổi diễn tập tích hợp 23/10): sinh một dòng cho MỌI
  bảng có cột org theo metadata (khóa ngoại tới dòng đã có của org, CHECK `IN (...)`), rồi chạy job xóa: 0 dòng còn lại.
  Bảng mới của PR sau có cột org mà test không sinh được dòng thì test đỏ, nên bảng mới không lọt khỏi job xóa mà không
  ai biết. Cho job bỏ qua một bảng (`feedback`) thì test đỏ (đã thử).
- Unit: ân hạn 1–30, mọi bảng có cột org nằm trong danh sách xóa theo thứ tự khóa ngoại; `test_member_admin.py` gỡ thành
  viên thu hồi phiên. `test_migrations.py` (cả downgrade), `test_rls_policies.py`, route/phân quyền, system scope pass.
- Web: `dataSettings.test.tsx` và thư mục workspace 833 test pass; `npm run typecheck` pass; `export_contracts --check` khớp.
- Browser (Playwright + Chromium): `org-deletion.spec.ts` (J6) và `settings-data`, `a11y`, `signup-journey`, `sessions`:
  14 pass, 2 bỏ qua (J2/J8 còn chờ). Job xóa thật trong J6: 150 dòng, 1 blob, token Google trên connector giả bị thu hồi.
  Ảnh: `/mnt/project-files/reviews/spec-113-deletion-browser-pass/`.

Bộ đầy đủ trước merge chạy trên laptop của owner (quyết định 22/10: không chạy GitHub Actions).

Chưa kiểm chứng: xóa tenant rất lớn (thời gian, lease 30 phút có đủ không); server connector thật của Google/Meta.

## Kết quả review

Chưa có.
