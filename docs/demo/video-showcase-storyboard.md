# Storyboard — video giới thiệu cAI cho ban lãnh đạo (bản 2: User view + Admin view)

Bản 1 (12/10, chỉ người dùng cuối, 110 s) nằm trong lịch sử git của file này. Bản 2 thêm luồng admin và sửa theo góp ý
14/10. Quy trình dựng theo khung "whole studio" (brief → script → style frames → transitions → animatic → build → final);
14/10 người dùng cho tự duyệt mọi gate.

## Gate 1 — brief (đã duyệt 14/10)

1. **Cái gì:** video motion design ~115 s, 16:9 1080p30, dựng trên UI web hiện tại với nội dung kịch bản; chỉ chữ và nhạc
   (Solitude — DonVayei). Hai góc nhìn: **User view** (buổi sáng của quản lý đội xe) và **Admin view** (admin biến ticket của
   quản lý thành một agent mới).
2. **Cho ai:** lãnh đạo nghiệp vụ (BA) xem trong cuộc họp, sau đó tự thử platform.
3. **Một ý mang về:** agent làm việc, con người quyết định mọi thay đổi — quản lý duyệt Sheet và lịch họp, admin duyệt
   thay đổi Template. Câu kết: "Agent làm việc cùng đội ngũ của bạn".

Mặc định đã chốt: admin hiện tên "Quản trị org"; quay lại User view bằng cú lướt ngược; nhãn góc trên trái đúng chữ
"User view" / "Admin view"; dữ liệu tổng hợp (KV01–KV03, D01–D12, ST01–ST05), không logo Green SM.

## Âm nhạc

Solitude (DonVayei), 86,13 BPM, beat 0,697 s, nhịp 4/4, phách mạnh ở beat có chỉ số ≡ 2 (mod 4) của librosa.
Đoạn nhạc: A 0–43,2 s (mạnh) · lặng 43,2–59,7 · B 59,7–87,3 (mạnh) · lặng 87,3–103,9 · C 103,9–120,4 (mạnh) · outro
120,4–131,4 · tắt dần.

**Cắt nhạc:** bỏ đoạn lặng thứ hai, cắt từ song 87,307 s sang song 103,863 s (đúng 24 beat = 6 ô nhịp, cùng pha), crossfade
~120 ms. Video t < 87,307 = song t; sau đó video t = song t − 16,556. Mốc trên video: lên B ở 59,72; vào C ở 87,31; outro ở
103,86; nhạc tắt dần 112,5–115,5; video dài 115,5 s.

## Gate 2 — script

Mỗi beat một ý, một ghi chú hình. Thời gian là dự kiến; animatic chốt thời gian. Mọi chữ trên màn hình dưới đây dùng đúng
từng chữ; chữ của UI (nhãn, nút, trạng thái) lấy đúng chuỗi trong `apps/web/src/i18n/locales/vi.ts`.

Nhãn góc trên trái (cỡ vừa, luôn hiện trong phần câu chuyện): **User view** ở beat 1–8 và 13, **Admin view** ở beat 10–12;
đổi chữ trong cú lướt beat 9 và 13.

| # | Thời gian (s) | Ý | Hình | Caption |
|---|---|---|---|---|
| 0 | 0–5,5 | cAI Workspace | Logo (file gốc, không vẽ lại) + tên + tagline hiện dần | — |
| 1 | 5,5–15 | Agent tự làm việc buổi sáng | Chuông có badge → mở thông báo → bấm → hội thoại routine: tin A01 + dashboard, ô KPI đếm lên, biểu đồ vẽ dần; máy quay đẩy vào dashboard | 07:00 — routine tự chạy, Agent gửi dashboard mỗi sáng |
| 2 | 15–19 | Hỏi bằng lời thường | Zoom khung soạn, câu hỏi 1 gõ dần, gửi | Hỏi agent bằng ngôn ngữ tự nhiên |
| 3 | 19–29 | Một agent điều phối, nhiều agent làm song song | Plan → 4 thẻ bước lần lượt → A02, A03, A04 cùng chạy; mở thread A03 | Orchestrator lập plan, các agent làm song song |
| 4 | 29–38 | Người dùng điều hướng giữa chừng | Trong thread A03: gõ tin điều hướng, A03 đổi hướng sang ST04 | Điều hướng agent ngay khi đang làm |
| 5 | 38–45 | Một câu trả lời có kết luận | Câu trả lời cuối hiện ra, highlight câu kết luận, đứng yên một nhịp (máy quay trôi rất chậm) | Câu trả lời tổng hợp từ nhiều agent |
| 6 | 45–56 | Agent đề xuất, người quyết định | Câu hỏi 2 → tin xin duyệt → "Mở yêu cầu duyệt" → modal Yêu cầu duyệt (diff Sheet) → Duyệt → Gửi quyết định; lặp lại nhanh cho cuộc họp; không có khoảng lặng sau quyết định | Agent đề xuất — bạn quyết định |
| 7 | 56–64 | Việc được làm thật | Bấm tab Google Sheets, ô D05 đổi màu; tách đôi màn hình đúng 59,72 (lên B), sự kiện lịch trượt vào | Agent cập nhật Google Sheet và đặt lịch họp |
| 8 | 64–72 | Việc ngoài quyền thì gửi ticket | Cửa sổ Calendar rút đi, bấm tab cAI; quản lý nhờ thêm agent → bản nháp ticket → "Gửi." → T-14 | Việc ngoài quyền của bạn? Gửi ticket cho admin |
| 9 | 72–75,5 | Chuyển sang màn hình admin | Cửa sổ trình duyệt thu nhỏ, lướt sang trái; trình duyệt của admin lướt vào từ phải, phóng to vừa khung; nhãn đổi "User view" → "Admin view" | — |
| 10 | 75,5–87,3 | Admin assistant điều tra | Chuông: "Ticket mới" → trang Tickets (T-14) → bấm Admin assistant ở sidebar → "Xử lý ticket T-14." → trợ lý đọc ticket và Template, đề xuất bằng lời → admin "Đồng ý." | Admin assistant điều tra và đề xuất |
| 11 | 87,3–94 | Không gì thay đổi khi admin chưa duyệt | Modal Yêu cầu duyệt với thẻ "Thay đổi Template" bật lên đúng 87,31 (vào C); zoom vào 3 thay đổi; Duyệt → Gửi quyết định (~91,4) | Mọi thay đổi chỉ áp dụng sau khi admin duyệt |
| 12 | 94–100,5 | Admin nhìn thấy và kiểm soát mọi thứ | Trợ lý báo đã áp v52 → lướt theo nhịp qua trang Template (A06 mới), Quản trị › Role & quyền (Ma trận, dòng A06), Quản trị › Audit (dòng thay đổi Template) | Admin kiểm soát agent, quyền và lịch sử thay đổi |
| 13 | 100,5–115,5 | Vòng khép lại | Lướt ngược về User view; chuông quản lý "T-14: đã xử lý ở template v52" đúng 103,86 (outro); rồi thẻ kết | Thẻ kết: Agent làm việc cùng đội ngũ của bạn |

## Nội dung kịch bản (dùng đúng từng chữ)

**Beat 0 — thẻ tiêu đề:** "cAI Workspace" · "Agent làm việc cùng đội ngũ của bạn".

**Beat 1 — routine + dashboard**
- Thông báo mới nhất: "A01 Quản lý đội xe: Dashboard đội xe sáng 13/10 đã sẵn sàng" · nhãn kind "Tin từ agent". Dòng cũ
  hơn: "A01 Quản lý đội xe: Dashboard đội xe sáng 12/10 đã sẵn sàng" · "Tin từ agent".
- Hội thoại routine: **không có tin của quản lý** (góp ý 14/10). Tin A01 (07:02): "Dashboard đội xe sáng 13/10: sẵn sàng giảm
  ở KV02, xe chờ sạc tăng." rồi thẻ dashboard.
- Dashboard: ô KPI Sẵn sàng 88% ▼3 · Đáp ứng nhu cầu 91% ▼2 · Xe chờ sạc 14 ▲6 · Điểm cần chú ý 2; biểu đồ đường sẵn sàng 7
  ngày theo KV01–KV03; bảng điểm cần chú ý (D05, D07).

**Beat 2 — câu hỏi 1:** "Hôm nay khu vực nào đang có vấn đề? Tìm nguyên nhân và đề xuất phương án."

**Beat 3 — plan + thẻ bước:** "Đọc 2 kỹ năng" · "Tôi sẽ lập plan và giao cho các agent chuyên trách." · "Kế hoạch: Tìm khu
vực có vấn đề và đề xuất phương án" · 1 Kiểm tra tình trạng xe — A02 · 2 Kiểm tra trạm sạc và hàng chờ — A03 · 3 So cung–cầu
theo ca — A04 · 4 Tổng hợp nguyên nhân và phương án — A01.

**Beat 4 — điều hướng (thread A03):** brief "Kiểm tra các trạm sạc và hàng chờ sáng nay; chỉ ra trạm nghẽn và nguyên nhân." ·
quản lý: "Ưu tiên trạm có hàng chờ dài nhất trước." · A03: "Đã hiểu — kiểm tra ST04 trước." · kết: "ST04 có 3/8 cổng lỗi từ
23:40, 14 xe chờ, trung bình 46 phút."

**Beat 5 — câu trả lời cuối A01**
> **KV02 đang thiếu xe vì 3 cổng sạc tại ST04 lỗi từ đêm qua.**
> - 14 xe chờ sạc, trung bình 46 phút mỗi xe
> - Sẵn sàng KV02 chỉ 82%, thấp nhất toàn đội
>
> 👉 Làm trước: chuyển 6 xe sang sạc tại ST02, xưởng sửa cổng ST04 trước 14:00.

**Beat 6 — câu hỏi 2 + hai lần duyệt** (chế độ duyệt từng bước; UI theo d5667d94: không còn pop-up tối giản)
- Câu hỏi 2: "Làm luôn: cập nhật Bảng điều hành và hẹn trưởng xưởng họp chiều nay."
- Tin xin duyệt 1: dòng nhỏ "xin bạn duyệt", dòng amber "Cần bạn duyệt", bong bóng "Cập nhật Bảng điều hành đội xe cho D05.";
  dòng hoạt động "Chờ bạn duyệt đề xuất" + nút "Mở yêu cầu duyệt".
- Modal 1 — "Yêu cầu duyệt" · tiêu đề "Cập nhật Bảng điều hành đội xe" · badge "Effect của Template" · phần tool ghi ra hệ
  thống ngoài với "Xem trước thay đổi" (Ô / Trước / Sau): D05 · Mức: Khẩn → Đang xử lý; D05 · Hành động: (trống) → Chuyển 6 xe
  sang ST02; sửa cổng ST04 trước 14:00; D05 · Phụ trách: (trống) → Trưởng xưởng. Cột phải "Quyết định": Duyệt / Từ chối / Yêu
  cầu sửa; "Góp ý (tùy chọn)"; chân "Đóng" + "Gửi quyết định". Con trỏ chọn Duyệt rồi bấm Gửi quyết định.
- Tin xin duyệt 2 rồi Modal 2 — tiêu đề "Họp: Xử lý cổng sạc ST04" · thẻ "Tạo cuộc họp": Tiêu đề Xử lý cổng sạc ST04 · Thời
  gian 13:30 – 14:00 hôm nay (30 phút) · Người được mời: Trưởng xưởng kỹ thuật · Mô tả: Sửa 3 cổng ST04, điều 6 xe sang ST02 ·
  Có link Google Meet. Duyệt → Gửi quyết định.
- Sau mỗi quyết định dòng hỏi đổi thành "đã được bạn duyệt". Ngay sau quyết định 2, A01: "Đã cập nhật Bảng điều hành đội xe và
  gửi lời mời họp 13:30 cho Trưởng xưởng kỹ thuật."

**Beat 7 — hai tab Google (cách điệu):** Sheet: dòng D05 đổi từ đỏ sang vàng, ô Hành động điền chữ. Calendar: khối "Xử lý cổng
sạc ST04" 13:30–14:00 trượt vào lịch hôm nay.

**Beat 8 — ticket**
- Quản lý: "Cần thêm agent theo dõi hạn đăng kiểm xe, gửi admin giúp tôi."
- A01 (bản nháp theo skill `filing-tickets`): "Bản nháp ticket:" · Tiêu đề: Thêm agent theo dõi hạn đăng kiểm · Loại: Cần
  khả năng mới · Mô tả: Cần một agent riêng theo dõi xe sắp hết hạn đăng kiểm và nhắc trước 7 ngày. · "Gửi ticket này cho
  admin?"
- Quản lý: "Gửi."
- Dòng hoạt động "tạo ticket Thêm agent theo dõi hạn đăng kiểm" · A01: "Đã gửi ticket T-14 cho admin."

**Beat 10 — Admin view, ticket → trợ lý** (UI admin: sidebar Tổng quan, Template, Quản trị, Tickets, Cài đặt; mục "Agent & cuộc
trò chuyện" có Admin assistant. Trang Tickets không hiện mã T-n và không có nút giao cho trợ lý — admin tự nhắn trợ lý.)
- Thông báo: "T-14 mới: Thêm agent theo dõi hạn đăng kiểm (từ Quản lý phụ trách đội xe)" · nhãn "Ticket mới".
- Trang Tickets: danh sách (Thêm agent theo dõi hạn đăng kiểm · badge Mới · Cần khả năng mới · Quản lý phụ trách đội xe · Cập
  nhật vừa xong) và chi tiết (tiêu đề, Mới, Cần khả năng mới, Mô tả như beat 8).
- Admin bấm Admin assistant, gõ: "Xử lý ticket T-14."
- Trợ lý: dòng mờ "Đọc ticket T-14 và Template" rồi: "T-14: quản lý đội xe cần một agent riêng theo dõi hạn đăng kiểm. Đề xuất:
  tạo A06 Theo dõi đăng kiểm (đọc dữ liệu xe), cho role quan-ly-doi-xe dùng A06 và cho A01 giao việc cho A06. Bạn đồng ý không?"
- Admin: "Đồng ý."

**Beat 11 — thẻ Thay đổi Template** (trong modal "Yêu cầu duyệt", thẻ `TemplateUpdateCard`)
- "Thay đổi Template" · "Duyệt sẽ tạo Template version mới từ v51; chỉ áp khi Template chưa đổi từ lúc đề xuất và bạn có quyền
  lưu các mục này." · "Xử lý ticket: T-14" · "Ghi chú version: T-14: thêm A06 Theo dõi đăng kiểm".
- Thay đổi 1 — badge "Tạo agent" · `agents/gsm-dang-kiem`: `+ display_name: A06 Theo dõi đăng kiểm` · `+ position: Agent chuyên
  môn — hạn đăng kiểm` · `+ supervisor_role: quan-ly-doi-xe` · `+ tools: [fleet_describe_vehicles, fleet_export_vehicles]`.
- Thay đổi 2 — badge "Sửa" · `roles/quan-ly-doi-xe`: `+ {action: agent.execute, resource: agent:gsm-dang-kiem}`.
- Thay đổi 3 — badge "Sửa" · `agents/gsm-quan-ly-doi-xe`: `- delegates: [gsm-tinh-trang-xe, gsm-ha-tang-sac, gsm-nhu-cau-khu-vuc]`
  · `+ delegates: [gsm-tinh-trang-xe, gsm-ha-tang-sac, gsm-nhu-cau-khu-vuc, gsm-dang-kiem]`.
- Duyệt → Gửi quyết định → "Đã ghi nhận quyết định Duyệt cho revision r1."

**Beat 12 — đã áp + Quản trị**
- Trợ lý: "Đã áp Template v52: tạo A06 Theo dõi đăng kiểm, role quan-ly-doi-xe dùng được A06, A01 giao việc được cho A06. Đã báo
  lại trên T-14."
- Trang Template: danh sách agent có A06 Theo dõi đăng kiểm (mới), version v52.
- Quản trị › Role & quyền › Ma trận "Policy theo actor": nhóm Agent có dòng A06 Theo dõi đăng kiểm; ô theo connector dùng nhãn
  thật (Chưa khai / Chặn / Đọc / Đọc · ghi).
- Quản trị › Audit: dòng mới nhất là thay đổi Template v52, Người thực hiện "Quản trị org", Kết quả cho phép (chữ sự kiện và kết
  quả lấy đúng cách tab Audit hiển thị).

**Beat 13 — vòng khép + thẻ kết**
- Thông báo của quản lý: "T-14: đã xử lý ở template v52" · nhãn "Ticket có cập nhật".
- Thẻ kết: logo + "cAI Workspace" + "Agent làm việc cùng đội ngũ của bạn".

## Khác với sản phẩm (ghi lại có chủ đích)

- Beat 1: sản phẩm hiện nội dung routine (`task_content`) như một tin thường của người tạo routine
  (`backend/task_services/routines.py:241-243`); video bỏ tin này theo góp ý 14/10.
- Beat 1: thông báo routine thành công chỉ có khi agent gọi `notify` (kind `agent.message`, "Tin từ agent"); video dùng đúng
  kind đó. Nhãn "Routine có kết quả" của bản 1 không còn được tạo.
- Beat 10: không có nút "Nhờ … xử lý" trên trang Tickets (chuỗi `assistant.askTicket` chưa dùng); admin tự nhắn trợ lý.

## Góp ý bản 1 (14/10) và cách xử lý

| Góp ý | Loại | Xử lý |
|---|---|---|
| Hội thoại routine có tin "Dựng dashboard đội xe sáng nay." của quản lý | lỗi | Bỏ tin; thêm check `product-truth` |
| Đồng hồ 07:00 | gu | Bỏ đồng hồ; giữ 07:00 trong caption |
| Đoạn câu trả lời cuối kéo dài | gu | 15 s → ~7 s |
| Khoảng lặng sau khi bấm Duyệt | lỗi | Tin kết quả nối ngay sau quyết định; check frame-sheet (frame đứng) |
| Thẻ chương "Phía admin" | gu | Thay bằng cú chuyển màn hình (lướt) |
