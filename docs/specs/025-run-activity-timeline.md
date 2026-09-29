# SPEC 025 — Dòng hoạt động của run (agent đang làm gì) và phần "Đang suy nghĩ…"

- Trạng thái: **Approved (thiết kế)** — 29/09/2026. Project Lead yêu cầu (29/09/2026): thấy agent đang ở bước nào khi chạy; giữ chữ "Đang suy nghĩ…", bấm vào để mở phần suy nghĩ chi tiết (tóm tắt reasoning).
- Nhánh: chưa tạo. Làm **sau khi Spec 024 merge** (cùng đụng `openai_model.py`, audit, trace trên web).
- Quyết định nền: [Spec 015](015-unified-agent-graph.md) (graph agent, cây run, budget), [Spec 021](021-real-answer-streaming.md) (stream câu trả lời), [Spec 024](024-agent-code-sandbox.md) (sandbox), ADR 007 (config), chính sách SSE (`Last-Event-ID`, fallback polling).

## Vấn đề

Trong lúc run chạy (K1 khoảng 60 giây, K2 vài phút), màn hình không đổi: stream chỉ phát mốc lớn (`run.status_changed`, `assignment.completed`, `approval.requested`, `message.created`, `message.delta`), web hầu như không dùng. Bước model, lời gọi tool, giao việc đã có trong audit nhưng không phát lúc xảy ra.

## Mục tiêu

1. Người xem run thấy **dòng hoạt động** trực tiếp: bước model, giao việc (cây con), lời gọi tool, chạy sandbox, chờ người, kèm thời lượng và budget đã dùng.
2. Mỗi bước model hiện **"Đang suy nghĩ…"**; bấm vào mở **tóm tắt suy nghĩ** của model (reasoning summary của OpenAI).
3. Tải lại trang hay mất kết nối vẫn dựng lại đủ dòng hoạt động (event bền, replay theo `Last-Event-ID`).

## Ngoài phạm vi

- Reasoning đầy đủ (raw chain of thought): OpenAI không trả, chỉ có tóm tắt.
- Hiển thị nội dung kết quả tool đầy đủ trong dòng hoạt động (đã có ở trace/nguồn).
- Điều khiển run từ dòng hoạt động (dừng, chạy lại bước).

## 1. Event mới (outbox, bền)

| Event | Khi | Payload (gọn) |
| --- | --- | --- |
| `run.step_started` | Bắt đầu một lượt model | `run_id`, `agent_id`, `step_no`, `tree_steps_used`/`tree_budget` |
| `run.step_finished` | Lượt model xong | `outcome_kind` (tool_call, delegate, ask, effect, final, failed), `duration_ms`, `reasoning_summary_ref` nếu có |
| `run.reasoning_delta` | Tóm tắt suy nghĩ đang stream | `run_id`, `step_no`, chữ (không lưu từng delta; bản đủ lưu ở cuối bước) |
| `assignment.dispatched` | Giao việc cho agent con | `parent_run_id`, `child_run_id`, `target_agent_id`, objective rút gọn |
| `tool.call_started` / `tool.call_finished` | Gọi tool (built-in, MCP) | `tool_id`, args rút gọn (tối đa ~200 ký tự), `status`, `quality_flag`/`status` nghiệp vụ nếu payload có, số ký tự kết quả, `duration_ms` |
| `sandbox.exec` | Mỗi lần chạy code (Spec 024) | `call_id`, dòng đầu của code, trạng thái, `duration_ms` |

- Event gắn cây run gốc để client theo dõi một hội thoại nhận cả event của run con.
- `run.reasoning_delta` giống `message.delta` (Spec 021): không id, không replay; **tóm tắt đầy đủ** lưu cùng bước (`run_steps.reasoning_summary`) và có trong `run.step_finished` để replay/tải lại vẫn xem được.

## 2. Tóm tắt suy nghĩ (reasoning summary)

- Request Responses API thêm `reasoning: {summary: <mode>}` khi bật; đọc từ output item `reasoning` (và event stream `response.reasoning_summary_text.delta`).
- Cấu hình: `CAI_REASONING_SUMMARY=off|auto|detailed` (validate theo ADR 007); mặc định `auto` ở `local`/`demo`, `off` ở `production`. Model không hỗ trợ → bỏ qua, không lỗi.
- Lưu tóm tắt theo bước (bảng/ cột mới, giới hạn độ dài `CAI_REASONING_SUMMARY_MAX_CHARS`), không đưa vào context của lượt sau, không coi là nguồn/evidence.
- Quyền xem: như đọc run (`task.read`/người khởi tạo); API trace trả tóm tắt theo quyền đó.

## 3. Web

- Dưới tin nhắn đang chờ của agent: dòng hoạt động thu gọn một dòng ("A01 · đang giao việc cho A02, A03 · 00:23 · 6/48 bước"), bấm để mở cây đầy đủ.
- Mỗi bước model hiện **"Đang suy nghĩ…"** (chữ mờ, có hiệu ứng khi đang chạy; khi xong: "Đã suy nghĩ 4,1 giây"). **Bấm vào** mở tóm tắt suy nghĩ của bước đó (stream khi đang chạy; bản lưu khi đã xong). Ghi rõ "tóm tắt suy nghĩ của agent, có thể không khớp hoàn toàn hành động".
- Giao việc hiện nhánh con theo agent; tool hiện tên + args rút gọn + trạng thái (✓ / ⚠ quality_flag xấu / ✗ lỗi) + thời lượng; sandbox hiện dòng code đầu, bấm mở code + output (Spec 024).
- Run xong: dòng hoạt động thu lại dưới câu trả lời ("Xem các bước"); tải lại trang dựng lại từ event đã lưu.
- i18n vi/en; không thêm thư viện UI mới.

## 4. Chi phí và hiệu năng

- Tóm tắt suy nghĩ tốn thêm ít token output mỗi bước; theo dõi qua usage hiện có.
- Số event mỗi run tăng (K2 ước vài chục đến vài trăm); outbox/SSE hiện có xử lý theo batch (`CAI_STREAM_BATCH_LIMIT`), retention theo `CAI_STREAM_RETENTION_SECONDS`.

## Phạm vi file/module (dự kiến)

`backend/harness/coordination/graphs.py`, `runner.py` (phát event bước/giao việc), `backend/harness/runtime/openai_model.py` (reasoning summary, stream delta), `backend/integrations/mcp_gateway.py` + tool built-in (event tool), `backend/persistence/` + migration (tóm tắt theo bước), `backend/api/` (schema event, trace), `contracts/openapi.json`, `apps/web/src/api/useWorkspaceStream.ts`, `apps/web/src/components/workspace/` (dòng hoạt động), i18n, `.env.example`, `docs/implementation/platform-core.md`.

## Acceptance criteria

1. Run K1 thật: dòng hoạt động hiện lần lượt bước A01 → giao A02/A03 → tool của từng agent → tổng hợp → câu trả lời, có thời lượng và budget, không phải đợi run xong.
2. "Đang suy nghĩ…" bấm mở được tóm tắt (đang stream và sau khi xong); `CAI_REASONING_SUMMARY=off` thì chỉ còn chữ, không mở được.
3. Tải lại trang giữa chừng và sau khi xong: dòng hoạt động dựng lại đủ; mất SSE → polling vẫn cập nhật.
4. Người không có quyền đọc run không nhận event/tóm tắt.
5. Args tool rút gọn, không lộ kết quả tool đầy đủ; tóm tắt suy nghĩ không vào context lượt sau.
6. Unit, integration, web, E2E (script model có reasoning summary giả), route coverage xanh.

## Quyết định (Project Lead, 29/09/2026)

- Q1. Mọi người đọc được run đều thấy "Đang suy nghĩ…" và mở được tóm tắt suy nghĩ.
- Q2. Args tool (rút gọn) hiện cho mọi người đọc được run.

## Ghi chú triển khai

Chi tiết: [platform-core §25](../implementation/platform-core.md). Các điểm spec để mở, đã chọn khi làm:

- Bảng `run_steps` (migration 0025) giữ mọi dòng hoạt động (bước model, tool, sandbox, giao việc), không chỉ bước model; `reasoning_summary` là một cột của bảng này. Web dựng dòng hoạt động từ `GET /runs/{run_id}/activity` (quyền đọc như `GET /runs/{id}`); event SSE chỉ báo có thay đổi (theo nguyên tắc "event chỉ invalidate GET").
- `run.step_finished` mang `reasoning_summary_ref` (= `step_id`), không mang chữ tóm tắt; chữ đọc qua GET activity.
- Event dòng hoạt động dùng audience conversation của run gốc (luật quyền như `run.status_changed`: member của conversation = đọc được run). Run không thuộc conversation chỉ lưu dòng, không phát event.
- Worker phát outbox ngay sau mỗi lần ghi dòng hoạt động (`dispatch_once`), vì vòng worker chỉ phát giữa các lượt xử lý; worker cũng gắn run vào request ngay khi tạo run gốc để web thấy từ bước đầu.
- Event dòng hoạt động không tăng `revision` của workspace ở web (tránh đọc lại toàn bộ với hàng trăm event), trừ bước 1 của run gốc.
- `CAI_REASONING_SUMMARY` không đặt: `auto` ở mọi môi trường trừ `production` (`off`), gồm cả `test`. `CAI_REASONING_SUMMARY_MAX_CHARS` mặc định 8000, tối đa 50000 (đề xuất, chưa chốt). Model từ chối tham số `reasoning` → gọi lại không có tham số và nhớ theo model.
- `outcome_kind` gọn: thêm quy ước `step_approval` → `ask`, `open_debate` → `delegate`, `debate_assessment`/`debate_summary` → `final`. Tool có thêm trạng thái `denied` (thiếu quyền/corpus bị từ chối) và `waiting` (chờ duyệt truy xuất).
- Chưa làm: effect tool sau duyệt và nạp corpus full_context đầu run không thành dòng tool; "chờ người" lấy từ trạng thái run, không thành dòng riêng.

## Kiểm chứng (29/09/2026, worktree)

- `npm run test:api`: 1129 passed, 3 skipped. `npm run test:db` (DB riêng): 398 passed. `npm test`: 128 passed. `npm run build`: đạt. `npm run test:e2e` (cổng/DB riêng): 16 passed, gồm `run-activity.spec.ts` mới và `configuration-skill.spec.ts`, `connections.spec.ts` đã sửa theo UI dropdown/chip hiện hành của `AgentsView`. Contract (`export_contracts --check`) khớp.
- Smoke thật một lượt (dữ liệu tổng hợp, `gpt-5.6-luna`, `reasoning.summary=auto`): request được nhận (không bị từ chối tham số), outcome `final` hợp lệ trong ~11,5 giây, nhưng model **không trả tóm tắt suy nghĩ** cho câu hỏi ngắn này (0 delta, 0 ký tự). Chưa kiểm chứng tóm tắt thật hiện trên UI; acceptance 1 (run K1 thật) chưa chạy.
