# Rút quyền, ngừng dùng và xử lý sự cố

Hướng dẫn vận hành cho quản trị viên tổ chức và người vận hành nền tảng (Spec 113 §7, hàng north-star AV-10, AD-18). Mỗi
mục ghi cái gì cAI tự làm và cái gì người làm tay.

```mermaid
flowchart LR
    A[Người rời tổ chức] --> B[Gỡ ở Thành viên<br/>org gốc và từng space]
    B --> C[cAI: khóa tài khoản,<br/>thu hồi phiên, routine dừng]
    B --> D[Admin: giao lại việc,<br/>routine, kết nối cá nhân]
    E[Khách ngừng dùng] --> F[Xuất dữ liệu]
    F --> G[Lên lịch xóa<br/>ân hạn 14 ngày]
    G --> H[Job xóa: phiên, token connector,<br/>checkpoint, mọi bảng, file, org]
    I[Sự cố] --> J[Khoanh vùng<br/>audit, log]
    J --> K[Thu hồi<br/>phiên, khóa, token]
    K --> L[Ghi lại và sửa]
```

## 1. Một người rời tổ chức

Ai làm: người có `role.manage` ở org đó (thường là quản trị viên).

1. Mở **Thành viên › Danh bạ**, chọn người đó, **Gỡ**. Người đang giám sát agent hoặc còn người báo cáo cho mình thì phải
   đổi người giám sát/báo cáo trước (màn gỡ báo rõ).
2. Người đó có ở space nào thì gỡ ở từng space: mỗi space là một org riêng với danh bạ riêng (chuyển sang space bằng bộ chọn
   tổ chức rồi làm như bước 1).

cAI tự làm khi gỡ:

- Template version mới không còn người đó: mất mọi role và quyền ngay ở request kế tiếp.
- Tài khoản ở org bị khóa (`principals.status = disabled`): không đăng nhập vào org đó được nữa, kể cả bằng Google.
- Mọi phiên đăng nhập của người đó ở org bị thu hồi. Thêm lại người đó sau này không làm sống lại phiên cũ.
- Routine do người đó tạo không chạy nữa: mỗi lần tới giờ, cAI kiểm quyền của người tạo, thiếu quyền thì lần chạy ghi
  `failed`; gọi webhook của routine đó trả 409 `routine_not_runnable`.
- Audit `member.deleted`.

Quản trị viên làm tay:

- **Việc đang giao cho người đó:** mở **Công việc**, lọc theo người nhận, giao lại hoặc đóng.
- **Routine của người đó:** tạo lại dưới tên người khác nếu vẫn cần (routine cũ giữ lịch sử, không tự chạy).
- **Tài khoản Google/Meta cá nhân người đó đã kết nối:** token nằm ở server connector và không dùng được nữa vì tài khoản
  ở cAI đã bị khóa. Muốn thu hồi hẳn, người đó gỡ quyền của ứng dụng ở tài khoản của họ (Google: Tài khoản › Bảo mật › Ứng
  dụng bên thứ ba; Meta: Cài đặt › Doanh nghiệp tích hợp).
- **Tài khoản dùng chung của tổ chức** (Google Workspace, Meta Business) mà người đó biết mật khẩu: đổi mật khẩu ở dịch vụ
  đó, rồi kết nối lại ở **Cài đặt › Kết nối** nếu cAI báo mất kết nối.

## 2. Khách ngừng dùng cAI (xóa tổ chức)

Ai làm: chủ org gốc (`role.manage` ở org gốc), ở **Cài đặt › Dữ liệu**.

1. **Xuất dữ liệu** trước nếu cần giữ: thẻ "Xuất dữ liệu của tổ chức" tạo file zip của org gốc và mọi space, tải được trong
   7 ngày.
2. **Xóa tổ chức…**, gõ đúng tên tổ chức, **Lên lịch xóa**. Mọi thành viên (org gốc và mọi space) nhận thông báo. Tổ chức
   vẫn chạy bình thường trong 14 ngày (`CAI_ORG_DELETION_GRACE_DAYS`); trong thời gian đó chủ org hủy được bằng **Hủy lịch
   xóa**.
3. Hết ân hạn, job xóa của worker (thread `cai-org-deletions`) làm theo thứ tự, làm lại được nếu chết giữa chừng:
   đăng xuất và khóa mọi người, thu hồi token connector của từng org, xóa checkpoint, xóa mọi dòng của tenant ở mọi bảng
   (kể cả audit), xóa mọi file trong kho blob, xóa các org. Chỉ còn bản ghi `org_deletions` (id org, ngày, số lượng, không
   có id người) và sổ chi phí model theo giờ.

Những gì còn lại ở ngoài cAI (email đã gửi, bài đăng, file Drive, chiến dịch quảng cáo agent đã tạo khi được duyệt) nằm
trong tài khoản của khách ở các dịch vụ đó; khách tự xóa ở đó.

### Lệnh của người vận hành

Khi khách không còn đăng nhập được và gửi yêu cầu qua hỗ trợ, hoặc job gặp lỗi (từ thư mục gốc của repo, cần
`CAI_ADMIN_DATABASE_URL` hoặc `CAI_DATABASE_URL` trong `.env`):

| Lệnh | Khi nào |
|---|---|
| `npm run org:deletion -- list` | Xem lịch đang chờ, đang xóa, lịch lỗi, tổ chức còn chờ thu hồi token connector |
| `npm run org:deletion -- schedule --org <org gốc> --confirm-name "<tên>"` | Khách yêu cầu xóa qua hỗ trợ |
| `npm run org:deletion -- expedite --org <org gốc>` | Khách yêu cầu (bằng văn bản) xóa ngay, không chờ hết ân hạn |
| `npm run org:deletion -- cancel --org <org gốc>` | Khách đổi ý trong ân hạn |
| `npm run org:deletion -- retry --org <org gốc>` | Lịch báo `purge_failed` (hết 5 lượt thử) sau khi đã sửa nguyên nhân |

Lỗi của job nằm trong log của worker (logger `cai.org_deletion`). Server connector lỗi không chặn việc xóa: cAI ghi lỗi
theo từng server và thử lại thu hồi token sau 1, 2, 4… giờ (tối đa 24 giờ một lần, 10 lần), rồi ghi log lỗi để xử lý tay.

## 3. Sự cố bảo mật

Ví dụ: một tài khoản bị chiếm, khóa API lộ, agent làm việc không được duyệt, nghi dữ liệu của tổ chức này lộ sang tổ chức
khác.

1. **Khoanh vùng.** Tổ chức nào, người nào, từ lúc nào. **Quản trị › Audit** lọc theo người, hành động và khoảng thời gian,
   rồi **Xuất** CSV/JSONL để giữ lại bằng chứng. Log của API/worker (CloudWatch ở AWS) ghi id kỹ thuật, không có nội dung tin
   nhắn hay secret.
2. **Thu hồi ngay.**
   - Tài khoản bị chiếm: gỡ người đó (mục 1) hoặc người đó vào **Cài đặt › Phiên đăng nhập › Đăng xuất các thiết bị khác**.
   - Khóa API riêng của tổ chức lộ: xóa ở **Cài đặt › Nhà cung cấp model**, thu hồi khóa ở trang của nhà cung cấp, nhập khóa
     mới.
   - Khóa webhook của routine lộ: đổi khóa ở routine đó (khóa cũ hết hiệu lực ngay).
   - Token connector nghi lộ: ngắt kết nối ở **Cài đặt › Kết nối**, gỡ quyền ở tài khoản Google/Meta, kết nối lại.
   - Secret của nền tảng lộ (khóa model của nền tảng, khóa KMS, mật khẩu DB): người vận hành thay trong kho secret (Spec 101)
     rồi khởi động lại API và worker.
3. **Chặn tái diễn.** Agent làm sai: tắt agent ở trang agent, hoặc đổi chế độ duyệt về duyệt tay ở **Cài đặt › Chế độ duyệt**.
   Nghi lộ chéo tổ chức: chạy `npm run test:db -- -k "rls or cross_org"` trên bản đang chạy và báo nhóm phát triển.
4. **Ghi lại.** Dòng thời gian, phạm vi ảnh hưởng, đã thu hồi gì, sửa gì; báo cho người bị ảnh hưởng trong tổ chức.
