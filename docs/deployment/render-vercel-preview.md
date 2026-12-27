# Preview cAI miễn phí trên Render + Vercel

Phạm vi: F34/deployment, chỉ để owner thử sản phẩm trước khi dùng hạ tầng production. Cấu hình gồm `render.yaml`,
`vercel.ts` và entrypoint `python /app/tools/fleet_db/render_preview.py` của showcase GSM (Spec 179).

## Kết luận sẵn sàng

Không dùng cấu hình này làm production thương mại:

- Render free web service ngủ sau 15 phút không có request, cold start khoảng một phút, chỉ có 512 MB RAM/0,1 CPU và
  filesystem mất khi sleep/redeploy. PostgreSQL free chỉ có 1 GB và hết hạn sau 30 ngày.
- Render không cấp background worker free. Preview phải chạy API, một worker, Google MCP và Fleet MCP trong cùng web
  service; routine không chạy khi service ngủ và tác vụ chỉ được xử lý khi service đang thức.
- File upload/export nằm trên filesystem tạm và có thể mất. Computer use, sandbox, email và các connector Meta/TikTok/
  Google Marketing chưa chạy trong topology này.
- Vercel Hobby chỉ được dùng cho dự án cá nhân, phi thương mại. Bản preview phục vụ kinh doanh phải chuyển Vercel Pro hoặc
  host web trên một dịch vụ cho phép mục đích thương mại.

Nguồn giới hạn được kiểm tra ngày 15/12/2026: [Render free](https://render.com/docs/free),
[Render compute plans](https://render.com/docs/compute-plans), [Vercel Hobby](https://vercel.com/docs/plans/hobby) và
[Vercel Fair Use](https://vercel.com/docs/limits/fair-use-guidelines).

Topology production đã duyệt vẫn là AWS; topology host nhỏ đầy đủ hiện có ở `docs/deployment/railway/README.md`.

## Triển khai Render

1. Chọn trước tên project Vercel, ví dụ `cai-preview`; origin sẽ là `https://cai-preview.vercel.app`.
2. Render Dashboard → **New → Blueprint**, nối repo và chọn `render.yaml`.
   Chọn branch `feat/restore-gsm-showcase` khi dựng showcase từ branch này.
3. Khi Render hỏi biến `sync: false`, nhập:
   - `CAI_PUBLIC_APP_ORIGIN`: origin Vercel đã chọn;
   - `CAI_PREVIEW_PROXY_KEY`: khóa ngẫu nhiên dài, dùng cùng giá trị trên Render và Vercel;
   - `CAI_PREVIEW_ACCESS_CODE`: mã quản trị preview ngẫu nhiên, ít nhất 20 ký tự, chỉ lưu trên Render;
   - `OPENROUTER_API_KEY`;
   - OAuth client đăng nhập: `CAI_GOOGLE_SIGNIN_CLIENT_ID`, `CAI_GOOGLE_SIGNIN_CLIENT_SECRET`;
   - OAuth client connector riêng: `CAI_GOOGLE_MCP_CLIENT_ID`, `CAI_GOOGLE_MCP_CLIENT_SECRET`.
4. Chờ `/api/health/ready` xanh, ghi lại URL `https://<service>.onrender.com`.

Blueprint tự tạo PostgreSQL 17, migrate schema và role `cai_app` dưới RLS. Mỗi lần container khởi động, entrypoint dựng lại
slice Fleet tổng hợp trong database `fleet_mock`; sau đó khởi động hai MCP, tạo `org-green-sm` nếu chưa có, seed định nghĩa
`green_sm_fleet` và mở space **Ban Quản lý đội xe**. Các bước platform là idempotent; không nhập secret vào repo.

## Triển khai Vercel

1. Import cùng repo vào Vercel, đặt tên project đúng origin đã khai ở Render, root directory là root repo.
2. Thêm environment variable cho Production:

   ```text
   CAI_RENDER_API_ORIGIN=https://<service>.onrender.com
   CAI_PREVIEW_PROXY_KEY=<cùng khóa với Render>
   ```

3. Deploy. `vercel.ts` chạy `npm ci`, `npm run build`, publish `apps/web/dist`, rồi proxy `/api/*` và `/oauth/*` sang
   Render kèm khóa máy chủ. Render chỉ mở health check trực tiếp và kiểm tra cookie demo cho API, kể cả khi request qua URL deploy cũ.
4. Để mở showcase cho khách, đặt `CAI_PREVIEW_PUBLIC_DEMO=1` trên Render cùng `CAI_GOOGLE_MCP_AUTH=fake`, rồi chia sẻ
   `https://<project>.vercel.app/login`. Kiểm tra trang tự cấp phiên khách và hiện đủ bốn người mẫu, gồm Quản trị showcase.
   Khách có thể thử quản trị Template. Khóa provider, lời mời, liên kết Google, xuất và xóa toàn bộ org chỉ dành cho quản trị deployment.
   Phiên khách chỉ nhận địa chỉ Google tổng hợp và không gửi email thật. Sau đó tắt **Vercel Authentication** trong
   **Settings → Deployment Protection**. Nếu cần rollback Render về bản trước khi có mã demo, bật lại Vercel Authentication trước.
5. Trong Google Cloud Console, thêm:
   - client đăng nhập: `https://<project>.vercel.app/api/v1/auth/google/callback`;
   - client connector: `https://<project>.vercel.app/oauth/callback`;
   - JavaScript origin: `https://<project>.vercel.app`.

Nếu đổi domain Vercel, sửa `CAI_PUBLIC_APP_ORIGIN` ở Render, các URI Google OAuth và redeploy cả hai bên.
URL preview riêng của từng PR không nằm trong allowlist origin; dùng deployment Production của project cho luồng đăng nhập và mutation.

## Quay lịch hẹn với Google Calendar thật

Trên Render, đặt
`CAI_GOOGLE_MCP_AUTH=oauth`, điền `CAI_GSM_PREVIEW_MANAGER_EMAIL` và tùy chọn
`CAI_GSM_PREVIEW_WORKSHOP_EMAIL` bằng email của các tài khoản Google demo đã được cấp quyền dùng app.
Backend tắt phiên khách và đăng nhập người mẫu ở chế độ này. Tài khoản demo đăng nhập bằng Google và tự kết nối
Google Workspace trong **Cài đặt → Kết nối**. Tài khoản tổ chức cấp quyền ghi Calendar, kiểm tra
nội dung thẻ duyệt rồi duyệt để Google tạo lịch và link Meet.

Để mở lại bản showcase dùng dữ liệu mẫu, ngắt các tài khoản Calendar demo trước rồi đặt
`CAI_GOOGLE_MCP_AUTH=fake` và deploy lại backend.

## Smoke check

```text
GET https://<service>.onrender.com/api/health
GET https://<service>.onrender.com/api/health/ready
GET https://<project>.vercel.app/api/health/ready
```

Sau đó mở link trải nghiệm, chọn **Quản lý phụ trách đội xe**, bấm **Vào bằng người mẫu** và mở space **Ban Quản lý đội xe**
để xác nhận A01 xử lý một câu hỏi Fleet. `GET /api/v1/auth/dev-personas` phải trả các principal `user-fleet-*`; cold start
đầu tiên có thể chậm vì phải dựng slice Fleet trước khi health check chuyển xanh.

## Điều kiện để gọi là production-ready

- PostgreSQL không hết hạn, có backup/PITR và kiểm thử restore.
- API, worker và connector tách service; worker luôn chạy.
- Blob dùng S3-compatible bền vững, không dùng filesystem tạm.
- Có domain thương mại trên gói cho phép commercial use, monitoring/alert và full suite local xanh trước khi merge.
