# Storyboard — launch film cAI Workspace (47 s)

Trạng thái: **đã dựng** ở `video/launch/` (Remotion 4.0.535), bản xuất `video/launch/out/cai-launch.mp4`. Phim mô phỏng ngôn ngữ chuyển động của launch film "Tessel" (repo
`claude-launchvideo`, MIT): easing, camera, spring, landing, rack focus, reel. Không lấy brand hay câu chuyện của Tessel.

## Định vị, độ dài, thứ tự

**Định vị:** sản phẩm cho doanh nghiệp. Giọng phim điềm tĩnh, chắc chắn, đáng tin. Chuyển động chính xác và tiết chế như
Tessel, không đùa nghịch; mascot agent nhỏ, kín đáo. Lời nói với tổ chức và phòng ban. Câu mở đầu "Mỗi use case, một dự án AI." → "Làm lại từ đầu." được trả lời ở nhịp Template: "Mỗi use case, một Template." / "Không sửa core." (hai câu mở đầu là hằng số `INTRO` trong `src/timeline.ts`, đổi được mà không phải dựng lại chuyển động).

**Độ dài:** điểm vào song 120,2 s (drop ở film 0:08). Phim dài 47 s: 46 s nội dung, kết đúng vạch bar ở song 166,2 s, cộng
1 s đuôi. Dưới 50 s.

**Thứ tự:** dựng → kết nối → kiểm soát → làm → kết quả.

| Nhịp | Trả lời câu hỏi |
|---|---|
| **Template** | Nền tảng là gì: mỗi use case (phòng ban) một Template, core không đổi — trả lời câu mở đầu |
| **MCP connector** | Nền tảng nối vào đâu: hệ thống và dữ liệu của doanh nghiệp |
| **Governance** | Ai được làm gì, trước khi có việc nào chạy: admin đặt policy cho từng actor, cả người lẫn agent (tool/connector nào, đọc hay ghi, việc nào cần duyệt) |
| **Plan & act** | Agent làm việc trong policy: lập plan, chia việc chạy song song, bước ghi dữ liệu chờ người duyệt, rồi thay đổi được ghi |
| **Kết** | Kéo lùi ra nhiều phòng ban trên một nền tảng; logo |

**Khớp nhạc ở đoạn kết:** đo lại bằng librosa (novelty MFCC + chroma, cửa sổ 2 bar).
- Đổi mạnh nhất gần cuối ở song 160,2 s (film 40,0, novelty 23,2): biên phrase, đặt cú kéo lùi ra quilt.
- Kế đó ở song 162,2 s (film 42,0, novelty 21,6): đặt cú ráp logo cuối.
- Onset mạnh nhất gần cuối ở 162,7 (film 42,5), dùng cho lockup.
- Đã loại phương án ráp logo ở 40,0 vì lockup sẽ phải đứng yên gần 7 s.

## Ý tưởng

Mảnh cung xanh `#2563eb`, mảnh màu duy nhất của logo cAI, đi suốt phim như gậy tiếp sức và không lúc nào rời khung hình.
Mở đầu: mỗi use case là một dự án AI riêng, cái gì cũng làm lại từ đầu (kết nối, phân quyền, giao diện). Mọi thứ sụp vào mảnh cung, và đúng cú drop 0:08 logo ráp lại từng nét. Logo mở
ra thành workspace, rồi phim đi qua bốn nhịp:
- workspace đổi Template theo phòng ban;
- cắm MCP connector vào hệ thống doanh nghiệp;
- admin đặt policy cho từng người và từng agent;
- agent lập plan và làm trong policy đó, bước ghi dữ liệu chờ người duyệt.

Cuối phim kéo lùi thấy mọi phòng ban trên một nền tảng, rồi khóa logo.

- Ngôn ngữ hình: tối giản mực/giấy như Tessel (mực `#171717`, giấy `#FFFFFF`, xám trung tính), **một accent duy nhất là xanh
  cAI `#2563eb`**. Xanh chỉ dùng cho "đang xảy ra / vừa xảy ra": thứ gì mới xuất hiện thì hiện xanh rồi lắng về mực (chữ vừa
  gõ, khe vừa cắm, ô policy vừa đổi, ô dữ liệu vừa ghi).
- Chuyển động theo Tessel:
  - Camera: đường cong "house" (khởi chậm, lắng dài). Không khung nào đứng chết: luôn có breathe, drift hoặc parallax.
  - Các cú chạm nằm trên lưới móc kép, mỗi cú lệch nhau 0–3 frame.
  - Đồ vật landing theo lift → vòng cung → drop, nảy tắt dần, có bóng trên mặt bàn và chớp viền khi đáp.
  - Chữ gõ và caret đổi trạng thái theo frame nguyên.
  - Backdrop dùng ảnh PNG đã dither, không dùng gradient CSS.
- Chữ trên màn hình: tiếng Việt, giữ nguyên thuật ngữ (agent, Template, MCP connector, policy, actor, plan, workspace, core).
  Mỗi bar nhiều nhất một dòng, hiện từng chữ theo kiểu Tessel. Font Inter (subset Vietnamese).
- UI theo sản phẩm thật (`apps/web/src`):
  - Sidebar: brand header; Trang chính / Công việc / Thành viên / Quản trị; mục "Agent & cuộc trò chuyện".
  - Composer "Gõ @ để nhắc agent hoặc người" có viền focus xanh; "Kế hoạch: …"; `StepCard` (số · tên · @agent); dòng đang
    chạy; `ApprovalDialog` có diff trước → sau; nhãn connector "Đã kết nối"; mascot agent.
  - Màn policy dựng theo tab Role config ở `/admin/` và phần gắn tool cho agent: lưu xong là ra Template version mới, có ghi
    audit.
  - Connector: logo Google Drive, Google Sheets, Google Calendar, Gmail vẽ lại inline theo icon công khai (connector Google
    của sản phẩm phủ Drive/Sheets/Calendar; Gmail cho email) để người xem nhận ra; ERP, Database, API nội bộ dùng icon chung,
    không logo nhà cung cấp. Bảng tính là đồ họa cách điệu.
- Nội dung tổng hợp: không dữ liệu công ty thật, không người thật (người trong phim chỉ là chức danh), không logo/brand
  Green SM. Tên Template, agent và số liệu đều là ví dụ.
- Kỹ thuật:
  - 1920×1080, **60 fps** như Tessel (beat = 30 frame, bar = 120 frame), 2820 frame = 47,0 s.
  - Inline style. Một file `src/timeline.ts` giữ mọi cue theo `b(bar, beat, sub)`.
  - Motion blur tạm thời theo cách của Tessel: render nét → đo tốc độ bằng optical flow → render lại thành sub-frame
    (shutter 240°, 4–32 mẫu mỗi frame chuyển động, 1 mẫu cho frame đứng yên) → cộng trung bình bằng float ngoài trình duyệt.
    Render theo chunk 120 frame với `--concurrency=2` vì máy ít RAM và ít dung lượng đĩa trống.

## Nhạc và lưới beat

- Bài: "Nothing Left for Me to Do" (spring gang, Epidemic Sound, licence của người dùng). Phim dùng đoạn **song 120,2 → 167,2
  s** qua `<Audio trimBefore>`, không cắt file riêng.
- **Song time = film time + 120,2 s.** Drop ở song 128,2 s, tức **film 0:08,0**.
- Lưới: 120 BPM, beat = 0,5 s, bar = 2 s. Ký hiệu **bar.beat**: bar *n* beat *k* ở film = 2(n−1) + 0,5(k−1) s.
- Kiểm lại bằng librosa:
  - `beat_track` cho 120,19 BPM. Beat rơi vào lưới 0,2 + 0,5·n s trong khoảng ±10 ms. Trong breakdown (≈125,7–128,5 s)
    tracker trôi vì nhạc nhỏ; ở đó lưới được ngoại suy.
  - RMS nhảy từ −22 dB lên −4 dB ở song 128,16–128,18 s, tức drop nằm trong 1 frame quanh film 8,0.
  - Film 7,6–8,0 gần như im, là khoảng lặng trước drop.
  - Sau drop: beat 2 mỗi bar có onset mạnh nhất. Có tiếng crash ở song 144,2 (film 24,0).
- Nhạc fade-out 45,0 → 47,0 s.

## Các phần

| Act | Film | Song | Bar | Nội dung |
|---|---|---|---|---|
| 1 · Làm lại từ đầu | 0:00–0:08 | 120,2–128,2 | 1–4 | Mảnh cung ra đời; dự án AI của từng use case rơi xuống, dự án nào cũng tự dựng lại kết nối, phân quyền, giao diện; tất cả sụp vào mảnh cung |
| 2 · Logo | 0:08–0:12 | 128,2–132,2 | 5–6 | Drop: logo ráp từng nét, wordmark, tagline; logo mở thành workspace |
| 3 · Template | 0:12–0:20 | 132,2–140,2 | 7–10 | Cùng workspace đổi Template: Vận hành → Nhân sự → Tài chính; core không đổi |
| 4 · MCP connector | 0:20–0:26 | 140,2–146,2 | 11–13 | Google Drive, Sheets, Calendar, Gmail + ERP, Database, API nội bộ cắm vào khe; dữ liệu chạy tới agent |
| 5 · Governance | 0:26–0:32 | 146,2–152,2 | 14–16 | Admin đặt policy cho từng actor (người + agent) trên các connector vừa nối; lưu |
| 6 · Plan & act | 0:32–0:40 | 152,2–160,2 | 17–20 | Một câu → plan → thẻ bước song song → bước ghi chờ duyệt → bấm Duyệt → ô Bảng công nợ được ghi |
| 7 · Kết | 0:40–0:47 | 160,2–167,2 | 21–23 + đuôi | Quilt các phòng ban; logo ráp lại; lockup; còn mảnh cung |

## Shot list

Cột "Mảnh cung" ghi vị trí mảnh cung xanh (motif) và nơi nó được trao sang shot sau. Cột "Tessel" ghi kỹ thuật mượn (file
nguồn ở `claude-launchvideo/src`).

| # | Film | Song | Bar.beat | Trên màn hình | Camera | Chữ trên màn hình | Mảnh cung (motif) | Tessel |
|---|---|---|---|---|---|---|---|---|
| 1 | 0:00,0–0:01,0 | 120,2–121,2 | 1.1–1.3 | Khung xanh kín màn thu lại (iris) thành vòng tròn cỡ vòng logo; vòng rút còn đúng mảnh cung | Kéo lùi theo iris | — | Ra đời từ trường xanh | Iris vào chấm "now" (`Act1Fit`) |
| 2 | 0:01,0–0:02,0 | 121,2–122,2 | 1.3–1.4 | Mảnh cung tích tắc mỗi beat. Từ 1,5 s thẻ dự án AI rơi xuống, mỗi use case một thẻ: "Chatbot Nhân sự", "Trợ lý Tài chính", "Bot CSKH", "Dự báo Kho vận"…; thẻ nào cũng mang lại đúng mấy mảnh giống nhau (Kết nối · Phân quyền · Giao diện) | Đẩy vào chậm 1,00 → 1,07 | — | Pulse mỗi beat | `hitPulse`; mưa thẻ tăng tốc |
| 3 | 0:02,0–0:04,0 | 122,2–124,2 | 2.x | Mưa dày dần; các thẻ lặp lại cùng một bộ mảnh | Tiếp tục đẩy | **"Mỗi use case, một dự án AI."** | Pulse | `Words` |
| 4 | 0:04,0–0:06,0 | 124,2–126,2 | 3.x | "Làm lại từ đầu." đập vào, cỡ vừa khít khung như "doesn't fit."; mưa lùi ra hậu cảnh | Punch | **"Làm lại từ đầu."** | Pulse | Slam ("doesn't fit.") |
| 5 | 0:06,0–0:07,0 | 126,2–127,2 | 4.1–4.2 | Mật độ cao nhất | Đẩy chậm | Giữ | Pulse lớn | — |
| 6 | 0:07,0–0:07,5 | 127,2–127,7 | 4.3 | Mọi thứ implode vào mảnh cung | — | Bị hút | Hút mọi thứ | Implode |
| 7 | 0:07,5–0:08,0 | 127,7–128,2 | 4.4 | Khoảng lặng; mảnh cung một mình, lấy đà | Tĩnh | — | Một mình | Silence |
| 8 | **0:08,0** | **128,2** | 5.1 | Mực tràn từ mảnh cung ra kín khung; mảnh cung đáp vào ô logo | Punch | — | **Accent của logo** | Ink flood (`Act2Mark`) |
| 9 | 0:08,125–0:08,5 | 128,3–128,7 | 5.1–5.2 | 4 nét gạch của chữ C khóa từng nét theo móc kép | Punch mỗi nét | — | Trong mark | Clamped springs + punch |
| 10 | 0:08,75–0:09,0 | 128,95–129,2 | 5.2½ | Wordmark trượt ra từ sau mark | — | **cAI Workspace** | Trong mark | Wordmark từ sau mark |
| 11 | 0:09,0–0:10,5 | 129,2–130,7 | 5.3–6.2 | Tagline xám | Dolly 1,0 → 1,1 | **"Nền tảng agent cho doanh nghiệp."** | Pulse mỗi beat | Hold beats + dolly |
| 12 | 0:10,5–0:11,0 | 130,7–131,2 | 6.2 | Lockup rút, mark về giữa | — | Thoát | Trong mark | Exit đảo ngược |
| 13 | 0:11,0–0:12,0 | 131,2–132,2 | 6.3–6.4 | Lòng chữ C thành iris mở ra workspace; nét gạch thành lưỡi iris bay khỏi khung | Iris + pull | — | Bay vào logo ở sidebar, đáp đúng 12,0 | Logo thành sản phẩm |
| 14 | 0:12,0–0:12,5 | 132,2–132,7 | 7.1 | Cửa sổ tách ở mép sidebar: cột chữ trái, workspace phóng to bên phải | Split | **"Mỗi use case, một Template."** | Logo sidebar | Split + cột chữ (`Act5Features`) |
| 15 | 0:12,5–0:14,0 | 132,7–134,2 | 7.2–7.4 | Template **Vận hành**: Trợ lý vận hành, Điều phối, Kho vận, Bảo trì; widget | Breathe | Reel: **"Vận hành"** | Pulse | Reel có detent |
| 16 | 0:14,0–0:16,0 | 134,2–136,2 | 8.x | Khung đứng im, chỉ nội dung lật (split-flap): **Nhân sự** (Trợ lý nhân sự, Tuyển dụng, Onboarding, Chấm công, Phúc lợi) | Breathe | Reel: **"Nhân sự"** | Pulse phát sóng lật | Detent + cascade |
| 17 | 0:16,0–0:18,0 | 136,2–138,2 | 9.x | **Tài chính**: Trợ lý tài chính, Kế toán, Ngân quỹ, Đối soát, Công nợ | Breathe | Reel: **"Tài chính"** | Pulse | — |
| 18 | 0:18,0–0:19,5 | 138,2–139,7 | 10.x | Giữ: lùi chậm thấy trọn cửa sổ, khung y như lúc đầu | Pull | **"Không sửa core."** | Logo sidebar | `Words` |
| 19 | 0:19,5–0:20,0 | 139,7–140,2 | 10.4 | Cột chữ khép, cửa sổ về giữa | Close | Thoát | Logo sidebar | Close |
| 20 | 0:20,0–0:20,5 | 140,2–140,7 | 11.1 | Cửa sổ ngả xuống mặt bàn; dock "MCP connector" 7 khe trượt ra từ dưới cửa sổ, viền khe gạch đứt (cùng nhịp gạch với logo) | Tabletop: perspective, rotateX 0 → 34°, rotateZ −7° | **"Kết nối hệ thống doanh nghiệp"** (20,4) | Bật khỏi logo sidebar, đáp vào khe 1 làm tiếp điểm | Tabletop (`Act4Plan`) |
| 21 | 0:20,5–0:23,5 | 140,7–143,7 | 11.2–12.4 | 7 connector rơi từ trên cao xuống khe, mỗi beat một thẻ: **Google Drive, Google Sheets, Google Calendar, Gmail** (logo vẽ lại inline theo icon công khai) và **ERP, Database, API nội bộ** (icon chung, không logo nhà cung cấp). Mỗi thẻ có bóng đổ, nảy tắt dần, chớp viền xanh khi đáp; viền khe đứt → liền; "Đã kết nối" | Orbit chậm | **"qua MCP connector."** (22,0) | Nhảy khe theo beat | Lift/drop + bóng + chớp viền |
| 22 | 0:21,0–0:24,0 | 141,2–144,2 | 11.3–12.4 | Ngay sau mỗi lần đáp, một đường dữ liệu chạy từ khe lên agent được gắn connector đó (Kế toán ← Drive, ERP · Ngân quỹ ← API nội bộ · Đối soát ← Database · Công nợ ← Sheets, Gmail · Trợ lý tài chính ← Calendar); mascot chớp khi dữ liệu tới. Cả đội sáng lên ở 24,0 (crash) | Orbit | Giữ | Hop về logo sidebar, đáp đúng 24,0 | — |
| 23 | 0:24,0–0:25,5 | 144,2–145,7 | 13.1–13.4 | Giữ, dữ liệu chạy đều trên các đường | Orbit chậm | Giữ, rồi thoát | Logo sidebar | — |
| 24 | 0:25,5–0:26,0 | 145,7–146,2 | 13.4 | Camera thẳng lại, dock trượt về dưới cửa sổ, đường dữ liệu tắt | Straighten | — | Logo sidebar | Straighten |
| 25 | 0:26,0–0:27,0 | 146,2–147,2 | 14.1–14.2 | Workspace chuyển sang "Quản trị › Role config › Policy theo actor" (crossfade ngắn như sản phẩm). Hàng là actor: người (Trưởng phòng Tài chính, Kế toán viên) và agent (Trợ lý tài chính, Kế toán, Ngân quỹ, Đối soát, Công nợ); cột là 7 connector vừa nối (logo ở đầu cột). Ô: "Đọc" / "Đọc · ghi" / "Ghi · cần duyệt" / "—" | Split: cột chữ trái, bảng tràn phải | Reel: **"Admin đặt policy / cho từng actor."** (26,5) | Rời logo, đánh dấu ô đang sửa | Split + reel (`Act5Features`) |
| 26 | 0:27,0–0:29,0 | 147,2–149,2 | 14.3–15.2 | Admin sửa một ô mỗi beat: 27,0 Công nợ × Google Sheets: Đọc → **Ghi · cần duyệt**; 27,5 Kế toán × Google Calendar: Đọc → —; 28,0 Ngân quỹ × API nội bộ: — → Đọc; 28,5 Kế toán viên × ERP: Đọc → Đọc · ghi. Giá trị mới lăn vào như reel, hiện xanh rồi về màu thường | Breathe | Reel: **"Người hay agent, / quyền đều rõ."** (28,0) | Nhảy ô theo beat | Detent roll + accent về mực |
| 27 | 0:29,0–0:30,0 | 149,2–150,2 | 15.3–15.4 | Con trỏ bấm **Lưu** ở 29,5 → version 12 lăn thành 13, toast "Đã lưu · Template version 13 · đã ghi audit" | Breathe | Giữ | Ở nút Lưu | Cursor + squash/recoil |
| 28 | 0:30,0–0:32,0 | 150,2–152,2 | 16.x | Camera đẩy vào ô Công nợ × Sheets "Ghi · cần duyệt" (luật sẽ gặp lại trong plan); 31,5 cột chữ khép, cửa sổ về giữa | Push (house curve) + close | Reel: **"Ngoài policy, / không việc gì chạy."** (30,0) | Trên ô "Ghi · cần duyệt" | Close |
| 29 | 0:32,0–0:33,5 | 152,2–153,7 | 17.1–17.4 | Workspace mở cuộc trò chuyện với Trợ lý tài chính. Composer nhấc về ống kính, app mờ phía sau (rack focus); gõ "Đối soát hóa đơn tháng 9 và cập nhật công nợ.", chữ mới xanh rồi về mực, caret theo frame nguyên | Lift + rack focus | (câu đang gõ) | Bay từ ô policy tới góc composer, **thành viền focus xanh** (vẽ quanh composer) | Command bar (`Act3Prompt`) |
| 30 | 0:33,5–0:34,0 | 153,7–154,2 | 17.4 | Con trỏ đi theo đường cong tới nút gửi, click (squash/recoil); xanh tràn kín khung từ nút gửi | Macro vào nút gửi | — | Trường xanh | Cursor + click flood |
| 31 | 0:34,0–0:35,0 | 154,2–155,2 | 18.1–18.2 | Trường xanh khép như cửa chớp thành vạch tiến độ dưới "Kế hoạch: **Đối soát hóa đơn tháng 9**" trên mặt bàn nghiêng; 4 `StepCard` rơi xuống, mỗi móc đơn một thẻ (1 Đọc hóa đơn tháng 9 — @Kế toán · 2 Lấy sao kê ngân hàng — @Ngân quỹ · 3 Đối chiếu, tìm chênh lệch — @Đối soát · 4 Cập nhật Bảng công nợ — @Công nợ), bóng đổ + chớp viền; camera thẳng lại thành split | Tabletop → straighten → split | Reel: **"Agent lập plan, / chia việc song song."** (34,5) | **Vạch plan progress** | Shutter → vạch; khối đáp (`Act4Plan`) |
| 32 | 0:35,0–0:36,0 | 155,2–156,2 | 18.3–18.4 | Ba agent chạy song song (● agent · đang … · N bước, chấm xanh nhấp nháy); bước 1–3 lăn thành "@agent xong · …" ở 35,25 / 35,5 / 35,75 | Breathe | Giữ | Progress 0 → 3/4 bước | Detent roll |
| 33 | 0:36,0–0:38,0 | 156,2–158,2 | 19.x | Bước 4 chạm policy "Ghi · cần duyệt": dòng "Chờ bạn duyệt 1 thay đổi", `ApprovalDialog` bật lên trên nền mờ ("Trợ lý tài chính xin bạn duyệt" · "Cập nhật Bảng công nợ" · "Khi bấm Duyệt" · NCC-014 · Trạng thái: Chưa khớp → Đã đối soát · Ghi chú: (trống) → Lệch 2,4 tr: phí chuyển khoản · Từ chối / Yêu cầu sửa / Duyệt). Con trỏ bấm **Duyệt** ở 37,5 | Push nhẹ | Reel: **"Bạn duyệt, / agent làm."** (36,0) | Rời vạch progress, **thành viền focus của nút Duyệt** | Cursor + press |
| 34 | 0:38,0–0:40,0 | 158,2–160,2 | 20.x | Dialog đóng; "Đã duyệt · Trưởng phòng"; tin cuối của agent kèm "Bảng công nợ" (bảng cách điệu, logo Google Sheets): ô NCC-014 lăn "Chưa khớp" → "Đã đối soát" ở 38,0, chữ xanh rồi về mực, viền chọn xanh + cờ "Công nợ"; bước 4 ✓; progress 4/4. 39,4 cột chữ khép | Push vào ô (house curve) + close | **"agent làm."** sáng xanh đúng 38,0 | Đáp vào góc ô vừa ghi | Accent = vừa xảy ra |
| 35 | 0:40,0–0:41,0 | 160,2–161,2 | 21.1–21.2 | Kéo lùi: workspace thành ô giữa của quilt workspace, mỗi ô một phòng ban (Vận hành, Nhân sự, Tài chính, Kinh doanh, CSKH, Mua hàng, Pháp chế, Marketing, IT…), lan ra như sóng | Log-zoom out + nghiêng | — | Ở tâm quilt | Quilt (`Act6End`) |
| 36 | 0:41,0–0:42,0 | 161,2–162,2 | 21.3–21.4 | Quilt mờ nét sau chữ | Drift | **"Một nền tảng. Mọi use case."** | Ở tâm | `RackFocus` |
| 37 | 0:42,0–0:42,5 | 162,2–162,7 | 22.1–22.2 | Quilt và câu refrain implode vào mảnh cung (lặp lại cuối act 1), rồi 4 nét gạch của chữ C bay vào từ 4 hướng, khóa quanh nó ở 42,0 / 42,125 / 42,25 / 42,375 (lặp lại cú drop); nền giấy, mark đúng logo-light | Punch mỗi nét | — | Tâm của mark | Implode + clamped springs |
| 38 | 0:42,5–0:44,5 | 162,7–164,7 | 22.2–23.2 | **Thẻ kết** | Dolly rất chậm | **cAI Workspace** · "Nền tảng agent cho doanh nghiệp." | Tích tắc ở 43,0 / 43,5 | Ticks cuối |
| 39 | 0:44,5–0:46,0 | 164,7–166,2 | 23.2–23.4 | Lockup rút về: tagline mờ, wordmark trượt vào sau mark, 4 nét gạch gập vào mảnh cung; mảnh cung về đúng chỗ của nó ở khung 1,0 s | Push rất chậm | — | Về vị trí mở đầu | Tuck + fold (`Act6End`) |
| 40 | 0:46,0–0:47,0 | 166,2–167,2 | đuôi | Mảnh cung một mình, khớp khung mở đầu; nhạc fade hết | Tĩnh | — | **Kết thúc** | — |

## Thẻ kết

- Nền giấy trắng. Mark cAI (4 nét mực `#171717` + mảnh cung `#2563eb`, đúng hình học `logo-light.svg`), bên phải là
  wordmark **cAI Workspace** (Inter semibold). Dưới lockup là tagline xám **"Nền tảng agent cho doanh nghiệp."**, cùng câu
  đã xuất hiện ở cú drop (bookend).
- Câu "Một nền tảng. Mọi use case." là refrain trên quilt ngay trước thẻ kết.
- Khóa ở 42,5 s, giữ đến 44,5 s, mảnh cung tích tắc ở 43,0 và 43,5. Sau đó lockup rút về mảnh cung, còn lại một mình đến 47,0.
- Không URL, không CTA.

## Cue chính (60 fps, frame tuyệt đối)

| Cue | Film (s) | Frame |
|---|---|---|
| Iris đáp / mảnh cung đứng yên | 0,5 / 1,0 | 30 / 60 |
| Mưa thẻ / dòng 1 / slam | 1,5 / 2,0 / 4,0 | 90 / 120 / 240 |
| Implode / khoảng lặng | 7,0 / 7,5 | 420 / 450 |
| **Drop**, 4 nét khóa | 8,0 – 8,5 | 480, 488 / 495 / 503 / 510 |
| Wordmark / tagline / iris mở | 8,75 / 9,0 / 11,0 | 525 / 540 / 660 |
| Template 1 / 2 / 3 / "Không sửa core." | 12 / 14 / 16 / 18 | 720 / 840 / 960 / 1080 |
| MCP tabletop / 7 connector đáp | 20,0 / 20,5–23,5 | 1200 / 1230–1410 (mỗi 30) |
| Cả đội sáng (crash) | 24,0 | 1440 |
| Bảng policy / 4 lần sửa ô | 26,0 / 27,0–28,5 | 1560 / 1620 / 1650 / 1680 / 1710 |
| Lưu / dòng 3 governance | 29,5 / 30,0 | 1770 / 1800 |
| Composer lift / gõ / click | 32,0 / 32,25–33,25 / 33,5 | 1920 / 1935–1995 / 2010 |
| Shutter → plan, thẻ bước | 34,0–34,75 | 2040 / 2055 / 2070 / 2085 |
| Chạy song song / bước 1–3 xong | 35,0 / 35,25–35,75 | 2100 / 2115 / 2130 / 2145 |
| ApprovalDialog / bấm Duyệt | 36,0 / 37,5 | 2160 / 2250 |
| Ô Bảng công nợ đổi | 38,0 | 2280 |
| Quilt (đổi mạnh nhất, song 160,2) | 40,0 | 2400 |
| Refrain | 41,0 | 2460 |
| Logo ráp lại (song 162,2) | 42,0–42,375 | 2520 / 2528 / 2535 / 2543 |
| Lockup / tích tắc | 42,5 / 43,0 / 43,5 | 2550 / 2580 / 2610 |
| Lockup rút / hết nội dung / hết phim | 44,5 / 46,0 / 47,0 | 2670 / 2760 / 2820 |

## Kỹ thuật mượn từ Tessel (MIT) và phần bỏ

- Port nguyên (ghi credit MIT trong comment code):
  - Easing `E`, `tw`/`prog`/`mix`, `hitPulse`, `SPR`/`spr`, `rand` tất định.
  - `RackFocus`, `Words`, `Cursor`, FontGate, đo chữ bằng DOM.
  - Pipeline motion blur: `blur.ts`, composition sub-frame, `measure-speed.py`, `accumulate.py`.
  - Backdrop đã dither (`make-backdrops.py`).
- Mượn theo từng act của Tessel:
  - Act1: iris, mưa tăng tốc, slam, implode, khoảng lặng.
  - Act2: spring khóa mảnh, punch, dolly, wordmark từ sau mark, logo thành sản phẩm.
  - Act3: command bar nhấc về ống kính, chữ accent về mực, click flood.
  - Act4: shutter thành vạch, tabletop, lift/arc/drop với bóng và chớp viền.
  - Act5: split ở mép sidebar, reel có detent.
  - Act6: pull-back quilt, lockup, khung cuối chỉ còn motif.
- Không dùng: pipeline soundtrack tổng hợp. Dùng bài Epidemic Sound: studio phát qua Remotion `<Audio trimBefore>`; bản
  xuất được mux bằng ffmpeg (đoạn song 120,2 s → 167,2 s, fade 2 s cuối, AAC 256 kb/s).

## Xem và render lại

- Xem: `cd video/launch && npx remotion studio`. Composition `Launch` là cả phim (có nhạc). Thư mục `Acts` chứa từng act
  để chỉnh riêng.
- Render bản cuối: `cd video/launch && CHUNK=120 scripts/render.sh out/cai-launch.mp4 blur` (khoảng 36 phút trên máy này;
  sau khi đổi chuyển động thêm `REMEASURE=1` để đo lại tốc độ). Bản nét không motion blur, nhanh hơn:
  `scripts/render.sh out/cai-launch-sharp.mp4 sharp`.
- Ảnh duyệt nhanh: `scripts/review.sh <Composition> "<frame,frame,…|a-b:step>" <tên>` ra contact sheet ở `out/review/`.
- Đổi câu mở đầu: sửa `INTRO.setup` và `INTRO.slam` trong `src/timeline.ts`. Câu slam tự co để vừa khung.

