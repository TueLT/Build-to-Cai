# Test case — Workspace Intelligent UI (widget, artifact, lưu ở server)

Phạm vi: màn Trang chính dạng Intelligent UI. Gồm widget platform, artifact (thẻ HTML) do agent dựng, artifact của tổ chức trong Template,
và phần lưu bố cục/trạng thái ở server theo [Spec 068](../specs/068-workspace-widgets-persistence.md) giai đoạn 1–2 (tên theo [Spec 084](../specs/084-artifact-naming.md)); mặt thẻ gọn,
component và dashboard thẻ ở mục N (giai đoạn 5, §8).

Đây là danh sách kiểm tay (demo/QA). Test tự động chỉ ghi chú ở cột cuối, không thay được các bước kiểm tay.

Danh sách viết trên Template GSM (thẻ "Việc cần làm trước giao ca", "Nghẽn tại ST03", "Sẵn sàng đội xe ca chiều", "Dashboard
đội xe"). Template đó đã xóa ([Spec 178](../specs/178-delete-gsm-template.md)): kiểm bằng một Template có thẻ tổ chức trong
`artifacts/`, đổi tên thẻ, người và role trong các bước theo Template đó.

## Chuẩn bị

- Code: nhánh có Spec 068 (commit `82830c68` trở về sau).
- Lệnh, chạy trong `vsf-cAI-prj`:
  - `npm run db:migrate`: DB dev phải ở migration `0065`.
  - Seed một Template có thẻ tổ chức trong `artifacts/` (`npm run template:seed -- <dir> --org <org>`).
- Người mẫu (màn đăng nhập → "Chọn người dùng mẫu"):

| Người | Role | Thấy thẻ tổ chức |
|---|---|---|
| Quản lý phụ trách đội xe | `quan-ly-doi-xe` | Cả 3 thẻ |
| Tổng giám đốc vận hành | `giam-doc-van-hanh` | "Việc cần làm trước giao ca", "Nghẽn tại ST03" |
| Trưởng xưởng kỹ thuật | `truong-xuong` | "Sẵn sàng đội xe ca chiều", "Nghẽn tại ST03" |

  "Nghẽn tại ST03" không khai `roles` nên mọi member đều thấy.
- Kiểm trên hai trình duyệt khác nhau (ví dụ Chrome và Safari) cho các case lưu trữ và đồng thời.

Ký hiệu cột "Tự động": **U** = unit backend, **I** = integration (`backend/tests/integration/test_artifacts.py`),
**W** = test web (Vitest), **—** = chỉ kiểm tay.

## A. Tải workspace và bố cục mặc định

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| A1 | Người chưa từng mở workspace (hoặc DB vừa migrate) đăng nhập, vào Trang chính | Thấy "Đang tải workspace…" rồi bố cục mặc định gồm "Cần bạn xử lý", "Tổng quan công việc", "Sơ đồ agent" (cỡ lớn). Không còn đọc `localStorage` cũ. | W |
| A2 | Tắt API (dừng `dev:all`), tải lại trang | Hiện "Chưa tải được workspace.", không trắng trang | — |
| A3 | Sắp xếp lại vài widget, bấm "Bố cục mặc định" | Về đúng bố cục mặc định, có animation dồn chỗ. Tải lại trang vẫn là bố cục mặc định (đã lưu server). | — |

## B. Widget platform (dữ liệu sống)

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| B1 | Nhìn tiêu đề 4 widget platform | Chip "Platform" có chấm xanh nhấp nháy. Rê chuột: "Tự cập nhật khi dữ liệu trên platform thay đổi". | — |
| B2 | Mở tab thứ hai, giao một việc cho A01 bằng ô "Giao cho" ở cuối trang. Quay lại tab đầu, không tải lại | "Tổng quan công việc" và "Sơ đồ agent" tự đổi số/trạng thái trong vài giây (SSE) | — |
| B3 | Agent xin duyệt (approval) | "Cần bạn xử lý" tự thêm dòng "Cần duyệt: …". Bấm "Mở" thì đi tới đúng việc. | — |
| B4 | Đổi cỡ "Sơ đồ agent" S / M / L | S và M hiện dạng rút gọn, L hiện sơ đồ đầy đủ. Kéo agent bên trong sơ đồ không kéo cả widget. | — |

## C. Thư viện, kéo thả, cỡ, ẩn

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| C1 | Bấm "Thư viện widget" | Panel phải trượt ra, có 4 mục: Tạo artifact bằng prompt, Bạn tạo, Artifact của tổ chức, Platform làm sẵn. Bấm lại thì panel thu vào, có animation. | — |
| C2 | Kéo một widget từ thư viện thả vào giữa hai widget trong pool | Chèn đúng vị trí (nửa trái = trước, nửa phải = sau), widget mới phóng ra. Mục trong thư viện đổi thành "Đang hiện". | — |
| C3 | Kéo widget bằng tay nắm ⋮⋮ để đổi chỗ, kéo gần mép dưới màn | Vùng cuộn tự cuộn. Thả xong các widget trượt mượt (FLIP). | — |
| C4 | Đổi cỡ ở menu ⋯ của thẻ (Cỡ Nhỏ / Vừa / Lớn) | Widget thu/phóng có animation, các widget khác dồn chỗ | W |
| C5 | Menu ⋯ → "Ẩn khỏi workspace", hoặc kéo widget thả vào thư viện | Widget thu nhỏ, mờ dần rồi biến mất. Trong thư viện quay lại nút "Thêm". | W |
| C6 | Sau C2–C5, tải lại trang | Thứ tự và cỡ giữ nguyên như trước khi tải lại | I, W |

## D. Thẻ của tổ chức (Template)

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| D1 | Đăng nhập lần lượt 3 người mẫu, mở thư viện → "Thẻ của tổ chức" | Mỗi người chỉ thấy đúng các thẻ trong bảng Chuẩn bị | I |
| D2 | Thêm "Việc cần làm trước giao ca" vào workspace | Thẻ có chip "Tổ chức", dạng gọn (tiến độ + lọc một hàng, danh sách cuộn bên trong); menu ⋯ chỉ có cỡ, Ẩn và chú thích "Thẻ của tổ chức, khai trong Template" (không có Dựng lại) | W |
| D3 | Tick 2 việc, thêm việc "Gọi bảo hiểm cho xe VF-12", chọn "Chưa xong" | Tiến độ đổi (3/8 xong), việc đã tick bị gạch và ẩn khi lọc "Chưa xong" | — |
| D4 | Tải lại trang | Đúng trạng thái của D3: việc đã tick, việc thêm, bộ lọc | I, W |
| D5 | Bấm "Giao" ở một việc | Câu giao việc được gửi cho agent như gõ ở ô soạn (hiện ở "Tổng quan"/hội thoại). Khi đang gửi thì nút không có tác dụng. | — |
| D6 | Sửa HTML một thẻ trong `artifacts/` của Template cho có `fetch(`, chạy `npm run template:seed` | Seed bị từ chối, lỗi chỉ đúng file thẻ | U |

## E. Tạo artifact bằng prompt

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| E1 | Người "Quản lý phụ trách đội xe" gõ prompt **chứa trọn tên thẻ**, ví dụ "Cho tôi thẻ việc cần làm trước giao ca", bấm Tạo | **Không** gọi agent. Thêm thẻ tổ chức đó vào đầu workspace, báo "Đã thêm thẻ của tổ chức … vào workspace." kèm lựa chọn "Vẫn nhờ agent dựng thẻ mới". | W |
| E2 | Bấm gợi ý "Danh sách việc cần làm hôm nay của tôi" | Gợi ý này **không** chứa trọn tên thẻ tổ chức nên **gọi agent thật**: "Đang mở hội thoại…" → "Agent đang lấy dữ liệu…" → "Đang lưu thẻ…" → thẻ hiện ra. Cần mạng tới OpenAI và worker đang chạy. | W (giả lập agent) |
| E3 | Trong lúc E2 đang chạy, bấm "Xem tiến độ" | Mở hội thoại riêng của widget, thấy agent đang chạy tool | — |
| E4 | Prompt khiến agent hỏi lại hoặc xin duyệt | Widget hiện "Đang chờ bạn". Bấm "Mở hội thoại", trả lời/duyệt xong thì widget chạy tiếp. | — |
| E5 | Agent trả lời nhưng không gọi `artifact_render` (ví dụ prompt rất chung chung) | "Agent đã trả lời nhưng chưa dựng artifact…", có nút "Mở hội thoại" và "Thử lại". **Không** gọi model lần hai. | — |
| E6 | Rời trang khi widget đang chạy, quay lại sau khi agent xong | Widget tiếp tục theo dõi và hiện thẻ, không kẹt ở trạng thái chờ | — |
| E7 | Chọn "Agent dựng" khác (ví dụ A02), tạo artifact | Artifact dựng xong; menu ⋯ → chú thích "Version 1 · <agent>" ghi đúng agent đã chọn, "Mở hội thoại nguồn" mở đúng hội thoại | — |

## F. Thẻ HTML: hiển thị và cô lập

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| F1 | Đổi theme sáng/tối khi đang có thẻ | Thẻ đổi màu theo theme, **giữ** trạng thái (việc đã tick) | — |
| F2 | Đổi cỡ thẻ từ L về M | Khung thẻ co lại theo nội dung, không để khoảng trắng thừa | — |
| F3 | DevTools: chọn iframe của thẻ, chạy `parent.document`, `fetch('/api/v1/tasks')`, `localStorage` | Lần lượt: lỗi cross-origin; bị CSP chặn; lỗi SecurityError. Thẻ không đọc được trang cha và không gọi được API. | W (thuộc tính sandbox/CSP) |
| F4 | Mở thẳng URL `/api/v1/me/artifacts/<ref>/content` trong trình duyệt | Header `Content-Security-Policy: default-src 'none'; sandbox`, `X-Content-Type-Options: nosniff`; script không chạy | I |

## G. Ghim thẻ từ hội thoại

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| G1 | Trong hội thoại với A01, xin "tóm tắt bằng widget …"; agent gọi `artifact_render` | Dưới câu trả lời có khung thẻ và nút "Ghim vào workspace" | — |
| G2 | Bấm Ghim | "Đang ghim…" → "Đã ghim". Về Trang chính thấy thẻ ở đầu workspace, chip "Bạn tạo"; menu ⋯ ghi "Version 1 · <agent>". | I, W |
| G3 | Bấm Ghim lần nữa (hoặc tải lại hội thoại) | Không tạo artifact trùng | — |

## H. Dựng lại và version

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| H1 | Thẻ cá nhân đã có trạng thái (đã tick…), menu ⋯ → "Dựng lại" | Agent chạy lại trong hội thoại cũ (câu gửi kèm file_id thẻ cũ, dặn giữ bố cục), thẻ lên "Version 2" cùng bố cục, báo "Thẻ đã được dựng lại; trạng thái của thẻ bắt đầu lại từ đầu." | I, W |
| H2 | Xoá hội thoại nguồn của thẻ, bấm "Dựng lại" | Báo "Thẻ không còn hội thoại nguồn để dựng lại." | — |
| H3 | Xoá artifact cá nhân trong thư viện ("Xóa artifact") | Thẻ rời workspace và thư viện (lưu trữ, không xoá cứng version) | I |

## I. Lưu ở server (mục tiêu chính của Spec 068)

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| I1 | Làm C6 + D4 ở Chrome, mở Safari đăng nhập **cùng người** | Bố cục, cỡ, thẻ và trạng thái thẻ giống hệt | I |
| I2 | Mở bằng `localhost:5173` thay vì `127.0.0.1:5173` | Vẫn như I1 (trước Spec 068 thì mất) | — |
| I3 | Dừng rồi chạy lại `npm run dev:all` | Mọi thứ còn nguyên | — |
| I4 | `npm run dev:clear-chats -- --org <org> --yes`, rồi `dev:all` | Thẻ cá nhân (kể cả thẻ ghim từ hội thoại vừa bị xoá) vẫn hiện đủ HTML. Chỉ "Dựng lại" là không còn (xem H2). | I |
| I5 | Đăng nhập người khác | Không thấy bố cục hay thẻ cá nhân của người trước | I |

## J. Hai tab cùng lúc

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| J1 | Tab A và tab B cùng người. Tab A thêm widget X, tab B (chưa tải lại) đổi cỡ widget Y | Cả hai thay đổi đều được giữ (tab B nhận 409, tự gộp rồi lưu lại). Tải lại cả hai tab: có X và Y đúng cỡ mới. | I, W |
| J2 | Tab A tick việc trong thẻ todo, tab B (chưa tải lại) tick việc khác | Tab B báo "Trạng thái của một thẻ vừa được lưu ở tab hoặc máy khác; đã tải bản mới nhất." và hiện bản server | W |

## K. Quyền và bảo mật (gọi API trực tiếp)

API local: `http://127.0.0.1:8000/api/v1`, danh tính qua header `X-Dev-User: <principal_id>` (chỉ `local`/`test`).

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| K1 | Người B gọi `GET /me/artifacts/user:<widget của người A>/content` (tương tự với `PATCH`, `POST …/versions`, `PUT /me/artifacts/…/state`) | 404 (che sự tồn tại) | I |
| K2 | `POST /me/artifacts` với `file_id` thuộc hội thoại người gọi không đọc được | 404 | I |
| K3 | `POST /me/artifacts` kèm trường `html` trong body | 422 (`extra=forbid`): server không nhận HTML từ client | U |
| K4 | `POST /me/artifacts` với file thường (không phải `.artifact.html` của agent) | 422 `not_an_artifact_file` | I |
| K5 | `PUT /me/workspace/states/<ref>` với state > 20 000 ký tự | 413 `state_too_large` | U |
| K6 | Người không có role của thẻ gọi content của `template:viec-can-lam-truoc-giao-ca` (role không có trong `roles`) | 404 | I (danh sách theo role; route content chưa có test riêng) |

## L. Giới hạn và lỗi hiển thị

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| L1 | Đưa 50 widget vào bố cục rồi thêm nữa | "Workspace đã có 50 widget; ẩn bớt rồi thử lại." | — |
| L2 | Dựng lại một thẻ quá 50 lần | "Widget đã dựng lại tối đa 50 lần." | I |
| L3 | Tắt mạng giữa lúc kéo thả/đổi cỡ | Bố cục quay về bản trước và có thông báo lỗi (lưu lạc quan + quay lại) | W |

## M. Ngôn ngữ, giao diện, trợ năng

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| M1 | Đổi ngôn ngữ sang English | Mọi chữ của workspace, thư viện, thông báo lỗi đều có bản tiếng Anh. Nội dung **bên trong thẻ** giữ nguyên (dữ liệu của Template). | — |
| M2 | Bật "Reduce motion" của hệ điều hành | Không còn animation thu/phóng/trượt, chấm "Trực tiếp" không nhấp nháy | — |
| M3 | Thu cửa sổ còn khoảng 800 px, mở thư viện | Widget xếp một cột, chữ trên tiêu đề không bị cắt mất chip. Thẻ HTML cao theo nội dung. | — |
| M4 | Chỉ dùng bàn phím: Tab tới nút Làm mới, nút ⋯ (mở menu, Esc đóng), nút trong thẻ | Thao tác được bằng Enter/Space | — |

## Kịch bản demo ngắn (khoảng 3 phút)

1. Đăng nhập "Quản lý phụ trách đội xe" → Trang chính (A1, B1).
2. Mở thư viện, gõ "thẻ việc cần làm trước giao ca" → thẻ tổ chức hiện ngay (E1).
3. Tick 2 việc, thêm 1 việc (D3) → tải lại trang, trạng thái còn (D4).
4. Mở trình duyệt khác cùng người → giống hệt (I1).
5. Bấm "Giao" trên một việc → "Tổng quan công việc" tự cập nhật (D5, B2).
6. Thêm thẻ "Dashboard đội xe" (thẻ tổ chức) hoặc hỏi A01 "dashboard đội xe" → thẻ hiện số thật, bấm ↻ để làm mới (mục N).

## N. Mặt thẻ gọn, component, dashboard đội xe (Spec 068 §8)

Cần dữ liệu fleet thật (đồng hồ dữ liệu chạy) và worker; đăng nhập "Quản lý phụ trách đội xe" hoặc "Tổng giám đốc vận hành".

| ID | Bước | Kỳ vọng | Tự động |
|---|---|---|---|
| N1 | Nhìn một thẻ cá nhân và một thẻ tổ chức trên workspace | Mặt thẻ chỉ có tiêu đề, chip nguồn và nội dung: không dòng "prompt · agent", không chân thẻ ("Số liệu chụp lúc…", "Bản n", "sắp có", "Nguồn"). Thư viện không còn ô "Dữ liệu sống – Sắp có". | W |
| N2 | Thẻ có nguồn số liệu (Dashboard đội xe, Sẵn sàng đội xe ca chiều) | Góc phải header có mốc ngắn "HH:MM DD/MM", nút ↻ và menu ⋯; bấm ↻ thì icon quay, mốc đổi, thẻ không dựng lại (tab/việc đang tick còn). Nguồn lỗi: dấu cảnh báo, rê chuột thấy lý do. | W |
| N3 | Menu ⋯ của thẻ cá nhân | Dựng lại (giữ bố cục), Mở hội thoại nguồn, Cỡ Nhỏ/Vừa/Lớn, Ẩn khỏi workspace, chú thích "Version n · agent". Menu không bị khung thẻ cắt hay thẻ bên dưới che; Esc và bấm ra ngoài đóng menu. | W |
| N4 | Hỏi A01 "dashboard đội xe" | `fleet_get_dashboard` một lần (kết quả JSON, không phải file) → `artifact_render` với `artifact_key: dashboard-doi-xe` → thẻ trong hội thoại đúng bố cục thẻ tổ chức: 4 ô chỉ số, xu hướng 7 ngày cao 300px, "Theo lý do" và "Theo khu vực". Không `sandbox_run`, không file `.html`, câu trả lời 3–5 dòng. | — |
| N5 | Ghim thẻ N4 rồi bấm ↻ (dùng đồng hồ dữ liệu `accelerated` để thấy số đổi) | Bố cục không đổi, số và mốc đổi theo dữ liệu | I (số giả) |
| N6 | Thẻ dưới câu trả lời và thẻ đã ghim | Cùng khung (tiêu đề, mốc, Ghim/⋯), cùng nội dung và tương tác; thẻ trong hội thoại rộng bằng cột câu trả lời | W |
| N7 | Menu ⋯ → Dựng lại một thẻ cá nhân (số liệu, ví dụ "Sẵn sàng đội xe") | Thẻ mới giữ đúng bố cục và các phần của thẻ cũ, chỉ đổi số | — |
| N8 | Đổi theme sáng/tối và thu cửa sổ còn ~420 px khi có thẻ dashboard | Màu theo theme, số vẫn màu chữ (chỉ dòng ▲/▼ có màu), ô chỉ số xuống dòng, nhãn trục thưa dần, hai khối dưới xếp một cột | W (token), kiểm tay (hình) |
| N9 | Yêu cầu `/rendering-artifacts` một thẻ số liệu | Thẻ dựng bằng component (không HTML tự do), không ghi chú khuyên việc, không nút giao việc | — |
