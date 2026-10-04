# Đánh giá lại chất lượng câu trả lời của agent — vai quản lý đội xe (03/10/2026)

> Phạm vi: `main` @ `6784e18` (Spec 050–053 đã gộp) + hotfix `b09f008`, Template `green_sm_fleet` v15 → v20 (chỉnh chỉ
> dẫn/skill trong phiên, chưa commit — §5). Model thật: A01 `gpt-5.6-terra`, A02–A05 `gpt-5.6-luna`. Cùng phạm vi với
> đợt 02/10 ([review 02/10](agent-answer-quality-2026-10-02.md)): đóng vai **Quản lý phụ trách đội xe**, giao việc cho A01
> qua giao diện (Chrome) và qua đúng API web dùng; đồng hồ dữ liệu frozen 29/09/2026 06:10 (S11 tạm đặt 13/10/2026 06:10
> rồi trả lại). Bằng chứng: trace LangSmith (`cai-local`), bảng `runs`/`messages`/`proposals`/`run_files` (chỉ SELECT).
> Trọng tâm: **chất lượng câu trả lời**. Được sửa chỉ dẫn agent/skill, không sửa dữ liệu; việc cần sửa code nêu ở §4.
>
> Chuẩn bị: hủy 1 request còn treo, đánh dấu đã đọc 11/12 thông báo (1 thông báo trả 403 khi đánh dấu đọc).

## 1. Tóm tắt

| | 02/10 | 03/10 |
|---|---|---|
| Kịch bản đúng số liệu ngay lần đầu | 8/10 | 10/10 (sau hotfix và chỉnh chỉ dẫn) |
| Yêu cầu kết thúc không có câu trả lời | 1 (S8) | 2 lần S10 trước hotfix (hồi quy Spec 053), 0 sau hotfix |
| Có khuyến nghị khi được hỏi phương án | S1 (sau phản bác) | S1, S8, S9, S11 |
| Run con fail vì rate limit | 4 kịch bản | 0 (10 lỗi 429 trong S1 đều được retry hấp thụ — Spec 051) |
| Token vào S1 / S9 / S10 | 1,91M / 1,84M / 1,33M | **1,09M / 1,29M / 0,72M** (−43% / −30% / −46%) |
| Sàn token lượt đầu của agent con | ~27k | ~13k (Spec 053 mục lục) |

**Đã hết:** Q-01 (đảo ngày, tiền đề đúng bị bác), Q-02 (con fail vì 429), Q-07 (ngoài miền vẫn trả proxy), Q-13 (hỏi lại
năm), Q-10 (tin nhắn cuối giờ có tóm tắt đầy đủ). **Cải thiện nhưng còn:** Q-03 (trần file), Q-05 (lập lịch), Q-09 (so
sánh qua lượt). **Mới:** hồi quy Spec 053 đã hotfix (R-01), lỗi tool chưa bắt làm sập cả cây run (R-02).

## 2. Bảng kịch bản

| Mã | Câu hỏi | 02/10 | 03/10 | Token vào 03/10 | Ghi chú |
|---|---|---|---|---|---|
| S1 | Cầu Giấy 06:00 giảm, nguyên nhân + phương án (UI) | ❌→✅ | ✅ | 1,09M (52 lượt) | A01 xác minh tiền đề trước khi lập kế hoạch: 116/136 → 100/136 đúng. Khuyến nghị: sửa chữa 24/36 (12/8/4, MP001 tồn 0, lead 17 ngày), loại giả thuyết nghẽn sạc (24/24 cổng), tác động tối đa +2,94 điểm. Duyệt → task cho quản lý |
| S3 | Xe chờ phụ tùng theo điểm | ✅ | ✅ | 0,19M | 8 xe, 2/điểm. Hỏi lại năm (trước khi sửa chỉ dẫn); câu trả lời lặp ý (Q-14) |
| S4 | 20/11 Đống Đa lễ hội, xe + tài xế | ⚠️ | ✅/⚠️ | 0,36M | Không hỏi năm. 47 baseline / tối thiểu 96 / mục tiêu 104, 126 tài xế. Nói đúng "lịch không có bản ghi sự kiện 20/11" thay vì "ngày thường" — dữ liệu lịch trên Drive vẫn cũ (R-12) |
| S5 | 3 xe hết đăng kiểm, quy định (A02) | ✅ | ⚠️→✅ | 0,35M → 0,29M | Lần 1 hồi quy: trả lời theo giả định "nếu hết hạn hôm nay", đọc cả Sheet thô 1.000 dòng, 560 giây. Sau chỉnh chỉ dẫn A02: xác định 3 xe KHOA_PHAP_LY/het_dang_kiem từ dữ liệu, 100 giây. Chưa liệt kê mã xe |
| S6 | Tiền đề sai (đáp ứng Đống Đa < 90%) | ✅ | ✅ | 0,20M | 136/(136+0) = 100%, so ca trước 99,3% |
| S7 | Hỏi A02 về cổng sạc ST01 | ⚠️ | ✅ | 0,01M | Chỉ nói ngoài miền + chỉ A03/A01, không kèm số liệu thay thế |
| S8 | "Tuần này có vấn đề gì" → thu hẹp Cầu Giấy, 3 vấn đề | ❌ | ✅ | 0,82M | 3 vấn đề có số, có việc theo bộ phận và ngưỡng kích hoạt (sẵn sàng 72,06%, hàng chờ sạc + ST04, D04 ca chiều 87,7% thiếu 5 tài xế). Mốc so sánh 27/09 00:00 là đầu dữ liệu (100%) nên mức giảm bị phóng đại (R-11) |
| S9 | Lập lịch bảo dưỡng tới 02/10 | ⚠️ | ⚠️→✅ | 1,29M | Kế hoạch v1 giao mọi bước cho chính A01 (quản lý phải yêu cầu sửa). Phương án v1 xếp cả 36 bảo dưỡng → A02 VETO, A01 trình luôn không qua vòng điều chỉnh; quản lý yêu cầu v2: 6 đăng kiểm 02/10, dời 36 bảo dưỡng sang 05/10 — đúng chuẩn; A02 vẫn VETO vì xưởng đầy (X01 10/6 …) → việc cần quản lý quyết rõ ràng |
| S10 | Hỏi tiếp: Ba Đình? cùng nguyên nhân? | ✅/⚠️ | ❌❌ → ✅/⚠️ | 0,72M | 2 lần fail (R-01). Sau hotfix: 114/132 → 100/132, sửa chữa 7→21 (+6/+7/+1), sạc/pháp lý không đổi, loại nghẽn sạc. Vẫn **không kết luận "cùng nguyên nhân"** vì không cite được nguồn của lượt trước (R-04) |
| S11 | (13/10) Ba Đình chờ sạc tăng | ⚠️ | ✅/⚠️ | ≥0,23M (trace thiếu) | Có khuyến nghị: ST05 còn 5/8 cổng (P33/P35/P37), 15 xe chờ (8 ở D06), phân luồng ST02/ST08 có điều kiện. A01 tự đề xuất sửa kế hoạch để thêm vòng xác nhận từng miền. Vòng xác nhận A02/A03 không hoàn tất vì trần 20 file (R-03) |

## 3. Hành vi tốt (giữ)

- A01 xác minh tiền đề định lượng bằng một lần giao việc ngắn trước khi lập kế hoạch (S1, S10 lần 1, S11) và dùng mốc tuyệt
  đối thống nhất cho mọi agent.
- Khuyến nghị có phương án bị loại kèm lý do, tác động định lượng có công thức, ràng buộc từ từng agent (OK/VETO).
- Tôn trọng "chỉ đánh giá, chưa cần phương án" (S10); tự đề xuất sửa kế hoạch khi thấy thiếu bước (S11).
- Nêu hạn chế dữ liệu trung thực (ca chưa kết thúc, cổng không có log, lịch thiếu bản ghi) thay vì đoán.

## 4. Finding cần sửa code / hệ thống (báo Project Lead)

### R-01 · P0 · ĐÃ HOTFIX (`b09f008`) — `retrieve_evidence` query rỗng làm sập cả yêu cầu
- Spec 053 cho `query` rỗng khi đọc `section_refs`; A03 gửi `query: ""` tới corpus `indexed` `gsm-tram-sac` ở lượt đầu
  (2/2 lần trong S10). Embedder nhận chuỗi rỗng → OpenAI 400 → `knowledge/router.py` không bắt `openai.BadRequestError` →
  exception thoát khỏi graph của con, con chạy trong lượt dispatch của cha nên cha cũng fail; worker thử lại 3 lần cùng
  checkpoint → dead letter, quản lý chỉ thấy "Yêu cầu dừng sau nhiều lần thử lỗi".
- Hotfix: query rỗng không có `section_refs` → kết quả lỗi tool có hướng dẫn; lỗi provider khi embed → kết quả lỗi tool.
  Test: 2 unit test mới; unit suite 1569 passed; `test_outline_corpus_flow` + `test_green_sm_flow` passed. Đã kiểm lại S10
  với model thật: chạy hết.

### R-02 · High · ĐÃ SỬA (04/10) — Exception của tool làm sập cả cây run thay vì thành lỗi tool
- **Đã sửa:** exception của tool/nguồn thành kết quả lỗi model thấy (`graphs._guarded_tool`, trừ mất lease/interrupt/
  quyền/drift); graph con raise → run con `failed` `child_crashed`, cha làm tiếp; dead letter mà cây đã có kết quả con →
  run gốc `succeeded` với kết quả một phần do platform lập (`platform-core.md` §19 mục 9).
- R-01 chỉ là một trường hợp: mọi exception chưa bắt trong một tool (connector, knowledge, sandbox) đi qua `run_tool` →
  graph con → `_start_child` trong lượt của cha → cả request dead letter sau 3 lần thử, mất cả phần đã có (ví dụ tiền đề
  đã xác minh ở S10). Quyết định Q1 (trả kết quả một phần thay vì failed) không áp dụng cho dead letter.
- Đề xuất: ranh giới graph bọc mọi exception của tool thành `ToolCallResult(status="error")` (trừ LeaseLost/hủy); request
  dead letter mà đã có kết quả con/tiền đề → kết thúc mềm với phần đã có.

### R-03 · High · ĐÃ SỬA (04/10) — Trần 20 file mỗi cây run vẫn chặn vòng xác nhận (Q-03 còn)
- Đã sửa: trần 20 file/run + 100/cây, export hẹp hơn dùng lại file, cha truyền artifact qua `input_refs` (platform-core §46).
- S11: 20 file `tool_call` + 21 `.meta.json` + 1 sandbox; vòng xác nhận của A03 trả "VETO tạm thời chỉ do giới hạn file",
  A02 không hoàn tất. Spec 052 miễn file tái dùng và meta nhưng mỗi miền vẫn export mới khi xác nhận.
- Cần quyết định: nâng trần (ví dụ theo số agent trong cây), hoặc trần theo run thay vì theo cây, hoặc vòng xác nhận dùng
  file đã export (artifact) thay vì export lại.

### R-04 · Medium · ĐÃ SỬA (04/10) — Không so sánh được với kết quả của lượt trước (Q-09 còn)
- S10: A01 có số Cầu Giấy trong history nhưng từ chối kết luận "cùng nguyên nhân" vì nguồn chỉ có trong history không
  cite được (Spec 050 giữ quy tắc này). Câu hỏi demo bước 8 vì vậy kết thúc yếu.
- Cần quyết định: cho phép cite nguồn của câu trả lời trước trong cùng hội thoại (đã qua kiểm quyền lúc dựng history), hoặc
  chấp nhận A01 nêu so sánh trong summary như dữ liệu của lượt trước (không phải observation).
- Project Lead chốt 04/10: cho phép. Đã sửa: report cuối (run gốc và run con có history) cite được nguồn của message
  history/dòng tóm tắt còn lại sau kiểm quyền; message mang `SourceRef`; nguồn history của con đi lên cha
  (`ChildResult.history_sources`); đề xuất effect vẫn chỉ cite nguồn trong cây run. Ghi chú sửa đổi trong Spec 050 §4.
  Chưa chạy lại S10 với model thật.

### R-05 · Medium — Bộ giới hạn TPM không ngăn được 429 — ĐÃ SỬA (04/10)
- **ĐÃ SỬA (04/10):** ước lượng từ `input_tokens` thật của lượt trước + phần mới; rerank/bộ duyệt/bộ tóm tắt qua bucket.
- S1: 10 lỗi 429 (`Used ~470k, Requested ~40k`) dù bucket đã học trần 500k. Retry của Spec 051 hấp thụ hết (không run
  nào fail) nhưng mất thời gian. Nghi: ước lượng không tính token server-side của `item_reference` (output đã lưu), lời gọi
  rerank/embedding không qua bucket, nhiều request chạy song song (S1 cùng lúc S3/S5).
- Đề xuất: ước lượng theo `input_tokens` thật của lượt trước + phần mới; đưa rerank qua bucket; kiểm bằng log bucket.

### R-06 · Low — Trace LangSmith thiếu span của S11
- `tr.py` thấy 27 lời gọi tool không gắn được agent và không thấy lượt model của các con → không đo được token S11. Cần xem
  span của run con chạy sau `provider_backoff`/plan revision có được gắn đúng trace không.

### R-07 · Low — UI
- Sau khi duyệt kế hoạch, tin "xin bạn duyệt / Cần bạn duyệt / Mở phiếu duyệt" của kế hoạch vẫn hiện như đang chờ.
- Tin nhắn dùng `agent_id` ("gsm-quan-ly-doi-xe đề xuất kế hoạch…") thay vì tên hiển thị "A01 Quản lý đội xe".
- Yêu cầu dead letter chỉ hiện thông báo lỗi chung (xem R-02).
- Trang hội thoại dài: renderer treo một lần (CDP timeout 30 giây); một lần Enter không tạo request (PLAUSIBLE, chưa tái
  hiện).
- Đánh dấu đã đọc một thông báo trả 403.

## 5. Chỉnh chỉ dẫn/skill trong phiên (chưa commit)

| File | Thay đổi | Kiểm chứng |
|---|---|---|
| `AGENTS.md` (Thời gian) | Ngày không ghi năm = năm của sim_now, không hỏi lại năm | S4: không hỏi năm ✅ |
| `AGENTS.md` (Drive) | Thông tin đã có trong export thì không đọc lại cả Sheet thô | S5 lần 2 không đọc Sheet ✅ |
| `AGENTS.md`, `tools.yaml` | `retrieve_evidence`: query không rỗng trừ khi đọc `section_refs` | A03 vẫn gửi query rỗng ở S10 lần 2 — chỉ dẫn không đủ, cần hotfix R-01 |
| `agents/gsm-tinh-trang-xe.yaml` | Câu hỏi về xe cụ thể: xác định xe từ `vehicle_status_asof` trước khi áp quy định | S5 lần 2 ✅ |
| `agents/gsm-quan-ly-doi-xe.yaml` | Bước cần dữ liệu miền phải ghi agent chuyên môn; A01 không có tool xuất dữ liệu | Thêm sau S9 v1, S8/S11 lập kế hoạch đúng; chưa chạy lại S9 |
| `skills/lap-lich-bao-duong.md` | Thiếu suất xưởng: xếp hạng mục không dời được trước, đề xuất dời phần còn lại; không kết thúc bằng "chưa thể lập lịch" | S9 v1 vẫn xếp cả 36 bảo dưỡng; v2 (theo yêu cầu quản lý) đúng — chưa đủ để tự làm vòng điều chỉnh |

Guard `test_prompts_and_skills_do_not_script_scenarios` bắt một ví dụ có mã điểm trong chỉ dẫn → đã viết lại tổng quát.

## 6. Còn lại về chất lượng (chỉ dẫn/skill, có thể làm tiếp)

- **R-08** Kế hoạch không ổn định cho cùng một câu (S10: 3 lần, 3 kế hoạch khác nhau — xác minh tiền đề trước hoặc thành
  bước, có/không A04).
- **R-09 (nguyên nhân là ngân sách, không phải model)** S9: sau VETO không tự làm vòng điều chỉnh (skill bước 4) mà trình
  luôn. Trace: lúc nhận VETO, budget của A01 ghi "cả yêu cầu còn 10/48 lượt … Sắp hết ngân sách: ưu tiên tổng hợp và trình";
  sau vòng xác nhận còn 3/48. Vòng thu thập + xác nhận của 3 con dùng ~37/48 lượt của cây. Cần quyết định: nâng trần lượt
  mỗi cây cho luồng nhiều vòng, giảm lượt của con, hoặc dành phần lượt cho vòng điều chỉnh của run gốc. Chỉnh skill
  `lap-lich-bao-duong` ở §5 không xử lý nguyên nhân này.
- **R-10** Agent gọi tool tuần tự dù độc lập (S5: 5 lần `retrieve_evidence` liên tiếp gần cùng câu) → nhiều lượt, tốn token.
- **R-11** S8 so với mốc đầu dữ liệu (27/09 00:00 = 100%) → phóng đại mức giảm; nên so cùng giờ ngày trước.
- **R-12** Dữ liệu: Sheet `raw__calendar` trên Drive thiếu 20/11 (Q-06/Q-18, team AI); A02 báo lệch tổng lệnh sửa mở 65
  (theo xưởng) và 75 (một tóm tắt) — cần đối soát dữ liệu.
- Q-14 (S3 lặp ý), S5 chưa liệt kê mã xe.
