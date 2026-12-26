# Link công khai cho bản GSM trên Render và Vercel

Phạm vi F34 và Spec 179. Bản trình diễn GSM trên Render dùng người và dữ liệu tổng hợp. Người xem vào domain Production của Vercel bằng URL thường rồi chọn một trong ba vai trò vận hành. Các bản dùng đăng nhập mẫu không giới hạn vẫn áp dụng quy trình preview riêng tư.

- Entry point GSM trên Render giới hạn danh sách người mẫu dùng được ngay tại API. Ba vai trò vận hành dùng chung trạng thái demo giữa các trình duyệt. Bản demo tắt tự đăng ký tổ chức.
- Fleet DB vẫn chạy với dữ liệu đội xe tổng hợp trên Render. Connector Google Workspace chỉ dùng fixture mẫu trên topology này. Đăng nhập Google của cAI là luồng riêng.
- Trên Vercel, dùng Standard Protection để domain Production mở công khai và các URL triển khai Preview vẫn được bảo vệ.
- Render Blueprint sinh `CAI_GSM_DEMO_ACCESS_TOKEN`. Với service đã tạo mà chưa có biến, cập nhật Blueprint hoặc đặt mã ngẫu nhiên ít nhất 32 ký tự trong Environment của Render.
- Chủ showcase mở `https://<project>.vercel.app/login#demo-access=<mã-đã-URL-encode>`, chọn **Quản trị showcase Green SM** rồi bấm **Vào bằng người mẫu**. Trình duyệt giữ quyền truy cập qua cookie cho phiên hiện tại. Chỉ gửi link cho người được phép quản trị demo. Đổi mã trên Render để thu hồi link và cookie cũ.

Kiểm tra `/login` bằng cửa sổ riêng tư để xác nhận có ba vai vận hành và API từ chối danh tính quản trị mẫu. Mở link quản trị trong cùng cửa sổ, chọn người mẫu quản trị và xác nhận vào được trang Quản trị. Nếu cần quay lại bản API trước khi có danh sách giới hạn, bật lại All Deployments trên Vercel trước khi rollback.
