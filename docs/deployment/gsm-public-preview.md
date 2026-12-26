# Link công khai cho bản GSM trên Render và Vercel

Phạm vi F34 và Spec 179. Bản trình diễn GSM trên Render dùng người và dữ liệu tổng hợp. Mở `/login` trên domain Production của Vercel, chọn **Quản trị showcase Green SM** hoặc một trong ba vai vận hành rồi bấm **Vào bằng người mẫu**.

- Entry point GSM trên Render chỉ cho phép bốn danh tính tổng hợp. Khách chọn người mẫu quản trị có thể sửa cấu hình của org GSM mẫu dùng chung. Bản demo tắt Google Sign-In và tự đăng ký tổ chức.
- Fleet DB chạy với dữ liệu đội xe tổng hợp trên Render. Connector Google Workspace dùng fixture mẫu.
- Trên Vercel, dùng Standard Protection để domain Production mở công khai và các URL triển khai Preview vẫn được bảo vệ.

Kiểm tra `/login` bằng cửa sổ riêng tư để xác nhận có bốn người mẫu. Chọn vai quản trị, xác nhận mở được trang Quản trị và có quyền sửa **Role & quyền**. Nếu cần quay lại bản API trước khi có danh sách giới hạn, bật lại All Deployments trên Vercel trước khi rollback.
