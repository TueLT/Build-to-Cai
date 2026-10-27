# Flow approval → HR handoff

> **Legacy / tham khảo GSM v0.** Tài liệu này mô tả flow giai đoạn GSM v0 (trước Spec 009). Nội dung GSM (agent, policy, fixture trong `configs/`, headline, handoff HR, luật T10, đường cấu hình file-based) đã bị gỡ khỏi `main` ở Spec 009 Phase F và còn ở nhánh `legacy/full-scope`. Tên file, lệnh và ID nêu dưới đây có thể không còn tồn tại. Cơ chế hiện hành: [platform-core.md](platform-core.md).

21/09/2026 · F05, Spec 002–005. Tiếp nối chat/human input của PR #18 đã merge.

## Hành vi

- Tạo proposal revision mới → lưu notification cho **human approver trực tiếp** và hai outbox event `approval.requested`, `notification.created` trong cùng transaction. Không broadcast cấp trên, không gửi HR trước khi duyệt. Notification chỉ chứa lời nhắc và proposal ID; đọc nội dung vẫn qua policy của API approval.
- Retry ghi cùng revision không tạo thêm notification. Revision mới có notification mới; mở notification luôn tải revision hiện hành để review, không tự approve nội dung cũ. Decision ghi `approval.decided` cùng transaction.
- FE tự cập nhật notification và task theo `runtimeConfig.pollIntervalMs` (hằng số, Spec 177), không chồng request khi API chậm; đổi persona/unmount hủy request cũ. Đây vẫn là polling, chưa phải SSE FE.
- Phiếu không còn pending hoặc đã hết hạn không cho gửi quyết định từ UI. Backend cũng chặn decision hết hạn bằng thời gian DB. Approve chỉ là tiếp nhận quyết định; worker tiếp tục kiểm binding/quyền rồi tạo task HR + notification + receipt.
- Reject không tạo HR effect; revise sinh revision mới và phải duyệt lại. Handoff idempotent giữ một task/notification HR; task HR vẫn open, demo dừng tại đó.

## Kiểm chứng

Kết quả 21/09: 363 tests BE (302 unit + 61 PostgreSQL integration), 27 tests FE pass; TypeScript/build pass. Bundle lớn vẫn là cảnh báo hiện có, không phải lỗi build.

- PostgreSQL tests: ghi proposal/notification/outbox cùng transaction, rollback khi outbox lỗi; replay không trùng; revision mới có notification; hết hạn bị từ chối.
- HTTP + worker tests: approver nhận notification, HR không đọc được approval của người khác; approve tạo task/notification cho HR; các gate quyền và idempotency hiện có vẫn pass.
- Harness với checkpoint PostgreSQL: reject không tạo effect; revise chưa tạo effect, approve revision mới sau dựng lại harness mới thực hiện.
- Browser riêng: FE nhận notification không refresh → mở phiếu → approve → thấy task ref → đổi persona HR → mở task từ notification. API/worker/policy/PostgreSQL thật, **model scripted và nội dung smoke**, không phải bằng chứng real RAG/SharePoint hoặc business metric.
- Desktop đã kiểm tra; mobile còn hạn chế layout/chuỗi ID dài của giao diện hiện có, chưa phải bản mobile hoàn chỉnh.

## Còn lại

SSE FE/reconnect, audit sink DB, routine/headline agent, delegation từ headline, SharePoint/RAG thật, dataset/metric T01–T02 và môi trường T05. UI config vẫn cần nối riêng. Không tự coi toàn hero flow đã hoàn tất.

Cơ chế lưu notification dùng outbox hiện có, theo [transactional outbox](https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/transactional-outbox.html); không thêm broker/framework.
