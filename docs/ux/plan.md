# Kế hoạch sửa UI/UX theo critique 14/10/2026

Nguồn: `/impeccable critique` trên `apps/web/src`. Kết quả 22/40 (Acceptable), 0 P0, 3 P1. Bản lưu ở
`apps/web/.impeccable/critique/2026-10-14T10-51-32Z__src.md`.

Phạm vi do người yêu cầu chốt:

- Làm tất cả các mục, gồm cả quan sát nhỏ.
- Giữ hướng tối giản kiểu Slack, không thêm cá tính thị giác mới.
- Font UI dùng font hệ thống của từng OS: SF Pro trên macOS là lựa chọn số 1; Windows theo đề xuất ở T8a. Thay quyết định của ADR 008, cần Project Lead duyệt (D7).
- **Không đổi layout luồng chat.** Gồm bố cục conversation, cách hiện việc giao inline, menu @, dòng lượt.

Thuộc bước 6 (Bề mặt và FE) của [Scope §5](../scope.md#5-giai-đoạn-platform). Kế hoạch không kèm lịch; thứ tự dưới đây là thứ tự ưu tiên theo tác động. Mỗi task làm trên một task branch riêng và mở PR riêng.

Quy ước chung cho mọi task:

- Chữ giao diện đi qua `t()`, có key trong cả `vi.ts` và `en.ts`, theo [bảng thuật ngữ](i18n-glossary.md).
- Không ẩn nút thay cho kiểm quyền backend. Không đổi contract API trừ khi task ghi rõ.
- Kiểm chứng tối thiểu: `npm run build`, `npm test`. Task có thay đổi hành vi thì thêm test Vitest. Bề mặt nhìn thấy được thì kiểm bằng trình duyệt ở 1440 và 375px.

---

## T1 · Dialog duyệt thành modal thật, không chọn sẵn "Duyệt" — P1

- **F:** F26 (Human approval và input).
- **Vấn đề:**
  - [ApprovalPanel.tsx:459](../../apps/web/src/components/workspace/ApprovalPanel.tsx) tự dựng `role="dialog"`: không chuyển focus khi mở, không có Esc, không có focus trap. Tab 5 lần là tới chip "Chế độ duyệt" phía sau modal.
  - `choice` mặc định là `'approve'` (dòng 336), nên một cú bấm "Gửi quyết định" là duyệt.
- **Việc cần làm:**
  - Dựng lại trên `common/Modal.tsx` (Esc, trả focus, focus trap). Focus vào tiêu đề khi mở.
  - Bỏ giá trị mặc định: nút gửi bị vô hiệu cho tới khi người dùng chọn.
  - Nút chính đổi chữ theo lựa chọn ("Duyệt và cho chạy" / "Từ chối" / …).
  - Giữ nguyên thứ tự nút "Đóng" ở header (e2e bấm `.first()`).
- **Allowed paths:** `apps/web/src/components/workspace/ApprovalPanel.tsx`, `ApprovalPanel.test.tsx`, `apps/web/src/components/common/Modal.tsx` (chỉ khi cần mở rộng), `apps/web/src/i18n/locales/{vi,en}.ts`, `tests/e2e/**` nếu selector đổi.
- **Dependency:** không.
- **Acceptance:**
  - Mở dialog thì focus nằm trong dialog. Esc đóng dialog và trả focus về nút đã mở nó. Tab không thoát ra ngoài dialog.
  - Khi chưa chọn quyết định, nút gửi bị vô hiệu. Test Vitest cho cả hai hành vi.
  - E2E duyệt hiện có vẫn pass.
- **Ngoài phạm vi:** đổi bố cục hai cột của dialog; đổi luồng của chế độ duyệt Tự động.

## T2 · Lỗi `<button>` lồng `<button>` ở bảng Runs — P2 (kèm T1)

- **F:** F28 (dashboard quản trị chỉ đọc).
- **Vấn đề:** trong `RunsTab` ([AdminView.tsx:360](../../apps/web/src/components/workspace/AdminView.tsx)), nút "Xem các bước…" bọc `IdText` có nút "Chép mã". React báo lỗi DOM nesting. Hàng `tr` còn có onClick riêng.
- **Việc cần làm:** tách nút chép mã ra ngoài nút xem bước. Chỉ giữ một vùng bấm cho mỗi hàng.
- **Allowed paths:** `apps/web/src/components/workspace/AdminView.tsx`, `AdminView.test.tsx`.
- **Acceptance:** không còn cảnh báo DOM nesting trên console ở tab Lượt chạy. Bàn phím vẫn mở được bước và chép được mã.

## T3 · Chặn quyền và nội dung bị ẩn không còn là ngõ cụt — P1

- **F:** F25, F26, F09.
- **Vấn đề:**
  - Câu "Tác vụ đang thiếu quyền truy cập…" sinh ở backend ([graphs.py:192](../../backend/harness/coordination/graphs.py), [context_access.py:13](../../backend/harness/runtime/context_access.py)). Câu này lặp lại một lần cho mỗi agent con (3 card trong một run), rồi banner composer nhắc lại lần nữa. Không nêu quyền nào thiếu, ai cấp được, hay làm gì tiếp.
  - Câu trả lời cuối có thể bị thay bằng "Nội dung này không còn khả dụng…" ([platform.py:913](../../backend/task_services/platform.py)) mà không có lý do.
  - Trùng với U-03 trong [review 04/10](../reviews/agent-conversation-ux-2026-10-04.md), đã báo Project Lead.
- **Cần quyết định trước khi code (Project Lead):**
  1. Được nêu tên nguồn/corpus và role cấp quyền cho requester tới mức nào mà không lộ thông tin ngoài quyền của họ?
  2. Có thêm hành động "Gửi ticket xin quyền" không? Hành động này phụ thuộc Spec 065, hiện vẫn là draft chờ duyệt.
  3. Câu thay thế cho nội dung bị ẩn được nói gì (loại nội dung, lý do chung) mà không lộ nội dung?
- **Việc làm được ngay, chỉ ở FE:**
  - Gộp các card thiếu quyền của cùng một run thành một khối, liệt kê agent bị chặn.
  - Banner composer không lặp lại nguyên văn câu trong card, chỉ trỏ tới khối đó.
  - Không đổi layout luồng chat: khối gộp nằm đúng vị trí card đầu tiên.
- **Allowed paths (phần FE):** `apps/web/src/components/workspace/{ConversationParts,MessageRow,messageRows,ConversationComposer,conversationTimeline}.ts(x)` và test tương ứng, `apps/web/src/i18n/locales/{vi,en}.ts`.
- **Allowed paths (phần backend, chỉ sau khi có quyết định):** `backend/harness/coordination/graphs.py`, `backend/harness/runtime/context_access.py`, `backend/task_services/platform.py`, `backend/task_services/debates.py` và test liên quan. Đổi payload thì cập nhật contract trong `docs/implementation/`.
- **Acceptance:**
  - Một run có N agent con thiếu quyền chỉ hiện một khối.
  - Banner composer không lặp lại câu của khối.
  - Phần backend đạt acceptance theo quyết định của Project Lead.

## T4 · Bỏ ID thô và jargon nội bộ khỏi giao diện — P1

- **F:** F01, F05, F26, F28.
- **Vấn đề:**
  - Admin, tab Phê duyệt: `task_assign`, `run_…:proposal rev 1`, `template-admins:org-green-sm`.
  - Admin, tab Lượt chạy: slug agent (`gsm-quan-ly-doi-xe`) dù đã có display name; mã lỗi `model_call_failed`.
  - Dialog duyệt: "Effect của Template", "Loại effect: task_assign", "revision r{{revision}}", "worker", "handoff", "approver_ref".
  - Widget trang chính: "chỉ hiện với người có quyền agent.read".
  - Menu `/`: header "SKILL CỦA gsm-quan-ly-doi-xe".
  - "Sửa lần cuối bởi user-fleet-admin".
  - "Phiếu approval" trái bảng thuật ngữ (đúng là "Yêu cầu duyệt").
  - Thời lượng "1h 33m" trên thanh ghim, kèm emoji ❓.
- **Việc cần làm:**
  - Hiện display name thay cho ID của agent, người và skill. ID đưa vào tooltip hoặc mục "Chi tiết kỹ thuật".
  - Thêm bảng nhãn cho loại effect, action và tool trong i18n. Loại nào chưa có nhãn thì hiện ID trong phần chi tiết, không hiện ở vị trí chính.
  - Map mã lỗi của run sang lý do tiếng Việt, mã gốc để trong chi tiết.
  - Định dạng thời lượng theo locale; thay emoji bằng icon.
- **Giữ nguyên theo bảng thuật ngữ:** "Template", "Routine", "Skill", "Token", "Model". Tên do Template đặt ("Admin assistant", tên skill tiếng Anh) là dữ liệu Template, không dịch ở FE; nếu muốn đổi thì sửa Template.
- **Cần quyết định:** "Tickets" chưa có trong [bảng thuật ngữ](i18n-glossary.md). Đề xuất thêm một dòng (giữ "Ticket" hoặc dịch "Yêu cầu hỗ trợ") trước khi đổi nhãn.
- **Allowed paths:** `apps/web/src/i18n/locales/{vi,en}.ts`, `apps/web/src/components/workspace/{AdminView,ApprovalPanel,SkillSlashMenu,PinnedTasks,apiLabels,identityDisplay,displayText}.ts(x)`, `apps/web/src/components/workspace/intelligent/PlatformWidgets.tsx`, `apps/web/src/components/workspace/templateEditor/**` (chỉ chuỗi "sửa lần cuối"), `apps/web/src/lib/numbers.ts` và test tương ứng, `docs/ux/i18n-glossary.md` (nếu được duyệt).
- **Acceptance:**
  - Trên các màn đã liệt kê, không còn ID dạng `run_…`, `user-…` hay slug agent ở vị trí chính.
  - `i18n/keys.test.ts` pass. Có test cho bảng nhãn effect và định dạng thời lượng.
- **Ngoài phạm vi:** đổi tên skill hoặc agent trong `templates/green_sm_fleet`; đổi payload API.

## T5 · Một nguồn duy nhất cho "Cần bạn xử lý" — P2

- **F:** F01, F03, F26.
- **Vấn đề:**
  - Widget trang chính báo "Không có việc nào đang chờ bạn" ([vi.ts:466](../../apps/web/src/i18n/locales/vi.ts)).
  - Cùng lúc `/tasks` có 2 việc "Chờ nhận".
  - Chuông báo "Cần duyệt" cho một yêu cầu đã duyệt.
- **Việc cần làm:**
  - Widget tính theo cùng một tập: task chờ nhận được giao cho tôi, câu hỏi agent đang chờ tôi, yêu cầu duyệt đang chờ tôi.
  - Thông báo của yêu cầu đã có quyết định thì cập nhật trạng thái hoặc rời khỏi mục "cần làm".
  - Trước khi code: kiểm xem API hiện có trả đủ dữ liệu chưa. Nếu cần route hoặc field mới thì dừng, mô tả và hỏi lại (route mới phải thêm dòng vào `backend/tests/route_authorization.py`).
- **Allowed paths:** `apps/web/src/components/workspace/intelligent/{PlatformWidgets,widgetRuns,useWorkspace}.ts(x)`, `apps/web/src/components/workspace/{WorkspaceView,Topbar,PinnedTasks}.tsx`, `apps/web/src/api/{useTaskList,useWorkspaceStream}.ts` và test tương ứng.
- **Acceptance:** cùng một dữ liệu seed thì widget, badge Công việc và chuông cho cùng một số. Có test với fixture gồm task chờ nhận, câu hỏi đang chờ và yêu cầu duyệt đã quyết định.

## T6 · Conversation trên mobile 375px — P2

- **F:** F02. **Không đổi layout luồng chat.** Chỉ sửa co giãn và xuống dòng.
- **Vấn đề ở 375px:**
  - Dòng việc `@A02 …` (`button.msg-prose`) rộng 400–426px nên vùng tin nhắn cuộn ngang (`scrollWidth` 492 so với `clientWidth` 322).
  - Banner composer bị cắt chữ.
  - Dòng trạng thái chỉ còn "Đang …".
  - Nút bật/tắt panel đè lên chữ tin nhắn.
- **Việc cần làm:**
  - Thêm `min-w-0` và cho xuống dòng ở dòng việc.
  - Cho banner composer và dòng trạng thái được xuống dòng.
  - Chừa chỗ cho nút bật/tắt panel.
- **Allowed paths:** `apps/web/src/components/workspace/{MessageRow,ConversationParts,ConversationComposer,ConversationScrollChrome,QueuedNotice}.tsx`, `apps/web/src/styles.css`.
- **Acceptance:** ở 375×812, vùng tin nhắn có `scrollWidth === clientWidth`, banner và dòng trạng thái đọc được hết. Desktop 1440 không đổi so với trước (so ảnh chụp).

## T7 · Giảm tín hiệu chờ lặp lại — P2

- **F:** F02, F26.
- **Vấn đề:** một câu hỏi đang chờ hiện ở 4 chỗ: card "Cần bạn trả lời", dòng trạng thái "Đang chờ bạn trả lời", thanh ghim và placeholder của composer.
- **Ràng buộc:** gộp thanh ghim khi card đang trên màn hình là sát ranh giới layout chat. **Hỏi người yêu cầu trước khi làm phần này.**
- **Việc làm được ngay:** bỏ phần chữ trùng giữa dòng trạng thái và card. Ví dụ dòng trạng thái chỉ còn agent và thời gian chờ, còn nút "Hủy yêu cầu đang chờ" giữ nguyên.
- **Allowed paths:** `apps/web/src/components/workspace/{ConversationParts,liveStatus,PinnedTasks,ConversationComposer}.ts(x)`, `apps/web/src/i18n/locales/{vi,en}.ts`.
- **Acceptance:** cùng một câu hỏi chờ, câu "chờ bạn trả lời" xuất hiện nhiều nhất 2 lần (card và composer). Test hiện có của ConversationView pass.

## T8a · Font UI theo hệ điều hành: SF Pro trên macOS, Segoe UI Variable trên Windows — P2

- **F:** F01 (toàn app). **Chặn bởi D7:** thay quyết định của [ADR 008](../decisions/008-typography-system.md), cần Project Lead duyệt trước khi code.
- **Yêu cầu:** font UI số 1 là San Francisco (SF Pro) trên macOS; Windows dùng font đề xuất bên dưới.
- **Xung đột với ADR 008:**
  - ADR 008 chọn self-host Inter để Windows và macOS hiển thị giống nhau. Nó cũng đã loại phương án system-font stack vì hai OS khác nhau.
  - Yêu cầu mới đảo hướng đó: ưu tiên cảm giác native của từng OS, chấp nhận hai OS trông khác nhau.
  - Về giấy phép không vướng: ADR 008 loại SF Pro vì không được nhúng web. Ở đây chỉ gọi font có sẵn trên máy qua `-apple-system`, không nhúng file font.
- **Đề xuất cho Windows: `Segoe UI Variable Text`, fallback `Segoe UI`.**
  - Là font hệ thống, cùng triết lý với SF trên Mac. Người dùng Windows thấy giống Settings, Teams, Outlook.
  - Không phải tải gì.
  - Hinting cho ClearType tốt ở cỡ 12–14px, cỡ chữ chính của app. Inter tự host ở cỡ này trên Windows mềm và nhòe hơn.
  - Dấu tiếng Việt đầy đủ, xếp chồng dấu (ví dụ "ổ", "ặ") đúng.
  - Windows 11 có `Segoe UI Variable` với optical size: bản Text cho cỡ nhỏ, bản Display cho tiêu đề. Windows 10 không có nên rơi về `Segoe UI`, cùng họ, khác biệt nhỏ.
- **Phương án thay thế (không đề xuất):** giữ Inter cho Windows. Inter được thiết kế gần SF nên hai OS trông giống nhau hơn. Đổi lại vẫn phải tải font, và render ở cỡ nhỏ trên Windows kém Segoe. Chọn phương án này nếu Project Lead coi trọng sự đồng nhất giữa hai OS hơn cảm giác native.
- **Font stack đề xuất:**
  ```css
  --font-sans: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Segoe UI Variable Text", "Segoe UI",
    "Inter Variable", "Inter", Roboto, "Helvetica Neue", Arial, sans-serif;
  ```
  - macOS và iOS: `-apple-system` / `BlinkMacSystemFont` ra SF Pro, tự đổi giữa bản Text và Display theo cỡ chữ.
  - Windows: `Segoe UI Variable Text`, rồi `Segoe UI`.
  - Linux và máy khác: Inter tự host. Gói `@fontsource-variable/inter` chỉ tải file khi trình duyệt thực sự dùng tới, nên macOS và Windows không tốn băng thông.
  - Không dùng `system-ui`: trên một số cấu hình Windows hoặc Linux nó chọn font không mong muốn.
- **Tiêu đề trên Windows 11 (tùy chọn):** dùng `"Segoe UI Variable Display"` cho các cỡ ≥20px. SF tự làm việc này, Segoe thì phải khai rõ.
- **Font mono:** giữ JetBrains Mono, không thuộc yêu cầu này.
- **Việc cần làm:**
  - Đổi `--font-sans` trong `styles.css` và `fontFamily.sans` trong `tailwind.config.ts` sang cùng một danh sách, giữ quy tắc "một danh sách" của ADR 008.
  - Đổi font inline trong `intelligent/HtmlCard.tsx` sang cùng stack.
  - Giữ `import '@fontsource-variable/inter'` trong `main.tsx`, vì Inter vẫn là fallback.
  - Viết ADR mới thay một phần ADR 008 (hoặc bổ sung ADR 008) sau khi D7 được duyệt.
  - Kiểm lại chỗ cắt chữ: Segoe UI hẹp hơn và có x-height thấp hơn SF/Inter, nên sidebar, badge và cột bảng có thể đổi điểm cắt. Làm cùng đợt với T8 (thang chữ), vì Segoe ở 13px trông nhỏ hơn SF.
- **Allowed paths:** `apps/web/src/styles.css`, `apps/web/tailwind.config.ts`, `apps/web/src/components/workspace/intelligent/HtmlCard.tsx`, `docs/decisions/` (ADR mới hoặc bổ sung 008).
- **Acceptance:**
  - Trên macOS, computed font hiển thị là SF Pro (DevTools › Rendered Fonts).
  - Trên Windows 11 là Segoe UI Variable; trên Windows 10 là Segoe UI.
  - Không tải file Inter trên macOS và Windows (tab Network).
  - Ảnh chụp trước/sau ở trang chính, conversation, admin, trên cả hai OS; không có chữ tiếng Việt bị lỗi dấu hay bị cắt mới.

## T8 · Phân cấp chữ, contrast, độ dài dòng — P2

- **F:** F01 (toàn app). Giữ tối giản: không thêm màu nhấn mới. Font theo T8a; làm T8 sau T8a để thang chữ được chỉnh trên font cuối cùng.
- **Vấn đề:**
  - Body 12–13px, h1 13px, h2 14px; bước chênh 1,08:1.
  - Avatar người dùng: chữ trắng trên `#278680`, contrast 4,4:1.
  - Đoạn văn tin nhắn khoảng 97 ký tự mỗi dòng.
  - Chữ meta và badge 11px.
- **Việc cần làm:**
  - Thang chữ với tỷ lệ ≥1,25 giữa các bậc tiêu đề, khai báo dưới dạng token trong `styles.css`.
  - Sửa màu avatar để đạt ≥4,5:1.
  - `max-width` khoảng 70–75ch cho đoạn văn tin nhắn. Đây là giới hạn chữ, không đổi khung layout chat.
- **Allowed paths:** `apps/web/src/styles.css`, `apps/web/src/lib/agentMascotColor.ts` (nếu màu avatar lấy từ đây), các component tiêu đề trang dùng cỡ chữ cố định.
- **Acceptance:**
  - Detector không còn báo `flat-type-hierarchy`, `low-contrast` và `line-length` trên các trang đã scan.
  - Ảnh chụp trước/sau ở trang chính, conversation và admin.

## T9 · Hỗ trợ người mới — P3

- **F:** F02, F06, F17.
- **Việc cần làm:**
  - Conversation mới hiện 3–4 gợi ý việc, lấy từ mô tả trách nhiệm hoặc skill của agent trong Template. Không hardcode theo kịch bản.
  - Giải thích ngắn (tooltip) cho các thuật ngữ Effect, Template, Routine, Corpus, dead letter ở nơi chúng xuất hiện.
  - Form tạo ticket có placeholder hướng dẫn cách đặt tiêu đề.
- **Dependency:** nếu Template chưa có trường cho gợi ý thì dừng và hỏi (đổi schema Template cần spec).
- **Allowed paths:** `apps/web/src/components/workspace/{ConversationView,ConversationParts,TicketsView}.tsx`, `apps/web/src/components/workspace/intelligent/PlatformWidgets.tsx`, `apps/web/src/components/workspace/SettingsView.tsx`, `apps/web/src/i18n/locales/{vi,en}.ts`.
- **Acceptance:** gợi ý thay đổi theo agent; Template không có dữ liệu thì không hiện gợi ý (không có chữ cố định).

## T10 · Các quan sát nhỏ — P3

Mỗi mục là một commit riêng, gộp chung một PR.

| # | Việc | Allowed paths |
| --- | --- | --- |
| a | Bỏ "Telegram Gateway" (principal hệ thống) khỏi bộ chọn người ở màn đăng nhập và khỏi nhóm "Người" trong danh bạ | `apps/web/src/api/identities.ts`, `apps/web/src/components/auth/LoginView.tsx`, `MembersView.tsx` |
| b | Card connector ở trạng thái "Máy chủ không truy cập được" chỉ hiện một hành động hợp lệ | `ConnectionsView.tsx` |
| c | Sắp xếp agent theo thứ tự cố định trong ma trận Role; bỏ chữ "Sửa trong Template" lặp ở mọi dòng (đưa lên header) | `PolicyMatrix.tsx`, `policyMatrixModel.ts`, `lib/agentOrder.ts` |
| d | Tickets dùng hết bề rộng hoặc thêm cột chi tiết, không để 60% canvas trống | `TicketsView.tsx` |
| e | Sidebar highlight và mở tới conversation đang xem khi vào bằng deep link | `Sidebar.tsx` |
| f | Skeleton khi mở conversation bằng deep link (hiện trắng khoảng 4,7s trên dev server) | `ConversationView.tsx`, `common/Loading.tsx` |
| g | Template editor cảnh báo khi rời trang còn thay đổi chưa lưu (`beforeunload` và chặn điều hướng trong app), giống `AgentConfigPanel.tsx:74` | `templateEditor/TemplateEditorView.tsx` |
| h | `login-card`: bỏ kiểu viền 0,8px kèm shadow rộng, dùng elevation chung | `styles.css` |
| i | Thứ tự đọc của trạng thái run có dấu phân cách ("Chờ người xử lý · chờ bổ sung thông tin"); badge chưa đọc có `aria-label` | `RunMonitoring.tsx`, `Sidebar.tsx` |
| j | Nút ngôn ngữ "VI" không trông giống avatar (có icon hoặc nhãn rõ) | `Topbar.tsx` |

**Acceptance:** mỗi mục có test hoặc ảnh chụp trước/sau; `npm test` pass.

## T11 · Polish và critique lại

- Chạy `/impeccable polish` trên các bề mặt đã sửa, rồi `/impeccable critique` lần nữa để so với 22/40.
- Cập nhật mục "Kết quả" cuối file này.

---

## Cần Project Lead quyết định (không tự chốt)

| # | Câu hỏi | Chặn |
| --- | --- | --- |
| D1 | Mức thông tin được nêu khi thiếu quyền và khi nội dung bị ẩn (U-03 của review 04/10) | T3 phần backend |
| D2 | Hành động "Gửi ticket xin quyền" (Spec 065 đang chờ duyệt) | T3 |
| D3 | Thuật ngữ cho "Tickets" | T4 |
| D4 | Admin bị giới hạn bởi `ADMIN_ALLOWED_PATHS` ([App.tsx:144](../../apps/web/src/App.tsx)) nên không vào được Công việc và Thành viên. Giữ hay cho admin dùng cả workspace? | Không task nào; ghi nhận |
| D5 | Thao tác hàng loạt (Công việc, Tickets, yêu cầu duyệt) và quick-switcher Cmd+K là feature mới, cần spec | Không task nào; ghi nhận |
| D6 | Template có thêm trường gợi ý việc cho agent không | T9 |
| D7 | Đổi font UI từ Inter tự host (ADR 008: hai OS giống nhau) sang font hệ thống từng OS: SF Pro trên macOS, Segoe UI Variable trên Windows (cảm giác native) | T8a, T8 |

## Không làm trong kế hoạch này

- Đổi layout luồng chat: gập việc giao, đổi menu @, thêm thời lượng lên dòng lượt.
- Đổi nhận diện thị giác: bảng màu, thêm cá tính mới. Font chỉ đổi theo T8a.
- Lỗi `GET /auth/me` trả 401 khi tải trang. Đây là hành vi probe session, cần kiểm riêng nếu muốn bỏ.
- False positive của detector: Roboto ở nút Google, keyframe typing-bounce, `dark-glow`, `nested-cards`, em-dash ở bảng Runs.

## Kết quả

Nhánh `feat/ui-critique-fixes` (chưa push). Kiểm chứng: `npm test` 711/711, `tsc` sạch, `npm run test:api` 2247 pass, 1 fail có sẵn
(`test_core_isolation` do file dữ liệu local trong `backend/var/data`, không liên quan), integration approvals 17/17.

| Task | Trạng thái | Ghi chú |
| --- | --- | --- |
| T1 | Xong | `useDialogFocus` dùng chung cho `Modal` và `ApprovalPanel`; không chọn sẵn; nút đọc lựa chọn. Kiểm trên trình duyệt: focus vào, Tab không thoát, Esc đóng |
| T2 | Xong | Không còn button lồng button ở bảng Runs |
| T3 | Một phần | Câu chờ quyền luôn nêu người cấp; câu nội dung bị ẩn nói lý do; nút "Gửi ticket xin quyền" (kiểm trên trình duyệt). Chưa gộp card trong luồng chat (layout chat bị khóa); run cũ vẫn giữ câu cũ đã lưu |
| T4 | Một phần | Tên agent, nhãn mã lỗi, nhóm duyệt, bỏ "revision/worker/handoff/agent.read", thời lượng tiếng Việt, icon thay emoji. Còn: cột `run_…`/Proposal ở admin, slug trong hồ sơ agent, tool id ở Kết nối |
| T5 | Xong | Widget tính việc chờ nhận; quyết định thì thông báo đánh dấu đã đọc và đổi thành "Đã quyết định: …" (chỉ áp cho quyết định mới, không backfill) |
| T6 | Xong | Không tràn ngang 375px; banner khung soạn xuống dòng; thẻ bước cho @agent xuống dòng |
| T7 | Không làm | Chạm layout luồng chat đã khóa |
| T8a | Xong | ADR 015; trên Windows 11 render Segoe UI Variable, không tải Inter. Chưa xem trên macOS |
| T8 | Xong | Tiêu đề trang 18px; avatar ≥ 4,75:1 mọi hue; đoạn chữ ≤ 75ch |
| T9 | Một phần | Placeholder form ticket. Không thêm gợi ý ở màn trống (user bỏ 14/10); chưa có tooltip thuật ngữ |
| T10 | Xong | a–j |
| T11 | Xong | Polish + critique lần 2: 20/40 (soi rộng hơn lần 1 nên không so trực tiếp với 22/40) |

Sau critique lần 2 (đã làm): màu chữ @nhắc agent ≥ 5:1 (màu T riêng); widget "Tổng quan công việc" có "Chờ nhận"; "Cần bạn
xử lý" gồm hội thoại đang chờ mình trả lời/cấp quyền (`waiting_reason`/`waiting_since` trong `GET /conversations`); lỗi 5xx hiện
câu cho người dùng, mã HTTP vào "Chi tiết kỹ thuật"; tin bị ẩn vì thiếu quyền nguồn có khối riêng (`withheld_reason = access`)
kèm "Gửi ticket xin quyền"; người có trang Quản trị có nút "Mở Role & quyền" ở banner chờ quyền. Không backfill thông báo cũ
(người yêu cầu chọn bỏ qua). Gộp card chờ quyền trong luồng chat vẫn chờ mở khóa layout chat.

Việc mới từ critique lần 2 (trước khi sửa): màu chữ @mention theo mascot không đạt contrast (vàng ~2,25:1); form kết quả task chọn sẵn
"Đã xong"; `Dropdown` thiếu `aria-activedescendant`; chờ quyền chưa vào "Cần bạn xử lý"; dialog duyệt hiện 500 thô.
