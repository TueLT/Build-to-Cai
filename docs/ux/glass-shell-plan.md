# Khung app kính nổi: rule, plan và prompt cho agent code

> Soạn 14/10/2026 để giao cho agent code (Antigravity). Đây là việc **chỉ đổi UI**: UX, luồng, quyền và API giữ
> nguyên. Thứ tự đọc: §1 Prompt (dán cho agent) → §2 Rule → §3 Quyết định thiết kế → §4 Plan → §5 Nghiệm thu.

---

## 1. Prompt (dán nguyên khối này cho agent)

```text
Bạn làm việc trong repo cAI (React + TypeScript + Vite + Tailwind 3.4, app ở apps/web). Đọc trước:
AGENTS.md, apps/web/PRODUCT.md, và toàn bộ file docs/ux/glass-shell-plan.md (file này).

Nhiệm vụ: bỏ thanh trên cùng (Topbar) của app và thay bằng khung "kính nổi" kiểu app của Apple trên macOS 26,
mức hoàn thiện ngang Linear. Cụ thể:
1. Bỏ hẳn Topbar: không còn thanh, viền dưới, tiêu đề trang, nút sáng/tối, nút ngôn ngữ, nút đóng/mở Inspector.
2. Chỉ giữ nút thông báo, nổi ở góc trên phải vùng nội dung, dạng viên nang kính (glass) không viền,
   popover thông báo cũng là kính. Hành vi popover giữ y hệt hiện tại.
3. Nút thu sidebar chuyển vào đầu sidebar; khi sidebar đang ẩn (desktop đã thu, hoặc mobile) có một viên nang kính
   ở góc trên trái để mở lại.
4. Ngôn ngữ (vi/en) và sáng/tối nằm ở Cài đặt › Giao diện (sáng/tối đã có sẵn ở đó; thêm mục Ngôn ngữ).
5. Sidebar thành tấm kính nổi lùi vào 8px, bo góc lớn, như sidebar của macOS 26.
6. Mọi viên nang và popover là kính mờ nền thật: nền bán trong suốt + backdrop-filter blur, nội dung trôi phía sau
   phải thấy mờ nhòe qua viên nang (không phải nền đặc trông giống kính).
7. Mép cuộn mờ kiểu Claude: khi một vùng cuộn còn nội dung phía trên (đã cuộn xuống) thì mép trên của vùng đó mờ
   dần; khi còn nội dung phía dưới thì mép dưới mờ dần. Ở đầu/cuối danh sách thì mép tương ứng tắt.

Làm đúng §2 Rule, §3 Quyết định thiết kế, §4 Plan (theo thứ tự bước), rồi chạy §5 Nghiệm thu và báo cáo
ngắn gọn bằng tiếng Việt: đã đổi gì, đã chạy check nào và kết quả thật, còn hạn chế gì.
Không push, không mở PR, không merge. Nếu gặp điều plan không nói và ảnh hưởng thiết kế hoặc UX, dừng lại và hỏi.
```

---

## 2. Rule

### Rule của dự án (từ AGENTS.md — bắt buộc)

- Chỉ sửa trong phạm vi việc này (thư mục `apps/web/src` và test liên quan). Không thêm feature, framework, thư viện,
  ESLint/Prettier hay gate lint/format. Không đụng backend, API, migration, pipeline CI/CD.
- Không push, không mở PR, không tự merge. Làm trên branch hiện tại hoặc một task branch tạo bằng `--no-track`.
- Tài liệu, comment và trao đổi bằng **tiếng Việt**; giữ nguyên thuật ngữ kỹ thuật, identifier, tên công nghệ.
  Comment trong code theo giọng và mật độ của code xung quanh (giải thích *vì sao*, không kể lại *cái gì*).
- Không khẳng định một check đã chạy nếu chưa chạy. Báo đúng kết quả, kể cả khi fail.
- Không khôi phục feature legacy, không sửa diagram, không đặt ngày/lịch trong tài liệu.
- Không đưa credential, dữ liệu công ty hay người thật vào repo.

### Rule thiết kế (cam kết đã chốt — xem apps/web/PRODUCT.md)

- **Giữ nguyên:** mascot pixel của agent (`CaiMascot`, `lib/caiMascotSprite.ts`), logo cAI
  (`/logo-brand-mark-light.svg`, `/logo-brand-mark-dark.svg`), font hệ thống theo ADR 015 (`--font-sans`, `--font-mono`).
- **Bảng màu trung tính hiện có giữ nguyên** (các token oklch trong `:root` và `[data-theme="dark"]` của `styles.css`).
  Không thêm màu nhấn mới. Component dùng token vai trò (`--selected`, `--info`…), không gọi thẳng `--blue`.
- **Kính chỉ dùng cho khung nổi** (viên nang, popover thông báo, sidebar) **và dải mép cuộn** (§3, Bước 7). Không blur
  vùng rộng cả bề ngang hay lớp phủ lớn lên nội dung đang chuyển động (xem lý do ở comment `WorkspaceView.tsx` quanh
  dòng 336: blur rộng làm vẽ lại tốn GPU). Ngoại lệ mép cuộn được phép vì: dải thấp (≤ `--chrome-top`), blur nhỏ
  (8px), và chỉ bật `backdrop-filter` khi mép đang hiện; khi tắt thì không có `backdrop-filter`.
- **Không viền xám** quanh khối kính. Mép kính là một dải sáng mảnh phía trong (specular) + bóng mềm có độ lệch;
  không dùng bóng lệch cứng (`4px 4px 0`), không quầng sáng màu, không chữ gradient.
- Tương phản: chữ trên kính ≥ 4.5:1 ở cả sáng và tối; focus bàn phím luôn thấy được (`--ring`).
- Phải có đường lui: trình duyệt không hỗ trợ `backdrop-filter`, hoặc người dùng bật giảm trong suốt/giảm chuyển động
  → kính thành nền đặc `--card`, không hiệu ứng scale.
- Chuyển động: dùng `--ease-out`, `--transition` (150ms) đã có; không thêm hiệu ứng vào rải rác.
- Không đổi copy hiện có ngoài các nhãn mới nêu trong plan.

---

## 3. Quyết định thiết kế (đã chốt, không tự đổi)

| Hạng mục | Quyết định |
| --- | --- |
| Hướng | Chuẩn ngành làm thật kỹ. Thước đo: app Apple macOS 26 (khung kính nổi), Linear (độ sắc, mật độ), Slack (hội thoại/phòng), Claude/ChatGPT (khung chat làm chủ màn). |
| Thanh trên cùng | Bỏ hẳn. Nội dung chạy tới mép trên; phía trên mỗi trang có một khoảng đệm trong suốt `--chrome-top` (56px) để viên nang không đè nội dung. Khoảng này nằm **trong** vùng cuộn của `<main>` nên khi cuộn nội dung trôi dưới viên nang kính. |
| Tiêu đề trang | Bỏ (không chuyển đi đâu). Header riêng của phòng chat (tên `# phòng` + thanh thành viên) vẫn hiện trong khung chat như hiện nay. |
| Thông báo | Viên nang kính 40×40px, góc trên phải vùng nội dung (cách mép trên 8px, cách mép phải 20px), huy hiệu số chưa đọc giữ như cũ. Khi Inspector đang mở và dock, viên nang nằm bên trái Inspector (neo theo cột nội dung, không theo cửa sổ). |
| Sidebar | Tấm kính nổi: lùi 8px trên/trái/dưới, bo `--radius-glass-lg` (14px), không viền phải, bóng mềm. Nút thu (`PanelLeftClose`) ở cuối hàng logo, chỉ hiện ≥ 768px. |
| Tay kéo đổi độ rộng | (15/10/2026) Không tô xám cả dải khi hover. Vùng bắt chuột rộng 10px nằm vắt qua mép sidebar (3px trong, 7px ngoài); chỉ báo là vạch 2px bo tròn (`.panel-resize-handle::after`, màu `--ring`, mờ 0.6 khi hover/kéo, 1 khi focus bàn phím), lùi khỏi hai đầu bằng `--radius-glass-lg` để không lòi ra ngoài góc bo. Inspector dùng cùng kiểu. |
| Mở lại sidebar | Viên nang kính góc trên trái: desktop chỉ hiện khi sidebar đã thu (`PanelLeftOpen`, nhãn "Hiện thanh bên"); mobile luôn hiện (`Menu`, nhãn "Mở menu"). |
| Nút đóng/mở Inspector | Bỏ. Inspector mở khi chọn task/thành viên/agent và có nút ✕ riêng; thư viện widget có nút riêng ở Trang chính. |
| Ngôn ngữ, sáng/tối | Cài đặt › mục nav đổi tên "Giao diện chat" → "Giao diện" (en: "Appearance"). Trang gồm: Chủ đề (đã có), **Ngôn ngữ (mới)**, Giao diện chat (đã có). |
| Chất liệu viên nang/popover | Kính kiểu iPhone (`.glass`, cập nhật 15/10/2026 theo yêu cầu user): thân gần trong (trắng 42%→18% từ trên xuống, tối 14%→5%) + `backdrop-filter: blur(14px) saturate(190%) brightness(1.06)` để màu nội dung phía sau xuyên qua. Mắt đọc ra "kính" nhờ ba thứ: **viền sáng chuyển màu** (`::before` + mask, sáng ở mép trên-trái, nhạt ở mép dưới-phải, không phải border), **hai dải phản chiếu** trong ở mép trên/dưới (độ dày), **thấu kính** sẫm nhẹ ở mép (`--glass-lens`) để vẫn ra kính trên nền trắng trơn. Rê chuột: kính sáng lên nhưng vẫn trong. Popover thông báo giữ `.glass-strong` (đục 86%) vì nhiều chữ. Đường lui nền đặc khi trình duyệt không hỗ trợ hoặc bật giảm trong suốt. Lưu ý: trên nền trắng trơn kính trong cỡ nào cũng gần như trắng; chất kính lộ ra khi nội dung cuộn dưới viên nang. |
| Mép cuộn mờ | Giống Claude/macOS 26 (scroll edge effect): dải mờ dần ở mép trên/dưới của vùng cuộn, gồm blur nhẹ (8px) + nền `--background` nhạt dần về trong suốt, mask gradient để không có đường cắt. Mép trên chỉ hiện khi `scrollTop > 0`; mép dưới chỉ hiện khi còn nội dung bên dưới. Hiện/tắt bằng opacity 150ms. Dải không bắt chuột (`pointer-events: none`), nằm dưới viên nang (z-10 < z-20). |
| Vùng có mép cuộn | `<main>` cuộn (trang thường, Thành viên): trên cao `--chrome-top` (dải phủ cả vùng viên nang), dưới 32px. Danh sách tin nhắn `ConversationView` (`scrollRef`) và `TaskPanel` (`.chat-stream`): trên 24px, dưới 24px (ngay trên ô soạn). Trang chính `WorkspaceView` (vùng cuộn dòng ~142): chỉ mép trên 24px, vì đáy đã có thanh giao việc nền đặc. Danh sách nhỏ khác (sidebar, popover, dropdown): không áp. |

### Token kính (thêm vào `styles.css`)

```css
:root {
  --chrome-top: 56px;             /* khoảng đệm trên cùng của <main>; thay --topbar-height */
  --chrome-inset-x: 20px;         /* viên nang cách mép phải/trái cột nội dung */
  --radius-glass: 9999px;         /* viên nang */
  --radius-glass-lg: 14px;        /* sidebar, popover */
  /* Kính kiểu iPhone (viên nang) — cập nhật 15/10/2026 */
  --glass-tint-top: rgb(255 255 255 / .42);
  --glass-tint-bottom: rgb(255 255 255 / .18);
  --glass-tint-top-hover: rgb(255 255 255 / .62);
  --glass-tint-bottom-hover: rgb(255 255 255 / .34);
  --glass-spec-top: rgb(255 255 255 / .9);     /* phản chiếu mép trên, phía trong */
  --glass-spec-bottom: rgb(255 255 255 / .35); /* phản chiếu mép dưới */
  --glass-rim-bright: rgb(255 255 255 / .95);  /* viền sáng chuyển màu: mép trên-trái */
  --glass-rim-soft: rgb(255 255 255 / .55);    /* mép dưới-phải */
  --glass-rim-mid: rgb(255 255 255 / .08);     /* giữa hai cạnh */
  --glass-lens: rgb(0 0 0 / .06);              /* thấu kính: sẫm nhẹ ở mép, để vẫn ra kính trên nền trắng */
  --glass-bg-strong: rgb(255 255 255 / .86);   /* popover có nhiều chữ */
  --glass-highlight: rgb(255 255 255 / .9);    /* sidebar */
  --glass-rim: rgb(0 0 0 / .05);               /* mép 0.5px, chỉ để tách khỏi nền trắng */
  --glass-shadow: 0 6px 20px rgb(0 0 0 / .10), 0 1px 2px rgb(0 0 0 / .08);
  --glass-filter: blur(14px) saturate(190%) brightness(1.06);
}
[data-theme="dark"] {
  --glass-tint-top: rgb(255 255 255 / .14);
  --glass-tint-bottom: rgb(255 255 255 / .05);
  --glass-tint-top-hover: rgb(255 255 255 / .2);
  --glass-tint-bottom-hover: rgb(255 255 255 / .09);
  --glass-spec-top: rgb(255 255 255 / .28);
  --glass-spec-bottom: rgb(255 255 255 / .08);
  --glass-rim-bright: rgb(255 255 255 / .45);
  --glass-rim-soft: rgb(255 255 255 / .2);
  --glass-rim-mid: rgb(255 255 255 / .04);
  --glass-lens: rgb(255 255 255 / .05);
  --glass-bg-strong: rgb(44 44 44 / .86);
  --glass-highlight: rgb(255 255 255 / .12);
  --glass-rim: rgb(255 255 255 / .06);
  --glass-shadow: 0 8px 24px rgb(0 0 0 / .45), 0 1px 3px rgb(0 0 0 / .3);
  --glass-filter: blur(14px) saturate(170%) brightness(.92);
}

/* Không đặt position ở .glass: popover thông báo dùng chung class với absolute/fixed của nó.
   ::before cần cha đã định vị (viên nang tự đặt relative). */
.glass {
  background: radial-gradient(120% 120% at 50% 35%, transparent 55%, var(--glass-lens)),
    linear-gradient(180deg, var(--glass-tint-top), var(--glass-tint-bottom));
  -webkit-backdrop-filter: var(--glass-filter);
  backdrop-filter: var(--glass-filter);
  box-shadow: inset 0 1px 1px var(--glass-spec-top), inset 0 -1px 1px var(--glass-spec-bottom),
    0 0 0 .5px var(--glass-rim), var(--glass-shadow);
}
/* Viền sáng chuyển màu: vẽ bằng mask (chỉ giữ dải 1px quanh mép), không phải border. */
.glass::before {
  content: ""; position: absolute; inset: 0; border-radius: inherit; padding: 1px; pointer-events: none;
  background: linear-gradient(135deg, var(--glass-rim-bright), var(--glass-rim-mid) 40%, var(--glass-rim-mid) 60%,
    var(--glass-rim-soft));
  -webkit-mask: linear-gradient(#000 0 0) content-box, linear-gradient(#000 0 0);
  -webkit-mask-composite: xor;
  mask: linear-gradient(#000 0 0) content-box exclude, linear-gradient(#000 0 0);
}
.glass-strong { background: var(--glass-bg-strong); }
@supports not ((backdrop-filter: blur(1px)) or (-webkit-backdrop-filter: blur(1px))) {
  .glass { background: var(--card); }
}
@media (prefers-reduced-transparency: reduce) {
  .glass { background: var(--card); -webkit-backdrop-filter: none; backdrop-filter: none; }
}

/* Viên nang nổi (chuông, mở sidebar) */
.chrome-bubble {
  position: relative;
  width: 40px; height: 40px; border-radius: var(--radius-glass);
  display: inline-flex; align-items: center; justify-content: center;
  color: var(--foreground); cursor: pointer;
  transition: transform var(--transition), background-color var(--transition);
}
/* Rê chuột: kính sáng lên một chút nhưng vẫn trong (không thành nút trắng đặc). Đường lui (@supports not /
   giảm trong suốt) đặt SAU rule này, cùng selector, nền var(--secondary). */
.chrome-bubble.glass:not(.glass-strong):hover {
  background: radial-gradient(120% 120% at 50% 35%, transparent 55%, var(--glass-lens)),
    linear-gradient(180deg, var(--glass-tint-top-hover), var(--glass-tint-bottom-hover));
}
.chrome-bubble:active { transform: scale(.96); }
.chrome-bubble:focus-visible { outline: 2px solid var(--ring); outline-offset: 2px; }
@media (prefers-reduced-motion: reduce) { .chrome-bubble:active { transform: none; } }

/* Mép cuộn mờ: hai dải absolute trong một wrapper position: relative bọc vùng cuộn (không nằm trong vùng cuộn,
   nên không đổi layout hay scrollHeight). Hook đặt data-on trực tiếp lên DOM, không re-render React. */
.scroll-edge {
  position: absolute; left: 0; right: 0; z-index: 10; pointer-events: none;
  opacity: 0; transition: opacity var(--transition) var(--ease-out);
}
.scroll-edge[data-edge="top"] {
  top: 0; height: var(--edge-h, 24px);
  background: linear-gradient(to bottom, color-mix(in oklch, var(--background) 85%, transparent), transparent);
  -webkit-mask-image: linear-gradient(to bottom, #000 50%, transparent);
  mask-image: linear-gradient(to bottom, #000 50%, transparent);
}
.scroll-edge[data-edge="bottom"] {
  bottom: 0; height: var(--edge-h, 24px);
  background: linear-gradient(to top, color-mix(in oklch, var(--background) 85%, transparent), transparent);
  -webkit-mask-image: linear-gradient(to top, #000 50%, transparent);
  mask-image: linear-gradient(to top, #000 50%, transparent);
}
.scroll-edge[data-on] {
  opacity: 1;
  -webkit-backdrop-filter: blur(8px);
  backdrop-filter: blur(8px);
}
@media (prefers-reduced-transparency: reduce) {
  .scroll-edge[data-on] { -webkit-backdrop-filter: none; backdrop-filter: none; } /* còn lại gradient mờ dần */
}
@media (prefers-reduced-motion: reduce) { .scroll-edge { transition: none; } }
```

Trình duyệt không hỗ trợ `backdrop-filter` tự rơi về gradient mờ dần (vẫn đúng ý "mép mờ"), không cần `@supports`.

Huy hiệu `.bell-count` (styles.css ~dòng 779) đang có `border: 2px solid var(--background)`: trên kính viền này lộ
thành vòng trắng/xám. Đổi thành `box-shadow: 0 0 0 2px var(--glass-bg-strong)` hoặc bỏ viền, kiểm cả sáng/tối.

---

## 4. Plan (làm theo thứ tự; mỗi bước build được)

Số dòng là tại commit `f07cd5cf`; nếu lệch, tìm theo tên.

### Bước 1 — Token và CSS khung (`apps/web/src/styles.css`)

1. Thêm token và class kính ở §3. Đổi `--topbar-height: 54px` (dòng ~95) thành `--chrome-top: 56px` và **thay mọi chỗ
   dùng `--topbar-height`** trong repo (tìm `topbar-height`): `styles.css`, `App.tsx`, `components/common/Toaster.tsx:120`,
   `components/workspace/ConversationView.tsx:1521`, `components/workspace/TaskPanel.tsx:157`.
2. Xóa block `.topbar`, `.breadcrumb`, `.topbar .icon-button` (dòng ~505–526).
3. `.workspace-container` (dòng ~457): `min-height: 100dvh`.
4. `.sidebar` (dòng ~459): `margin: 8px 0 8px 8px; height: calc(100dvh - 16px); top: 8px; border-right: 0;
   border-radius: var(--radius-glass-lg);` nền giữ `var(--sidebar)` (đặc — sidebar nằm trong bố cục nên không có gì
   để blur), thêm `box-shadow: inset 0 1px 0 var(--glass-highlight), inset 0 0 0 .5px var(--glass-rim), var(--glass-shadow)`.
5. Hiệu ứng thu/hiện (dòng ~534–548): `.sidebar[data-motion~="float"] { position: fixed; inset: 8px auto 8px 8px; }`,
   `.sidebar[data-motion~="away"] { transform: translateX(calc(-100% - 32px)); }` (đi hẳn ra ngoài cả bóng).
6. Mobile drawer (dòng ~551–570): `.sidebar { inset: 8px auto 8px 8px; transform: translateX(calc(-100% - 32px)); }`.
7. `.inspector-wrap` và `.inspector` (dòng ~588, ~614): chiều cao `100dvh` (không trừ thanh trên nữa). Mobile
   (dòng ~684): `inset: 0 0 0 auto; height: 100dvh`. Sửa comment z-index nhắc tới `.topbar` cho đúng (viên nang z-20).
8. Thêm `.main-column { position: relative; flex: 1; min-width: 0; display: flex; flex-direction: column; }` và vị trí
   viên nang: `.chrome-left { position: absolute; top: 8px; left: var(--chrome-inset-x); z-index: 20; }`,
   `.chrome-right { position: absolute; top: 8px; right: var(--chrome-inset-x); z-index: 20; }`.
   Không đặt `z-index`/`isolation` cho `.main-column` (để popover và Inspector mobile xếp lớp đúng).
9. Đổi `.bell-count` như §3.

### Bước 2 — Tách chuông thông báo khỏi Topbar

1. Tạo `components/workspace/NotificationBell.tsx`: chuyển nguyên phần chuông + popover từ `Topbar.tsx` (state mở/đóng,
   `usePresence`, bẫy focus, Escape/click ngoài, danh sách, footer, `KNOWN_KINDS`, `KIND_TONE`, `BELL_COUNT_MAX`,
   `notificationKindKey`). Props chỉ còn: `notifications`, `notificationsLoading`, `notificationsError`,
   `onReloadNotifications`, `onOpenNotificationTarget`, `onMarkAllNotificationsRead?`, `onViewAllTasks?`,
   `viewAllLabel?`. Export `NotificationBell` (bọc `React.memo`) và `notificationKindKey`.
2. Nút chuông: `className="chrome-bubble glass"`; khi mở thêm `glass-strong`. Giữ nguyên `aria-label`
   (`common.notifications` → "Thông báo"), `aria-describedby`, `aria-haspopup`, `aria-expanded`, huy hiệu.
3. Popover: bỏ `border border-[var(--border)] bg-[var(--card)] shadow-2xl rounded-xl`, thay bằng
   `glass glass-strong rounded-[var(--radius-glass-lg)]`. Header/footer bỏ `bg-[var(--card)]` (để trong suốt theo
   panel), giữ đường chia `border-[var(--border)]` mảnh bên trong. Vị trí mobile:
   `top-[calc(var(--chrome-top)+0.5rem)]`. Mọi role/aria/hành vi giữ nguyên.
4. `components/workspace/WorkspaceView.tsx:25`: import `notificationKindKey` từ `./NotificationBell`.
5. Xóa `Topbar.tsx`. Đổi `Topbar.test.tsx` → `NotificationBell.test.tsx`: render `<NotificationBell …/>` với props mới
   (bỏ `currentPage`, `theme`, `onToggleTheme`, `onToggleSidebar`, `isInspectorOpen`, `onToggleInspector`); mọi assert
   giữ nguyên (chúng chỉ kiểm thông báo).

### Bước 3 — Khung nổi trong App (`apps/web/src/App.tsx`)

1. Tạo `components/workspace/ShellChrome.tsx` (memo) gồm:
   - Trái: nút mobile `chrome-bubble glass md:hidden`, icon `Menu`, nhãn `common.toggleSidebar` ("Mở menu"),
     `onClick={onToggleSidebar}`; nút desktop chỉ render khi `useSidebarCollapsed()` là true, class
     `chrome-bubble glass hidden md:inline-flex`, icon `PanelLeftOpen`, nhãn `common.showSidebar`,
     `data-testid="sidebar-collapse-toggle"`.
   - Phải: `<NotificationBell …/>`.
2. Trong `App.tsx` (khối render ~dòng 753–1016):
   - Xóa `<Topbar …/>`, import `Topbar`, `TopbarSlotContext` và `TopbarSlotContext.Provider` bao ngoài;
     xóa state `topbarSlot` (~dòng 423) và `conversationTitle`/`conversationAgentName` (~dòng 433–438) nếu không còn
     nơi dùng; xóa `theme`/`toggleTheme` (~dòng 314, 612) và import `setThemePreference`, `useResolvedTheme` nếu thừa;
     xóa `toggleInspector` nếu không còn nơi dùng.
   - Bọc `<main>` trong `<div className="main-column">…</div>`; đặt `<ShellChrome …/>` trong `main-column`, **sau**
     `<main>` (thứ tự Tab: bỏ qua tới nội dung → nội dung → chuông là chấp nhận được; nếu muốn chuông trước nội dung
     thì đặt trước `<main>`, nhưng giữ link "Bỏ qua tới nội dung chính" hoạt động).
   - Props cho chuông lấy đúng như Topbar đang nhận (notifications, loading, error, reload, open target, mark all,
     `onViewAllTasks`/`viewAllLabel` theo admin).
   - Class của `<main>` (~dòng 786–799), thay chiều cao/đệm trên:
     - workspace: `overflow-hidden p-0 pt-[var(--chrome-top)] h-[100dvh]`
     - template: `overflow-hidden px-6 pb-4 md:px-8 pt-[var(--chrome-top)] h-[100dvh]`
     - conversation: `overflow-hidden px-6 pb-0 md:px-8 pt-[var(--chrome-top)]`
     - members: `flex h-[100dvh] flex-col overflow-y-auto px-6 pb-0 md:px-8 pt-[var(--chrome-top)] [scrollbar-gutter:stable] lg:overflow-hidden`
     - còn lại: `px-6 md:px-8 pb-6 md:pb-8 pt-[var(--chrome-top)] overflow-y-auto [scrollbar-gutter:stable] h-[100dvh]`
       (admin/overview: `pb-4`).
   - Comment `isolate` của `<main>` nhắc "topbar": sửa thành viên nang/popover thông báo.
3. `ConversationView.tsx:1521` và `TaskPanel.tsx:157`: `h-[calc(100dvh-var(--chrome-top)-0.75rem)]` (giữ khoảng 12px ở
   đáy như cũ, vì đệm trên giờ đã nằm trong `--chrome-top`).
4. `Toaster.tsx:120`: `top-[calc(var(--chrome-top)+0.5rem)]`.

### Bước 4 — Sidebar (`components/workspace/Sidebar.tsx`)

1. Thêm prop `onToggleSidebar: () => void` (App truyền `toggleSidebar` đã có ~dòng 309, ổn định nhờ `useCallback`).
2. Hàng logo (~dòng 357–369): thêm nút cuối hàng
   `className="icon-button sidebar-collapse-toggle flex-none"`, icon `PanelLeftClose`, `aria-label` =
   `common.hideSidebar` ("Ẩn thanh bên"), `aria-pressed={!collapsed}`. Class `sidebar-collapse-toggle` đã được CSS ẩn
   dưới 768px.
3. `lib/sidebarCollapse.ts`: độ lệch FLIP (~dòng 86–94) đang dùng `sidebar.offsetWidth`; đổi thành
   `sidebar.offsetLeft + sidebar.offsetWidth` (tính cả lề 8px, không bị transform ảnh hưởng). Sửa comment đầu file
   ("chỉ Sidebar và Topbar theo dõi" → Sidebar và ShellChrome).

### Bước 5 — Header phòng chat

1. Xóa `components/workspace/TopbarSlot.tsx`.
2. `ConversationPanes.tsx` `RoomHeader` (~dòng 105–133): bỏ `TopbarPortal`, luôn render khối header trong khung chat
   (khối đang nằm ở `fallback`). Sửa doc comment cho đúng.
3. `ConversationView.test.tsx` (~dòng 941–952): test "nút bảng tiến độ … không lên thanh trên cùng" bỏ
   `TopbarSlotContext`, chỉ kiểm nút nằm trong khung chat và mở được bảng.

### Bước 6 — Cài đặt › Giao diện (`components/workspace/SettingsView.tsx`)

1. Thêm `LanguageSettings` ngay sau `ThemeSettings` trong `ChatAppearanceSettings` (~dòng 485), cùng kiểu radio card
   như `ThemeSettings` (~dòng 454): hai lựa chọn `vi` / `en`, giá trị hiện tại từ `i18n.language.startsWith('vi')`,
   đổi bằng `changeLanguage` từ `../../i18n`. Không toast (giống Chủ đề).
2. i18n (`i18n/locales/vi.ts`, `en.ts`):
   - `settings.nav.appearance`: "Giao diện" / "Appearance".
   - Thêm `settings.language`: `title` "Ngôn ngữ" / "Language"; `intro` "Áp dụng ngay, chỉ trên trình duyệt này." /
     "Applies immediately, on this browser only."; `options.vi.label` "Tiếng Việt", `options.en.label` "English"
     (tên ngôn ngữ viết bằng chính ngôn ngữ đó ở cả hai locale).
   - Xóa key không còn dùng: `topbar.titles` (vi ~dòng 312, en ~dòng 308), `common.switchToDark`,
     `common.switchToLight`, `common.switchLanguage`, `common.collapseInspector`, `common.expandInspector`.
     Trước khi xóa, `grep` lại để chắc không còn nơi dùng; nếu có test so khớp key hai locale thì xóa ở cả hai.
3. `SettingsView.test.tsx`: thêm test chọn "English" đổi ngôn ngữ (và trả về "Tiếng Việt" sau test để không ảnh hưởng
   test khác).

### Bước 7 — Mép cuộn mờ

1. Tạo `lib/scrollEdges.ts` với hook `useScrollEdges(scrollRef, topRef, bottomRef)`: nghe `scroll` (passive) trên
   vùng cuộn và `ResizeObserver` trên vùng cuộn + phần tử con đầu tiên (nội dung đổi cao, tin nhắn mới tới), gộp bằng
   `requestAnimationFrame`. Tính `top = scrollTop > 0`, `bottom = scrollTop + clientHeight < scrollHeight - 1`; đặt/bỏ
   attribute `data-on` trực tiếp lên hai dải (không `setState`, để cuộn không re-render cây React). Dọn listener khi
   unmount.
2. Tạo `components/common/ScrollEdges.tsx`: render hai `<div aria-hidden className="scroll-edge" data-edge=…>`, props
   `scrollRef`, `edges?: 'both' | 'top'` (mặc định `both`), `topHeight?`, `bottomHeight?` (đặt qua `--edge-h`). Cha của
   nó phải `position: relative` và không cuộn.
3. Gắn theo bảng "Vùng có mép cuộn" ở §3:
   - `App.tsx`: thêm ref cho `<main>`; trong `.main-column` render `<ScrollEdges scrollRef={mainRef}
     topHeight="var(--chrome-top)" bottomHeight="32px" />` (với trang `<main>` không cuộn — workspace, template,
     conversation — hook tự thấy không cuộn được nên không bật, không cần điều kiện riêng).
   - `ConversationView.tsx` (`scrollRef`, dòng ~1566) và `TaskPanel.tsx` (`.chat-stream`, dòng ~229): bọc vùng cuộn
     trong `<div className="relative flex min-h-0 flex-1 flex-col">`, giữ nguyên class/ref của vùng cuộn, thêm
     `<ScrollEdges />` 24px. Không đổi logic tự cuộn xuống cuối hiện có.
   - `WorkspaceView.tsx` (vùng cuộn dòng ~142): tương tự, `edges="top"`.
4. Test `lib/scrollEdges.test.ts` (Vitest, giả `scrollTop`/`clientHeight`/`scrollHeight`): ở đầu chỉ mép dưới bật;
   cuộn giữa cả hai bật; ở cuối chỉ mép trên bật; nội dung không đủ cuộn thì cả hai tắt.

### Bước 8 — Test và E2E

1. `App.test.tsx` (~dòng 188–203) "thu/hiện sidebar": nhãn "Ẩn thanh bên"/"Hiện thanh bên" giữ nguyên nên test phải
   còn chạy; sửa tên test ("nút ở thanh trên cùng" → "nút ở đầu sidebar") cho đúng.
2. E2E `tests/e2e/support/workspace.ts:63-66` tìm nút "Thông báo" theo role và tên — giữ nguyên nhãn thì không phải sửa;
   chỉ sửa comment "ở topbar".
3. `grep -rn "topbar\|Topbar" apps/web/src tests/e2e` phải chỉ còn class `tp-topbar` của trang Template (không liên
   quan, giữ nguyên).

---

## 5. Nghiệm thu

### Lệnh (chạy từ root, báo kết quả thật)

```bash
npm run build
```

```bash
npm test
```

```bash
npm run test:e2e
```

(E2E cần cổng 8000/5173 trống và trình duyệt; không chạy được thì ghi rõ lý do.)

### Kiểm bằng mắt (chạy `npm run dev:all`, vào bằng người mẫu ở màn đăng nhập)

Chụp màn ở 1440×900 và 390×844, cả sáng và tối, các trang: Trang chính, một hội thoại riêng, một phòng, Công việc,
Thành viên, Cài đặt › Giao diện. Đạt khi:

- [ ] Không còn thanh trên cùng, viền dưới hay tiêu đề trang ở mọi màn.
- [ ] Viên nang chuông ở góc trên phải, không đè nút của trang (Trang chính: "Sắp xếp gọn", "Thư viện widget"); cuộn
      trang thì nội dung trôi dưới viên nang và **nhìn thấy nhòe qua kính** (không bị che đặc).
- [ ] Mép cuộn mờ: ở đầu trang không có mép trên; cuộn xuống thì mép trên mờ dần hiện ra; chưa tới cuối thì mép dưới
      mờ; tới cuối thì mép dưới tắt. Kiểm ở Cài đặt/Thành viên (`<main>`), hội thoại riêng, phòng, Trang chính.
- [ ] Mép cuộn không chặn click/chọn chữ ở sát mép, không che thanh cuộn khi kéo, không làm giật khi cuộn nhanh
      (DevTools › Performance: không có long task khi cuộn; mascot ở Trang chính vẫn mượt).
- [ ] Mở Inspector (chọn một task): viên nang nằm bên trái Inspector, không đè nút ✕ của Inspector.
- [ ] Bấm chuông: popover kính, danh sách/đọc tất cả/xem tất cả/Escape/click ngoài/bẫy focus chạy như trước; số chưa
      đọc hiện đúng, "99+" khi quá 99.
- [ ] Desktop: nút thu ở đầu sidebar thu sidebar có trượt; viên nang trái hiện và mở lại được; trạng thái nhớ sau F5.
- [ ] Mobile: viên nang "Mở menu" mở drawer; backdrop đóng drawer; drawer kính lùi 8px.
- [ ] Cài đặt › Giao diện: đổi Sáng/Tối/Theo hệ thống và Tiếng Việt/English áp dụng ngay, giữ sau F5.
- [ ] Phòng chat: header `# tên phòng` + thành viên + "Việc đang chạy" hiện trong khung chat.
- [ ] Toast hiện dưới viên nang, không chồng lên nó.
- [ ] Tab bằng bàn phím thấy focus ở viên nang, nút thu sidebar, radio Cài đặt.
- [ ] Bật "Giảm độ trong suốt" của hệ điều hành (hoặc giả lập `prefers-reduced-transparency`): kính thành nền đặc.

### Báo cáo cuối

Ngắn gọn, tiếng Việt: file đã đổi, check đã chạy và kết quả (dán phần fail nếu có), ảnh chụp, hạn chế còn lại.

---

## Phụ lục — bối cảnh đã có trong repo

- `apps/web/PRODUCT.md`: sự thật sản phẩm và cam kết thương hiệu (người xem ưu tiên: lãnh đạo xem demo; giữ mascot,
  logo, font hệ thống; hướng chuẩn ngành với thước đo Apple macOS 26 / Linear / Slack / Claude).
- `apps/web/.impeccable/surfaces/src-app-tsx.md`: hợp đồng hướng thiết kế của khung app (cùng nội dung §3).
- Topbar hiện tại (`components/workspace/Topbar.tsx`) gồm: nút menu mobile, nút thu sidebar, tiêu đề trang, chỗ cắm
  thanh phòng (`TopbarSlot`), chuông + popover, nút sáng/tối, nút VI/EN, nút đóng/mở Inspector. Plan này giữ lại
  chuông và hai nút sidebar (đổi chỗ), bỏ phần còn lại.
