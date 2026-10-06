# SPEC 033 — Thiết lập model của org (trang Cài đặt)

- Trạng thái: **Draft** — chờ Project Lead duyệt. Người dùng chọn: thiết lập theo org; quyền `agent.configure`; trần token không vượt giá trị env.
- Quyết định nền: ADR 007 (config T08 từ environment), [run-config-pinning](../implementation/run-config-pinning.md) (run pin snapshot), [agent-config-editor](../implementation/agent-config-editor.md) (config editor chỉ ở `local`/`test`/`demo`).

## Mục tiêu

1. Mục "Cài đặt" trong sidebar cho người cấu hình agent chỉnh, không phải sửa `.env` hay khởi động lại worker:
   - **số token đầu ra tối đa mỗi lượt model** và **model áp cho mọi agent** của org;
   - **budget lượt model** của một run và của cả cây run (kiểm soát chi phí mỗi yêu cầu);
   - **chế độ tóm tắt suy nghĩ** (Spec 025): tắt / tự động / chi tiết.
2. Run mới dùng thiết lập đã lưu; run đang chạy giữ giá trị đã pin.
3. Xem lịch sử thay đổi và dùng lại một bản cũ.

## Ngoài phạm vi

- Thiết lập theo từng agent (model riêng của agent vẫn sửa ở trang Tác tử) hoặc theo từng người dùng.
- Sửa catalog `configs/models.json` (thêm model, đổi tên model của provider) từ UI.
- Timeout model và các thông số T08 khác (lease, retry, streaming, pagination…).
- Nâng giá trị vượt env: env luôn là trần.

## 1. Lưu trữ

- Bảng `org_model_settings` (migration 0029), append-only: mỗi lần lưu là một revision (`revision` lớn nhất là hiện hành), gồm `max_output_tokens`, `model_ref`, `max_model_steps`, `tree_max_model_steps`, `reasoning_summary`, `actor_id`, `idempotency_key`, `request_digest`.
- `max_output_tokens` null = dùng `CAI_MODEL_MAX_OUTPUT_TOKENS`. Giá trị đặt phải trong 1..`CAI_MODEL_MAX_OUTPUT_TOKENS`, vì env là trần của platform. Nếu sau đó env bị giảm, worker vẫn lấy min(giá trị org, env).
- `model_ref` null = model riêng của từng agent. Giá trị đặt phải có trong catalog `models.json`. Nếu sau đó model bị bỏ khỏi catalog, worker bỏ qua ghi đè (log cảnh báo) thay vì làm hỏng request.
- `max_model_steps` / `tree_max_model_steps` null = `CAI_RUN_MAX_MODEL_STEPS` / `CAI_RUN_TREE_MAX_MODEL_STEPS`. Giá trị đặt không được vượt env. Budget cây hiệu lực không được nhỏ hơn budget một run hiệu lực (Spec 015 §2); lúc chạy, budget một run bị hạ theo budget cây nếu env đổi sau khi lưu.
- `reasoning_summary` (`off` | `auto` | `detailed`) null = `CAI_REASONING_SUMMARY`. Env `off` (mặc định ở production) thì org chỉ đặt được `off`, không bật lại được.

## 2. API

Mỗi route đi qua `PlatformServices.authorize` và có dòng trong `route_authorization.py`.

- `GET /settings/model` → `ModelSettingsView`: giá trị đã lưu, giá trị hiệu lực (`effective_*`), trần env (`*_ceiling`), chế độ tóm tắt mặc định và việc có bật được hay không, catalog model, `version`, người/thời điểm sửa cuối. 200/403 quyết định FE có hiện mục "Cài đặt" hay không.
- `GET /settings/model/revisions` → `ModelSettingsRevisionPage`: các revision, mới nhất trước, có phân trang. "Dùng lại" một bản cũ = FE điền giá trị cũ vào form, người dùng bấm Lưu (tạo revision mới), không có route khôi phục riêng.
- `PUT /settings/model` (`UpdateModelSettingsCommand`: `expected_version` + 5 field trên) thay toàn bộ thiết lập; null = bỏ ghi đè. Có Idempotency-Key; lệch `expected_version` trả 409; vượt trần env, budget cây nhỏ hơn budget một run, model lạ hoặc bật tóm tắt khi env tắt trả 422 `invalid_configuration`. Mỗi lần lưu ghi audit `org.model_settings.applied`.
- Quyền: vì thiết lập ảnh hưởng mọi agent, cả đọc lẫn lưu đều cần `agent.configure` trên **mọi** agent của Template hiện hành (từ Spec 058 §12 chỉ role admin khai `agent.configure`; người giám sát không tự có). Thiếu quyền trên một agent là 403. Như config editor, `production` bị từ chối (`demo_configuration_only`).

## 3. Runtime

Khi tạo run mới (`coordinator_for_agent`), worker đọc revision hiện hành và pin vào `RuntimeSnapshot`:

- `max_output_tokens` = min(giá trị org hoặc env, env);
- `model_ref` của mọi agent = model org chọn, `models` chỉ gồm binding của model đó;
- `max_model_steps`, `tree_max_model_steps`, `reasoning_summary`: field tùy chọn mới của snapshot, **chỉ ghi khi khác env**. Nhờ vậy snapshot (và digest) của org không ghi đè giữ nguyên như trước Spec 033; snapshot thiếu field thì worker dùng env như cũ.

Run con dùng snapshot của run cha nên cả cây cùng budget. Run đang chạy và resume đọc snapshot đã pin nên không đổi.

## 4. Web

Trang `/settings` có ba nhóm: Model và token (dropdown model "Theo từng agent" + catalog, ô số token), Ngân sách lượt model (hai ô số), Tóm tắt suy nghĩ (dropdown; khi env tắt thì các lựa chọn khác "Tắt" bị khóa). Ô số để trống = mặc định deployment; form kiểm 1..trần và quan hệ hai budget ngay khi nhập. Nút Lưu gửi `expected_version`; khi gặp 409, trang tải lại bản mới nhất và báo cho người dùng. Phần Lịch sử liệt kê các phiên bản, có nút "Dùng lại" cho bản cũ.

## 5. Bố cục trang Cài đặt

Trang Cài đặt có menu con bên trái; mỗi mục một route và hiện theo probe quyền riêng:

- **Model** (`/settings`): nội dung §4; hiện khi `GET /settings/model` trả 200.
- **Kết nối** (`/settings/connectors`): trang Kết nối của Spec 016/018 chuyển vào đây, thay mục "Kết nối" riêng trên sidebar. Hiện khi `GET /connectors` trả 200 (`connector.manage`). Bố cục dạng lưới thẻ (icon chữ cái, tên, mô tả, máy chủ, nút ＋), hai tab "Của org" / "Khám phá" và ô tìm kiếm; bấm thẻ mở chi tiết (trạng thái, giới hạn, tài khoản, tool, Ngắt kết nối). Không có nút thêm connector theo URL: allowlist vẫn là danh mục của deployment.

Mục "Cài đặt" trên sidebar hiện khi có ít nhất một trong hai quyền. `/connections` cũ (và URL quay về của OAuth connector, `CAI_GOOGLE_MCP_RETURN_URL`) tự chuyển sang `/settings/connectors`, giữ query `?connector=…&oauth=…`. API connector không đổi.

## Câu hỏi mở

- Q27.1: Có cần tách quyền riêng (ví dụ `org.settings.manage` trên org) thay vì yêu cầu `agent.configure` trên mọi agent không? Agent mới tạo sau khi lưu sẽ làm người đang giữ quyền mất quyền sửa, cho tới khi họ được gắn làm người giám sát agent đó.
- Q27.2: Có cho người chỉ có `agent.read` xem thiết lập (chỉ đọc) không?
