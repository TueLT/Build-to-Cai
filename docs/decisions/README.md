# Danh mục ADR

> Bộ ADR ban đầu chờ Project Lead duyệt. Quyết định đã được xác nhận trong hội thoại được ghi riêng với trạng thái duyệt tài liệu.

| ADR | Nội dung | Quyết định trong trao đổi | Trạng thái tài liệu |
| --- | --- | --- | --- |
| [001](001-core-stack.md) | Stack lõi | Đã xác nhận | Proposed — chờ duyệt |
| [002](002-sharepoint-rag.md) | SharePoint làm demo source cho RAG | Đã xác nhận | Proposed — chờ duyệt |
| [003](003-templates-and-skills.md) | Versioned template và skill synthesis | Đã xác nhận | Proposed — chờ duyệt |

Dùng [template](template.md) cho quyết định đáng kể về framework, boundary, persistence hoặc contract. Không tạo ADR cho mọi chỉnh sửa nhỏ.

- **Proposed:** chưa duyệt văn bản quyết định.
- **Accepted:** Project Lead đã duyệt; ghi ngày và evidence phê duyệt.
- **Superseded:** đã có ADR thay thế được duyệt; liên kết hai chiều và giữ lý do cũ.

Không tự bịa benchmark, phương án từng được cân nhắc hoặc lý do lựa chọn của người dùng. Phân tích của tác giả phải được ghi rõ là lập luận để review.

## Ghi nhận quyết định trước khi hoàn thiện ADR

- [Policy framework](policy-framework-decisions.md): các quyết định đã xác nhận trong hội thoại; chưa phải bộ policy hoàn chỉnh. Ưu tiên thiết kế framework, tạm hoãn edge case và role matrix.
- [Hero flow GSM tuần 1](week1-gsm-demo-reminders.md): flow đã chọn, fixture, phân chia SharePoint/KB, điểm dừng và câu hỏi cần raise trước khi làm dataset/prompt/eval.
