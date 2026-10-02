# Audit hành vi harness (01/10/2026)

> Tiến độ: đã kiểm 20/20 khu vực (đến khu vực E20); đã điền đủ tóm tắt, khoảng trống test, câu hỏi mở.

> Phạm vi: checkout chính `main` @ 6487ba6 cộng các sửa nhỏ chưa commit của Project Lead (`backend/harness/runtime/openai_model.py`, `backend/integrations/mcp_gateway.py` `normalize_args`, `tools/mcp_fleet_db/server.py` `parse_filters`, prompt Template `green_sm_fleet`). Không tính `.claude/worktrees/*` (Spec 036–039 đang làm). Audit chỉ đọc: không sửa code, cấu hình, Template hay test. Bằng chứng runtime lấy bằng SELECT chỉ đọc trên DB dev `cai_try`; chỉ ghi id/mã lỗi, không chép nội dung hội thoại.
>
> Lưu ý phiên bản: trong lúc audit, checkout chính đã chuyển sang `7e2da00` và có thay đổi của Spec 036 (run budgets) và 038 (LangSmith tracing) được đưa vào cây làm việc (đang có xung đột ở `backend/harness/coordination/runner.py`, `docs/implementation/platform-core.md`). Mọi `file:line` trong báo cáo ứng với cây trước thay đổi đó (6487ba6 + diff nhỏ); `graphs.py`, `orchestrator.py`, `runner.py`, `openai_model.py`, `mcp_gateway.py` đã đổi nên cần đối chiếu lại số dòng, nhất là D-2 (036) và A-8 (038).
>
> Nhãn: **CONFIRMED** = đã lần theo code path (hoặc tái hiện); **PLAUSIBLE** = cần repro runtime để chắc chắn.

## 1. Tóm tắt

**25 finding:** Critical 0 · High 3 · Medium 7 · Low 15. CONFIRMED 21, PLAUSIBLE 4 (A-2, A-3, D-3, C-8). Khu vực không có finding: B9, B10, D17, E20; A4, B8, C14 chỉ có finding Low.

Rủi ro lớn nhất:

1. **C-1 (High) — crash sau khi approve có thể ghi ra ngoài hai lần.** Lượt lỗi/crash khi run đang `running` không resume từ checkpoint mà đóng cây và chạy lại request bằng run mới (quyết định B3/B5, lệch Spec 003 §3). Effect đã duyệt kẹt `executing`, không thành `unconfirmed`; run mới có `effect_key` mới nên idempotency không chặn được lần duyệt thứ hai. Reply/approval đã nhận cũng mất.
2. **D-1 (High) — delegate lại với `delegation_key` cũ trả kết quả cũ.** Assignment idempotent theo key do model đặt; lượt delegate thứ hai trong cùng run âm thầm nhận kết quả vòng trước (đã repro in-memory).
3. **B-1 (High) — file của lượt trước khóa cuộc hội thoại.** Nguồn `file:` trong history qua bộ lọc viewer nhưng bị kiểm execution deny (`file_not_offered`), mọi lượt sau của cùng agent rơi vào wait access mà reply không gỡ được.
4. **A-1, A-2, A-3 (Medium) — trạng thái kẹt và race ở worker.** Reply bị deny được thử lại mãi; mất lease không dừng lượt cũ và ghi trạng thái cuối không CAS (có thể nhả slot của request khác); expire/retire không atomic có thể chặn conversation vĩnh viễn.
5. **Diff chưa commit (C-2, C-3).** Bỏ `code_interpreter` khi không có file nhưng vẫn mở/tạo container mỗi lượt (provider lỗi vẫn làm lượt fail); `normalize_args` làm chặn "bước đã bị từ chối" có thể bị lách bằng biến thể dạng args. Diff an toàn cho tool ghi và không gây drift.

Bất biến governance chính (requester ∩ agent ∩ task, kiểm trước mỗi lượt model; delegation không tăng quyền; chỉ con người duyệt; approval thuộc coordinator con; reply đúng wait/revision, resume cùng run ở đường thường) đều giữ trên code path đã lần, trừ C-6 (đính kèm vào model lượt đầu trước khi kiểm quyền file).

## 2. Bảng finding

| ID | Mức | Khu vực | Tóm tắt | `file:line` | Kịch bản lỗi | Trạng thái | Đề xuất sửa | Spec đang làm |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| C-1 | High | C12 (cũng A2/A3) | Worker crash/lỗi trong lượt đang `running` (kể cả giữa `apply_effect` sau khi đã duyệt) không resume từ checkpoint: đóng cả cây `worker_interrupted` rồi requeue request thành **run mới**; idempotency theo `effect_key` và tín hiệu `effect_outcome_unconfirmed` không bao giờ được dùng trên đường này | `coordination/orchestrator.py:329-353` (`decide` → `_advance(fail_on_error=False)` raise), `:578-586`; `coordination/worker.py:187-209`, `:237-266` (`_close_runs` + `requeue_locked`); `persistence/effect.py:243-292`; `graphs.py:153-160` | Người duyệt approve một effect tool; `PgEffectPort` commit `executing` rồi gọi MCP write; process chết (hoặc lease mất) trước transaction 2/checkpoint → effect kẹt `executing` mãi, không thành `unconfirmed`; run thành `failed/worker_interrupted`; request chạy lại với run_id mới → `effect_key` mới → agent đề xuất lại đúng thao tác ghi; người duyệt approve lần nữa → ghi ra ngoài **hai lần**. Effect task/notification tương tự (task trùng). Trái Spec 003 §3 ("Resume wait/crash dùng cùng run/thread") và §6 ("không duplicate report/task/notification"). `retry_from_checkpoint` chỉ được gọi từ test (`test_harness_topology.py:632`). Cùng đường này với lượt resume sau reply/approval: reply hoặc decision của người dùng không có trong history của run mới, toàn bộ lượt model/tool chạy lại, chat hiện output trùng và approval bị hỏi lại. "Chạy lại bằng run mới" là quyết định B3/B5 ghi trong docstring `worker.py:6-14`; lỗi nằm ở hệ quả với effect đã duyệt và với reply/approval đã nhận | CONFIRMED (lần code; chưa repro runtime) | Trong `_recover_locked`, resume run đã qua approval từ checkpoint thay vì requeue; tối thiểu đánh dấu effect `executing` của run bị đóng là `unconfirmed`, hiện cho người dùng, và không tự requeue sau khi effect đã được duyệt; thêm test crash ở mức worker | |
| D-1 | High | D15 (cũng A1) | Delegate lần hai trong cùng run với `delegation_key` đã dùng không tạo con mới; run cha được resume bằng kết quả cũ như thể đã trả lời câu hỏi mới | `coordination/orchestrator.py:776-832` (`_record_assignments`), `persistence/harness_stores.py:217-235` (`ON CONFLICT DO NOTHING` theo org+parent+key), `graphs.py:692-705`, `harness/runtime/types.py:360-366`, `coordination/worker.py:611-650` | Run cha delegate key `x` (objective 1), synthesize, rồi delegate lại key `x` với objective 2 (hoặc target khác) → `create` trả assignment cũ đã `completed`, `dispatch_pending` không có gì để dispatch, cha nằm `waiting_children` tới vòng quét `resume_completed_assignments` → resume với kết quả vòng 1; `await_children` chỉ kiểm expected ⊆ received nên qua. Key do model tự đặt, mang nghĩa (DB thật: `demand_by_point_shift`, `charging_planning_capacity`) nên dễ trùng; validator chỉ kiểm trùng trong một outcome. Trái Spec 003 §2 "cùng key khác payload là conflict, không overwrite" — ở đây không báo conflict mà âm thầm dùng kết quả cũ | CONFIRMED (repro in-memory trong scratch: con chỉ được gọi với objective vòng 1, cha `succeeded` với câu trả lời vòng 1; DB chưa có run delegate hai lần) | Key do server dựng theo lượt delegate (ví dụ số bước + key của model), hoặc trả model sửa khi key đã có kết quả trong run; giữ idempotent cho đường access-retry ghi lại cùng vòng | |
| B-1 | High | B6/B7 | File đính kèm đã được cite ở lượt trước làm run lượt sau của cùng agent rơi vào wait access không bao giờ thoát | `persistence/harness_stores.py:146-162`, `harness/runtime/context_access.py:80-82`, `task_services/platform.py:225-255`, `persistence/conversation_files.py:218-270` | Lượt 1: người dùng đính kèm CSV, agent (hoặc con của nó) đọc/cite `file:cf_x` → message cuối lưu SourceRef `file:cf_x` trong `messages.source_refs`. Lượt 2 cùng conversation, cùng agent: `history_for_request` kiểm bằng viewer (không run_id) nên giữ message; `AuthorizedContextModel` kiểm lại với execution context có `run_id` → `_authorize_file_source` đòi file thuộc `visible_in_tree(run mới)` → `Denied("file_not_offered")` → mọi lượt model thành wait access; reply chỉ retry với cùng kết quả. Kéo dài tới khi message rơi khỏi `CAI_CONTEXT_HISTORY_MESSAGES/_CHARS` | CONFIRMED (lần code; `cai_try` chưa có upload nên chưa repro runtime) | Nguồn `file:` trong history kiểm ở mức hội thoại (owner + `conversation.read`), không theo `visible_in_tree`; hoặc bỏ message history có nguồn bị deny thay vì dừng cả run | |
| A-1 | Medium | A3/D18 | Reply đã ghi nhưng lần authorize lại lúc resume bị deny được thử lại mãi mỗi vòng worker, mỗi lần ghi thêm audit deny; run kẹt `waiting_human` | `coordination/worker.py:508-524`, `:551-552` (`except (Denied, InvalidRunState): return None`), `:198-209` (`end_pass` đặt lại attempts), `task_services/platform.py:221-222` | Requester reply rồi mất `agent.execute`/`conversation.read` trước khi worker resume → mỗi vòng: query vẫn chọn reply (wait_id/revision còn khớp), authorize deny + audit, `end_pass` reset attempts → không bao giờ dead letter. Run giữ slot conversation vô hạn (wait input không có TTL), người dùng không reply lại được (một reply mỗi wait); chỉ thoát bằng hủy (Spec 030). Đường intake (`worker.py:708-714`) thì kết thúc request khi deny | CONFIRMED (lần code) | Khi deny: đóng cây run + request với mã rõ (như intake) hoặc đánh dấu reply bị từ chối | |
| A-2 | Medium | A2/A3 (cũng D15) | Mất lease không dừng lượt (`LeaseHeartbeat.lost` chỉ được ghi, không ai đọc) và các lần ghi trạng thái cuối/wait trong `_advance` không CAS | `coordination/worker.py:79-104`, `:157`, `:202`, `:832-849`; `coordination/orchestrator.py:587`, `:639-647`, `:655-657` | (a) Worker A treo/mất kết nối DB > ⅔ lease → worker B reclaim, đóng cây `worker_interrupted`, requeue, chạy run mới; A vẫn chạy model/tool trên cây cũ, ghi đè `failed`→`succeeded` (đăng thêm một message cuối), rồi `_release_request` đọc version hiện tại và `finish` request mà B đang chạy → slot nhả, request kế tiếp của cùng conversation chạy song song (Spec 003 cấm). (b) Khi dispatch song song, `_stop_tree` của nhánh anh em đánh dấu con B `failed` trong lúc B đang ở lượt cuối → B ghi `succeeded` đè lên và đăng message sau khi cây đã fail | PLAUSIBLE (lần code; cần ép lease hết hạn / race để repro) | Kiểm `lost` giữa các node (hoặc cancel token); CAS ghi trạng thái cuối/wait với `expected_status={"running"}`; `finish` request chỉ theo version/attempt của chính lượt | |
| A-3 | Medium | A2/A3 | Proposal hết hạn và retire GRAPH_VERSION đóng run ngoài transaction của request; lỗi sau đó để request `active` với lease NULL mãi | `coordination/worker.py:291-300` (`_close_runs` → mỗi run một transaction `PgRunStore.update`), `:401-439` (`_expire_approval`), `:477-506` (`_retire_root`) | `_close_runs` commit run gốc thành terminal, sau đó `fail_locked`/audit/notification trên `conn` đang khóa gặp lỗi (DB chập chờn, unique violation) → rollback phần request. Reclaim cần lease khác NULL; query expire/retire chỉ chọn run gốc chưa terminal; `blocking_state` báo "running" nên nút hủy trả 409 → conversation bị chặn vĩnh viễn | PLAUSIBLE (cần fault injection) | Dùng `close_run_tree(conn, …)` (`persistence/run_tree.py:56`) trong cùng transaction như `cancel_waiting_request` đã làm; thêm vòng quét "request active + lease NULL + run gốc terminal" | |
| D-2 | Medium | D16 | Các con có thể tiêu hết tree budget trước khi run gốc synthesize → cả cây `failed`, không có câu trả lời | `graphs.py:239-249`, `orchestrator.py:658-660` (`_stop_tree`), `runtime_config.py:129-140`, `persistence/harness_stores.py:101-131` | Mặc định 16 lượt/run, 48 lượt/cây; ba con có thể dùng ≥ 46 → lượt synthesize của gốc trả `tree_budget_exceeded` → `_stop_tree` fail mọi run, run failed không đăng message. Ca thật `run_e4987…`: đã dùng 32/48 (gốc 2, con 14/8/8) khớp `run_tree_budgets`; con đang chờ reply đã dùng 14/16, một lần repair output sai tốn 2 → nhiều khả năng `loop_budget_exceeded`, gốc synthesize với 1/3 con thành công | CONFIRMED (code + số liệu DB) | Giữ phần budget dành cho synthesize của gốc; hạ cấp thành kết quả từng phần thay vì fail cả cây | addressed by 036 |
| D-3 | Medium | D19 | Routine tick chỉ chạy giữa các lượt worker; occurrence đến hạn trong lúc một lượt dài đang chạy bị ghi `skipped` | `coordination/runner.py:676-695`, `task_services/routines.py:278-288` (cửa sổ `now < due + 1 phút`) | Một lượt resume trong ca thật chạy ~3,6 phút; `CAI_WORKER_COUNT` mặc định 1 ngoài `local` → routine có hạn trong khoảng đó bị `skipped`, không chạy bù. 6 occurrence `skipped` trong `cai_try` trùng lúc không có worker nên chưa chứng minh trường hợp này | PLAUSIBLE (lần code; chưa repro) | Chạy tick trên timer riêng của leader, hoặc cho cửa sổ trễ khi worker bận (khác với downtime) | |
| C-2 | Medium | C13 (diff chưa commit) | Diff mới chỉ gắn `code_interpreter` khi sandbox có file, nhưng `sandbox.open(...)` vẫn chạy mỗi lượt trước điều kiện đó | `harness/runtime/openai_model.py:299-304`, `:322-323` | Agent bind `code_sandbox`, run chưa có file: mỗi lượt vẫn `visible_files` → `attach_conversation_files` (ghi DB) → `prepare` (tạo container lần đầu, `containers.retrieve` các lần sau) → `save_container`. Provider containers lỗi → lượt `failed` với `sandbox_unavailable` dù request không gửi tool sandbox; mỗi run vẫn tạo một container rỗng (run gốc `run_e4987…` có container `attached={}`). No-op vẫn xảy ra khi có file: trong cây đó 17 lần chạy, 15 lần < 60 ký tự (`# no-op`, `print("noop")`), 1/4 lần có file là `# no-op` → riêng prompt không đủ | CONFIRMED (lần code + SELECT) | Tính `allowed_files` trước; rỗng thì bỏ qua hẳn `prepare/open`; thêm unit test "bind + không file → không tools/include" | |
| B-3 | Medium | B6/E20 | Audit `authorization:source.read` tăng xấp xỉ bậc hai theo số lượt model; nửa số dòng không có `run_id` nên trông như người dùng tự đọc nguồn | `harness/runtime/context_access.py:52-53`, `:64-82` | Trước mỗi lượt model, mọi `source_id` trong context được authorize 2 lần (viewer không run_id + execution), mỗi lần một lượt evaluator + insert audit. Cây `run_e4987…` (32 lượt model) sinh 986 dòng; toàn DB 1657 dòng, 815 dòng không `run_id`. O(số lượt × evidence tích lũy), thêm round-trip DB mỗi lượt | CONFIRMED (code + SELECT trên `cai_try`) | Dedupe/cache quyết định trong một lần kiểm; gắn run cho lần kiểm viewer hoặc bỏ vì lần kiểm execution đã giao với quyền requester | 036 chỉ chặn phía budget, không giảm audit |
| B-2 | Low | B7 | Reply cho câu hỏi của run con bị mất khỏi history lượt sau, câu hỏi của con thì còn | `persistence/replies.py:80-90`, `task_services/platform.py:508-517`, `persistence/harness_stores.py:164-172` | Reply insert với `request_id=NULL`, `run_id=<con>`; run con có `request_id` NULL → `coalesce(messages.request_id, runs.request_id)` NULL → join `turn_requests` loại reply. Câu hỏi của con được gắn request của run gốc nên vẫn vào history → lượt sau model thấy agent hỏi mà không có câu trả lời | CONFIRMED (lần code; DB hiện chưa có reply cho run con) | Lần request_id theo tổ tiên của run trong query, hoặc ghi request_id gốc vào reply | 037 có thể liên quan (agent threads) — cần đối chiếu |
| B-4 | Low | B7/C12 | "Requester đã xác nhận người nhận" chỉ là khớp chuỗi con ở bất kỳ đâu trong history, kể cả request cũ | `harness/runtime/effects.py:84-90`, `harness/coordination/graphs.py:807` | Ứng viên "An" khớp tin nhắn có "Anh"; hoặc tên xuất hiện ở lượt cũ → bỏ qua câu hỏi chọn người nhận. Approval card vẫn hiện người nhận nên tác hại có giới hạn | CONFIRMED (lần code) | Chỉ tính reply cho wait `effect.choose_recipient` của run này, khớp token/ID chính xác | |
| C-3 | Low | C11/C12 (diff chưa commit) | Chặn làm lại bước bị từ chối so khớp trên args thô của model, còn gateway giờ normalize args trước khi validate/gửi | `harness/runtime/step_approval.py:94` (`action_key`), `graphs.py:305-313`, `integrations/mcp_gateway.py:314` | Người duyệt từ chối step approval cho `tool_call export_x {"filters": {...}}`; model gửi lại `{"filters": "{...}"}` hoặc thêm `"view": null` → `action_key` khác → `is_rejected` false → gateway normalize thành đúng lời gọi đã bị từ chối và chạy | CONFIRMED (lần code) | Tính `action_key` trên args đã normalize theo schema đã pin (hoặc normalize ngay khi parse outcome) | |
| C-4 | Low | C11 | Mỗi lượt model, `tool_options` authorize (có audit) 2 lần cho mỗi tool bind; mỗi lần còn tra `runs` theo `execution_scope_ref` không có index | `integrations/mcp_gateway.py:206-228`, `coordination/runner.py:259-267`, `:540` | Cây `run_e4987…`: 435 dòng audit `authorization:tool.execute` cho 26 lời gọi tool thật. Audit và round-trip DB tăng theo (số lượt × số tool) | CONFIRMED (code + SELECT) | Không audit các lần kiểm chỉ để lọc danh sách tool, hoặc cache theo lượt; thêm index | Có thể addressed by 039 (tool catalog/agent scopes) — cần đối chiếu |
| C-5 | Low | C13 | File do sandbox sinh ra chỉ kiểm quyền `code_sandbox`, không kiểm nguồn đầu vào của lần chạy | `persistence/sandbox.py:239-245`, `domain/sources.py:82-87`, `harness/runtime/sandbox/runtime.py` (`allowed_files`), so với `context_access.py:69-71` | File upload bị xóa hoặc quyền tool nguồn bị thu hồi giữa run → file gốc rời container nhưng bản dẫn xuất `sandbox-*.csv` vẫn được gắn ở lượt sau | CONFIRMED (lần code) | Ghi source id đầu vào lên `run_files` của file sinh ra và yêu cầu quyền trên tất cả | |
| C-6 | Low | C14 | Nội dung đính kèm (ảnh, preview bảng) vào model ở lượt đầu trước khi kiểm `source.read` trên `file:<id>` | `harness/runtime/attachments.py:76-100`, thứ tự wrap `coordination/runner.py:541-551` | `AuthorizedContextModel.check()` chạy trước, `AttachmentContextModel.enrich` thêm attachment sau → lượt đầu không kiểm quyền file; chỉ lượt sau kiểm lại. Trái quy tắc "kiểm access trước khi dựng context". Giới hạn: `visible_file_ids` chỉ lấy file của conversation của run, chưa xóa | CONFIRMED (lần code) | Authorize nguồn `file:` trong `enrich` trước khi thêm | |
| C-7 | Low | C13 | `run_files.content` không có retention phía platform; mỗi run thấy một file đính kèm lại lưu một bản sao | `persistence/sandbox.py:160-183`, cleanup `:296-353` | Cleanup chỉ xử lý bản ở provider; run gốc chờ mãi không bao giờ được dọn. Hiện 5 dòng ~1,7 MB | CONFIRMED (lần code) | Retention theo cây run; dedupe bản sao đính kèm | |
| C-8 | Low | C11 | Cửa sổ DNS rebinding giữa `check_egress` (resolve host) và lúc httpx resolve lại khi kết nối | `integrations/mcp_client.py:281-295` | Chỉ áp cho host đã có trong allowlist danh mục connector | PLAUSIBLE | Pin IP đã resolve trong transport | |
| D-4 | Low | D19/E20 | Run gốc `failed` (kể cả routine theo lịch) không đăng message, không gửi notification | `persistence/harness_stores.py:101-131` | Notification `request.failed` chỉ có ở dead letter, approval hết hạn, retire graph; routine fail im lặng, chỉ thấy ở trạng thái cuối trong danh sách routine | CONFIRMED (lần code) | Notification cho requester/creator khi run gốc failed (xem câu hỏi mở) | |
| A-4 | Low | A1 | Delegate tới target không hợp lệ (agent bịa, ngoài `delegates`, vòng) làm run `failed` ngay, không có lượt sửa; assignment ghi trước trong cùng outcome bị bỏ lại `pending_dispatch` | `coordination/orchestrator.py:609-614`, `:801-813` | Model gõ sai agent id → `delegation_not_allowed`, trong khi output sai khác được sửa một lần | CONFIRMED (lần code; có test `test_followup_delegation.py:140-155` khẳng định hành vi) | Quyết định sản phẩm: fail closed hay cho một lần sửa; dọn assignment mồ côi | |
| A-5 | Low | A2 | Graph đổi sau GRAPH_VERSION=3 mà không tăng version | `graphs.py:1231` (cạnh `apply_effect → act`, Spec 022) | Tên node không đổi nên resume vẫn chạy, nhưng run cũ chờ ở `await_decision` giờ đi tiếp `act` sau effect tool thay vì kết thúc. Không test nào gắn topology với GRAPH_VERSION | CONFIRMED (lần code + git log) | Test hash node/edge buộc tăng `GRAPH_VERSION` | |
| A-6 | Low | A2 | Checkpoint của run đã kết thúc không bao giờ được dọn | (không có `delete_thread` trong code) | `cai_try`: 23 thread, 225 checkpoint, ~3 MB cho 23 run; state giữ nguyên excerpt tool | CONFIRMED (grep + SELECT) | Job retention cho checkpoint của cây đã terminal | |
| A-7 | Low | A4 | Giá trị cấu hình bằng env lúc tạo run không được pin | `coordination/runner.py:516-523`, `:605-611` | Budget/reasoning summary trùng env lúc tạo run lưu None; env đổi trước khi resume → run cũ dùng giá trị mới. Đúng chủ đích "chỉ pin giá trị khác env" nhưng là khe hở pin | CONFIRMED (lần code) | Pin giá trị hiệu lực, không chỉ phần khác env | |
| A-8 | Low | A5 | `UsageSink` không được nối: không ghi token usage/chi phí | `harness/runtime/openai_model.py:46-49`, `:261`; `coordination/runner.py:529` | Không đo được chi phí theo run/cây | CONFIRMED (lần code) | Nối sink | Có thể addressed by 038 (tracing) |
| B-5 | Low | B8 | Không có trần tổng `full_context` theo agent; mỗi corpus có cap riêng (mặc định 50k token) nhưng nhiều corpus + skill + history gửi lại toàn bộ mỗi lượt | `knowledge/router.py:211-215`, `template/validate.py:330-343` | Template khai 4 corpus × 50k → mỗi lượt model > 200k token, vượt context window, lỗi ở provider thay vì lỗi validate Template. Green SM hiện nhỏ (6k+4k+4k) | CONFIRMED (lần code) | Validate tổng theo agent lúc nạp Template | |

## 3. Theo khu vực

### A. Chạy agent

#### A1. Unified agent graph (phase act/synthesize/revise, outcome kind)

- **Đã kiểm:** phase act/synthesize/revise/repair/step_decided và route theo `outcome_kind` (`graphs.py:1114-1170`); node `interrupt` không có side effect trước interrupt; output sai contract được sửa đúng một lần và tính vào budget (`graphs.py:296-304`); evidence repair; `effect_key` theo proposal/revision, decision cho revision cũ quay lại chờ (`graphs.py:1158-1162`).
- **Kết luận:** có vấn đề — D-1 (key delegate dùng lại), A-4 (target sai → fail không sửa).
- **Test:** có `test_unified_graph.py`, `test_harness_topology.py`, `test_followup_delegation.py`, `test_step_approval.py`, `test_model_output_repair.py`. Thiếu: dùng lại `delegation_key` giữa hai lượt delegate.

#### A2. Trạng thái run/task (status, wait, lease, retry, checkpoint/resume, GRAPH_VERSION)

- **Đã kiểm:** CAS cho decide/reply/resume con (`orchestrator.py:342-372`, `:502`); quét lost wake-up (Spec 017 §1); reclaim/requeue/dead letter; TTL approval; retire GRAPH_VERSION; `durability="sync"`.
- **Lệch spec:** Spec 003 §3 nói crash/resume dùng cùng run/thread; worker đóng cây `worker_interrupted` và chạy lại bằng run mới theo quyết định B3/B5 (docstring `worker.py`); `retry_from_checkpoint` chỉ dùng trong test. Hệ quả nặng nhất ghi ở C-1.
- **Kết luận:** có vấn đề — C-1, A-2, A-3, A-5, A-6.
- **Test:** integration `test_worker_hardening.py`, `test_harness_recovery.py` (không chạy, cần DB). Thiếu: mất lease khi worker còn sống; lỗi giữa chừng trong expire/retire; crash sau approve ở mức worker.

#### A3. Worker và hàng đợi (worker song song, leader advisory lock, queue status, cancel-waiting, composer reply)

- **Đã kiểm:** claim bằng `SKIP LOCKED` + partial unique index, chuyển lease bằng CAS; advisory lock leader (`leader.py`) gác expire, retire và dọn sandbox; hủy request đang chờ (Spec 030) atomic (`request_waits.py:55-83`: `close_run_tree` trong transaction, yêu cầu lease NULL, proposal hết hiệu lực). Routine tick chạy ở mọi worker (không cần leader) và tự khóa hàng.
- **Không lần:** composer reply là phần FE/API.
- **Kết luận:** có vấn đề — A-1, A-2, A-3.
- **Test:** integration `test_parallel_workers_and_queue.py`, `test_worker_hardening.py` (không chạy). `test_basic_chat.py:176` (`test_thu_hoi_quyen_sau_reply_khong_goi_model`) chỉ khẳng định model không được gọi, không kiểm run/request kết thúc.

#### A4. Pin cấu hình run và thay đổi cấu hình agent

- **Đã kiểm:** snapshot pin lúc tạo run, run con thừa kế snapshot của cha (`persistence/run_configs.py:87-98`); lệch version hoặc thiếu snapshot → `missing_run_configuration`; pin Template version, skill, model; agent bị tắt lọc ở intake (`worker.py:699`) và ở delegation (đang tắt ∪ tắt trong snapshot).
- **Kết luận:** OK trừ A-7.
- **Test:** có `test_runtime_snapshot.py`; integration `test_run_config_pinning.py`, `test_agent_lifecycle.py`.

#### A5. Model adapter (`_Decision`, repair output sai, reasoning summary, answer streaming, scripted model)

- **Đã kiểm:** envelope `_Decision` validate qua `OUTCOME_ADAPTER`; lỗi provider thành `model_call_failed`, không crash; fallback khi model không nhận reasoning summary; stream chỉ phát chữ của outcome `final`, FE bỏ bản nháp khi run kết thúc hoặc sau TTL 20 s (`useAnswerDrafts.ts`); scripted model chỉ chạy với `CAI_ENV=test` (`runner.py:150-171`, `:460-464`).
- **Ca thật:** run con `run_f7b4…` `failed` với `model_output_invalid` (một `tool_call` có `tool_id` null) sau đúng một lần sửa — đúng đường thiết kế. Lời gọi `{"view": null}` thuộc C11 (`normalize_args` của diff).
- **Kết luận:** có vấn đề — C-2 (diff chưa commit), A-8.
- **Test:** có `test_model_port.py`, `test_model_output_repair.py`, `test_answer_stream.py`, `test_scripted_model.py`, `test_code_sandbox.py`. Thiếu: nhánh mới "bind sandbox, không file → không tools + prompt mới".

### B. Context và governance

#### B6. Quyền requester ∩ agent ∩ task, kiểm trước khi dựng context; delegation không tăng quyền

- **Đã kiểm:** scope gốc = grant requester ∩ agent (`governance/auth/scopes.py:44-58`, `task_services/platform.py:1083-1093`); scope con = cha ∩ grant agent con + requester có `agent.execute` (`platform.py:1095-1113`); evaluator kiểm lại chuỗi con ⊆ cha (`governance/.../evaluator.py:31-39,126-178`); admission kiểm delegate đã pin, agent tắt, vòng (`orchestrator.py:801-818`); `AuthorizedContextModel` kiểm toàn bộ context (history, kết quả tool/knowledge/metrics, kết quả con, proposal) trước **mỗi** lượt model (`runner.py:534-552`, `context_access.py`).
- **Kết luận:** có vấn đề — B-1 (wait access không thoát với nguồn `file:` trong history), B-3 (audit phình).
- **Test:** có `tests/integration/test_cached_context_access.py`, `tests/unit/test_access_wait.py`, `test_governance_policy.py`, `test_template_policy.py`. Thiếu: history có nguồn `file:`; agent mất grant giữa hai lượt; không test nào chạm `file_not_offered`.

#### B7. Quy tắc lịch sử hội thoại

- **Đã kiểm:** history chỉ gồm request đã `finished`, `enqueue_sequence` nhỏ hơn, cùng `target_agent_id` và conversation (`platform.py:496-534`) → không lấy queued/tương lai; run con bắt đầu với `history: []` (`orchestrator.py:447-452`); message của con trong cùng request gốc được đưa vào history có chủ đích (`harness_stores.py:164`).
- **Kết luận:** cơ bản OK; có B-1, B-2, B-4.
- **Test:** có `test_basic_chat.py::test_chat_luu_history_context_khong_lay_request_tuong_lai`, `::test_khong_doc_history_nguoi_khac_va_thu_hoi_quyen`, `test_routine_followup_runner.py`. Thiếu: reply cho wait của run con; history có nguồn file.

#### B8. Knowledge corpora (snapshot pin, full_context, token cap, pending)

- **Đã kiểm:** Drive `full_context` đọc snapshot đã pin theo run (`knowledge/source_registry.py:115-118`, `drive_corpus.py:303-315`), thiếu pin → `SourceUnavailable` + kết quả lỗi đánh dấu pending; cap theo từng corpus, vượt là lỗi, không cắt nội dung; corpus nạp trước `act` đầu tiên và chỉ khi có quyền (`graphs.py:532-534`); kết quả kiểm lại mỗi lượt theo `corpus_refs`, thiếu provenance → deny (`context_access.py:75-79`). Retrieval có index dùng index hiện hành, không pin theo run — đúng chủ đích (`drive_corpus.py:17-18`).
- **Kết luận:** OK; B-5 là câu hỏi mở về trần tổng.
- **Test:** có `test_knowledge_router.py`, `test_drive_corpus_config.py`, `tests/integration/test_drive_corpus_and_sheet_preview.py`.

#### B9. Skill của Template

- **Đã kiểm:** nội dung skill lấy từ snapshot đã pin (`agents/snapshot.py:135-137`); `/skill` chỉ nhận skill được bind, skill được gọi xếp đầu; vượt cap thì bỏ nguyên skill và nêu tên (`skills.py`, `openai_model.py:421-425`).
- **Kết luận:** OK.
- **Test:** có `tests/unit/test_template_skills.py` (pin qua lần sửa Template, parse, cap).

#### B10. Citation/evidence

- **Đã kiểm:** final của run gốc và của bên tranh luận bị kiểm source_refs lạ/thiếu, sửa một lần rồi `failed` (`graphs.py:1085-1104`); proposal luôn bị kiểm (payload, report, rule) (`graphs.py:789-805`); citation của con lọc theo ID thật sự trả về trong cây con; rule `block` sửa một lần rồi `close_evidence_missing`, ở report cuối hạ thành limitation (`graphs.py:748-785`).
- **Kết luận:** OK. Ghi chú: rule metric coi mọi chữ số (ngày, ID, "Q1") là claim số liệu (`evidence_rules.py:47,307-310`) — đúng docstring nhưng có thể chặn quá tay ở Template có rule metric (xem câu hỏi mở).
- **Test:** có `test_evidence_rules.py`, `tests/integration/test_task_evidence.py`. Thiếu unit test trực tiếp cho `checks.find_evidence_violations`.

### C. Tool và ghi

#### C11. Tool gate (built-in, MCP read, validate arg, binding, drift, egress, allowed_folders, `result: file`)

- **Đã kiểm:** binding theo Template đã pin; args validate theo `inputSchema` đã pin trước mọi lời gọi; requester ∩ agent ∩ scope cho cả `tool.execute` và `source.read`; drift kiểm lần gọi đầu mỗi run (tool đọc) và mọi lần (tool ghi); tool ghi không gọi trực tiếp được (`bound_tools` loại `writes`); egress HTTPS + allowlist danh mục + chặn IP private + same-origin + cap byte/thời gian; credential chỉ từ env, đi trong header; cap output + ghi chú dữ liệu không tin cậy; mọi lượt qua gate đều audit (kể cả deny); `result: file` có cap; `allowed_folders` là header do cAI đặt, `tools/mcp_google` (`FolderScope`) cưỡng chế, danh sách rỗng fail closed.
- **Diff chưa commit:** `normalize_args` an toàn cho tool ghi (proposal effect validate field thô, `effects.py:130-133`); `parse_filters` của fleet-db giữ chữ ký `filters: str` nên `inputSchema` không đổi, không gây drift. Rủi ro còn lại là C-3.
- **Kết luận:** OK trừ C-3, C-4, C-8. DB: cây `run_e4987…` có 2 lần deny `invalid_args`, đều không dispatch (đúng).
- **Test:** có `test_mcp_connector`, `test_mcp_write_tools`, `test_tool_catalog`, `test_mcp_arg_normalize`. Thiếu: test ở mức gateway rằng args **đã normalize** là thứ được validate, digest và gửi đi.

#### C12. Effect và approval

- **Đã kiểm:** proposal kiểm theo catalog, harness đặt `recipient_ref` cho effect tool; gate binding kiểm proposal đã duyệt, revision, digest, hạn; người duyệt phải là `approver_ref` (requester) và có `approval.decide` với payload digest (`task_services/platform.py:932-958`), chỉ con người qua `viewer()`; quyền nguồn và tool kiểm lại lúc thực thi; tool ghi chạy đúng một lần mỗi `effect_key`, `executing`/`unconfirmed` không gọi lại (`persistence/effect.py:243-292`); step approval: ID/revision do harness đặt, decision cũ quay lại chờ, hành động đã duyệt chạy đúng như proposal.
- **Kết luận:** có vấn đề — C-1 (High): bảo đảm "đúng một lần" chỉ đúng khi resume cùng run, mà worker không bao giờ resume cùng run sau crash. Phụ (PLAUSIBLE): mất lease không dừng lượt (`worker.py:98-104` chỉ đặt cờ `lost`), worker thứ hai có thể đánh dấu effect `unconfirmed` trong khi worker đầu vẫn chạy rồi transaction 2 ghi đè thành `succeeded` (`effect.py:286`).
- **Test:** có `test_governance_effect_gates`, `test_effect_catalog`, `test_step_approval`; `test_harness_topology` kiểm replay nhưng qua `retry_from_checkpoint` — đường production không dùng (test gây hiểu nhầm). `tests/integration/test_mcp_write_effect.py:237` gọi `PgEffectPort` trực tiếp rồi resume run còn `waiting_human`, không qua đường recovery của worker.

#### C13. Code sandbox

- **Đã kiểm:** chỉ đưa file của run và của con đã xong, mỗi file kiểm `source.read` hiện hành; một container mỗi run, không mạng; tạo lại khi mất quyền hoặc hết hạn; `sandbox_executions` và audit `sandbox.exec` cùng transaction, ghi lỗi thì lượt fail; `sandbox:turn-n` resolve thành `sandbox:<call_id>`; cleanup theo retention cây gốc.
- **Kết luận:** có vấn đề — C-2, C-5, C-7. Lần chạy no-op chỉ được diff chưa commit giảm một phần.
- **Test:** có `test_code_sandbox` (prepare, reuse, hết hạn, mất quyền, finish, turn ref). Thiếu: trường hợp không có file; quyền trên file do sandbox sinh ra.

#### C14. Upload file và `read_file`

- **Đã kiểm:** `read_file` chỉ đọc file được đưa cho run, chỉ file văn bản; kiểm `source.read` trên `file:` (owner hội thoại, `conversation.read`, được đưa trong cây); cap ký tự, validate `offset ≥ 0`; evidence kèm hash cả file; metadata đính kèm thành kết quả `file:` cite được; run con nhận file qua `input_refs`.
- **Kết luận:** OK trừ C-6.
- **Test:** có `test_file_upload` (unit). Thiếu: thứ tự kiểm quyền ở lượt đầu.

### D. Multi-agent

#### D15. Delegation (lồng nhau, follow-up)

- **Đã kiểm:** approval nằm ở run con (`<child_run>:proposal`), không copy lên gốc; gốc chờ mọi con; con chỉ nhận objective, `input_refs` và scope thu hẹp, `history: []` (`orchestrator.py:447-452`); con failed được giao cho cha như kết quả `failed`; admission kiểm allowlist/agent tắt/vòng.
- **Ca thật (`run_e4987…`):** gốc `waiting_children`; con `gsm-tinh-trang-xe` succeeded, `gsm-nhu-cau-khu-vuc` failed (`model_output_invalid`), `gsm-ha-tang-sac` `waiting_human` (wait `input` revision 1). Gốc không kẹt sai: đang chờ câu hỏi của con, hủy được qua Spec 030. Nhưng wait input không có TTL nên slot conversation bị giữ vô hạn nếu không ai trả lời (câu hỏi mở).
- **Kết luận:** có vấn đề — D-1, A-2(b).
- **Test:** có `test_followup_delegation`, `test_harness_topology`, `test_assignment_runtime` (dispatch song song). Thiếu: dùng lại key giữa hai lượt delegate; `_stop_tree` đua với con đang chạy.

#### D16. Tree step budget (hành vi hiện tại)

- **Đã kiểm:** bộ đếm budget cây là update có điều kiện atomic nên các nhánh song song không vượt; hết budget trong một vòng tranh luận chỉ dừng vòng đó; budget run kiểm trước, không tốn budget cây (`graphs.py:239-249`). Lượt sửa output sai cũng tốn budget (cả run lẫn cây).
- **Kết luận:** có vấn đề — D-2 (addressed by 036).
- **Test:** có unit test budget, `test_unified_graph`. Thiếu: các con tiêu hết budget trước khi gốc synthesize.

#### D17. Moderated debate

- **Đã kiểm:** vòng dựng tất định, key vòng dành riêng (model không dùng được tiền tố `debate:`); mỗi participant giao đúng một kết quả; hết budget → tổng hợp do platform dựng kèm hạn chế, không treo; phân xử của requester được validate, sai thì hỏi lại.
- **Kết luận:** OK.
- **Test:** có `test_debate`, `test_debate_template`; integration `test_debate_flow` (không chạy).

#### D18. Human request và reply

- **Đã kiểm:** wait_id + revision kiểm ở ba lớp: API, store (khóa hàng + unique một reply mỗi wait, `persistence/replies.py`), worker (CAS `expected_wait`, `orchestrator.py:362-372`); resume cùng run/thread qua `Command(resume=…)`; reply không tạo turn mới.
- **Kết luận:** đường thường OK; có vấn đề — A-1 (reply bị deny thử lại mãi), C-1 (crash giữa lượt resume → chạy lại bằng run mới, mất reply), B-2 (reply cho run con mất khỏi history).
- **Test:** có `test_basic_chat`, `test_access_wait_on_postgres`. Thiếu: trạng thái cuối sau reply bị thu hồi quyền; crash trong lượt resume.

#### D19. Routine/trigger

- **Đã kiểm:** chống trùng giữa worker bằng khóa hàng `skip_locked` + đẩy `next_scheduled_at` trong cùng transaction + unique occurrence (`task_services/routines.py:238-292`); quyền creator kiểm lại khi dequeue (`worker.py:758-781`); occurrence lỡ ghi `skipped`, không chạy bù (đúng spec). Phụ: summary rỗng thì bỏ qua alert.
- **Kết luận:** không có run trùng; có vấn đề — D-3, D-4.
- **Test:** có `test_routine_schedule`; integration `test_routines`, `test_routine_followup_runner` (không chạy).

### E. Hiển thị

#### E20. Activity timeline (`run_steps`) và streaming

- **Đã kiểm:** ID dòng bước tất định, replay cập nhật dòng cũ thay vì thêm; thứ tự event gán sau commit dưới khóa nên SSE không có khe khi resume theo `Last-Event-ID`; lỗi ghi hoạt động không chặn run (`safely(...)`); tóm tắt suy nghĩ không vào state/context lượt sau (`graphs.py:200-227`); timeline ca thật nhất quán (hai dòng `sandbox_exec` cùng bước là hai lần chạy thật, không trùng). Hạn chế đã ghi trong Spec 025: dòng delegation chỉ ghi lúc dispatch.
- **Kết luận:** OK; liên quan B-3/C-4 (audit phình mỗi lượt, không phải timeline).
- **Test:** có `test_run_activity`, `test_answer_stream`, `test_stream_contract`; integration `test_run_activity_flow` (không chạy).

## 4. Khoảng trống test quan trọng nhất

| Bất biến | Thiếu gì | Finding |
| --- | --- | --- |
| Crash/lỗi sau khi approve effect không gây ghi trùng | Test ở mức **worker** (`_recover_locked`), không qua `retry_from_checkpoint`; test hiện có (`test_harness_topology.py:623`, `test_mcp_write_effect.py:237`) đi đường production không dùng nên cho cảm giác an toàn giả | C-1 |
| Delegate lại trong cùng run chạy con mới | Test hai lượt delegate dùng cùng `delegation_key` | D-1 |
| History lượt sau không khóa run | Test lượt 2 sau câu trả lời có nguồn `file:`; agent mất grant giữa hai lượt; không test nào chạm `file_not_offered` | B-1 |
| Reply bị thu hồi quyền kết thúc rõ ràng | Kiểm trạng thái cuối run/request (hiện chỉ kiểm model không được gọi) | A-1 |
| Mất lease thì lượt cũ dừng | Test ép lease hết hạn khi worker vẫn sống; race `_stop_tree` với con đang chạy | A-2 |
| Expire/retire atomic với request | Fault injection sau `_close_runs` | A-3 |
| Topology graph gắn với `GRAPH_VERSION` | Test hash node/edge | A-5 |
| Diff chưa commit | "bind sandbox + không file → không tools, không `open`"; gateway validate/digest/gửi đúng args đã normalize; `action_key` của bước bị từ chối sau normalize | C-2, C-3 |
| Tree budget | Các con tiêu hết budget trước synthesize của gốc | D-2 (036) |
| Evidence | Unit test trực tiếp `checks.find_evidence_violations` | B10 |

Không chạy các suite integration/DB (`npm run test:db`) vì chỉ có `cai_try`; các file integration nêu trong mục 3 là "có" theo tên, chưa xác nhận đang pass. Unit test liên quan đã chạy và pass (các agent con chạy tổng cộng khoảng 30 file trong `tests/unit/`, gồm `test_harness_topology`, `test_unified_graph`, `test_code_sandbox`, `test_model_port`, `test_model_output_repair`, `test_answer_stream`, `test_run_activity`, `test_runtime_snapshot`, `test_evidence_rules`, `test_knowledge_router`, `test_access_wait`, `test_governance_policy`, `test_template_policy`, `test_template_skills`, `test_mcp_connector`, `test_mcp_write_tools`, `test_tool_catalog`, `test_mcp_arg_normalize`, `test_step_approval`, `test_file_upload`, `test_debate`, `test_routine_schedule`) với diff chưa commit đang có.

## 5. Câu hỏi mở cho Project Lead

1. **Crash giữa lượt (C-1):** giữ quyết định B3/B5 "chạy lại bằng run mới" hay chuyển sang resume từ checkpoint như Spec 003 §3? Nếu giữ, cần cập nhật Spec 003 và chốt cách xử lý effect `executing` và reply/approval đã nhận khi chạy lại.
2. **Wait không có hạn:** chỉ approval có TTL (`CAI_APPROVAL_TTL_HOURS`). Câu hỏi `input`/`access` của run con (như ca `run_e4987…`) và human task có được giữ slot conversation vô hạn không?
3. **Run gốc/routine `failed` (D-4):** có gửi notification cho requester/creator không?
4. **Nguồn `file:` trong history (B-1):** quyền đọc file của lượt trước nên theo mức hội thoại (owner + `conversation.read`) hay theo cây run như hiện tại?
5. **Delegate tới target không hợp lệ (A-4):** fail closed ngay (hiện tại, có test) hay cho model một lần sửa như các output sai khác?
6. **Rule metric (B10):** coi mọi chữ số (ngày, ID, "Q1") là claim số liệu có chủ đích không? Ảnh hưởng Template có rule metric (`_sample`); Green SM hiện `evidence: []`.
7. **Trần `full_context` tổng theo agent (B-5):** có cần validate lúc nạp Template không?
8. **Nội dung corpus cha chép vào objective của con:** con nhận task do cha viết (Q15.3), nên cha có thể chép nội dung corpus mà agent con không có grant. Thiết kế cho phép; có cần ghi rõ là rủi ro chấp nhận không?
9. **Pin cấu hình (A-7):** có pin giá trị hiệu lực của budget/reasoning summary thay vì chỉ phần khác env không?

## 6. Đối chiếu với code đã merge Spec 036–039

Audit chạy trên main @ 6487ba6 + diff nhỏ chưa commit. Sau đó main đã kéo về 7e2da00 và gộp Spec 036 (ngân sách run), 037
(trao đổi giữa agent), 038 (tracing LangSmith), 039 (danh mục tool + phạm vi theo agent). Số dòng `file:line` ở bảng §2 là
của cây trước khi gộp; tên hàm và luồng vẫn đúng. Trong các file audit đã nêu, chỉ `orchestrator.py` (đo thời gian theo
lượt, `ChildResult.partial`), `harness_stores.py` (`thread_id` cho kết quả cuối của run con) và `mcp_client.py` (header
phạm vi theo danh mục) bị các spec sửa.

| ID | Trạng thái sau merge | Ghi chú |
| --- | --- | --- |
| D-2 | **Đã xử lý (036)** | Run con dừng ở `trần cây − dự trữ`, run gốc giữ phần dự trữ để tổng hợp; hết ngân sách → lượt cuối không tool, kết quả một phần. `tree_budget_exceeded` chỉ còn cho lượt model của moderator tranh luận (Q36.3). |
| A-8 | **Đã xử lý theo quyết định (036 + 038)** | Token vào/ra mỗi lượt vào `run_usage` (số liệu cho ngân sách và `usage:report`); usage chi tiết từng lời gọi đi vào span LangSmith. `UsageSink` vẫn không được nối; theo quyết định "không lưu trace cục bộ" thì không cần nối — có thể gỡ code chết. |
| B-2 | **Còn, đã ghi nhận ở 037** | 037 lọc trả lời của người cho câu hỏi của run con khỏi history (đúng quyết định), nhưng câu hỏi của con vẫn vào history lượt sau của run gốc → bất đối xứng. Đề xuất: lọc cả câu hỏi của run con (thuộc trao đổi giữa agent). |
| A-2 | **Đã cài đặt, chờ duyệt: [Spec 044](../specs/044-lease-fencing.md)** | Fencing token theo lượt (`turn_requests.fencing_token`, migration 0038): lượt mất lease dừng ở điểm kiểm kế tiếp, mọi lần ghi trạng thái/checkpoint và thao tác lease theo token (platform core §11). Còn lại: worker chết giữa lượt thì khoảng đo thời gian của cây không đóng → thời gian cây bị tính dư (Q36.5). |
| A-7 | **Còn, phạm vi rộng hơn (036)** | 036 dùng cùng cách "chỉ pin khi khác env" cho token/thời gian. |
| A-4 | **Còn** | 036 kết thúc mềm cho `model_output_invalid`, nhưng delegate tới target không hợp lệ vẫn làm run `failed` ngay. |
| C-2 | **Còn** | `sandbox.open` vẫn chạy mỗi lượt trước điều kiện `turn.files`; no-op khi đã có file vẫn xảy ra (Spec 039 không đổi phần này; giải pháp gốc là function calling native). |
| C-3 | **Còn** | Gateway normalize args (null tùy chọn, object → chuỗi JSON) sau khi `action_key` đã so khớp args thô. |
| C-4 | **Còn** | 039 tính phạm vi lúc gọi tool; `tool_options` vẫn authorize (có audit) cho mỗi tool mỗi lượt. Số tool GSM giảm 58 → 20 nên lượng audit giảm theo. |
| C-1 | **Đã sửa** | Lượt lỗi/worker chết giữa chừng resume cùng run, cùng cây từ checkpoint (`Worker.resume_interrupted_runs`); effect tool bị cắt giữa lời gọi thành `unconfirmed`, không gọi lại, không đề xuất lại; reply/decision đã nhận giữ nguyên; attempts/backoff/dead letter giữ (platform core §19 mục 6). |
| D-1 | **Đã sửa** | `await_children` dựng key lưu theo lượt (`<key>#<n>` khi key đã có kết quả trong run): lượt delegate mới luôn tạo con mới, cha nhận đúng kết quả lượt mới; ghi lại cùng lượt vẫn idempotent; cùng key khác nội dung → `delegation_key_conflict` (§19 mục 7). |
| B-1 | **Đã sửa** | Nguồn `file:` trong history kiểm ở mức hội thoại (chủ + `conversation.read`, có audit, file chưa xóa, đúng hội thoại); message history có nguồn bị deny được thay bằng ghi chú thay vì làm run chờ quyền (§19 mục 8). |
| A-1, A-3, D-3, B-3, B-4, B-5, C-5, C-6, C-7, C-8, D-4, A-5, A-6 | **Còn (code không đổi)** | Các spec đã gộp không chạm vào luồng liên quan. |

Mới phát sinh từ merge cần lưu ý: không thấy lỗi mới qua test (xem kết quả bộ test sau merge); 039 thêm điều kiện
`resource_scope` trong danh mục connector — thiếu mục này ở môi trường nào thì seed và lời gọi Drive bị từ chối.
