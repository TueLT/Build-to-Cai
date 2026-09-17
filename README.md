# cAI — Nền tảng cộng tác đa agent

> Bản nháp chờ Project Lead phê duyệt. Các lựa chọn đã xác nhận được phân biệt với đề xuất trong từng tài liệu. PR này chỉ bổ sung tài liệu, chưa triển khai ứng dụng.

cAI giúp các nhóm trong doanh nghiệp giao việc cho AI agent, phối hợp giữa coordinator và specialist, sử dụng dữ liệu được phép truy cập, yêu cầu con người phê duyệt và theo dõi kết quả cùng nguồn dẫn chứng. Người dùng có thể trò chuyện với một agent hoặc giao một công việc cho nhóm agent.

## Phạm vi và thứ tự triển khai

Final PoC hướng đến toàn bộ nền tảng với các tính năng được duyệt. Tuần đầu ưu tiên một hero flow end-to-end để review ở iteration đầu; đây là thứ tự triển khai, không phải cắt giảm phạm vi cuối cùng. Hero flow sẽ được lựa chọn riêng.

## Đọc từ đâu

| Nội dung | Tài liệu |
| --- | --- |
| Phạm vi tính năng và phần loại trừ | [Scope](docs/scope.md) |
| Trách nhiệm module và luồng chính | [Architecture](docs/architecture.md) |
| Trách nhiệm các nhóm | [Teams](docs/teams.md) |
| Branch, PR, review và điều kiện hoàn thành | [CONTRIBUTING](CONTRIBUTING.md) |
| Kiểm thử và evaluation | [Testing](docs/testing.md) |
| Quy ước cần thống nhất | [Conventions](docs/conventions.md) |
| Các quyết định kỹ thuật | [ADR](docs/decisions/README.md) |
| Mẫu mô tả công việc | [Spec template](docs/specs/template.md) |
| Trạng thái duyệt và xử lý tài liệu cũ | [Document review](docs/document-review.md) |

## Tech stack đã xác nhận

React cho FE; Python + FastAPI + Pydantic cho BE; LangGraph cho harness; PostgreSQL cho dữ liệu nền tảng; OpenAI cho model provider. FE sẽ đề xuất React tooling. Chưa chọn phiên bản thư viện, model cụ thể, embedding model hoặc vector storage.

## Chuẩn bị môi trường

Repo phải giữ private theo chính sách công ty. Thành viên cần được cấp quyền trước khi clone:

```shell
git clone https://github.com/HoangPhong210703/vsf-cAI-prj.git
cd vsf-cAI-prj
```

Repo hiện có tài liệu và folder scaffold cho toàn bộ platform. Xem [cấu trúc thư mục](docs/repository-layout.md). Các folder dùng `.gitkeep` để được lưu trong Git; chưa có application scaffold có thể chạy, dependency manifest, lockfile, migration hoặc CI. Vì vậy chưa có lệnh install, run, build hay test ứng dụng hợp lệ để công bố.

BE sẽ bổ sung lệnh cho backend khi tạo skeleton; FE bổ sung lệnh frontend sau khi đề xuất tooling được duyệt; DEVOPS bổ sung hướng dẫn môi trường và deployment. Chỉ ghi lệnh đã chạy kiểm chứng. Việc kiểm tra tài liệu không phải bằng chứng ứng dụng hoạt động.
