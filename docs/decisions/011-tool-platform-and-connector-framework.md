# ADR 011 — Nền tảng tool & connector framework (F21)

- Trạng thái: Proposed
- Ngày soạn: 24/09/2026
- Decision owner: Project Lead
- Người/ngày phê duyệt: chưa có
- Spec liên quan: chưa có — spec implementation chỉ viết sau khi ADR được duyệt

## Bối cảnh

Nhu cầu mở độ phủ tool của hệ thống theo hướng trợ lý đa dụng (tìm web, đọc URL, phân tích tài liệu, chạy code, soạn thảo/gửi liên lạc…) mà không phá vỡ policy framework hiện hành. Roadmap đã scoped F21 (integration framework / connector catalog) nhưng chưa có định hướng kỹ thuật nào được duyệt.

Hiện trạng kiến trúc tool (kiểm chứng trên code 24/09/2026, nhánh làm việc F22 — các mốc chính có sẵn trên main):

- Hai tool cứng `read_metrics`, `retrieve_evidence` (`backend/agents/catalog.py:7`); model chọn tool qua structured output với `Literal` type (`backend/harness/runtime/types.py`) và danh sách tool được liệt kê bằng prompt text (`openai_model.py`) — không có function calling schema động.
- Tool chỉ chạy ở leaf specialist; config API từ chối gắn tool cho coordinator/agent có delegation (`agent_configuration.py`).
- Authorization ba lớp đã có: pre-check theo execution scope trong adapter (`runner.py`), deny → `waiting_human` `wait_reason="access"` không persist payload (`graphs.py`), re-check `source.read`/`knowledge.retrieve` trên toàn context trước mỗi model call (`context_access.py`). Quyền = requester ∩ agent ∩ scope; delegation chỉ thu hẹp.
- Run pin snapshot cấu hình (`run_config_snapshots`, migration 0007); child kế thừa đúng version; thiếu snapshot fail closed.
- Chưa có MCP, webhook, OpenAPI-import hay bất kỳ cơ chế nối tool ngoài qua HTTP; outbox + SSE chỉ là event nội bộ (ADR 004 D11).
- Migration nền liên quan đã có: 0007 (snapshot), 0008 (agent configuration), 0010 (knowledge chunks Google RAG).

## Phương án

Các phương án dưới đây là các phương án đã xem xét trong trao đổi nội bộ 24/09/2026; chưa có nghiên cứu bổ sung ngoài trao đổi.

**Định vị sản phẩm:**

- (a) Nền tảng agent doanh nghiệp với connector catalog lớn — governance giữ nguyên, breadth đến từ catalog. ✅ chọn
- (b) General-purpose assistant kiểu consumer, governance lỏng hơn — loại: mâu thuẫn policy framework hiện hành (quyền gắn requester, outward write approval-default).
- (c) Chỉ thêm vài tool demo, không đụng kiến trúc — loại: không giải quyết yêu cầu "thêm tool qua HTTP không hardcode".

**Cơ chế nối tool ngoài:**

- (A) MCP (Model Context Protocol) qua Streamable HTTP, platform làm MCP client — discover động qua `tools/list`, gọi qua `tools/call`, có Python SDK khớp stack FastAPI. ✅ chọn làm giao thức chính
- (B) OpenAPI import — sinh tool từ spec REST có sẵn; chọn làm adapter phụ thêm sau (chất lượng mô tả spec thực tế thường kém).
- (C) Tự định nghĩa registration schema riêng — loại: phải bọc adapter cho từng provider, không có hệ sinh thái, ngược mục tiêu "không hardcode".

## Quyết định

Các điểm D1–D9 đã thống nhất trong trao đổi nội bộ 24/09/2026 với người yêu cầu; **chưa có điểm nào được Project Lead xác nhận** — ADR này là căn cứ để trình duyệt.

- **D1 — Định vị:** phương án (a). Tool ngoài và tool nội đi cùng một gateway policy; không có kênh quyền riêng cho tool ngoài.
- **D2 — Catalog 8 family, rollout theo tier R → RX → W → X:** R (đọc nội bộ: KB, metrics, HRIS) → RX (đọc từ ngoài: `web_search`, `web_fetch`, kèm quy tắc provenance untrusted-content bắt buộc) → W (ghi nội bộ: email nội bộ, Teams/Slack, task, notify) → X (outward write: gửi ra ngoài org, ticket, calendar).
- **D3 — Cơ chế:** MCP Streamable HTTP là giao thức chính; mọi registration (MCP hoặc OpenAPI sau này) quy về một định nghĩa tool nội bộ duy nhất (normalization layer): `tool_id`, mô tả, JSON Schema, risk tier, action mapping, `auth_ref`, version. Model không bao giờ thấy URL ngoài; mọi call qua backend gateway nơi `authorize()` chạy trước khi rời hệ thống. MCP chỉ là outbound client nên không mâu thuẫn ADR 004 D11.
- **D4 — Policy mapping:** action mới `tool.execute` (resource_type = tool family, resource_id = `tool_id`) làm cổng RBAC thống nhất; tool trả dữ liệu vào context vẫn cần action dữ liệu bên dưới (`sql_query` cần `source.read` trên datasource); gắn tool vào agent ≠ cấp quyền, default-deny, deny → `waiting_human` như hiện tại; tool tier X tạo proposal/wait cho human duyệt rồi mới `tools/call`. Chi tiết diễn đạt trong [draft addendum policy](policy-framework-tool-addendum-draft.md) đi kèm — chưa hiệu lực.
- **D5 — Danh tính connector:** hai chế độ `service_account` (mặc định, tool hạ tầng) và `oauth2_obo`; tool family mang dữ liệu nội bộ (HRIS, SQL, SharePoint/Drive) bắt buộc ưu tiên OBO khi hệ thống đích hỗ trợ. Secrets chỉ qua `auth_ref` trỏ env/secret store. Audit giữ actor = requester. Egress chỉ tới connector đã đăng ký, chặn internal IP, bắt TLS.
- **D6 — Topology:** giữ leaf-only; coordinator/specialist relay không dùng tool trực tiếp (non-goal có chủ đích — root scope là phạm vi rộng nhất, không đặt khả năng hành động tại tầng lập kế hoạch).
- **D7 — Pinning catalog động:** ba tầng connector registry (admin) → org tool catalog (DB, manifest versioned) → run snapshot (pin manifest lúc tạo run, child kế thừa). Schema drift giữa chừng → fail closed; connector sập → tool báo `tool_not_available`, run không fail toàn bộ.
- **D8 — Onboarding connector:** registration là hành vi admin tầng org; connector mới = dormant, ba chốt chặn độc lập (enable catalog / bind agent / grant policy) phải mở hết mới chạy; không marketplace tự động, không tool-retrieval.
- **D9 — Sequencing đề xuất:** M1 (normalization + MCP client + `tool.execute` + tool R/RX trên fixture MCP server) → M2 (tier X approval gate + OBO + connector nội bộ thật) → M3 (admin catalog UI). M1 demo được không cần contract với bên ngoài.

Hệ quả kỹ thuật bắt buộc (thuộc implementation, không phải quyết định governance): interface model hiện tại là structured output `Literal` hai tool → cần đổi sang envelope call tool tổng quát (`tool_id` + args) validate ngược qua JSON Schema đã pin.

**Phần KHÔNG được quyết định bởi ADR này:** spec implementation và allowed paths của từng task; mốc ngày cụ thể trong lịch dự án; dataset/eval business; connector production thật; việc duyệt nội dung policy (thuộc addendum riêng).

## Lý do và hệ quả

Việc chọn định vị (a) do người yêu cầu xác nhận trong trao đổi. Các nhận định kỹ thuật dưới đây là phân tích tác giả để review:

- Tái sử dụng nguyên văn cơ chế đã kiểm chứng (ba lớp authorization, wait/access, snapshot pin, audit append-only) thay vì chế kênh quyền riêng — đây là nội dung chính của yêu cầu "tool ngoài = tool nội về RBAC/policy".
- OBO cho dữ liệu nội bộ là defense-in-depth: service account một mình khiến "requester ∩ scope" chỉ còn giá trị tại gateway; hệ thống đích phải có khả năng từ chối theo đúng người.
- Rủi ro đã nhận diện: supply-chain MCP server bên thứ ba (kiểm soát chính = onboarding admin + ba chốt chặn; chưa có sandbox đánh giá connector tự động — mở); MCP spec di chuyển (pin version SDK/transport theo milestone); latency/availability connector ngoài (degrade có kiểm soát, chưa có cache — mở); chất lượng mô tả tool khi OpenAPI import (mở, M2+).
- Ảnh hưởng module: thêm gateway/tool catalog (migration DB mới), đổi envelope model interface, mở rộng run snapshot, mở từ vựng policy (theo addendum nếu được duyệt), thêm mặt admin FE (M3). Không đổi contract API hiện có (ADR 004).
- Kiểm chứng đề xuất: fixture MCP server deterministic cho integration test (pin/drift/deny/audit) và demo e2e M1.

## Quan hệ với quyết định khác

- **ADR 009 (platform-first scope reset):** khớp hướng platform trước; ADR này cụ thể hóa mảng tool/connector của platform.
- **ADR 004 D11:** không mâu thuẫn — MCP là outbound client của backend, không thêm webhook vào API surface.
- **ADR 007:** secrets qua env/secret store, không hardcode — D5 kế thừa nguyên tắc này.
- **ADR 008 (Google demo source):** connector R-tier thật (Drive/Sheets) thuộc M2, sau khi OBO có.
- **[Policy framework](policy-framework-decisions.md):** D4/D5 mở rộng từ vựng framework — thực hiện qua [draft addendum](policy-framework-tool-addendum-draft.md) riêng, chỉ có hiệu lực khi được duyệt; file policy hiện hành không đổi trong PR này.
- **Roadmap F21:** ADR này làm cụ thể định hướng F21; spec task (mã feature, allowed paths, acceptance) viết sau khi duyệt.
