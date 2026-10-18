# ADR 014 — Chế độ duyệt theo người dùng và bộ duyệt tự động (sửa "chỉ con người phê duyệt")

- Trạng thái: Accepted — Project Lead quyết định trong trao đổi 03/10/2026; văn bản chờ review PR
- Ngày soạn: 03/10/2026
- Decision owner: Project Lead
- Người/ngày phê duyệt: Project Lead, 03/10/2026 (trong trao đổi grilling Spec 054); văn bản chờ review PR
- Spec liên quan: [Spec 054](../specs/054-approval-modes-and-live-progress.md) (cài đặt ở slice 3);
  [policy decisions](policy-framework-decisions.md); [ADR 009](009-platform-first-scope-reset.md) (bổ sung 25/09 — hai lớp
  duyệt; sửa đổi 02/10/2026 — agent chỉ xin duyệt bước rủi ro); [domain model §2](../domain-model.md) ("Chế độ duyệt",
  "Bộ duyệt tự động", "Effect luôn cần người duyệt")

## Bối cảnh

- Governance hiện hành: "Chỉ con người phê duyệt" ([policy decisions](policy-framework-decisions.md), AGENTS.md). Mọi
  effect `requires_approval` và mọi kế hoạch (Spec 042) chờ requester bấm duyệt.
- Quan sát S1 ngày 03/10/2026 (Spec 054 §Bối cảnh): ~8 phút, 2 lần duyệt cho một phân tích chỉ đọc; người dùng không hiểu
  mình đang duyệt gì.
- Spec 054 bản nháp giữ "effect luôn cần con người duyệt ở mọi chế độ". Trong grilling Spec 054, Project Lead chọn hướng giống
  Claude Code auto mode: một model riêng duyệt effect thay người dùng. Việc này đổi quy tắc governance nên cần ADR.

## Phương án

Các phương án đã được nêu trong trao đổi 03/10/2026:

| Phương án | Kết quả |
| --- | --- |
| Giữ "chỉ con người phê duyệt"; `auto` chỉ có nghĩa là không duyệt kế hoạch (giống `acceptEdits` của Claude Code) | Bác bỏ |
| Thêm chế độ thứ ba "Thủ công" | Bác bỏ |
| Ngưỡng chặn tính theo hội thoại | Bác bỏ — tính theo request |
| Bộ duyệt không có kết luận → từ chối effect (như Claude Code) | Bác bỏ — chuyển về con người |
| Bộ duyệt tự động duyệt effect thay requester ở chế độ Tự động (giống Claude Code auto mode) | **Chọn** |

Tham chiếu: Claude Code permission modes — https://code.claude.com/docs/en/permission-modes . Ở auto mode, classifier xem
xét hành động thay người dùng; ask rule khai rõ vẫn hỏi; approval bắt buộc của org không bao giờ tự duyệt; classifier chặn
hành động vượt phạm vi yêu cầu, hành động do nội dung độc hại dẫn dắt và hành động vượt giới hạn người dùng đã nói; 3 lần
chặn liên tiếp hoặc 20 lần tổng thì quay lại hỏi người; không có kết luận thì từ chối; admin tắt được auto mode bằng
`disableAutoMode`. Không có benchmark hay đo đạc nào cho cAI.

## Quyết định

1. **Chế độ duyệt theo người dùng**, hai giá trị: **Tự động** (`auto`, mặc định) và **Duyệt kế hoạch trước** (`plan_first`).
   Không có chế độ "Thủ công".
2. **Tự động:** kế hoạch tự áp dụng, không qua bộ duyệt (kế hoạch không có side effect). Effect đi tới **bộ duyệt tự động**
   (model riêng), model này duyệt hoặc chặn thay requester. **Duyệt kế hoạch trước:** kế hoạch và effect chờ chính requester.
3. **Sửa quy tắc "Chỉ con người phê duyệt":** ở chế độ Tự động, bộ duyệt tự động được duyệt effect thay requester. Audit ghi
   "approved by classifier for `<requester>`" kèm lý do của bộ duyệt. Ở mọi chế độ, duyệt vẫn không cấp quyền mà run chưa có.
4. **Đầu vào bộ duyệt:** tin nhắn của requester trong hội thoại (yêu cầu và các giới hạn họ đã nói), thẻ effect đúng như con
   người sẽ thấy (hành động, người nhận, payload, diff) và một câu lý do của agent. **Không** đưa kết quả tool hay tài liệu vào
   (phòng prompt injection).
5. **Chặn hoặc không có kết luận → effect về thẻ duyệt của con người**, không âm thầm từ chối. Trong một request, 3 lần chặn
   liên tiếp hoặc tổng 20 lần chặn → mọi effect còn lại của request đó chờ con người.
6. **Phạm vi bộ duyệt:**
   - *Sửa đổi 18/10/2026 ([ADR 017](017-derived-effect-approval.md)):* "luôn cần người duyệt" nay suy ra (tool ghi ra
     ngoài hoặc không khai `openWorldHint`; effect task gửi người khác requester), Template khai ngoại lệ
     `approval: human | auto`; `always_ask_human` cũ vẫn nghĩa là `human`.
   - Effect Template đánh dấu luôn cần người duyệt ("effect luôn cần người duyệt", ví dụ `always_ask_human: true`) chờ con
     người ở mọi chế độ. `requires_approval` còn lại nghĩa là "người hoặc bộ duyệt, tùy chế độ".
   - Approval rule của Template (corpus nhạy cảm, giao việc cho role — ADR 009) giữ nguyên ở mọi chế độ.
   - Cổng điều tra (`investigate_gate`, Spec 009 §6) bị bỏ qua ở Tự động.
   - Template không ép được duyệt kế hoạch. Org admin tắt được chế độ Tự động cho toàn org.
7. **Routine** (không có người tương tác) luôn chạy Tự động. Cảnh báo A05 gửi chính người giám sát của routine có thể do bộ
   duyệt duyệt; cảnh báo gửi người khác nên đánh dấu luôn cần người duyệt.
8. **Hiển thị:** effect tự duyệt hiện trong dòng thời gian hội thoại là "Đã tự duyệt: … — lý do: …" (không có nút hủy) và
   trong audit.
9. **Model bộ duyệt:** model mạnh, mặc định cùng lớp với orchestrator (`gpt-5.6-terra`), cấu hình trong danh mục model của
   platform (`configs/models.json`), không trong Template.
10. **Ở Tự động, agent điều phối nêu giả định thay vì hỏi lại**, trừ khi yêu cầu thực sự mơ hồ.

Không quyết định ở ADR này: tên field/cờ cụ thể trong Template ngoài ví dụ trên, schema audit, prompt của bộ duyệt, vị trí
nút chọn chế độ (Spec 054 Q5) — để Spec 054 slice 3.

## Lý do và hệ quả

Project Lead chọn hành vi giống Claude Code auto mode, trong bối cảnh quan sát S1. Phần dưới là **phân tích của tác giả để
review**, chưa được Project Lead xác nhận:

- **Rủi ro tự duyệt sai** (ví dụ gửi thông báo/ghi dữ liệu người dùng không muốn). Giảm nhẹ: cờ luôn cần người duyệt cho effect
  nhạy cảm; bộ duyệt không thấy output tool/tài liệu; effect tự duyệt hiện trong dòng thời gian; org admin tắt được Tự động;
  chặn/không kết luận/vượt ngưỡng đều về con người. Không có nút hủy nên effect đã chạy chỉ sửa được bằng hành động khác.
- **Chi phí:** thêm một lượt model mạnh cho mỗi effect ở Tự động.
- **Trách nhiệm:** audit phải phân biệt "con người duyệt" và "bộ duyệt duyệt thay `<requester>`"; ai chịu trách nhiệm cho
  effect tự duyệt (requester đã chọn chế độ; routine thì không có lựa chọn) chưa được chốt — câu chữ cần thống nhất trong audit
  và UI.
- **Ảnh hưởng contract:** luồng duyệt effect (proposal/wait), audit, danh mục model, effect catalog của Template (cờ luôn cần
  người duyệt), thiết lập org. Spec 054 §1 ("effect luôn cần con người duyệt ở mọi chế độ") và acceptance 3 phải sửa theo ADR
  này khi cài slice 3.
- **Kiểm chứng (dự kiến):** test cho từng nhánh — duyệt, chặn, không kết luận, ngưỡng 3/20 theo request, effect luôn cần
  người duyệt, approval rule Template ở Tự động, org tắt Tự động, routine; kiểm đầu vào bộ duyệt không chứa output tool.
  Model scripted không chứng minh chất lượng phán đoán của bộ duyệt thật.

## Quan hệ với quyết định khác

- Sửa [policy decisions](policy-framework-decisions.md) — "Chỉ human được approve" (ghi chú sửa đổi 03/10/2026 tại đó).
- Giữ [ADR 009](009-platform-first-scope-reset.md): hai lớp duyệt, approval rule Template là sàn; sửa đổi 02/10/2026 (agent
  chỉ xin duyệt bước rủi ro) không đổi.
- Cài đặt: [Spec 054](../specs/054-approval-modes-and-live-progress.md) slice 3.
