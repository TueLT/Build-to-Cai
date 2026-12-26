# SPEC 180 — Bật lại kho tri thức legacy có giới hạn cho demo

- Trạng thái: triển khai theo yêu cầu owner trong thread phục dựng GSM showcase.
- Phạm vi: F19/F20, chỉ `local`/`test`/`demo`; production tiếp tục theo Spec 176.
- Dependency: ADR 010, Spec 053, Spec 176, Spec 179; schema và code `backend/knowledge/` hiện có.

## Mục tiêu

Cho phép một deployment demo chủ động bật lại runtime corpus cũ để trình diễn hybrid RAG trên tài liệu tổng hợp. Cờ mặc
định tắt và bị từ chối ở production. Template vẫn chỉ chứa cấu hình; chunk, embedding và snapshot nằm trong PostgreSQL.

GSM dùng lại các corpus tổng hợp trước Spec 176. Số liệu vận hành vẫn bắt buộc đi qua `fleet-db`, không đưa vào RAG.

## Phạm vi

- Cờ legacy `CAI_LEGACY_KNOWLEDGE_ENABLED=true`, chỉ nhận ở `local`/`test`/`demo`.
- Khi bật, giữ đường runtime có sẵn: pin snapshot, `full_context`/`outline`, `knowledge_search`/`knowledge_read`, hybrid
  vector + từ khóa và rerank.
- Khôi phục cấu hình corpus và binding của Template GSM; không thêm logic GSM vào core.
- Phục hồi dữ liệu tổng hợp local từ backup PostgreSQL; không commit vector, credential hay dữ liệu doanh nghiệp.

## Ngoài phạm vi

- Không bật ở production, không khôi phục màn quản lý corpus, route refresh hay autoload.
- Không coi RAG demo là đồng bộ ACL Google. Corpus demo là tài liệu tổng hợp, dùng chung cho các role được khai trong
  `readers`.
- Không thay Google Drive connector, knowledge map hoặc cơ chế production của Spec 176.

## Acceptance

1. Không đặt cờ: hành vi Spec 176 giữ nguyên. Đặt cờ ở production: process từ chối cấu hình.
2. Đặt cờ ở local/demo: Template GSM pin snapshot, model thấy đúng tool/corpus đã bind và retrieval chỉ đọc corpus được
   requester ∩ agent cho phép.
3. Hybrid retrieval trả passage từ generation hiện hành, có source/version; claim bắt buộc vẫn qua evidence rule hiện có.
4. Dữ liệu demo được đánh dấu tổng hợp; Fleet DB tiếp tục là nguồn duy nhất của số liệu.
5. Unit/DB test liên quan xanh; trước merge vẫn cần full suite theo `AGENTS.md`.
