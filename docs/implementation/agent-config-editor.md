# Config agent từ FE — tuần 1

> **Legacy / tham khảo GSM v0.** Tài liệu này mô tả flow giai đoạn GSM v0 (trước Spec 009). Nội dung GSM (agent, policy, fixture trong `configs/`, headline, handoff HR, luật T10, đường cấu hình file-based) đã bị gỡ khỏi `main` ở Spec 009 Phase F và còn ở nhánh `legacy/full-scope`. Tên file, lệnh và ID nêu dưới đây có thể không còn tồn tại. Cơ chế hiện hành: [platform-core.md](platform-core.md).

## Dùng thử

1. Chạy migration tới `0008` (`npm run db:migrate`), seed principal demo nếu môi trường mới, rồi restart API/worker và cập nhật FE cùng version.
2. Mở **Thành viên**, chọn agent có sẵn trong danh bạ, mở tab **Cấu hình** của hồ sơ agent. Sửa tên/mô tả, role, instructions, model, delegation, skills/tools trong catalog.
3. **Lưu và áp dụng** có hiệu lực trực tiếp, không draft/approval. Nếu người khác vừa lưu cùng agent, API trả 409; tải lại và đối chiếu trước khi sửa tiếp. Không tự ghi đè.
4. **Mở chat thử** tạo conversation mới với agent đã chọn. Run hiển thị agent config revision và hash bundle thực tế. Quyền chat/tool/source vẫn được kiểm, không phát sinh grant từ editor.

Project Lead quản lý cấu hình chuẩn trên Google Sheet riêng; không import/sync Sheet, không tạo/clone agent.

## Code và storage

- `GET /agents` và `GET /agents/{id}/configuration` trả registry thật theo org của active user.
- `POST /agents/{id}/configuration-revisions` validate rồi lưu/apply atomically. `expected_version` chống stale edit; Idempotency-Key chống lưu lặp. Route `/apply` cũ chỉ xác nhận revision hiện hành, FE không dùng, không rollback hoặc xin approval ngầm.
- Migration `0008`: `agent_config_bundles` giữ config effective theo org; `agent_config_revisions` giữ revision/actor/receipt bất biến. Audit cùng transaction; lỗi audit rollback config. Khóa bundle khi save tránh thay đổi topology cạnh tranh.
- `configs/agents` là seed khi org chưa có bundle. Sửa file sau đó không ghi đè config DB. Request mới đọc effective registry; config/model/skill instructions được pin trong snapshot, child kế thừa. Run đang wait/restart vẫn dùng config cũ; quyền luôn kiểm lại.
- Role/instructions/skill đi vào model context. Tool bỏ chọn không được inject vào graph dù model vẫn yêu cầu. Self-edge, target không hợp lệ, specialist gọi ngang và cycle bị từ chối.

## Catalog và giới hạn

- Model lấy từ `configs/models.json`; UI hiển thị model_ref và tên model. Hai model_ref seed hiện đều trỏ `gpt-5.6-luna`, không phải hai model khác nhau.
- Hai tool runtime hiện có là `read_metrics`, `retrieve_evidence`, dùng trực tiếp ở leaf specialist. Coordinator/specialist relay giao việc cho leaf; API từ chối gắn direct tool vào hai loại này thay vì lưu lựa chọn không chạy được.
- Skill catalog đọc `configs/skills/*.json`: `skill_id`, `name`, `instructions`. Repo chưa có skill nghiệp vụ nên UI hiển thị catalog trống; test fixture riêng kiểm cơ chế pin/nạp skill, không tự thêm skill nghiệp vụ.
- Theo quyết định demo, active human cùng org được xem/sửa trực tiếp trong môi trường `local`/`test`. Unknown/disabled user, anonymous và agent khác org bị chặn. Production chưa bật editor theo ngoại lệ này.
- Chưa có history/rollback UI hoặc quản trị grant/catalog trên FE. Revision được lưu để đối chiếu. Các màn Studio/workspace mock không tự trở thành editor thật. Mobile còn hạn chế app shell/sidebar hiện có; không chứng nhận mobile-ready.

## Kiểm chứng

470 backend tests pass, 3 parametrized tests cho route pending được skip vì không còn route pending trong bộ này; 50 FE tests pass; typecheck/build và contract export check pass. Browser dùng API/PostgreSQL thật: save/apply → GET/reload → conversation mới, không approval. Model trong môi trường browser smoke là scripted, không phải một lần eval OpenAI mới. Sau thay đổi ẩn inspector mô phỏng trên màn config, 12 FE tests liên quan và build được chạy lại, pass.

Test gồm hai tester sửa cùng version, idempotency, audit rollback, topology/catalog, org/identity boundary, đổi config giữa input wait rồi restart, pin skill, bỏ chọn tool và giữ digest snapshot cũ. Dataset business không đổi.

Tham khảo kiểm stale version: [SQLAlchemy versioning](https://docs.sqlalchemy.org/en/20/orm/versioning.html). Code dùng SQLAlchemy Core, khóa bundle và so sánh `expected_version` trực tiếp, không dựa vào ORM version counter.
