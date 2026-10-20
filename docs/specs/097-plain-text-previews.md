# SPEC 097 — Chữ xem trước một dòng không còn markdown

- Trạng thái: **Approved** 20/10/2026. Owner duyệt hướng đề xuất ("yes to all") và yêu cầu triển khai, merge, deploy.
- Issue/PR: #230
- Owner và nhóm phối hợp: FE
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, 20/10/2026 (trong thread)
- Nghiên cứu: `/mnt/project-files/specs/drafts/ux-r228-spec-notes.md` §9 (Notion `plain_text`, Teams `previewText` 150 ký
  tự, Primer truncation).
- Liên quan: [Spec 096](096-todo-list-and-notification-lifecycle.md) (cùng sửa widget và chuông).

## Bối cảnh

UX test trên prod sau PR #228 (finding 9): dòng tóm tắt câu hỏi đang chờ trên banner hội thoại hiện nguyên markdown
(`**`, backtick, `- `). Không có helper chung đổi markdown thành chữ thường; khoảng 12 chỗ xem trước hiện chữ thô: banner
(`PinnedTasks.tsx`, `ConversationView.tsx`), "Cần bạn xử lý", chuông, trang Tasks, Inspector, hồ sơ agent, activity,
agent threads, run timeline, tiêu đề việc trong phòng, danh sách ticket. `shortTaskTitle` (`StepCards.tsx`) chỉ bỏ vài
ký hiệu.

## Mục tiêu

Mọi chỗ xem trước một dòng hiện chữ thường, cắt gọn ở ranh giới từ, chữ đầy đủ vẫn mở được bằng một thao tác.

## Ngoài phạm vi

- Không đổi chữ lưu ở backend (summary, objective giữ nguyên markdown) và chỗ hiện đầy đủ (câu trả lời, chi tiết).
- Không thêm thư viện.

## 1. Helper

- `previewText(text, max = 150)` trong `apps/web/src/components/workspace/displayText.ts`:
  - bỏ code fence (giữ nội dung), backtick inline, `**`, `__`, `*`/`_` nhấn mạnh, `~~`, đầu dòng `#`, `>`, `-`, `*`, `+`,
    số thứ tự `1.`; link `[nhãn](đích)` (kể cả `cai:`) → nhãn; ảnh `![alt](…)` → alt; thẻ HTML; ký tự `|` của bảng;
    mã trích dẫn (như `stripCitations`);
  - gộp mọi khoảng trắng và xuống dòng thành một dấu cách;
  - dài hơn `max` thì cắt ở ranh giới từ gần nhất và thêm "…".
- `shortTaskTitle` dùng helper này rồi giữ luật câu đầu và 60 ký tự của nó.

## 2. Chỗ dùng

Banner câu hỏi đang chờ và tiêu đề dự phòng của banner, `ActionWidget`, `NotificationBell`, `WorkspaceView`, `TasksView`,
`Inspector`, `RegistryAgentProfile`, `ActivityBlock`, `AgentThreads`, `RunTimeline`, tiêu đề việc đang chạy trong phòng,
`TicketsView` (tiêu đề trong danh sách). Chỗ đang có `title`/tooltip giữ chữ đầy đủ (đã bỏ markdown) để rê chuột xem.

## Phạm vi file/module

`apps/web/src/components/workspace/displayText.ts` và các file ở §2, `StepCards.tsx`, test tương ứng.

## Dependency và contract

Không đổi API. Spec 096 cùng sửa `PlatformWidgets.tsx` và `NotificationBell.tsx`; thread nào merge sau thì merge `main`
vào nhánh mình và giữ cả hai thay đổi.

## Acceptance criteria

1. ``previewText('**Xe 51A** cần `bảo dưỡng`:\n- lốp\n- phanh [xem](cai:ticket/3)')`` → `Xe 51A cần bảo dưỡng: lốp phanh xem`.
2. Chữ 400 ký tự → ≤ 151 ký tự, kết thúc bằng "…", không cắt giữa từ.
3. Banner câu hỏi đang chờ không còn `**`, backtick hay `- `.
4. Mọi chỗ ở §2 dùng helper (test hoặc rà soát code).

## Verification

- Vitest cho `previewText` (các ca ở §1) và một test render cho banner.
- Browser pass (Playwright): banner câu hỏi có markdown, trang chủ và chuông hiện chữ thường.

## Kết quả review

Triển khai ở PR #230 (20/10/2026):

- `previewText` trong `displayText.ts`; `max = Infinity` cho chữ đầy đủ không markdown ở tooltip. `shortTaskTitle` lấy dòng
  đầu có chữ sau `previewText`, giữ luật câu đầu và 60 ký tự, cắt ở ranh giới từ.
- Mọi chỗ ở §2 dùng helper. Dòng phụ câu hỏi trên thẻ việc ghim cắt phần câu hỏi (giữ ngoặc kép), tooltip là cả câu.
- Thêm ngoài danh sách §2 vì cùng mục tiêu: tiêu đề hội thoại ở sidebar, widget hội thoại gần đây, trích câu hỏi ở câu
  trả lời, menu `#`, tiêu đề chi tiết việc trong Inspector (chữ đầy đủ, chỉ bỏ markdown).
- Kiểm chứng: Vitest (`displayText`, `StepCards`, thẻ ghim, dòng câu hỏi trong phòng, `ActionWidget`, chuông,
  Inspector); browser pass trên DB tạm với model scripted (thẻ ghim, trang chủ, chuông, Tasks, Inspector, sidebar).
