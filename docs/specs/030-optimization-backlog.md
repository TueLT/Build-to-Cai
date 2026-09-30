# SPEC 030 — Tối ưu: không chặn hội thoại (B1 + B3) và tăng tốc test

- Trạng thái: **Approved (phạm vi làm)** — 30/09/2026, Project Lead yêu cầu làm ngay. Phạm vi làm: **B1** (hủy request đang chờ), **B3** (tin mới là câu trả lời khi run đang chờ `input` của chính người gửi), **tốc độ test** (`--durations`, `pytest-xdist` một DB mỗi worker). B2, B4 và các mục "Khác" giữ là backlog.
- Làm sau Spec 029 (cùng sửa khung soạn tin/hội thoại trên web).
- Triển khai (phần đã làm): `docs/implementation/platform-core.md` §27.

## Phạm vi làm (chi tiết)

- **B1:** nút "Hủy yêu cầu đang chờ" cho requester (và người có quyền hủy task) khi request active đang `waiting_human`: hủy cả cây run (run con, approval đang chờ → `cancelled`/`expired` có lý do), giải phóng slot, audit + event; request `queued` sau đó chạy. Route mới qua `PlatformServices.authorize` + `route_authorization.py`.
- **B3:** khi request active đang chờ `input` và người gửi tin là người được hỏi, khung soạn đổi nhãn "Trả lời câu hỏi của agent" và gửi qua API reply hiện có (đúng `wait_id`/`wait_revision`); người khác gửi tin thì vẫn xếp hàng như cũ. Không áp dụng cho `approval`.
- **Tốc độ test:** thêm `pytest --durations` vào hướng dẫn; `pytest-xdist` cho `test:api` và `test:db` với một DB mỗi worker (`cai_test_gw0`…, tạo/migrate trong conftest), mặc định số worker hợp lý với máy dev; đo trước/sau và ghi kết quả vào spec.

## B. Không chặn hội thoại khi request đang chờ người

Hiện tại: mỗi hội thoại tối đa một request active; request đang chờ duyệt/trả lời vẫn active (`worker.py` chỉ giải phóng khi succeeded/failed/cancelled), nên tin nhắn mới trong hội thoại chờ tới khi người dùng xử lý hoặc approval hết hạn (`CAI_APPROVAL_TTL_HOURS`, 24 giờ). Spec 029 chỉ hiện lý do.

| Hướng | Cách làm | Lợi | Rủi ro / việc phải chốt |
| --- | --- | --- | --- |
| B1. Hủy request đang chờ | Nút "Hủy yêu cầu đang chờ": hủy cả cây run, đóng phiếu, giải phóng slot | Đơn giản, giữ quy tắc hiện tại | Mất phần việc dở; người dùng phải chủ động |
| B2. Tạm gác run đang chờ | Request chờ người → `parked`, nhả slot; duyệt/trả lời xong thì resume khi slot rảnh | Không bao giờ chặn câu hỏi mới | Câu trả lời xen kẽ (UI phải gắn câu trả lời với câu hỏi); lịch sử của turn bị gác; phương án duyệt muộn dựa trên dữ liệu cũ phải kiểm lại trước khi thực thi; hai turn có thể sinh effect mâu thuẫn |
| B3. Tin mới là câu trả lời | Run đang chờ `input` của chính người gửi → tin trong khung soạn thành reply (API reply đã có) | Tự nhiên như chat | Chỉ hợp với `input`; với `approval` không phân biệt được tin là góp ý hay câu hỏi mới |
| B4. Tự mở hội thoại mới | Tin gửi khi đang chờ → hội thoại mới có link | Không chặn, lịch sử sạch | Hội thoại rời rạc, mất ngữ cảnh |

Đề xuất khi làm: B1 + B3 (chỉ `input`) trước; B2 chỉ khi dữ liệu sử dụng cho thấy cần. Quy tắc bị ảnh hưởng: reply resume đúng run/wait; lịch sử chỉ gồm lượt đã xong trong cùng hội thoại; approval thuộc coordinator con, root chờ con.

Liên quan: A01 tự xin duyệt bước (2/3 lần chạy thật) là nguyên nhân chính của việc chờ — sửa trong prompt Template trước.

## Tốc độ test

Số đo 30/09/2026: `test:api` ~1 phút 47 giây (~1.200 test), `test:db` ~6 phút (~400 test), cả bộ trước merge ~12–15 phút.

| Hướng | Ước lượng | Việc |
| --- | --- | --- |
| Đo `pytest --durations=30` | Biết chỗ chậm | Rất nhỏ |
| `pytest-xdist` + một DB mỗi worker (`cai_test_gw0`…) | `test:db` nhanh hơn ~3–4 lần | conftest tạo DB theo worker |
| Seed Template một lần, clone DB (`CREATE DATABASE … TEMPLATE`) | Nếu seed là nút thắt | Fixture mới |

### Kết quả sau khi làm (`pytest-xdist`, `--dist loadfile`)

Máy dev AMD Ryzen 7 7735HS (16 luồng), PostgreSQL compose local; đo cùng một worktree trước và sau khi bật xdist, khi máy còn chạy các tiến trình khác. Thời gian là tổng thời gian lệnh (kể cả khởi động `uv`), trong ngoặc là thời gian pytest báo.

| Bộ | Trước (1 process) | Sau | Ghi chú |
| --- | --- | --- | --- |
| `test:api` (unit, 1.212 test) | 178 giây (163 giây) | 64 giây (60 giây), `-n auto` = 8 worker | 4 worker: 61 giây; 16 worker chậm hơn (71 giây) vì chi phí khởi động mỗi worker |
| `test:db` (integration, 442 test) | 598 giây (584 giây) | 156 giây (151 giây), `-n auto` = 4 worker | Mỗi worker một DB `<db>_gw<n>`; đỉnh ~31 kết nối PostgreSQL. 6 worker: 118 giây (`PYTEST_XDIST_AUTO_NUM_WORKERS=6`) |

- Mặc định `-n auto` lấy theo số CPU, tối đa 8 (unit) và 4 (integration, giữ số kết nối DB thấp vì PostgreSQL local dùng chung với môi trường dev, `max_connections` mặc định 100). `-n 0` chạy một process như trước.
- Bật xdist làm lộ bốn chỗ phụ thuộc thứ tự/thời gian đã sửa: test downgrade migration bị chặn bởi request `failed` do file test khác để lại (`test_migrations.py`, nay dùng database riêng `<db>_migrations` dựng mới mỗi phiên), ID tham số test XLSX đổi theo giờ tạo zip (`test_file_upload.py`, giờ cố định), test đếm task của người nhận trên DB dùng chung (`test_effect_routing.py`, đếm trước/sau), test delta stream phát từ trước khi stream kịp đăng ký nhận (`test_stream.py`, chờ stream đăng ký; lỗi này cũng xuất hiện khi chạy một process lúc đo trước).
- Test chậm nhất (`--durations=30`): integration là các flow đầy đủ (tranh luận 3 vòng ~19 giây, connector bật/tắt ~17 giây, Template end-to-end ~16 giây); unit là kiểm contract export (~10 giây). Chưa làm hướng seed Template một lần + clone DB.

## Khác

- Worker đa luồng/đa máy (sau Spec 029).
- Metric tất định chạy code Template (`run_metric`) — cần backend sandbox do platform điều khiển (Spec 024 đã loại khỏi phạm vi).
