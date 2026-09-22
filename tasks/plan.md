# Plan: Sửa avatar mascot lệch tâm + thêm giải thích tag Role/Skill/Tool

## Context

Vòng cải tiến UI/UX trước (`AgentsView.tsx`) đã xong. Bạn tiếp tục phát hiện thêm 2 vấn đề khi
dùng thử:

1. **Avatar mascot bị lệch tâm** trong khung avatar — không đứng giữa. Xảy ra ở cả 2 nơi dùng
   `PixelMascotAvatar` (`apps/web/src/components/workspace/PixelMascotSvgNode.tsx`):
   `AgentsView.tsx` (size 36) và `Inspector.tsx` (size 44, panel "Xem chi tiết").
2. **Tag Skill/Tool khó hiểu** — badge Skills chỉ hiển thị chữ thuần không giải thích (vd
   "Task Decomposition", "Conflict Resolution"...), thấy rõ nhất ở `Inspector.tsx` (dòng 216-232,
   phần "Hồ sơ" khi bấm "Xem chi tiết" một agent). Bạn đã chọn cách xử lý: **kết hợp tooltip
   hover/tap trên từng badge + 1 nút (?) giải thích khái niệm chung Role/Skill/Tool khác nhau
   thế nào**.

Hai câu hỏi mở khác (đề xuất layout "farm/tàu vũ trụ/văn phòng" thú vị hơn, và từ khoá tham khảo)
là quyết định định hướng lớn hơn phạm vi 1 file — mình trả lời trực tiếp trong chat, không đưa
vào code plan này (đúng nguyên tắc AGENTS.md: không tự mở rộng phạm vi/feature khi chưa có quyết
định rõ).

**Phạm vi sửa code:** 5 file, không đổi API/contract/data model:
- `apps/web/src/lib/mascotSprites.ts` — thêm 1 hàm tiện ích (bổ sung thuần, không đổi export cũ)
- `apps/web/src/components/workspace/PixelMascotSvgNode.tsx` — sửa **chỉ** `PixelMascotAvatar`
  (không đụng `PixelMascotSvgNode`/`PixelMascotAvatar` core dùng trong `MultiAgentArchitectureDiagram.tsx`
  để tránh vỡ layout sơ đồ kiến trúc lớn đang dùng cx/topY cố định)
- `apps/web/src/data/tagGlossary.ts` — file mới, định nghĩa ngắn cho từng skill/tool tag
- `apps/web/src/components/workspace/AgentsView.tsx` — thêm tooltip cho badge Tools
- `apps/web/src/components/workspace/Inspector.tsx` — thêm tooltip cho badge Skills/Tools + nút (?)

---

## Task 1 — Sửa avatar mascot lệch tâm

**Root cause:** `PixelMascotAvatar` luôn canh giữa theo khung lưới pixel cố định 26×24
(`GRID.w`/`GRID.h` trong `mascotSprites.ts`), nhưng dữ liệu pixel-art thật của từng `frame`
(idle/laptop/mailA...) không lấp đầy khung đó và có độ rộng khác nhau (vd body `idle` dài 16 cột,
`laptop` dài tới 22 cột) — nên phần "mực" (ink) không nằm giữa khung 26×24 danh nghĩa, mascot nhìn
lệch trái/dưới, mức độ lệch khác nhau tuỳ agent đang ở frame nào.

**Cách sửa:**
1. Trong `mascotSprites.ts`, thêm hàm `getFrameBBox(name: string)` — dùng lại `frameRows()` có
   sẵn, quét toàn bộ ký tự khác `.` để tính `{minCol, maxCol, minRow, maxRow}` (bounding box thật
   của phần có vẽ).
2. Trong `PixelMascotAvatar` (không đụng `PixelMascotSvgNode`), dùng bbox này để tính lại `cx`
   và `topY` truyền xuống `PixelMascotSvgNode` — dịch chuyển sao cho điểm giữa bbox thật trùng với
   điểm giữa khung avatar hình vuông `size×size`, thay vì luôn giả định nội dung phủ đủ 26×24.
3. `PixelMascotSvgNode` (component gốc, dùng trong `MultiAgentArchitectureDiagram.tsx`) **giữ
   nguyên không đổi** — diagram lớn tự truyền `cx`/`topY` cố định theo toạ độ riêng của nó, không
   phụ thuộc `PixelMascotAvatar`.

**Acceptance:** mascot trong card `AgentsView` và panel `Inspector` nhìn cân giữa khung avatar
(không lệch trái/phải/trên/dưới rõ rệt) với mọi `frame` đang có trong mock data (idle, laptop,
mailA). `MultiAgentArchitectureDiagram.tsx` không đổi vị trí/hành vi.

**Verify:** `npm run dev`, mở cả màn Agents & templates và bấm "Xem chi tiết" 1 agent để xem
Inspector — so sánh trực quan trước/sau với vài agent có `frame` khác nhau (vd Nova=idle,
Sage=laptop, Quill=mailA). Mở thêm màn có `MultiAgentArchitectureDiagram` để xác nhận không đổi.

---

## Task 2 — Glossary + tooltip cho tag Skill/Tool

**Dữ liệu:** tạo `apps/web/src/data/tagGlossary.ts` export `TAG_GLOSSARY: Record<string, string>`
— định nghĩa ngắn 1 dòng tiếng Việt cho từng tag skill/tool đang xuất hiện trong
`caiWorkspaceData.ts` (33 skill + 30 tool, tổng 63 tag), kèm hàm `getTagDefinition(tag: string)`
trả về định nghĩa hoặc fallback ("Chưa có mô tả chi tiết cho mục này.") nếu tag lạ. Đây là nội
dung mock/minh hoạ (giống các phần khác của `caiWorkspaceData.ts`), không phải nội dung sản phẩm
chính thức.

**Tooltip trên badge (áp dụng thuộc tính `title`, tái dùng đúng pattern đang có ở
`MockDataBadge.tsx`):**
- `AgentsView.tsx`: badge Tools (dòng ~81-86) → thêm `title={getTagDefinition(tl)}`.
- `Inspector.tsx`: badge Skills (dòng 216-223) và Tools (225-232) → thêm `title={getTagDefinition(...)}`
  tương tự.

**Nút (?) giải thích khái niệm chung (chỉ ở `Inspector.tsx`, nơi cả 3 khái niệm Role/Skill/Tool
cùng hiển thị):**
- Thêm 1 icon button nhỏ cạnh tiêu đề panel hồ sơ (khu vực `dl.property-list`), dùng
  `useState<boolean>` cục bộ (theo đúng pattern `activeTab` đã có trong file) để toggle 1 khối
  chú thích ngắn hiển thị 3 dòng: **Role** = vai trò/trách nhiệm chính của agent trong hệ thống;
  **Skill** = năng lực nghiệp vụ agent có thể thực hiện; **Tool** = công cụ/hệ thống cụ thể agent
  dùng để thực hiện skill đó. Đóng bằng click lại nút hoặc click ra ngoài.
- Không cần thêm component dùng chung mới (`Dropdown.tsx` hiện tại là combobox chọn giá trị, không
  hợp để tái dùng cho khối chú thích tĩnh) — tự viết 1 khối `div` tuyệt đối định vị đơn giản, theo
  style badge/border đã có (`.badge`, `border-[var(--border)]`, `bg-[var(--card)]`) để nhất quán.

**Acceptance:** hover/tap (giữ) vào badge Skill hoặc Tool hiện chú thích ngắn đúng nghĩa; bấm nút
(?) trong Inspector hiện được khối giải thích Role/Skill/Tool khác nhau thế nào, bấm lại/click ra
ngoài để đóng; không có tag nào trong mock data hiện bị thiếu định nghĩa (không rơi vào fallback)
trừ khi cố tình thêm agent mới sau này.

**Verify:** `npm run dev`, hover từng badge Skill/Tool trong Inspector và Tools trong AgentsView để
xác nhận tooltip đúng nội dung; bấm nút (?) kiểm tra mở/đóng hoạt động; `npm run typecheck` không
lỗi.

---

## Thứ tự thực hiện
1. Task 1 (avatar) — độc lập, rủi ro thấp, không đụng file khác ngoài `mascotSprites.ts` +
   `PixelMascotSvgNode.tsx`.
2. Task 2 (glossary + tooltip + nút ?) — độc lập với Task 1, chạm `AgentsView.tsx`/`Inspector.tsx`.

## Verification tổng
- `npm run typecheck` (root) — không lỗi TypeScript.
- `npm run dev` — kiểm tra trực quan cả 2 task trên trình duyệt như mô tả ở từng task.
- Diff giới hạn đúng 5 file liệt kê ở đầu plan; không đổi `MultiAgentArchitectureDiagram.tsx`,
  không đổi API/contract/mock data gốc trong `caiWorkspaceData.ts`.

---

## Ngoài phạm vi plan này (trả lời trực tiếp trong chat, không code)
- Đề xuất layout "thú vị hơn" (farm/tàu vũ trụ/văn phòng ảo) cho màn Agents: đây là thay đổi định
  hướng lớn, cần quyết định/duyệt riêng trước khi lên plan chi tiết — sẽ đưa nhận xét + đề xuất
  ngắn gọn trong chat, không tự triển khai.
- Từ khoá tham khảo thiết kế cho màn hình này: đưa trực tiếp trong chat.
