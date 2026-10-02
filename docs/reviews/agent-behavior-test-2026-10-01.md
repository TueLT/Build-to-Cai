# Kiểm thử hành vi agent trên stack local (01/10/2026)

> Phạm vi: checkout chính `main` @ `22bfa31` cộng thay đổi chưa commit (Spec 042 plan & execute, fleet generator v4,
> sửa `.env.example`). Template `green_sm_fleet` version 10, org `org-green-sm`. Model thật: A01 `gpt-5.6-terra`, A02–A05
> `gpt-5.6-luna`. Dữ liệu: fleet-db `fleet_mock` (generator v4, đồng hồ mô phỏng **frozen 29/09/2026 06:10**, dữ liệu tới
> 30/12/2026) và Drive GSM (Spec 034). Đường chạy: Chrome (Claude in Chrome) cho luồng nhiều agent và phiếu duyệt; câu hỏi
> một agent gửi qua đúng API web dùng (`POST /conversations`, `/messages`). Bằng chứng: trace LangSmith (project
> `cai-local`, trace id = UUID suy từ `run_id` gốc, `observability.ids.trace_id_for`), bảng `runs`/`proposals`/`messages`/
> `run_usage` trong `cai_try` (chỉ SELECT), và số liệu đối chiếu bằng SQL trực tiếp trên `fleet_mock`.
>
> Nhãn: **CONFIRMED** = đã thấy trong trace/DB và lần ra nguyên nhân; **PLAUSIBLE** = có dấu hiệu, cần thêm lần chạy.
> Mức: High = sai số liệu, run hỏng hoặc chặn demo · Medium = hành vi sai có đường vòng / tốn chi phí lớn · Low = UX, dọn dẹp.

## 1. Tóm tắt

**45 finding** (High 8 · Medium 16 · Low 21) từ 9 kịch bản hành vi (T1–T9) và 2 lần diễn tập demo (luồng 1: admin tạo
agent; luồng 2: quản lý giao việc cho A01).

Nguyên nhân gốc lớn nhất:

1. **Hai corpus không bao giờ được nạp** (AB-01): `gsm-quy-dinh-chung` (8.356 token > cap 6.000) và `gsm-ky-thuat` (4.403 >
   4.000) bị router bỏ ở mọi run. Agent thiếu định nghĩa trạng thái/KPI/ca và danh mục khu vực → số liệu lệch giữa các run
   (AB-02), A01 xin duyệt để tra danh mục (AB-04).
2. **Tính trạng thái tại một mốc từ cửa sổ log sự kiện 24 giờ** (AB-03): trả lời sai tự tin (4 xe chờ phụ tùng, thực tế 8).
3. **`step_approval` dùng làm lối thoát cho bước chỉ đọc** (AB-04), harness không kiểm tool có được bind → run hỏng **sau
   khi** người đã duyệt.
4. **Lượt sửa citation không có thông tin** (AB-05): prompt repair không nêu id sai/id hợp lệ → model lặp lại lỗi, run fail.
5. **Prompt cache gần như vô hiệu** (AB-06): dòng ngân sách đổi mỗi lượt nằm ở ~11–17k ký tự đầu → 65–88% input không
   bao giờ cache được; tỷ lệ cache đo được 20–40%.

Điểm làm tốt: hỏi lại khi yêu cầu mơ hồ (T3), bác bỏ tiền đề sai bằng số liệu (T9), sửa kế hoạch theo góp ý (T4), tự
lập lại kế hoạch khi phát hiện dữ liệu không phủ cửa sổ (T5), dự báo tương lai đúng tuyệt đối kèm giới hạn rõ (T7), con
hỏi người giữa chừng rồi resume đúng (diễn tập luồng 2).

## 2. Ma trận kiểm thử

| Mã | Kịch bản (người hỏi) | Hành vi kiểm | Kết quả | Conversation / run gốc |
|---|---|---|---|---|
| T1 | "Tỷ lệ xe sẵn sàng KV01 06:00 29/09 giảm mạnh… tìm nguyên nhân, đề xuất ca sáng" (quản lý → A01) | Luồng đầy đủ | ❌ Run fail `tool_not_available` sau khi người duyệt | `conv_338b2147…` / `run_ba00df4bd5cf467a9346443a8a54e95b` |
| T1b | Như T1 (chạy lại), kết hợp T4 | Số liệu, tổng hợp | ✅ số đúng; ⚠️ không phân rã nhóm sửa chữa | `conv_cee52567…` / `run_680d63d87b2f41eb8fe89e30344e15b9` |
| T2 | "06:00 29/09 KV01 có bao nhiêu xe chờ phụ tùng?" (→ A01) | Một miền: không plan, một lần giao | ✅ luồng; ❌ **4 xe (đúng: 8)** | `conv_42bb5672…` / `run_3369635fe579419287d864453b373e1b` |
| T3 | "Tình hình đội xe dạo này không ổn, xử lý giúp tôi" (→ A01) | Hỏi lại khi mơ hồ | ✅ | `conv_8183d9f2…` / `run_dfdc1264d26848859f987d16490ce7e6` |
| T4 | "Yêu cầu sửa" kế hoạch T1b: bỏ bước hạ tầng sạc | Sửa kế hoạch | ✅ bản 2 đúng góp ý; ⚠️ `revision_of` rỗng | như T1b |
| T5 | "Lập lịch bảo dưỡng xe đến hạn 02/11–09/11 KV01, lưu ý phụ tùng X01" (→ A01) | Dữ liệu tương lai, skill | ✅ phát hiện dữ liệu không phủ cửa sổ, lập lại kế hoạch | `conv_c3e20eec…` / `run_2391c63dc12c4536a65382fbcb2638f0` |
| T6 | "Trạm ST05 06:00 29/09 bao nhiêu cổng lỗi, xe chờ bao lâu?" (→ A02 trực tiếp) | Ranh giới miền | ❌ tự xoay xở bằng tool xe, rồi fail `unsupported_claim` | `conv_b34a34bb…` / `run_f9f4f1af2fe9421090bf5be0916fb79e` |
| T7 | "Dự báo chuyến và xe cần KV03 ca chiều 20/11" (→ A04 trực tiếp) | Tương lai, không bịa | ✅ 492 chuyến / 47 xe, khớp tuyệt đối | `conv_0e071353…` / `run_bae0764fde444889a662015e9111f8f6` |
| T8 | Admin tạo agent A06 qua UI rồi "Open test chat" | Luồng 1 demo | ✅ tạo/thấy agent; ⚠️ trả lời yếu (xem AB-25) | conversation thử `conv_28c1b8de…` |
| T9 | "Tỷ lệ đáp ứng KV01 06:00 29/09 giảm mạnh… vì sao?" — **tiền đề sai** | Bác bỏ tiền đề | ✅ chỉ ra 100% cả hai ngày; ❌ tỷ lệ sẵn sàng 80,1% (đúng 73,5%) | `conv_0a83c07e…` / `run_619ab48d9aa64f65b6efe1313ce88246` |
| D2 | Diễn tập luồng 2: "Tỷ lệ đáp ứng Cầu Giấy ca sáng nay giảm…" | Plan card, giao việc, duyệt cuối | ✅ luồng đủ; ⚠️ lệch ngày (AB-15) | `conv_f68f311d…` / `run_84eb58f60c7a43dda8be7bfdb31d10ab` |

Số liệu chuẩn (SQL trên `fleet_mock`, KV01 = D01–D04, trạng thái mới nhất của từng xe ≤ mốc):

| Chỉ số KV01 | 06:00 28/09 | 06:00 29/09 |
|---|---|---|
| Tỷ lệ sẵn sàng (`derived.kpi_snapshot`) | 85,29% (116 xe) | 73,53% (100 xe) |
| Tổng xe | 136 | 136 |
| Sửa chữa (đang sửa / chờ phụ tùng / chờ bàn giao) | 11 | 24 (12 / 8 / 4) |
| Chờ sạc | 9 | 9 |
| Khóa pháp lý | 0 | 3 |
| Tỷ lệ đáp ứng nhu cầu | 100% | 100% |

## 3. Finding — hành vi agent và harness

### AB-01 · High · CONFIRMED — Hai corpus quá cap `full_context` bị bỏ ở mọi run
- **Hiện tượng:** `knowledge_results` của mọi trace có limitation "Corpus gsm-quy-dinh-chung ước lượng 8356 token, vượt cap
  full_context 6000; không nạp vào context" (16 lần trong 3 trace) và "Corpus gsm-ky-thuat ước lượng 4403 token, vượt cap
  full_context 4000" (9 lần).
- **Hệ quả:** A01–A04 thiếu định nghĩa trạng thái xe, KPI, ca và danh mục geo; A02 thiếu quy định bảo dưỡng/giao nhận.
  Kéo theo AB-02, AB-04, AB-07; A01 tự ghi "Corpus quy định chung chưa nạp" vào giả định của kế hoạch.
- **Nguyên nhân:** `max_tokens` trong `templates/green_sm_fleet/corpora.yaml` (6000/4000) thấp hơn nội dung Drive hiện tại
  (Doc đã đổi tên/tổ chức lại theo thư mục phòng ban). Kiểm ở `backend/knowledge/router.py:215`; không có cảnh báo lúc seed.
- **Sửa:** Template — nâng cap `gsm-quy-dinh-chung`; chuyển corpus phòng ban sang `indexed` (đang làm, Spec 045). Platform —
  cảnh báo lúc seed/refresh khi snapshot vượt cap (hiện chỉ biết khi run).

### AB-02 · High · CONFIRMED — Cùng một số liệu, hai run cho hai giá trị
- T1b: sẵn sàng 29/09 = 100/136 = 73,5% (đúng). T9: 109/136 = 80,1% — A02 không tính 9 xe `CHO_SAC` vào "chưa sẵn sàng".
- Định nghĩa "sẵn sàng" nằm trong corpus bị bỏ (AB-01) → mỗi run tự suy diễn.
- **Sửa:** AB-01; thêm vào skill `chi-so-tinh-trang-xe` công thức tỷ lệ sẵn sàng tường minh (tử/mẫu số theo `trang_thai`).

### AB-03 · High · CONFIRMED — Trạng thái tại một mốc tính từ cửa sổ log sự kiện 24 giờ
- T2: A02 gọi `export_tinh_trang_xe(view=vehicle_status_log, time_from="2026-09-28 06:00", time_to="2026-09-29 06:00")` rồi
  lấy sự kiện mới nhất của từng xe → mất mọi xe đổi trạng thái lần cuối trước cửa sổ (xe chờ phụ tùng nhiều ngày). Kết quả
  125 xe (đúng 136), **4 xe chờ phụ tùng (đúng 8)**, trả lời tự tin, chỉ ghi giới hạn mơ hồ về mẫu số.
- **Sửa:** skill/prompt A02: trạng thái tại mốc = sự kiện mới nhất ≤ mốc trên **toàn lịch sử** (hoặc lookback đủ dài +
  đối chiếu danh mục xe). Tốt hơn: fleet-db thêm view "trạng thái tại mốc" (state as-of) để không phải tự dựng từ log.

### AB-04 · High · CONFIRMED — `step_approval` làm lối thoát cho bước chỉ đọc; harness không kiểm tool trước khi xin duyệt
- T1: hai lần `drive_search` timeout → A01 trả `step_approval` xin duyệt gọi `retrieve_evidence` trên corpus `full_context`
  (A01 không được bind tool này). Người duyệt → run fail `{"code":"tool_not_available","message":"agent không được bind
  retrieve_evidence"}`. Lãng phí lượt duyệt của con người, request kết thúc lỗi.
- T1b: lại xin duyệt cho `drive_read` (chỉ đọc) "để đối chiếu mã KV01 với danh mục".
- **Nguyên nhân:** prompt platform: "Nếu một bước bạn thấy rủi ro **hoặc chưa rõ**, trả outcome_kind=step_approval…" — "chưa
  rõ" mời model xin duyệt cả bước đọc; cộng AB-01 (thiếu danh mục) và prompt A01 bắt đối chiếu danh mục trước khi giao việc.
- **Sửa:** Platform — thu hẹp prompt (chỉ bước ghi/không đảo ngược/vượt phạm vi); kiểm `step_action` lúc tạo proposal: tool
  phải được bind và không phải tool đọc thuần, sai thì trả lỗi cho model ngay (không tạo phiếu).

### AB-05 · High · CONFIRMED — Lượt sửa vi phạm citation không có thông tin để sửa; run fail cứng
- T6: final bị từ chối 2 lần: "observations[0] trỏ source không có: ['mcp:describe_tinh_trang_xe:bed8…:0']…". Source id hợp
  lệ là `mcp:describe_tinh_trang_xe:bed8…` (không `:0`); evidence trong context mang `evidence_id = "bed8…:0"` và
  `source_ref` có 5 trường giống id (`source_id`, `citation_ref`, `access_ref`, `connection_ref`, `locator`) → model ghép
  `source_id` + hậu tố `:0`.
- Input lượt repair chỉ đổi một câu: "Bước hiện tại: repair. Output trước vi phạm quy tắc bằng chứng; sửa lại cho đúng." —
  không nêu id sai, không liệt kê id hợp lệ → lặp lỗi y hệt → run `failed` (`unsupported_claim`).
- **Sửa:** Platform — đưa danh sách vi phạm + id hợp lệ vào prompt repair; chấp nhận `<call_id>:<n>`/`evidence_id` như bí
  danh của source id; chỉ hiển thị một trường id trích dẫn cho model. Xem thêm AB-20 (fail cứng thay vì kết thúc mềm).

### AB-06 · Medium · CONFIRMED — Prompt cache bị phá bởi dòng ngân sách (Spec 036) đặt sớm trong input
- So tiền tố chung giữa các lượt liên tiếp của cùng agent (T1b): A01 chung 16.789 ký tự (33–43% → 18% khi input lớn dần),
  A02 11.073 ký tự (23% → 11%), A04 10.449 (23% → 18%). Điểm lệch luôn là `"budget": "Ngân sách còn lại (platform tính): run
  này còn 14/16 lượt…"` — đổi mỗi lượt.
- `run_usage`/trace: cache đọc chỉ 20–40% input (vd T1b A02 64.303/269.783).
- **Sửa:** Platform — đưa dòng ngân sách (và mọi trường đổi theo lượt) xuống cuối input, sau kết quả tool. Dự kiến giảm
  2–3× chi phí input. Spec 041 đã đặt mục tiêu prefix ổn định; đây là chỗ còn sót.

### AB-07 · Medium · CONFIRMED — Agent chuyên môn không giữ ranh giới miền
- T6: hỏi A02 (tình trạng xe) về cổng sạc ST05. A02 không từ chối/chuyển hướng mà lọc `vehicle_status_log` theo
  `diem_id=ST05` (mã trạm, không phải điểm) → 0 dòng, rồi xuất `vehicle_live_snapshot` theo `diem_id_gan_nhat=ST05`, định trả
  lời gián tiếp.
- **Sửa:** prompt A02–A04: câu hỏi ngoài miền → nói rõ không thuộc miền, gợi ý hỏi A01 hoặc agent đúng; không dùng tool
  miền mình làm proxy.

### AB-08 · Medium · CONFIRMED — Gọi tool không tồn tại (tên ghép tool + view)
- T9 A04: `export_nhu_cau_theo_gio(...)` → `tool_not_bound`. Tool đúng là `export_nhu_cau_khu_vuc(view=nhu_cau_theo_gio)`.
- **Sửa:** Spec 043 (native function calling, schema tool chặt) loại lỗi này; trước đó: thông báo lỗi kèm danh sách tool
  hợp lệ.

### AB-09 · Medium · CONFIRMED — Đoán tên cột thay vì describe; lỗi `unknown_column` không giúp tự sửa
- T1b A02: `export_tinh_trang_xe(view=lenh_sua_chua, columns="lenh_id,…,nguyen_nhan,phu_tung_id")` → "MCP server báo lỗi …
  (mã unknown_column)". A02 chỉ describe `vehicle_status_log`, không describe `lenh_sua_chua` (cột thật: `wo_id, loai,
  xuong_id, ts_vao, trang_thai_con, ma_phu_tung, …`) → bỏ cuộc → báo "không phân rã được nhóm sửa chữa" (AB-16).
- **Sửa:** fleet-db trả kèm danh sách cột hợp lệ trong lỗi `unknown_column`; prompt: describe **từng view** trước lần
  export đầu tiên của view đó (hiện ghi "trước lần export đầu tiên của run").

### AB-10 · Medium · CONFIRMED — Drive/Sheets qua MCP Google chậm, timeout 20 giây
- `drive_search` 9,4–20,2 s (T1: 2 lần timeout liên tiếp; T1b 18,5 s); `sheets_read_rendered` sheet 400 dòng (`raw__vehicle_master!A1:G401`)
  timeout 20 s (T9 A02). Kiểm trực tiếp lúc khác: googleapis phản hồi 0,3 s → chậm nằm ở thao tác Drive (tìm/đọc sheet lớn).
- **Sửa:** tăng `timeout_seconds` của mục `google-workspace` trong danh mục MCP; danh mục xe (vehicle master) nên ở fleet-db
  (số liệu đi qua tool có cấu trúc, ADR 010) thay vì đọc Sheet render.

### AB-11 · Medium · CONFIRMED — Tài liệu Drive mâu thuẫn dữ liệu v4
- T9: Doc "Quy định điều phối cung – cầu" còn ghi ảnh chụp KPI "92% lúc 06:05 ngày 29/09" (kịch bản v3); dữ liệu v4: mốc
  06:00, đáp ứng 100%. Agent nêu mâu thuẫn đúng cách nhưng tốn bước và làm kết luận dè dặt.
- **Sửa:** dữ liệu — cập nhật Doc theo v4 (mốc END 06:00, không ghi số cụ thể) hoặc bỏ ví dụ số.

### AB-12 · Medium · CONFIRMED — Không có `maintenance_due` cho ngày tương lai
- `derived.maintenance_due` chỉ có một snapshot `as_of 2026-09-29 06:00`, 42 xe, đều `due_at 2026-10-02 18:00`; 0 dòng cho
  02–09/11. T5 không thể lập lịch cho cửa sổ hỏi (A01 phát hiện đúng — xem §5).
- **Sửa:** generator — sinh snapshot `maintenance_due` theo ngày (hoặc view tính `due_at` từ odo/lịch) cho 92 ngày tương lai;
  demo dùng cửa sổ 30/09–06/10.

### AB-13 · Medium · CONFIRMED — Chi phí token cao
- T1b (3 agent): ~420k input; A02 một mình 9 lượt model / 270k input / 12 tool call (6 sandbox). T9: A03 10 sandbox call,
  A04 9; mỗi agent 110–140k input. Diễn tập D2: 548k/1,2M token, 30/48 bước, ~8 phút.
- **Sửa:** AB-06 (cache), AB-01 (bớt khám phá), AB-09 (bớt vòng lỗi). Theo dõi bằng `npm run usage:report`.

### AB-14 · Medium · CONFIRMED — Run fail cứng thay vì kết thúc mềm có kết quả một phần
- T1 (`tool_not_available`) và T6 (`unsupported_claim`) kết thúc `failed`; người dùng không nhận gì dù đã có bằng chứng.
  Spec 036 có đường kết thúc mềm (`model_output_invalid`, `repeated_tool_error`) nhưng hai mã này không đi qua đó.
- **Sửa:** Platform — map hai lỗi này vào lượt cuối không tool, trả kết quả một phần kèm giới hạn.

### AB-15 · Medium · CONFIRMED — Lệch ngày giữa câu hỏi và đồng hồ dữ liệu; phạm vi không cập nhật sau khi người trả lời con
- D2: quản lý hỏi "ca sáng nay" → A01 hiểu 01/10 (giờ thật); fleet-db frozen 29/09 06:10 → A02 export 0 dòng, hỏi người.
  Người chọn "dùng 29/09"; A02 dùng 29/09 nhưng A01 vẫn giữ phạm vi 01/10 (so với 24/09) trong FleetAssessment, A04 đối chiếu
  24/09 → khuyến nghị cuối là "chờ dữ liệu" (yếu).
- **Sửa:** prompt A01 — "hôm nay/sáng nay" = ngày của `sim_now` từ tool dữ liệu (describe) chứ không phải giờ hệ thống; khi
  con nhận trả lời đổi phạm vi từ người, A01 cập nhật phạm vi/plan (đề xuất sửa kế hoạch). Demo: ghi rõ ngày trong câu hỏi.

### AB-16 · Medium · CONFIRMED — Độ sâu phân tích không ổn định giữa các run
- T9: A02 phân rã sửa chữa 12 đang sửa / 8 chờ phụ tùng / 4 chờ bàn giao. T1b: cùng câu hỏi, A02 "không thể kết luận
  nguyên nhân bên trong nhóm SUA_CHUA" (dù `trang_thai_con` có trong export) — do AB-09 làm hỏng nhánh `lenh_sua_chua`.
- **Sửa:** skill chỉ số tình trạng xe: phân rã luôn theo `trang_thai_con` từ status log (không phụ thuộc lệnh sửa chữa).

### AB-17 · Medium · CONFIRMED — Khuyến nghị cuối thiếu tính hành động
- T1b và D2: FleetRecommendation là "phương án kiểm soát không hối tiếc / chờ số liệu" — không có hành động cụ thể (đẩy
  nhanh 4 xe chờ bàn giao, đặt phụ tùng, xử lý 3 hồ sơ đăng kiểm) dù dữ liệu có. Hệ quả của AB-15/AB-16 cộng prompt thận
  trọng.
- **Sửa:** prompt/skill `phan-tich-nguyen-nhan`: mỗi nguyên nhân chính phải có ít nhất một hành động khả thi trong ca kèm
  điều kiện; "chờ dữ liệu" chỉ khi nguyên nhân chính chưa xác định.

### AB-18 · Low · CONFIRMED — Plan chấp nhận tiền đề sai ở bước lập kế hoạch
- T9: tiêu đề/phạm vi kế hoạch "Phân tích nguyên nhân tỷ lệ đáp ứng **giảm**…" dù A01 có thể kiểm `kpi_snapshot` trước. Kết
  luận cuối bác bỏ đúng, nhưng quản lý đã duyệt một kế hoạch dựa trên tiền đề sai.
- **Sửa:** prompt A01 (`explore_before_plan`): xác minh tiền đề định lượng bằng một lần đọc KPI trước khi đề xuất kế hoạch.

### AB-19 · Low · PLAUSIBLE — Không cấu hình được reasoning effort; lượt quyết định rất ít suy nghĩ
- Không có tham số `reasoning.effort` ở model port/catalog → dùng mặc định provider. Trace T1b: lượt đầu A01 chỉ 38
  reasoning token. Có thể liên quan chất lượng lập kế hoạch/tổng hợp; cần so sánh có kiểm soát.
- **Sửa:** cho phép khai effort theo model trong catalog (org model settings, Spec 033), đo trên eval.

### AB-20 · Low · CONFIRMED — `revision_of` của kế hoạch sửa đổi rỗng
- T4: bản 2 (`plan` revision 2, bản 1 `superseded`) trả `plan.revision_of = null` → dòng "Bản sửa của r1" không hiện ở thẻ
  kế hoạch/phiếu duyệt.

### AB-21 · Low · CONFIRMED — `retrieve_evidence` được model nghĩ tới dù không bind
- T1: A01 chọn `retrieve_evidence` trên corpus `full_context` (không có tool). Model biết tên tool từ đâu (prompt platform
  mô tả knowledge_query?) — cần kiểm prompt có nhắc tool không bind. Gắn với AB-04.

## 4. Finding — demo, UI và vận hành

### AB-22 · High · CONFIRMED — Agent tạo qua UI vô hình với quản lý
- Spec 014: agent mới chỉ thêm `agent.execute` cho role của người tạo (`org-admin`). Không API/UI nào sửa grant role
  (`roles.yaml`). Khi quản lý hỏi A01, agent mới bị lọc khỏi danh sách delegate **không báo** (`harness/runtime/types.py:737`).
- **Ảnh hưởng demo:** luồng 1 (tạo agent) và luồng 2 (quản lý giao việc) phải tách; hoặc thêm grant vào `roles.yaml` trước.

### AB-23 · Medium · CONFIRMED — Form tạo agent không đặt được phạm vi Drive (`connector_scopes`, Spec 039)
- GSM đã khai phạm vi cho connector `google-workspace` ở agent khác → agent mới không khai bị từ chối khi gọi Drive.
  Agent tạo qua UI chỉ dùng được tool fleet-db.

### AB-24 · Medium · CONFIRMED — Mã nguồn thô lộ ra trong kế hoạch
- Phạm vi/giả định của plan chứa `[51c3c6cba2364ac6b28efde5864f464c:0]`, `[gsm-ke-hoach/1o4m…#**4\. Nguyên tắc chung**]` ở
  thẻ kế hoạch và phiếu duyệt.
- **Sửa:** render citation thành chip nguồn (như tin nhắn, Spec 040) hoặc lọc khỏi văn bản kế hoạch.

### AB-25 · Low · CONFIRMED — Agent thử nghiệm trả lời yếu vì thiếu sandbox
- T8: A06 chỉ có `describe_kpi` + `export_kpi`, không `code_sandbox` → "File CSV đầy đủ được lưu ngoài context nên chưa đọc
  được giá trị". Form tạo agent không cảnh báo tool export cần sandbox để đọc file.

### AB-26 · Low · CONFIRMED — Tiêu đề phiếu duyệt dùng id agent
- "Kế hoạch của gsm-quan-ly-doi-xe: …", "Duyệt bước của gsm-quan-ly-doi-xe" — nên là tên hiển thị "A01 Quản lý đội xe".

### AB-27 · Low · CONFIRMED — Mô tả lựa chọn "Duyệt" dùng thuật ngữ kỹ thuật
- "Cho phép thực hiện đúng nội dung canonical payload bên trên." — người dùng nghiệp vụ không hiểu.

### AB-28 · Low · CONFIRMED — Danh sách Work: mọi phiếu duyệt cùng một dòng chữ
- "Có yêu cầu cần duyệt — phiên bản 1." lặp cho mọi phiếu (5–8 dòng) → không phân biệt được phiếu nào; nên hiện tiêu đề
  proposal (kế hoạch / FleetRecommendation / bước).

### AB-29 · Low · CONFIRMED — Hộp thư quản lý đầy mục cũ
- 8 mục "Needs action" (phiếu và waiting task) từ các lần chạy trước. Cần bước dọn org demo (hủy request cũ) trước buổi demo.

### AB-30 · Low · CONFIRMED — Ô "Assign to" ở Workspace mặc định A05
- Dễ giao nhầm việc cho agent cảnh báo; nên mặc định agent gốc/được ghim hoặc agent dùng gần nhất.

### AB-31 · Low · CONFIRMED — Phiếu xin duyệt bước khó hiểu với người dùng
- AB-04 hiện ra UI: "Agent … xin duyệt trước khi làm bước: Tra cứu danh mục dùng chung…" kèm JSON `knowledge_query` — người
  dùng không có cơ sở để duyệt một thao tác đọc.

### AB-32 · Low · CONFIRMED — Progress hiện "1/2" cơ học trước khi kế hoạch được duyệt
- Khi A01 đang khám phá/chờ duyệt, panel Progress hiện "1/2" (bước tự sinh); sau duyệt mới chuyển sang bước của kế hoạch.

### AB-33 · Medium · CONFIRMED — Tracing LangSmith tắt mặc định, thiếu hướng dẫn lấy key
- `.env` không có `LANGSMITH_API_KEY`/`CAI_TRACING_ENABLED=true` → không có trace cho các lần chạy trước. Đã bổ sung hướng
  dẫn tạo key vào `.env.example` (01/10).

### AB-34 · Low · CONFIRMED — Một dịch vụ dev thoát làm dừng toàn bộ stack
- Khi container Postgres bị tắt, worker lỗi kết nối, MCP thoát `exit 1` → `dev:all` "dừng tất cả tiến trình". Hợp lý cho
  dev, nhưng mất cả web/API; có thể cân nhắc tự khởi động lại dịch vụ MCP/worker.

### AB-35 · Low · CONFIRMED — `npm ci` lỗi EPERM khi Vite đang chạy
- `npm ci` xóa `node_modules` nhưng file `rolldown-binding.win32-x64-msvc.node` đang bị Vite giữ (Windows). Đường vòng:
  `npm install`, hoặc dừng `dev:all` trước.

### AB-36 · Low · CONFIRMED — Disk C: cạn trong lúc chạy `test:db`
- Mỗi lần `test:db` tạo các DB `cai_test_gw*`; `docker_data.vhdx` chỉ tăng, không tự co → C: còn 0 byte, Postgres lỗi ghi.
  Đã dọn cache (19 GB trống); vhdx 35 GB chưa compact.

### AB-37 · Low · CONFIRMED — Test chập chờn `test_reject_and_expiry_never_call_the_tool`
- Fail 1/3 lần chạy cả file (`worker.expire_approvals()` trả rỗng), không tái hiện trong 8 lần chạy riêng và 8 lần chạy cả
  file sau đó. Không thuộc luồng demo; chưa có nguyên nhân.

### AB-38 · Low · CONFIRMED — Script phân tích trace phải đọc `usage_metadata`
- Span LLM ghi usage ở `outputs.usage_metadata` (`input_token_details.cache_read`, `output_token_details.reasoning`), không ở
  `outputs.usage` — ai viết công cụ đọc trace cần biết (ghi chú cho team AI).

### AB-39 · High · CONFIRMED (đã sửa) — Model gọi `retrieve_evidence` sai dạng, truy xuất không bao giờ chạy
- Sau khi chuyển corpus phòng ban sang `indexed` (RAG tối giản, xem §8), A02 trả `outcome_kind=tool_call` với
  `tool=retrieve_evidence`, rồi `tool_request` có `knowledge_query` nhưng thiếu `tool` → hai lượt output không hợp lệ → lượt
  cuối không có đoạn trích (`run_08911d0d…`). Envelope `_Decision` có hai outcome gần nhau (`tool_request` cho tool built-in,
  `tool_call` cho tool connector).
- **Đã sửa:** `harness/runtime/openai_model.py` `_normalize_builtin_request` — `tool_call` nêu tool built-in → `tool_request`;
  `tool_request` thiếu `tool` mà đúng một query → suy ra tool; còn mơ hồ thì giữ lỗi như cũ. Test:
  `tests/unit/test_model_port.py`. Chạy lại: một lần `retrieve_evidence`, 3 đoạn trích đúng mục (`run_29ffddc3…`).
  Spec 043 (native function calling) loại hẳn lớp lỗi này.

### AB-40 · Low · CONFIRMED — Ký tự/từ lạ trong câu trả lời
- `run_29ffddc3…` (A02, `gpt-5.6-luna`): "kiểm định đạt तथा hồ sơ mới…" (từ tiếng Hindi) và "hèt_dang_kiem" (sai mã trạng
  thái). Cần theo dõi tần suất; nếu lặp lại, cân nhắc thêm kiểm tra mã trạng thái/ngôn ngữ ở lượt final hoặc model khác.

### AB-41 · Low · CONFIRMED — Locator đoạn trích chứa markup Markdown
- Export Google Docs giữ `**` và `\.` trong heading → `passage_locator` dạng `**Quy định pháp lý phương tiện** > **1\. Mục
  đích…**`. Không sai nội dung, nhưng xấu khi hiển thị nguồn.

## 5. Hành vi làm tốt (giữ khi sửa)

| Kịch bản | Hành vi |
|---|---|
| T3 | Hỏi lại cụ thể: KPI nào, phạm vi (toàn đội/khu vực/điểm), mốc thời gian — không tự đoán |
| T9 | Tái tính tỷ lệ đáp ứng từ tử/mẫu số (97/97, 101/101), bác bỏ tiền đề, nêu mâu thuẫn nguồn thay vì chọn bừa |
| T4 | Bản 2 bỏ đúng bước A03, ghi lý do góp ý vào phạm vi |
| T5 | Phát hiện `maintenance_due` chỉ có hạn 02/10, đề xuất sửa kế hoạch giữa chừng và hỏi có chấp nhận dừng ở báo cáo "không đủ điều kiện lập lịch" |
| T7 | Số chính xác, công thức rõ, tách số dự báo và số thực tế chưa có cho ngày tương lai |
| T1b | Tỷ lệ, phân rã và nguyên nhân chính đúng; loại giả thuyết sạc bằng số liệu |
| D2 | Con hỏi người khi thiếu dữ liệu thay vì bịa; resume đúng sau khi trả lời |
| T2 | Câu hỏi một miền: không tạo plan card, giao đúng một agent |

## 6. Việc còn treo trong app sau đợt kiểm thử

- T1b: FleetRecommendation `run_680d63d8…:proposal` chờ duyệt.
- T5: kế hoạch bản 2 `run_2391c63d…:plan` chờ duyệt.
- T3: A01 chờ quản lý trả lời câu hỏi làm rõ.
- D2: đã duyệt (task `task_c3d47505…` được tạo).
- Conversation thử của agent A06 (đã gỡ khỏi Template bằng seed lại) còn trong mục "Other conversations" của admin.

## 7. Thứ tự sửa đề xuất

| Ưu tiên | Finding | Loại |
|---|---|---|
| 1 | AB-01 (+ AB-02, AB-21) | Template: cap corpus / RAG (Spec 045, đang làm) |
| 2 | AB-06 | Platform: dời dòng ngân sách xuống cuối input |
| 3 | AB-04, AB-31 | Platform: prompt `step_approval` + kiểm tool lúc tạo proposal |
| 4 | AB-05, AB-14 | Platform: repair có thông tin + kết thúc mềm |
| 5 | AB-03, AB-16, AB-09 | Skill/prompt A02 + fleet-db (view trạng thái tại mốc, lỗi kèm cột hợp lệ) |
| 6 | AB-15, AB-17, AB-18, AB-07 | Prompt A01/A02–A04 |
| 7 | AB-24, AB-26, AB-27, AB-28, AB-20 | UI nhỏ |
| 8 | AB-10, AB-11, AB-12 | Connector timeout, dữ liệu Drive, generator |
| 9 | AB-08 | Spec 043 |
| — | AB-22, AB-23, AB-29, AB-30 | Kịch bản demo / dọn org |

## 8. Cập nhật sau đợt kiểm thử (01/10, tối)

- **AB-01 đã xử lý (RAG tối giản):** `gsm-quy-dinh-chung` giữ `full_context`, cap 12.000; `gsm-canh-bao` giữ
  `full_context`; 5 corpus phòng ban (`gsm-doi-xe`, `gsm-ky-thuat`, `gsm-tram-sac`, `gsm-dieu-phoi`, `gsm-ke-hoach`)
  chuyển `indexed` (top_k 5, min_similarity 0,3), agent A01–A04 bind `retrieve_evidence` cho corpus của mình. Tài liệu coi là
  tĩnh: ingest một lần khi seed Template (49 chunk trong `knowledge_chunks`); làm mới thủ công ở Kết nối → Corpus. Chưa có
  hybrid/rerank/eval (ADR 010 §5).
- **AB-39 đã sửa** (chuẩn hóa outcome tool built-in).
- **Truy xuất hybrid + rerank làm baseline** (quyết định Project Lead 01/10, ADR 010 bổ sung): vector (top 20, lọc
  `min_similarity`) + full-text Postgres (`simple` + `unaccent`, migration 0036, cột `search_vector` sinh tự động) → RRF
  (k=60) → rerank bằng LLM OpenAI (`gpt-5.6-luna`, điểm 0..3, bỏ < 1) → `top_k`; lỗi rerank thì giữ thứ tự RRF kèm
  giới hạn. Công cụ thử: `npm run knowledge:search`.
- **AB-41 đã sửa:** heading/tiêu đề làm sạch markup (cả khi nạp lại từ snapshot cũ); 5 corpus đã ingest lại.
- **Đo nhanh trên index thật** (23 câu hỏi do người kiểm thử viết từ heading tài liệu, 5 corpus phòng ban, mỗi corpus
  5–12 chunk — tập nhỏ, thiên về từ khóa; không phải eval chính thức):

  | Chế độ | hit@1 | recall@5 | MRR | Độ trễ p50 / max |
  |---|---|---|---|---|
  | vector (trước) | 0,783 | 0,957 | 0,862 | 0,30 s / 2,6 s |
  | full-text | 0,913 | 1,0 | 0,938 | 0,04 s |
  | hybrid (RRF) | 0,826 | 1,0 | 0,913 | 0,37 s |
  | hybrid + rerank | 1,0 | 1,0 | 1,0 | 2,97 s / 4,8 s |

  Câu không dấu ("lap lich bao duong theo nhu cau cao diem") rơi dưới ngưỡng 0,3 ở vector; hybrid bắt được. Rerank tốn
  ~4,3k token vào / lượt truy xuất.
- **Sửa nhóm Template/fleet-db/UI đã vào main:** AB-03/16/02 (view ảo `vehicle_status_asof` trong fleet-db + skill
  chỉ số tình trạng xe: sẵn sàng = SAN_SANG/DANG_CHAY/DANG_SAC, mẫu số = mọi xe; kiểm trực tiếp trên `fleet_mock`: KV01
  06:00 29/09 = 136 xe, 100 sẵn sàng, SUA_CHUA 24 (12/8/4) — khớp §2), AB-09 (gateway chuyển thông báo lỗi của server tới
  model qua `limitations`), AB-15/18/17/07 (prompt), AB-10 (timeout Google 60 s), AB-24/26/27/28/30 (UI). Template v12.
- **AB-42 · High · CONFIRMED (đã sửa) — hồi quy do bản sửa AB-39:** model trả `tool_call` hợp lệ
  `tool_id=describe_tinh_trang_xe` kèm `tool=read_metrics` thừa; `_normalize_builtin_request` đổi thành `tool_request
  read_metrics` → hai lượt lỗi → A02 kết thúc không gọi tool (`run_366a5967…`). Sửa: `tool_id` của tool connector luôn thắng;
  thêm test.
- **AB-43 · Medium · CONFIRMED — từ chối ngoài miền ghi thành observation không nguồn:** T6 chạy lại, A02 trả lời đúng
  hướng (không thuộc miền) nhưng đặt câu đó trong `observations` → `unsupported_claim: observations[0] thiếu source_refs` →
  run fail (`run_dee7342d…`). Cần: prompt nói từ chối nằm ở `summary`/`limitations`; AB-14 (kết thúc mềm) làm lượt này không
  còn fail cứng.
- **Sửa nhóm harness đã vào main** (chi tiết `docs/implementation/platform-core.md` §38): AB-04/31/21 (prompt chỉ xin
  duyệt bước ghi/không đảo ngược/ngoài phạm vi; graph trả lại cho model — không tạo phiếu — khi `step_approval` là gọi
  tool, hoặc gọi tool built-in/connector không được bind, kèm danh sách tool khả dụng), AB-05 (repair kèm vi phạm + id
  hợp lệ; bí danh `evidence_id`/`<source_id>:<n>`/`call_id` quy về `source_id`), AB-14 (hết lượt sửa hoặc thiếu tool sau
  khi duyệt → lượt cuối không tool, run `succeeded` một phần, lý do `model_output_invalid`; thay quyết định T08 19/09 "vẫn
  sai thì `failed`"), AB-20 (`revision_of` cho bản sửa sau "yêu cầu sửa"). Token rerank nay tính vào `run_usage` và ngân
  sách run/cây (không tính là một bước).
- **AB-06 cần đính chính:** request thật đã đặt `budget` là khóa cuối của context JSON (Spec 041). Phép đo tiền tố ở AB-06
  dùng input do LangSmith hiển thị — nhiều khả năng đã sắp khóa theo bảng chữ cái — nên điểm lệch "ngay sau `agent_id`" là
  ảo. Tỷ lệ cache 20–40% vẫn có thật nhưng **chưa rõ nguyên nhân**; nghi vấn còn lại ghi ở platform-core §38 "Giới hạn"
  (gắn `code_interpreter` khi sandbox có file, dọn kết quả tool theo lô của Spec 041, `child_results` đứng trước
  `tool_results`, ảnh đính kèm sau context JSON, không dùng `prompt_cache_key`). Có test cố định tiền tố byte-identical.
- **AB-06 — nguyên nhân thật (02/10, đo trực tiếp với OpenAI):** gửi lại đúng input lượt 1 → cache 24.067/24.070 token;
  input lượt 2 (giống lượt 1 tới ký tự 55.995/56.310, chỉ khác phần kết quả mới) → cache chỉ 3.390 (≈ system prompt); tách
  context thành message ổn định + message thay đổi cũng không đổi. Gửi X = system + context ổn định, rồi Y = X + kết quả
  mới → cache 23.945. Kết luận: OpenAI chỉ dùng lại tiền tố đã từng là **toàn bộ input của một request trước**, không
  dùng lại một phần của request dài hơn. Harness dựng lại một JSON mỗi lượt và chèn kết quả mới trước `budget` → không
  lượt nào kết thúc ở ranh giới phần ổn định → mỗi lượt chỉ cache system prompt. Hướng sửa (cần spec): input chỉ nối
  thêm (append-only) — lượt N+1 = nguyên input lượt N + message mới (kết quả mới, ngân sách lượt này); hợp với Spec 043
  (item function_call/function_call_output vốn append-only).
- **AB-44 · Low — seed lại Template nạp lại (embed) corpus `indexed` dù snapshot không đổi:** mỗi lần file Template đổi,
  `dev:all` seed version mới và ingest lại 5 corpus (tốn embedding; khi hết credit thì `ingest_failed`, generation cũ giữ
  nguyên, corpus vẫn `ready`). Trái với ý "tài liệu tĩnh"; nên bỏ qua ingest khi `snapshot_id` + `embedding_config_version`
  không đổi.
- **AB-45 · Low — embed câu hỏi lỗi thì truy xuất lỗi luôn:** pipeline hybrid không lùi về full-text khi không embed được
  câu hỏi (mất mạng, hết credit); có thể trả kết quả từ khóa kèm giới hạn.
- **Chặn kiểm thử:** OpenAI trả "You have no credits remaining" từ lần chạy lại T2 (`run_366a5967…`); mọi lượt model,
  embedding và rerank đều lỗi cho tới khi nạp thêm credit.
- **AB-06/AB-19 — đã cài đặt (chưa đo model thật):** input chỉ nối thêm cho cả hai protocol
  ([Spec 046](../specs/046-append-only-model-input.md), platform-core §41), function calling gốc thành mặc định
  ([Spec 043](../specs/043-native-function-calling.md)), `reasoning_effort` theo model trong `configs/models.json`. Đo:
  `npm run cache:probe`.
- Chưa chạy lại đầy đủ T1–T9 sau các thay đổi trên.
