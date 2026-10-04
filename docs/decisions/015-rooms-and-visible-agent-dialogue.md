# ADR 015 — Phòng nhiều người/nhiều agent và trao đổi giữa agent hiện trong hội thoại

- Trạng thái: Accepted — Project Lead quyết định trong trao đổi 04/10/2026; văn bản chờ review PR
- Ngày soạn: 04/10/2026
- Decision owner: Project Lead
- Người/ngày phê duyệt: Project Lead, 04/10/2026 (grilling Spec 055); văn bản chờ review PR
- Spec liên quan: [Spec 055](../specs/055-rooms-and-agent-dialogue.md); thay một phần [Spec 037](../specs/037-agent-threads.md)
  và [Spec 040](../specs/040-clean-main-conversation.md); [domain model §2](../domain-model.md) ("Phòng", "Hội thoại riêng",
  "Việc của agent", "Điều hướng", "Bản tóm tắt hội thoại")

## Bối cảnh

- Spec 037 chọn: việc của agent con nằm trong "trao đổi giữa agent" **chỉ xem** với con người, mở ở trang riêng; Spec 040
  giữ hội thoại chính chỉ còn tin của agent gốc. Spec 015 chọn "agent như tool": con nhận objective, không history, trả một
  kết quả.
- Project Lead (04/10/2026) không hài lòng với agent ↔ agent: không thấy việc giao, không trao đổi qua lại, không can thiệp
  được; muốn nhóm chat nhiều agent và một hoặc nhiều người, như xAI Grok Bot.
- Ràng buộc giữ nguyên: quyền = requester ∩ agent ∩ task; delegation không tăng quyền; kiểm access trước khi dựng context;
  approval thuộc run con; chi phí token (Q-04, 03/10) không được tăng theo số agent.

## Phương án

Các phương án đã nêu trong trao đổi 04/10/2026 (tra cứu ngành ở Spec 055 §Chuẩn ngành):

| Phương án | Kết quả |
| --- | --- |
| Giữ Spec 037, chỉ đưa dòng việc vào dòng thời gian | Bác bỏ — không giải quyết trao đổi qua lại và can thiệp |
| Agent như tool, nối lại con (Claude Code `SendMessage`) — không có phòng | Bác bỏ làm hướng chính; lấy phần "con nhớ việc cũ" |
| Mỗi cặp agent một thread lâu dài (DM giữa agent) | Bác bỏ |
| Handoff (A01 chuyển người dùng sang A02) | Bác bỏ |
| **Phòng chung (nhóm chat) + context làm việc hẹp của từng agent** | **Chọn** |
| Mọi agent đọc cả phòng | Bác bỏ — token nhân theo số agent |
| Người không phải requester được điều hướng việc của người khác | Bác bỏ — đường rửa quyền |

## Quyết định

1. **Phòng** là một hội thoại nhiều người + nhiều agent do Template khai (`rooms.yaml`); thành viên là người đang giữ role
   của phòng (sống) và vẫn cần `conversation.read`. Hội thoại một người giữ nguyên, gọi là **hội thoại riêng**.
2. Trao đổi giữa agent (giao việc, câu tiến độ của con, con hỏi cha, cha trả lời, kết quả) **hiện trong hội thoại** dưới dạng
   tin có người nhận (`@`); mỗi lần giao là một **việc của agent** có dòng riêng, mở xem bước/tin được. Con người gửi được
   **chỉ dẫn** cho một agent đang chạy (chỉ requester của việc đó) và **dừng** riêng một agent con.
3. Context làm việc của mỗi agent vẫn hẹp (brief + tin nhắc @nó + tin của chính nó trong phòng); không agent nào đọc cả
   phòng. Con nhớ các việc trước của nó trong cùng phòng/hội thoại.
4. Mỗi request trong phòng chạy dưới quyền người gửi; câu trả lời trích nguồn mà thành viên khác không đọc được thì người hỏi
   xem riêng trước rồi mới chia sẻ.

Không quyết định ở ADR này: agent chính bất đồng bộ hoàn toàn (todo), nhiều agent trong một tin, phòng tạo tay.

## Lý do và hệ quả

- (Project Lead) UX giống Grok Bot và Claude Code: thấy việc giao, chen vào được, phòng vẫn gọn.
- (Phân tích) Context hẹp giữ chi phí gần như hiện nay; history phòng có trần/compaction (Spec 055 §7).
- (Phân tích) Quy tắc "tin của người khác chỉ là tham khảo" giữ quyền theo requester khi nhiều người chung phòng
  (cùng cách Slack agent của Customer.io).
- Hệ quả: Spec 037 "chỉ xem" và route gửi tin vào trao đổi luôn 409 bị thay; Spec 040 "hội thoại chính sạch" đổi thành
  "phòng gọn, chi tiết một lần bấm". Membership hội thoại không còn chỉ là `created_by`. Một request active **mỗi requester**
  mỗi hội thoại thay cho mỗi hội thoại.
- Kiểm chứng: acceptance của Spec 055.

## Quan hệ với quyết định khác

- Thay một phần Spec 037 (chỉ xem, trang riêng) và Spec 040 (hội thoại chính sạch); hai spec giữ làm lịch sử, chưa đánh dấu
  Superseded tới khi PR Spec 055 được duyệt.
- Giữ Spec 015 (con nhận brief, không nhận history của cha), ADR 014 (chế độ duyệt), policy decisions.
