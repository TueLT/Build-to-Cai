# Routine → alert — F routine / Spec 002, 004, 005, 007

> **Legacy / tham khảo GSM v0.** Tài liệu này mô tả flow giai đoạn GSM v0 (trước Spec 009). Nội dung GSM (agent, policy, fixture trong `configs/`, headline, handoff HR, luật T10, đường cấu hình file-based) đã bị gỡ khỏi `main` ở Spec 009 Phase F và còn ở nhánh `legacy/full-scope`. Tên file, lệnh và ID nêu dưới đây có thể không còn tồn tại. Cơ chế hiện hành: [platform-core.md](platform-core.md).

Routine gọi cùng queue/worker/harness như chat. Scheduler chỉ ghi request; notification alert chỉ xuất hiện sau khi run thành công và output được ghi bền. Headline là fixture có nhãn mô phỏng, không phải tin VnExpress thật. Chỉ số GSM và dataset T01/T02 vẫn chưa được chốt.

## Contract

- `POST /routines`: agent, task_content, schedule, timezone, enabled; creator resolve từ identity. Trả routine/version/conversation ID.
- `GET /routines` và `GET /routines/{id}`: chỉ creator có grant `routine.read`; gồm conversation, lịch tiếp theo, occurrence cuối và run ref nếu đã claim.
- `PATCH /routines/{id}`: `expected_version`; chỉnh lịch/timezone/nội dung/agent/enabled. Key replay giữ receipt; version cũ bị 409.
- `POST /routines/{id}/trigger`: rehearsal riêng `manual`, kể cả routine đang tắt; receipt chứa request/conversation, không giả là lịch đến hạn. Không tạo task trên board.
- Mutations đều bắt `Idempotency-Key`; cùng key khác payload bị 409, replay vẫn kiểm quyền hiện hành.

## Scheduler và persistence

Lịch hỗ trợ daily `HH:MM`, hoặc dạng cron daily tương đương `0 9 * * *`, được chuẩn hóa thành `09:00`. Timezone là IANA; demo đã chốt `Asia/Ho_Chi_Minh`. `RoutineServices.tick(now, org_id=...)` chạy từ worker. Run được submit trong phút đến hạn; qua phút đó ghi `skipped`, không chạy bù. Lịch mới bắt đầu ở lần đến hạn sau thời điểm lưu. Pause/re-enable đặt lịch kế tiếp, không hồi sinh occurrence cũ.

Migration `0005` thêm conversation/watermark vào routine, phân biệt manual/scheduled và pin routine version trên occurrence. Một routine giữ cùng conversation cho alert và follow-up. Routine row lock + unique `(org_id, routine_id, scheduled_at)` chống hai scheduler tạo trùng; manual replay dùng durable idempotency key. Occurrence, message, queued request, receipt và outbox nằm trong cùng transaction; rollback không để request mồ côi. Missed backlog xử lý tối đa 31 ngày/routine/tick, tối đa 100 routine/tick để không có transaction vô hạn.

## Quyền và giới hạn

Quyền routine gắn resource `routine:<creator_id>`, đồng thời kiểm creator ownership. Trước submit kiểm creator còn active, routine.trigger, agent.execute và quyền đọc/ghi conversation. Worker phải kiểm lại lúc dequeue; quyền không được đóng băng theo config. Nếu policy yêu cầu approval cho config/trigger thì service fail closed; flow xin duyệt config chưa thuộc implementation này. Policy file hiện do repository cache; đổi policy trong môi trường chạy cần reload/restart theo cơ chế hiện hành.

Chưa có cron tổng quát, catch-up, bulk reset dữ liệu demo hoặc quyền sửa routine người khác. Format schedule là giới hạn kỹ thuật của implementation daily, không chốt thêm nghiệp vụ. Scheduled occurrence `failed` ở admission không được auto chạy lại; creator sửa quyền rồi dùng rehearsal hoặc đợi lịch sau.

## Kiểm chứng

`tests/unit/test_routine_schedule.py`: timezone, daily boundary, daily cron normalization và reject lịch/timezone sai. `tests/integration/test_routines.py`: PostgreSQL thật cho create/update/replay, quyền, manual/scheduled dedupe đồng thời, skip missed, rollback atomic, HTTP contract và approval fail closed. Chạy integration serial trên DB test riêng vì fixture reset schema.

Tham chiếu: [PostgreSQL INSERT/ON CONFLICT](https://www.postgresql.org/docs/18/sql-insert.html) và [Python zoneinfo](https://docs.python.org/3/library/zoneinfo.html). Test không phải evidence real SharePoint/RAG hay toàn bộ hero flow.

## Wiring đã bổ sung

Worker gọi scheduler tick theo org, nhận diện routine request bằng occurrence bền. Run thành công ghi message/citation và routine.alert cùng transaction; notification mở conversation tương ứng. FE có tạo/sửa lịch, bật/tắt và chạy ngay. Header identity local và fixture adapter không thay SSO/connector thật. Xem demo-fixture-testing.md để chuẩn bị bản test.
