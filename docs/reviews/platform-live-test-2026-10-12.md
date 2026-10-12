# Kiểm thử live nền tảng — 12/10/2026 (sau Spec 066)

Phạm vi chốt với người yêu cầu (buổi grilling 12/10): thử trên trình duyệt như người dùng demo, model thật, stack
`npm run dev:all` trên DB local `cai_try` (migration head 0064). Thứ tự: Spec 066 → UI chat hôm nay → Spec 065 (ticket +
trợ lý quản trị) → Spec 063/064 → quét core. Gặp lỗi thì tìm + sửa + báo (code/cấu hình/Template, không đổi dữ liệu);
effect ra ngoài (Gmail/Calendar/Telegram) dừng ở thẻ duyệt; effect nội bộ (template_update, routine) được duyệt rồi hoàn
tác. Sửa lỗi giao subagent theo đợt, làm thẳng trên main, chưa commit.

Mọi số liệu trong tài liệu là dữ liệu demo tổng hợp. Câu trả lời của model thật không tất định: mỗi kịch bản chạy một
lần (kịch bản kế hoạch chạy thêm ở chế độ "Duyệt kế hoạch"); lỗi được chạy lại một lần sau khi sửa.

## 1. Kết quả theo kịch bản

### Spec 066 — ngữ cảnh việc giao, tiếp nối, nhắn vào luồng

| Kịch bản | Kết quả | Ghi chú |
|---|---|---|
| AC 1 — việc A02 không liên quan → ngữ cảnh sạch, luồng mới | Đạt | `reference_assignment_ids` rỗng |
| AC 2 — "Làm tiếp việc vừa rồi nhưng thêm KV02" → `continue_task` | Đạt | việc mới trỏ việc cũ, `thread_root_id` = việc đầu; khung luồng hiện cả chuỗi với vạch "tiếp nối" + nhãn "tiếp nối việc trước" |
| AC 3 — phòng, requester khác | Không thử live được | trong người demo chỉ quản lý chạy được A01; có test integration |
| AC 4 — `@A01 bảo A02 …` khi A02 đang chạy | Đạt (lần 3) | 2 lần đầu chỉ dẫn tới sau khi A02 đã vào lượt cuối (task_join mất ~4 s) → A01 tự áp chỉ dẫn vào câu trả lời (chấp nhận được). Việc dài: dòng vết "Nhắn @A02: …", luồng hiện "A01 → @A02 · điều hướng", A02 thu hẹp phạm vi đúng |
| Quan sát | — | A01 cũng tiếp nối chuỗi cho một phân tích mới (D01–D16) cùng chủ đề: hợp lý nhưng hơi "hăng" |

### UI chat (thay đổi 12/10)

| Kịch bản | Kết quả |
|---|---|
| Chế độ Tự động: nhóm vết thu gọn, câu tiến độ chữ thường, thẻ kế hoạch không còn dòng "Lập kế hoạch n bước", thẻ bước (bước tự làm không ghi người làm), dòng kết quả không ✓, câu trả lời | Đạt |
| Chế độ "Duyệt kế hoạch": kế hoạch chờ duyệt không có thẻ bước | Đạt |
| Từ chối kèm lý do → kế hoạch mới; bản bị từ chối còn một dòng, không thẻ | Đạt |
| Sửa (đổi tên bước) → Lưu và duyệt → thẻ theo bản sửa, "Duyệt bởi … (đã sửa)"; form sửa không còn phạm vi/giả định | Đạt |

### Spec 065 — ticket + trợ lý quản trị

| Kịch bản | Kết quả |
|---|---|
| Quản lý → A01 "báo admin" → bản nháp kèm trích đoạn → "ok" → T-1; chuông admin "T-1 mới" | Đạt |
| Admin → Admin assistant "Xem T-1": đọc skill/ticket/cấu hình, khuyên **không** sửa Template (thiếu dữ liệu, không phải cấu hình), soạn phản hồi | Đạt (phán đoán tốt) |
| `template_update` ở chế độ Tự động → vẫn "Cần bạn duyệt" | Đạt |
| Duyệt → Template v48, bình luận tự động "Đã xử lý ở Template v48", `ticket.updated` tới người gửi | Đạt |
| Quản lý hỏi "T-1 sao rồi?" | Đạt (A01 trích bình luận tự động làm "phản hồi mới nhất" thay vì bình luận thực chất của trợ lý) |

### Spec 063/064

| Kịch bản | Kết quả |
|---|---|
| "Xuất file Word…" → skill creating-docx, A02 lấy số liệu, chạy code sandbox, `files_save`, thẻ tải xuống dưới câu trả lời | Đạt |
| Routine "7h thứ 2–6" → thẻ duyệt → lưu `weekdays {1..5}`, 07:00 Asia/Ho_Chi_Minh | Đạt |
| Chạy tay routine → chỉ có thông báo `agent.message` (notify), không có thông báo thành công tự động | Đạt |
| "Ghi nhớ: luôn trả lời dạng bảng" → `/memories/user/*` của quản lý | Đạt |
| Hội thoại mới áp sở thích đó | Không đạt — hành vi model (F15) |
| Cách ly memory giữa người dùng | Không thử live được (không có người thứ hai chạy A01); có test integration |

### Quét core (một phần)

| Kịch bản | Kết quả |
|---|---|
| Trang quản trị: Tổng quan, Template, Trace | Đạt |
| Phòng: gõ "@A01 …" (không chọn từ menu) | Đạt sau sửa F16 (tạo việc #4) |
| Dừng việc con (Stop → "Xác nhận dừng") | Một phần: cờ dừng được đặt, nhưng A02 đang ở lượt cuối nên vẫn hoàn tất; chưa xác nhận được việc bị cắt ngang |
| Phòng `#n`, điều hướng qua khung soạn, phòng nhiều người | Chưa làm (giới hạn công cụ trình duyệt với menu @ và thời gian) |

## 2. Phát hiện và xử lý

| # | Phát hiện | Mức | Xử lý |
|---|---|---|---|
| F1 | Câu trả lời cuối hiện hai lần khi đang xem (bản nháp stream không bị bỏ; còn hiện lại ở cuối khi request sau bắt đầu) | Cao (dễ thấy) | Sửa — kiểm lại live đạt |
| F2 | "Gõ chữ bị mất" | — | Rút lại: lỗi của công cụ tự động trình duyệt (ô input chèn thử cũng không nhận phím) |
| F3 | Thẻ ghim "#n ✓ Xong" của request `task_join` không bao giờ ẩn | Thấp | Sửa (hẹn giờ ẩn 4 s không bị hủy; request chỉ nối vào việc khác không có thẻ ghim) |
| F4 | Vết/câu tiến độ trong luồng lộ tên tool và tham số thô ("Gọi drive_search raw__geo · 10", "Đang gọi sheets_describe.") | Trung bình | Sửa — kiểm lại live: "Tra cứu: Tìm file trên Drive" |
| F5 | Thẻ kế hoạch hiện trễ ~13 s rồi "nhảy" lên | Trung bình | Sửa (lưu kế hoạch ngay khi áp dụng) — kiểm lại live: 4 s |
| F6 | Câu model viết cùng `plan_update` nằm sau thẻ kế hoạch | Thấp | Sửa ở đợt 3: thứ tự ghi đã đúng, nhưng đồng hồ của container Postgres (Docker/WSL2) chạy nhanh ~10% rồi bị kéo lùi 1,7–2,5 s, nên thời điểm không đơn điệu. `created_at` của kế hoạch nay không sớm hơn câu tiến độ cùng lượt + 1 ms — kiểm lại live đạt. Hệ quả rộng hơn: các mục khác trong dòng thời gian (sắp theo thời điểm) vẫn có thể đảo khi đồng hồ lùi; muốn hết hẳn phải sắp theo số thứ tự |
| F7 | Thẻ diff `template_update` hiện cả khối viết lại cho một câu thêm (model ngắt dòng lại) | Trung bình | Sửa (giữ ngắt dòng cũ ở phần chữ không đổi); có unit test, chưa thử lại live để khỏi tạo thêm version |
| F8 | Phần Spec 058 còn lộ sau khi ẩn UI: thông báo chuông, mục "Work", số "Change requests pending" | Thấp | Sửa (ẩn theo cờ `TEMPLATE_CHANGE_REQUESTS_UI`) — kiểm lại live đạt |
| F9 | Admin không có mục "Agents & conversations"; "Assign to" mặc định A01 | Thấp/Trung bình | Sửa (`GET /agents` thêm `can_execute`; sidebar liệt kê agent người xem chạy được) — kiểm lại live đạt |
| F11 | Dòng vết lộ id file "Lưu file rf_… vào hội thoại" | Thấp | Sửa (dùng tên file) |
| F12 | Thẻ duyệt routine hiện trường thô (enabled/weekdays/task_content) | Thấp | Sửa |
| F13 | Lỗi đã tự phục hồi tô đỏ cả nhóm vết (memory 3 lần, lần 2 lỗi) | Thấp | Sửa (nhóm hiện ⚠ khi lần gọi sau cùng tool thành công; dòng lỗi giữ ✕) |
| F14 | `memory`/`skill_load` lưu `args_preview` rỗng, `result_chars` 0 | Thấp | Sửa (lệnh + đường dẫn + số ký tự, không nội dung) |
| F15 | Sở thích "trả lời dạng bảng" không được áp ở hội thoại mới | Trung bình | Không phải lỗi code: chỉ mục memory của người dùng có trong prompt (test integration mới xác nhận); model không theo. Muốn chắc chắn cần chỉnh nội dung Template (hướng dẫn A01 / skill `remembering`) |
| F16 | Trong phòng, gõ "@A01 …" không chọn từ menu → thành tin chat giữa người, không báo | Trung bình | Sửa (nhận `agent_id` hoặc từ đầu của tên khi duy nhất) — kiểm lại live đạt |
| F17 | Routine A05 hỏi "giao cho ai" (admin và quản lý cùng giữ role `quan-ly-doi-xe`) — test baseline đỏ | Trung bình | Sửa: bỏ `quan-ly-doi-xe` khỏi user-fleet-admin. **Hệ quả:** admin không còn là thành viên phòng "Điều hành đội xe" (phòng định nghĩa theo role) |
| — | Nhãn "Approved for you" ở chế độ Tự động không đúng sự thật (kế hoạch không qua ai duyệt) | — | Chờ người yêu cầu chọn câu chữ |
| — | A01 trích bình luận tự động thay vì bình luận thực chất khi báo trạng thái ticket | Thấp | Ghi nhận (hành vi model / skill) |
| — | Vạch "Tin mới" chen giữa một lượt của A01 (dòng vết trên, câu trả lời dưới) | Thấp | Ghi nhận, chưa sửa |
| F18 | Nhãn `knowledge_read` lộ mã mục tài liệu ("Đọc mục tài liệu gsm-quy-dinh-chung#4") | Thấp | Ghi nhận, chưa sửa (thấy sau đợt 3) |

## 3. Thay đổi đã làm trong đợt kiểm thử (chưa commit)

| Đợt | File | Thay đổi | Lý do |
|---|---|---|---|
| 1 | `apps/web/src/api/useAnswerDrafts.ts` (+ test) | Mỗi delta giữ ảnh chụp lịch sử lúc tới; flush sau 250 ms nếu không có frame; ẩn bản nháp khi đã có tin kết quả của run hoặc run đã xong | F1 |
| 1 | `ConversationView.tsx`, `PinnedTasks.tsx` (+ test) | Hẹn giờ ẩn thẻ ghim giữ trong ref; request `joined` không có thẻ ghim | F3 |
| 1 | `backend/harness/runtime/progress.py`, `messages.py`, `graphs.py`; web `turnSummary.ts`, `TurnTrace.tsx`, `liveStatus.ts`, `RunTimeline.tsx`, i18n (+ test) | Nhãn tool connector = loại việc + tên đọc được từ danh mục nguồn của Template; web thay nhãn thô cũ | F4 |
| 2 | `harness/runtime/ports.py`, `persistence/plans.py`, `graphs.py`, `runner.py` (+ test) | Lưu kế hoạch ngay khi áp dụng (Tự động / sửa chữ); `created_at` theo đồng hồ DB | F5, F6 (một phần) |
| 2 | `task_services/template_update.py` (+ test) | Giữ ngắt dòng cũ ở phần chữ không đổi; diff/duyệt/áp trên cùng nội dung đã chuẩn hóa | F7 |
| 2 | `App.tsx`, `AdminView.tsx` (+ test) | Ẩn thông báo/số đếm Spec 058 theo cờ | F8 |
| 2 | `api/schemas/configuration.py`, `task_services/agent_configuration.py`, `contracts/openapi.json`, `schema.d.ts`, `useDirectory.ts`, `Sidebar.tsx` (+ test) | `can_execute` theo agent; sidebar + agent mặc định theo quyền người xem | F9 |
| 2 | `conversation_files.py`, `graphs.py`, `progress.py` (+ test) | Nhãn dùng tên file, không id | F11 |
| 2 | `ApprovalDialog.tsx` (+ test) | Bỏ trường thô của thẻ routine | F12 |
| 2 | `TurnTrace.tsx`, `docs/specs/062-…md` (+ test) | Luật dấu của nhóm khi lỗi đã phục hồi | F13 |
| 2 | `harness/runtime/activity.py` (+ test) | `args_preview` cho memory/skill_load; `result_chars` từ `limitations` | F14 |
| 2 | test integration mới | Chỉ mục memory người dùng tới run gốc mới của chính họ | F15 (xác nhận) |
| 2 | `MentionPicker.tsx` (+ test) | Nhận "@<agent_id>" hoặc từ đầu tên duy nhất | F16 |
| 3 | `backend/persistence/plans.py`, `harness/runtime/ports.py`, `graphs.py`, `tests/integration/test_plan_and_execute_flow.py` | `PgPlanPort.now(run_id, step_no)` = GREATEST(clock_timestamp(), thời điểm câu tiến độ cùng lượt + 1 ms); sửa test đợt 2 thiếu lọc run | F6 |
| 2 | `configs/environments/local/people-green-sm.yaml`, `test_green_sm_template.py`, `docs/guides/onboarding-tester.md`, `templates/green_sm_fleet/eval/README.md` | Bỏ `quan-ly-doi-xe` khỏi admin; test chặn role người nhận có hai người giữ | F17 |

Kiểm chứng của các đợt (subagent báo): đợt 1 — vitest 602, build, test:api 2129; đợt 2 — vitest 606, build, test:api
2132 (1 test thời gian `test_langsmith_tracing` lỗi khi chạy song song, chạy lại riêng đạt), `test_green_sm_flow` (gồm
A05) đạt; đợt 3 — test:api 2133, vitest 606, build. test:db đầy đủ và E2E chưa chạy lại sau các đợt sửa. Worker được khởi
động lại sau mỗi đợt có thay đổi backend (worker không tự nạp lại code).

## 4. Còn mở

1. F18 — nhãn đọc mục tài liệu lộ mã mục.
2. "Approved for you" ở chế độ Tự động — cần chọn câu chữ.
3. F15 — sở thích người dùng chưa được model tuân theo; muốn chắc phải chỉnh nội dung Template.
4. Chưa kiểm: Dừng cắt ngang việc đang chạy, phòng nhiều người, `#n` qua khung soạn, cách ly memory giữa hai người.
5. Vạch "Tin mới" chen giữa một lượt.
6. test:db đầy đủ + E2E sau các đợt sửa.

## 5. Dữ liệu tạo trong `cai_try` và dọn dẹp

| Bản ghi | Trạng thái |
|---|---|
| Hội thoại `conv_a656…`, `conv_98e3…`, `conv_5fc9…`, `conv_4917…` (admin ↔ trợ lý), `conv_e37c…` (routine chạy tay), tin trong phòng "Điều hành đội xe" | Còn — xóa bằng `npm run dev:clear-chats -- --org org-green-sm --yes` nếu muốn |
| Ticket T-1 + 2 bình luận | Còn |
| Template v48 (trợ lý thêm một câu vào A01) | Đã hoàn tác: seed lại từ repo → v49 (digest trùng bản seed trước); khởi động lại `dev:all` tạo thêm v50 do file người thay đổi (F17) |
| Routine `routine_af333e76…` (07:00 thứ 2–6) | Đã tắt (`enabled = false`); API chưa có route xóa |
| Memory `/memories/user/so-thich-trinh-bay.md`, `/memories/user/MEMORY.md` (quản lý, A01) | Còn |
| File Word, CSV, PNG lưu trong hội thoại | Còn (theo hội thoại) |
| Chế độ duyệt của quản lý | Đã trả về "Tự động" |
