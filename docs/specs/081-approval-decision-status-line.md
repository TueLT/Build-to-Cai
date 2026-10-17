# SPEC 081 — Quyết định của phiếu duyệt xuống dòng trạng thái cuối thẻ

- Trạng thái: **Đã duyệt, đã triển khai** (nhánh `claude/project-thread-ke2vng`)
- Issue/PR: bổ sung liên kết
- Owner và nhóm phối hợp: FE
- Người/ngày phê duyệt: owner (Hoang Phong), 16/10/2026; câu hỏi còn mở dùng đề xuất mặc định (mục "Quyết định").
- Quyết định nền: [Spec 054](054-approval-modes-and-live-progress.md) §6 (tin xin duyệt mang quyết định của chính phiếu đó),
  [Spec 062](062-plan-step-cards-parallel-tasks.md) (thẻ kế hoạch, thẻ bước), [ADR 014](../decisions/014-approval-classifier-auto-mode.md)
  (bộ duyệt tự động).

## Bối cảnh

Ghi chú của owner: *"approved by you" move down to "done"*. Chỗ duy nhất hiện "đã được bạn duyệt" là tin xin duyệt
(ask-card) trong luồng chat chính. Nhãn quyết định nằm ở dòng trên cùng của thẻ, còn kết quả ("✓ Đã thực hiện", "Đã gửi
cho X · Đang chờ X nhận") nằm ở cuối thẻ: người đọc phải ghép hai chỗ. Owner chốt đây chỉ là thay đổi UI của luồng chat
chính.

Chuẩn ngành (Slack approvals, Vercel AI SDK tool approval, Teams Approvals): sau khi quyết, thẻ yêu cầu thu lại thành
**một dòng trạng thái** ghi kết quả và người quyết; không sinh tin mới.

## Mục tiêu

1. Phiếu đã quyết định có **một dòng trạng thái ở cuối thẻ**: kết quả · quyết định.
2. Dòng trên cùng chỉ còn ngữ cảnh (link "Xem trao đổi" của agent con); không có gì thì ẩn.
3. Người duyệt, bộ duyệt tự động và người khác trong phòng dùng chung một kiểu dòng, chỉ khác chữ.
4. Thẻ kế hoạch: dòng ai duyệt nằm dưới các thẻ bước.

## Ngoài phạm vi

- Backend, API, cách lưu quyết định (`message.decision` giữ nguyên). Ngoại lệ: mục "Bổ sung: kết quả theo trạng thái
  effect" thêm một field chỉ đọc.
- Hộp thư, danh sách việc, ApprovalPanel.
- Giờ duyệt trên dòng ("lúc 10:42") và gộp dòng duyệt của kế hoạch vào dòng tiến độ ("3/3 bước xong · …").

## Hành vi

| Trường hợp | Dòng cuối thẻ (vi) | (en) |
|---|---|---|
| Đã duyệt, effect xong | ✓ Đã thực hiện · bạn đã duyệt | ✓ Done · approved by you |
| Đã duyệt, effect lỗi khi áp (kể cả khi run vẫn xong) | ✕ Không thực hiện được · bạn đã duyệt | ✕ Failed · approved by you |
| Đã duyệt, effect bị từ chối quyền khi áp | ◷ Chờ cấp quyền · bạn đã duyệt | ◷ Waiting for access · approved by you |
| Đã duyệt, effect đã gửi mà không rõ kết quả | ? Chưa rõ kết quả · bạn đã duyệt | ? Outcome unknown · approved by you |
| Đã duyệt, effect chưa áp xong, run chưa xong | ● Đang thực hiện · bạn đã duyệt | ● In progress · approved by you |
| Phiếu không có effect (vd duyệt bước), run xong | ✓ Đã thực hiện · bạn đã duyệt | ✓ Done · approved by you |
| Giao việc cho người | Đã gửi cho X · chờ X nhận · bạn đã duyệt → X đã nhận việc · … → ✓ X đã xong · … | tương tự |
| Từ chối | ✕ Bạn đã từ chối | ✕ Rejected by you |
| Yêu cầu sửa | ↺ Bạn đã yêu cầu sửa | ↺ Changes requested by you |
| Người khác quyết (phòng) | ✓ Đã thực hiện · <tên> đã duyệt; ✕ <tên> đã từ chối | ✓ Done · approved by <name> |
| Đã duyệt, run lỗi/hủy/chưa tải, hoặc tin kế hoạch | ✓ Bạn đã duyệt | ✓ Approved by you |
| Tự duyệt, kết quả trên thẻ phiếu | ✓ Tự duyệt theo quy tắc của bạn · Xem lý do | ✓ Auto-approved by your rules · See why |
| Tự duyệt, kết quả trên chính mục tự duyệt | ✓ Đã thực hiện · tự duyệt theo quy tắc của bạn · Xem lý do | ✓ Done · auto-approved by your rules · See why |
| Tự duyệt, effect lỗi khi áp | ✕ Không thực hiện được · tự duyệt theo quy tắc của bạn · Xem lý do | ✕ Failed · auto-approved by your rules · See why |

- Phiếu đang chờ: không đổi.
- Nhãn theo quyết định của chính phiếu (`message.decision`), không theo lần chờ hiện tại của run (Spec 054 §6).
- Từ chối và yêu cầu sửa màu chữ phụ (lựa chọn của người, không phải lỗi). Chữ quyết định sau dấu "·" màu chữ phụ.
- Giao nhiều việc trên một run: mỗi việc một dòng, quyết định nối sau dòng cuối.
- Thẻ kế hoạch: "Duyệt bởi <tên>", "Đã duyệt thay bạn" và "Bản n chỉ đổi câu chữ… không cần duyệt lại" chuyển xuống dưới
  thẻ bước.

## Quyết định (mặc định khi chưa Q&A)

- Làm cả thẻ kế hoạch (cùng luồng chat chính, cho nhất quán).
- Dòng trên cùng không giữ chữ quá khứ "đã xin bạn duyệt".
- Không có giờ duyệt.
- "Đang thực hiện" hiện cho mọi trạng thái run chưa kết thúc, kể cả run đang chờ một phiếu hay câu hỏi khác.

## Phạm vi file/module

`apps/web/src/components/workspace/StatusLine.tsx` (mới: `StatusLine`, `OutcomeStatus`, `DECISION_MARK`),
`ConversationView.tsx` (ask-card, `effectOutcome`), `AutoApprovalNote.tsx`, `PlanCard.tsx`, `apps/web/src/i18n/locales/vi.ts`,
`en.ts`, test tương ứng.

## Bổ sung: kết quả theo trạng thái effect

Lần chạy e2e cuối thấy thẻ ghi "✓ Đã thực hiện" khi effect đã duyệt áp lỗi (vd `template_update` gặp Template đã đổi):
dòng kết quả đọc trạng thái run, mà run vẫn `succeeded` vì agent được báo lỗi rồi trả lời tiếp. Sửa:

- `MessageDecisionView.effect_status` và `AutoApprovalNoteView.effect_status` (`EffectStatus | None`): trạng thái effect của
  đúng phiếu (proposal + revision, bảng `effects`); None khi phiếu không phải effect hoặc effect chưa tới bước áp.
- Web đọc `effect_status` trước: `succeeded` → "Đã thực hiện" (kể cả khi run sau đó lỗi), `failed` → "Không thực hiện
  được" (màu đỏ), `waiting_access` → "Chờ cấp quyền", `unconfirmed` → "Chưa rõ kết quả"; `pending`/`executing` → "Đang
  thực hiện" khi run chưa xong. Không có `effect_status` thì như cũ (theo run).
- Việc giao cho người vẫn theo trạng thái task; giao việc lỗi khi áp không có task nên rơi vào dòng "Không thực hiện được".
- Event `effect.status_changed` đã có làm web đọc lại tin, nên dòng đổi ngay khi effect xong hoặc lỗi.

## Dependency và contract

Thêm field chỉ đọc `effect_status` vào `MessageDecisionView`, `AutoApprovalNoteView` (mục bổ sung ở trên); còn lại không
đổi. Khóa i18n mới: `chat.outcome.failed|waitingAccess|unconfirmed` (bổ sung), và: `chat.outcome.running|waitingAccept|autoApproved`,
`conversation.ask.decided.approve|lead.{approve,reject,revise}|leadYou` (bỏ `decided.reject`, `decided.revise` cũ).
`data-testid` giữ `asked-by`, `effect-outcome` (thêm `data-status` done/running/failed/waiting_access/unconfirmed),
`handoff-status`; mới `decision-status`,
`decided-by`.

## Acceptance criteria

- Phiếu đã duyệt, run xong: đúng một dòng ở cuối thẻ ghi kết quả và người duyệt; dòng trên không còn "đã được bạn duyệt".
- Từ chối / yêu cầu sửa: dòng cuối ghi đúng quyết định, không có kết quả.
- Phòng: A duyệt, B xem → B thấy "<A> đã duyệt".
- Chế độ Tự động: dòng tự duyệt cùng vị trí, cùng kiểu với dòng người duyệt.
- Phiếu đang chờ: không đổi.
- Thẻ kế hoạch: dòng duyệt nằm sau thẻ bước.
- Khóa i18n đủ vi/en (`i18n/keys.test.ts`).
- Phiếu đã duyệt mà effect lỗi khi áp: dòng cuối "✕ Không thực hiện được · bạn đã duyệt", không có "Đã thực hiện".

## Verification

- Đã chạy: `npx vitest run src/components/workspace/ConversationView.test.tsx src/components/workspace/PlanCard.test.tsx
  src/components/workspace/AutoApprovalNote.test.tsx src/i18n/keys.test.ts` (139 pass); `npm run build` pass; `npm test`
  toàn bộ (kết quả ghi ở PR).
- Chưa làm: xem tay ở `npm run dev:all` với một effect cần duyệt.

## Kết quả review

Chờ review của owner trên PR.
