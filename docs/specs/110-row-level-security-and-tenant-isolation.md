# SPEC 110 — Row-level security theo tenant và bộ test cách ly giữa các tổ chức

- Trạng thái: **Approved** — quyết định theo phê duyệt thường trực của owner ngày 21/10/2026 (plan production, bước 3,
  check B1); đã viết code.
- Issue/PR: bổ sung khi mở PR
- Owner và nhóm phối hợp: BE (persistence, API, worker); vận hành (vai trò DB khi dựng AWS)
- Người/ngày phê duyệt: owner (Project Lead), phê duyệt thường trực 21/10/2026 ("Approve everything for me while executing
  the plan")
- Quyết định kiến trúc: [ADR 020](../decisions/020-postgres-row-level-security.md)
- Nền: [Spec 087](087-template-definitions-and-spaces.md) và [ADR 016](../decisions/016-template-definitions-and-child-orgs.md)
  (org gốc, space là org con), [Spec 098](098-self-serve-org-signup.md) (tự đăng ký tạo tenant mới)

## Bối cảnh

cAI là SaaS nhiều tenant trên một database dùng chung. Đến nay cách ly giữa các tổ chức chỉ dựa vào code: mỗi câu SQL tự
thêm `WHERE org_id = …` và `PlatformServices.authorize` kiểm quyền. Một câu truy vấn quên điều kiện org là đủ để tenant
này đọc hoặc ghi dữ liệu của tenant khác, và không lớp nào bên dưới chặn lại. Plan production yêu cầu check B1: cách ly
được database bảo đảm, có test chứng minh trên mọi route.

## Nghiên cứu

- AWS Database Blog, *Multi-tenant data isolation with PostgreSQL Row Level Security*: mô hình pool + RLS, ngữ cảnh tenant
  đặt bằng biến phiên/transaction, vai trò app không sở hữu bảng.
  <https://aws.amazon.com/blogs/database/multi-tenant-data-isolation-with-postgresql-row-level-security>
- AWS Prescriptive Guidance, *Row-level security recommendations*: RLS là lớp phòng thủ thứ hai, không thay kiểm quyền ở
  app; tránh vai trò BYPASSRLS cho app.
  <https://docs.aws.amazon.com/prescriptive-guidance/latest/saas-multitenant-managed-postgresql/rls.html>
- PostgreSQL 16, *Row Security Policies*: chủ bảng và superuser đi qua RLS trừ khi FORCE; không có policy nào khớp thì
  mặc định từ chối. <https://www.postgresql.org/docs/16/ddl-rowsecurity.html>
- Supabase, *Row Level Security — performance*: bọc hàm trong `(SELECT …)` để planner tính một lần mỗi câu (InitPlan),
  đánh index cột dùng trong policy. <https://supabase.com/docs/guides/database/postgres/row-level-security>
- OWASP *Multi-Tenant Security Cheat Sheet*: đặt ngữ cảnh tenant sớm, chỉ từ danh tính đã xác minh, không tin tenant id do
  client gửi; test cách ly tự động.
  <https://cheatsheetseries.owasp.org/cheatsheets/Multi_Tenant_Security_Cheat_Sheet.html>

## Mục tiêu

1. Mọi bảng có cột org được Postgres chặn theo tenant, kể cả khi code quên điều kiện org.
2. Không có ngữ cảnh tenant thì không đọc và không ghi được gì (fail closed).
3. Mọi chỗ code cố ý đi qua mọi tenant (worker quét hàng đợi, đăng nhập, tự đăng ký) nằm trong một danh sách đã review và
   có test giữ danh sách đó.
4. Bảng mới thêm sau này không thể quên policy: test đỏ khi có bảng có cột org mà thiếu policy.
5. Một bộ test gọi mọi route của API bằng admin của tenant khác với ID của tenant nạn nhân, và chứng minh không rò rỉ,
   không thay đổi dữ liệu.

## Ngoài phạm vi

- Tường cứng giữa các space trong cùng tenant ở tầng DB. Ranh giới RLS là tenant (org gốc và các space của nó); tường giữa
  space với admin vẫn do kiểm quyền ở app như Spec 087.
- Chống SQL injection. RLS theo biến transaction chặn lỗi quên điều kiện, không chặn kẻ chạy được SQL tùy ý (kẻ đó tự đặt
  được biến). Mọi SQL vẫn dùng tham số như hiện nay.
- Database hoặc schema riêng cho từng tenant (xem ADR 020).
- Mã hóa cột theo tenant.

## Quyết định

Tất cả quyết định dưới đây ghi theo phê duyệt thường trực của owner ngày 21/10/2026.

### §1 Ranh giới: tenant = org gốc + các space

`cai_rls_tenant()` trả org gốc của `cai.org` (chính nó, hoặc cha nếu là space); `cai_rls_tenant_orgs()` trả mảng org gốc
và mọi org con trực tiếp. Lý do: admin của org gốc làm việc xuyên các space (áp Template từ gốc xuống space, tổng quan
admin), đó là luồng hợp lệ trong cùng khách hàng. Hai tenant khác nhau không bao giờ thấy nhau.

### §2 Policy trên mọi bảng có cột org

```mermaid
flowchart LR
  subgraph App["API / worker (vai trò cai_app)"]
    Req["Request: phiên đã xác minh"] --> Scope["RequestScope / tenant_scope / system_scope"]
    Scope --> Begin["BEGIN: set_config cai.org, cai.scope (local)"]
  end
  Begin --> PG
  subgraph PG["PostgreSQL"]
    Pol["policy tenant_isolation: system OR org_id = ANY(tenant_orgs)"] --> Rows["66 bảng org_id + 2 bảng owner_org_id"]
    Fn["cai_rls_tenant_orgs() SECURITY DEFINER: gốc + space"] --> Pol
  end
  Admin["Migration / CLI (vai trò chủ bảng)"] -->|"đi qua RLS"| Rows
```

- Mỗi bảng có `org_id` (66 bảng) và hai bảng `template_defs`/`template_def_blobs` (cột `owner_org_id`) bật RLS với một
  policy `tenant_isolation` `FOR ALL`, `USING` và `WITH CHECK` cùng điều kiện:
  `((SELECT cai_rls_is_system()) OR org_id = ANY ((SELECT cai_rls_tenant_orgs())::text[]))`.
- `WITH CHECK` chặn cả ghi chéo tenant và chuyển dòng sang tenant khác bằng `UPDATE`.
- `orgs`: thấy org thuộc tenant; được tạo org con mới khi cha là org gốc của tenant (mở space).
- Helper cho migration sau: `persistence.rls.enable_org_rls(table, column="org_id")` sinh đúng câu lệnh.

### §3 Hai vai trò database

- `cai_app_rw`: vai trò nhóm NOLOGIN, chỉ DML (SELECT/INSERT/UPDATE/DELETE, sequence), không DDL, không TRUNCATE, chỉ đọc
  `alembic_version`. Migration 0079 tạo nhóm khi chưa có và đặt default privileges cho bảng mới.
- Vai trò đăng nhập của app (`CAI_DATABASE_URL`) là thành viên `cai_app_rw`, không superuser, không BYPASSRLS, không sở
  hữu bảng.
- Vai trò migration (chủ bảng, `CAI_ADMIN_DATABASE_URL`) chạy migration, tạo bảng checkpoint LangGraph
  (`npm run db:migrate` gồm `python -m persistence.checkpoint setup`) và lệnh vận hành. Thiếu biến thì dùng URL của app
  (máy dev một vai trò).
- `CAI_ENV=production`: API và worker từ chối khởi động nếu vai trò của app đi qua RLS (superuser, BYPASSRLS hoặc sở hữu
  một bảng). Môi trường khác chỉ cảnh báo.

### §4 Ngữ cảnh tenant: biến transaction, chỉ từ danh tính đã xác minh

- `persistence.tenancy.install(engine)` gắn listener `begin`: mỗi transaction chạy
  `set_config('cai.org', …, true), set_config('cai.scope', …, true)`. Biến là transaction-local nên không rò sang
  transaction sau trên cùng kết nối của pool.
- Phạm vi nằm trong một `ContextVar`:
  - **Request:** middleware mở `RequestScope` rỗng; tenant chỉ được gắn từ danh tính đã xác minh: org của phiên cookie,
    hoặc (dev/test/demo) org của người mẫu mà người đó thật sự là thành viên. Header `X-CAI-Org` chỉ chọn trong các org
    người dùng là thành viên. Người mẫu tra org lười ở transaction đầu, để request sai dạng vẫn không chạm database.
  - **Worker và scheduler:** bước quét hàng đợi của mọi org chạy trong `system_scope`; lượt của từng run, task, job tóm
    tắt, routine chạy trong `acting_in_org(org)`, tức `tenant_scope` của org đó.
  - **Thread nền:** `in_current_scope(fn)`/`start_thread` mang phạm vi theo (heartbeat lease, đánh thức guidance).
  - `tenant_scope` không bao giờ nới ra khỏi một tenant hoặc request đã gắn.
- Không có phạm vi: `cai.scope` rỗng, `cai.org` rỗng → policy không khớp → không đọc, không ghi.

### §5 Danh sách system scope đã review

- `system_scope("lý do")` và `@system_entry("lý do")` bắt buộc có lý do là chuỗi hằng.
- `backend/tests/rls_system_scopes.py` liệt kê từng file và lý do; `tests/unit/test_rls_system_scopes.py` quét AST toàn
  bộ backend và so hai chiều, nên thêm một chỗ đi qua mọi tenant mà không review là test đỏ.
- Chỉ dùng khi việc đó cần dữ liệu nhiều tenant hoặc chạy trước khi biết tenant: tra phiên/tài khoản Google, audit của
  danh tính không resolve được (org `_unknown`), đếm và tạo tenant khi tự đăng ký, quét hàng đợi của worker, dọn dẹp
  (blob, sandbox, memo, outbox), và lệnh vận hành chạy bằng shell trên máy chủ.

### §6 Bảng không bật RLS

| Bảng | Lý do |
| --- | --- |
| `alembic_version` | Không có dữ liệu tenant; app chỉ đọc |
| `google_signin_states` | State OAuth trước khi có danh tính, không có org |
| `model_rate_buckets`, `model_rate_waiters` | Bộ giới hạn TPM của provider dùng chung cả deployment |
| `checkpoint*` (LangGraph) | Không có cột org; chỉ đọc qua `thread_id` = ID run, lấy từ bảng `runs` đã có RLS |

Rủi ro còn lại: checkpoint chứa trạng thái hội thoại mà không có policy riêng. Mọi đường đọc đi qua một run đã lọc theo
tenant; thêm cột org cho checkpoint là việc sau nếu đổi checkpointer.

### §7 Hiệu năng

- Hàm bọc trong `(SELECT …)` → InitPlan tính một lần mỗi câu; hàm SECURITY DEFINER với `search_path` cố định.
- Index mới `ix_orgs_parent_org_id` cho phép tìm space của tenant; các cột `org_id` đã có index sẵn. Test kiểm plan có
  InitPlan và dùng index.

## Dependency và contract

- Biến môi trường mới `CAI_ADMIN_DATABASE_URL` (tùy chọn ở dev, bắt buộc ở production). `.env.example` và
  `docs/development.md` cập nhật.
- `npm run db:migrate` thêm bước tạo bảng checkpoint bằng vai trò migration. Worker không còn tự tạo bảng khi thiếu quyền:
  báo lỗi kèm gợi ý chạy migrate.
- Code mới truy cập database ngoài request phải chọn phạm vi: `acting_in_org`/`tenant_scope` cho việc của một org, hoặc
  thêm một dòng vào danh sách system scope kèm lý do.
- Bảng mới có cột org: migration gọi `enable_org_rls`.
- Test chạy bằng vai trò app thật (`cai_app_test`, thành viên `cai_app_rw`) dưới RLS; fixture `owner_engine` cho việc cần
  quyền chủ bảng.

## Acceptance criteria

1. Mọi bảng có `org_id`/`owner_org_id` có policy `tenant_isolation` (cmd ALL, có `WITH CHECK`); bảng mới thiếu policy làm
   test đỏ.
2. Vai trò app: không superuser, không BYPASSRLS, không sở hữu bảng, không DDL/TRUNCATE; production từ chối vai trò chủ bảng.
3. Không phạm vi: 0 dòng đọc được, ghi bị từ chối. Tenant scope: thấy org gốc và space của mình, không thấy tenant khác;
   không ghi, sửa hay chuyển dòng sang tenant khác; mở được space trong tenant, không mở được trong tenant khác.
4. Mọi route trong `tests/route_authorization.py`, gọi bằng admin của tenant B với ID của tenant A, cả khi gửi
   `X-CAI-Org` của A: không 5xx, body không chứa ID, người, file, canary hay org của A; có header thì 403 (trừ danh sách
   org của chính mình). Sau cả lượt: digest mọi dòng của A trong mọi bảng có cột org không đổi.
5. Danh sách system scope khớp hai chiều với code.
6. Toàn bộ test hiện có chạy được bằng vai trò app dưới RLS.

## Verification

- `backend/tests/integration/test_rls_policies.py` (tiêu chí 1–3, plan có InitPlan).
- `backend/tests/integration/test_cross_org_isolation.py` (tiêu chí 4).
- `backend/tests/unit/test_rls_system_scopes.py` (tiêu chí 5).
- `npm test`, `npm run test:api`, `npm run test:db` chạy bằng vai trò `cai_app_test` (tiêu chí 6).
- Kết quả chạy: ghi ở phần review của PR.

## Việc của owner

- Khi dựng database trên AWS: tạo vai trò đăng nhập của app (thành viên `cai_app_rw`, không BYPASSRLS) và đặt hai biến
  `CAI_DATABASE_URL` (app) và `CAI_ADMIN_DATABASE_URL` (migration). Ghi trong `/mnt/project-files/plans/owner-actions/step-3.md`.

## Kết quả review

Bổ sung khi merge.
