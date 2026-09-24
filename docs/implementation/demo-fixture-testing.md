# Kiểm thử flow khi chưa chốt dữ liệu nghiệp vụ

> **Legacy / tham khảo GSM v0.** Tài liệu này mô tả flow giai đoạn GSM v0 (trước Spec 009). Nội dung GSM (agent, policy, fixture trong `configs/`, headline, handoff HR, luật T10, đường cấu hình file-based) đã bị gỡ khỏi `main` ở Spec 009 Phase F và còn ở nhánh `legacy/full-scope`. Tên file, lệnh và ID nêu dưới đây có thể không còn tồn tại. Cơ chế hiện hành: [platform-core.md](platform-core.md).

## Phần chạy thật và phần mô phỏng

| Phần | Hiện trạng |
|---|---|
| Policy / governance | Evaluator, requester ∩ agent ∩ scope, kiểm quyền API/worker/tool, human approval và handoff chạy thật. Grants demo nằm trong config; chưa phải bộ policy doanh nghiệp hoàn chỉnh. |
| Identity | Persona/header local để test; chưa phải Microsoft SSO. Chỉ bật dev identity trong môi trường local/test. |
| Harness | LangGraph, checkpoint PostgreSQL, delegation, wait/resume, queue và lưu message/notification thật. |
| Integration | Ports và fixture adapters có sẵn; chưa chứng minh SharePoint connector hoặc RAG semantic thật. |
| Dữ liệu | Fixture có source ID/version/hash và nhãn synthetic. Không coi số liệu mẫu là metric/kịch bản GSM đã được duyệt. |

## Đặt mock ở đâu

- `configs/demo-users.json`: tài khoản và tên hiển thị; chạy lại seed khi thêm principal.
- `configs/policies/org-cai-demo.json`: grants cụ thể cho tài khoản/agent. Không thêm wildcard hoặc bỏ qua kiểm quyền để chạy demo. Reload API/worker sau khi đổi file vì policy đang cache trong process.
- `configs/agents/*.json`: role, prompt, model, tuyến delegation. Headline chỉ gọi coordinator; coordinator gọi hai specialist. Quyền không được suy từ prompt.
- `configs/fixtures/headline.json`: tin mô phỏng trung tính, không citation giả tới báo thật. Routine đọc fixture này, chưa phải crawler/anomaly detector. Hash giữ khả năng nhận biết nguồn đã đổi.
- `configs/fixtures/metrics.json`: bảng số liệu tổng hợp hiện có cho tool đọc số liệu; chưa thay đổi/chốt thêm số liệu trong task này.
- `configs/fixtures/knowledge.json`: tài liệu hướng dẫn mô phỏng; adapter hiện khớp từ khóa, **không phải RAG semantic**.

Các adapter trả cùng contract để sau này thay bằng SharePoint/RAG thật. FE gọi API thật; không hardcode report, approval hoặc notification giả vào giao diện. LLM chat/delegation vẫn dùng provider cấu hình; model scripted chỉ dùng trong automated tests. Approval không tự cấp quyền truy cập dữ liệu.

## Chuẩn bị bản test

1. Dùng cùng branch/version cho API, worker, FE. Chạy migration tới `0005`, sau đó `npm run seed:demo`.
2. Khởi động API, worker và FE theo `docs/development.md`; chưa cần đổi môi trường deployment.
3. Đăng nhập persona vận hành. Tab Routine: tạo routine cho agent headline, lịch `09:00`, timezone `Asia/Ho_Chi_Minh`; dùng **Chạy thử** để khỏi chờ giờ lịch.
4. Nhận notification rồi mở đúng conversation; alert phải ghi mô phỏng. Gửi câu hỏi tiếp có yêu cầu kiểm tra nội bộ; không coi việc model chọn đúng tuyến mỗi lần là đã được eval đầy đủ.
5. Kiểm coordinator và hai specialist, report/approval cùng conversation. Approval thuộc coordinator con; root có thể chờ các agent con.
6. Duyệt rồi kiểm HR nhận đúng một task/notification; task vẫn open. Reject không chuyển HR. Revise yêu cầu một lần duyệt mới.

## Feedback cần ghi

Ghi tài khoản, thời điểm, thao tác, kỳ vọng/thực tế, conversation/run/proposal ID và screenshot. Kiểm refresh/history, request trùng, quyền bị thiếu và đúng người nhận. Bộ fixture hiện tại chỉ giúp nghiệm thu cơ chế; kết luận nghiệp vụ, dataset T01/T02 và môi trường SharePoint T05 vẫn cần chốt riêng.

## Giới hạn

FE đã dùng SSE với polling fallback; audit sink DB đã nối. Recovery tổng quát cho mọi crash vẫn chưa hoàn tất. Xem `week1-code-completion.md` cho phạm vi hiện hành. SSO thật, SharePoint connector thật và ingestion/embedding/retrieval thật vẫn là công việc riêng. Không dùng flow fixture để ký nghiệm thu các phần đó.

## Kết quả kiểm chứng ban đầu — 21/09/2026

- 398 backend tests pass (322 unit + 76 PostgreSQL integration); 36 FE tests pass; TypeScript và production build pass. Sau điều chỉnh routine hiển thị status từ run, 15 integration tests liên quan được chạy lại và pass.
- Browser smoke: tạo routine/chạy ngay → alert → mở notification đúng conversation → follow-up → nested delegation → report → human approve → HR nhận task. API/worker/policy/DB thật, model scripted và nguồn fixture.
- Nút citation headline đọc đúng source/hash; đổi hash bị 409, thiếu quyền bị 403 trong integration tests. Lưu message/notification rollback cùng transaction khi outbox lỗi; không tạo alert trùng khi replay.
- Đã sửa race polling khi snapshot cũ tới sau follow-up mới; có regression test. Desktop kiểm được; mobile layout hiện có vẫn chưa đạt, không đưa mobile vào acceptance của lần test này.
- Chưa chứng nhận chất lượng chọn agent/report của OpenAI cho toàn flow mới, hoặc SharePoint/RAG thật. Bộ dữ liệu mô phỏng không thay metric/dataset do Project Lead cần chốt.

## Kiểm chứng bổ sung — code trước dataset

- 449 backend tests và 47 FE tests pass; TypeScript/build và contract export check pass.
- Hai lượt technical smoke với OpenAI thật: routine fixture → headline → coordinator → hai specialist → approval → HR payload/citation. Prompt chỉ rõ tham số fixture; chưa nghiệm thu chất lượng report/dataset.
- Browser smoke desktop kiểm HR canonical payload, bảng nguồn và SSE; mobile layout chung vẫn còn hạn chế.
- Bổ sung access wait/retry, phase preservation, current-source checks cho history/approval/handoff/context cache, audit transaction và config snapshot sau restart. Migration bắt buộc: 0006/0007.
