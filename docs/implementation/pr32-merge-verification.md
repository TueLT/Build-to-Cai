# Tích hợp PR #32 — 22/09/2026

> **Legacy / tham khảo GSM v0.** Tài liệu này mô tả flow giai đoạn GSM v0 (trước Spec 009). Nội dung GSM (agent, policy, fixture trong `configs/`, headline, handoff HR, luật T10, đường cấu hình file-based) đã bị gỡ khỏi `main` ở Spec 009 Phase F và còn ở nhánh `legacy/full-scope`. Tên file, lệnh và ID nêu dưới đây có thể không còn tồn tại. Cơ chế hiện hành: [platform-core.md](platform-core.md).

Phạm vi: F03 task list/status, investigation task từ delegation; Google Sheets/Drive adapter và ingestion; giữ các thao tác hero flow đã có trên main.

- Khôi phục RoutinePanel thật và run tree trong conversation: trạng thái, child run, phiên bản config và nút approval. Giữ giao diện mới của team.
- Task list theo trang; response tải thêm cũ không được nhập vào dữ liệu sau khi đổi identity/reload. Notification mở task bằng ID dù task chưa nằm trong trang đang tải.
- Runner giữ default `fixture`; đồng bộ OpenAPI/types với contract Google. Google RAG kiểm corpus và từng `source.read` trước khi trả evidence; embedding sai số lượng/dimension không được ghi index.
- Dữ liệu tổng hợp tải lên Google vẫn mang `synthetic=true`, không biến thành số liệu thật chỉ vì dùng API thật.

## Khi triển khai

Chạy migration đến `0010` (gồm `0009` task index và `0010` pgvector KB), seed policy demo rồi khởi động lại API/worker. Seed registry không ghi đè config agent đã lưu; kiểm lại cấu hình thực tế trước rehearsal.

Google mode cần credentials, sheet/folder ID, corpus đã ingest và `CAI_GOOGLE_RAG_MIN_SIMILARITY` trong [-1, 1]. Ngưỡng này phải chọn theo retrieval eval; không có default được coi là đã duyệt. Fixture mode không cần biến này.

## Giới hạn

Tests adapter dùng stub, không chứng minh Google OAuth/Drive/Sheets/OpenAI hoạt động trên môi trường demo. Chưa xác minh lại ACL Drive lúc đọc; cAI policy hiện giới hạn corpus/source. Preview citation Google trên FE chưa nối tới nội dung nguồn. Rehearsal nguồn Google thật và chuẩn bị dataset vẫn cần thực hiện riêng.

## Kiểm chứng trước merge

- Backend full suite: 502 passed, 3 skipped, 1 lỗi assertion audit do SELECT không ORDER BY. Sửa assertion không phụ thuộc thứ tự; chạy lại toàn file audit: 3 passed.
- FE suite: 74 passed, 1 lỗi selector trùng heading trong test mới. Sửa chọn heading cấp 2; chạy lại toàn App tests: 11 passed. Test pagination bao gồm response cũ sau đổi identity.
- TypeScript/Vite build thành công; OpenAPI/types được sinh lại. Kiểm browser desktop bằng API stub: routine thật trên UI, mở conversation và nút approval hiện đúng, không lỗi JavaScript.
- Mobile 390px còn overflow do bố cục sidebar/inspector hiện có; chưa mở rộng PR này thành redesign responsive. Demo nên dùng desktop.
