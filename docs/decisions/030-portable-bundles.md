# ADR 030 — Gói mang đi được (`cai-bundle`) cho skill, Template và space

- Trạng thái: **Accepted** 21/10/2026, quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026 cho vòng 1 của kế
  hoạch production (`/mnt/project-files/plans/streams/README.md`, quy tắc 1).
- Liên quan: [Spec 160](../specs/160-skill-export-import.md), [Spec 161](../specs/161-template-space-export-import.md),
  [ADR 016](016-template-definitions-and-child-orgs.md) (định nghĩa Template + slot), Spec 063 §3 (skill dạng thư mục).

## Bối cảnh

Owner muốn mang skill, Template và space giữa các org (và giữa các deployment): xuất ra file, nhập vào org khác có xem
trước. Hôm nay chỉ có CLI `template:export` / `template:seed` ghi/đọc thư mục định nghĩa (định dạng 3, Spec 087) trên máy
chủ. Một file người dùng tải lên là dữ liệu không tin cậy, và định dạng file một khi đã phát hành thì phải đọc được lâu dài.

## Quyết định

1. **Một file `.zip`** có `cai-bundle.yaml` ở gốc:

   ```yaml
   format: cai-bundle
   format_version: 1
   kind: template          # template | skills | space
   created_at: "2026-10-21T12:00:00Z"
   template: {template_id: green_sm_fleet, name: Quản lý đội xe, version: 3, digest: "<digest định nghĩa>"}
   skills: [analyzing-data]   # kind skills
   files:                     # mọi file khác trong zip, để kiểm toàn vẹn
     - {path: template/template.yaml, sha256: "…", size: 412}
   ```

2. **Nội dung theo `kind`:**
   - `template`: thư mục `template/` = đúng những file `template:export` ghi (định dạng 3: `org:self`, `slot:NAME`, không
     có người).
   - `space`: như `template` (định nghĩa ở version space đang ghim) + `space.yaml` (tên space; giá trị slot và danh sách
     người chỉ khi người xuất chọn kèm).
   - `skills`: mỗi skill một thư mục `<skill_id>/` ở gốc theo chuẩn mở Agent Skills (front matter `name`, `description`,
     `metadata`), nên công cụ khác đọc được; khóa riêng của cAI nằm dưới `metadata.cai-*`.
3. **Không bao giờ có credential.** Template không chứa secret (validate quét secret, ADR 016 §8: kết nối chỉ giữ tài
   khoản ở org). Người, email, giá trị slot (id thư mục Drive) chỉ đi vào gói `space` khi người xuất chọn rõ.
4. **Đọc là đọc dữ liệu không tin cậy:** giải nén trong bộ nhớ; từ chối đường dẫn tuyệt đối, `..`, `\`, ký tự điều khiển,
   symlink, tên trùng; trần số file, byte nén, byte giải nén và tỉ lệ nén; `sha256` phải khớp `files`. Sau đó mới qua
   validate đầy đủ của loader (`load_definition_dir`, `check_template`, quét secret) như seed.
5. **Version định dạng:** `format_version` lớn hơn bản platform hiểu → từ chối `bundle_version_unsupported`; mọi thay đổi
   định dạng sau này tăng version và giữ đường đọc bản cũ.
6. **Nhập luôn qua xem trước:** server trả bản xem trước (thay đổi, cảnh báo, lỗi chặn) kèm `bundle_digest`; lệnh áp gửi lại
   đúng file với `expected_bundle_digest` và version gốc mong đợi, nên áp đúng thứ đã xem (như Salesforce `deploy validate`
   rồi `deploy quick`) mà không cần lưu file tạm ở server.

## Hệ quả

- Xuất/nhập dùng chung một module (`backend/template/bundle.py`); CLI có thể dùng lại sau.
- Gói skill của cAI dùng được ở Claude, Codex và mọi công cụ theo chuẩn Agent Skills; skill theo chuẩn đó nhập được vào cAI.
- Định dạng `template/` gắn với định dạng 3 của Template: đổi định dạng Template phải tăng `format_version` của gói.

## Phương án đã cân nhắc

- **Thư mục định nghĩa nén thẳng, không manifest:** không biết loại gói, version, không kiểm toàn vẹn. Bỏ.
- **JSON một file (như Dify DSL):** gọn nhưng không mang được byte `scripts/`/`assets/` và không đọc được bằng công cụ skill
  khác. Bỏ.
- **Lưu bản xem trước ở server (bảng tạm):** thêm bảng và việc dọn dẹp; gửi lại file có digest cho cùng bảo đảm. Bỏ.

## Nguồn

- Agent Skills specification: https://agentskills.io/specification (front matter `name` ≤ 64 ký tự chữ thường/số/gạch
  nối, trùng tên thư mục; `description` ≤ 1024; `metadata` là map chuỗi → chuỗi; `scripts/`, `references/`, `assets/`).
- Dify, export DSL không kèm API key: https://docs.dify.ai/en/use-dify/workspace/app-management
- n8n, credential chỉ là stub khi chuyển giữa instance: https://docs.n8n.io/source-control-environments/using/push-pull/
- Power Platform, giá trị theo môi trường tách khỏi gói: https://learn.microsoft.com/en-us/power-platform/alm/conn-ref-env-variables-build-tools
- Salesforce validate rồi quick deploy: https://developer.salesforce.com/docs/platform/salesforce-cli-reference/guide/cli_reference_project_deploy_validate.html
- CERT IDS04-J (giải nén an toàn: đường dẫn ra ngoài thư mục đích, tiêu tốn tài nguyên):
  https://wiki.sei.cmu.edu/confluence/spaces/java/pages/88487470/IDS04-J.+Safely+extract+files+from+ZipInputStream
- Sonar RSPEC-5042 (kiểm tỉ lệ nén, số file, tổng byte giải nén): https://rules.sonarsource.com/java/type/Security%20Hotspot/RSPEC-5042
