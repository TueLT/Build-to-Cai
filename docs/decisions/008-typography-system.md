# ADR 008 — Hệ thống typography cho frontend

- Trạng thái: Proposed — chờ duyệt
- Ngày soạn: 21/09/2026
- Decision owner: FE (chưa có Project Lead xác nhận)
- Người/ngày phê duyệt: chưa có
- Spec liên quan: [ADR 006 — UI stack frontend](006-frontend-ui-stack.md)

## Bối cảnh

Yêu cầu: thiết kế hệ thống typography cho `apps/web` theo hướng enterprise, tối đa 2 font (1 sans-serif
cho toàn bộ UI, 1 monospace cho code/log/technical metadata), đọc tốt trên cả light/dark theme, hiển
thị nhất quán trên Windows và macOS.

Trạng thái trước ADR này: `styles.css` khai `--font-sans` bắt đầu bằng `-apple-system`/`"SF Pro"` (font
hệ thống của Apple, không tồn tại trên Windows) và `--font-mono` bắt đầu bằng `"SF Mono"` (cũng chỉ có
trên macOS) — trên Windows cả hai đều rơi về font dự phòng cuối chuỗi (Helvetica/Arial, Consolas), khác
hẳn giao diện trên macOS. `tailwind.config.ts` lại khai `fontFamily.mono` bắt đầu bằng `'JetBrains Mono'`
nhưng không có file font nào được nạp trong dự án (không `@font-face`, không link Google Fonts) nên tên
đó chưa từng thực sự hiển thị — hai nơi khai font-family không khớp nhau. Ngoài ra class `.mono` được
dùng ở 12 component (task id, correlation id, version, timestamp…) chưa từng có rule CSS định nghĩa,
nên các chỗ đó thực chất đang hiển thị bằng font UI thường, không phải monospace.

## Phương án

Không có benchmark hay khảo sát người dùng nào được thực hiện cho lựa chọn này; đây là phân tích kỹ
thuật của người viết ADR để review, không phải kết luận đã được đo đạc hay do Project Lead xác nhận.

Hai lựa chọn kỹ thuật cần quyết định:

1. **Chọn font nào**: giữ system-font stack (không tải file font, chỉ liệt kê tên font hệ điều hành) so
   với self-host một font thật. System-font stack có ưu điểm không tốn băng thông và không cần thêm
   dependency, nhưng chính là nguyên nhân gây lệch giao diện Windows/macOS đang tồn tại — vi phạm trực
   tiếp yêu cầu "compatibility across Windows and macOS" của người dùng (font hệ thống hai OS khác nhau
   thật sự khác nhau: Segoe UI vs SF Pro). Vì vậy chọn self-host một font cụ thể để cả hai OS tải và
   hiển thị đúng cùng một file.
2. **Font cụ thể**: ưu tiên font có giấy phép mở (SIL OFL, nhúng web tự do), phủ tiếng Việt đầy đủ (dự
   án hiển thị rất nhiều tiếng Việt có dấu), và có sẵn dạng variable font (một file bao toàn dải weight
   thay vì tải nhiều file tĩnh). `Inter` (sans) và `JetBrains Mono` (mono) đáp ứng cả ba tiêu chí, đều
   phân phối qua gói `@fontsource-variable/*` (self-host qua npm, pin version đúng quy ước ADR 006,
   không phụ thuộc CDN ngoài — quan trọng cho môi trường enterprise/offline). Đã kiểm tra trực tiếp
   file CSS của cả hai gói: cả hai đều có `@font-face` riêng cho subset `vietnamese`
   (`unicode-range: U+1EA0-1EF9,...` — đúng dải dấu thanh tiếng Việt), trình duyệt chỉ tải subset này
   khi trang thực sự có ký tự đó nên không phát sinh tải thừa cho phần nội dung tiếng Anh.
   `JetBrains Mono` cũng trùng với tên đã khai sẵn (nhưng chưa từng nạp thật) trong
   `tailwind.config.ts`, nên đây là hoàn thiện một ý định đã có sẵn trong repo, không phải đổi hướng mới.

Các font khác đã cân nhắc nhưng không chọn: `SF Pro`/`SF Mono` (không có giấy phép nhúng web ngoài thiết
bị Apple), `Segoe UI` (không có giấy phép nhúng web tự do của Microsoft).

## Quyết định

- **Font UI (sans)**: `Inter Variable` (gói `@fontsource-variable/inter`, pin `5.3.0`), fallback
  `"Inter", -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif`.
- **Font monospace**: `JetBrains Mono Variable` (gói `@fontsource-variable/jetbrains-mono`, pin
  `5.3.0`), fallback `"JetBrains Mono", ui-monospace, SFMono-Regular, "Cascadia Code", Consolas,
  "Liberation Mono", monospace`.
- Nạp font bằng `import '@fontsource-variable/inter'` và `import '@fontsource-variable/jetbrains-mono'`
  trong `src/main.tsx` (self-host qua bundle Vite, không gọi CDN ngoài).
- `--font-sans` / `--font-mono` trong `src/styles.css` và `fontFamily.sans` / `fontFamily.mono` trong
  `tailwind.config.ts` dùng chung một danh sách font, tránh lệch giữa hai nơi khai như trước.
- Thêm token `--font-weight-regular` (400) / `--font-weight-medium` (500) / `--font-weight-semibold`
  (600) / `--font-weight-bold` (700) trong `:root` để component mới tham chiếu thay vì hardcode số.
  **Không** retrofit các `font-weight` hardcode đang có trong `styles.css` (button, nav item, badge…) —
  đó là giá trị đã ổn định, đổi sang token không tạo khác biệt hiển thị nên không đáng rủi ro sửa diện
  rộng trong ADR này.
- Sửa `.mono` (đang thiếu rule, không hoạt động) thành `font-family: var(--font-mono)` và tắt ligature
  (`font-variant-ligatures: none; font-feature-settings: "calt" 0, "liga" 0;`) vì các chỗ dùng `.mono`
  đều là task id/correlation id/timestamp — không phải code — nên ưu tiên mỗi ký tự hiển thị rõ ràng
  1-1 hơn là ligature lập trình (`=>`, `!=`…). Áp dụng cùng rule cho tiện ích `.font-mono` của Tailwind
  (đang dùng trực tiếp ở `TasksView`, `ToolsView`, `SettingsView`) để hai cách gọi mono nhất quán.
- Không đổi thang kích thước chữ hiện có (`--text-xs` → `--text-title`) — thang đó đã dùng nhất quán
  trong toàn bộ UI hiện tại, không nằm trong phạm vi "chọn font" mà người dùng yêu cầu.
- Không thêm font thứ ba (icon font, display font riêng cho heading…) — đúng giới hạn "tối đa 2 font".

## Lý do và hệ quả

- Yêu cầu người dùng xác nhận trực tiếp: tối đa 2 font, 1 sans + 1 mono, phong cách enterprise, đọc tốt
  hai theme, tương thích Windows/macOS. Các mục trên do người dùng nêu, không phải suy diễn thêm.
- Phân tích lựa chọn Inter/JetBrains Mono, quyết định self-host thay vì system-font stack, và việc tắt
  ligature cho `.mono` là lập luận kỹ thuật của người viết ADR — cần Project Lead/FE review trước khi
  coi là quyết định cuối.
- Rủi ro: self-host tăng dung lượng bundle ban đầu so với system-font stack (mỗi subset font tải riêng
  theo `unicode-range`, chỉ tải khi trang có ký tự thuộc subset đó — subset `vietnamese`/`latin` là hai
  subset sẽ tải gần như chắc chắn với nội dung hiện tại). Chưa đo kích thước thực tế trong bundle build;
  cần kiểm tra khi review.
- Ảnh hưởng hiển thị: toàn bộ UI đổi từ font hệ thống (Apple-first) sang Inter; cần xem lại bằng mắt ở
  cả hai theme trước khi merge, đặc biệt các badge/label chữ hoa dùng `tracking-wide` vì đổi font có thể
  đổi độ rộng chữ.
- Không ảnh hưởng contract/API; chỉ là thay đổi trong `apps/web` (`package.json`, `main.tsx`,
  `styles.css`, `tailwind.config.ts`).
- Kiểm chứng: `npm run typecheck` và `npm test` đã chạy lại sau khi đổi, đều pass (20/20 test, không
  test nào assert font-family nên không phát hiện regression hiển thị — cần xem trực tiếp trên trình
  duyệt).

## Quan hệ với quyết định khác

Bổ sung phần "Styling" của [ADR 006](006-frontend-ui-stack.md) (font-family chưa được ADR 006 nhắc tới).
Không thay thế hay mâu thuẫn với quyết định nào khác đã Accepted.
