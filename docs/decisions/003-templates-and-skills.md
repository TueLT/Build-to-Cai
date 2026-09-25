# ADR 003 — Versioned template và skills

> **Superseded một phần 24/09/2026** bởi [ADR 009](009-platform-first-scope-reset.md): "team template" được thay bằng Template (profile của org/use case); skill và skill synthesis chuyển sang legacy. Ý versioning để eval xác định đúng cấu hình vẫn áp dụng cho Template. **Bổ sung 25/09/2026:** skill có sẵn quay lại dưới dạng skill trong Template ([ADR 009 — bổ sung 25/09](009-platform-first-scope-reset.md#bổ-sung-25092026--skill-thuộc-template)); synthesis vẫn legacy. Ranh giới ở cuối file (skill không cấp quyền) vẫn áp dụng.

- Trạng thái tài liệu: Proposed — chờ Project Lead duyệt
- Ngày soạn: 2026-09-17
- Decision owner: Project Lead
- Quyết định trong hội thoại: đã xác nhận
- Người/ngày phê duyệt tài liệu: chưa có

## Quyết định

Quản lý version của prompt và agent/team template để evaluation xác định đúng cấu hình được kiểm tra. Phạm vi skills gồm lưu/sử dụng skill sẵn và synthesis từ execution trace, kèm validation và human review.

## Lý do

Người dùng ưu tiên evaluation của harness, prompt riêng lẻ và toàn bộ agent/team template. Không biết version đã chạy sẽ khó xác định thay đổi nào gây khác biệt kết quả. Skill được sinh ra cần được kiểm chứng trước khi phát hành.

## Luồng đề xuất để review

Chọn trace được phép sử dụng → dựng context cho synthesis → model tạo draft skill → validation/evaluation → human review → phát hành version được duyệt. Context và credential từ trace không tự được chia sẻ sang skill.

Đây là luồng thiết kế, chưa phải implementation hoặc bằng chứng chất lượng. Chính sách chọn trace, ngưỡng validation, reviewer có quyền và định dạng skill cần spec riêng.

## Ranh giới

Synthesis từ trace không khôi phục teach-by-demo hoặc Shared VM. Skill instruction không tự cấp tool permission. Persistent memory facts/preferences và procedural skill có mục đích khác nhau; không tự đồng nhất hai kho.
