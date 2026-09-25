# Pin cấu hình theo run

> **Legacy / tham khảo GSM v0.** Tài liệu này mô tả flow giai đoạn GSM v0 (trước Spec 009). Nội dung GSM (agent, policy, fixture trong `configs/`, headline, handoff HR, luật T10, đường cấu hình file-based) đã bị gỡ khỏi `main` ở Spec 009 Phase F và còn ở nhánh `legacy/full-scope`. Tên file, lệnh và ID nêu dưới đây có thể không còn tồn tại. Cơ chế hiện hành: [platform-core.md](platform-core.md).

Run mới ghi `runs` và `run_config_snapshots` trong cùng transaction trước khi gọi model. Snapshot chứa agent instructions, role, model binding, danh sách delegate/supervisor, giới hạn output tokens và timeout model. `runs.config_version` là SHA-256 của toàn bộ bundle; khác với hash riêng từng `AgentConfig`.

Child kế thừa bundle của parent, kể cả khi file config đã đổi. Worker restart/resume dựng lại graph family từ snapshot bền: không đọc prompt, binding hoặc topology mới cho run cũ. Request mới đọc lại file config. Snapshot được bảo vệ khỏi UPDATE/DELETE; migration `0007` không backfill run cũ bằng cấu hình hiện tại. Run thiếu snapshot bị dừng với `missing_run_configuration` và phải tạo request mới.

Quyền hiện hành, credentials và dữ liệu nguồn không nằm trong snapshot. Chúng vẫn được kiểm/đọc theo cơ chế hiện hành. Snapshot không đóng băng mã graph, adapter, phiên bản thư viện hoặc nội dung fixture; thay đổi topology của mã vẫn cần đánh giá tương thích checkpoint. Approval TTL hiện dùng config vận hành hiện hành, ngoài phạm vi model settings đã pin.

Kiểm chứng: unit test đổi file rồi phục hồi JSON; integration test restart worker sau input wait, đổi prompt/model/tokens/timeout nhưng resume vẫn dùng bản cũ, request mới dùng bản mới; child kế thừa, DB chống sửa snapshot và legacy run không gọi model mới.

Tham khảo: [LangGraph checkpoints](https://reference.langchain.com/python/langgraph/checkpoints) lưu graph state theo thread; bundle cấu hình ứng dụng được lưu riêng để không phụ thuộc cache của process.

Snapshot mang `context_contract_version=1`: history lưu SourceRef, KnowledgeResult lưu corpus_refs để kiểm lại quyền trước model call. Snapshot cũ thiếu contract này không tự resume bằng context thiếu lineage; phải tạo request mới. Không tự backfill lineage bằng dữ liệu hiện tại.
