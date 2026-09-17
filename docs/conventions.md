# Quy ước làm việc

> Bản nháp. Chỉ các mục ghi “đã xác nhận” được xem là quyết định từ trao đổi; toàn bộ tài liệu vẫn chờ duyệt.

## Đã xác nhận

Tài liệu dùng tiếng Việt, giữ nguyên thuật ngữ kỹ thuật, API, identifier và tên công nghệ. Stack lõi: React, Python/FastAPI/Pydantic, LangGraph, PostgreSQL và OpenAI. FE dùng TypeScript + Vite + npm; BE dùng uv. Không thêm lint/formatter.

Branch ngắn hạn → PR → main; không direct push main. PR cần Project Lead và team lead approve. Xem CONTRIBUTING cho điều kiện hoàn thành.

## Đề xuất để duyệt

- Mỗi task có phạm vi rõ; tách thay đổi ngoài phạm vi sang task khác.
- Contract có một nguồn chính; client/type sinh từ nguồn đó khi phù hợp.
- Unit test nằm gần module; test liên module có vị trí riêng khi layout được chọn.
- Pin phiên bản dependency/model/config phục vụ tái lập và so sánh evaluation.
- Không commit secret, dữ liệu thật hoặc agent session log; dùng cấu hình mẫu không có credential khi biết các biến cần thiết.

## Chưa chọn

Frontend router/UI library; kiểu đặt tên branch/commit; merge strategy; evaluation framework cụ thể; model version. Layout và version thư viện khởi tạo nằm trong scaffold/lockfile để review, thay đổi qua PR.

Không coi ví dụ trong spec/template là lựa chọn thay cho nhóm. Không tạo file cấu hình cho công cụ chưa được duyệt chỉ để hoàn thiện hình thức repo.
