# SPEC 064 — Byte của file ra khỏi PostgreSQL: kho blob trên Docker named volume

- Trạng thái: **Draft — chờ Project Lead duyệt**. Hướng (byte lớn, bất biến ra volume; PostgreSQL giữ metadata) đã chốt
  với Project Lead; văn bản chờ review.
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: platform (BE + hạ tầng)
- Người/ngày phê duyệt: chưa có
- Liên quan: [Spec 024](024-agent-code-sandbox.md) (file của run), [Spec 026](026-file-upload.md) (file tải lên),
  [Spec 031](031-self-hosted-sandbox-and-browser.md) §1–§2 (sandbox docker, file của hội thoại), ADR 007 (cấu hình từ
  environment). Chuẩn bị chỗ lưu cho file `scripts/`/`assets/` của skill (làm ở việc khác).

## Bối cảnh

- DB local `cai` ~712 MB. Phần lớn là byte file trong hai cột `LargeBinary`: `run_files.content` (kết quả tool
  `result: file`, file code sinh ra, `.meta.json`, bản chép file đính kèm) và `conversation_files.content` (file tải lên,
  file agent lưu). Bản chép đính kèm nhân đôi byte của file hội thoại cho mỗi run được đưa file.
- Run files area của sandbox docker (`var/sandbox-workspace/<root_run_id>`) đã nằm trên đĩa, riêng một chỗ.
- `npm run dev:clear-chats` xóa dòng DB trước, để lại thư mục sandbox và container `cai-sbx-*` mồ côi (quan sát: ~10 thư
  mục + 1 container).

Thực hành tham khảo: PostgreSQL wiki — lưu file trong DB làm backup chậm hơn, tốn bộ nhớ server, `bytea` trần 1 GB; lưu
trên filesystem nhanh hơn nhưng phải giữ đồng bộ file với dòng DB
([BinaryFilesInDB](https://wiki.postgresql.org/wiki/BinaryFilesInDB)). Docker — named volume là cách được khuyến nghị để
giữ dữ liệu của container, backup/migrate dễ hơn bind mount
([Volumes](https://docs.docker.com/engine/storage/volumes/)). Lưu theo địa chỉ nội dung (khóa = hash, ghi một lần, dedup
tự nhiên) là cách Git lưu object ([Git Objects](https://git-scm.com/book/en/v2/Git-Internals-Git-Objects)).

## Quyết định

1. **Byte ra kho blob, metadata ở PostgreSQL.** Kho blob = thư mục `CAI_DATA_DIR`; ở compose là named volume `cai-data`
   mount `/data` cho api + worker. Chuyển: `run_files.content`, `conversation_files.content`; run files area của sandbox
   chuyển về cùng gốc (`<CAI_DATA_DIR>/sandbox`).
2. **Giữ trong PostgreSQL** (cần transaction, truy vấn, quyền hoặc nhỏ): Template, run, approval, tin nhắn,
   `memory_files`, `knowledge_chunks`/pgvector, checkpoint LangGraph, audit, outbox, mọi metadata file (tên, mime, kích
   thước, digest, nguồn, quyền). Retention audit/checkpoint: ngoài phạm vi.
3. **Interface `BlobStore`** (`backend/persistence/blobs.py`): `put(org_id, bytes) → sha256`, `get`/`open`, `exists`,
   `touch`, `delete`, `iter_digests`/`iter_blobs`, `orgs`, `sweep_temp`. Có `LocalBlobStore` (đĩa/volume). S3/MinIO là
   một lớp khác cùng interface — chưa làm.

## Bố cục

```
<CAI_DATA_DIR>/
  blobs/<org_id>/<sha256[:2]>/<sha256>   nội dung file, khóa (org, digest)
  sandbox/<root_run_id>/                 run files area (/work) của cây run, sandbox docker
```

- Dedup chỉ trong một org (cùng nội dung → một blob); không dedup khác org để xóa/xuất dữ liệu theo org không đụng org
  khác. Khóa blob là cột digest sẵn có: `run_files.digest`, `conversation_files.sha256` (sha256 hex). Dòng `reused`
  (Spec 052) và dòng `attachment` trỏ cùng digest với file gốc — không chép byte.
- Ghi: file tạm `.tmp-<uuid>` cùng thư mục → `fsync` → rename nguyên tử. Blob đã có thì chỉ làm mới mtime.
- `CAI_DATA_DIR`: mặc định `var/data` dưới thư mục làm việc của API/worker (`backend/var/data`, gitignore). Validate lúc
  API khởi động (ADR 007). `CAI_SANDBOX_WORKSPACE_DIR` vẫn ghi đè gốc run files area như cũ.

## Thứ tự ghi và dọn

- **Blob trước, dòng sau**: ghi blob rồi mới chèn dòng trong transaction. Transaction rollback → blob mồ côi, không bao
  giờ có dòng trỏ tới blob chưa ghi.
- **GC blob** (`BlobGarbageCollector`, leader của worker, cùng nhịp 60 s với job dọn sandbox): blob của org không còn
  dòng nào (`run_files`, `conversation_files`) trỏ tới **và** cũ hơn 1 giờ thì xóa; kiểm lại mtime ngay trước khi xóa.
  `put` trùng nội dung làm mới mtime nên ghi đang dở không bị xóa. Bảng mới dùng kho (vd file skill) thêm một dòng vào
  `blob_references()`.
- File hội thoại xóa mềm vẫn giữ blob (dòng còn). `CAI_SANDBOX_FILE_RETENTION_HOURS` không đổi nghĩa.
- **Sandbox mồ côi**: `SandboxCleaner.run_once` (backend docker) còn xóa thư mục run files area và container `cai-sbx-*`
  (label `cai.sandbox=1`) của cây run không còn dòng trong `runs`. Chỉ container mount thư mục ngay dưới gốc run files
  area của chính deployment (label `cai.workspace`), để không đụng container của deployment/phiên test khác dùng chung
  daemon Docker.
- **`npm run dev:clear-chats`**: sau khi xóa dòng, xóa ngay (không chờ) blob của các dòng file đã xóa nếu không còn dòng
  nào khác của org trỏ tới, rồi dọn sandbox mồ côi như trên. Chỉ chạy ở local/test, nên rủi ro xóa trúng blob của một
  ghi đang dở cùng nội dung được chấp nhận.

## Đọc

Mọi đường đọc/ghi byte đi qua kho: tải lên, tải về `GET /files/{id}/content`, file đưa cho run (đính kèm, `pull`),
`files_read`, `files_save` (ghi nội dung / giữ file `rf_…`; tên theo Spec 063), kết quả tool `result: file` + `.meta.json`, file code sinh ra,
materialize vào `/work` (docker) và upload lên provider (OpenAI hosted). Quyền và trần kích thước không đổi.

Dòng còn byte trong `content` (ghi trước migration 0059) đọc từ PostgreSQL; còn lại đọc blob. Blob mất (volume bị xóa)
→ tải về trả 410 `file_content_missing`.

## Migration và chuyển dữ liệu

- Migration `0059`: bỏ `ck_run_files_content_or_reused` (dòng mới không có `content` và không phải `reused`); thêm index
  `(org_id, digest)` trên `run_files` và `(org_id, sha256)` trên `conversation_files` cho GC và script. Hai cột `content`
  đã nullable. Upgrade không chuyển dữ liệu. Downgrade chép byte từ kho trở lại `content` (code trước Spec 064 chỉ đọc
  cột này) rồi dựng lại check constraint; thiếu blob của một dòng thì dừng với lỗi.
- `npm run storage:migrate-blobs` (`backend/scripts/migrate_blobs.py`): mỗi dòng còn `content` → ghi blob, kiểm digest
  khớp, đặt `content = NULL` (mỗi dòng một transaction). Idempotent; digest lệch thì giữ nguyên dòng và báo.
  `--dry-run` chỉ đếm; `--vacuum` chạy `VACUUM (FULL, ANALYZE)` hai bảng để trả dung lượng (khóa bảng — dừng API/worker).

## Vận hành

- **Backup** = dump PostgreSQL **và** thư mục `CAI_DATA_DIR` (volume `cai-data`). Hai phần phải đi cùng nhau: thiếu
  volume thì file tải về 410; thiếu dump thì blob thành mồ côi và bị GC xóa. Khôi phục: DB trước, volume sau, rồi mới
  bật worker.
- Dockerfile API tạo sẵn `/data` thuộc user `cai` để volume mới ghi được.
- Compose `container-local`: worker trong container chưa có Docker CLI/socket nên sandbox docker không chạy ở đó (như
  trước). Nếu bật sau này, đường dẫn mount của container sandbox phải là đường dẫn **trên host**: dùng
  `--mount type=volume,src=cai-data,dst=/work,volume-subpath=sandbox/<root_run_id>` thay cho bind mount — chưa làm.

## Khoảng trống production (ghi nhận, không làm)

- Nhiều host (API và worker ở máy khác nhau, nhiều worker host) cần kho dùng chung: S3/MinIO implementation của
  `BlobStore` (put/get theo key `<org>/<sha[:2]>/<sha>`, GC liệt kê theo prefix).
- Không mã hóa at-rest ở mức ứng dụng; dựa vào đĩa/volume của host.
- Tải về đọc cả file vào bộ nhớ (như trước); streaming từ kho để sau.
- Không kiểm hash khi đọc (phát hiện hỏng file chỉ khi chạy `storage:migrate-blobs`/thủ công).

## Acceptance

1. File mới (tải lên, export của tool, file code sinh ra, file agent lưu) có `content` NULL, byte nằm ở
   `<CAI_DATA_DIR>/blobs/<org>/…`; tải về, đọc trong run, materialize vào sandbox đều đúng byte.
2. Dòng cũ còn `content` vẫn đọc/tải về được; `storage:migrate-blobs` chuyển hết, chạy lại không đổi gì.
3. Blob mồ côi mới hơn 1 giờ không bị xóa; cũ hơn thì bị xóa; blob còn dòng trỏ tới không bao giờ bị xóa.
4. `dev:clear-chats --yes` xóa blob chỉ thuộc hội thoại đã xóa, thư mục sandbox và container `cai-sbx-*` của cây run đã
   xóa; blob dùng chung với hội thoại khác được giữ.
5. Job dọn của worker xóa thư mục/container sandbox mồ côi, không đụng container ngoài gốc run files area của nó.
6. Compose có volume `cai-data` mount `/data` cho api + worker, `CAI_DATA_DIR=/data`.

## Kiểm chứng

- Unit: `tests/unit/test_blob_store.py` (put/get/dedup theo org, ghi nguyên tử, file tạm, xóa có mốc thời gian, liệt kê,
  validate org/digest, cấu hình, liệt kê/xóa mồ côi phía backend docker với runner giả).
- Integration: `tests/integration/test_blob_storage_flow.py` (luồng tải lên → run → sandbox → keep → tải về, dòng cũ +
  script, GC, dọn mồ côi, clear-chats), `test_migrations.py::test_0059_*`.
