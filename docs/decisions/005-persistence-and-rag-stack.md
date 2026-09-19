# ADR 005 — Persistence và RAG stack tuần 1

- Trạng thái: Accepted về lựa chọn công nghệ
- Ngày soạn: 19/09/2026
- Decision owner: Project Lead; BE (T07), AI (T06) cụ thể hóa
- Người/ngày phê duyệt: Project Lead, 19/09/2026, duyệt đề xuất T06/T07 trong hội thoại. Không ghi nhận thay approval của team lead.
- Spec liên quan: [003](../specs/003-execution-state.md), [006](../specs/006-demo-data.md), [todo T06/T07](../../todo.md)

## Bối cảnh

P03 đã chọn LangGraph checkpoint trên PostgreSQL (`thread_id = run_id`), queue FIFO bền, transactional outbox và CreateHRHandoff trong một transaction. P06 yêu cầu RAG ingest/embed/retrieve thật với mapping source/version/quyền tới từng chunk. ADR 001 đã chốt PostgreSQL và OpenAI; driver, migration, worker claim và vector backend còn mở ở T06/T07.

## Phương án

Chưa benchmark. Lập luận dưới đây là phân tích của người soạn để review, không phải kết quả đo.

## Quyết định

| Mảng | Lựa chọn |
| --- | --- |
| SQL driver | psycopg 3 (`langgraph-checkpoint-postgres` 3.1.2 yêu cầu `psycopg>=3.2.0`, `psycopg-pool>=3.2.0`) |
| Query layer | SQLAlchemy 2.0 Core; không dùng ORM layer |
| Migration | Alembic |
| Worker claim | `SELECT … FOR UPDATE SKIP LOCKED` trên PostgreSQL; không broker |
| Worker deployment | Process Python riêng, dùng chung codebase `backend/`, tách khỏi process uvicorn |
| Artifact/raw trace tuần 1 | Bảng PostgreSQL; object storage để quyết định sau |
| Vector backend | pgvector trên cùng PostgreSQL |
| Chat model / embedding | OpenAI; pin snapshot ID (không alias) và embedding model/dimension trong config manifest. Tên cụ thể do AI team điền |

**Không quyết định ở đây:** tên model/embedding cụ thể; file format, parser và chunking (phụ thuộc T05/format demo); PostgreSQL setup, env/runbook; lease TTL, timeout, retention (T08); physical schema/constraints.

## Lý do và hệ quả

- Một PostgreSQL cho state, queue, outbox, checkpoint và vector giúp các transaction bắt buộc của Spec 003 nằm trong một DB, và kiểm quyền retrieval join được với chunk/access mapping. Đổi lại, toàn bộ tải dồn vào một instance; chấp nhận cho demo.
- SQLAlchemy Core giữ transaction/SQL tường minh cho outbox và handoff; không có unit-of-work ngầm của ORM.
- Driver thống nhất với checkpointer tránh hai connection stack cho cùng DB.
- `SKIP LOCKED` đủ cho claim FIFO theo conversation mà không thêm hạ tầng; BE vẫn phải chứng minh không claim hai top-level request cùng conversation.
- Cần thêm dependency (psycopg, psycopg-pool, SQLAlchemy, Alembic, `langgraph-checkpoint-postgres`, pgvector client) qua PR có lockfile; image PostgreSQL phải có extension pgvector.

## Quan hệ với quyết định khác

Bổ sung [ADR 001](001-core-stack.md) và [ADR 004](004-week1-contract-alignment.md); không thay thế ADR nào.
