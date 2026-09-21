# ADR 002 — SharePoint là demo source của RAG

- Trạng thái tài liệu: Superseded bởi [ADR 008](008-google-workspace-demo-source.md), 21/09/2026
- Ngày soạn: 2026-09-17
- Decision owner: Project Lead
- Quyết định trong hội thoại: đã xác nhận
- Người/ngày phê duyệt tài liệu: chưa có; tài liệu bị thay thế trước khi được duyệt

## Quyết định và lý do

RAG knowledge base cần embed nội dung được chọn để semantic search. SharePoint là một demo source. Demo dùng site thật chứa tài liệu tổng hợp, với fetching, embedding và retrieval thật. Mục tiêu là kiểm chứng luồng integration/RAG thực tế trong khi dùng dữ liệu demo.

## Hệ quả

Cần thiết kế ingestion, source metadata, chunking, embedding/index, retrieval và kiểm soát quyền. Index là dữ liệu dẫn xuất; cần xử lý thay đổi/xóa tài liệu và quyền.

Evaluation cần kiểm chứng tìm đúng nội dung, câu trả lời có nguồn và không trả nội dung vượt quyền. Real connector không được thay bằng fake adapter trong bài kiểm chứng end-to-end này.

## Phạm vi còn mở

Site/tài khoản/tập tài liệu cụ thể, nguồn bổ sung, embedding model, vector storage, lịch đồng bộ, retention và cách biểu diễn access metadata chưa được chọn. Không quyết định phải ingest mọi tài liệu trong SharePoint.

## Quan hệ với hướng cũ

Xác nhận mới thay đổi hướng loại SharePoint embedding trước đây. Việc cập nhật trạng thái tài liệu cũ chỉ thực hiện sau khi bộ tài liệu này được duyệt, theo [Document review](../document-review.md).
