# SPEC 044 — Fencing theo lượt xử lý: worker mất lease thì dừng, ghi trạng thái có điều kiện

- Trạng thái: **Draft (đã cài đặt, chờ Project Lead duyệt)**. Câu hỏi mở của bản nháp đã được chọn phương án ở §5; cần
  Project Lead xác nhận.
- Nhánh: chưa tạo.
- Nguồn: finding **A-2** của [audit harness](../reviews/harness-audit-2026-10-01.md) (Medium, PLAUSIBLE).
- Quyết định nền: [Spec 003](003-execution-state.md) §3 (resume cùng run), [Spec 017](017-harness-reliability.md),
  [Spec 029](029-parallel-workers-and-queue-status.md) (nhiều worker song song); bản sửa finding C-1 (resume cùng run từ
  checkpoint sau crash, đã merge — `Worker.resume_interrupted_runs`).
- Migration: **0038** (`turn_requests.fencing_token`). Số 0037 dành cho một hạng mục song song (pause & redirect); khi
  gộp, `down_revision` của 0038 phải nối sau migration thực sự đứng trước nó (có thể phải đánh số lại).

## 1. Vấn đề

Mỗi lượt xử lý một request giữ **lease** trên `turn_requests` (`begin_pass` tăng `attempts`, đặt `lease_expires_at`) và
gia hạn bằng heartbeat nền (`LeaseHeartbeat`, `backend/harness/coordination/worker.py`). Gia hạn đã có điều kiện theo lượt
(`renew_lease` chỉ cập nhật khi `attempts = attempt` của lượt, `backend/persistence/queue.py`), và khi gia hạn trả False
thì heartbeat đặt `lost = True`. Nhưng:

1. **Không ai đọc `lost`.** Worker đã mất lease vẫn chạy tiếp lượt: gọi model, gọi tool, giao việc, ghi trạng thái.
2. **Các lần ghi trạng thái cuối/wait không có điều kiện theo lượt.** Trạng thái run, message, checkpoint, assignment do
   lượt ghi không kiểm "tôi còn giữ lượt N"; `_stop_tree` có thể đua với run con đang chạy.
3. **`attempts` không dùng được làm fencing token** (phát hiện khi cài đặt): lượt tới điểm ổn định đặt lại
   `attempts = 0` (`end_pass`, `release_locked`), nên lượt sau lại mang `attempts = 1`. Worker cũ giữ "lượt 1" khớp với
   lượt 1 *mới* của worker khác (ABA): gia hạn, `end_pass` và `_release_request` (đọc version hiện tại rồi `finish`) của
   worker cũ đều đi qua.

Mất lease mà worker vẫn sống xảy ra khi heartbeat không gia hạn kịp: DB chậm/rớt kết nối, process bị treo lâu (GC, máy quá
tải), mạng chập chờn — trong lúc lượt đang đợi một lời gọi model dài.

**Trước bản sửa C-1:** worker khác reclaim thì đóng cây run và chạy lại request bằng **run mới**; worker cũ chạy tiếp trên
run đã đóng — lộn xộn nhưng hai bên không dùng chung run.

**Sau bản sửa C-1:** worker khác resume **cùng run** từ checkpoint sau backoff → **hai worker cùng chạy một run**:

| Worker 1 (mất lease, vẫn chạy) | Worker 2 (đã nhận lượt mới) |
| --- | --- |
| xong lời gọi model, gọi tool | resume từ checkpoint, gọi model lại, gọi cùng tool |
| ghi checkpoint, trạng thái `waiting_children` | ghi checkpoint, trạng thái `running` |
| đăng message | đăng message gần giống |

Hệ quả: message/tool call/giao việc trùng; trạng thái run do bên ghi sau quyết định; checkpoint có thể trộn hai nhánh.
Tool ghi qua effect phần lớn an toàn (cùng `effect_key` → bên sau thấy `executing` và không gọi lại) nhưng bên sau đánh dấu
`unconfirmed` trong khi bên trước vẫn đang hoàn tất.

## 2. Chuẩn ngành

- **Fencing token** — Martin Kleppmann,
  [How to do distributed locking](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html): lease có thời
  hạn không đủ an toàn vì người giữ có thể bị treo quá hạn mà không biết. Mỗi lần cấp lock kèm "một số tăng mỗi lần client
  nhận lock"; nơi lưu từ chối lần ghi mang số cũ. Token phải **tăng đơn điệu** — lý do không dùng `attempts` (§1 mục 3).
- **Khóa hàng PostgreSQL** — [Explicit Locking, Row-Level Locks](https://www.postgresql.org/docs/current/explicit-locking.html):
  `SELECT … FOR SHARE` chặn `UPDATE`/`SELECT FOR UPDATE` của transaction khác trên dòng đó tới khi commit nhưng không chặn
  `FOR SHARE` khác. Kiểm token bằng `FOR SHARE` trong cùng transaction với lần ghi làm phép kiểm và lần ghi nguyên tử với
  việc đổi token (`begin_pass`) hoặc reclaim (`FOR UPDATE SKIP LOCKED`). Hàng đợi đã claim bằng `FOR UPDATE SKIP LOCKED`
  (Spec 029).
- **Visibility timeout** — Amazon SQS, [visibility timeout](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/AboutVT.html):
  hết timeout thì consumer khác nhận lại message, nên "visibility timeout không bảo đảm không nhận message hai lần"; người
  xử lý phải idempotent. Ứng với effect idempotent theo `effect_key` + `unconfirmed` (Spec 017) — fencing không thay thế
  idempotency ở hệ ngoài.
- **Heartbeat + hủy** — Temporal, [Long-running activity](https://docs.temporal.io/design-patterns/long-running-activity):
  activity không heartbeat kịp thì bị coi là timeout và lần thực thi khác được lên lịch; việc hủy chỉ tới activity *khi nó
  heartbeat*. Ứng với: worker chỉ biết mình mất lease ở nhịp heartbeat hoặc ở điểm kiểm kế tiếp, nên lời gọi đang dở
  (model, tool đọc) vẫn chạy xong và kết quả bị bỏ ở điểm kiểm.

## 3. Thiết kế

1. **Token = `turn_requests.fencing_token`** (migration 0038, `BIGINT NOT NULL DEFAULT 0`): `claim_next` và `begin_pass`
   tăng 1 và trả về; không bao giờ đặt lại. `attempts` giữ nguyên vai trò đếm lượt thử cho dead letter (B5).
   `ClaimedRequest.fencing_token`; `begin_pass` trả token của lượt.
2. **"Còn giữ lượt"** = `status = 'active' AND fencing_token = :token AND lease_expires_at IS NOT NULL`. Không đòi lease
   còn hạn: lease hết hạn mà chưa ai reclaim thì không ai khác giữ (giống `renew_lease`); reclaim khóa dòng nên tuần tự
   với lần ghi. Reclaim/nhả lease đặt `lease_expires_at = NULL`, lượt mới tăng token → worker cũ không còn khớp.
3. **Thao tác lease theo token** (`backend/persistence/queue.py`): `renew_lease`, `end_pass`, `lock_for_recovery(token=…)`
   (đường `_pass_failed`) và `finish(…, fencing_token=…)` (giải phóng slot khi run gốc kết thúc) đều điều kiện theo token
   như mục 2. Worker cũ không gia hạn, không nhả, không dead letter và không giải phóng slot của lượt khác.
4. **Ghi có điều kiện** (`backend/persistence/lease_fence.py`): lượt chạy dưới `PassFence` (contextvar, worker đặt trong
   `_heartbeat`). Câu lệnh **đầu tiên** của mỗi transaction ghi dưới đây là `SELECT … FOR SHARE` theo mục 2; không khớp →
   raise `LeaseLost`, rollback, không ghi gì. Ngoài lượt (API, test in-process) không có fence → không kiểm.
   - run: tạo (`PgRunStore.create`), mọi chuyển trạng thái (`PgRunStore.update_in` — gồm message đăng kèm, `_stop_tree`,
     `_close_runs` trong lượt);
   - assignment: tạo, `mark_dispatched`, `record_result`, `approve`; human task (`PgHumanTaskStore.dispatch`);
   - proposal (`PgApprovalStore.create_proposal`), kế hoạch (Spec 042) và tranh luận (Spec 019) lưu sau mỗi lượt graph;
   - effect: transaction 1 của `PgEffectPort.apply` (trước khi ghi `executing` hoặc tạo task).
5. **Checkpoint LangGraph** (`FencedPostgresSaver`, `backend/persistence/checkpoint.py`): `put`/`put_writes` chạy trong
   lúc giữ `FOR SHARE` trên dòng request ở một transaction riêng (checkpointer dùng kết nối psycopg của nó). Với
   `durability="sync"` checkpoint của bước N được ghi trước khi bước N+1 bắt đầu, nên đây cũng là **điểm dừng an toàn giữa
   các bước**: worker mất lease không ghi được checkpoint của bước vừa xong và không chạy bước kế (không gọi model/tool/
   effect tiếp). LangGraph chép contextvar sang thread nền khi ghi checkpoint nên fence đi theo.
6. **Dừng sớm**: heartbeat gia hạn trả False → `PassFence.lost = True`; mọi điểm kiểm ở mục 4–5 raise `LeaseLost` ngay,
   không cần round-trip DB. Process treo cả hai thread (GC) thì điểm kiểm kế tiếp phát hiện bằng DB.
7. **`LeaseLost` không phải lỗi của run.** `poll_once`/`_in_pass` bắt riêng: không `_pass_failed`, không `end_pass`, không
   đổi `attempts`; log warning + audit `worker.lease_lost` (`resource_type=request`, `decision=abandoned`); trả
   `Processed(status="abandoned", reason="lease_lost")`. Lượt của worker mới là lượt hợp lệ duy nhất.
8. ~~**Resume sau reply/kết quả con** (mục 6 bản nháp): trong lượt của worker (có fence), lỗi ở `_advance` không còn đánh
   dấu run `execution_failed` (`fail_on_error`) mà lan ra worker như mọi đường khác → `_recover_locked` → resume cùng run
   từ checkpoint sau backoff, dead letter sau `CAI_WORKER_MAX_ATTEMPTS`.~~ **Bỏ — Project Lead 02/10/2026 (Q5):** lỗi
   model/tool khi resume sau reply, sau kết quả con (hoặc sau tạm dừng, Spec 045) làm run `execution_failed` **ngay**, trong
   hay ngoài lượt worker, như trước Spec 044; lỗi xác định không retry. Giữ nguyên: `LeaseLost` (hoặc fence đã đánh dấu
   mất) luôn lan ra worker để bỏ lượt (mục 7), worker chết giữa lượt vẫn resume cùng run từ checkpoint (C-1).
9. **Song song trong lượt**: `dispatch_pending` chạy nhánh trong `ThreadPoolExecutor` với bản sao contextvar
   (`copy_context().run`) để mọi nhánh mang fence của lượt.

**Không fence** (có chủ đích):

- Transaction 2 của effect tool (ghi kết quả sau lời gọi). Lời gọi đã gửi ra ngoài là sự thật cần ghi lại để con người đối
  soát; worker mới đã thấy `executing` và đổi thành `unconfirmed` (không gọi lại), worker cũ ghi kết quả thật lên effect
  đó. Trạng thái run không đổi theo lần ghi này.
- Audit, dòng hoạt động (Spec 025), file sandbox, usage: bản ghi quan sát, không quyết định tiến trình của cây run.
- `attach_run`: run gốc chỉ có sau `PgRunStore.create` (đã fence).

## 4. Giới hạn còn lại

- Lời gọi model/tool đọc đang dở lúc mất lease vẫn chạy xong (không hủy được lời gọi HTTP đồng bộ); kết quả bị bỏ ở điểm
  kiểm kế tiếp. Worker mới chạy lại bước đó từ checkpoint (tool đọc lặp lại được).
- Hệ ngoài (MCP server) không nhận fencing token. Khoảng giữa lúc commit `executing` và lúc gửi lời gọi ghi vẫn có thể
  trùng với lượt mới; lượt mới thấy `executing` → `unconfirmed`, không gọi lại (idempotency theo `effect_key`, Spec 017).
- Mỗi lần ghi checkpoint thêm một transaction nhỏ (`SELECT … FOR SHARE` theo khóa chính); mỗi lần ghi trạng thái thêm một
  câu lệnh trong transaction sẵn có. Heartbeat/`begin_pass` chờ tối đa thời gian một lần ghi đó.

## 5. Câu hỏi mở — phương án đã chọn

1. **Bọc checkpointer hay chấp nhận tối đa một bước lặp?** → **Bọc** (§3 mục 5). Lý do: chặt (không có bước "lạc" trộn
   vào checkpoint của worker mới), chỉ ghi đè hai method công khai của `BaseCheckpointSaver` (`put`, `put_writes`) nên
   không đụng nội bộ LangGraph, và chính lần ghi checkpoint là ranh giới giữa các bước — không phải bọc từng node.
2. **Chỉ số/cảnh báo vận hành cho số lượt mất lease?** → **Không thêm chỉ số riêng.** Audit `worker.lease_lost` (bản ghi
   sản phẩm, đếm được bằng truy vấn `audit_events`) + log warning là đủ ở giai đoạn này; trace chi tiết đi LangSmith khi
   bật (Spec 038). Dashboard/cảnh báo là quyết định vận hành, để Project Lead chọn khi cần.

## 6. Kiểm chứng

- Unit (`tests/unit/test_lease_fence.py`): fence mất (`lost`) chặn mọi điểm kiểm không cần DB; checkpointer bọc fence
  dừng graph trước bước kế (bước sau không chạy, checkpoint không ghi) kể cả khi LangGraph ghi ở thread nền; ngoài lượt
  không kiểm.
- Integration queue (`tests/integration/test_lease_fencing.py`): token tăng đơn điệu qua claim/`begin_pass`/`end_pass`
  (ABA của `attempts`); worker cũ sau reclaim không gia hạn, không `end_pass`, không khóa để `_pass_failed`, không `finish`
  được; ghi run/assignment/effect/proposal của worker cũ bị từ chối, không ghi gì.
- Integration worker: worker 1 mất lease giữa lượt, worker 2 reclaim và chạy tiếp → worker 1 không ghi đè run, không
  giải phóng slot, trả `abandoned`/`lease_lost`, audit `worker.lease_lost`; heartbeat gia hạn thất bại dừng lượt ở điểm
  kiểm kế tiếp; hai worker thật (graph + `FencedPostgresSaver`, hai thread) cùng một run → kết quả như một worker (một
  message, một proposal, effect chưa gửi lần nào), checkpoint cuối là của worker 2.
- Bộ crash-resume của C-1 (`test_worker_crash_resume.py`) và `test_worker_hardening.py` chạy với fencing bật.
- Q5 (02/10/2026): `test_lease_fence.py` — lỗi sau reply trong lượt worker → `execution_failed` ngay, kết quả `failed` về
  run cha; `LeaseLost`/fence mất khi resume vẫn lan ra, run không `failed`. `test_access_wait_on_postgres.py` (`tool_raises`)
  trở lại kỳ vọng trước Spec 044: run con `failed`/`execution_failed`, run gốc tổng hợp `succeeded`.
