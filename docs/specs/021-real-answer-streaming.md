# SPEC 021 — Stream câu trả lời thật của agent

- Trạng thái: **Approved (thiết kế)** — 28/09/2026. Project Lead yêu cầu bỏ hiệu ứng chạy chữ giả và stream thật câu trả lời cuối; văn bản chờ Project Lead review khi mở PR.
- Nhánh: chưa tạo (làm cùng đợt sửa lỗi giao diện trong worktree `bugfix-ui`)
- Thực hiện: đã code trong worktree `bugfix-ui` (chưa commit); chi tiết `docs/implementation/platform-core.md` §21
- Quyết định nền: [Spec 015](015-unified-agent-graph.md), `docs/implementation/basic-conversation-flows.md` (SSE, `Last-Event-ID`, polling fallback)

## Hiện trạng

- Model được gọi một lần (`openai_model.py`, `responses.parse`), trả nguyên `_Decision` sau khi xong; SSE chỉ đẩy event nguyên (message, run, approval…), không có delta.
- FE phát lại tin nhắn hoàn chỉnh từng từ bằng timer (`TypedText`): độ trễ là hiệu ứng giả.

## Mục tiêu

- Câu trả lời cuối (`final`) của **run mà người dùng đang chat** hiện dần theo token thật từ model.
- Bỏ hoàn toàn hiệu ứng chạy chữ giả.

## Ngoài phạm vi

- Stream bước tool, delegate, run con, effect, tổng hợp tranh luận (vẫn hiện như tiến độ/tin nhắn hoàn chỉnh).
- Đổi sang native function calling; giảm độ trễ tổng của run.

## Thiết kế

1. **Model port:** thêm đường gọi stream (OpenAI Responses streaming với cùng schema `_Decision`). Khi JSON đang sinh cho thấy `outcome_kind` là final, trích dần giá trị trường câu trả lời từ JSON dở dang và phát ra delta. Kết quả cuối vẫn parse + validate nguyên `_Decision` như hiện tại (kể cả lượt sửa lỗi một lần). Outcome khác không phát delta. Scripted model hỗ trợ phát delta cho test.
2. **Chỉ run gốc của conversation** phát delta; run con không phát.
3. **Worker → API:** delta là dữ liệu tạm, không ghi outbox/bảng. Gửi qua Postgres `LISTEN/NOTIFY` (kênh riêng), gom theo nhịp ~100 ms, payload nhỏ (conversation, run, message tạm, số thứ tự, đoạn chữ); đoạn quá giới hạn payload thì tách.
4. **SSE:** API nghe kênh và đẩy event `message.delta` chỉ cho stream đã được authorize trên conversation đó (cùng kiểm quyền như event hiện có). Delta không có trong replay `Last-Event-ID`; kết nối lại giữa chừng thì chỉ nhận tin nhắn hoàn chỉnh khi run xong.
5. **Nguồn sự thật:** tin nhắn hoàn chỉnh lưu DB (event hiện có) luôn thay thế phần đang stream. Phần stream là **tạm**: nếu output cuối không hợp lệ, bị evidence rule chặn/sửa, hoặc run lỗi, FE bỏ phần tạm và hiển thị kết quả thật.
6. **FE:** bỏ `TypedText`/timer; hiện chữ theo `message.delta` (có con trỏ đang viết), thay bằng tin nhắn thật khi tới. Khi SSE lỗi và FE chuyển sang polling: không có delta, hiện tin nhắn hoàn chỉnh như trước.
7. **Cấu hình:** bật/tắt bằng env (ví dụ `CAI_ANSWER_STREAMING`, mặc định bật ở local), validate theo ADR 007.

## Acceptance criteria

1. Scripted model phát nhiều delta cho câu trả lời final → SSE nhận `message.delta` theo thứ tự, rồi tin nhắn hoàn chỉnh; FE hiện dần rồi thay bằng bản thật.
2. Outcome không phải final (tool, delegate, hỏi requester, effect) không phát delta; run con không phát delta.
3. Người không có quyền đọc conversation không nhận delta.
4. Output cuối không hợp lệ / bị evidence rule chặn → phần tạm bị bỏ, hiển thị kết quả thật.
5. Tắt streaming bằng env → hành vi như trước (không delta), không còn hiệu ứng chạy chữ giả.
6. Polling fallback hiển thị đúng tin nhắn hoàn chỉnh.
7. Toàn bộ unit, integration, web, E2E xanh; `platform-core.md`, `.env.example` cập nhật.

## Verification

- Đã chạy (28/09/2026, worktree `bugfix-ui`): `npm run test:api` 892 passed, 3 skipped; `npm run test:db` 370 passed (DB test riêng); `npm test` 104 passed (21 file); `npm run build` xanh; `npm run test:e2e` 14 passed (có `answer-streaming.spec.ts`, cổng thay thế). Không gọi OpenAI thật: đường `responses.stream` chỉ được kiểm bằng client giả theo SDK openai 3.14.1 đã cài.

## Kết quả review

Chưa có.
