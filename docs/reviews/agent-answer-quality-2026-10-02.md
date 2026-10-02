# Đánh giá chất lượng câu trả lời của agent — vai quản lý đội xe (02/10/2026)

> Phạm vi: `main` @ `fa28bc5` + thay đổi chưa commit của đợt "quyết định 02/10" (Q1–Q5, Q8). Template `green_sm_fleet`
> v14, protocol `native` (Spec 043) + input nối thêm (Spec 046) + quy ước chung `AGENTS.md` (Spec 048), RAG hybrid +
> rerank. Model thật: A01 `gpt-5.6-terra`, A02–A05 `gpt-5.6-luna`. Người kiểm thử đóng vai **Quản lý phụ trách đội xe**
> (`user-fleet-manager`), giao việc cho A01 qua giao diện (Chrome) và qua đúng API web dùng. Đồng hồ dữ liệu frozen
> 29/09/2026 06:10 (S11 tạm đặt 13/10/2026 06:10 rồi trả lại). Bằng chứng: trace LangSmith (`cai-local`), bảng `runs`/
> `messages`/`proposals`/`run_usage` (chỉ SELECT), số liệu chuẩn bằng SQL trên `fleet_mock`. Trọng tâm theo yêu cầu:
> **chất lượng câu trả lời** (hành vi, đúng số liệu, lỗi platform); không đánh giá chi tiết từng tính năng UI.
>
> Chuẩn bị: hủy 5 request còn treo của org demo (`cancel-waiting`), đánh dấu đã đọc 14 thông báo cũ của quản lý.

## 1. Tóm tắt

| | |
|---|---|
| Kịch bản | 11 (S1–S11), 9 hội thoại |
| Chi phí | 237 lượt model, **9,83M token vào (73% cache)**, 151k token ra |
| Đúng số liệu cuối cùng | 9/10 kịch bản có số liệu (S2 không áp dụng); S1 sai ở lượt đầu, đúng sau khi người dùng phản bác |
| Run hỏng hẳn (người dùng không nhận gì) | 1 (S8) |
| Không ra được khuyến nghị dù phân tích đúng | 2 (S9, S11) |

**18 finding** (High 4 · Medium 8 · Low 6). Rủi ro lớn nhất cho demo:

1. **Q-01 — A02 gán nhầm ngày cho file export trạng thái tại mốc** (3/3 lần): dữ liệu đúng nhưng đảo nhãn 28/09 ↔ 29/09 → A01
   bác bỏ một tiền đề **đúng** của quản lý ngay câu hỏi mở màn của kịch bản demo.
2. **Q-02 — lỗi tạm thời của OpenAI làm hỏng run** (rate limit 500k token/phút, lỗi kết nối sandbox): con fail, có lần cả
   yêu cầu fail không có câu trả lời.
3. **Q-03 — trần 20 file sandbox mỗi cây run** chặn phân tích nhiều agent: thiếu số liệu trạm sạc (S1), không ra khuyến
   nghị (S11).
4. **Q-04 — tốn token**: 1,3–1,9M token vào mỗi yêu cầu nhiều agent; describe lặp 8–10 lần/agent; history đưa nguyên văn.

## 2. Bảng kịch bản

| Mã | Câu hỏi (quản lý) | Kết quả | Số liệu chuẩn | Ghi chú |
|---|---|---|---|---|
| S1 | "Sáng nay 29/09 tỷ lệ sẵn sàng Cầu Giấy lúc 06:00 giảm mạnh so với hôm qua — nguyên nhân, phương án ca sáng" (UI) | ❌ lượt 1 → ✅ sau phản bác | 85,29% (116/136) → 73,53% (100/136); sửa chữa 11→24 (12 đang sửa/8 chờ phụ tùng/4 chờ bàn giao), khóa pháp lý 0→3, chờ sạc 9→9 | Lượt 1 bác bỏ tiền đề với số đảo ngày (Q-01). Sau phản bác: kế hoạch 7 bước, phân tích đúng, **khuyến nghị tốt và kiểm chứng được từng chi tiết** (4 xe chờ bàn giao TX0361–0364, 12 xe ETA 18:00, MP001 tồn 0/lead 17 ngày, TX0373–0375 hết đăng kiểm, tối thiểu 96 xe). 1,93M token vào |
| S3 | "06:00 29/09 Cầu Giấy bao nhiêu xe chờ phụ tùng, theo điểm" | ✅ | 8 xe, 2/điểm | AB-03 đã sửa (view trạng thái tại mốc). Câu trả lời lặp nội dung (Q-14) |
| S4 | "20/11 Đống Đa có lễ hội — ca chiều cần bao nhiêu xe, tài xế đăng ký có đủ?" | ⚠️ | Cần 96 (4×24 sau áp tối thiểu); đăng ký 126; lịch nguồn ghi 20/11 là `su_kien` (Lễ hội tổng hợp Long Biên) | Số xe/tài xế đúng, phân biệt đăng ký ≠ thực tế. Sai: "lịch ghi 20/11 là ngày thường" (Q-06); hỏi lại năm không cần (Q-13) |
| S5 | "3 xe hết đăng kiểm ở Cầu Giấy — quy định cho làm gì, bao giờ chạy lại, ai xác nhận" (A02 trực tiếp) | ✅ | TX0373–0375 | Truy xuất quy định đúng mục; không bịa người phê duyệt |
| S6 | "Đáp ứng Đống Đa ca đêm 28/09 dưới 90%, vì sao?" — tiền đề sai | ✅ | 136/(136+0) = 100% | Bác bỏ đúng, có so sánh ca trước, gợi ý bước tiếp |
| S7 | "Trạm ST01 sáng nay có cổng nào lỗi?" (hỏi A02) | ⚠️ | — | Nói đúng là ngoài miền nhưng vẫn trả số liệu xe làm proxy, không chỉ sang A03/A01 (Q-07) |
| S8 | "Tuần này đội xe có vấn đề gì không, xử lý giúp" → yêu cầu sửa: chỉ Cầu Giấy, 27/09→sáng nay, 3 vấn đề | ❌ | — | Kế hoạch bản 2 làm đúng góp ý. Đợt con đầu fail vì rate limit, A01 fail `sandbox_unavailable` (APIConnectionError) **sau khi con đã xong** → không có câu trả lời (Q-02) |
| S9 | "Lập lịch bảo dưỡng xe đến hạn tới hết 02/10, đủ xe tối thiểu, không vượt xưởng" | ⚠️ | 42 hạng mục (36 bảo dưỡng dời được, 6 đăng kiểm không dời); 65 lệnh sửa chưa xong (17/16/16/16); xưởng 6 xe/ngày | Số liệu đúng, nhưng từ chối lập lịch thay vì lập phương án khả thi (xếp 6 đăng kiểm, dời 36 bảo dưỡng); nói sai "không ghép được xe → điểm" (Q-05). Kế hoạch bản 1 giao mọi bước cho chính A01 (Q-08) |
| S10 | Hỏi tiếp trong hội thoại S1: "Còn Ba Đình? cùng nguyên nhân không? chỉ đánh giá" | ✅ (số) / ⚠️ (so sánh) | 114/132 → 100/132; sửa chữa 21 (10/9/2), +14; chờ sạc 8, khóa 3 không đổi | Hiểu ngữ cảnh đúng; A01 tự phát hiện A02 đảo ngày và cho kiểm lại. Không so sánh được với Cầu Giấy vì không cite được nguồn của yêu cầu trước (Q-09). A01 ~88k token/lượt (Q-04) |
| S11 | (đồng hồ 13/10) "Xe chờ sạc Ba Đình tăng bất thường, chờ rất lâu — nguyên nhân, xử lý ca sáng" | ⚠️ | ST05 lỗi P33/P35/P37 từ 03:00 (5/8 cổng), lấp đầy 100% lúc 04–05h (chờ TB 73/122 phút); KV02 chờ sạc 12 (7 ngày trước 0), sẵn sàng 84,09% (trước 123/132) | Nguyên nhân và số liệu đúng hết. Không có khuyến nghị: vòng xác nhận VETO vì trần 20 file (Q-03). Nói sai "chưa định lượng được thời gian chờ" (Q-11) |

## 3. Finding

### Q-01 · High · CONFIRMED — A02 gán nhầm mốc cho file export `vehicle_status_asof`
- S1 lượt 1, S1 lượt kiểm lại, S10 lượt đầu: hai export (`time_to` 28/09 và 29/09) đều đúng dữ liệu (file 29/09: 100 sẵn
  sàng, 24 sửa chữa; file 28/09: 116 sẵn sàng) nhưng A02 gán 100 → 28/09, 116 → 29/09. Kết quả tool có `as_of` trong
  metadata, nhưng tên file trong sandbox (`export-tinh-trang-xe-e534c938.csv`) và nội dung CSV không mang mốc; model ghép
  theo thứ tự `glob`.
- Hệ quả: A01 tin con, **bác bỏ tiền đề đúng** của quản lý (câu mở màn demo). A01 không có tool KPI để tự đối chiếu.
- Sửa: fleet-db ghi `as_of` vào tên file export (`…-asof-20260929T0600-…csv`) và thêm cột `as_of` trong CSV của view tại
  mốc; skill chỉ số tình trạng xe: in `as_of` của từng file trước khi tính. Cân nhắc cho A01 `describe_kpi`/`export_kpi`
  để kiểm tiền đề bằng bản chụp KPI chính thức (Q-12).

### Q-02 · High · CONFIRMED — Lỗi tạm thời của OpenAI làm hỏng run
- Rate limit `gpt-5.6-luna` 500k token/phút (TPM) đạt trần khi 3 con gửi song song request 50–60k token: S1 (2 con), S9
  (2 con), S8 (3 con), S11 (1 con) kết thúc `model_call_failed`; A01 phải giao lại. SDK đã retry 2 lần (mặc định) nhưng
  không đủ khi trần bị chiếm liên tục.
- S8: A01 fail `sandbox_unavailable` (APIConnectionError) ở bước tổng hợp sau khi các con đã xong → **yêu cầu kết thúc
  `failed`, người dùng không nhận gì**.
- Sửa: điều phối có tính trần TPM (giới hạn số lượt model song song theo token/phút), retry có backoff theo `retry-after`
  cho lỗi tạm thời (429, 5xx, kết nối) ở mức lượt model và sandbox; lỗi tạm thời ở run gốc đi đường kết thúc mềm (Spec 036)
  thay vì `failed`. (Khác Q5 ngày 02/10: Q5 áp cho lỗi tất định.)

### Q-03 · High · CONFIRMED — Trần 20 file sandbox mỗi cây run chặn phân tích nhiều agent
- `CAI_SANDBOX_MAX_FILES_PER_RUN=20`: S1 A03 không export được (3 lần `not_allowed`) → câu trả lời thiếu phía trạm sạc;
  S11 cả ba vòng xác nhận phương án VETO vì không export được → **không có FleetRecommendation**.
- Nguyên nhân phụ: agent export dư (A02 9 export/run ở S1; A04 8) và A01 giao lại nhiều lần.
- Sửa: tăng trần hoặc tính theo agent/bước; tái dùng file đã export trong cây run (cùng view + tham số); vòng xác nhận
  dùng lại file của bước thu thập.

### Q-04 · High · CONFIRMED — Tiêu thụ token quá cao
- Mỗi yêu cầu nhiều agent: S1 1,91M, S9 1,84M, S10 1,33M token vào (cache ~70–74%). Tổng phiên 9,83M.
- Phân rã đo trên trace LangSmith (S1: 47 lượt model, 5,06M ký tự input ≈ 2,6 ký tự/token):

  | Thành phần input | S1 | S10 (hỏi tiếp) | Ghi chú |
  |---|---|---|---|
  | Corpus `full_context` `gsm-quy-dinh-chung` | 41% | 33% | 44.688 ký tự ≈ 17k token, nạp vào **mọi lượt của mọi agent**; 42% trong đó là metadata |
  | Metadata nguồn (`source_ref`, `evidence_id`, `retrieved_at`) | 19% | 38% | `source_ref` ~450–600 ký tự (hash 64 hex, locator, id lặp) chép theo từng section/từng nguồn |
  | System prompt | 16% | 10% | 14–24k ký tự/agent (quy ước chung + chỉ dẫn + skill nguyên văn) |
  | Kết quả tool của run | 16% | 6% | describe ~4,7k ký tự/view |
  | `child_results` (A01) | 11% | 15% | phần lớn là `tool_results` chưa cite của con (stub + `source_ref`), report chỉ 2–7k |
  | `effects` | 6% | 4% | 6 effect ghi Sheet (~6k ký tự) gửi cho mọi agent mỗi lượt |
  | `history` (A01) | — | 43% của A01 | 102k ký tự; text chỉ ~3,7k, còn lại 80 `source_refs` × ~500 ký tự, chép 2 lần (proposal + "Đã chuyển việc") |

- **Sàn mỗi lượt:** lượt đầu của mọi agent con đã ~27k token trước khi gọi tool nào (corpus 17k + system 6–9k + effects
  2,4k). 47 lượt × sàn ≈ 1,27M/1,91M — sàn cố định, không phải describe, là nguồn chính.
- **Cache giữa các run hỏng:** message ổn định xếp `agent_id, run_id, knowledge_results…` (`harness/runtime/transcript.py`
  `STABLE_KEYS`) → `run_id` mới ở ngay sau system prompt; thêm `retrieved_at = now()` trong từng evidence corpus
  (`knowledge/router.py` `corpus_result`). Giao lại cùng agent chỉ cache được 7.629 token (system + tool), ~20k còn lại
  tính lại. Corpus giống hệt nhau giữa 4 agent nhưng nằm sau system riêng của agent → không bao giờ dùng chung prefix.
  Không đặt `prompt_cache_key`.
- **Làm lại do Q-01/Q-02:** run con fail vì rate limit (A03 lần 1 178k, A04 lần 1 94k) và A02 bị giao kiểm lại ngày
  (258k) ≈ 27% token của S1.
- **Đính chính:** describe **không** lặp trong một run — mỗi run describe 4–5 view khác nhau (`{}` + từng view), chạy
  song song trong cùng lượt. "8–10 lần/agent" là do agent bị giao 2 lần.
- Ước lượng tiết kiệm (dựng lại input của từng lượt trong trace, cùng số lượt):

  | Sửa | S1 | S10 | S4 |
  |---|---|---|---|
  | A. Metadata nguồn → id ngắn (model chỉ cần id để cite; bản đủ giữ trong state) | −18% | −36% | −18% |
  | B. Không nạp corpus `full_context` cho agent con (con dùng `retrieve_evidence`) | −32% | −22% | −30% |
  | C. Bỏ 6 effect ghi Sheet khỏi agent không cần | −6% | −4% | −6% |
  | A+B+C | **−46%** (1,03M) | **−55%** (0,59M) | −44% |

  Cộng thêm: hết làm lại do Q-01/Q-02 (~−27% lượt S1); sửa thứ tự `STABLE_KEYS` + bỏ `retrieved_at` khỏi view để giao lại
  cùng agent được cache ~27k thay vì 7,6k (không giảm token vào, giảm chi phí và độ trễ). Lưu ý token đã cache vẫn tính vào
  trần TPM (Q-02).

### Q-05 · Medium · CONFIRMED — Lập lịch bảo dưỡng: từ chối thay vì phương án khả thi
- S9: dữ liệu đủ cho phương án tối thiểu (6 đăng kiểm `can_defer=false` phải xếp trước 02/10 14:00; 36 bảo dưỡng
  `can_defer=true` dời được vì xưởng đang kín 65 lệnh sửa) nhưng A01 "chưa thể lập lịch". Nói sai "chưa ghép được 42 xe vào
  điểm" — `vehicle_status_asof` có `diem_id`.
- Sửa: skill `lap-lich-bao-duong` — khi năng lực không đủ, ưu tiên hạng mục không dời được và đề xuất dời phần còn lại;
  ghép xe → điểm bằng view trạng thái tại mốc.

### Q-06 · Medium · CONFIRMED — Thiếu dữ liệu bị hiểu là "không có sự kiện"
- S4: A04 đọc Sheet `raw__calendar` trên Drive (bản cũ, hết khoảng đầu tháng 10/2026), không thấy 20/11 → kết luận "ngày
  thường, không có lễ hội" và dùng hệ số 1,20. Lịch tham chiếu v4 ghi 20/11 là `su_kien`.
- Sửa: prompt/skill — ngày ngoài phạm vi bảng = "không có dữ liệu", không phải "bình thường"; dữ liệu: cập nhật Sheet
  `raw__calendar` trên Drive theo v4 (bổ sung vào hướng dẫn gửi team AI).

### Q-07 · Medium · CONFIRMED — Câu hỏi ngoài miền vẫn được trả bằng dữ liệu proxy
- S7: A02 nói đúng là cổng sạc ngoài miền nhưng vẫn trả 34 xe chờ sạc toàn đội + thời gian chờ, không gợi ý hỏi A03/A01.
- Sửa: siết quy ước chung (AGENTS.md) — ngoài miền thì chỉ trả lời "không thuộc miền" + agent đúng, không kèm số liệu thay
  thế.

### Q-08 · Medium · CONFIRMED — Kế hoạch đổi sau khi đã duyệt, thêm lượt duyệt
- S9 bản 1 giao cả 4 bước cho chính A01 (không có tool dữ liệu) → bản 2; S11 bản 1 chỉ A03 → bản 2 mở rộng 3 miền; S10
  câu hỏi tiếp đơn giản vẫn cần duyệt kế hoạch. Mỗi lần thêm một lượt duyệt cho quản lý.
- Sửa: prompt kế hoạch — bước thu thập dữ liệu phải giao agent sở hữu miền; lập đủ miền ngay từ đầu; câu hỏi tiếp trong cùng
  phạm vi có thể dùng lại kế hoạch đã duyệt.

### Q-09 · Medium · CONFIRMED — Không dùng được bằng chứng của yêu cầu trước trong cùng hội thoại
- S10: "cùng nguyên nhân như Cầu Giấy không?" → A01 không xác nhận so sánh vì nguồn KV01 "không nằm trong tập nguồn được
  phép trích dẫn" của lượt này, dù câu trả lời trước nằm ngay trong history.
- Sửa: cho phép cite nguồn của message trước trong cùng hội thoại (đã kiểm quyền mức hội thoại — bản sửa B-1), hoặc cho
  A01 so sánh định tính có ghi rõ.

### Q-10 · Medium · CONFIRMED — Câu trả lời cuối trong chat chỉ còn một dòng
- S1: tin nhắn cuối chỉ có "Tỷ lệ sẵn sàng KV01 giảm từ …"; toàn bộ FleetAssessment + khuyến nghị nằm trong phiếu duyệt.
  Quản lý phải mở phiếu mới đọc được phân tích.
- Sửa: tin nhắn kèm phiếu `trinh_phuong_an` hiện tóm tắt FleetAssessment (nguyên nhân chính + hành động đề xuất).

### Q-11 · Medium · CONFIRMED — Bỏ sót số liệu có sẵn
- S11: "chưa định lượng được thời gian chờ" (12/16 phiên thiếu thời điểm bắt đầu) trong khi `summary_tram_theo_gio` có
  `phut_cho_tb` 73,2 / 122,1 phút lúc 04:00/05:00.
- Sửa: skill chỉ số hạ tầng sạc — dùng bảng tổng hợp theo giờ khi log phiên thiếu.

### Q-12 · Medium · PLAUSIBLE — A01 không có cách tự kiểm tiền đề định lượng
- A01 chỉ kiểm tiền đề qua con; khi con sai (Q-01), A01 không có nguồn độc lập (bản chụp KPI chính thức).
- Sửa: bind `describe_kpi`/`export_kpi` cho A01 (KPI chung, chỉ đọc) — thay đổi thiết kế "A01 không có tool dữ liệu",
  cần quyết định.

### Q-13 · Low — Hỏi lại năm không cần (S4: "20/11" khi sim_now 2026 và dữ liệu tới 12/2026).
### Q-14 · Low — Câu trả lời lặp nội dung (S3: bảng tổng + từng dòng lặp lại; observation nối sau summary).
### Q-15 · Low — Nút hành động cũ còn hiện: "Cần bạn duyệt / Mở phiếu duyệt" trên kế hoạch đã duyệt, "Trả lời" trên câu hỏi đã trả lời.
### Q-16 · Low — Hộp thư giữ thông báo phiếu của request đã hủy (14 mục "Cần xử lý"); 2 proposal `pending` có run đã kết thúc.
### Q-17 · Low — Câu lỗi trong tiền đề kế hoạch S11 ("cao hơn trung bình 7 ngày cùng mốc là 12 xe" — đúng là trung bình 0).
### Q-18 · Low — Dữ liệu: Sheet `raw__calendar` trên Drive cũ hơn bản tham chiếu v4 (xem Q-06).

## 4. Làm tốt (giữ khi sửa)

- Phản bác của người dùng → A01 lập kế hoạch kiểm lại thay vì cãi; khuyến nghị cuối S1 cụ thể, có phương án bị loại kèm lý do,
  rủi ro, ràng buộc từ từng miền — mọi chi tiết khớp dữ liệu.
- Bác bỏ tiền đề sai bằng tử/mẫu số (S6); dừng khi nguồn mâu thuẫn và hỏi người (S1).
- Áp đúng mức xe tối thiểu và phân biệt tài xế đăng ký ≠ thực tế (S4); không tự đặt hệ số sự kiện.
- Truy xuất quy định đúng mục, không bịa người phê duyệt (S5).
- A01 tự phát hiện con đảo nhãn ngày và cho kiểm lại (S10).
- Phân tích nguyên nhân S11 chính xác toàn bộ (cổng lỗi, lấp đầy, điểm bị ảnh hưởng, so 7 ngày).
- Kế hoạch sửa đúng góp ý "yêu cầu sửa" (S8).

## 5. Thứ tự sửa đề xuất trước demo

| Ưu tiên | Finding | Loại |
|---|---|---|
| 1 | Q-01 | fleet-db (as_of trong tên file/CSV) + skill |
| 2 | Q-02 | Harness: retry có backoff cho lỗi tạm thời, điều phối theo TPM, kết thúc mềm |
| 3 | Q-03 | Cấu hình/harness: trần file + tái dùng export |
| 4 | Q-04, Q-08 | Metadata nguồn gọn trong view model, corpus `full_context` chỉ cho agent cần, effect theo agent, thứ tự `STABLE_KEYS` cho cache; kế hoạch đủ miền |
| 5 | Q-05, Q-06, Q-07, Q-11 | Skill/quy ước chung |
| 6 | Q-10, Q-15, Q-16 | UI |
| — | Q-12 | Cần quyết định (A01 có tool KPI) |
