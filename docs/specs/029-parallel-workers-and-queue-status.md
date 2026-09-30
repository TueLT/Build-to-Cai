# SPEC 029 — Nhiều worker song song và hiện trạng thái "đang xếp hàng"

- Trạng thái: **Approved (thiết kế)** — 30/09/2026. Project Lead chọn làm A (nhiều worker) + C (hiện hàng chờ) trước; B (không chặn hội thoại khi chờ người) để trong [tài liệu tối ưu](030-optimization-backlog.md).
- Nhánh: chưa tạo. Làm sau Spec 028 (cùng sửa `tools/dev/start-all.mjs`).
- Triển khai (phần đã làm): `docs/implementation/platform-core.md` §28.
- Quyết định nền: [Spec 025](025-run-activity-timeline.md) (dòng hoạt động), `docs/implementation/basic-conversation-flows.md` (mỗi hội thoại tối đa một request active), lease/claim B3–B5.

## Vấn đề

- Một worker xử lý **một request tại một thời điểm** (`backend/harness/coordination/runner.py`: claim → chạy tới xong hoặc chờ → request sau). Hai người dùng hỏi cùng lúc thì người sau chờ cả run của người trước (K1 ~60 giây, K2 vài phút).
- Tin nhắn mới trong hội thoại đang có request active (kể cả đang chờ duyệt/trả lời) nằm `queued` nhưng giao diện không cho biết vì sao chưa chạy.

## Mục tiêu

1. **A — N worker song song:** chạy nhiều process worker; mỗi process như hiện tại. Claim đã an toàn (`FOR UPDATE SKIP LOCKED`, lease, reclaim).
2. **C — Hiện hàng chờ:** tin nhắn đang `queued` hiện "Đang xếp hàng sau yêu cầu trước" kèm lý do (đang chạy / đang chờ bạn duyệt / đang chờ bạn trả lời) và link tới phiếu duyệt hay câu hỏi đang chờ.

## Ngoài phạm vi

- Worker đa luồng trong một process; phân phối worker qua nhiều máy.
- Đổi quy tắc một request active mỗi hội thoại, hủy request đang chờ, coi tin mới là trả lời (xem 030).

## 1. Nhiều worker (A)

- `CAI_WORKER_COUNT` (mặc định 2 ở `local`, 1 nơi khác; trần theo ADR 007): `npm run dev:all` chạy N process worker, log gắn nhãn `worker-1`…; `npm run dev:worker` giữ 1.
- Các việc định kỳ chỉ nên chạy một chỗ (routine tick, dọn sandbox, gán `delivery_seq` outbox, hết hạn approval, retire graph version): kiểm tra từng việc chạy song song có an toàn không (khóa DB/điều kiện UPDATE); việc nào không an toàn thì chỉ worker "leader" chạy (advisory lock Postgres), không dựa vào số thứ tự process.
- Giới hạn: kết nối DB, bộ nhớ (mỗi worker là một process Python + LangGraph), rate limit OpenAI — ghi trong docs.

## 2. Hiện hàng chờ (C)

- API trả cho mỗi request `queued` của hội thoại: vị trí trong hàng, request đang active phía trước và trạng thái của nó (`running` / `waiting_human` + `wait_reason` + id phiếu duyệt/câu hỏi nếu người xem có quyền).
- Event hiện có (`run.status_changed`, trạng thái request) đủ để cập nhật trực tiếp; thêm event nếu thiếu, bền qua outbox như Spec 025.
- Web: dưới tin nhắn đang chờ, một dòng mờ "Đang xếp hàng sau yêu cầu trước — đang chờ bạn duyệt" + link cuộn tới phiếu; khi request được claim thì chuyển sang dòng hoạt động của Spec 025.

## Acceptance criteria

1. Hai người dùng gửi hai yêu cầu cùng lúc với `CAI_WORKER_COUNT=2`: hai run chạy song song (thời gian gần bằng một run), không claim trùng, không event trùng/mất.
2. Việc định kỳ không chạy trùng gây lỗi (routine không kích hai lần, outbox không gán trùng seq).
3. Gửi tin khi request trước đang chờ duyệt: tin hiện "đang xếp hàng… đang chờ bạn duyệt" với link đúng; duyệt xong thì tin chạy.
4. Người không có quyền không thấy chi tiết request phía trước (chỉ "đang xếp hàng").
5. Test chạy đủ bộ một lần trước merge.
