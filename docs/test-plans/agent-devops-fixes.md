# Sửa lỗi Agent và DevOps theo Project Charter

Task do người dùng giao: triển khai từng vấn đề, mỗi vấn đề một commit. Đây là ghi nhận phạm vi và kiểm chứng, không thay approval của Project Lead/team lead cho PR.

Căn cứ nghiệp vụ: `cAI-Project-Charter.docx`, mục Rủi ro và cách kiểm soát (access trước context, evidence, approval, idempotency/audit), Demo vận hành và Gate 3. Căn cứ implementation: Spec 002/003/005/006, ADR 004/005 và T10 trong `todo.md`.

| Vấn đề | Feature / spec | Allowed paths | Dependency và acceptance |
| --- | --- | --- | --- |
| Corpus KB vượt quyền | F20/F25, Spec 005/006 | `backend/integrations/fixtures.py`, `backend/harness/runtime/types.py`, test tương ứng | Không cần nguồn thật để tái hiện; query rỗng bị chặn, corpus khác không trả tài liệu fixture, deny không trả evidence. Không thay acceptance RAG thật. |
| HR proposal thiếu metrics | F11/F26, Spec 002/006, T10 | `backend/harness/coordination/graphs.py`, tests harness | Không có metrics hợp lệ thì chỉ trả requester, không approval/effect HR; thiếu KB phải có limitations. Không thay định nghĩa metric/fixture. |
| Delegation nhiều vòng | F12, Spec 003 | `backend/harness/coordination/orchestrator.py`, `worker.py`, tests harness/worker | Các assignment mới tiếp tục được dispatch; không dispatch lại assignment đã hoàn thành. |
| Docker local toàn stack | F33/F34, ADR 005 | Dockerfiles, `.dockerignore`, `infra/`, tài liệu development | API/worker riêng, dùng locked dependencies, không đưa secret vào image; compose validate, build và smoke bằng project DB riêng nếu môi trường cho phép. |
| Shutdown/recovery | F13/F34, Spec 003, T07/T08 | `backend/harness/coordination/`, persistence nếu cần, `tools/local.ps1`, tests và runbook | Không claim thêm khi dừng; bảo toàn checkpoint; không tự chọn lease/retry chưa được duyệt. Recovery chỉ báo hoàn thành khi đã kiểm crash/restart và chống effect trùng. |
| Google Drive ghi báo cáo | F21/F27, mở rộng do người dùng yêu cầu | Task spec, sau khi chốt contract mới sửa integration/governance | Chờ folder, auth và create/update; phải bind nội dung/đích vào human approval, kiểm quyền, audit, dedupe; không thay SharePoint của hero flow. |

Các chỉnh sửa `package.json`, `docs/development.md`, `tools/local.ps1` đã có trước task phải được bảo toàn, không nhập chung vào commit sửa Agent.

## Kiểm chứng

- Corpus KB: regression tests cho query rỗng, corpus ngoài nguồn fixture và request trộn corpus bị deny; không gọi mạng hoặc thay dữ liệu dev.

## Review tích hợp 22/09

Giữ kiểm target/cycle và access wait của main khi merge. KB specialist có source.read tường minh cho đúng ba tài liệu demo bên cạnh quyền corpus; không thêm wildcard. SharePoint chỉ là scaffold ngoài đường chạy demo Google theo ADR 008: chưa có token exchange, fail closed ngay cả khi có secret; SourceRef dùng contract hiện hành. Compose dev dùng PostgreSQL 17 theo ADR 005.
