# SPEC 049 — Gõ khi agent đang chạy = chỉnh hướng (type to redirect)

- Trạng thái: **Approved** 21/10/2026, quyết định dưới sự chấp thuận chung của owner ngày 21/10/2026 cho vòng 1 của kế
  hoạch production (`/mnt/project-files/plans/streams/README.md`, quy tắc 1: Q&A của rule 6 được miễn; mọi quyết định ghi ở
  mục [Quyết định](#quyết-định)). Bản nháp 02/10/2026 (Project Lead ghi nhận hướng, Q3) được thay bằng bản này.
- Issue/PR: PR của thread "Platform features backlog" (bước 7 của kế hoạch).
- Owner và nhóm phối hợp: BE + FE
- Người/ngày phê duyệt: owner (Project Lead), chấp thuận chung 21/10/2026
- Bảng north-star (`/mnt/project-files/research/north-star/north-star-map.md`): CV-7 (chỉnh hướng hoặc thêm chỉ dẫn khi agent
  đang làm).
- Nền: [Spec 045](045-pause-and-redirect.md) (tạm dừng và đổi hướng), [Spec 055](055-rooms-and-agent-dialogue.md) §4 (điều
  hướng một run, hàng đợi theo requester), [Spec 066](066-task-context-and-parent-messages.md) §3 (run đang chờ con được đánh
  thức khi có chỉ dẫn), [Spec 029](029-parallel-workers-and-queue-status.md) (tin xếp hàng), [Spec 062](062-plan-step-cards-parallel-tasks.md)
  §5 (`#n <chữ>`).

Đường dẫn code tính từ gốc repo, đối chiếu trên `main` tại `1ed9eb1`.

## Hiện trạng (trước spec này)

- Gõ rồi Enter khi việc của chính viewer đang chạy tạo **tin mới xếp hàng** (request `queued`, chạy sau việc hiện tại). Agent
  đang làm không thấy tin đó.
- Muốn đổi hướng phải bấm **Tạm dừng** (hoặc Esc), chờ "Đã tạm dừng", rồi gõ chỉ dẫn (Spec 045): hai bước, phải biết có nút.
- Backend đã có điều hướng một run (`POST /runs/{run_id}/guidance`, Spec 055 §4): chỉ dẫn vào history ở lượt model kế tiếp,
  không ngắt lượt đang chạy; run đang chờ con được đánh thức một lượt (Spec 066 §3). Web chỉ dùng cho việc con (khung luồng) và
  `#n <chữ>`; nút Điều hướng trên dòng lượt của agent gốc đã bỏ 06/10.
- Khe hở: chỉ dẫn tới khi run gốc đang ở **lượt model cuối** (đang viết câu trả lời) không bao giờ được đọc: run xong, chữ
  người gõ nằm trong hội thoại mà không ai làm.

## Cách ngành làm

| Hệ thống | Enter khi agent đang chạy | Xếp hàng | Tin tới muộn |
|---|---|---|---|
| Codex CLI ([steer mode, commit #10690](https://codex.danielvaughan.com/2026/03/29/codex-cli-mid-turn-steering/), [shortcuts](https://codex.danielvaughan.com/2026/04/08/codex-cli-tui-shortcuts-slash-commands/)) | chen vào lượt đang chạy (mặc định từ khi steer lên stable) | Tab | thành lượt kế tiếp |
| Claude Code ([issue #36326](https://claudeissues.com/issue/36326-bug-docs-say-enter-interrupts-mid-task-but-it-only-queues-the-message), [#69124](https://claudeissues.com/issue/69124-feature-request-codex-style-live-steering-inject-input-into-the-in-flight-turn)) | giữ tin, đưa vào ở ranh giới bước kế tiếp; Esc ngắt | (mặc định) | thành lượt kế tiếp |
| Grok Bot (bảng north-star CV-7) | tin trực tiếp đổi hướng lượt | | |

Bài học UX: dừng làm mất ngữ cảnh thì người dùng thôi ngắt agent; chen vào mà giữ phần đã làm thì họ chỉnh hướng thường xuyên
hơn ([tianpan.co](https://tianpan.co/blog/2026-06-02-the-interrupt-ui-that-taught-your-users-to-never-interrupt-the-agent)).
Báo lỗi người dùng của Claude Code cho thấy hai điều phải tránh: tin "đã gửi" mà agent không bao giờ đọc, và không phân biệt
rõ chen vào với xếp hàng.

## Quyết định

1. **Enter = chỉ dẫn, không tạm dừng.** Khi đúng một việc của viewer đang chạy trong hội thoại riêng, Enter gửi chữ làm chỉ
   dẫn cho **run gốc** qua route điều hướng có sẵn (Spec 055 §4). Agent đọc ở bước kế tiếp, giữ mọi phần đã làm; không chờ
   "Đã tạm dừng" (bỏ hướng pause + resume của bản nháp, câu hỏi mở 4). Lý do: một bước, không mất thời gian dừng, đúng như Codex
   và Claude Code.
2. **Alt+Enter hoặc nút "Xếp thành việc mới"** (cạnh nút gửi khi ô có chữ) = tin mới xếp hàng như trước (câu hỏi mở 1). Nút
   có cho chuột và màn cảm ứng (không có phím Alt). Ô trống vẫn là nút Dừng (Esc như cũ).
3. **Run gốc nhận chỉ dẫn** (câu hỏi mở 2): agent gốc giữ kế hoạch; đang chờ con thì được đánh thức một lượt để nhắn việc con
   (`task_message`, Spec 066 §3) hoặc chờ tiếp. Điều hướng riêng một việc con vẫn ở khung luồng của việc đó.
4. **Chỉ dẫn tới sau lượt cuối thành việc kế tiếp.** Run gốc ghi số chỉ dẫn đã đọc khi kết thúc (`runs.guidance_seen_revision`);
   request xong mà còn chỉ dẫn chưa đọc → mỗi tin chỉ dẫn thành một request `queued` mới (cùng requester và agent, số việc `#n`
   mới) mở bằng chính tin đó, trong cùng transaction kết thúc request; audit `run.guidance_follow_up`. Không có khi run bị Dừng,
   lỗi, hủy, hoặc request kết thúc qua đường dọn lỗi. Web ghi "Gửi khi <agent> đã trả lời xong · thành việc #n".
5. **409 thì không mất chữ.** Việc đã xong hoặc đổi trạng thái trước khi chỉ dẫn tới (route trả 409) → web gửi chữ thành tin
   mới.
6. **Giữ hành vi cũ khi:** đang trả lời câu hỏi của agent (chữ là câu trả lời, Spec 030 B3); việc đã tạm dừng (chữ là chỉ dẫn
   kèm Tiếp tục, Spec 045); có file đính kèm trong khung soạn (chỉ dẫn chỉ có chữ, nên thành việc mới); chữ bắt đầu bằng "/"
   (skill) hoặc có "@"; phòng nhóm (tin không "@" là tin giữa người; dùng `#n <chữ>`); việc của người khác (câu hỏi mở 5:
   người có `request.cancel` không phải requester chỉ xếp hàng).
7. **Hiện rõ trong hội thoại.** Tin chỉ dẫn cho run gốc nằm ở luồng chính với nhãn "Điều hướng việc của <agent>" (trước đây bị
   ẩn như tin giữa agent). Placeholder: "Chỉnh hướng <agent> đang làm… (Alt+Enter: xếp thành việc mới)"; nút gửi "Gửi chỉ dẫn
   cho <agent>".

## Phạm vi

### Backend

- `harness/coordination/orchestrator.py`: run kết thúc ghi `guidance_seen_revision` theo state (`_seen_guidance`).
- `persistence/queue.py`: `TurnQueue.follow_up_late_guidance(conn, org_id, request_id)` gọi từ `_transition` khi
  `active → finished`.
- Không migration, không đổi API (route điều hướng, quyền `request.reply` của requester, audit `run.guidance_sent` giữ nguyên).

### Web

- `ConversationView.tsx` (`redirectMode`, `onRedirectRun`, nhãn tin muộn), `ConversationComposer.tsx` (`queueLabel`,
  Alt+Enter, nút xếp hàng), `useConversation.ts` (`steer(…, { fallbackToMessage })`), `conversationTimeline.ts` (chỉ dẫn run
  gốc ở luồng chính), `App.tsx`. Chuỗi vi + en (`conversation.redirect.*`, `steer.lateLabel`).
- `common/ChatComposer.tsx`: dưới 640 px ô nhập chiếm cả dòng trên, công cụ và nút gửi ở dòng dưới (browser pass 375 px: thêm
  nút xếp hàng làm ô nhập một dòng chỉ còn vài chữ mỗi dòng).

## Acceptance

1. Việc đang chạy: Enter gửi chỉ dẫn cho run gốc; run đọc ở lượt kế tiếp; không có tin xếp hàng. *(TypeToRedirect.test.tsx,
   test_type_to_redirect_flow, redirect.spec.ts)*
2. Alt+Enter / nút xếp hàng: tin mới "Chờ · bắt đầu sau việc hiện tại". *(TypeToRedirect.test.tsx, redirect.spec.ts)*
3. Chỉ dẫn trong lượt cuối → việc mới `#n+1` mở bằng tin đó, objective là chỉ dẫn, history có câu trả lời trước; chỉ dẫn đã đọc
   không tạo việc mới. *(test_type_to_redirect_flow, redirect.spec.ts)*
4. 409 → tin mới; không có `fallbackToMessage` (Điều hướng việc con) → lỗi như cũ. *(TypeToRedirect.test.tsx)*
5. Đang trả lời câu hỏi, đã tạm dừng, có file, "/skill", phòng, không có việc chạy: hành vi cũ. *(TypeToRedirect.test.tsx)*
6. Browser: `tests/e2e/redirect.spec.ts` (`@goal:H2`, `@ns:CV-7`).

## Ngoài phạm vi

- Ngắt lời gọi model/tool đang chạy (Spec 045 câu hỏi mở 1): chỉ dẫn vẫn chờ bước đang chạy xong.
- Chỉ dẫn kèm file.
- Chỉnh hướng trong phòng nhóm bằng Enter (giữ `#n <chữ>` và "Áp dụng").

## Kết quả review

Thay bản nháp 02/10/2026; quyết định ở trên theo chấp thuận chung 21/10/2026.
