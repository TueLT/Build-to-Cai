# SPEC 062 — Bảng điều khiển admin: trace của lượt chạy, số liệu theo agent

- Trạng thái: **Draft, chờ Project Lead duyệt.** Code đã implement kèm test trên nhánh `feat/admin-trace-view`, chỉ merge sau khi spec được duyệt (cùng cách với Spec 061).
- Yêu cầu: leader muốn màn admin "hiện trace" (07/10/2026). Hiện tại tab Lượt chạy chỉ có link "Mở trace" sang LangSmith khi cấu hình `CAI_TRACE_URL_TEMPLATE`; spec này thêm bản xem tóm tắt ngay trong admin.
- Nền: [Spec 013 §4](013-admin-dashboard.md) (dashboard, link "Mở trace"), [Spec 038](038-langsmith-tracing.md) (cAI đẩy trace lên LangSmith, chỉ `local`/`test`/`demo`), [policy decisions](../decisions/policy-framework-decisions.md).
- Yêu cầu bổ sung (08/10/2026): đưa thiết kế mock admin vào app: (1) tab Tổng quan chia 3 cột, admin không hiện mục "Phòng"; (2) màn Cấu hình Template có dải số liệu, số liệu 24 giờ của agent đang xem và thẻ "Tác động"; (3) Tổng quan có biểu đồ 24 giờ và thẻ Template hiện hành. Xem §Số liệu theo agent và §Tổng quan theo mock.

## Điểm cần Project Lead quyết định

1. **Có cho hiện input/output của span không?** Trace chứa nội dung hội thoại và kết quả tool, có thể gồm dữ liệu của corpus mà admin không có quyền đọc. Đề xuất: **mặc định chỉ hiện cấu trúc** (tên, loại, trạng thái, thời lượng, token, mã lỗi), không hiện nội dung. Muốn xem nội dung thì dùng link sang LangSmith.
2. **Quyền xem:** đề xuất dùng `admin.view` (giống tab Lượt chạy), vì chỉ lộ metadata. Nếu quyết định hiện input/output thì cần quyền chặt hơn, ghi audit từng lần xem.
3. **Chỉ ở `local`/`test`/`demo`**, theo Spec 038. `production` chưa có chính sách dữ liệu nên tắt.

## Mục tiêu

- Từ tab Lượt chạy, admin bấm một lượt chạy và thấy **cây các bước** của nó: agent, lượt model, tool, giao việc, chờ người. Mỗi bước có trạng thái, thời lượng, token, mã lỗi.
- Không cần mở LangSmith để biết bước nào chậm hoặc lỗi.
- Giữ link "Mở trace" cho người muốn xem đầy đủ.

## Ngoài phạm vi

- Hiện input/output và prompt đầy đủ (xem điểm 1).
- Lưu trace vào DB của cAI. Spec 038 cấm kho trace cục bộ; spec này **không lưu**, chỉ đọc qua và trả về.
- Eval, dataset, so sánh trace, tính chi phí.
- Bật cho `production`.

## Thiết kế

**Backend.** Thêm một route đọc `GET /api/v1/admin/runs/{run_id}/trace`:
- Gate `admin.view`, qua `PlatformServices.authorize`, ghi audit; thêm dòng vào `backend/tests/route_authorization.py`.
- Chỉ nhận run thuộc org của caller. Run của org khác trả 404.
- Tính `trace_id` bằng `trace_id_for(run_id)` (Spec 038 §2), gọi API LangSmith bằng `LANGSMITH_API_KEY` **phía server**, chuẩn hóa thành cây `{span_id, parent_id, name, kind, status, started_at, duration_ms, tokens, error_code}` rồi trả về. Key không bao giờ xuống trình duyệt.
- Dùng `Client.list_runs(project_name, trace_id, select, limit)` của SDK `langsmith==0.12.6` (đã pin ở Spec 038); chữ ký hàm đã đối chiếu với SDK cài sẵn, **chưa chạy với LangSmith thật** (test dùng span giả).
- Giới hạn: tối đa 500 span mỗi lần (vượt thì cắt và `truncated: true`), timeout theo client của Spec 038, không retry. Chưa có cache; thêm khi thấy gọi lặp gây vấn đề.
- Run con: tìm run gốc qua `parent_run_id`, đọc trace của run gốc rồi chỉ trả nhánh bắt đầu từ span của run đang xem.
- Lỗi: `state` = `tracing_off` / `not_found` / `unavailable` trả 200; message lỗi của LangSmith không đưa vào response hay log (chỉ tên loại lỗi). `error_code` chỉ lấy phần trước dấu `:` đầu tiên của lỗi span.
- Trả về chỉ gồm các trường trên; **loại bỏ inputs, outputs, extra, metadata** trước khi trả (theo điểm 1).

**Giao diện.** Ở tab Lượt chạy, bấm một dòng (hoặc mã lượt chạy) mở ngăn bên phải như mock, hiện cây các bước (thụt lề theo cấp), thanh thời lượng theo tỷ lệ, chấm đỏ ở bước lỗi, và nút "Mở trace" như hiện nay. Có bản dịch Anh cho mọi nhãn mới. Cột Trace chỉ có link khi cấu hình `CAI_TRACE_URL_TEMPLATE`; chưa cấu hình thì ghi chú vì sao cột là —.

**Tổng quan và thanh bên (yêu cầu bổ sung).** Tab Tổng quan chia thành 3 cột (Lượt chạy; Phê duyệt & hàng đợi; Tool & hệ thống), mỗi chỉ số ghi rõ "Hiện tại" (theo trạng thái) hay "24 giờ gần nhất" (sự kiện), giữ đúng nghĩa của Spec 013. Người có `admin.view` không thấy mục "Phòng" ở thanh bên dù là thành viên phòng; việc này chỉ ẩn lối vào ở giao diện, không đổi quyền hay thành viên phòng, nên cần Project Lead xác nhận.

**Trạng thái và lỗi.**
- Tracing tắt hoặc chưa có trace cho run: ngăn ghi "Chưa có trace cho lượt chạy này" kèm lý do (tracing đang tắt / trace chưa đẩy lên). Không phải lỗi.
- LangSmith không trả lời, hết hạn, sai key: ngăn ghi "Không tải được trace" và nút thử lại. Bảng Lượt chạy không bị ảnh hưởng.
- Trace của run con nằm trong trace của run gốc (Spec 038): mở run con thì hiện cây con, có link lên run gốc.

## Số liệu theo agent (24 giờ)

- Route đọc `GET /api/v1/admin/agent-stats`, cùng gate `admin.view`, qua `PlatformServices.authorize`, có dòng trong `backend/tests/route_authorization.py`. Chỉ lấy dữ liệu của org người xem.
- Mỗi agent có hoạt động trong 24 giờ (theo lúc tạo run) hoặc có phê duyệt đang chờ: `runs`, `succeeded`, `failed`, `waiting_approvals` (theo hiện tại), `p50_duration_ms` (trung vị của run đã thành công, tính `updated_at - created_at`), `hourly` (24 phần tử, số run tạo mỗi giờ). Chỉ là số đếm và thời lượng, không nội dung.
- **Thời lượng là thời gian thực của run, gồm cả lúc chờ người duyệt**, nên run có phê duyệt cho giá trị lớn (vài chục giây tới vài phút). Vì vậy nhãn là "Thời lượng trung vị", không phải độ trễ của model.
- Đọc tối đa 20.000 run mới nhất trong cửa sổ; vượt thì số liệu chỉ phản ánh phần mới nhất.
- **Chưa có số token trung bình theo agent** (như mock): backend chưa có số liệu token theo run để tổng hợp; thêm khi có nguồn dữ liệu rõ.
- Màn Cấu hình Template (cần `role.manage`) gọi route này; người không có `admin.view` nhận 403 và phần số liệu tự ẩn, không ảnh hưởng việc sửa Template.

## Tổng quan theo mock

- Tab Tổng quan: 3 cột chỉ số (Lượt chạy; Phê duyệt & hàng đợi; Tool & hệ thống), mỗi chỉ số ghi "Hiện tại" hay "24 giờ gần nhất"; bên dưới là thẻ biểu đồ "Lượt chạy 24 giờ gần nhất" (mỗi cột một giờ, cột đỏ là giờ có run lỗi, kèm "tổng N · lỗi M") và thẻ "Template hiện hành" (mã Template và version, người lưu, số agent, số yêu cầu sửa Template chờ duyệt).
- Biểu đồ lấy từ `agent-stats`: thêm `hourly` và `hourly_failed` (24 phần tử, cả org). Thiếu quyền đọc thì thẻ ghi chú, các cột chỉ số vẫn hiện.
- **Trang chính (chat) giữ nguyên cho mọi người**, kể cả admin. Bản bảng điều khiển ở Trang chính đã làm rồi hoàn tác theo yêu cầu 08/10/2026.

## Bố cục admin theo mock (thanh bên, tab Template)

- **Tab Template trong Quản trị là màn sửa Template** (cùng màn của Spec 061, nhúng trong khung cao cố định). Bản so sánh version chỉ đọc cũ nằm trong khối thu gọn "So sánh các version (chỉ đọc)" bên dưới, không bỏ chức năng.
- Thứ tự tab: Tổng quan, Template, Lượt chạy & hàng đợi, Phê duyệt, Kết nối (MCP), Role & quyền, Yêu cầu sửa Template, Audit. Tab Phê duyệt hiện số phê duyệt đang chờ.
- **Mục "Cấu hình Template" riêng ở thanh bên bị bỏ**; URL `/template` chuyển sang tab Template của Quản trị. Việc này thay cho yêu cầu trước đó (mục riêng ở thanh bên, Spec 061) theo yêu cầu 08/10/2026.
  - *Sửa đổi 13/10/2026 (Project Lead):* đảo lại — "Tổng quan" (`/overview`) và "Template" (`/template`) là mục riêng ở thanh bên của admin, đứng trên "Quản trị"; trang Quản trị chỉ còn các tab vận hành (Lượt chạy, Trace, Phê duyệt, Kết nối, Role & quyền, Audit); admin đăng nhập vào thẳng Tổng quan.
- Với người có `admin.view`, thanh bên gọn như mock: Trang chính, Công việc, Agent, Thành viên, Quản trị, Cài đặt, Telegram; không có khối agent/hội thoại và mục Phòng. Cần Project Lead xác nhận việc admin không còn thấy danh sách hội thoại ở thanh bên.

## Bố cục tab Lượt chạy và Template theo mock (chỉ bố cục, không đổi màu/font)

- **Lượt chạy:** thẻ "Lượt chạy" có tiêu đề và ba bộ lọc (Trạng thái, Agent, Khoảng thời gian, nhãn nằm trên) chung hàng đầu thẻ, dòng hướng dẫn bên dưới, bảng; cả dòng bấm được để mở ngăn trace. Thẻ "Hàng đợi request" có bộ lọc trạng thái ở hàng đầu thẻ.
- **Ngăn trace:** ngăn bên phải rộng tối đa 780px, có thu/mở từng nhánh và "Thu hết/Mở hết", lọc theo loại bước và "Chỉ bước lỗi" (giữ các bước cha để cây vẫn đọc được), trục thời gian có vạch chia, dòng "Bước chậm nhất", bấm một bước để xem chi tiết (loại, trạng thái, bắt đầu, thời lượng và % tổng, token, bước cha, số bước con, mã lỗi). Vẫn chỉ cấu trúc, không nội dung. Phần cũ: ngăn bên phải rộng tối đa 560px, hàng đầu có mã run, agent · người khởi tạo, nút mở LangSmith (tắt kèm ghi chú khi chưa cấu hình link) và nút đóng; 4 ô (trạng thái, tổng thời lượng, token, số bước), dải ghi chú "chỉ cấu trúc", cây bước với thanh thời gian, trục thời gian.
- **Template:** dải 5 ô số liệu, rồi ba thẻ tách nhau (mục cấu hình, form, thay đổi chưa lưu kèm thẻ Tác động); không còn khung bao quanh.
- **Dễ đọc:** bảng admin dùng chữ 13px, tiêu đề cột không viết hoa, hàng thoáng và căn giữa; mã `run_<32 hex>`/`req_<32 hex>` hiện 8 ký tự đầu (mã đầy đủ ở tooltip và đầu ngăn trace); tab chữ 14px, tab Phê duyệt và Yêu cầu sửa Template hiện số đang chờ.
- Các tab Phê duyệt, Kết nối, Role & quyền, Yêu cầu sửa Template, Audit chưa đổi bố cục theo mock.

## Tab Trace (kiểu Langfuse)

- Tab mới **Trace** trong Quản trị, sau tab Lượt chạy & hàng đợi.
- **Tổng quan trace** (mặc định khi mở tab) theo trang Monitoring của LangSmith: chọn khoảng thời gian (24 giờ / 7 ngày / 14 ngày), các nhóm biểu đồ **Trace | Lời gọi LLM | Chi phí & Token | Công cụ | Agent | Điểm phản hồi**, và "Nhóm theo" (không nhóm / agent). Nhóm Trace có Trace Count (thành công, lỗi), Trace Latency (P50, P99) và Trace Error Rate; nhóm Công cụ có số lời gọi và tỷ lệ lỗi (từ audit `tool_call`); nhóm Agent vẽ theo từng agent. Lời gọi LLM, Chi phí & Token và Điểm phản hồi **đọc từ LangSmith qua backend** (`GET /admin/llm-metrics?range=&group_by=none|model`, `GET /admin/feedback-metrics?range=`, cùng gate `admin.view`): dùng `list_runs` với `run_type=llm` (token, chi phí do LangSmith tính theo bảng giá model, thời lượng; `extra` chỉ để lấy tên model rồi bỏ) và `feedback_stats` của trace gốc; đọc song song 8 đoạn thời gian như danh sách trace (mỗi đoạn tối đa 700 run, tổng tối đa 5.600), cache trong bộ nhớ (tươi 120 giây; bản cũ tới 30 phút vẫn trả ngay và làm mới ở nền; mở tab Trace làm nóng sẵn bản mặc định 7 ngày), không lưu ra đĩa hay DB. Tracing tắt hoặc LangSmith lỗi thì `state` = `tracing_off` / `unavailable` kèm tên loại lỗi (không có nội dung). Hệ thống cAI **chưa tự tạo điểm phản hồi**: tab này chỉ hiện điểm đã có trên LangSmith (ví dụ thêm tay) và nói rõ khi chưa có. Chưa chạy với LangSmith thật; test dùng dữ liệu giả. Số liệu từ `GET /admin/run-metrics?range=&group_by=` (cùng gate `admin.view`, chỉ run gốc và audit, tối đa 8 chuỗi, đọc tối đa 20.000 dòng). Độ trễ tính từ lúc tạo tới lần cập nhật cuối nên gồm cả lúc chờ người duyệt. Có chuyển "Tổng quan / Danh sách trace". **Chi phí & Token (không nhóm theo model)** đọc từ trace gốc, nơi LangSmith đã cộng dồn token và chi phí (`GET /admin/cost-metrics?range=`, cùng gate, cache và cách đọc song song), nên nhanh hơn nhiều so với quét từng lời gọi model; nhóm theo model vẫn dùng `/admin/llm-metrics`. `calls` của route này là số trace, không phải số lời gọi; chưa kiểm chứng tên trường `prompt_tokens`/`completion_tokens` của trace gốc với LangSmith thật (trace chỉ có `total_tokens` thì phần chưa tách tính vào token đầu vào). Người có quyền `admin.view` có thanh bên gọn: Tickets, Quản trị, Cài đặt (Model và Kết nối) và khối hội thoại chỉ gồm agent họ chạy được (trợ lý quản trị, Spec 065); không có Trang chính, Công việc, Agent, Thành viên, Telegram, phòng chat. Các trang đó chuyển về `/admin`; chuông thông báo giữ nguyên (thông báo ticket và duyệt).

**Danh sách trace đọc từ LangSmith** (`GET /admin/traces?range=24h|7d|14d`, cùng gate `admin.view` và cùng cache với các tab trên): backend đọc **mọi trace gốc của project** trong khoảng thời gian (`list_runs(is_root=True)`), chia khoảng thành 8 đoạn đọc song song (mỗi đoạn tối đa 700 trace, chạm trần thì `truncated`; nếu LangSmith không nhận lọc `end_time` thì quay lại quét tuần tự) và lấy tên, trạng thái, thời lượng, token, chi phí. Trace khớp một run cAI của org (id trace = UUID của `run_<hex>`) được gắn agent và người yêu cầu từ DB và mở được chi tiết; trace không khớp vẫn hiện, chỉ có số đo và link mở trên LangSmith (chưa mở chi tiết trong cAI vì cần kiểm quyền theo org). Project LangSmith dùng chung cho mọi org của môi trường local/test/demo, nên admin thấy số đo của cả project. Frontend lọc trạng thái/agent và hiện 100 dòng mỗi lần. Không có inputs/outputs. Tracing tắt hoặc LangSmith lỗi thì danh sách báo `tracing_off` / `unavailable` thay vì rơi về DB.
- **Danh sách:** mỗi dòng là một yêu cầu (run gốc, dùng `GET /admin/runs?root_only=true`): thời điểm, agent, người khởi tạo, trạng thái, độ trễ (từ `created_at` đến `updated_at` của run đã kết thúc), mã run; có bộ lọc trạng thái, agent, khoảng thời gian.
- **Chi tiết một trace** (thay danh sách khi bấm, có nút quay lại): hàng tóm tắt (trạng thái, độ trễ, token, số bước, bước lỗi); bên trái là thẻ "Các bước" với chuyển **Cây / Dòng thời gian**, bộ lọc loại bước, thu/mở nhánh; bên phải là thẻ "Chi tiết" của bước đang chọn. Dùng chung phần dựng cây với ngăn trace ở tab Lượt chạy (`traceParts.tsx`).
- Vẫn **chỉ cấu trúc**: không có đầu vào, đầu ra hay siêu dữ liệu của bước; thẻ chi tiết ghi rõ và chỉ tới LangSmith.
- Route mới: tham số `root_only` của `GET /admin/runs` (cùng gate `admin.view`).

## Phạm vi file/module

- Backend: route trong `backend/api/admin.py`, `AdminServices.run_trace` và `AdminServices.agent_stats`, bộ đọc `backend/observability/trace_reader.py`, schema, test (`test_trace_reader.py`, `test_admin_dashboard.py`, `route_authorization.py`, `test_api_v1_routes.py`).
- Frontend: `AdminView.tsx`, `AdminTraceDialog.tsx`, `agentStats.tsx`, `roleActions.ts` (mới), `templateEditor/TemplateStats.tsx` + `stats.css` (mới) và vài dòng nối trong `TemplateEditorView.tsx`, `App.tsx` (`/template` chuyển sang tab Template của Quản trị), `Sidebar.tsx`, i18n vi/en; `contracts/openapi.json`, `apps/web/src/api/schema.d.ts`.
- Không đổi gì ở `harness/` hay cách phát trace của Spec 038.

## Acceptance criteria

1. Tracing tắt: route trả trạng thái "không có trace", giao diện không lỗi, không gọi mạng ra ngoài.
2. Tracing bật, run có trace: trả cây span đúng cha-con, đúng số span, không có trường input/output.
3. Caller khác org hoặc không có `admin.view`: 403/404, và có dòng audit.
4. LangSmith lỗi hoặc timeout: trả lỗi có mã rõ ràng, không làm hỏng route khác, key không xuất hiện trong response hay log.
5. `production`: route từ chối.
6. Run con hiển thị đúng vị trí trong trace của run gốc.

## Verification

Đã chạy trên nhánh (07/10/2026):
- `pytest tests/unit/test_trace_reader.py`: 4 test chuẩn hóa cây span (thứ tự, độ sâu, loại, offset, nhánh của run con, trạng thái, mã lỗi chỉ phần đầu, cắt khi vượt 500).
- `pytest tests/integration/test_admin_dashboard.py`: 57 test, gồm 4 test mới cho route trace (tracing tắt không gọi LangSmith; chỉ cấu trúc, không lộ input/output; `not_found` và `unavailable` không lộ key hay URL; 403 thiếu quyền, 404 run org khác hoặc không tồn tại). LangSmith được giả bằng hàm đọc span.
- `pytest tests/integration/test_route_authorization_coverage.py` và `tests/unit/test_api_v1_routes.py` sau khi thêm route.
- 2 test mới cho `agent-stats` (số đếm của org mình, không lộ nội dung, org khác không thấy; 403 thiếu quyền); 294 test integration của dashboard admin và phủ quyền route pass.
- Frontend: `AdminView.test.tsx` (Tổng quan 3 cột, ngăn trace 4 trạng thái), `TemplateEditorView.test.tsx` (dải số liệu, số liệu agent, 403 thì ẩn), `App.test.tsx` (mục Phòng ẩn với admin), toàn bộ `vitest`, `tsc` và `vite build` (số liệu chạy cuối ghi trong báo cáo).
- Kiểm tay bằng trình duyệt (Playwright, chụp màn hình) trên dữ liệu Green SM: tab Tổng quan, tab Template của A01 hiện đúng số liệu thật từ `agent-stats`.

**Chưa chạy:** đọc trace với LangSmith thật (chưa có kiểm tay với key và trace thật); toàn bộ `npm run test:api` và `test:e2e`.

## Kết quả review

Chưa có. Cần duyệt của Project Lead cho 3 điểm đầu spec và việc ẩn mục Phòng với admin trước khi merge.

