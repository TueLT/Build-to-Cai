# Đánh giá hội thoại mới (Spec 055) — vai quản lý đội xe và trưởng xưởng (04/10/2026)

Phiên kiểm thử tự động theo lịch 07:15 ngày 04/10/2026 trên `main` có Spec 055 (`8feaffb`), Template GSM, đồng hồ dữ liệu
29/09 06:10. Thước đo UX: Grok Bot ở tầng platform (phòng, `@`, bàn giao giữa agent), Claude Code ở trải nghiệm inline
(dòng việc, dòng trạng thái "⎿", bấm để xem agent làm gì). Model thật (`gpt-5.6-terra` cho A01, `gpt-5.6-luna` cho A02–A04).

**Giới hạn của phiên:** cửa sổ Chrome bị thu nhỏ/khóa màn hình từ khoảng 07:25 (`outerWidth` 158, `visibilityState`
hidden, không resize được). Phần UI chỉ kiểm bằng mắt cho S1 (07:19–07:25); các kịch bản sau chạy qua đúng các route mà
web gọi (`X-Dev-User`), đối chiếu bằng DB (`messages`, `runs`, `run_steps`, `run_usage`, `audit_events`, `notifications`).
LangSmith nằm trong cùng cửa sổ nên không mở được; token lấy từ `run_usage`.

## 1. Tóm tắt

- **Spec 055 chạy được end-to-end với model thật:** dòng việc + khung việc, câu tiến độ của con, điều hướng một con,
  Dừng một con, hàng đợi theo requester, `@A02` giao thẳng, phòng theo role, hai người song song, xem riêng, agent hỏi
  thành viên (`ask_member`), phiếu duyệt chỉ người duyệt bấm được, bộ duyệt tự động trong phòng, tóm tắt hội thoại.
- **Chất lượng câu trả lời tốt:** mọi số liệu đối chiếu đúng dữ liệu (KV01 116→100/136; KV02 114→100/132; KV03
  110→100/132; 8 xe chờ MP001, 2/điểm), có nguồn, bảng "Việc nên làm" có bộ phận và công thức, "Chưa xác minh" trung thực.
  A01 bác phạm vi không có (Hoàn Kiếm) và liệt kê lựa chọn hợp lệ.
- **Token giảm:** S1 872k (03/10: 1,09M, −20%), 64% input là cache.
- **Sửa trong phiên (chưa commit):** 4 lỗi platform (nguồn của câu trả lời trực tiếp, điều hướng con bị mất ở câu trả
  lời cuối, A01 giao lại việc requester đã Dừng, ID máy trong dòng trạng thái) và 2 chỗ Template (quyền đọc corpus của
  trưởng xưởng, cách A01 hỏi thành viên). Đã kiểm lại 3 lỗi đầu bằng model thật.
- **Cần Project Lead quyết:** "Chia sẻ với nhóm" không có tác dụng (U-01), Q33 (trần compaction), Q34 (trưởng xưởng gọi
  A01).

## 2. Bảng kịch bản

| # | Nơi | Người | Câu | Kết quả | Thời gian | Token (in / cache / out · bước) |
|---|---|---|---|---|---|---|
| S1 | Hội thoại riêng | Quản lý | S1 Cầu Giấy: nguyên nhân + phương án | Đúng; 24/36 sửa chữa (+13), MP001 tồn 0 / lead time 17 ngày, +2,94 điểm nếu 4 xe bàn giao; 8 nguồn | 9 ph 50 (câu tiến độ đầu sau 14 s) | 872k / 556k / 25k · 30 |
| R1 | Phòng | Quản lý | Ba Đình có giảm như Cầu Giấy? | Đúng 114/132 → 100/132; sửa chữa 21/32 | 4 ph 15 | 237k / 156k / 7,5k · 10 |
| R2 | Phòng | Trưởng xưởng | `@A02` 3 xe hết đăng kiểm được làm gì | Lần 1 kẹt chờ quyền (U-03) → sửa Template → đúng (khóa tới khi kiểm định đạt + hồ sơ mới công bố); **không có nguồn** (P-01) | ~1 ph 40 | — |
| R3 | Phòng | Quản lý (xếp hàng sau R1) | Xe chờ phụ tùng KV01 theo điểm | Đúng 8 xe, 2/điểm, kèm mã xe | ~1 ph 30 | — |
| R4 | Phòng | Quản lý | KV01 cả 3 miền + hỏi Trưởng xưởng | `ask_member` → trưởng xưởng trả lời → A01 ghép và nêu mâu thuẫn với hệ thống (18:00); xem riêng bật | 10 ph 18 | 600k / 400k / 20k · 22 |
| R5 | Hội thoại riêng | Quản lý | Tuần này KV01 có vấn đề gì (Dừng A04) | A04 dừng sau 4 s; câu trả lời đúng, dùng được lượt S1; A01 **giao lại A04** (P-03) | 9 ph 09 | 659k / 412k / 23k · 22 |
| R6 | Phòng | Quản lý (Tự động) | Giao xưởng bàn giao TX0361–TX0364 | Bộ duyệt tự động duyệt; "Đã tự duyệt" hiện trong phòng; trưởng xưởng nhận task + thông báo | 1 ph 20 | — |
| R7 | Phòng | Quản lý (Duyệt kế hoạch trước) | Giao xưởng đặt lịch kiểm định | Phiếu hiện cho cả phòng, `approver_ref` = quản lý; trưởng xưởng bấm duyệt → 403 `actor_not_approver`; quản lý duyệt → 202 | — | — |
| R8 | Hội thoại riêng | Quản lý | Gộp 3 việc ưu tiên (ngưỡng compaction hạ 1%/2%) | Tóm tắt nền chạy (2 bản, giữ số + nguồn); câu trả lời mất mã xe (U-07) | ~1 ph | — |
| V1 | Phòng | Trưởng xưởng | `@A02` điều kiện nhận ca TX0364 | Kiểm lại P-01 sau sửa: 4 nguồn (export + 2 corpus) | ~1 ph 20 | — |
| V2 | Phòng | Quản lý | Hoàn Kiếm → (A01 hỏi lại) Đống Đa; điều hướng A02 | A01 liệt kê KV01–KV03; điều hướng A02 tách theo D09–D12 → **có trong câu trả lời cuối** (kiểm lại P-02) | 3 ph | 280k / 222k / 5k · 11 |

## 3. Hành vi tốt (giữ)

- **Inline kiểu Claude Code (S1, nhìn trên UI):** dòng việc "● A01 → @A02 Tình trạng xe · <objective>" xuất hiện đúng lúc
  giao, dòng phụ "⎿ đang chạy · <tool> · N bước"; ba con song song là ba dòng liên tiếp; chip "tiếp nối việc trước" ở lần
  giao lại A02; bấm dòng việc mở khung việc (Giao bởi / Cho / Trạng thái / việc được giao / câu tiến độ / kết quả); nút
  Điều hướng và Dừng trên dòng việc, trong khung việc và ở dải trên ô soạn.
- **Tầng platform kiểu Grok Bot:** sidebar có mục "Phòng · Điều hành đội xe · 2 người · 4 agent"; câu tiến độ của con dạng
  "A02 Tình trạng xe → @A01 Quản lý đội xe: …"; thông báo `room.question` cho người được hỏi, `task.assigned` khi effect
  được duyệt.
- **Governance đúng ở mọi nhánh đã thử:** người không có role của phòng (giám đốc, admin, người không role) → `GET /rooms`
  rỗng, đọc tin phòng 404 (audit membership); trưởng xưởng gửi A01 → 403 (Q34); trưởng xưởng điều hướng việc của quản lý →
  403 `request_not_owner`; chia sẻ tin của người khác → 403 `message_not_requester`; duyệt phiếu không phải của mình → 403
  `actor_not_approver`; corpus không đọc được → `knowledge.retrieve` deny có audit.
- **Hàng đợi theo requester (Q25):** tin thứ hai của quản lý khi việc đầu đang chạy → `queued`, chạy ngay khi việc đầu xong;
  việc của trưởng xưởng chạy song song (cần ≥ 2 worker, xem O-01).
- **Điều hướng có tác dụng:** sau chỉ dẫn, bước kế của A02 nói rõ đang làm theo (R1: "tách theo D05–D08 và đối chiếu mã
  phụ tùng").
- **Hỏi thành viên + mâu thuẫn dữ liệu (R4):** A01 ghi "Trưởng xưởng báo TX0361–TX0363 xong trước 08:30, TX0364 dự kiến
  09:15; nhưng lệnh hệ thống vẫn ghi 18:00" và không cam kết khi chưa có biên bản.
- **Xem riêng (R4):** câu trả lời trích corpus trạm sạc/điều phối → `visibility = private`; trưởng xưởng thấy "A01 Quản lý
  đội xe đã trả lời riêng cho Quản lý phụ trách đội xe."
- **Compaction (R8, ngưỡng hạ tạm):** job nền bằng `gpt-5.6-luna`, bản tóm tắt giữ số (116→100/136, 24/36, MP001 lead
  time 17 ngày) kèm handle nguồn và requester, `GET /conversations/{id}/summaries` trả đúng.
- **Lịch sử giúp A01:** trong hội thoại riêng đã có S1, R5 giao việc sau ~30 s (không phải dò lại danh mục địa lý).

## 4. Finding

### Đã sửa trong phiên (code/Template — chưa commit, xem §5)

**P-01 · High · ĐÃ SỬA — Câu trả lời trực tiếp của agent chuyên môn không có nguồn.** `@A02` trong phòng (R2): report có
nguồn ở mọi observation nhưng `messages.source_refs = []` → "Chi tiết & nguồn" trống, history lượt sau không có lineage
để kiểm quyền. Nguyên nhân: run gốc chỉ lấy `outcome.source_refs` do model khai (`graphs.py` `complete`); A01 không lộ lỗi
vì nguồn đến từ kết quả con. Sửa: run gốc thêm SourceRef của nguồn chính nó đã cite trong report (`own_cited_source_refs`).
Kiểm lại V1: 4 nguồn.

**P-02 · High · ĐÃ SỬA — Điều hướng một con không tới câu trả lời cuối.** R1: A02 làm theo chỉ dẫn (bảng chờ phụ tùng theo
D05–D08, mã MP001) nhưng A01 bỏ phần đó. Sửa: `ChildResult.requester_guidance` (lấy từ history của run con) + một câu
trong prompt delegate + một dòng chỉ dẫn A01. Kiểm lại V2: câu trả lời cuối có bảng D09–D12 "theo yêu cầu tách chi tiết".

**P-03 · Medium · ĐÃ SỬA (chưa kiểm lại bằng model thật) — A01 giao lại việc requester vừa Dừng.** R5: Dừng A04 → A01
giao A04 lần nữa. Sửa: prompt delegate "partial.reason = stopped_by_user: không giao lại phần đó, trả lời bằng phần đã có
và nêu phần bị dừng".

**P-04 · Low · ĐÃ SỬA — ID máy trong dòng trạng thái.** "⎿ … gọi sheets_outline 1mvag9iJSDa1rbKVoojC_z2VT5r24vSu4H_v-DV1g?sk".
Sửa: `tool_activity_label` bỏ đối số là ID dài không khoảng trắng; tên tool và đối số đọc được vẫn hiện.

**T-01 · High · ĐÃ SỬA (Template) — Trưởng xưởng được hỏi A02 nhưng không đọc được corpus của A02.** `roles.yaml` cho
`truong-xuong` `agent.execute` trên A02 ("có thể hỏi A02 về tình trạng xe") nhưng `readers` của `gsm-quy-dinh-chung`,
`gsm-doi-xe`, `gsm-ky-thuat` không có role này → run chờ quyền, trả lời "đã được cấp quyền" vẫn chờ lại (U-03). Sửa:
thêm `truong-xuong` vào `readers` của ba corpus đó (không thêm trạm sạc, điều phối, kế hoạch, cảnh báo).

**T-02 · Medium · ĐÃ SỬA (Template, chưa kiểm lại) — A01 hỏi thành viên trước khi tra dữ liệu.** R4: bước 2 A01 gọi
`ask_member` hỏi "mã xe và thời điểm…" — mã xe dữ liệu đã có; cả cây chờ người 3 phút rồi mới giao việc. Sửa chỉ dẫn A01:
giao việc cho agent chuyên môn trước, có kết quả rồi mới hỏi, nêu sẵn đối tượng đã biết, chỉ hỏi phần dữ liệu không có
hoặc mâu thuẫn.

### Cần quyết định / sửa hệ thống (báo Project Lead)

**U-01 · High — "Chia sẻ với nhóm" không có tác dụng.** R4: quản lý chia sẻ (200, `visibility = room`) nhưng trưởng xưởng
vẫn thấy "Nội dung này không còn khả dụng với quyền truy cập hiện tại." — kiểm quyền nguồn lúc đọc (mỗi người xem) vẫn
che tin vì trưởng xưởng không đọc được corpus trạm sạc/điều phối. Spec 055 Q10.4 (kiểu Copilot: người hỏi chọn chia sẻ)
mâu thuẫn với quy tắc "không đưa nội dung dựa trên nguồn bị thu hồi/không có quyền". **Cần quyết định:** chia sẻ có được
tiết lộ câu trả lời dẫn xuất cho người không đọc được nguồn không (ghi audit "chia sẻ bởi <requester>"), hay bỏ nút Chia
sẻ khi có thành viên thiếu quyền (chỉ còn "Giữ riêng" + gợi ý cấp quyền)?

  *Cập nhật 06/10/2026 (issue #109):* đã cài phương án đầu — chia sẻ có xác nhận của requester, người thiếu quyền đọc được chữ
  của câu trả lời (không kèm nguồn), có audit `message.share`. Xem Spec 055 §6; vẫn chờ Project Lead duyệt chính sách.

**U-02 · Medium — Nguồn của tin gồm cả lời gọi thăm dò không được cite.** R4 có 43 nguồn, R5 47 (gồm `describe_*`,
`drive_search`, `sheets_outline`). `_publish_message` gom mọi SourceRef trong kết quả con, không chỉ nguồn được cite.
"Chi tiết & nguồn · 43 nguồn" khó đọc; nên chỉ giữ nguồn có trong `citations`/report (lineage đầy đủ vẫn ở run).

**U-03 · Medium — Chờ quyền không nói thiếu gì và vòng lặp trả lời.** Tin "Tác vụ đang thiếu quyền truy cập. Vui lòng nhờ
người có thẩm quyền xử lý quyền…" không nêu corpus nào, ai cấp được; người dùng trả lời → run kiểm lại trên cấu hình đã pin
(Template cũ) nên chờ lại mãi. Nên nêu tên nguồn/corpus và role cấp được, và nói rõ "đổi quyền chỉ áp cho yêu cầu mới".

**U-04 · Medium — Luồng chính đông câu tiến độ.** S1: 5 câu của A01 + 3 dòng việc + ~9 câu "A0x → @A01" xen kẽ; quy tắc
gộp chỉ gộp câu liên tiếp của cùng một con, các con xen nhau nên không gộp. Theo Claude Code, câu tiến độ của con nên nằm ở
dòng "⎿" của dòng việc (và đầy đủ trong khung việc), luồng chính chỉ còn câu hỏi/đáp con ↔ cha, điều hướng, kết quả.

**U-05 · Low — Dòng trạng thái lặp.** Khối cuối "A02 Tình trạng xe: đang suy nghĩ… · 0/1 việc xong" lặp dòng phụ của dòng
việc ngay phía trên.

**U-06 · Low — Mốc dữ liệu không thống nhất giữa các câu.** R4 dùng snapshot 06:10 (98/136, 24/38) trong khi S1, R5 và kịch
bản demo dùng 06:00 (100/136, 24/36). Câu hỏi không nêu giờ; nên quy ước "đầu ca = mốc 06:00" trong chỉ dẫn hoặc skill để
số trong demo nhất quán.

**U-07 · Low — Tóm tắt lần hai làm mất chi tiết.** Bản tóm tắt thứ hai tóm lại bản thứ nhất: "TX0361–TX0364" thành "nhóm xe
chờ bàn giao", "D01 thiếu 4 tài xế" thành "điểm có thiếu hụt"; câu trả lời R8 không còn mã xe/điểm. Nên tóm tắt từ tin gốc
(không tóm bản tóm tắt) hoặc giữ nguyên dòng cũ khi gộp.

**O-01 · Ops — Song song theo requester cần ≥ 2 worker.** Một worker xử lý một request một lúc; với một worker, việc 10 phút
của quản lý chặn câu hỏi của trưởng xưởng (đã thấy, mở thêm worker thì chạy song song). `dev:all` mặc định 2 ở local;
demo/production cần đặt `CAI_WORKER_COUNT` theo số người dùng đồng thời.

**O-02 · Ops — Worker cũ dead-letter khi `models.json` đổi.** Worker chạy code trước Spec 055 đọc `models.json` mới →
`max_input_tokens` "extra_forbidden" → `req_5d77830c…` dead letter lúc 06:09 (trước phiên). Sau khi pull phải khởi động
lại worker (đã ghi trong kịch bản demo; nên kiểm phiên bản cấu hình lúc worker khởi động).

**Q33 (nhắc lại, có số mới) — Ngưỡng compaction theo % cửa sổ không dùng được với model 1M.** Ngân sách mỗi run là 400k
token, cả cây 1,2M / 900 s (`/settings/model`), trong khi ngưỡng mềm 50% × 1,05M = 525k token history — run hết ngân sách
trước khi compaction chạy. Đơn vị % nguyên quá thô (1% = 10,5k). Đề xuất cũ: mềm = min(50%, 100k), cứng = min(75%, 150k).

**Q34 (nhắc lại) — Trưởng xưởng gửi tin không `@` trong phòng → 403.** Tin không nhắc ai đi tới A01 mà trưởng xưởng không
có `agent.execute` trên A01; UI cần chặn trước (gợi ý `@A02`) hoặc Template cấp quyền.

**Khác (chưa sửa):** A01 mất 3–6 bước (~1–1,5 phút) dò danh mục địa lý bằng `drive_search` ở mỗi hội thoại mới (R1, R4);
có thể thêm vào skill tên Sheet danh mục để đọc thẳng. Bản tóm tắt R8 do ngưỡng hạ tạm, không phản ánh ngưỡng thật.

## 5. Thay đổi trong phiên (chưa commit)

| File | Thay đổi | Lý do |
|---|---|---|
| `backend/harness/coordination/graphs.py` | `own_cited_source_refs`; `complete` thêm SourceRef của nguồn run gốc tự cite | P-01 |
| `backend/harness/runtime/types.py` | `ChildResult.requester_guidance: list[str] = []` | P-02 |
| `backend/harness/runtime/messages.py` | `requester_guidance(history)` lấy chữ chỉ dẫn từ dòng `run.guidance` | P-02 |
| `backend/harness/coordination/orchestrator.py` | `_deliver_to_parent` điền `requester_guidance` | P-02 |
| `backend/harness/runtime/native_protocol.py` | Prompt delegate: `requester_guidance` phải vào câu trả lời cuối; `stopped_by_user` không giao lại | P-02, P-03 |
| `backend/harness/runtime/progress.py` | `_opaque_id`: bỏ đối số là ID máy khỏi nhãn hoạt động | P-04 |
| `templates/green_sm_fleet/corpora.yaml` | `truong-xuong` vào `readers` của `gsm-quy-dinh-chung`, `gsm-doi-xe`, `gsm-ky-thuat` | T-01 (mở rộng quyền đọc — cần Project Lead xác nhận) |
| `templates/green_sm_fleet/agents/gsm-quan-ly-doi-xe.yaml` | Hai gạch đầu dòng: giữ phần requester điều hướng; giao việc trước rồi mới `ask_member`, chỉ hỏi phần dữ liệu không có | P-02, T-02 |
| `backend/tests/unit/test_run_steering.py` | Test `requester_guidance` | P-02 |
| `backend/tests/unit/test_context_window.py` | Test `own_cited_source_refs` | P-01 |
| `backend/tests/unit/test_live_progress.py` | Test ẩn ID máy trong nhãn | P-04 |
| `backend/tests/integration/test_green_sm_flow.py` | Hai assert: nguồn sandbox của tin gồm cả lần chạy code của A01 (đúng với chú thích sẵn có của test) | P-01 |

Thay đổi trạng thái môi trường local (không trong repo): migrate tới 0050; Template GSM seed v22 → v24; API và worker
của phiên khởi động lại (2 worker, log `%TEMP%\cai_dev_worker9.log`, `cai_dev_worker10.log`); org `org-green-sm`:
`compaction_soft/hard_pct` 50/75 → 3/6 → 1/2 → **50/75** (đã trả lại); chế độ duyệt của quản lý auto → plan_first →
**auto** (đã trả lại); phòng "Điều hành đội xe" có tin thử nghiệm của hai người.

Kiểm chứng: `npm run test:api` 1702 passed, 3 skipped. Integration liên quan (`test_basic_chat`, `test_source_handles_store`,
`test_history_file_sources`, `test_run_steering_flow`, `test_agent_threads`, `test_green_sm_flow`, `test_rooms`,
`test_live_progress_messages`, `test_history_compaction_flow`, `test_child_parent_dialogue_flow`) xanh;
`test_child_parent_dialogue_flow` lỗi một lần khi chạy chung lô, chạy riêng 1/1 passed (giống lệ thuộc thứ tự slice agent
đã báo). `export_contracts --check` khớp. Không đổi web nên chưa chạy `npm test`/build.

## 6. Chưa kiểm

- UI bằng mắt cho phòng (chip "cho <Người>", huy hiệu requester, lọc theo người, thẻ xem riêng, mốc "Đã tóm tắt", nút Áp
  dụng) — trình duyệt bị thu nhỏ từ 07:25.
- P-03 và T-02 với model thật (đã sửa sau khi quan sát).
- Acceptance 13 (S10 "cùng nguyên nhân" bằng con nhớ việc cũ) chỉ gián tiếp: R5 dùng đúng kết quả lượt S1 trong cùng hội
  thoại; chưa chạy đúng câu S10.
- `eval_long_history.py` với model thật.
