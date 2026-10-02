# SPEC 049 — Gõ khi agent đang chạy = tạm dừng và đổi hướng (type to redirect)

- Trạng thái: **Draft — để sau (todo)**. Project Lead ghi nhận hướng trong trao đổi ngày 02/10/2026 (Q3), chưa duyệt thiết
  kế, chưa cài đặt.
- Issue/PR: chưa có.
- Owner và nhóm phối hợp: chưa phân công.
- Người/ngày phê duyệt: chưa có.
- Quyết định nền: [Spec 045](045-pause-and-redirect.md) (tạm dừng và đổi hướng, câu hỏi mở 5),
  [Spec 029](029-parallel-workers-and-queue-status.md)/[Spec 030](030-optimization-backlog.md) B1 (một request active mỗi hội
  thoại, tin gửi sau xếp hàng), [Spec 003](003-execution-state.md) §3 (resume cùng run).

## Hiện trạng

- Khi request của viewer đang chạy, gõ chữ rồi Enter (hoặc bấm gửi) tạo **tin nhắn mới xếp hàng**: thành request `queued`,
  chỉ chạy sau khi request hiện tại kết thúc (Spec 029). Agent đang chạy không thấy tin đó.
- Muốn đổi hướng việc đang làm phải bấm **Tạm dừng** (hoặc Esc), chờ "Đã tạm dừng", rồi gõ chỉ dẫn và gửi (Spec 045). Hai
  bước, và người dùng phải biết có nút Tạm dừng.

## Đề xuất

Enter khi request của **chính viewer** đang chạy (ô nhập có chữ) = **tạm dừng** (Spec 045) rồi **tiếp tục với chữ đó làm chỉ
dẫn**, giống Claude Code: gõ lúc agent đang làm là chen vào chỉnh hướng, agent giữ phần đã làm.

1. Web gọi `POST /requests/{id}/pause`; khi `pause_state = paused` thì gọi `POST /requests/{id}/resume` với `text` = chữ đã gõ.
   Giữa hai bước hiện "Đang dừng…" và giữ chữ trong ô (hoặc hiện như tin chờ gửi) để không mất nếu dừng thất bại.
2. Cơ chế dừng/tiếp tục, điểm an toàn, quyền, ngân sách và tracing giữ nguyên Spec 045; spec này chỉ đổi hành vi phím/nút
   gửi ở web (có thể thêm một route gộp pause + resume nếu hai lượt gọi gây đua — xem câu hỏi mở).
3. Request của người khác, request đang chờ người (approval/input/access) hoặc không có gì chạy: giữ hành vi hiện tại.

## Chuẩn ngành (đã tra cứu)

- Claude Code: Esc ngắt lượt hiện tại nhưng giữ phần đã làm; người dùng gõ tiếp để chỉnh hướng ngay
  ([how2shout](https://www.how2shout.com/?p=87499)).
- Bài học UX: khi "dừng" làm mất ngữ cảnh, người dùng thôi ngắt agent; giao diện cho chen vào chỉnh hướng mà giữ ngữ cảnh làm
  người dùng ngắt thường xuyên hơn
  ([tianpan.co](https://tianpan.co/blog/2026-06-02-the-interrupt-ui-that-taught-your-users-to-never-interrupt-the-agent)).

## Ngoài phạm vi

- Hủy lời gọi model/tool đang chạy (Spec 045 câu hỏi mở 1).
- Đổi cơ chế điểm an toàn, graph hoặc migration.

## Câu hỏi mở

1. Còn cho **xếp hàng tin mới** khi đang chạy không? Nếu còn: qua phím bổ trợ (ví dụ Ctrl/Cmd+Enter hoặc Alt+Enter = xếp
   hàng, Enter = đổi hướng), hay qua nút riêng cạnh ô nhập?
2. **Run con:** chỉ dẫn tới mọi run đang dừng trong cây như Spec 045, hay chỉ run gốc? Run cha đang chờ con có nhận không
   (Spec 045 câu hỏi mở 2)?
3. **Đang chờ duyệt / chờ người** trong cây (một run con chờ approval trong khi nhánh khác chạy): Enter dừng các nhánh đang
   chạy và giữ phiếu duyệt, hay chữ gõ vào được coi là trả lời/ghi chú cho phiếu? Request đang chờ người hoàn toàn giữ hành
   vi Spec 030 B3 (chữ là câu trả lời).
4. Dừng lâu (lượt model đang chạy vài chục giây): web chờ `paused` rồi mới gửi chỉ dẫn, hay backend nhận chỉ dẫn ngay lúc
   yêu cầu dừng (route gộp) và tự tiếp tục khi cây tới điểm an toàn?
5. Người có `request.cancel` nhưng không phải requester gõ khi đang chạy: chỉ xếp hàng như hiện tại?

## Kết quả review

Chưa review. Để sau theo quyết định 02/10/2026.
