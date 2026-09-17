# Quy trình đóng góp

> Bản nháp ghi lại quy tắc đã được người dùng xác nhận; chờ duyệt tài liệu. Các quy tắc áp dụng như nhau cho người lập trình và AI coding agent.

## Branch và PR

Dùng branch ngắn hạn cho từng task, tạo PR vào `main`; không push trực tiếp vào `main`. Mỗi PR cần **cả Tech Lead/Project Lead và một team lead** phê duyệt. Hai approval không thay thế cho kiểm thử.

Trước khi làm, xác định mục tiêu, phạm vi, acceptance criteria và dependency của task. Thay đổi lớn dùng [spec](docs/specs/template.md); lỗi nhỏ có thể mô tả đủ trong issue. Không tự mở rộng scope, đổi framework hoặc sửa contract ngoài phạm vi được giao; đưa phần phát sinh ra review.

Trong PR, ghi thay đổi hành vi, liên kết task/spec, cách kiểm chứng và phần chưa kiểm chứng. Khi ảnh hưởng module khác, làm rõ thay đổi contract và khả năng tương thích; không chỉ thông báo sau khi merge.

## Điều kiện hoàn thành đã xác nhận

- Đạt acceptance criteria của task.
- Các test/check liên quan chạy thành công.
- Đã được cả Project Lead và team lead review, phê duyệt.
- Tài liệu bị ảnh hưởng đã được cập nhật.

Không coi việc sinh code, chạy lint hoặc có screenshot là bằng chứng đủ cho toàn bộ flow. Trách nhiệm kiểm thử theo [Testing](docs/testing.md).

## Duyệt tài liệu và quyết định

Project Lead phê duyệt tất cả tài liệu trước khi chúng trở thành nguồn chính thức. Tài liệu mới không tự thay thế tài liệu cũ chỉ vì mới hơn. Ghi trạng thái, người duyệt và liên kết thay thế theo [quy trình review tài liệu](docs/document-review.md).

Thay đổi quyết định kỹ thuật quan trọng cần ADR; không biến lựa chọn của AI agent thành quyết định Accepted. Xem [ADR index](docs/decisions/README.md).

## Thực thi trên GitHub — chưa cấu hình

Quy tắc ở trên đã được thống nhất, nhưng branch protection, reviewer mapping và required checks chưa được cấu hình trong PR này.

Hai required approvals chỉ bảo đảm số lượng; `CODEOWNERS` với nhiều owner trên cùng một dòng không yêu cầu tất cả cùng duyệt. Cần kiểm tra cơ chế phù hợp để bảo đảm đúng hai vai trò đã thống nhất. Không tạo CI giả luôn báo thành công. [GitHub: CODEOWNERS](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-code-owners)

GitHub không cho tác giả tự approve PR của mình. Trường hợp Project Lead hoặc team lead là tác giả cần thống nhất người review thay thế; tài liệu này không tự đặt ngoại lệ. [GitHub: review PR](https://docs.github.com/en/pull-requests/how-tos/review-pull-requests/reviewing-proposed-changes-in-a-pull-request)

Tên branch, chiến lược merge, danh sách reviewer và cách xử lý PR chạm nhiều nhóm sẽ được thống nhất khi cấu hình repo.
