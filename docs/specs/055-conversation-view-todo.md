# TODO — Spec 055: Thống nhất chat phòng và chat riêng, làm gọn `ConversationView`

Nguồn: đọc code ngày 06/10/2026 trên nhánh `hoangnm66` (commit `a947f92`). Chưa chạy app; các hiện tượng UI dưới đây suy ra từ code, cần chụp màn hình xác nhận trước khi sửa. Spec: [055-rooms-and-agent-dialogue.md](055-rooms-and-agent-dialogue.md) (§3 Giao diện phòng, §6 Nhiều người trong phòng).

**Phạm vi:** Spec 055 slice 1 và slice 4, chỉ frontend.
**Allowed paths:** `apps/web/src/components/workspace/` (`ConversationView*`, `RoomParts*` và file mới tách ra từ đây), `apps/web/src/i18n/locales/{vi,en}.ts`, `apps/web/src/App.tsx` (chỉ phần props của `ConversationView`).
**Không đổi:** API, contract và hành vi đã ghi trong Spec 055 §3/§6 (chip "cho ai" chỉ có trong phòng, menu `@` theo phòng, chia sẻ câu trả lời riêng).
**Kiểm chứng chung cho mọi mục:** `npm run build` và `npm test`. Các test của `ConversationView.test.tsx`, `RoomParts.test.tsx`, `SteerControls.test.tsx` và `i18n/screens.test.tsx` phải xanh mà không sửa assertion, trừ mục nào ghi rõ là đổi hành vi.

## Hiện trạng

`ConversationView.tsx` (1.737 dòng) là component duy nhất cho cả phòng lẫn chat riêng: cùng một route `/conversations/:conversationId` (`App.tsx:725`). Một hội thoại được coi là phòng khi prop `room` có giá trị, tức `currentRoom` tìm được trong `rooms` (`App.tsx:376`).

Khác biệt giữa hai chế độ nằm rải ở khoảng 10 chỗ:

| Chỗ | Dòng | Phòng | Chat riêng |
|---|---|---|---|
| Header | 1419–1444 | `RoomBar` qua `TopbarPortal`, hiện cả khi trống | Avatar, tên agent và badge; ẩn khi trống |
| Câu trả lời agent | 1139–1164 | Dòng "trả lời @Người · “câu hỏi”" | Không có |
| Câu hỏi/phiếu | 1071–1080 | `@Người` | "hỏi bạn" |
| Avatar agent | 1221 | Chấm màu requester | Không có |
| Menu `@` | 640–645 | Agent của phòng và thành viên | Mọi agent |
| Dải đang làm | 1367 | "đang làm cho <tên>" | "đang làm" |
| Placeholder | 1610–1613 | `chat.roomPlaceholder` | `conversation.composerPlaceholder` |
| Màn trống | 882, 1450, 1687 | Giống chat riêng | Mascot và chip gợi ý |

## Ưu tiên cao — lỗi UI

- [x] **1. Hai cờ "là phòng" cho kết quả khác nhau** — đã sửa (chưa commit): header và placeholder theo `isRoom`; phòng chưa tải có header đang tải (`room-loading`) và placeholder `chat.roomPlaceholderLoading`. Test mới trong `RoomParts.test.tsx`.
  - **Hiện tượng:** `isRoom = conversation?.kind === 'room' || !!room` (dòng 528) chỉ được dùng cho palette và nhãn câu hỏi. Header, menu `@`, placeholder và `RoomBar` lại kiểm `room`. Phòng mà `rooms` chưa tải xong, tải lỗi hoặc không có trong danh sách sẽ hiện **header chat riêng** (của `targetAgent`) nhưng **tin nhắn kiểu phòng** (dòng "trả lời @…", chấm màu, bộ lọc rỗng).
  - **Sửa:**
    - Dùng một cờ `isRoom` cho mọi nhánh.
    - Khi `isRoom && !room`: header phòng ở trạng thái đang tải (icon `#`, skeleton tên), menu `@` tạm chỉ có agent, placeholder kiểu phòng không có tên.
  - **Chấp nhận:** test render với `conversation.kind = 'room'` và không truyền `room` → không có `data-testid="direct-header"`, có header phòng ở trạng thái tải.

- [ ] **2. Màn trống của phòng dùng giao diện chat 1-1**
  - **Hiện tượng:** phòng mới mở hiện mascot chào, "Chưa có cuộc trò chuyện" và 4 chip gợi ý (Hỏi, Lập kế hoạch, Phân tích, Công cụ), giống hệt chat riêng. Màu mascot lấy theo `targetAgentId` (dòng 894), không theo `room.lead_agent_id`. Người dùng không biết phòng có ai và phải `@` agent mới bắt đầu việc (Spec 055, sửa đổi 04/10).
  - **Sửa:** màn trống riêng cho phòng gồm tên `#phòng`, thành viên, agent của phòng (agent chính đứng đầu) và một dòng hướng dẫn "Gõ @ để giao việc cho agent". Chip gợi ý chỉ giữ ở chat riêng. Mascot theo agent chính của phòng.
  - **Chấp nhận:** test render phòng trống → không có chip gợi ý, có tên phòng và danh sách agent. Chat riêng trống giữ nguyên.
  - **Ghi chú:** đây là đổi UI, cần Project Lead đồng ý wireframe trước khi code.

- [ ] **3. Header nhảy layout giữa chat riêng trống và có tin**
  - **Hiện tượng:** chat riêng ẩn header khi `isEmpty` (dòng 1429), còn phòng luôn có. Gửi tin đầu tiên làm header xuất hiện và đẩy nội dung xuống.
  - **Sửa:** chat riêng cũng luôn có header khi đã biết `targetAgent` (màn trống vẫn có lời chào ở giữa).
  - **Chấp nhận:** chụp màn hình trước và sau khi gửi tin đầu; khung soạn không đổi vị trí theo chiều dọc ngoài phần nội dung mới.

## UX — đồng bộ hai chế độ

- [ ] **4. Liệt kê và ghi lại khác biệt có chủ đích**
  - Đối chiếu bảng "Hiện trạng" với Spec 055 §3/§6 và ghi kết quả vào spec: mỗi khác biệt là **có chủ đích** (giữ) hay **lệch** (sửa).
  - Cần Project Lead chốt hai điểm chưa có trong spec:
    - Chat riêng có cần dòng "trả lời <câu hỏi>" (bỏ phần `@Người`) khi câu trả lời cách câu hỏi xa (sau nhiều lượt hoặc khi xếp hàng) không?
    - Câu hỏi/phiếu ở chat riêng có dùng cùng kiểu `@Bạn` như phòng thay cho "hỏi bạn" không?

- [ ] **5. Placeholder và menu `@` của chat riêng**
  - Placeholder chat riêng chưa nói tên agent. Đề xuất `Nhắn <Agent>…` cho đối xứng với `Nhắn #phòng…`.
  - Menu `@` ở chat riêng liệt kê **mọi** agent của org, trong khi tin chỉ giao cho agent được `@` (Spec 055 §4). Cần xác nhận đây là hành vi muốn có. Nếu không, giới hạn danh sách và để agent đang chat đứng đầu.

- [ ] **6. Rà lại `ActiveTaskControls` cạnh khung soạn**
  - Theo ghi chú UI ngày 06/10, nút Điều hướng/Dừng đã bỏ khỏi dòng lượt. `composerTargets` (dòng 659) vẫn hiện `ActiveTaskControls` cho run con chưa có thẻ việc.
  - Xác nhận còn giữ hay bỏ. Nếu bỏ: xóa `composerTargets`, `ActiveTaskControls` và cập nhật `SteerControls.test.tsx`.

## Làm gọn file (không đổi hành vi)

Mục tiêu: `ConversationView.tsx` còn khoảng ≤ 700 dòng và chỉ còn phần ghép. Mỗi bước là một commit riêng, test xanh sau từng bước.

- [ ] **7. Gom khác biệt phòng/riêng về một chỗ**
  - Tạo `useConversationMode({ conversation, room, agentOptions, targetAgentId, viewer })` trả về `{ isRoom, header, mentionAgents, mentionMembers, leadAgentId, placeholder, showRequester, emptyState }`.
  - Thay mọi `room ? … : …` và `isRoom` rải rác bằng các field trên. Làm sau mục 1 (mục 1 chốt cờ duy nhất).

- [x] **8. Xóa code chết** — đã sửa (chưa commit): bỏ prop `onChangeTargetAgent`, bỏ `export` 4 helper, `runningTasks` chỉ tính trong phòng, sửa 2 comment cũ.
  - Prop `onChangeTargetAgent` khai báo trong props (dòng 114) nhưng không dùng (picker agent đã bỏ). Xóa ở `ConversationView` và `App.tsx:730`.
  - Export `isWaitingRequest`, `replyableWait`, `runningOwnRequest`, `pausedOwnRequest` không được import ở đâu khác. Bỏ `export` hoặc chuyển sang file helper ở mục 9.
  - `runningTasks` (dòng 1310) được tính cả ở chat riêng dù chỉ `RoomBar` dùng. Chỉ tính khi là phòng.
  - Sửa comment cũ:
    - dòng 62 (`Điều hướng/Dừng…`);
    - dòng 1333 ("dải 'đang làm' ngay trên khung soạn": dòng lượt đang chạy giờ gắn dưới tin người gửi, xem dòng 571–573).

- [ ] **9. Tách logic thuần ra file `.ts` có test riêng**
  - `conversationRequests.ts`: `requestTree`, `isWaitingRequest`, `replyableWait`, `runningOwnRequest`, `pausedOwnRequest`, `hasRequestNotice`.
  - `useSeenMarker.ts`: `SEEN_KEY`, `readSeen`, `writeSeen` và effect ghi (dòng 364–383, 486–492).
  - `useMediaQuery` (dòng 350) chuyển sang `apps/web/src/lib/` để dùng chung.
  - `useStickToBottom.ts`: `stickToBottom`, `handleScroll`, `scrollToBottom`, `newBelow`, `ResizeObserver` (dòng 476–483, 750–779, 884–892).

- [ ] **10. Tách component con**
  - `RequestNotices`, `QueueStatusLine` và `CancelWaitingControl` (dòng 171–316) chuyển sang `RequestStatus.tsx`.
  - `messageParts` (dòng 968–1178, khoảng 210 dòng) tách thành:
    - `HumanMessageBody`;
    - `AskMessageBody` (câu hỏi/phiếu);
    - `AgentAnswerBody` (câu trả lời, gồm dòng "trả lời @…" của phòng).
  - `effectOutcome` (dòng 917) chuyển sang `EffectOutcome.tsx`.
  - Phần khung soạn (dòng 1510–1685: thanh tạm dừng, menu "+", header trả lời, nút gửi/tạm dừng) chuyển sang `ConversationComposer.tsx`, nhận `inputWait`, `guidanceMode`, `showPauseButton` và các callback.
  - Header (dòng 1419–1444) chuyển sang `ConversationHeader.tsx`, dùng `mode.header` từ mục 7.
  - Dải đang làm (`stripLines`, `liveStrip`, dòng 1336–1385) chuyển sang `LiveStrip.tsx`.
  - Màn trống (lời chào và chip gợi ý, cùng mục 2) chuyển sang `ConversationEmpty.tsx`.

- [ ] **11. Chia nhỏ `ConversationView.test.tsx` (1.730 dòng)**
  - Test của helper ở mục 9 chuyển sang file `.test.ts` tương ứng.
  - Thêm `describe('phòng')` / `describe('chat riêng')` cho các test chế độ; mỗi mục ở bảng "Hiện trạng" có ít nhất một test cho mỗi chế độ.

## Thứ tự đề xuất

1. Mục 8: xóa code chết (rủi ro thấp).
2. Mục 1: một cờ phòng duy nhất.
3. Mục 7: gom khác biệt về một chỗ.
4. Mục 9 rồi mục 10: tách file.
5. Mục 11.
6. Các mục UX (2, 3, 4, 5, 6) sau khi Project Lead chốt.

## Hạn chế

- Chưa chạy app; số dòng lấy theo commit `a947f92` và sẽ lệch sau mỗi bước tách.
- Mục 2, 4, 5, 6 là đổi UI/hành vi nên cần duyệt trước khi code. Mục 1, 3 và 7–11 không đổi contract.
