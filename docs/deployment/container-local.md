# Kiểm thử container trước deployment Vultr

Trạng thái: implementation để review trên `infra/vultr-deploy`, chưa phải production release.

## Phạm vi task

- Feature: F34 (môi trường), hỗ trợ F33 (persistence); căn cứ Spec 001, ADR 005/007.
- Allowed paths: `Dockerfile.api`, `Dockerfile.web`, `.dockerignore`,
  `docker-compose.container-local.yml`, `deploy/Caddyfile.local`, tài liệu này.
- Dependency: Docker Linux containers/Compose, lockfiles hiện có, `.env` có OpenAI key,
  migration và seed hiện tại. Không đổi API, schema, policy hoặc dependency version.
- Acceptance: build images; migrate/seed DB riêng; static FE và API qua loopback 8080;
  API/worker là container riêng; dữ liệu còn sau restart; không copy `.env` vào image.
- Review: DEVOPS phối hợp BE/AI; Project Lead và team lead review PR theo CONTRIBUTING.

## Chạy từ root repository (PowerShell)

Giữ `.env` hiện có; không ghi đè key. Compose chỉ truyền OpenAI key vào worker. Compose chỉ đặt biến của deployment
([docs/deployment/environment.md](environment.md)); thông số tinh chỉnh theo mặc định trong code (Spec 177).
Không chạy `docker compose config` không có `--quiet` vì output có thể chứa key.

```powershell
docker compose -f docker-compose.container-local.yml config --quiet
docker compose -f docker-compose.container-local.yml build
docker compose -f docker-compose.container-local.yml up -d --no-build
docker compose -f docker-compose.container-local.yml ps -a
docker compose -f docker-compose.container-local.yml logs --tail 50 worker
```

Mở http://127.0.0.1:8080. Database mới nên lịch sử ở môi trường 5173 không xuất hiện.
`migrate` và `seed` kết thúc với exit code 0 là bình thường. Worker cần xuất hiện log
"worker sẵn sàng"; trạng thái container running chưa chứng minh worker khỏe.

Gửi một chat tổng hợp, chờ kết quả, refresh để kiểm tra history. Model call dùng OpenAI thật
và có thể phát sinh phí. Sau khi run đã hoàn thành hoặc đang chờ human:

```powershell
docker compose -f docker-compose.container-local.yml restart api worker
```

Refresh và kiểm tra history; nếu đang chờ input, reply phải resume cùng run.
Không dùng restart giữa model call làm bằng chứng recovery tự động: lease/reconciliation
chưa hoàn chỉnh. Grace period 180 giây là giá trị thử đóng gói, không phải SLA.

## Dừng và bảo toàn dữ liệu

```powershell
docker compose -f docker-compose.container-local.yml down
```

Lệnh này giữ volume. Không thêm `-v` nếu muốn giữ history/checkpoint.
Stack có project name `cai-container-local`, volume riêng, không publish DB/API port;
không đụng stack `cai-local` ở cổng DB 5433. Chỉ Caddy publish `127.0.0.1:8080`.

## Giới hạn trước Vultr

Đây là cấu hình local có demo identity và mật khẩu DB local công khai. Không đổi bind
thành `0.0.0.0`, không đặt sau tunnel/public proxy. Deployment dùng thử có demo login phải đặt
`CAI_ENV=demo` (không phải `local`) và nằm sau access gate (Cloudflare Access hoặc basic auth);
compose production giữ `CAI_ENV=production`, nơi demo login và config editor bị chặn. Chưa tạo `docker-compose.prod.yml`
để tránh nhầm bộ demo là cấu hình production đã sẵn sàng.

API và worker dùng chung image Python 3.12, dependency runtime từ uv.lock, user không root.
Frontend build riêng rồi phục vụ static bằng Caddy; không chạy Vite server trong runtime.
Config được đóng gói trong image: thay config cần rebuild/recreate API và worker.
Worker vẫn chạy outbox dispatcher hiện có; chưa thêm Redis hoặc process dispatcher.

Trước public: Entra SSO, TLS/domain, managed DB/private network và credential production,
backup/restore, readiness/worker monitoring, recovery và migration rollout cần task riêng.
PostgresSaver hiện vẫn tự setup checkpoint tables khi worker khởi động.
FE còn polling; Graph/SharePoint/RAG vẫn chưa triển khai thật. Build hiện có cảnh báo chunk;
audit dependency openapi-typescript/undici cần xử lý trong task dependency riêng.
Base image tags cần chốt digest/scanning trước release production.

## Kiểm chứng 21/09/2026

- Compose config validation và build hai image thành công trên Docker Desktop Linux.
- DB healthy; migrate/seed exit 0; worker báo sẵn sàng.
- HTTP qua Caddy: frontend 200, `/api/health` trả `ok`.
- Tạo conversation qua API, restart API/worker rồi đọc lại được conversation.
  Trong thời gian API khởi động lại, proxy có thể trả 502; đây không phải zero-downtime deploy.
- Chưa gọi model hoặc kiểm human wait/resume trong container ở lần kiểm chứng này;
  bước chat thủ công ở trên vẫn cần thực hiện. Không chạy lại toàn bộ test nghiệp vụ.
