# Bảng thuật ngữ giao diện (vi / en)

Áp dụng cho chữ của giao diện trong `apps/web/src/i18n/locales/{vi,en}.ts`. Chốt ngày 06/10/2026.

## Nguyên tắc

- Từ người dùng đã quen gọi bằng tiếng Anh thì giữ tiếng Anh. Chỉ dịch khi tiếng Việt nghe tự nhiên. Không dùng từ Hán-Việt ít người dùng (ví dụ "tác tử").
- Chỉ dịch chữ của giao diện. Nội dung do người dùng hoặc agent tạo (tiêu đề và nội dung việc, tin nhắn, câu trả lời của agent) và tên do Template đặt (tên agent, phòng, vai trò) giữ nguyên ngôn ngữ gốc.
- Chữ hiển thị đi qua `t()` với key có trong cả `vi.ts` và `en.ts`; không viết thẳng chuỗi trong component.

## Thuật ngữ

| en | vi | Ghi chú |
|---|---|---|
| Agent | Agent | Không dịch là "tác tử" |
| Workspace (trang) | Trang chính | Tên sản phẩm "cAI Workspace" giữ nguyên |
| Task / Tasks | Công việc (ngắn: "việc") | "Việc được giao", "Xem việc" |
| Conversation | Cuộc trò chuyện | |
| Approval (phiếu) | Yêu cầu duyệt | Hành động vẫn là "Duyệt", "Từ chối" |
| Run | Lượt chạy | Run kèm các run con: "lượt chạy gồm agent con" |
| Routine, Template, Skill, Token, Model | Giữ tiếng Anh | |
| Room | Phòng | |
| Ticket / Tickets | Ticket | Giữ tiếng Anh (quen dùng trong công việc). Chốt 14/10/2026 theo plan UI/UX (D3) |
| Members | Thành viên | |
