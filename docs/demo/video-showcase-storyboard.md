# Storyboard — video giới thiệu cAI cho ban lãnh đạo (bản 1)

- Người xem: lãnh đạo nghiệp vụ (BA). Chiếu trong cuộc họp; không voice-over, chỉ nhạc nền; caption tiếng Việt, giữ nguyên
  thuật ngữ (agent, skill, routine, plan, thread, dashboard, Google Sheet…).
- Mục tiêu: người xem tự thử được ngay sau buổi họp (CTA cuối video). Chỉ trải nghiệm người dùng cuối — không admin,
  không governance.
- Độ dài: ≤ 120 s. 16:9, dựng 1440p, xuất MP4 1080p < 50 MB.
- **Nội dung dựng theo kịch bản** (không cần lần chạy thật, không đo output thật): mọi chữ, số, thẻ trong video lấy từ mục
  "Nội dung kịch bản" bên dưới. Giao diện lấy **UI hiện tại làm nền** — dựng bằng component/CSS thật của web cAI với dữ liệu
  kịch bản, không bịa màn hình hay thành phần không có trong sản phẩm. Chỉ dựng những việc platform làm được thật. Riêng hai
  tab Google (Sheet, Calendar) là đồ họa cách điệu, chỉ cần truyền ý.
- Dữ liệu: tổng hợp (KV01–KV03, D01–D12, ST01–ST05). Không logo Green SM. Kịch bản chung, không gắn sự cố cụ thể của DB mock.

## Dòng thời gian

| # | Thời gian | Màn hình | Chuyển động | Caption |
|---|---|---|---|---|
| 0 | 0–6 s | Thẻ tiêu đề | Chữ hiện dần | **cAI** — đồng nghiệp agent của đội ngũ |
| 1 | 6–20 s | Đồng hồ **07:00** → chuông thông báo → hội thoại của routine → tin A01 + dashboard inline | Đồng hồ lật; zoom vào chuông; cuộn chậm qua ô KPI, biểu đồ | 07:00 — routine tự chạy, A01 gửi dashboard đội xe mỗi sáng |
| 2 | 20–28 s | Quản lý gõ câu hỏi 1 trong cùng hội thoại | Zoom vào khung soạn; chữ gõ dần | Hỏi thẳng agent bằng ngôn ngữ tự nhiên |
| 3 | 28–50 s | Plan card → 4 thẻ bước → A02, A03, A04 chạy song song, mỗi việc một thread | Thẻ bước lần lượt chuyển "đang chạy"; mở khung thread bên phải | A01 lập plan và giao việc cho từng agent → Các agent làm song song, mỗi việc một thread |
| 4 | 50–64 s | Thread của A03: quản lý nhắn chỉnh hướng, A03 đổi hướng | Zoom vào tin chỉnh hướng và dòng "steering" | Chỉnh hướng ngay khi agent đang làm |
| 5 | 64–79 s | Câu trả lời cuối của A01 | Cuộn chậm; highlight câu kết luận và "👉 Làm trước" | Câu trả lời tổng hợp từ nhiều agent, có nguồn |
| 6 | 79–94 s | Quản lý gõ câu hỏi 2 → thẻ duyệt Google Sheet (diff trước → sau) + thẻ duyệt lịch họp → bấm **Duyệt** | Zoom vào diff; con trỏ bấm Duyệt hai thẻ | Agent đề xuất — bạn quyết định |
| 7 | 94–112 s | Chia đôi: tab Google Sheet (ô của D05 đổi màu, dòng mới trong nhật ký) + tab Google Calendar (sự kiện họp hiện ra) | Đồ họa cách điệu; ô đổi màu, sự kiện trượt vào | Duyệt xong, agent cập nhật Google Sheet và đặt lịch họp |
| 8 | 112–120 s | Thẻ kết | Ba câu hỏi mẫu hiện lần lượt | Thử ngay: đăng nhập và hỏi A01 "Tình hình đội xe hôm nay?" · "Khu vực nào cần ưu tiên xử lý?" · "Lập dashboard tuần này" |

## Nội dung kịch bản

**Beat 1 — routine + dashboard**
- Chuông: "Dashboard đội xe sáng nay — A01".
- Tin A01: "Dashboard đội xe sáng 13/10: tỷ lệ sẵn sàng giảm ở KV02, xe chờ sạc tăng tại 2 trạm."
- Dashboard (khung `building-dashboards`): ô KPI Sẵn sàng 88% ▼3 · Đáp ứng nhu cầu 91% ▼2 · Xe chờ sạc 14 ▲6 · Điểm cần
  chú ý 2; biểu đồ đường sẵn sàng 7 ngày theo KV01–KV03; bảng điểm cần chú ý (D05, D07).

**Beat 2 — câu hỏi 1:** "Hôm nay khu vực nào đang có vấn đề? Tìm nguyên nhân và đề xuất phương án."

**Beat 3 — plan + thẻ bước**
1. Kiểm tra tình trạng xe theo khu vực — A02
2. Kiểm tra trạm sạc và hàng chờ — A03
3. So cung–cầu theo ca — A04
4. Tổng hợp nguyên nhân, đề xuất phương án — A01

**Beat 4 — chỉnh hướng (thread A03):** "Ưu tiên trạm có hàng chờ dài nhất trước." → A03: "Đã hiểu — kiểm tra ST04 trước."

**Beat 5 — câu trả lời cuối A01** (đúng định dạng câu trả lời hiện tại của A01):
> **KV02 thiếu xe sẵn sàng vì 3 cổng sạc tại ST04 lỗi từ đêm qua.**
> - 14 xe chờ sạc, thời gian chờ trung bình 46 phút (A03)
> - Tỷ lệ sẵn sàng KV02 82%, thấp nhất trong 3 khu vực (A02)
> - Ca chiều dự kiến thiếu khoảng 9 xe so với nhu cầu (A04)
>
> 👉 Làm trước: chuyển 6 xe sang sạc tại ST02, xưởng sửa cổng ST04 trước 14:00.

**Beat 6 — câu hỏi 2 + thẻ duyệt**
- Câu hỏi 2: "Làm luôn: cập nhật Bảng điều hành và hẹn trưởng xưởng họp 15 phút chiều nay."
- Thẻ Google Sheet (`Bảng điều hành đội xe › Bảng điều hành`): D05 · Mức: "Khẩn" → "Đang xử lý"; Hành động: (trống) →
  "Chuyển 6 xe sang ST02; sửa cổng ST04 trước 14:00"; Phụ trách: → "Trưởng xưởng".
- Thẻ lịch họp: "Xử lý cổng sạc ST04 · 13:30–13:45 hôm nay · mời Trưởng xưởng".
- Sau khi bấm: hai thẻ "Đã duyệt"; A01: "Đã cập nhật Bảng điều hành và gửi lời mời họp."

**Beat 7 — hai tab Google (cách điệu):** Sheet: dòng D05 đổi từ đỏ sang vàng, ô Hành động điền chữ; tab Nhật ký thêm một
dòng. Calendar: khối sự kiện 13:30–13:45 trượt vào lịch ngày hôm nay.

## Việc cần chuẩn bị

- [ ] Xác nhận cách dựng UI: render component thật của `apps/web` (PlanCard, thẻ bước, thẻ duyệt, HtmlPreview, khung chat)
      với dữ liệu kịch bản; ghi lại phần nào phải dựng lại vì không render độc lập được.
- [ ] Công cụ: Remotion (cần license công ty) hay MoviePy/ffmpeg (miễn phí, chuyển động đơn giản hơn).
- [ ] Nhạc nền: Project Lead chọn một bản miễn phí bản quyền.

## Còn mở

- Câu chữ kịch bản ở trên (nháp).
- Nhãn trạng thái thẻ duyệt/thẻ bước lấy đúng chữ i18n hiện tại của web khi dựng.
