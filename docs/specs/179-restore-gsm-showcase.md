# SPEC 179 — Khôi phục Template GSM showcase trên platform hiện tại

- Trạng thái: **Đã triển khai, chờ full suite/browser pass** — owner yêu cầu khôi phục GSM để làm ví dụ trình bày.
- Mã phạm vi: bước 4, Template nghiệp vụ mẫu.
- Owner: Project Lead.
- Dependency: Spec 162, 165, 175, 176, 177 và 178; connector MCP và runtime Template hiện hành.

## Mục tiêu

Khôi phục Green SM Fleet Intelligence thành một Template showcase chạy được trên platform hiện tại. Người xem có thể đăng
nhập bằng người mẫu tổng hợp, giao câu hỏi điều hành đội xe cho A01, thấy A01 phối hợp các agent chuyên môn và nhận kết quả
từ dữ liệu đội xe tổng hợp qua connector MCP thật.

GSM là một cấu hình domain độc lập. Core không chứa nhánh, ID hay quy tắc riêng của GSM. `starter` vẫn là Template mặc
định của tổ chức mới và `npm run dev:all` không tự seed GSM.

## Phạm vi được phép

- `templates/green_sm_fleet/`
- `tools/fleet_db/`, `tools/mcp_fleet_db/`
- fixture tổng hợp GSM trong `tools/mcp_google/fixtures/drive.json` để có đường lui offline; không đổi contract connector Google
- cấu hình local dành cho danh mục connector, người mẫu, slot và space GSM
- script npm riêng để dựng dữ liệu, chạy connector, seed và mở showcase
- test Template, connector và hành trình showcase
- tài liệu phát triển, hướng dẫn demo và registry biến deployment cần cho connector
- `package.json`, `.env.example`, `backend/env_registry.py` cho lệnh showcase và biến connector trung tính

Không đổi contract API, schema database platform, authorization core hoặc hành vi của Template `starter`.

## Thiết kế

1. Port nội dung GSM trước Spec 178 lên schema Template hiện hành.
2. Dùng model ref chung hiện hành theo lớp coordinator, specialist và admin assistant.
3. Tháo binding kho tri thức legacy. Agent đọc tài liệu trực tiếp bằng Google Drive và skill bản đồ tài liệu theo Spec 176.
4. Khôi phục `fleet-db` dưới dạng MCP connector chỉ đọc trên dữ liệu tổng hợp. Connector nằm trong danh mục deployment,
   được xác thực bằng bearer token và không chứa credential trong repo.
5. Dữ liệu người, xe, điểm, KPI và tài liệu demo đều là dữ liệu tổng hợp.
6. Dùng lệnh showcase riêng để dựng DB, chạy MCP, seed org gốc và mở space. Luồng local mặc định không đổi.

## Tiêu chí chấp nhận

1. Template và danh mục library nạp, validate và seed được bằng loader hiện tại.
2. MCP `fleet-db` dựng được DB tổng hợp, công bố manifest và trả được chỉ số mẫu.
3. Người mẫu GSM hiện ở màn đăng nhập sau khi seed. Người quản lý mở được space và chạy A01.
4. Một hành trình trình duyệt gửi câu hỏi đội xe, worker gọi model thật, A01 hoặc agent chuyên môn gọi `fleet-db` và trả kết
   quả có nguồn.
5. Build, Vitest, pytest unit và DB, Playwright E2E, journey và eval xanh trước merge theo cổng hiện hành.
6. `test_core_isolation` xanh. Không có logic GSM trong `backend/` ngoài test và registry deployment trung tính.
7. Cấu hình local có hai đường rõ ràng: 10 slot `env:GSM_DRIVE_*` cho Drive thật và file slot fake khớp đủ 10 thư mục fixture.
8. Preflight trước demo kiểm tra web/API, Google MCP, Fleet MCP, 10 slot, Fleet DB và trạng thái account/consent Google mà không in
   secret hay ID Drive.

## Hạn chế

- Google Drive là phần tùy chọn của showcase. Luồng số liệu đội xe phải chạy được khi chưa kết nối Google.
- Dữ liệu tổng hợp chứng minh flow của platform, không chứng minh số liệu vận hành thật.
- Template showcase không được chọn mặc định khi tự đăng ký tổ chức.
