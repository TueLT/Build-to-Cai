# ADR 016 — Định nghĩa Template tách khỏi org; org cha mở org con (space) ghim version

- Trạng thái: Accepted — Project Lead duyệt 16/10/2026 (trong thread); văn bản chờ review PR
- Ngày soạn: 16/10/2026
- Decision owner: Project Lead
- Người/ngày phê duyệt: Project Lead (Hoang Phong, cũng là owner repo), 16/10/2026 (trong thread)
- Spec liên quan: [Spec 087](../specs/087-template-definitions-and-spaces.md); thay mục "Một cấp" của
  [ADR 009 §2](009-platform-first-scope-reset.md); liên quan [ADR 011](011-tool-platform-and-connector-framework.md)
  (D3 credential) và [ADR 010](010-knowledge-retrieval-strategies.md) (corpus theo Template)

## Bối cảnh

- [ADR 009 §2](009-platform-first-scope-reset.md) chọn "Một cấp": mỗi Template thuộc đúng một org (`org_id`); tái sử dụng cho
  org khác bằng cách copy (export/import thành version mới). ADR đó đã cân nhắc "Blueprint + profile (2 cấp)" và không chọn.
- Code hiện tại theo đúng quyết định đó:
  - `template_versions` và `template_current` lấy `org_id` làm khóa (`backend/persistence/schema.py:132-163`).
  - Nội dung Template chứa giá trị riêng của nơi dùng: `org_id`, resource `org:<org_id>`, id thư mục Drive dạng `env:` đọc
    từ môi trường của deployment (dùng chung cho mọi org trên deployment đó).
  - Mỗi người và mỗi agent chỉ ở một org: `principals` có khóa `principal_id`; `google_identities` có `UNIQUE(email)`.
  - Kết nối Google gắn theo org (`tools/mcp_google/oauth.py:121-126`).
- **Yêu cầu mới (owner, 16/10/2026):** một trường đại học dùng một Template (ví dụ IT101) cho nhiều giảng viên, mỗi giảng
  viên một space riêng. Các space giống nhau về agent, role, skill; chỉ khác thư mục Drive và người. Owner đã chốt:
  - Space là org thật, có `org_id` riêng. Hai cấp: trường, rồi space của giảng viên.
  - Chỉ admin trường mở space và thêm, bớt người. Giảng viên giữ role tương đương `quan-ly-doi-xe` của GSM, không sửa cấu
    hình; muốn đổi thì gửi ticket.
  - Space ghim một version Template; admin nâng version một cách chủ động.
  - Admin trường quản lý space và xem số tổng, không đọc dữ liệu không phải cấu hình trong space.
  - Mỗi người đăng nhập Google một lần cho mọi space của mình. Template giữ quyền dùng tool; kết nối chỉ giữ tài khoản.
  - Demo vẫn là GSM, chuyển sang kiến trúc mới; không dựng Template trường đại học.
- Với "Một cấp", mỗi space là một bản copy Template và mỗi lần sửa IT101 phải sửa lại từng bản copy. Copy sang org khác còn
  vướng id agent toàn cục (`PrincipalConflict`, `backend/template/store.py:204-208`) và thư mục Drive dùng chung theo
  deployment.
- Owner cũng chốt (16/10/2026): làm Spec 087 giai đoạn 1 và 2 trước, thư viện để sau; admin trường không được tự thêm mình
  vào space (hàng rào cứng).

## Phương án

Các phương án dưới đây lấy từ ghi chú nghiên cứu của thread "Template architecture" (16/10/2026). Nguồn cho B đã được mở
lại và trích trong [Spec 087 §Nguồn tham khảo ngành](../specs/087-template-definitions-and-spaces.md#nguồn-tham-khảo-ngành);
ví dụ ngành cho A và C (Backstage, Notion, Dify, Power Platform solution layers, ServiceNow) chỉ mới đọc qua trích đoạn tìm
kiếm. Cột "Kết quả" ghi điều owner đã chốt khi trả lời câu hỏi thiết kế; phần nhận xét là lập luận của tác giả để review,
không phải benchmark.

| Phương án | Mô tả | Kết quả |
| --- | --- | --- |
| A. Giữ "Một cấp", copy khi dùng | Như hiện nay và như PR #200 (Spec 071 tạo Template = tạo org, Spec 073 clone). Giống Backstage, Notion, Dify: đơn giản, nhưng các bản copy trôi xa nhau và không có đường nâng version. | Không chọn: sửa IT101 phải sửa từng space |
| B. Định nghĩa có version + org con ghim version | Template là định nghĩa thuộc org gốc, không có `org_id`, khai slot. Org con ghim `Template@version` và giá trị slot; platform dựng ra Template hiệu lực đúng định dạng hiện nay. Giống Terraform module, Helm chart + values, Power Platform environment variables. | **Chọn** |
| C. Gói + lớp override cục bộ | Như B, thêm một lớp sửa riêng trong từng org con luôn thắng khi nâng (Power Platform unmanaged layer, ServiceNow). Linh hoạt hơn, nhưng phải tự xử lý xung đột và trôi cấu hình. | Không chọn: owner chốt giảng viên không sửa cấu hình, đổi gì thì gửi ticket |
| D. Một org, chia space bằng cột trong bảng | Giữ một org cho cả trường, thêm cột `space` vào dữ liệu runtime. | Không chọn: owner chốt space là org thật; 66/69 bảng đã có `org_id`, nên org con tận dụng được cách ly sẵn có |

## Quyết định

Chọn phương án **B**.

1. **Template là định nghĩa thuộc org gốc.** Định nghĩa có version bất biến, không có `org_id`. Giá trị riêng của nơi dùng là
   **slot** (`slot:NAME`, kiểu `drive_folder`/`drive_file`/`text`); resource của chính org viết là `org:self`. Chỉ org sở hữu
   sửa được định nghĩa.
2. **Hai cấp org.** Org gốc không có cha. Org con có đúng một cha là org gốc, có `org_id` riêng, ghim một
   `Template@version` do cha sở hữu kèm giá trị slot. Org con không có Template riêng và không có override cục bộ. Version chỉ
   đổi khi admin org cha nâng. Org gốc dùng Template của chính nó (như GSM) là trường hợp đặc biệt: tự ghim, và sửa xong được
   dựng lại ngay.
3. **Runtime đọc bản dựng.** Platform dựng (render) định nghĩa + giá trị slot thành một Template version bình thường trong
   `template_versions` của org đích. Policy, run pinning (migration 0007), routine, corpus và gateway giữ nguyên cách đọc.
   Thiếu slot bắt buộc thì không ghi gì (fail closed).
4. **Danh tính nhiều org.** `principals` dùng khóa `(org_id, principal_id)`. Thành viên org con luôn là thành viên org gốc;
   danh tính Google chỉ ghi ở org gốc, một dòng cho mỗi người.
5. **Kết nối nằm ở org gốc.** Mọi lời gọi MCP từ org con gửi org gốc làm org kết nối. Tài khoản org đăng nhập một lần cho
   cả trường; mỗi người đăng nhập tài khoản cá nhân một lần cho mọi space. Cách ly giữa các space dựa vào phạm vi thư mục
   (`connector_scopes` của bản dựng giao với `allowed_folders` của binding) mà admin điền qua slot.
6. **Admin org cha không là thành viên org con.** Admin quản lý space bằng quyền `space.manage` trên org cha và chỉ thấy
   số đếm. Hàng rào cứng: người giữ `space.manage` không được thêm vào org con, kể cả tự thêm mình. Nội dung của org con chỉ sang org cha qua ticket, kèm trích đoạn do người gửi tự chọn.
7. **Thư viện có version** (skill, artifact dựng sẵn) thuộc org gốc; Template ghim từng `item@version`, không có "latest".

**Không quyết định ở ADR này:**
- thứ tự giai đoạn (thuộc Spec 087 §13);
- màn Thư viện và tạo Template bằng UI (Scope §6);
- nhiều hơn hai cấp;
- chia sẻ Template hoặc thư viện giữa hai org gốc (vẫn bằng export/import);
- dùng chung byte blob giữa các org;
- kho blob S3/MinIO.

## Lý do và hệ quả

**Lý do do owner xác nhận (16/10/2026):** một Template cho nhiều space; space là org thật; ghim version và nâng chủ động;
không sửa cục bộ; admin không đọc nội dung space và không tự vào được space; đăng nhập một lần; Template giữ quyền, kết nối
giữ tài khoản.

**Lập luận của tác giả để review:**

- **Ít đụng runtime.** Bản dựng đúng định dạng hiện nay, nên phần thay đổi dồn vào tầng store, render, danh tính và gateway.
  Các module đọc Template không đổi.
- **Version của org con đi sau.** Đây là đánh đổi của mọi mô hình ghim version (Terraform): org con không tự nhận bản sửa.
  Màn Spaces hiện version mới nhất cạnh version đang ghim để admin thấy.
- **Rủi ro: phạm vi thư mục là hàng rào duy nhất giữa các space.** Một token org đọc được mọi thư mục mà tài khoản trường
  đọc được. Slack Enterprise Grid không có tiền lệ cho kết nối dùng chung từ org: mỗi thành viên tự kết nối trong từng
  workspace. Giảm rủi ro: slot do admin điền, giảng viên không sửa được; acceptance của Spec 087 kiểm tool của space A gọi
  vào thư mục của space B bị từ chối.
- **Rủi ro: khóa ghép `principals` đụng nhiều truy vấn.** Bỏ sót một chỗ lọc `org_id` là lộ hoặc ghi nhầm sang org khác.
  Review PR #200 đã liệt kê các chỗ lỗi; Spec 087 §7 đưa chúng thành acceptance.
- **Ticket của org con lưu ở org cha** (`tickets.source_org_id`). Đây là ngoại lệ có chủ ý cho quy ước "dữ liệu nằm ở org
  nơi nó được tạo", vì org con không có ai giữ `ticket.manage`.
- **Dung lượng blob tăng theo số space,** vì render copy byte sang org con. Dedup để sau.
- **Định dạng Template đổi** (`format_version: 3`). Mọi Template trong repo đổi cùng lúc. Thư mục định dạng 2 bị từ chối
  kèm cách đổi. Dữ liệu cũ trong DB chuyển bằng migration, không bắt seed lại.
- **Nhất quán với ADR 011 D3.** Credential vẫn là `env:` một bộ mỗi deployment, nằm trong danh mục connector. Binding không
  chép `auth_ref` vào Template nữa.
- **Nhất quán với ADR 010.** Corpus vẫn khai trong Template, quyền vẫn theo corpus. Thư mục nguồn của corpus thành slot.

**Ảnh hưởng module và contract** (chi tiết trong Spec 087):
- bảng mới `orgs`, `template_defs`, `template_def_blobs`, sau đó `library_items`, `library_blobs`;
- khóa ghép `principals`;
- `tickets.source_org_id`;
- route `/admin/spaces/*`;
- action `space.manage`;
- lỗi `409 template_managed_by_parent`, `422 slot_missing`, `422 slot_invalid`;
- header org gửi cho MCP là org gốc.

**Kiểm chứng:** theo acceptance và verification của Spec 087. Chưa chạy gì; ADR này chỉ ghi quyết định.

## Quan hệ với quyết định khác

- **Thay mục "Một cấp" của [ADR 009 §2](009-platform-first-scope-reset.md).** Các mục khác của ADR 009 §2 giữ nguyên:
  khai báo role chứ không cấp quyền cho người cụ thể, DB là nguồn sự thật sau lần seed đầu, Template không chứa code hay
  credential. Đã đánh dấu mục đó là bị thay trong ADR 009 và cập nhật `docs/scope.md`,
  `docs/specs/009-platform-core.md`, `docs/domain-model.md` (16/10/2026).
- **Thay một phần PR #200:** Spec 071 (tạo Template = tạo org) và Spec 073 (clone) không lấy. Phần danh tính nhiều org của
  Spec 072 được đưa vào Spec 087 §7, kèm các bản sửa.
- **Phụ thuộc** [Spec 084](../specs/084-artifact-naming.md) (đã merge): dùng tên artifact.
