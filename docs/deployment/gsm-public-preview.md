# Link công khai cho bản GSM trên Render và Vercel

Phạm vi F34 và Spec 179. Bản trình diễn GSM trên Render dùng người và dữ liệu tổng hợp. Người xem vào domain Production của Vercel bằng URL thường rồi chọn một trong ba vai trò vận hành. Các bản dùng đăng nhập mẫu không giới hạn vẫn áp dụng quy trình preview riêng tư.

- Entry point GSM trên Render giới hạn danh sách người mẫu dùng được ngay tại API. Ba vai trò mẫu dùng chung trạng thái demo giữa các trình duyệt. Quản trị viên dùng phiên đăng nhập Google đã được cấp quyền. Bản demo tắt tự đăng ký tổ chức.
- Fleet DB vẫn chạy với dữ liệu đội xe tổng hợp trên Render. Connector Google Workspace chỉ dùng fixture mẫu trên topology này. Đăng nhập Google của cAI là luồng riêng.
- Trên Vercel, dùng Standard Protection để domain Production mở công khai và các URL triển khai Preview vẫn được bảo vệ.
- Đặt build variable `VITE_CAI_GOOGLE_PERSONA_LABEL=Quản trị showcase Green SM` trên Vercel để hiện lối đăng nhập Google ngay trong bộ chọn người dùng mẫu. Danh sách danh tính mẫu do API cấp vẫn chỉ gồm ba vai trò vận hành.

Trước khi đổi bảo vệ trên Vercel, xác nhận bản API Render đã chạy đúng commit, endpoint người mẫu chỉ trả ba vai trò vận hành và danh tính quản trị mẫu bị từ chối. Sau đó mở `/login` trong trình duyệt riêng tư và chọn thử người mẫu. Nếu cần quay lại bản API trước thay đổi này, bật lại All Deployments trên Vercel trước khi rollback.
