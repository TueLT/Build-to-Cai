# SPEC 140 — UX mức thương mại (bước 8 của kế hoạch production)

- Trạng thái: **Approved** 21/10/2026, quyết định theo phê duyệt thường trực của owner ngày 21/10 cho vòng 1 ("Approve
  everything for me while executing the plan"; Q&A của rule 6 được miễn cho kế hoạch này).
- Issue/PR: các PR của bước 8 (bảng ở §12).
- Owner và nhóm phối hợp: FE (chủ), BE (feedback, preference thông báo); phối hợp bước 3 (phiên, dữ liệu), bước 4 (usage,
  BYOK), bước 5 (máy tính của agent), bước 7 (lịch chạy, hoạt động, gửi email/web push).
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026.
- Nghiên cứu: audit UX `/mnt/project-files/reviews/ux-gap-audit/README.md` (28 gap, ảnh chụp, quét axe); north-star map
  của bước 1 `/mnt/project-files/research/north-star/` (bổ sung khi có).
- Kế hoạch: `/mnt/project-files/plans/cai-production-plan.md` §4 (check E1–E6, H2) và §7 (bước 8).

## Bối cảnh

Owner (21/10/2026): "Other than the pieces that need my attention, i want everything else to be production grade
especially the FE UX", lấy Grok Bot (xAI) và dots (OpenAI) làm north star về tính năng và UX nhưng **giữ phong cách hình
ảnh hiện tại** (style Ink, PR #241). Mục tiêu bước 8: chủ một doanh nghiệp nhỏ tự dùng được cAI không cần ai hướng dẫn,
trên máy tính và điện thoại, bằng tiếng Việt hoặc tiếng Anh.

Audit ngày 21/10 trên `main` `5e0a2f1` cho thấy luồng hội thoại, style và layout điện thoại đã tốt; thiếu các lớp mà một
SaaS thương mại luôn có: lần chạy đầu, lỗi thân thiện và trạng thái mất mạng, bảng lệnh và phím tắt, trung tâm tài khoản,
hộp việc cần duyệt, trợ giúp và góp ý, và các check tự động về accessibility, tốc độ, i18n.

## Mục tiêu

1. Người mới vào thấy agent giới thiệu mình và gợi ý việc đầu tiên; có danh sách "Bắt đầu" tới khi xong các bước đầu.
2. Lỗi, mất mạng, không có quyền, trang không tồn tại đều có màn thân thiện kèm đường quay lại; không còn chữ kỹ thuật
   ("danh tính", "Technical details") trước mắt người dùng nghiệp vụ.
3. Tìm và đi tới mọi thứ bằng bảng lệnh (Ctrl/⌘ K) và phím tắt; `?` mở danh sách phím tắt.
4. Cài đặt là trung tâm tài khoản: hồ sơ, tùy chọn (ngôn ngữ, giao diện), thông báo, kết nối, chế độ duyệt, phiên đăng
   nhập, usage, và phần của org (model, khóa provider, dữ liệu).
5. Một hộp "Cần bạn xử lý" gom mọi duyệt, câu hỏi và lựa chọn đang chờ người xem.
6. Trợ giúp, góp ý trong app và link trang trạng thái (E6). Sửa 22/10 (kế hoạch v3: sản phẩm dùng được trước, chưa lo
   quy mô và pháp lý): trang trạng thái công khai hoãn; link vẫn hiện khi có `CAI_STATUS_PAGE_URL`, không cần cho vòng này.
   Không thêm bước chấp nhận điều khoản lúc đăng ký (AD-19 hoãn cùng phần pháp lý của bước 3).
7. Check tự động: axe không có lỗi serious/critical trên trang hành trình (E4), Core Web Vitals và ngân sách bundle (E5),
   key i18n và chữ chưa dịch (i18n).
8. Hành trình J1–J8 chạy được ở vi và en, desktop và mobile (E2, cùng bước 0).

## Ngoài phạm vi

- Không đổi phong cách hình ảnh (màu, font theo ADR 015, logo, mascot, bố cục sidebar + nội dung).
- Không làm backend của phiên, xuất/xóa dữ liệu (bước 3), usage/BYOK (bước 4), lịch chạy, hoạt động nền, gửi email/web
  push (bước 7), máy tính của agent (bước 5). Bước 8 làm UI cuối trên API của các bước đó (§9).
- Không làm app di động native; web responsive là đích cho điện thoại, cài được như app (PWA, D19); app native ở vòng sau.
- Không làm gọi thoại hai chiều với agent (dots có "call"); chỉ đọc chính tả vào ô nhập (§8).

## Quyết định (phê duyệt thường trực 21/10)

| # | Quyết định | Lý do và nguồn |
|---|---|---|
| D1 | Agent tự giới thiệu và gợi ý việc đầu tiên ngay trong hội thoại trống, không dùng tour nhiều bước | dots: "Hi, I'm your dot…", gợi ý cách giúp từ ngữ cảnh. Tour dạng tooltip bị bỏ qua nhiều (NN/g "Onboarding tutorials vs contextual help"); gợi ý ngay chỗ làm việc có hiệu quả hơn |
| D2 | Gợi ý lấy từ Template (`starters` của agent, tùy chọn) rồi tới skill đã bind (tên + mô tả), cuối cùng là mô tả agent; không gọi model để sinh gợi ý | Platform-first: Template quyết định nội dung, core không chứa chữ của kịch bản; không tốn token, không trễ |
| D3 | Danh sách "Bắt đầu" (checklist) trên Trang chính, tính từ dữ liệu thật (đã kết nối tài khoản, đã giao việc, đã có kết quả, đã chọn chế độ duyệt), ẩn được, tự ẩn khi xong | Mẫu checklist của Linear, Slack, Notion; Grok Bot: "Create a Bot, describe the job, and grant access as it asks" |
| D4 | Bảng lệnh Ctrl/⌘ K: đi tới trang, hội thoại, agent, thành viên, việc; thao tác (hội thoại mới, đổi ngôn ngữ/giao diện, trợ giúp, góp ý, đăng xuất). Trang, hội thoại, agent, thành viên, việc tìm trên dữ liệu đã tải; tin nhắn và tệp tìm ở server (`GET /search`, sửa 21/10 theo north-star NV-1, CV-16 "search covers messages"). Khớp không dấu, mọi từ phải có mặt | Chuẩn của Linear, Slack, GitHub, Vercel; tiếng Việt cần khớp không dấu ("tong quan" khớp "Tổng quan"); Grok Bot tìm cả tin nhắn |
| D5 | Phím tắt: Ctrl/⌘ K bảng lệnh, `?` danh sách phím tắt, `/` focus ô nhập, `g` rồi `h`/`t`/`m`/`s`/`i` đi tới Trang chính/Công việc/Thành viên/Cài đặt/Cần xử lý, `n` hội thoại mới. Phím một chữ chỉ chạy khi không gõ trong ô nhập | Kiểu "g then x" của GitHub, Linear, Gmail; WCAG 2.1.4 (phím một ký tự phải tắt được hoặc chỉ chạy khi focus đúng chỗ) |
| D6 | Cài đặt thành trung tâm tài khoản với registry các mục (§4), chia "Cá nhân" và "Tổ chức"; mục nào API chưa có (hoặc 403/404) thì không hiện | Bước 3, 4, 7 thêm mục bằng một dòng registry; không có đường code giả trong build production |
| D7 | Ngôn ngữ và giao diện sáng/tối chuyển sang mục "Tùy chọn"; ngôn ngữ lưu cả ở server (`locale` trong preference) để email và thông báo gửi đúng ngôn ngữ | Người mới tìm ngôn ngữ ở tài khoản, không ở "Giao diện chat"; email của bước 7 cần ngôn ngữ người nhận |
| D8 | Preference thông báo lưu ở server theo người (kênh email, trình duyệt; theo nhóm: duyệt, câu hỏi, kết quả, nhắc tên, ticket, lịch chạy). Trong app luôn bật, và duyệt/câu hỏi không tắt được ở trong app | Nguyên tắc sản phẩm 2: chỗ con người quyết định phải nổi rõ; Slack/Linear cho tắt từng kênh nhưng giữ inbox |
| D9 | Thông báo trình duyệt (Notification API) khi tab ẩn và có thông báo mới qua SSE; xin quyền chỉ khi người dùng bật trong Cài đặt | Grok Bot "comes back when something needs your approval"; xin quyền theo ngữ cảnh (web.dev permission UX) |
| D10 | Hộp "Cần bạn xử lý" là trang `/inbox`: duyệt, câu hỏi, lựa chọn, ticket được trả lời; mục điều hướng có số đếm | dots: Activity gồm "requests for input"; gom một chỗ thay vì chuông + widget + từng hội thoại |
| D11 | Lỗi: error boundary cho từng vùng trang và toàn app (thử lại, về Trang chính, gửi góp ý kèm mã lỗi); banner mất mạng; trang 404; trang "không có quyền" thay banner đỏ thô cho người không có quyền | Mẫu của GitHub, Linear; NN/g "Error message guidelines" (nói chuyện gì xảy ra, làm gì tiếp, không đổ lỗi) |
| D12 | Góp ý trong app: hộp thoại (loại: lỗi, ý tưởng, khác; nội dung; đính kèm đường dẫn trang và phiên bản app), lưu DB, admin xem ở Quản trị; không gửi ra ngoài | E6; dữ liệu ở lại trong org (PDPL), không cần dịch vụ ngoài |
| D13 | Trợ giúp: mục "Trợ giúp" và "Gửi góp ý" trong menu tài khoản ở chân sidebar (sửa 21/10, thay cho nút riêng: chân sidebar giữ gọn, như menu tài khoản của ChatGPT). Trang `/help`: bài hướng dẫn trong app, trung tâm trợ giúp ngoài (`CAI_HELP_CENTER_URL`), phím tắt, góp ý, trang trạng thái (`CAI_STATUS_PAGE_URL`, ẩn khi chưa cấu hình), thông tin phiên bản chép được. URL là cấu hình runtime đọc qua `/auth/config` (sửa 21/10, thay cho `VITE_*`: bản web AWS dựng một lần cho mọi môi trường). Điều khoản và quyền riêng tư thêm khi trang `/legal/*` của bước 3 có | Trang trạng thái là dịch vụ ngoài (owner chọn, ghi ở owner-actions) |
| D14 | Đọc chính tả trong ô nhập bằng Web Speech API của trình duyệt (vi-VN / en-US theo ngôn ngữ giao diện), nút micro chỉ hiện khi trình duyệt hỗ trợ; âm thanh do trình duyệt xử lý, cAI không lưu | Grok Bot: "Type, dictate, or start a voice chat"; không cần backend; nói rõ trong tooltip là trình duyệt xử lý giọng nói |
| D15 | Accessibility: axe-core trong Playwright trên trang hành trình, 0 lỗi serious/critical là cổng merge; sửa lỗi hiện có (2.5.3 Label in Name, tương phản) | E4, WCAG 2.1 AA |
| D16 | Tốc độ: đo LCP, CLS, INP bằng `web-vitals` trên build production (vite preview) với CPU chậm như điện thoại tầm trung trong Playwright (hệ số theo máy chạy test, tối đa 4×, sửa 24/10: trước là 4× cố định); ngân sách JS ban đầu ≤ 300 KB gzip, mỗi chunk tải muộn ≤ 120 KB gzip, test fail khi vượt | E5; ngưỡng "good" của web.dev (LCP ≤ 2,5 s, INP ≤ 200 ms, CLS ≤ 0,1); hiệu chỉnh CPU theo Lighthouse `docs/throttling.md` |
| D17 | i18n: test fail khi thiếu key ở vi hoặc en, khi chuỗi en còn chữ tiếng Việt, khi `t(key, 'mặc định')` có fallback tiếng Việt, và khi JSX có chữ tiếng Việt viết cứng | Bắt lỗi trước người dùng; review chữ tiếng Việt theo `docs/ux/i18n-glossary.md` |
| D18 | Đổi tên hội thoại (PATCH title, migration 0077 `conversations.title`; để trống = tên tự động) tại chỗ ở thanh bên, và tìm hội thoại theo tên lẫn nội dung tin nhắn qua bảng lệnh | Audit G15; Claude/ChatGPT đều có |
| D19 | Bản đồ north-star (H1, 21/10) giao thêm cho bước 8: ON-2, ON-3 (lần đầu vào Trang chính có thẻ "Gặp đội của bạn": các agent của space, mỗi agent một nút bắt đầu; ẩn được; không tour tooltip), AG-4 (ẩn agent khỏi sidebar theo người, lưu server), AC-3 (trạng thái ở sidebar: cần bạn, chưa đọc, đang chạy), CV-2 (dán ảnh/tệp vào ô nhập = đính kèm), CV-12 (mọi tệp agent tạo có thẻ xem trước và tải về), MO-2 (web cài được: manifest + service worker tối thiểu, nút "Cài cAI" trong Trợ giúp), NV-3 (trên điện thoại mở bảng lệnh bằng nút tìm ở thanh trên, lọc theo loại), ST-3 (múi giờ của người dùng trong Tùy chọn, lưu server, dùng cho ngày giờ trong app và routine), ER-2 (chép thông tin phiên bản trong Trợ giúp), ER-3 (link trang trạng thái khi đã cấu hình) | `/mnt/project-files/research/north-star/north-star-map.md` §1, §4; mỗi dòng "this round" cần một browser test gắn tag `@ns:<ID>` |
| D20 | Lỗi API hiện câu cho người dùng (không dùng từ hệ thống) và nút "Sao chép mã yêu cầu" (correlation_id); `onDismiss` thì đóng được. Trang 404 thay cho chuyển thầm; trang "chưa có quyền" cho Quản trị/Tổng quan/Template/Tickets khi probe quyền trả không | ER-1 (Grok Bot "Copy request ID"), G3–G6, G24 |
| D21 | Chữ do server viết theo ngôn ngữ tài khoản của người đọc (§8e): requester cho chữ của lượt worker, từng người nhận cho thông báo, web tự dựng chữ lúc xem; key chỉ model đọc giữ tiếng Việt (sửa 22/10) | E2 đọc chặt: hành trình tiếng Anh phải là tiếng Anh; browser pass bước 9 thấy tiếng Việt ở phiếu duyệt, thông báo, tiến độ. Prompt cache cần chỉ dẫn giống nhau giữa các requester |

## 1. Lần chạy đầu (D1–D3)

- **Giới thiệu của agent.** Hội thoại trống với một agent giữ khung hiện có (mascot vẫy tay, câu chào có tên agent) và
  thêm một dòng "Việc tôi làm: {mô tả}" (mô tả của agent trong Template; thiếu thì không có dòng này), cùng tối đa 4 gợi ý
  dạng nút dưới ô nhập. Phòng không có phần giới thiệu nhưng luôn giữ gợi ý của lead agent để dùng lại; khi bấm, ô nhập có thêm
  `@lead` để gửi thành yêu cầu thay vì tin giữa người. Bấm gợi ý chỉ điền vào ô nhập (không gửi ngay) để người dùng sửa
  trước khi gửi.
- **Nguồn gợi ý** theo thứ tự: `starters` (danh sách chuỗi, tối đa 6, mỗi chuỗi 1–200 ký tự sau khi bỏ khoảng trắng hai
  đầu, không trùng) khai trong agent của Template; không có thì skill đang bind của agent (nhãn là tên skill, mô tả là
  tooltip, bấm thì điền `/{skill_id} ` để người dùng gõ tiếp yêu cầu); không có gì thì không hiện gợi ý. Không có thẻ gợi
  ý chung viết cứng trong core (thẻ chung cũ đã bỏ 14/10). API: `starters` và `skills` (id, tên, mô tả của skill đang
  bind) nằm trong `GET /agents` (`AgentSummary`), vì người dùng thường không có quyền `agent.read` để đọc
  `/agents/{id}/configuration`; template loader validate `starters`. Template `starter` khai 4 gợi ý cho Admin assistant;
  Template `green_sm_fleet` khai 4 gợi ý cho A01 để mở luồng kiểm tra đội xe, xuất Excel và báo lỗi bằng ticket.
- **"Bắt đầu với cAI" trên Trang chính** (thẻ hệ thống đầu Trang chính, dưới lời chào, không phải widget kéo thả):
  - Trái, "Gặp đội của bạn" (ON-2, ON-3): các agent người dùng chạy được (tối đa 4, còn lại gom một dòng), mascot, tên,
    mô tả, nút "Bắt đầu" mở hội thoại mới với agent đó. Agent có `starters` đứng trước, rồi agent có skill, để bước
    "Giao việc" mở agent có gợi ý.
  - Phải, các bước, mỗi bước chưa xong có nút đi tới chỗ làm:
    1. Giao việc đầu tiên cho agent (có hội thoại nào chưa; hội thoại mở sẵn cho routine chưa chạy lần nào không tính, xem
       dưới).
    2. Kết nối tài khoản (chỉ khi danh mục có connector cá nhân đang bật: đã kết nối ít nhất một).
    3. Chọn chế độ duyệt (preference đã lưu ít nhất một lần, `version > 0`).
    4. Xem một kết quả (có task hoàn tất).
  - Ẩn bằng nút "Ẩn" (lưu ở `localStorage` theo người, vì chỉ là tiện ích hiển thị); xong mọi bước thì tự ẩn. Thẻ chỉ vẽ
    khi đã có đủ danh bạ agent, preference và danh mục connector, để không hiện rồi biến mất. Không hiện khi người dùng
    không có quyền vào space hoặc không có agent nào.
  - Routine từ Template mở sẵn một hội thoại cho người giám sát agent đích và bắt đầu tắt (Spec 165 RT-6). Hội thoại đó
    chưa có tin nào tới lần chạy đầu: `GET /conversations` trả `awaiting_routine: true`, web không hiện nó ở thanh bên,
    Trang chính, bảng lệnh và không tính là đã giao việc; nút "Mở" ở Hoạt động vẫn mở được. Chạy lần đầu (theo lịch, bấm
    chạy, webhook) thì hội thoại hiện như mọi hội thoại khác.

## 2. Lỗi, mất mạng, không có quyền (D11)

- `ErrorBoundary` (component chung) bọc nội dung trang (theo `location.key`, đổi trang thì reset) và toàn app. Màn lỗi:
  tiêu đề, một câu, nút "Thử lại", "Về Trang chính", "Gửi góp ý" (điền sẵn mã lỗi); chi tiết kỹ thuật chỉ ở `console`.
- Banner mất mạng: theo `navigator.onLine` và lỗi mạng của `fetch`; "Bạn đang ngoại tuyến. cAI sẽ tự kết nối lại." Có
  mạng lại thì banner đổi sang "Đã kết nối lại" rồi ẩn, dữ liệu đọc lại một lần. Ô nhập vẫn gõ được; nút gửi tắt và nói lý
  do.
- Trang 404 cho đường dẫn không tồn tại (thay chuyển hướng im lặng).
- Không có quyền: route `/admin`, `/overview`, `/template`, `/tickets` khi `GET /me/access` báo không có quyền hiện trang "Bạn không có quyền
  xem trang này" kèm người có thể cấp quyền (admin của org) và nút quay lại; không hiện các bảng lỗi đỏ.
- `ApiStateBanner`: chữ thân thiện theo mã lỗi, nút "Sao chép mã yêu cầu" và nút đóng; "Chi tiết kỹ thuật" (HTTP, mã lỗi)
  thu gọn mặc định cho mọi người, để người dùng gửi đủ thông tin cho quản trị viên (D20).

## 3. Bảng lệnh và phím tắt (D4, D5)

- Component `CommandPalette` (dialog, `role="dialog"` + combobox + listbox theo mẫu ARIA APG), mở bằng Ctrl/⌘ K, nút tìm ở
  sidebar và mục trong menu Trợ giúp. Nhóm kết quả: Đi tới, Hội thoại, Agent, Thành viên, Công việc, Thao tác. Khớp
  không dấu, không phân biệt hoa thường, ưu tiên khớp đầu từ. Mũi tên chọn, Enter mở, Esc đóng và trả focus.
- Dữ liệu: danh sách đã tải (danh bạ, hội thoại, phòng, task trang đầu, mục Cài đặt hiện được). Tin nhắn và tệp:
  `GET /api/v1/search?q=&limit=` (gõ ≥ 2 ký tự, chờ 250 ms) → `{messages:[{message_id, author_ref, created_at, snippet,
  conversation:{conversation_id, kind, room_id, title, target_agent_id}}], files:[{file_id, name, mime_type, created_at,
  conversation}]}`. Server khớp bằng `cai_search_text(lower(...))` (unaccent, migration 0036), mọi từ (AND), mới nhất
  trước; chỉ hội thoại riêng của người xem và phòng họ là thành viên; tin "xem riêng" của người khác và tin/tệp dựa trên
  nguồn họ không đọc được bị bỏ khỏi kết quả (cùng luật với đọc lịch sử, có audit). Chưa có index chữ: truy vấn quét tin
  của các hội thoại đó theo index sẵn có; index trigram (pg_trgm) là bước kế khi lượng tin lớn.
- Mở tin từ kết quả: mở hội thoại, cuộn tới tin và nháy nền (`lib/messageFocus.ts`). Mở tệp: mở hội thoại chứa tệp.
- Lọc theo loại bằng hàng chip (Tất cả, Cuộc trò chuyện, Tin nhắn, Tệp, Agent, Thành viên, Công việc, Trang, Lệnh); trên
  điện thoại bảng lệnh chiếm cả màn hình và mở bằng nút tìm ở thanh trên (NV-3).
- `/` focus ô nhập đang hiện; trang không có ô nhập thì mở bảng lệnh. Ngăn kéo thanh bên trên điện thoại khi đóng là
  `visibility: hidden` (không còn nút ẩn ngoài màn trong thứ tự Tab).
- `ShortcutsDialog` liệt kê phím tắt theo hệ điều hành (⌘ trên macOS, Ctrl nơi khác).
- Hook `useHotkeys` chung: bỏ qua khi đang gõ (`input`, `textarea`, `contenteditable`), khi đang mở dialog, và khi có
  phím bổ trợ không khớp.

## 4. Trung tâm tài khoản (D6–D9)

Registry `apps/web/src/components/settings/sections.tsx`: mỗi mục `{ id, path, group: 'personal' | 'org', labelKey, icon,
element, useVisible? }`. `useVisible` là hook quyền (đọc `GET /me/access`, PR 8b; trả `null` khi chưa biết, `false` thì
ẩn). Thứ tự hiện:

| Nhóm | Mục | Đường dẫn | Ai thấy | Nguồn |
|---|---|---|---|---|
| Cá nhân | Hồ sơ | `/settings/profile` | mọi người | `GET /auth/me`, danh bạ; sửa tên hiển thị không có ở vòng này (do admin) |
| Cá nhân | Tùy chọn | `/settings/preferences` | mọi người | ngôn ngữ (server + trình duyệt), giao diện sáng/tối |
| Cá nhân | Thông báo | `/settings/notifications` | mọi người | §5 |
| Cá nhân | Kết nối | `/settings/connectors` | mọi người | có sẵn (Spec 016, 032) |
| Cá nhân | Chế độ duyệt | `/settings/approval` | mọi người | có sẵn (Spec 054) |
| Cá nhân | Giao diện chat | `/settings/appearance` | mọi người | có sẵn (bố cục, kiểu chat) |
| Cá nhân | Phiên đăng nhập | `/settings/sessions` | đăng nhập Google | bước 3 (§9) |
| Cá nhân | Usage | `/settings/usage` | mọi người | bước 4 (§9) |
| Tổ chức | Model | `/settings` (index, như cũ) | có quyền model | có sẵn (Spec 033) |
| Tổ chức | Khóa provider | `/settings/providers` | admin | bước 4 (§9) |
| Tổ chức | Dữ liệu | `/settings/data` | admin org gốc | bước 3 (§9) |

Trên điện thoại, danh sách mục là trang đầu của `/settings` (như iOS Settings); chọn mục thì vào trang của mục, có nút
quay lại.

## 5. Preference thông báo (D8, D9)

- Mở rộng `user_preferences` (migration mới): cột `locale` (`vi` | `en`, mặc định null = theo trình duyệt) và
  `notification_preferences` (JSONB, mặc định `{}` = mặc định của platform).
- `GET /api/v1/me/preferences` trả thêm `locale` và `notification_preferences`:
  `{ channels: { in_app: true, email: bool, browser: bool }, categories: { approvals|questions|task_results|mentions|tickets|routines: { email: bool, browser: bool } } }`.
  Mặc định: email bật cho approvals, questions, tickets; tắt cho task_results, mentions, routines; browser tắt hết tới khi
  người dùng bật.
- `PUT /api/v1/me/preferences`: `approval_mode` thành tùy chọn (thiếu = giữ nguyên); thêm `locale`,
  `notification_preferences` (tùy chọn). Cùng `preference.write`, `expected_version`, Idempotency-Key, audit
  `preference.updated` với `reason_code` theo trường đổi.
- Helper backend `persistence.notification_preferences.allows(conn, org_id, principal_id, kind, channel) -> bool` cho
  sender email và web push của bước 7; `in_app` luôn `True`. Map `kind` → nhóm (tiền tố dài nhất thắng): `approval.*`,
  `access.requested`, `template_change.*` → approvals; `room.question`, `request.question*`, `task.assigned` (việc giao
  cho người là việc chờ người đó) → questions; `task.*`, `effect.*`, `agent.message`, `request.*`, `org.*` →
  task_results; `room.mention` → mentions; `ticket.*` → tickets; `routine.*` → routines; kind lạ → approvals (an toàn:
  vẫn báo). `NotificationView` có thêm `category` (nhóm của kind, server tính) để FE lọc mà không lặp bảng map.
- Email gửi theo `locale` của người nhận; `locale` null (chưa chọn) → `vi`. Chọn ngôn ngữ ở "Tùy chọn" thì lưu `locale`;
  mở app ở máy khác thì ngôn ngữ của tài khoản thắng ngôn ngữ đã lưu ở trình duyệt đó.
- FE: mục "Thông báo" bật/tắt từng kênh × nhóm; bật "trình duyệt" thì xin `Notification.requestPermission()`; bị từ chối
  thì nói cách mở lại trong trình duyệt. Khi tab ẩn và SSE báo thông báo mới thuộc nhóm đã bật, hiện thông báo hệ thống;
  bấm vào thì mở đúng chỗ.

## 6. Hộp "Cần bạn xử lý" và trạng thái ở thanh bên (D10; AC-3, AC-4)

- Trang `/inbox` (mục điều hướng "Cần bạn xử lý" ngay dưới Trang chính, phím `g` rồi `i`, có trong bảng lệnh): cùng tập
  việc với widget "Cần bạn xử lý" ở Trang chính (một hàm dựng chung), nhóm theo loại: Cần duyệt, Chờ bạn trả lời (agent
  hỏi hoặc chờ cấp quyền), Ticket cần xử lý, Việc đang chờ. Mỗi dòng: chữ xem trước một dòng (Spec 097), tên hội thoại,
  thời gian tương đối, nút mở đúng chỗ (phiếu duyệt, hội thoại, ticket, việc).
- Nguồn: thông báo chưa đọc thuộc nhóm việc cần làm (duyệt, câu hỏi trong phòng, chờ quyền, ticket mới) và danh sách hội
  thoại (`waiting_reason`), để việc vẫn ở hộp khi thông báo đã bị bấm đọc mà việc chưa xong. `waiting_reason` thêm
  `approval` khi run chờ duyệt mà người duyệt của phiếu đang chờ là viewer, kèm `waiting_proposal_id`; dòng hội thoại và
  thông báo cùng phiếu chỉ hiện một lần. Duyệt do người khác quyết không tính. Việc đang chờ của chính hội thoại đã có
  dòng (hỏi, cấp quyền, duyệt) cũng không lặp: một việc, một dòng. Để nối việc với hội thoại, task tạo cho run gốc của
  hội thoại mang `conversation_id` của run (task cũ giữ NULL, không backfill vì dữ liệu sẽ dời sang DB mới).
- Số trên mục điều hướng: duyệt + trả lời/cấp quyền + ticket (việc chỉ người xem gỡ được). Việc đang chờ không tính vì đã
  có số ở mục Công việc.
- Tab "Đã xử lý": thông báo việc cần làm đã đọc trong 30 ngày, mới nhất trước. Không thêm bảng.
- Thanh bên (AC-3): dòng hội thoại hiện "Đang chờ bạn trả lời / cấp quyền / duyệt" (màu quyết định), "Đã tạm dừng từ …"
  như cũ, hoặc "Đang chạy" (chấm nhấp nháy, tắt khi người dùng giảm chuyển động); dòng agent và thẻ ghim có chấm ở góc
  mascot (cần bạn > đang chạy), kèm chữ cho trình đọc màn hình và tooltip khi thanh bên thu gọn. `working` trong danh sách
  hội thoại: có request đang xếp hàng hoặc đang chạy mà không có yêu cầu tạm dừng.
- Chưa đọc (AC-3): mốc đã đọc theo người, lưu server (bảng `conversation_reads`, migration 0089, RLS; hội thoại có sẵn
  backfill đã đọc tới tin cuối cho người tạo). `unread` trong danh sách hội thoại: có tin của người khác ở luồng chính
  sau mốc. `POST /conversations/{id}/read {through_sequence}` (quyền như đọc history; mốc chỉ tăng, quá tin cuối thì lấy
  tin cuối): web gửi khi hội thoại đang mở trên tab đang hiện, sau một nhịp ngắn, mỗi lần có tin mới. Thanh bên: tên hội
  thoại đậm và chấm xanh ở góc icon của dòng; tên agent đậm; chữ "có tin chưa đọc" cho trình đọc màn hình.
- Ẩn agent (AG-4): nút ẩn cạnh nút ghim khi rê chuột trên dòng agent (đang ghim thì bỏ ghim trước); agent ẩn vào nhóm
  "Agent đã ẩn (N)" cuối mục, thu gọn sẵn, có chấm khi agent ẩn đang chờ bạn, mỗi dòng có nút "Hiện lại". Lưu theo tài
  khoản (bảng `agent_sidebar_hidden`, `GET/PUT /hidden-agents`, tối đa 100, owner rule S2 `preference.*`); chỉ đổi thanh
  bên của chính người đó, việc chờ của agent ẩn vẫn ở `/inbox` và chuông. Nút đổi tên và xóa của dòng hội thoại không còn
  giữ chỗ khi ẩn (chỉ hiện khi rê chuột hoặc focus trong dòng, luôn hiện trên màn cảm ứng), để tên và trạng thái đọc được.
- Thời gian tương đối dưới một phút là "bây giờ" / "now" (trước là "phút này" / "this minute").

## 7. Trợ giúp và góp ý (D12, D13)

- Menu tài khoản ở chân sidebar có thêm "Trợ giúp" (mở `/help`) và "Gửi góp ý" (mở hộp thoại), trước "Đăng xuất". Bảng
  lệnh có trang "Trợ giúp" và lệnh "Gửi góp ý". Không thêm nút riêng ở chân sidebar.
- Trang `/help` (mọi người, kể cả admin của org gốc): bài ngắn trong app (bắt đầu, giao việc, duyệt, kết nối tài khoản,
  thông báo, phím tắt; vi và en; `/help#help-<bài>` mở sẵn bài đó), link trung tâm trợ giúp ngoài khi
  `CAI_HELP_CENTER_URL` có, mục Liên hệ (gửi góp ý; trang trạng thái khi `CAI_STATUS_PAGE_URL` có, mở tab mới), mục
  Phiên bản (bản web, lúc build, trình duyệt, tổ chức, người dùng) với nút "Chép thông tin" để dán vào yêu cầu hỗ trợ.
- Cấu hình: `CAI_STATUS_PAGE_URL`, `CAI_HELP_CENTER_URL` (tùy chọn; URL tuyệt đối, https ngoài local/test, sai thì app
  không khởi động), trả trong `GET /auth/config`. Phiên bản web: `CAI_BUILD_SHA` lúc build (Dockerfile ARG, workflow AWS
  truyền `github.sha`), không có thì `git rev-parse`, rồi `dev`.
- Góp ý: bảng `feedback` (migration 0082, RLS theo tenant: feedback_id, org_id, source_org_id, principal_id, category
  `bug|idea|other`, message ≤ 4000 ký tự, page_path ≤ 500, app_version ≤ 100, user_agent rút gọn 300, created_at,
  created_seq). Góp ý gửi trong space lưu ở org gốc với `source_org_id` = space, như ticket, để admin đọc ở một chỗ.
  `POST /api/v1/feedback` (owner rule S2 `feedback.submit`, resource_id = chính mình, Idempotency-Key, audit
  `feedback.submitted` ở org lưu và org gửi); `GET /api/v1/admin/feedback` (`admin.view`, mới nhất trước, cursor; admin
  của space chỉ thấy góp ý của space mình). Tab "Góp ý" trong Quản trị. Giới hạn: 20 góp ý mỗi người trong 24 giờ (429
  `feedback_rate_limited`, báo ngay trong hộp thoại).

## 8. Đọc chính tả (D14) và dán tệp (CV-2)

Nút micro trong `ChatComposer` (prop `dictation`; bật ở ô soạn hội thoại và ô "Giao việc" của Trang chính, cả bản widget)
khi `window.SpeechRecognition || window.webkitSpeechRecognition` có; bấm hoặc Ctrl/⌘+D trong ô nhập để bắt đầu/dừng (có
trong bảng phím tắt). Chữ tạm hiện mờ ở dòng trên ô nhập; câu đã chốt chèn vào vị trí con trỏ nếu ô đang focus (nút micro
không lấy focus), không thì nối vào cuối; `lang` là `vi-VN` hoặc `en-US` theo ngôn ngữ giao diện. Gửi tin thì dừng nghe và
bỏ phần chưa chốt. Micro bị chặn thì toast hướng dẫn cho phép; không nói gì thì im lặng. Tooltip nói rõ trình duyệt xử lý
giọng nói, cAI không nhận âm thanh.

Dán ảnh hoặc tệp (clipboard có file) vào ô soạn của hội thoại = đính kèm, qua đúng đường của nút ghim và kéo thả (kiểm loại,
cỡ, tải lên); dán chữ vẫn vào ô như thường. Ảnh chụp màn hình dán vào có tên chung `image.png` được đặt tên theo giờ dán
(`pasted-YYYYMMDD-HHMMSS.png`) để các ảnh trong hội thoại phân biệt được.

## 8b. Xem trước file agent tạo (CV-12)

Mỗi file agent lưu vào hội thoại (`files_save`, `artifact_render`) có thẻ dưới câu trả lời cuối: bấm tên/"Xem trước" mở hộp
xem trước ngay trong app, "Tải xuống" tải về; chân hộp cũng có nút tải về. Ảnh agent tạo hiện thumbnail (bấm cũng mở xem
trước; thumbnail chỉ là lối tắt cho chuột, bàn phím và trình đọc màn hình dùng thẻ). File người dùng tải lên giữ thẻ tải
về như cũ. Artifact và HTML giữ khung xem trước inline có sẵn (Spec 067, 068). Dòng hoạt động của lượt đếm `files_save` và
`artifact_render` là "lưu N tệp" (trước bị đếm là "đọc tệp" / "đọc dữ liệu").

`GET /api/v1/files/{file_id}/preview` (quyền như tải về: đọc được hội thoại; file đã xóa 410 `file_deleted`, mất blob 410
`file_content_missing`) trả `preview` và phần dữ liệu cần hiện, server quyết định theo loại file:

| `preview` | Khi nào | Dữ liệu |
|---|---|---|
| `table` | bảng (CSV, XLSX) đã có meta lúc lưu | cột, tối đa 20 dòng đầu đã lưu, số dòng/cột, tên sheet |
| `text` | chữ đã rút lúc tải lên (PDF, DOCX); PDF/DOCX agent tạo (rút lúc xem); file chữ (`text/*`, JSON, XML, YAML, mã) | 20 000 ký tự đầu, `format` `markdown` / `json` / `plain` theo đuôi file, `truncated`, số trang |
| `image` | ảnh | không (web tải nội dung inline) |
| `html` | `text/html` | không (web dùng khung HTML có sẵn) |
| `none` | loại khác hoặc tài liệu không rút được chữ | không; hộp nói tải về để mở |

Web hiện Markdown đã định dạng, JSON định dạng lại khi đủ, bảng có tiêu đề cột dính khi cuộn, dòng "Hiện N / M dòng đầu"
hoặc "Hiện N / M ký tự đầu". Không render PDF/DOCX dạng trang (chỉ chữ): đủ để biết file đúng chưa trước khi tải, không cần
thư viện render tài liệu ở web.

## 8c. Múi giờ riêng (ST-3)

Tùy chọn có mục "Múi giờ": "Theo trình duyệt (…)" (mặc định) hoặc một múi giờ IANA trong danh sách của trình duyệt
(`Intl.supportedValuesOf('timeZone')`), mỗi dòng kèm độ lệch UTC hiện tại; dòng "Bây giờ là HH:MM (UTC+X)" để kiểm. Lưu ở
server (`user_preferences.timezone`, migration 0094; `PUT /me/preferences` với `timezone`, chuỗi rỗng = bỏ; tên không phải
IANA → 422; audit `preference.updated` lý do `timezone`), nên áp dụng trên mọi máy.

- Web: mọi ngày giờ của app theo múi giờ này (`lib/locale.ts`: `setUserTimeZone`, `dateOptions`, `zonedParts`,
  `calendarDay`; giờ đầu tin nhắn, vạch ngày "Hôm nay/Hôm qua", dòng tạm dừng, mốc số liệu của artifact, ngày trên Trang
  chính, biểu đồ giám sát, lịch sử Template). Báo cáo chi phí giữ UTC (kỳ tính tiền theo UTC). Thẻ giờ họp giữ múi giờ của
  org (giờ họp là của cả nhóm).
- Lịch chạy mới mặc định múi giờ này (trước ghi cứng `Asia/Ho_Chi_Minh`).
- Agent: message của yêu cầu có `requester_timezone` khi requester đã chọn (Context Builder đọc preference); chỉ dẫn hệ
  thống nói đối số timezone của tool (lịch chạy, giờ hẹn) dùng giá trị này, không có thì múi giờ của org. Không đặt trong
  instructions, để prefix prompt cache vẫn chung giữa các requester. Giờ viết cho model (mốc file hội thoại) vẫn theo múi
  giờ của org.

## 8d. Cài cAI như ứng dụng (MO-2)

`site.webmanifest` đủ điều kiện cài của Chromium: thêm `id`, `start_url` `/`, `scope`, `lang`, `description`, nền splash
sáng, icon maskable 512 và lối tắt "Cuộc trò chuyện mới", "Cần bạn xử lý". Trước đó Chromium báo `start-url-not-valid` nên
không cài được. Không thêm service worker cho việc cài (Chromium không còn đòi fetch handler); service worker duy nhất
`/sw.js` vẫn là của thông báo (bước 7, §9).

Trợ giúp có mục "Cài cAI lên máy": nút "Cài cAI" khi trình duyệt cho gọi hộp cài (`beforeinstallprompt`, giữ từ lúc khởi
động trong `lib/install.ts`, không `preventDefault` để lối cài của trình duyệt vẫn hiện), cách cài tay cho iPhone/iPad
(Safari › Chia sẻ › Thêm vào MH chính), Android và máy tính (nền tảng của máy đang dùng đứng đầu); đang chạy như ứng dụng
thì chỉ báo vậy. Ứng dụng native để sau (north-star MO-2 "native apps later").

## 8e. Chữ do server viết theo ngôn ngữ của người đọc (E2)

Browser pass của bước 9 (22/10, J6 và J8 bằng tiếng Anh) thấy chữ do server viết vẫn là tiếng Việt: tiêu đề phiếu duyệt,
câu agent xin duyệt trong hội thoại, thông báo, dòng tiến độ. Catalog `PLATFORM_MESSAGES` chỉ có một bản tiếng Việt.
Quyết định (D21, theo phê duyệt thường trực):

- Chữ platform người đọc có bản tiếng Anh (`harness/runtime/messages_en.py`, cùng key và cùng tham số, test kiểm). Key chỉ
  model đọc (chỉ dẫn, sửa output, ngân sách, history) giữ tiếng Việt cho mọi người: model đọc được cả hai, và chỉ dẫn giống
  nhau giữa các requester để prompt cache dùng chung. Override của Template vẫn thắng.
- Người đọc là ai quyết định ngôn ngữ (`user_preferences.locale`, chưa chọn = tiếng Việt):
  - Lượt worker của một request (lượt đầu và mọi lượt resume): ngôn ngữ của requester (`reading_in`), vì câu trong hội
    thoại, phiếu duyệt bước/kế hoạch, kết quả và lỗi của run là cho requester.
  - Thông báo: ngôn ngữ của từng người nhận (hạn mức cho admin, bản xuất dữ liệu, phiếu hết hạn, run dừng).
  - Câu nói với người nhận việc (requester hủy việc, run giao việc đã dừng): ngôn ngữ của người nhận.
  - Chữ dựng lúc xem (tin bị ẩn vì thiếu quyền nguồn hoặc trả lời riêng): web tự dựng từ `withheld_reason` bằng catalog của
    web, nên theo ngôn ngữ người đang xem.
- Chữ viết một lần theo ngôn ngữ lúc viết; đổi ngôn ngữ sau đó không dịch lại dòng cũ (như email).
- Nội dung agent viết và tên do Template đặt giữ nguyên ngôn ngữ gốc (glossary).
- Thông báo xóa tổ chức (#287) và mô tả bước của máy tính agent (#272) chưa merge: các PR đó dùng cùng cơ chế
  (`platform_message(..., locale=...)` hoặc khối `reading_in`).

## 9. Hợp đồng với các bước khác (đã thống nhất 21/10)

- **Bước 3 (phiên, dữ liệu):** `GET /api/v1/me/sessions` → `{items:[{session_id, current, auth_method, created_at,
  last_seen_at?, expires_at, user_agent?, ip_hint?}]}`; `DELETE /api/v1/me/sessions/{id}` → 204 (404
  `session_not_found`; xóa phiên hiện tại thì xóa cookie); `POST /api/v1/me/sessions/revoke-others` → `{revoked}`.
  Đăng nhập người mẫu không có dòng phiên. `POST /api/v1/org/exports` (`org.export`) → 202 `{export_id, status}`, 409
  `export_in_progress`; `GET /api/v1/org/exports` → `{items:[{export_id, status, requested_by, created_at, finished_at,
  size_bytes, download_url, expires_at, error_code}]}`; thông báo `org.export_ready`. `GET /api/v1/org/deletion` →
  `{status: none|scheduled, scheduled_for, requested_by, requested_at}`; `POST {confirm_org_name}` → 202 (30 ngày ân hạn),
  422 `confirm_name_mismatch`, 409 `deletion_scheduled`; `DELETE` → 204, 409 `no_deletion_scheduled`. Trang công khai
  `/legal/terms`, `/legal/privacy`, `/legal/data-deletion` (`?lang=en`).
- **Bước 4 (usage, BYOK):** `GET /api/v1/usage/summary` → `{period_start, period_end, resets_at, spent_usd, cap_usd|null,
  state: ok|warning|capped, warning_ratio, currency}` cho mọi member (space dùng chung cap của org gốc);
  `GET /api/v1/usage/breakdown?period=YYYY-MM` (admin). Chạm cap: HTTP 402 `usage_cap_reached` kèm `resets_at`,
  `cap_usd`; cùng mã trong `error_code` của run. BYOK: `GET|PUT|DELETE /api/v1/org/provider-keys/{provider}` →
  `{provider, configured, last4, validated_at, status}`. UI: đồng hồ usage ở sidebar, thông báo cap trong ô nhập, mục
  Usage và Khóa provider.
- **Bước 7:** lịch chạy ở tab `/tasks/scheduled`, hoạt động theo agent ở hồ sơ agent; sender email/web push gọi
  `notification_preferences.allows`. Bước 8 làm giới thiệu agent + gợi ý (§1) và `/inbox` (§6).
- **Bước 5:** live view, "Điều khiển" / "Trả quyền điều khiển" trong hội thoại; bước 8 làm lớp hoàn thiện cuối khi API có
  (G26, PR 11 ở §12). Trả quyền chỉ giữ `hold_until` khi run đang lái phiên còn `waiting_human`.

## 10. Accessibility, tốc độ, i18n (D15–D17)

- `tests/e2e/a11y.spec.ts`: đăng nhập từng persona, mở trang hành trình (Trang chính, hội thoại có câu trả lời, Công việc,
  Thành viên, Cài đặt từng mục, Cần xử lý, Trợ giúp, bảng lệnh mở, Quản trị cho admin), chạy axe (`wcag2a`, `wcag2aa`,
  `wcag21a`, `wcag21aa`), fail khi có `serious`/`critical`; cả 1440×900 và 390×844, cả vi và en.
- Tốc độ (E5): `tests/e2e-perf/web-vitals.spec.ts`, bộ riêng `playwright.perf.config.ts` (`npm run test:e2e:perf`, cũng
  chạy trong `npm run goal:check`): Playwright tự `vite build` rồi `vite preview` (proxy /api tới API E2E như dev server).
  - Ngân sách JS: JS ban đầu (entry và các `modulepreload` trong `dist/index.html`) ≤ 300 KB gzip, mỗi chunk khác
    ≤ 120 KB gzip; test in số đo và fail khi vượt.
  - Core Web Vitals bằng `web-vitals` (bản IIFE nạp trước trang), CPU chậm như điện thoại tầm trung (CDP), cache tắt, mỗi trang mở 5 lần
    (`CAI_PERF_RUNS`), lấy p75: Đăng nhập, Trang chính, Công việc, Cần xử lý, hội thoại có câu trả lời, Cài đặt. INP
    đo trên tương tác thật: mở bảng lệnh (Ctrl+K), gõ, đóng. Ngưỡng: LCP ≤ 2500 ms, INP ≤ 200 ms, CLS ≤ 0,1. Màn đăng
    nhập chặn theo LCP và CLS; INP ở đó chỉ ghi số (tương tác đo được là bộ chọn người mẫu, chỉ có khi bật dev identity;
    production chỉ có nút Google). Số đo 22/10: ~230 ms, phần lớn là lớp kính `backdrop-filter` vẽ lại trên cánh hoa
    đang rơi (Chromium headless vẽ bằng CPU); giữ nguyên vì là phong cách màn đăng nhập.
  - Dịch chuyển bố cục đã sửa (PR 8a): thanh bên giữ chỗ đúng số mục và đúng khung `.nav-item` khi chưa biết quyền,
    chữ "đang tải cuộc trò chuyện" không chèn dòng phía trên dòng agent; Trang chính vẽ thẻ "Bắt đầu" và lưới widget cùng
    một lần, khi đã biết bố cục và thẻ có hiện không (trước đó CLS 0,11 đến 0,33).
  - Cách giữ ngân sách (PR 8a, 22/10): mọi màn là chunk riêng (`lazyPages.tsx`), kể cả Trang chính, hội thoại, Công việc,
    Cần xử lý, Inspector, hộp duyệt và hộp giao việc; sau lần vẽ đầu, lúc trình duyệt rảnh thì tải trước các màn hay dùng.
    Bản dịch tiếng Anh là chunk riêng: tiếng Việt (ngôn ngữ gốc) nằm trong bundle đầu, ngôn ngữ đã lưu là en thì app chờ
    chunk en rồi mới vẽ (không nháy chữ tiếng Việt). Trước PR 8a JS ban đầu ~480 KB gzip, sau đó ~266 KB.
    Trang của từng mục Cài đặt cũng là chunk riêng (`settings/sections.tsx` dùng `lazy`; registry nằm trong bundle đầu vì
    thanh bên và bảng lệnh đọc danh sách mục): buổi diễn tập tích hợp 23/10 đo 292,6 KB khi gộp 12 PR đang mở, vì mọi
    trang Cài đặt và Kết nối đi theo bundle đầu; nhánh của bước 8 sau thay đổi 275,7 → 254,1 KB. Mục Cài đặt mới thêm
    theo cùng cách (component `lazy`, hook hiện mục không import từ trang mục).
  - Mở thẳng một URL (F5, deep link): chunk của màn trong URL tải ngay lúc khởi động, song song với lúc kiểm phiên
    (`prefetchCurrentPage`), không chờ phiên + membership xong. Mở một hội thoại có sẵn: lần đọc đầu chỉ là tải nội dung
    nên không đọc lại danh sách task/thông báo/hội thoại (trước đó 5 request tranh với dòng hoạt động của lượt cuối).
  - Số đo 22/10 trên máy cloud 4 CPU rảnh (p75): LCP 0,95 s (đăng nhập) đến 2,2 s (hội thoại); INP 120–144 ms; CLS ≤ 0,06.
    Khi máy đang chạy việc nặng khác, hội thoại lên ~3,2 s: chạy bộ tốc độ riêng, không song song với test khác.
  - Hệ số CPU theo máy (sửa 24/10). 4× cố định là mặc định của Lighthouse cho desktop mạnh; trên máy yếu hơn nó giả lập
    một điện thoại chậm hơn điện thoại tầm trung (laptop của owner chạy riêng bộ này: hội thoại LCP 3,1 s, INP 208–240 ms,
    trong khi cloud qua). Theo hướng dẫn hiệu chỉnh của Lighthouse (`docs/throttling.md`, bảng BenchmarkIndex), test đo
    BenchmarkIndex của máy (hàm `computeBenchmarkIndex` của Lighthouse, trung vị 3 lần) và đặt hệ số = BenchmarkIndex /
    475, trong khoảng 1–4: máy cloud (~1950) ra 4×, máy yếu hơn ra hệ số nhỏ hơn, để máy nào cũng giả lập cùng một
    điện thoại. `CAI_PERF_CPU_SLOWDOWN` ghi đè. Ngưỡng giữ nguyên. Lúc đầu trần là 10×: laptop của owner đo
    BenchmarkIndex 2921 nên ra 6,2×, nặng hơn 4× và đo chậm hơn cả lượt 4× trước đó (8 mục trượt), tức BenchmarkIndex trên
    máy đó đánh giá cao tốc độ trang. Bảng của Lighthouse dừng ở 4× cho desktop mạnh nhất, nên trần nay là 4×.
  - Sửa thật cùng đợt (24/10, đo A/B trên cloud ở ~4,1×; hai bản A/B của đợt này build từ gốc repo nên thiếu phần lớn
    class Tailwind, tức số tuyệt đối thấp hơn thật, chỉ so tương đối; bản A/B sau build trong `apps/web`):
    - Mở thẳng một hội thoại dùng chung request danh sách hội thoại với thanh bên (`readShared`) và không đọc lại danh
      sách sau khi mở: bớt một lần đọc nặng và một lần vẽ lại trước lượt poll đầu của hội thoại.
    - `useApiResource`: đọc lại mà dữ liệu không đổi không vẽ lại lần nào (trước đó hai lần vẽ cả khung app mỗi lần SSE
      bump revision). Đã thử vẽ lần đọc đầu dưới dạng transition: hội thoại LCP trung vị 2,45 → 2,15 s nhưng nội dung Trang
      chính hiện muộn ~0,2 s và LCP của Trang chính 1,0 → 1,85 s, nên không giữ.
    - Trạng thái mở của bảng lệnh, phím tắt, góp ý nằm trong `WorkspaceDialogs` thay vì khung app: Ctrl+K và Esc chỉ vẽ
      lại hộp thoại (xử lý phím Ctrl+K 100–180 → 75–140 ms).
    - Điểm nóng trong CPU profile lúc mở hội thoại: `zonedParts` (múi giờ riêng, §8c) gọi `formatToParts` cho cùng các mốc
      thời gian mỗi lần vẽ, nay nhớ theo múi giờ + phút; `useScrollEdges` ghi lại thuộc tính và `style.right` mỗi khung
      hình dù không đổi (làm bẩn layout), nay chỉ ghi khi đổi; `Notification.permission` đọc mỗi lần vẽ qua
      `useSyncExternalStore`, nay giữ giá trị và đọc lại khi xin quyền xong, quay lại tab hoặc có màn mới nghe. Cùng
      với ba sửa trên: LCP hội thoại trung vị 2,38 → 2,24 s (A/B trên cloud, 10 lần mỗi bên).
    - Còn mở: lúc vào app hơn chục request về rải rác và mỗi cái vẽ lại cả khung app (thanh bên, màn đang mở): ~1,3–1,6 s
      việc của luồng chính trước LCP của hội thoại ở ~4×, nên hội thoại còn sát ngưỡng: LCP p75 2,4–2,9 s trên cloud
      (máy cloud dùng chung, tải dao động; cùng một bản có lượt 2,38 s, có lượt 2,87 s).
      Trang chính tốn ~55% luồng chính lúc đứng yên ở ~4× vì hạt dữ liệu chạy trên sơ đồ agent (SVG `animateMotion`, vẽ
      lại mỗi khung hình) và vòng `requestAnimationFrame` 60 Hz của mascot (sprite chỉ 6–10 fps; ~12% ở mọi trang có thanh
      bên). Đây là hai việc tiếp theo nếu laptop còn trượt (đã làm, xem dưới).
  - Lượt laptop 3 (24/10, `9418172`, 6,2×): hội thoại LCP 1,79 s (đã đạt); 8 mục trượt vì hệ số 6,2× (nay trần 4×, xem
    trên), và một lỗi thật: `ux-navigation.spec.ts` hover dòng hội thoại đang mở thì dòng bị gỡ khỏi DOM. Nguyên nhân: mở
    thẳng hội thoại nay xong trước danh bạ agent, nên lần "mở nhóm chứa hội thoại" (một lần mỗi hội thoại) chạy khi mọi
    hội thoại còn nằm ở "Hội thoại khác"; danh bạ về thì dòng chuyển sang nhóm agent đang đóng. Thanh bên nay chờ danh bạ
    lần đầu rồi mới mở nhóm. Cloud không bắt được vì bộ E2E ở cloud chạy trên bản preview; laptop chạy cấu hình mặc định
    (dev server, StrictMode): chạy E2E trước merge bằng cấu hình mặc định.
  - Sửa sau lượt laptop 3 (A/B trên cloud ở 4×, bản build đủ CSS, 5 lần mỗi trang):
    - Bảng lệnh vẽ khung và ô tìm trước, danh sách kết quả vẽ ngay sau khung hình đầu (`useDeferredValue`, về rỗng khi
      đóng hẳn vì component luôn mount); danh sách memo nên gõ phím và Esc không vẽ lại nó; dòng kết quả dùng icon tĩnh
      (`StaticIcon`) thay `MorphIcon`. Tương tác chậm nhất mỗi trang (p75) 128–152 → 80–112 ms.
    - Luồng chính lúc đứng yên ở 4×: Trang chính 76–80% → 15% (hạt dữ liệu trên sơ đồ chạy bằng Web Animations trên
      transform/opacity của phần tử HTML phủ lên SVG, compositor chạy; giảm chuyển động thì không có hạt), các trang khác
      13–15% → 3–7% (mascot đổi hình theo `setInterval` đúng fps của sprite thay vì nghe rAF 60 Hz).
    - Bộ tốc độ trên cloud sau sửa: INP p75 104–120 ms mọi trang. LCP trên cloud còn trượt ở hội thoại (3,08 s) và sát
      ngưỡng ở Trang chính (2,1–2,5 s, cả bản trước sửa): phần tử LCP của Trang chính là dòng bước của thẻ "Bắt đầu", hiện
      khi danh bạ, chế độ duyệt, connector cá nhân và lần đọc đầu đều về. LCP gồm cả thời gian API, mà backend trên cloud
      chậm hơn laptop (cùng bản, laptop đo hội thoại 1,79 s ở 6,2×), nên laptop là nơi quyết định.
  - Lượt laptop 4 (24/10, `9a8e0cc`, 4×, BenchmarkIndex 2944): `ux-navigation` qua, E2E chỉ còn 2 lỗi có sẵn trên main;
    bộ tốc độ chỉ trượt LCP hội thoại (3028 ms). Full Vitest bắt một lỗi thật: mascot SVG giữ số frame của animation cũ
    (idle 6 frame) khi đổi sang animation ít frame hơn (4 frame), `frames[frameIndex]` undefined. Nay về frame 0 khi đổi
    animation (`CaiMascotSvgNode`), có test.
  - Sửa LCP hội thoại sau lượt 4. Trace: phần tử LCP là dòng kết quả việc giao (từ trao đổi giữa agent), chờ danh sách
    hội thoại rồi bốn lượt chờ mạng nối nhau (request → run gốc → run con → history và trao đổi), lượt nào cũng chờ thêm
    luồng chính đang vẽ dữ liệu lúc vào app. Dòng hoạt động không nằm trên đường này (làm chậm `/activity` 1,5 s không đổi
    LCP; làm chậm `/messages` 1,5 s thì LCP chậm theo).
    - Biết org là đọc trước nội dung của hội thoại trên URL, trước cả các lần đọc lúc vào app; lượt poll đầu sau khi mở
      dùng bản đó. Có event SSE từ lúc đọc trước (vd `ready`) thì hiện bản đó rồi đọc lại.
    - Còn hai lượt chờ mạng: trao đổi giữa agent đọc cùng request; run con (`child_run_id`) đọc cùng run gốc (chỉ giữ run
      thuộc cây, đọc gợi ý lỗi thì đọc lại như child thường); history đọc song song với cây run khi mọi request đã kết
      thúc. Lần đọc đầu khi mở cũng đọc song song khi còn request chạy hay chờ duyệt, rồi đọc lại theo thứ tự run trước
      history (thứ tự giữ "run đã kết thúc thì history có câu trả lời").
    - Event SSE tới trong lúc lần đọc đầu chạy không hủy lần đọc đó; đọc lại ngay sau khi nó về.
    - A/B trên cloud (4×, cùng máy, xen kẽ, 5 lần mỗi lượt): LCP p75 3,20 / 2,87 s → 2,00 / 2,03 s; chỉ hai lượt chờ mà
      không đọc trước theo org: 2,58 / 2,42 s. Bộ tốc độ trên cloud: mọi trang qua, hội thoại 2,08 s. Giá phải trả: mở
      thẳng hội thoại còn việc đang chạy hay chờ duyệt đọc thêm một lượt sau LCP; link tới hội thoại không tồn tại có thêm
      hai 404 ở console (đọc trước trước khi biết hội thoại có trong danh sách).
  - Lượt laptop 5 (24/10, `12424eb`): mọi bộ sạch (Vitest 1096/1096, E2E chỉ còn lỗi có sẵn trên main), riêng LCP hội
    thoại 2628 ms (ngưỡng 2500). Waterfall trên cloud: lượt chờ thứ hai (run và history) xếp hàng ~0,5 s sau mười mấy GET
    lúc vào app, vì trình duyệt chỉ mở 6 kết nối HTTP/1.1 tới một máy chủ (SSE giữ một) và backend xử lý gần như lần lượt.
    - Mở thẳng hội thoại: các GET khác lúc vào app (quyền, ghim, ẩn agent, tuỳ chọn, task, thông báo, phòng, đọc lại sau
      `ready`) chờ lượt đọc nội dung đầu tiên xong, tối đa 2,5 s (`holdOtherReads`). Không chờ: nội dung hội thoại, danh
      sách hội thoại và danh bạ (tên agent, màu mascot), vì trang hội thoại cần chúng để vẽ; mutation không bao giờ chờ.
    - Sửa một race: event SSE tới cùng lượt render với lúc mở hội thoại thì bản đọc trước bị bỏ và đọc lại từ đầu (các lần
      2,8–3,1 s). Nay từ lúc mở, event chỉ hẹn đọc lại sau lần đọc đầu.
    - `t(key)` không tham số được ghi nhớ theo ngôn ngữ, namespace, keyPrefix, key (xoá khi đổi ngôn ngữ hay nạp bản dịch);
      lời gọi có tham số đi thẳng i18next.
    - A/B trên cloud (CPU 4×, xen kẽ, 8 lần mỗi bản): LCP p75 2,04 s → 1,73 s; lượt sau 1,94 s → 1,68 s (giữ GET) và
      1,62 s (thêm ghi nhớ `t`). `/workspace` không đổi trong nhiễu (2,24 / 2,36 / 2,37 s).
    - Bộ tốc độ in thêm, khi một trang vượt ngưỡng LCP: phần tử LCP, các GET API trước LCP (bắt đầu–xong) và tổng khung
      hình dài trước LCP của lần mở ở p75, để lượt laptop trượt tự cho biết chờ ở đâu.
  - Lượt laptop 6 (24/10, `1aef550`): chỉ LCP hội thoại trượt, 2888 ms. Khung hình dài trước LCP cộng lại 2348 ms: trang
    chờ main thread, không chờ mạng (dữ liệu về ~1,6 s). Cloud ở CPU 7× cho số gần laptop (LCP ~2,7 s, khung dài ~2,3 s).
    - Mở thẳng: `ConversationView` dựng một lần. Trước đây lúc hội thoại chưa về view dựng với key "new" (cả ô soạn, khung
      phải) rồi dựng lại khi hội thoại về; nay key theo id trên URL ngay lúc chờ. Vạch "Tin mới" chụp chỗ đã đọc lúc hội
      thoại có mặt.
    - Lúc tải trang (`api/boot.ts`): `/auth/me`, `/auth/memberships` và, khi mở thẳng, lượt đọc nội dung hội thoại (org nhớ
      trong phiên, header org theo từng request) chạy ngay khi bundle chạy, không chờ lượt vẽ đầu rồi effect của `App`; `App`
      dùng lại mỗi kết quả một lần.
    - Các GET khác lúc vào app chờ tới khi lượt đọc đầu đã vẽ ra màn (`holdUntilShown`), không chỉ tới khi dữ liệu về: máy
      chậm thì kết quả của chúng về giữa lúc vẽ nội dung, mỗi cái một lần vẽ lại cả app. Vẫn tối đa 2,5 s; đọc lỗi thì thả
      ngay.
    - Bớt việc khi vẽ: icon (`MorphIcon`) vẽ tĩnh đúng `<svg>` của thư viện tới khi đổi hình (lúc đó mới gắn icon của thư
      viện, vẫn morph từ hình cũ); `zonedParts` dùng getter của `Date` khi chưa chọn múi giờ hay chọn trùng múi giờ trình
      duyệt; ô soạn trống không đo `scrollHeight`; mép cuộn đo ở khung hình đầu thay vì lúc gắn; `previewText` ghi nhớ.
    - A/B trên cloud (CPU 7×, xen kẽ, 10–14 lần mỗi bản): mỗi phần bớt 100–300 ms ở phần lớn các lượt, nhưng giữa các lượt
      số lệch ±200 ms theo tải máy (lượt cuối bốn bản gần như bằng nhau), nên laptop quyết định. Cloud CPU 4×: LCP hội thoại
      p75 1776 ms.
    - Bộ tốc độ in thêm từng khung hình dài trước LCP: bắt đầu+dài, phần vẽ, ba script dài nhất (ai gọi → file, ms;
      `MessagePort.onmessage` là một lượt render của React).
- `apps/web/src/i18n/strings.test.ts`: key en/vi trùng nhau (lá), chuỗi en không có dấu tiếng Việt (trừ danh sách cho
  phép: tên riêng, ví dụ), không có `t('…', '…')` fallback, JSX không có chữ tiếng Việt viết cứng.

## Acceptance criteria

1. Người mới (không hội thoại nào) mở hội thoại với agent thấy thẻ giới thiệu và gợi ý; bấm gợi ý điền vào ô nhập.
2. Trang chính có "Bắt đầu" với 4 bước tính từ dữ liệu thật; ẩn được; tự ẩn khi xong.
3. Lỗi render ở một trang không làm trắng app; mất mạng hiện banner, có lại thì tự đọc lại; URL lạ hiện 404; người không
   có quyền vào `/admin` thấy trang "không có quyền", không thấy banner đỏ.
4. Ctrl/⌘ K mở bảng lệnh tìm được trang, hội thoại, agent, thành viên, việc (không dấu); `?` mở phím tắt; phím một chữ
   không chạy khi đang gõ.
5. Cài đặt có hai nhóm Cá nhân/Tổ chức theo registry; Hồ sơ, Tùy chọn, Thông báo dùng được; ngôn ngữ lưu ở server;
   preference thông báo lưu được với `expected_version`, có audit, có test route authorization.
6. `/inbox` liệt kê việc chờ người xem, mở đúng chỗ, số đếm khớp chuông.
7. Góp ý gửi được từ mọi trang, admin xem được; route có dòng trong `route_authorization.py`; giới hạn mỗi ngày.
8. axe: 0 serious/critical trên trang hành trình ở vi/en, desktop/mobile. Web vitals và ngân sách bundle đạt (§10).
9. Test i18n (§10) xanh; review chữ tiếng Việt xong.
10. Mọi tính năng trên chạy ở 390×844 không tràn ngang.

## Verification

Theo rule 8 và rule 18: test đích khi làm; trước merge chạy `npm run build`, `npm test`, `npm run test:api`,
`npm run test:db`, Playwright pass (a11y, luồng của PR, và `npm run test:e2e:perf` cho tốc độ) với ảnh chụp trong
`/mnt/project-files/reviews/step-8/`. Kết quả từng PR ghi ở §12 và `/mnt/project-files/plans/status/step-8.md`.

## 11. Gap của audit và quyết định

| Gap | Quyết định | Mục |
|---|---|---|
| G1, G2 | must, vòng 1 | §1 |
| G3–G6 | must (G6 should, làm cùng) | §2 |
| G7, G8 | must | §3 |
| G9, G10 | must (mục bước 3/4 khi API có) | §4 |
| G11 | must, khi bước 4 xong | §9 |
| G12 | must | §6 |
| G13 | should, cùng bước 7 | §9 |
| G14 | must | §7 |
| G15 | should, vòng 1 | D18 |
| G16 | should, vòng 1 | §8 |
| G17, G18 | should, vòng 1 | §10 (kiểm 390×844) |
| G19 | could: bỏ nhãn "Platform" khỏi header widget với người không phải admin | — |
| G20–G23 | must | §10 |
| G24 | should: review chữ cùng §10 | §10 |
| G25 | should: giữ quyết định org gốc chỉ cho admin (19/10); xem lại sau usability test E3 | — |
| G26 | must, làm sau khi bước 5 merge #272 (PR 11) | §9, §12 |
| G27 | could | — |
| G28 | must (preference) / bước 7 (gửi) | §5 |

## 12. Kết quả triển khai

Cập nhật theo từng PR.

- PR #242 (D6, D7 phần FE): Cài đặt thành trung tâm tài khoản: registry mục (`components/settings/sections.tsx`), nhóm
  Cá nhân / Tổ chức, Hồ sơ, Tùy chọn (ngôn ngữ, sáng/tối), bố cục điện thoại kiểu danh sách. Ảnh:
  `/mnt/project-files/reviews/step-8/pr1-settings/`.
- PR 2 (D7 phần server, D8, D9, G9, G28): migration 0075 (`user_preferences.locale`, `notification_preferences`),
  route preference nhận từng trường riêng (không gửi = giữ), audit theo trường đổi; `allows` cho bước 7; mục
  `/settings/notifications` (kênh × nhóm, xin quyền trình duyệt khi bật, hướng dẫn khi bị chặn hoặc không hỗ trợ);
  `BrowserNotifier` hiện thông báo hệ thống khi người dùng không ở trên tab (gom 800 ms, quá 3 thì một thông báo gộp),
  bấm vào mở đúng chỗ như trong chuông; `<html lang>` đúng ngôn ngữ ngay lúc mở trang. Browser pass: bật kênh trình
  duyệt, người quản lý duyệt phiếu → người rà soát (đang ở tab khác) nhận "Được giao việc", bấm vào mở /tasks; chọn
  English → trình duyệt mới mở bằng English; axe 0 lỗi. Ảnh: `/mnt/project-files/reviews/step-8/pr2-notifications/`.
- PR 3 (D11, D20, ER-1, E4): lỗi API nói chuyện gì xảy ra và làm gì tiếp, có mã yêu cầu chép được; trang 404 (thay cho
  chuyển thầm về Trang chính), trang "chưa có quyền" cho Quản trị, Tổng quan, Template, Tickets; `ErrorBoundary` cho cả
  app và từng trang (tự thử lại khi đổi URL); dải báo mất mạng. a11y: tên đọc được khớp chữ hiện (Dropdown, menu tài
  khoản, số trên chuông, nút run/ID ở Quản trị), avatar mờ đủ tương phản, bảng cuộn ngang dùng được bằng bàn phím. Cổng
  axe trong e2e (`tests/e2e/a11y.spec.ts`, wcag2a/aa/21a/21aa): 0 lỗi serious/critical trên trang đăng nhập, trang của
  người dùng (vi, en, điện thoại) và trang quản trị. Ảnh: `/mnt/project-files/reviews/step-8/pr3-errors/`.
- PR 4 (D4, D5, D18; NV-1, NV-2, NV-3, CV-16): bảng tìm kiếm và lệnh (Ctrl/⌘ K, nút "Tìm kiếm" ở thanh bên, nút tìm ở
  thanh trên điện thoại), lọc theo loại, `GET /search` cho tin nhắn và tệp, danh sách phím tắt (`?`), `/`, `n`, `g` rồi
  `h`/`t`/`m`/`s` (`g i` đi tới "Cần xử lý" đến cùng `/inbox` ở PR 7), đổi tên hội thoại tại chỗ (`PATCH
  /conversations/{id}`, migration 0077, audit `conversation.renamed`). Browser test `tests/e2e/ux-navigation.spec.ts`
  (`@ns:NV-1`, `@ns:NV-2`, `@ns:NV-3`, `@ns:CV-16`); cổng axe thêm bảng lệnh và danh sách phím tắt. Ảnh:
  `/mnt/project-files/reviews/step-8/pr4-navigation/`.
- PR 5 (D12, D13; ER-2, ER-3, E6): trang Trợ giúp `/help`, hộp thoại "Gửi góp ý" từ menu tài khoản, trang Trợ giúp và
  bảng lệnh, tab "Góp ý" trong Quản trị, thông tin phiên bản chép được, link trang trạng thái theo cấu hình runtime
  (`CAI_STATUS_PAGE_URL`). Migration 0082 (bảng `feedback`, RLS). Sửa thêm: thân Modal cuộn được thì nhận focus (axe
  `scrollable-region-focusable` của danh sách phím tắt ở màn 1280×720). Browser test `tests/e2e/ux-help.spec.ts`
  (`@goal:E6`, `@ns:ER-2`, `@ns:ER-3`); cổng axe thêm `/help`, hộp thoại góp ý và tab Góp ý. Ảnh:
  `/mnt/project-files/reviews/step-8/pr5-help/`.
- PR 5b (D11, ER-1): ô "Giao việc" ở Trang chính (cả bản widget) và ô soạn của hội thoại mới giữ nút gửi khi chưa biết agent
  nhận việc (danh bạ agent chưa về, hoặc org chưa có agent), kèm dòng "Đang tải danh sách agent…" hoặc "Tổ chức chưa có
  agent nào để giao việc."; `no_target_agent` có câu riêng thay cho câu 422 chung. Browser test thêm ở
  `tests/e2e/ux-errors.spec.ts`. Ảnh: `/mnt/project-files/reviews/step-8/pr5b-home-send/`.
- PR 7b (D10; AC-3, AG-4, E1): chưa đọc theo người (`conversation_reads`, `unread`, `POST /conversations/{id}/read`) và
  ẩn agent khỏi thanh bên (`agent_sidebar_hidden`, `GET/PUT /hidden-agents`), migration 0089. Browser test
  `tests/e2e/ux-sidebar-unread.spec.ts` (`@ns:AC-3`, `@ns:AG-4`). Ảnh: `/mnt/project-files/reviews/step-8/pr7b-unread/`.
- PR 7a (D10; AC-3, AC-4, E1): trang `/inbox` và mục "Cần bạn xử lý" có số, `g i`, bảng lệnh; trạng thái cần bạn / đang
  chạy ở thanh bên; danh sách hội thoại thêm `working`, `waiting_reason = approval` và `waiting_proposal_id`. Sửa thêm: giao
  việc ở Trang chính thì URL chuyển sang `/conversations/<id>` (trước kẹt ở `/conversations/new` vì điều hướng chạy trong
  transition, F5 mất hội thoại); tên hội thoại ở thanh bên bị cắt còn vài chữ vì nút đổi tên/xóa giữ chỗ; việc đang chờ
  lặp dòng duyệt của cùng hội thoại. Browser test `tests/e2e/ux-inbox.spec.ts` (`@ns:AC-3`, `@ns:AC-4`); cổng axe thêm
  `/inbox` (desktop, điện thoại). Ảnh: `/mnt/project-files/reviews/step-8/pr7a-inbox/`.
- PR 6 (D1–D3, D19; ON-2, ON-3, ON-4, ON-5, ON-8, E1): thẻ "Bắt đầu với cAI" trên Trang chính (gặp đội, các bước tính
  từ dữ liệu thật, ẩn được), hội thoại trống có dòng "Việc tôi làm" và gợi ý từ `starters` của Template hoặc skill đang
  bind; `starters` trong model Template (validate, tài liệu ở `docs/guides/template-guide.md`), `starters` và `skills`
  trong `GET /agents`. Browser test `tests/e2e/ux-onboarding.spec.ts` (`@goal:E1`, `@ns:ON-2`…`@ns:ON-8`); cổng axe thêm
  thẻ Bắt đầu và hội thoại trống có gợi ý. Ảnh: `/mnt/project-files/reviews/step-8/pr6-onboarding/`.
- PR 8b (D6, D11, D16; E1, E5): `GET /me/access` trả cờ mục dùng được của chính người gọi (`admin`, `tickets`,
  `model_settings`, `provider_keys`, `connectors_admin`, `data_export`); mỗi cờ chạy đúng kiểm quyền (có audit) của route
  nó đại diện, cờ chỉ để ẩn/hiện, route vẫn tự kiểm quyền. Web đọc một lần (`api/useAccess.ts`, các nơi dùng chung một
  request) thay cho 6 lần gọi thử lúc mở app mà member không role nhận 403 (`/admin/overview`, `/tickets` hai lần,
  `/settings/model`, `/settings/provider-keys`, `/settings/usage`, `/org/exports`); Thành viên chỉ đọc `/admin/roles` khi
  có `admin`; phần quản trị Kết nối theo `connectors_admin`. Mục Model hiện cả khi danh mục model tạm lỗi (trước bị ẩn), để
  trang báo lỗi thay vì mất mục. Sơ đồ agent chỉ đọc cấu hình của agent mà `/members` trả `agent` (cùng kiểm `agent.read`
  với route cấu hình): member không role trước nhận 9 lần 403 `/agents/{id}/configuration` mỗi lần mở app, nay 0. Test:
  `backend/tests/integration/test_me_access.py` (cờ khớp route cho 5 persona), `AgentHierarchy.test.tsx`.
- PR 9a (D14, D19; CV-2, CV-4, E1): dán ảnh/tệp vào ô soạn = đính kèm; đọc chính tả trong ô soạn hội thoại và ô "Giao
  việc" (§8; `components/common/Dictation.tsx`). Không backend. Browser test `tests/e2e/ux-composer.spec.ts` (`@ns:CV-2`,
  `@ns:CV-4`; nhận dạng giọng nói giả trong trang). Ảnh: `/mnt/project-files/reviews/step-8/pr9-composer/`.
- PR 9b (D19; CV-12, E1): xem trước file agent tạo (§8b): `GET /files/{file_id}/preview` (`FilePreviewView`, dòng trong
  `route_authorization.py`), hộp `components/workspace/FilePreview.tsx`, thẻ file dưới câu trả lời có "Xem trước" và "Tải
  xuống". Template test `_sample`: điều phối bind thêm `files_save`. Test: `backend/tests/integration/test_file_preview.py`,
  `FilePreview.test.tsx`; browser test `tests/e2e/ux-file-preview.spec.ts` (`@ns:CV-12`, model scripted
  `model-scripts/file-preview.json`). Ảnh: `/mnt/project-files/reviews/step-8/pr9-preview/`.
- PR 9c (D19; ST-3, MO-2, E1): múi giờ riêng (§8c; migration 0094, `requester_timezone` cho agent, `lib/locale.ts`) và cài
  cAI như ứng dụng (§8d; manifest, `lib/install.ts`, mục Trợ giúp). Test: `test_user_preferences.py` (lưu, bỏ, 422, audit),
  `test_template_platform.py` (agent nhận múi giờ requester), `test_org_timezone_prompt.py`, `lib/locale.test.ts`,
  `lib/install.test.tsx`; browser test `tests/e2e/ux-timezone.spec.ts` (`@ns:ST-3`) và `tests/e2e/ux-install.spec.ts`
  (`@ns:MO-2`, CDP `Page.getInstallabilityErrors`). Ảnh: `/mnt/project-files/reviews/step-8/pr9c-timezone-install/`.
- PR 10 (D21; E2): chữ do server viết theo ngôn ngữ của người đọc (§8e). Test: `test_platform_messages_en.py` (key, tham số,
  không còn chữ tiếng Việt, chọn bản theo người đọc), `test_step_approval_flow.py` (tiêu đề phiếu và câu xin duyệt bằng tiếng
  Anh ở lượt đầu và lượt resume, feedback cho model vẫn tiếng Việt), `test_usage_caps.py` (thông báo hạn mức cho admin và câu
  request dừng cho requester theo ngôn ngữ của mỗi người), `RoomParts.test.tsx` (tin bị ẩn lấy chữ từ catalog của web);
  browser test `tests/e2e/ux-server-language.spec.ts` (`@goal:E2`). Ảnh: `/mnt/project-files/reviews/step-8/pr10-server-language/`.
- Polish (E1, G17/G18): member không role thấy dòng "Chưa được cấp quyền dùng agent nào" dưới tiêu đề Agent & cuộc trò
  chuyện thay vì tiêu đề trống (`Sidebar.test.tsx`); nút Mở/Dừng/Tạm dừng/Sửa lịch ở Hoạt động có viền như nút khác; danh
  sách connector ở Kết nối không tràn mép phải trên điện thoại (`grid-cols-1`); tài khoản cá nhân một tài khoản: nút Kết
  nối/Ngắt cùng hàng trạng thái; Tổng quan › Template hiện hành: "Lưu bởi" hiện tên người thay id. Ảnh:
  `/mnt/project-files/reviews/step-8/polish-other-screens/`.
- Browser test cho ST-1 (PR 1 chưa có tag `@ns`): `tests/e2e/ux-settings.spec.ts` (`@goal:E1 @ns:ST-1`): người dùng thường chỉ
  thấy nhóm Cá nhân, admin thêm nhóm Tổ chức; đổi ngôn ngữ thì lưu ở tài khoản và trình duyệt mới mở đúng ngôn ngữ; điện
  thoại là danh sách mục, vào mục có nút quay lại, không cuộn ngang.
- PR 11 (G26; E1): hoàn thiện máy tính agent sau khi bước 5 merge #272. Phóng to: khung chuyển host của nó ra `<body>`
  (fixed, z-50) để phủ cả thanh bên (`<main>` có `isolate` nên z-40 bên trong không vượt được), không dựng lại live view
  (canvas và websocket giữ nguyên), focus về nút Thu nhỏ. Màn hình có trần chiều cao (`min(100%, maxH × w / h)`, giữa): hộp
  thoại duyệt `100dvh − 22rem`, khung phóng to `100dvh − 15rem`, để màn hình và nút cùng vừa ở 1280×720. Tiếp quản trong
  hộp thoại: nút ngay dưới màn hình, lời nhắc bên dưới nút, chọn live thì cuộn tới khối live; nút chọn chế độ đăng nhập chia
  đôi và xuống dòng trên điện thoại (`SegmentedSwitch fill`). "Cần bạn": server trả quyền chỉ giữ `hold_until` khi run đang
  lái phiên còn `waiting_human` (trước giữ mãi sau một lần tiếp quản); web ẩn nhãn khi người dùng đang điều khiển, trừ khi
  nhãn là nút mở yêu cầu đang chờ; dòng ở dải hội thoại ưu tiên "Bạn đang điều khiển". 20 key chữ người đọc của máy tính có
  bản tiếng Anh (`messages_en.py`). Thẻ duyệt tool: không có bản xem trước thì một câu thường thay cho mã
  `preview_not_supported`; id tool, connector dài xuống dòng. Còn lại cho bước 5: mô tả hành động và lý do của
  `computer/executor.py` `_describe` và `computer/classify.py` là chữ tiếng Việt viết sẵn (model cũng đọc), nên tài khoản
  tiếng Anh vẫn thấy "bấm “Gửi” on shop.localhost". Test: `test_computer_service.py`
  (`test_return_control_keeps_the_hold_only_while_a_run_waits_for_the_user`), `computer.test.tsx` (4), `ApprovalPanel.test.tsx`;
  browser test `tests/e2e/computer.spec.ts` thêm kiểm phóng to phủ thanh bên và nút Trả quyền không bị đè (desktop, điện
  thoại). Ảnh: `/mnt/project-files/reviews/step-8/g26-computer-polish/`.
- PR 12 (E1, G17/G18; từ lượt soát hình của bước 9): dòng "đang dùng máy tính" thành hai cụm xuống hàng được, nên trên
  điện thoại tiếng Anh nhãn trạng thái và "Xem" xuống hàng dưới thay vì bị cắt ngoài mép phải (tên trang co trước); thẻ việc
  ghim: trạng thái co ("Waiting …") thay vì tràn xuống dưới nút việc; Quản trị › Spaces: bốn nút của một dòng xuống hai hàng
  để cột Người không còn một chữ mỗi dòng ở 1280 px; gợi ý "Ctrl K" ẩn trên màn hình cảm ứng; thẻ duyệt tool: tên đối số giữ
  một dòng (PR 11 đặt break-all ở cả hai cột nên tên bị chia từng chữ trên điện thoại), giá trị xuống dòng ở khoảng trắng. Test: `computer.spec.ts`
  (điện thoại: "Xem" của dòng máy tính không bị cắt). Ảnh: `/mnt/project-files/reviews/step-8/strip-line-polish/`.
- Sửa lỗi (23/10, thấy ở browser pass của Spec 114): người mới vào space thấy bước "Giao việc đầu tiên" đã tích và số "1"
  dưới agent điều phối, vì routine của Template mở sẵn hội thoại cho người giám sát đầu tiên. Thêm `awaiting_routine` vào
  `ConversationView` (§1); web bỏ các hội thoại này khỏi danh sách hiển thị. Test: `test_template_platform.py`
  (`awaiting_routine` tới tin đầu tiên), `App.test.tsx` (không có số dưới agent, mở theo id vẫn được).
