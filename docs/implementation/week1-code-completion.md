# Hoàn thiện code hero flow — 21/09/2026

> **Legacy / tham khảo GSM v0.** Tài liệu này mô tả flow giai đoạn GSM v0 (trước Spec 009). Nội dung GSM (agent, policy, fixture trong `configs/`, headline, handoff HR, luật T10, đường cấu hình file-based) đã bị gỡ khỏi `main` ở Spec 009 Phase F và còn ở nhánh `legacy/full-scope`. Tên file, lệnh và ID nêu dưới đây có thể không còn tồn tại. Cơ chế hiện hành: [platform-core.md](platform-core.md).

**Cập nhật tiếp theo:** config agent FE đã có implementation lưu/apply trực tiếp; xem [agent-config-editor.md](agent-config-editor.md). Các ghi chú config chưa xong bên dưới mô tả baseline trước task editor, không còn là blocker approver hoặc route 501.

Dataset chưa được Project Lead cung cấp/chốt. Thay đổi này giữ nguyên fixture business; không xác nhận metric, ngưỡng, khoảng ngày hay giả thuyết mưa lụt.

## Phần đã nối

- **HR task và citation:** đọc canonical payload đã duyệt, bind proposal/effect/receipt; xem bảng số liệu và passage KB fixture đúng hash. Quyền nguồn kiểm lại ở mỗi lần đọc. Xem `hr-evidence-and-workspace-stream.md`.
- **Access wait:** tool bị deny thì giữ checkpoint, hỏi human bằng thông báo chung và notify người giao việc. Reply thử lại đúng run/wait/revision, kiểm lại quyền; không tự cấp grant, không mở rộng execution scope, không đưa denied data vào model. Tool lỗi khi resume phải kết thúc rõ ràng và trả kết quả lỗi về parent.
- **Audit DB:** migration `0006` ghi metadata authorization, human decision và handoff intent; không ghi prompt, payload, raw source hay credential. Approval decision và handoff intent ghi cùng transaction với mutation tương ứng; sink lỗi thì rollback. Bảng audit cấm UPDATE/DELETE. Chưa có màn audit hoặc archive/retention production.
- **Config pinning:** migration `0007` ghi snapshot atomically với run, children kế thừa; restart dùng instructions/model/topology/budget đã pin. Quyền vẫn dùng policy hiện hành. Xem `run-config-pinning.md`.
- **SSE:** FE dùng stream để invalidation rồi đọc lại GET có authorization; reconnect/cursor/reset, polling fallback có thông báo. Bounded polling sau approval vẫn giữ.
- **Context sau resume:** mỗi model call kiểm lại quyền requester với mọi nguồn trong context, quyền agent/scope với kết quả tool và history. Deny trở thành access wait, giữ đúng phase synthesize/revise/repair; dữ liệu bị revoke không được gửi tới model.
- **Policy file reload:** thay file policy hợp lệ có hiệu lực ở check tiếp theo; file lỗi/khác org không fallback sang bản allow cũ. Admin nên thay file atomically, không sửa dở file đang phục vụ.

## Giới hạn cần phân biệt

- Approval không cấp quyền. Reply access chỉ chạy lại trong scope gốc; nếu quyền mới nằm ngoài scope đó, cần request mới sau khi human có thẩm quyền cập nhật policy. Chưa làm UI quản trị grant.
- Lỗi ghi audit hiện dừng request thay vì trả dữ liệu thiếu audit. Đây là hành vi fail-closed của code; retention, vận hành khi outage và policy audit rộng hơn còn cần review.
- Config UI **chưa hoàn tất**. Quyết định 21/09 thay flow draft/approval bằng tester lưu/apply trực tiếp trên agent có sẵn; không còn blocker approver config. Project Lead quản lý cấu hình riêng trên Google Sheet, không yêu cầu đồng bộ. Cần nối API/persistence/runtime và catalog tool/skill thực tế, giữ validation/version/audit và quyền nguồn/tool. API config 501 không được quảng bá là đã xong.
- SharePoint thật, ingest/embed và semantic RAG thật vẫn chưa hoàn tất. Fixture adapters chỉ kiểm flow. T05/môi trường, embedding model và dữ liệu ingest còn cần quyết định; không coi dataset mock là miễn acceptance connector/RAG.
- Deployment/CD chờ dịch vụ triển khai; không thêm CI mới. SSO thật vẫn chờ T05.
- Browser demo kiểm trên desktop. Layout mobile chung hiện còn hạn chế; không chứng nhận mobile-ready.

## Kiểm chứng

Integration dùng PostgreSQL test riêng. Browser dùng API/worker/outbox thật, scripted model để tái hiện UI. Một lượt smoke riêng đã chạy **OpenAI thật** với prompt kỹ thuật chỉ rõ tham số fixture: headline → coordinator → hai specialist → report/approval → HR task có payload và nguồn. Đây không phải nghiệm thu dataset hoặc đánh giá chất lượng agent/template.

Suite cuối: **449 backend + 47 FE tests pass**, TypeScript/build và contract export check pass. Không chạy integration tests đồng thời vì fixture test dựng lại schema của database test.
