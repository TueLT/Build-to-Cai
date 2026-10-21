# ADR 020 — Cách ly tenant bằng PostgreSQL row-level security trên database dùng chung

- Trạng thái: Accepted — quyết định theo phê duyệt thường trực của owner ngày 21/10/2026 (plan production, bước 3)
- Ngày soạn: 21/10/2026
- Decision owner: Project Lead
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, phê duyệt thường trực 21/10/2026
- Spec liên quan: [Spec 110](../specs/110-row-level-security-and-tenant-isolation.md);
  [ADR 016](016-template-definitions-and-child-orgs.md) (org gốc và space)

## Bối cảnh

- cAI chuyển từ PoC sang sản phẩm SaaS bán cho doanh nghiệp nhỏ (owner, 21/10/2026). Nhiều khách hàng dùng chung một
  database PostgreSQL.
- Cách ly hiện nay chỉ ở code: điều kiện `org_id` trong từng câu SQL và `PlatformServices.authorize`. Một câu quên điều
  kiện là rò dữ liệu giữa khách hàng, lỗi nặng nhất của SaaS nhiều tenant.
- Database sẽ dựng mới trên AWS (RDS/Aurora PostgreSQL); app đã dùng SQLAlchemy Core + psycopg 3 với pool kết nối.

## Phương án

| Phương án | Cách ly | Chi phí vận hành | Kết quả |
| --- | --- | --- | --- |
| Giữ cách ly ở code | Phụ thuộc từng câu SQL | Không | Bác bỏ: không có lớp chặn khi code sai |
| Database riêng mỗi tenant (silo) | Mạnh nhất | Một database, một lượt migration và một pool mỗi khách hàng; tự đăng ký 20 org/ngày | Bác bỏ cho khách hàng nhỏ; giữ làm lựa chọn cho khách hàng lớn sau này (AWS SaaS Lens: mô hình bridge) |
| Schema riêng mỗi tenant | Khá | Hàng nghìn schema, migration lặp theo schema | Bác bỏ: chi phí gần silo, lợi ích ít hơn |
| RLS, vai trò DB riêng mỗi tenant (`SET ROLE`) | Mạnh | Tạo vai trò theo tenant, quản lý grant | Bác bỏ: không cần khi ngữ cảnh đã đặt theo transaction |
| **RLS theo biến transaction, một vai trò app** | Database chặn mọi câu thiếu điều kiện | Một policy mỗi bảng, một listener | **Chọn** |

Nguồn: AWS Database Blog (RLS cho SaaS), AWS Prescriptive Guidance (khuyến nghị RLS), tài liệu PostgreSQL 16 (row
security), Supabase (hiệu năng policy), OWASP Multi-Tenant Security Cheat Sheet. Liên kết trong Spec 110.

## Quyết định

1. **Mô hình pool + RLS.** Mọi bảng có cột org bật RLS với policy `tenant_isolation` (`USING` = `WITH CHECK`); ranh giới
   là tenant = org gốc và các space của nó.
2. **Ngữ cảnh tenant là biến transaction-local** (`cai.org`, `cai.scope`) đặt ở `BEGIN` bởi engine của app; không dùng
   biến cấp phiên (`SET` không `LOCAL`) vì pool sẽ mang biến sang request sau.
3. **Fail closed.** Không ngữ cảnh thì không thấy gì. Đi qua mọi tenant chỉ bằng `system_scope` có lý do, nằm trong danh
   sách review có test.
4. **Hai vai trò.** App chạy bằng vai trò không sở hữu bảng, không BYPASSRLS, chỉ DML; migration và lệnh vận hành chạy
   bằng vai trò chủ bảng. Production từ chối khởi động nếu app đi qua RLS.
5. **RLS là lớp thứ hai.** Kiểm quyền ở app (`PlatformServices.authorize`, bảng `route_authorization.py`) giữ nguyên và
   vẫn là lớp chính cho quyền theo vai trò và tường giữa các space.

## Hệ quả

- Lỗi quên điều kiện org trả rỗng hoặc bị từ chối thay vì rò dữ liệu. Code nền (worker, scheduler, thread) phải khai
  phạm vi; quên khai thì không thấy dữ liệu và test đỏ ngay.
- Biến transaction không chống SQL injection: kẻ chạy được SQL tùy ý tự đặt được biến. Tham số hóa SQL vẫn bắt buộc.
- Chi phí mỗi câu: hai hàm tính một lần (InitPlan) và một điều kiện `= ANY` trên cột đã có index.
- Bảng checkpoint của LangGraph không có cột org; truy cập chỉ qua ID run đã lọc theo tenant (rủi ro còn lại ghi ở Spec
  110 §6).
- Khách hàng cần cách ly vật lý về sau có thể tách sang database riêng (bridge) mà không đổi code: policy vẫn đúng trên
  database một tenant.
