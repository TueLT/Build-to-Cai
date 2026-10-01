# SPEC 044 — Fencing theo lượt xử lý: worker mất lease thì dừng, ghi trạng thái có điều kiện

- Trạng thái: **Draft — để sau** (Project Lead: tạo spec, chưa cài đặt). Làm trước khi dựa vào hành vi resume sau crash
  với nhiều worker.
- Nhánh: chưa tạo.
- Nguồn: finding **A-2** của [audit harness](../reviews/harness-audit-2026-10-01.md) (Medium, PLAUSIBLE).
- Quyết định nền: [Spec 003](003-execution-state.md) §3 (resume cùng run), [Spec 017](017-harness-reliability.md),
  [Spec 029](029-parallel-workers-and-queue-status.md) (nhiều worker song song); bản sửa finding C-1 (resume cùng run từ
  checkpoint sau crash, chưa merge lúc viết spec này).

## Vấn đề

Mỗi lượt xử lý một request giữ **lease** trên `turn_requests` (`begin_pass` tăng `attempts`, đặt `lease_expires_at`) và
gia hạn bằng heartbeat nền (`LeaseHeartbeat`, `backend/harness/coordination/worker.py`). Gia hạn đã có điều kiện theo lượt
(`renew_lease` chỉ cập nhật khi `attempts = attempt` của lượt, `backend/persistence/queue.py`), và khi gia hạn trả False
thì heartbeat đặt `lost = True`. Nhưng:

1. **Không ai đọc `lost`.** Worker đã mất lease vẫn chạy tiếp lượt: gọi model, gọi tool, giao việc, ghi trạng thái.
2. **Các lần ghi trạng thái cuối/wait không có điều kiện theo lượt.** Trạng thái run, message, checkpoint, assignment do
   lượt ghi không kiểm "tôi còn giữ lượt N"; `_stop_tree` có thể đua với run con đang chạy.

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

## Chuẩn ngành

**Fencing token** (Martin Kleppmann, [How to do distributed locking](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)):
lease/lock có thời hạn không đủ an toàn vì người giữ có thể bị treo quá thời hạn mà không biết. Mỗi lần cấp lock kèm một số
tăng dần; mọi lần ghi vào tài nguyên được bảo vệ mang số đó, và nơi lưu từ chối lần ghi mang số cũ hơn số đã thấy. Trong
Postgres, cách tương đương là **ghi có điều kiện** (optimistic concurrency): `UPDATE … WHERE … AND attempts = :token`, 0 dòng
bị ảnh hưởng = đã mất quyền ghi.

## Đề xuất

1. **Token = `turn_requests.attempts` của lượt** (đã tăng ở mỗi `begin_pass`, đã dùng trong `renew_lease`). Không thêm cột.
2. **Ghi có điều kiện.** Mọi lần ghi làm thay đổi tiến trình của cây run trong một lượt — trạng thái run (bắt đầu, chờ,
   kết thúc), message của run, tạo/dispatch assignment, ghi trạng thái effect, đóng cây (`_close_runs`, `_stop_tree`), kết
   thúc/nhả lượt — chạy trong transaction có kiểm `turn_requests.attempts = :token AND lease_expires_at IS NOT NULL`
   (khóa dòng request `FOR UPDATE` hoặc điều kiện trong `UPDATE`). Không khớp → raise `LeaseLost`, rollback, không ghi gì.
3. **Dừng sớm khi mất lease.** Giữa các bước của graph và ngay trước lời gọi tool, giao việc, effect, kiểm
   `heartbeat.lost` (hoặc kiểm token trong DB nếu heartbeat chưa kịp đánh dấu); mất → dừng lượt bằng `LeaseLost`, không
   gọi gì thêm ra ngoài.
4. **Checkpoint LangGraph.** Checkpoint ghi trong `graph.invoke` không đi qua các lần ghi trên. Phương án tối thiểu: worker
   cũ dừng trước bước kế (mục 3) nên chỉ có tối đa một bước "lạc" ghi checkpoint; worker mới resume từ checkpoint mới nhất,
   bước lạc đó lặp lại một lần (tool đọc lặp lại được; tool ghi đã được chặn bởi `effect_key`). Phương án chặt hơn (bọc
   checkpointer để kiểm token trước khi ghi) đánh giá khi cài đặt; ghi rõ lựa chọn và lý do.
5. **`LeaseLost` không phải lỗi của run.** Lượt bị bỏ qua: không đánh dấu `failed`, không tăng `attempts` thêm, chỉ log
   (và span tracing nếu bật, Spec 038). Lượt mới của worker khác là lượt hợp lệ duy nhất.
6. **Kèm theo (từ bản sửa C-1):** lỗi trong tiến trình ở đường resume sau reply và sau kết quả con hiện vẫn đánh dấu run
   `execution_failed` (`fail_on_error`); chuyển sang resume từ checkpoint như các đường khác, dưới cùng cơ chế fencing.

## Kiểm chứng

- Unit: ghi có điều kiện từ chối token cũ (mỗi loại ghi ở mục 2); `heartbeat.lost` dừng lượt trước lời gọi tool/giao việc.
- Integration (Postgres): mô phỏng worker 1 mất lease giữa lượt (gia hạn trả False hoặc lease hết hạn do treo) trong khi
  worker 2 nhận lượt mới và resume cùng run → kết quả cuối giống chạy một worker: không message trùng, không assignment
  trùng, trạng thái run đúng, effect ghi ra ngoài tối đa một lần (đếm ghi của fixture MCP), audit có `lease_lost`.
- Chạy lại bộ test crash-resume của bản sửa C-1 với fencing bật.

## Câu hỏi mở

1. Bọc checkpointer để fencing cả checkpoint (chặt hơn, đụng LangGraph) hay chấp nhận tối đa một bước lặp (mục 4)?
2. Có cần chỉ số/cảnh báo vận hành cho số lượt mất lease (dấu hiệu DB/worker quá tải) không?
