# ADR 025 — Scope Google Drive: `drive.file` + Google Picker mặc định, `drive.readonly` sau cờ

- Trạng thái: Accepted — quyết định theo ủy quyền thường trực của owner ngày 21/10/2026 ("Approve everything for me
  while executing the plan"; decided under the owner's standing approval of 21/10)
- Ngày soạn: 21/10/2026
- Decision owner: Project Lead
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, ủy quyền 21/10/2026
- Spec liên quan: [Spec 131](../specs/131-google-connector-standard.md); [Spec 130](../specs/130-connector-standard.md);
  [Spec 018](../specs/018-google-connector-org-oauth.md); [Spec 032](../specs/032-per-user-google-oauth.md);
  [ADR 024](024-connector-standard.md)
- Ghi chú sau quyết định: kết nối **cá nhân** (chế độ Của từng người) dùng hồ sơ `full` (`drive.readonly`) dù server có
  khóa Picker, theo [Spec 175](../specs/175-personal-or-shared-connectors.md) §7 (owner chọn); kết nối của tổ chức giữ mặc
  định dưới đây; `CAI_GOOGLE_DRIVE_SCOPE=picked` vẫn ép `picked` cho mọi kết nối.

## Bối cảnh

- Connector Google (`tools/mcp_google`) xin `drive.readonly` để tìm và đọc mọi file Drive của tài khoản (`drive_search`,
  `drive_read`, `drive_list` cho corpus và thư mục của Template), cộng `spreadsheets(.readonly)`, `calendar.readonly`,
  `calendar.events`, `drive.file`.
- `drive.readonly` là scope **restricted**. App bên ngoài dùng scope restricted và lưu/truyền dữ liệu qua server phải
  qua đánh giá bảo mật CASA, và phải đánh giá lại hằng năm. `drive.file` là scope **non-sensitive**, Google khuyên dùng
  cho đa số trường hợp. `spreadsheets` và `calendar.*` là scope sensitive: cần xác minh app nhưng không cần CASA.
- Use case chính (owner, 21/10/2026) là đội agent marketing cho doanh nghiệp nhỏ. Drive là kho tài liệu phụ (brief,
  bảng nội dung, tài liệu sản phẩm), không phải trọng tâm, nên chi phí CASA hằng năm khó biện minh.
- Có những trường hợp không cần xác minh: app chỉ người trong tổ chức Google Workspace của chủ project dùng (Internal),
  hoặc admin Workspace của khách hàng đưa app vào danh sách tin cậy.

Nguồn:

- Scope Drive và mức độ nhạy cảm: <https://developers.google.com/workspace/drive/api/guides/api-specific-auth>.
- Đánh giá bảo mật cho scope restricted (CASA, hằng năm): <https://support.google.com/cloud/answer/13465431>.
- Khi nào không cần xác minh (Internal, admin tin cậy, chế độ test): <https://support.google.com/cloud/answer/13464323>.
- Google Picker (web: `drive.file` hoặc scope khác; desktop/mobile: chỉ `drive.file`, có `allow_folder_selection`):
  <https://developers.google.com/workspace/drive/picker/guides/overview>,
  <https://developers.google.com/workspace/drive/picker/guides/desktop-mobile-picker>.
- Picker dùng token lấy ở trình duyệt bằng Google Identity Services (token client):
  <https://developers.google.com/identity/oauth2/web/guides/use-token-model>.
- Chưa có tài liệu chính thức nói thư mục chọn qua Picker có cấp quyền cho các file **có sẵn** bên trong hay không
  (tài liệu scope và Picker chỉ nói theo file; bài <https://www.agenticfabriq.com/blog/google-drive-agent-access> cũng
  ghi là chưa rõ và khuyên thử trên client thật).

## Phương án

| Phương án | Drive đọc được | Xác minh Google | Trải nghiệm |
| --- | --- | --- | --- |
| A. Giữ `drive.readonly` | mọi file | restricted: CASA hằng năm | tìm trong cả Drive |
| B. Chỉ `drive.file` + Picker | file người dùng chọn hoặc app tạo | non-sensitive | phải chọn file/thư mục cho cAI |
| C. B mặc định, A sau cờ deployment | như B; như A khi bật cờ | như B; deployment bật cờ tự lo (Internal, admin tin cậy, hoặc CASA) | như B; như A khi bật cờ |

## Quyết định

Chọn **C**.

1. **Hồ sơ scope** của server Google (`CAI_GOOGLE_DRIVE_SCOPE`):
   - `picked` (mặc định khi trang chọn file ở điểm 2 có mặt, Spec 131 phần 2; trước đó mặc định vẫn là `full` để không
     đổi hành vi khi chưa có cách chọn file): đọc `drive.file`, `spreadsheets.readonly`, `calendar.readonly`; ghi
     `spreadsheets`, `calendar.events` (`drive.file` đã có). "Có mặt" nghĩa là server chạy OAuth thật và có đủ
     `CAI_GOOGLE_PICKER_API_KEY` + `CAI_GOOGLE_PICKER_APP_ID`; đặt `CAI_GOOGLE_DRIVE_SCOPE` thì giá trị đặt luôn thắng
     (Spec 131 §4; quyết định theo sự chấp thuận chung của owner ngày 21/10).
   - `full`: như trước (`drive.readonly` thêm vào nhóm đọc). Chỉ bật khi deployment không cần CASA (app Internal, hoặc
     khách hàng là tổ chức Workspace mà admin đã tin cậy app) hoặc đã qua CASA.
2. **Chọn file cho cAI bằng Google Picker** do server Google phục vụ (`/oauth/google/picker`). Trang lấy access token
   **ở trình duyệt** bằng Google Identity Services (token client, `drive.file`, `login_hint` = email tài khoản), nên
   refresh/access token của server không bao giờ xuống trình duyệt. Quyền `drive.file` gắn với cặp (người dùng, OAuth
   client), nên file chọn ở trang này đọc được bằng token của server. Người dùng chọn file và thư mục (nhiều mục một
   lần).
3. **Thư mục:** sau khi chọn, server thử liệt kê con của từng thư mục. Thấy con thì ghi `contents: listed` (đọc cả
   thư mục được). Không thấy thì ghi `contents: picked_only`, và màn Kết nối nói rõ "chọn các file trong thư mục này".
   Tạo file mới **vào** thư mục đã chọn luôn được, vì `drive.file` cho phép file do app tạo. Kết quả thật trên tài
   khoản Google thật được ghi lại vào ADR này ở round 2 (owner action).
4. **Tài khoản đã kết nối trước** vẫn chạy: các scope cũ đã cấp vẫn nằm trong token, nên đọc như trước cho tới khi kết
   nối lại. Kết nối mới chỉ xin hồ sơ đang bật.
5. Lệnh ghi (Sheets, Calendar, tạo file) giữ nguyên cổng effect và người duyệt (ADR 017).

## Hệ quả

- Hồ sơ `picked`:
  - `drive_search` chỉ tìm trong file đã chọn hoặc do cAI tạo. Mô tả tool nói rõ điều này để model không kết luận
    "không có file".
  - Corpus và tài liệu của space dùng file đã chọn (`drive_file`). Thư mục chỉ dùng được khi `contents: listed`.
  - Thư mục làm slot của Template (nơi cAI ghi file) chạy bình thường.
- Đơn xác minh OAuth của owner chỉ còn scope sensitive. Không cần CASA, trừ khi sau này bật `full` cho app public.
- Thêm cấu hình: một API key cho Picker (giới hạn theo HTTP referrer và Picker API), số project (app id), và origin
  JavaScript của OAuth client gồm origin công khai của server Google. Những việc này ghi trong owner actions bước 6.
- `drive_search` mô tả giới hạn của `drive.file` ở mọi hồ sơ (kiểm drift lúc gọi chỉ xét `inputSchema` và
  `destructiveHint`, không xét mô tả: Spec 130 §9.5, `backend/integrations/mcp_gateway.py`).
- Thread bước 7 (Spec 163/164/047) dựa trên quyết định này: thư mục Drive của org đi qua danh sách đã chọn (tài sản
  của tài khoản, `GET /connectors/{id}/assets`), không gõ id tay.
