# SPEC 017 — Độ bền harness (lấy từ PR #61)

- Trạng thái: **Approved (thiết kế)** — 27/09/2026. Project Lead chốt trong trao đổi: mang năm sửa lỗi đã wire của PR #61 sang graph hợp nhất; giới hạn kích thước kết quả tool/context để spec riêng.
- Nhánh: chung một nhánh với Spec 014–017 (tên nhánh do Project Lead đặt khi push)
- Thực hiện: đã implement (commit trên nhánh Spec 015, chưa review); chi tiết ở [platform core §19](../implementation/platform-core.md#19-độ-bền-harness-spec-017), provenance Hermes ở `docs/implementation/hermes-harness-provenance.md`.
- Nguồn: PR #61 (`dev/multi-agent-harness-TueLT`, commit `8b85c2e`, tác giả Tri Tue). Mục 1 có gốc từ Hermes (`tools/async_delegation.py`, commit `be59f0411e8fffa1e6f48425f7885c5c6badb705`, MIT) theo `docs/implementation/hermes-harness-provenance.md` của PR #61.
- Quyết định nền: [Spec 015](015-unified-agent-graph.md), [platform core](../implementation/platform-core.md)

## Mục tiêu

Đóng các lỗ hổng về độ bền mà PR #61 đã sửa trên harness hai graph, làm lại trên graph hợp nhất (Spec 015), mỗi mục có regression test.

## Ngoài phạm vi

- Giới hạn kích thước kết quả tool/context (HM-09): spec riêng.
- `budget.py`, `dispatch.py`, `tool_dispatch.py`, `context_limits.py`, các biến `CAI_HARNESS_MAX_*`, spec/plan/review log của PR #61: không mang sang (Spec 015 đã có budget cây và dispatch song song).
- Thay đổi hành vi của PR #61 trên `build_coordinator_graph`/`build_specialist_graph` (đã bị Spec 015 bỏ).

## Hạng mục

| # | Hạng mục | Tham chiếu PR #61 | Hành vi cần có |
| --- | --- | --- | --- |
| 1 | Quét lost wake-up | `orchestrator.py` / `worker.py` `resume_completed_assignments`, stage trong `runner.py` | Worker định kỳ tìm run cha ở `waiting_children` mà mọi con đã có kết quả nhưng chưa resume (crash sau khi commit kết quả con, trước khi đánh thức cha) và resume đúng một lần qua CAS hiện có |
| 2 | Kiểm `EffectReceipt` | `graphs.py` (bước apply effect) | Receipt pending/không rõ trạng thái → `effect_outcome_unconfirmed`, không coi là thành công; không apply lại effect |
| 3 | Ràng buộc định danh khi resume approval | `worker.py` (query resume approval) | Worker chỉ resume khi `wait_id`, `revision` và actor = `approver_ref` khớp với wait đang mở (phòng thủ nhiều lớp; API đã kiểm ở `platform.py`) |
| 4 | Từ chối kết quả con xung đột | `orchestrator.py` (ghi kết quả con) | Kết quả trùng lặp giống hệt → idempotent; khác nội dung cho cùng assignment → từ chối, không ghi đè, có log/audit |
| 5 | Race unique composite | `persistence/effect.py:87` | `on_conflict_do_nothing()` không chỉ định target để conflict trên `(org_id, effect_key)` cũng đi vào nhánh đọc effect đã commit |

## Ghi công

- Commit mang `Co-authored-by: Tri Tue` (tác giả PR #61).
- Code của mục 1 kèm ghi chú nguồn Hermes + MIT notice; thêm/ghi vào tài liệu provenance trong `docs/implementation/` (chỉ phần thực sự chuyển thể).

## Phạm vi file/module

- `backend/harness/coordination/` (`graphs.py`, `orchestrator.py`, `worker.py`, `runner.py`)
- `backend/persistence/effect.py` và store liên quan
- Test unit/integration tương ứng; `docs/implementation/platform-core.md`; tài liệu provenance

## Acceptance criteria

1. Test tái hiện: kết quả con đã commit, cha không được đánh thức → sau một vòng quét, cha resume đúng một lần; hai worker quét đồng thời không resume trùng.
2. Receipt pending/không rõ → run ghi `effect_outcome_unconfirmed`, effect không bị gọi lại.
3. Resume approval với `wait_id`/`revision`/actor sai ở tầng worker → không resume.
4. Kết quả con trùng giống hệt → idempotent; khác nội dung → bị từ chối, kết quả đầu giữ nguyên.
5. Insert effect đồng thời cùng key → mọi caller nhận cùng receipt, không `IntegrityError`.
6. Toàn bộ unit, integration, web, E2E, route-coverage xanh.

## Verification

- Dự kiến: `npm run test:api`, `npm run test:db`, `npm test`, `npm run build`, `npm run test:e2e`; tham khảo test tương ứng trong PR #61 khi viết regression test.
- Chưa chạy gì cho spec này.

## Bổ sung sau audit harness 01/10/2026

Ba finding High của [audit](../reviews/harness-audit-2026-10-01.md) sửa trên cùng khu vực, mô tả ở [platform core §19](../implementation/platform-core.md#19-độ-bền-harness-spec-017) mục 6–8: lượt bị gián đoạn resume cùng run từ checkpoint, effect `executing` thành `unconfirmed` (C-1; khớp Spec 003 §3 "Resume wait/crash dùng cùng run/thread"); key delegate theo lượt (D-1; Spec 003 §2); nguồn `file:` trong history kiểm ở mức hội thoại (B-1).

## Kết quả review

Chưa có.
