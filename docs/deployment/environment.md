# Biến môi trường của deployment

<!-- Sinh từ backend/env_registry.py bằng `uv run --directory backend python -m scripts.env_docs`; không sửa tay. -->

Theo [Spec 177](../specs/177-config-out-of-env.md): environment chỉ giữ cấu hình khác nhau giữa các deployment (chỗ ở,
secret, tích hợp nào bật). `.env.example` liệt kê đúng các biến ở mục "Biến của deployment" dưới đây.

- **Thiết lập của tổ chức** (múi giờ, giờ làm việc, ngày làm việc, hạn duyệt) nằm trong app ở Cài đặt › Tổ chức, mỗi tổ
  chức một giá trị; env không ghi đè.
- **Giới hạn của deployment** có mặc định trong code; đặt biến để ghi đè rồi khởi động lại API và worker.
- **Thông số tinh chỉnh** (polling, retry, trần context…) là mặc định trong code, giống nhau ở mọi deployment; danh sách và
  giá trị ở `backend/env_registry.py`. Env ghi đè chỉ để test hoặc xử lý sự cố.
- Biến đã bỏ còn đặt thì API và worker ghi một cảnh báo lúc khởi động và bỏ qua giá trị.

## Biến của deployment

### Cơ sở dữ liệu

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `CAI_DATABASE_URL` | có | có |  | URL PostgreSQL của vai trò app (API, worker; dưới row-level security, Spec 110) |
| `CAI_ADMIN_DATABASE_URL` |  | có |  | URL của vai trò chủ bảng cho migration và lệnh quản trị; trống = CAI_DATABASE_URL |
| `CAI_DB_USER` |  |  | cai | user PostgreSQL của Docker Compose (`npm run db:up`, `compose.yaml`) |
| `CAI_DB_NAME` |  |  | cai | tên database của Docker Compose |
| `CAI_DB_PORT` |  |  | 5433 | cổng PostgreSQL trên máy của Docker Compose |
| `CAI_DB_PASSWORD` |  | có |  | mật khẩu vai trò migration của `compose.yaml` (production một máy) |
| `CAI_DB_APP_PASSWORD` |  | có |  | mật khẩu vai trò app `cai_app` của `compose.yaml` |

### Môi trường

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `CAI_ENV` | có |  |  | local \| test \| demo \| production; không có mặc định |
| `CAI_DEV_IDENTITY` |  |  |  | 1 = đăng nhập bằng người mẫu (X-Dev-User), chỉ local/test/demo |
| `CAI_PREVIEW_PUBLIC_DEMO` |  |  |  | 1 = preview công khai chỉ dùng người mẫu và địa chỉ Google tổng hợp, chỉ demo |
| `CAI_DEPLOYMENT_NAME` |  |  |  | tên deployment trong log, metric và span (vd staging, production) |
| `CAI_LOG_FORMAT` |  |  |  | `json` = log JSON có trace_id, che secret; trống = log chữ |
| `CAI_LOG_LEVEL` |  |  | INFO | mức log của process |
| `CAI_OTEL_ENABLED` |  |  | false | true = phát span OpenTelemetry (collector ở OTEL_EXPORTER_OTLP_ENDPOINT) |
| `CAI_SECRETS_SOURCE` |  |  |  | `aws-secretsmanager` = nạp secret từ AWS Secrets Manager lúc khởi động |
| `CAI_SECRETS_IDS` |  |  |  | ARN các secret cần nạp, phân cách dấu phẩy |
| `CAI_CONFIG_DIR` |  |  | configs/ của repo | thư mục chứa catalog model `models.json` |
| `CAI_DATA_DIR` |  |  | var/data | gốc kho file của platform (blob theo org, run files area của sandbox) |
| `AWS_REGION` |  |  |  | region AWS (SES, S3, AgentCore) khi chạy trên AWS |
| `AWS_DEFAULT_REGION` |  |  |  | region AWS dự phòng khi không có AWS_REGION |

### Đăng nhập, phiên và mã hóa

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `CAI_SESSION_SECRET` |  | có |  | khóa ký cookie phiên (HMAC), tối thiểu 32 ký tự; cần cho đăng nhập Google |
| `CAI_GOOGLE_SIGNIN_CLIENT_ID` |  |  |  | OAuth client đăng nhập Google; thiếu = ẩn nút đăng nhập Google |
| `CAI_GOOGLE_SIGNIN_CLIENT_SECRET` |  | có |  | secret của OAuth client đăng nhập Google |
| `CAI_GOOGLE_SIGNIN_REDIRECT_URI` |  |  | http://localhost:5173/api/v1/auth/google/callback | redirect URI của client đăng nhập; ngoài local/test bắt buộc https |
| `CAI_TRUSTED_PROXY_HOPS` |  |  | 0 | số proxy tin cậy trước API (CloudFront + ALB = 2, Railway = 1) |
| `CAI_ALLOWED_ORIGINS` |  |  |  | origin khác được gọi API có cookie khi web và API khác domain |
| `CAI_DATA_KEY_PROVIDER` |  |  |  | khóa chủ mã hóa phong bì: `kms` \| `env`; trống = theo CAI_KMS_KEY_ID |
| `CAI_KMS_KEY_ID` |  |  |  | ARN khóa KMS của mã hóa phong bì (AWS) |
| `CAI_LOCAL_ENVELOPE_KEY` |  | có |  | khóa chủ 32 byte base64 (local, Railway); API và worker cùng giá trị |
| `CAI_LOCAL_ENVELOPE_KEY_FILE` |  |  | .local/envelope.key | file khóa chủ tự tạo ở local khi không có CAI_LOCAL_ENVELOPE_KEY |
| `CAI_LOCAL_ENVELOPE_KEY_PREVIOUS` |  | có |  | khóa chủ cũ khi xoay khóa |

### URL công khai

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `CAI_APP_BASE_URL` |  |  | origin của CAI_GOOGLE_SIGNIN_REDIRECT_URI | origin của web cho link trong email và push |
| `CAI_STATUS_PAGE_URL` |  |  |  | URL https trang trạng thái hệ thống; trống = ẩn link |
| `CAI_HELP_CENTER_URL` |  |  |  | URL https trung tâm trợ giúp ngoài; trống = bài trong app |

### Model

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `OPENROUTER_API_KEY` | có | có |  | khóa API OpenRouter của endpoint model/embedding mặc định |
| `OPENAI_API_KEY` |  | có |  | khóa API OpenAI trực tiếp; cần khi dùng model OpenAI trực tiếp hoặc sandbox hosted |
| `ANTHROPIC_API_KEY` |  | có |  | khóa API Anthropic; trống = bỏ model Claude khỏi chuỗi dự phòng |
| `CAI_MODEL_TPM_LIMITS` |  |  |  | trần token/phút theo model `model=tokens[,…]` theo hạn mức của tài khoản provider |

### Connector MCP

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `CAI_MCP_DIRECTORY_FILE` |  |  |  | danh mục connector (allowlist MCP server); trống = không server nào |
| `CAI_GOOGLE_MCP_SHARED_TOKEN` |  | có |  | bearer chia sẻ với server Google Workspace |
| `CAI_META_MCP_SHARED_TOKEN` |  | có |  | bearer chia sẻ với server Meta |
| `CAI_TIKTOK_MCP_SHARED_TOKEN` |  | có |  | bearer chia sẻ với server TikTok |
| `CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN` |  | có |  | bearer chia sẻ với server Google marketing |
| `CAI_WEB_MCP_SHARED_TOKEN` |  | có |  | bearer chia sẻ với server tìm và đọc web |
| `CAI_LOCAL_DATA_MCP_SHARED_TOKEN` |  | có |  | bearer chia sẻ với connector dữ liệu cục bộ chỉ đọc |
| `CAI_BRAVE_SEARCH_API_KEY` |  | có |  | khóa Brave Search API của server web (`npm run dev:all` chuyển cho server) |

### Email

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `CAI_EMAIL_BACKEND` |  |  | console | console \| file \| ses \| disabled |
| `CAI_EMAIL_FROM` |  |  |  | địa chỉ gửi; bắt buộc với ses |
| `CAI_EMAIL_FILE_DIR` |  |  | <CAI_DATA_DIR>/mail | thư mục .eml của backend file |
| `CAI_EMAIL_SES_CONFIGURATION_SET` |  |  |  | configuration set của SES |

### Web push

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `CAI_VAPID_PUBLIC_KEY` |  |  |  | khóa công khai VAPID; trống cả hai khóa = tắt web push |
| `CAI_VAPID_PRIVATE_KEY` |  | có |  | khóa bí mật VAPID |
| `CAI_VAPID_SUBJECT` |  |  |  | liên hệ của dịch vụ push (mailto: hoặc https:), bắt buộc khi bật push |
| `CAI_PUSH_ALLOWED_HOSTS` |  |  |  | host dịch vụ push được nhận; trống = Chrome, Firefox, Safari, Edge |

### Tracing

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `CAI_TRACING_ENABLED` |  |  | false | true = gửi span lên LangSmith (local/test/demo) |
| `CAI_TRACING_HIDE_INPUTS` |  |  | false | ẩn input của mọi span |
| `CAI_TRACING_HIDE_OUTPUTS` |  |  | false | ẩn output của mọi span |
| `CAI_TRACE_URL_TEMPLATE` |  |  |  | URL chứa `{trace_id}` cho link Mở trace ở Quản trị |
| `LANGSMITH_API_KEY` |  | có |  | khóa LangSmith, cần khi bật tracing |
| `LANGSMITH_ENDPOINT` |  |  | https://api.smith.langchain.com | endpoint LangSmith |
| `LANGSMITH_PROJECT` |  |  | cai-<CAI_ENV> | project LangSmith |
| `LANGSMITH_WORKSPACE_ID` |  |  |  | workspace LangSmith khi khóa thuộc nhiều workspace |

### Kho file

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `CAI_BLOB_STORE` |  |  | local | `local` (CAI_DATA_DIR) hoặc `s3` |
| `CAI_BLOB_S3_BUCKET` |  |  |  | bucket S3, bắt buộc với s3 |
| `CAI_BLOB_S3_PREFIX` |  |  |  | tiền tố khóa trong bucket |
| `CAI_BLOB_S3_COMPAT` |  |  | aws | `aws` hoặc `basic` (kho tương thích S3 không có tính năng riêng của AWS) |
| `CAI_BLOB_S3_ADDRESSING` |  |  |  | `virtual` \| `path`; trống = theo SDK |

### Sandbox chạy code

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `CAI_SANDBOX_BACKEND` |  |  | docker ở local, off ở môi trường khác | docker \| agentcore \| openai_code_interpreter \| off |
| `CAI_SANDBOX_IMAGE` |  |  | cai-sandbox-python:latest | image của backend docker |
| `CAI_SANDBOX_WORKSPACE_DIR` |  |  | <CAI_DATA_DIR>/sandbox | gốc run files area của backend docker |
| `CAI_SANDBOX_AGENTCORE_INTERPRETER_ID` |  |  |  | id custom interpreter của AgentCore |
| `CAI_SANDBOX_AGENTCORE_REGION` |  |  | AWS_REGION | region của AgentCore |

### Máy tính của agent

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `CAI_COMPUTER_BROWSER_BACKEND` |  |  | local | local \| ecs \| agentcore |
| `CAI_COMPUTER_DESKTOP_BACKEND` |  |  | local | local \| ecs |
| `CAI_COMPUTER_CHROMIUM` |  |  |  | đường dẫn Chromium của backend local; trống = tự tìm |
| `CAI_COMPUTER_EGRESS_PROXY` |  |  |  | proxy ra Internet của trình duyệt AgentCore |
| `CAI_COMPUTER_RELAY_URL` |  |  | http://127.0.0.1:8000 | địa chỉ API mà worker gọi để tới máy của người dùng |
| `CAI_ECS_REGION` |  |  |  | region của cluster ECS chạy desktop |
| `CAI_ECS_CLUSTER` |  |  |  | cluster ECS |
| `CAI_ECS_DESKTOP_TASK_DEFINITION` |  |  |  | task definition của desktop |
| `CAI_ECS_SUBNETS` |  |  |  | subnet của task desktop, phân cách dấu phẩy |
| `CAI_ECS_SECURITY_GROUPS` |  |  |  | security group của task desktop, phân cách dấu phẩy |
| `CAI_AGENTCORE_REGION` |  |  |  | region của AgentCore Browser |
| `CAI_AGENTCORE_BROWSER_ID` |  |  |  | id AgentCore Browser |

### Worker

| Biến | Bắt buộc | Secret | Mặc định | Ý nghĩa |
|---|---|---|---|---|
| `CAI_WORKER_PROCESSES` |  |  | 1 | số runner trong một process supervisor (AWS, Railway) |
| `CAI_WORKER_COUNT` |  |  | 2 ở local, 1 ở môi trường khác | số process worker của `npm run dev:all` |
| `CAI_WORKER_HEARTBEAT_FILE` |  |  |  | file heartbeat cho health check của container |
| `CAI_WORKER_METRICS_ENABLED` |  |  | false | true = metric hàng đợi dạng CloudWatch EMF |

## Giới hạn của deployment

### Đăng ký, phiên và tần suất

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `CAI_SIGNUP_DAILY_LIMIT` | 20 | org tự đăng ký tối đa mỗi ngày trên cả deployment; 0 = tắt |
| `CAI_SIGNUP_PER_IP_PER_DAY` | 3 | org tự đăng ký mỗi ngày theo IP; 0 = tắt |
| `CAI_SIGNIN_START_PER_10_MIN` | 30 | lần bắt đầu đăng nhập Google mỗi 10 phút theo IP; 0 = tắt |
| `CAI_SESSION_IDLE_SECONDS` | 86400 | phiên hết hạn khi không dùng quá ngần này giây (900–604800) |
| `CAI_ORG_REQUESTS_PER_HOUR` | 600 | request mới của một tenant trong 60 phút; 0 = tắt |
| `CAI_WRITES_PER_MINUTE` | 120 | mutation mỗi phút của một người trên mỗi instance API; 0 = tắt |

### Chi phí và trần của run

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `CAI_FREE_TIER_MONTHLY_CAP_USD` | 10 | hạn mức chi tiêu tháng mặc định của mỗi org gốc (USD) |
| `CAI_DISPATCH_MAX_CONCURRENCY` | 4 | số assignment dispatch song song mỗi run cha (1–16) |
| `CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER` | 3 | việc đang chạy tối đa của một requester trong một hội thoại |
| `CAI_RUN_MAX_MODEL_STEPS` | 16 | lượt model tối đa một run (org hạ được ở Cài đặt model) |
| `CAI_RUN_TREE_MAX_MODEL_STEPS` | 48 | lượt model tối đa cả cây run |
| `CAI_RUN_MAX_TOKENS` | 400000 | token tối đa một run |
| `CAI_RUN_TREE_MAX_TOKENS` | 1200000 | token tối đa cả cây run |
| `CAI_RUN_TREE_MAX_SECONDS` | 900 | giây chạy tối đa cả cây run (không tính lúc chờ người) |
| `CAI_COMPUTER_RUN_MAX_MODEL_STEPS` | 80 | lượt model tối đa một run của agent có tool máy tính |
| `CAI_COMPUTER_RUN_MAX_TOKENS` | 2000000 | token tối đa một run của agent có tool máy tính |
| `CAI_AGENT_MAX_MODEL_STEPS_CEILING` | 120 | trần `budget.max_model_steps` của agent trong Template |
| `CAI_AGENT_MAX_TOKENS_CEILING` | 3000000 | trần `budget.max_tokens` của agent trong Template |
| `CAI_AGENT_MAX_SECONDS_CEILING` | 3600 | thời gian tối đa của cây có agent chạy dài |

### Connector và file

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `CAI_MCP_MAX_OUTPUT_CHARS_CEILING` | 50000 | trần `max_output_chars` của mục danh mục connector |
| `CAI_MCP_MAX_RESPONSE_BYTES_CEILING` | 5000000 | trần `max_response_bytes` của mục danh mục connector |
| `CAI_MCP_TIMEOUT_SECONDS_CEILING` | 120 | trần `timeout_seconds` của mục danh mục connector |
| `CAI_UPLOAD_MAX_BYTES` | 20000000 | byte tối đa một file tải lên (trần cứng 50000000) |
| `CAI_UPLOAD_MAX_FILES_PER_MESSAGE` | 5 | file đính kèm tối đa mỗi tin nhắn (tối đa 20) |
| `CAI_BUNDLE_MAX_BYTES` | 25000000 | byte tối đa của gói Template tải lên |

### Dữ liệu của tổ chức

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `CAI_ORG_EXPORT_RETENTION_DAYS` | 7 | số ngày tải được bản xuất dữ liệu (1–30) |
| `CAI_ORG_DELETION_GRACE_DAYS` | 14 | số ngày ân hạn trước khi xóa tổ chức (1–30) |

### Máy tính của agent

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `CAI_COMPUTER_MAX_SECONDS` | 3600 | thời gian sống tối đa một phiên máy tính (300–28800) |
| `CAI_COMPUTER_MAX_SESSIONS` | 20 | phiên máy tính cùng lúc trên cả deployment |
| `CAI_COMPUTER_MAX_SESSIONS_PER_ORG` | 5 | phiên máy tính cùng lúc của một org |
| `CAI_COMPUTER_MAX_SESSIONS_PER_DEVICE` | 3 | phiên cùng lúc trên một máy của người dùng |
| `CAI_COMPUTER_MAX_DEVICES_PER_PERSON` | 5 | máy cá nhân tối đa một người nối được (1–50) |
| `CAI_COMPUTER_MAX_PROFILE_BYTES` | 104857600 | byte tối đa hồ sơ trình duyệt đã lưu |
| `CAI_COMPUTER_MAX_DOWNLOAD_BYTES` | 26214400 | byte tối đa một file tải về |
| `CAI_COMPUTER_MAX_DOWNLOADS` | 20 | file tải về tối đa một phiên |
| `CAI_COMPUTER_MAX_UPLOAD_BYTES` | 10485760 | byte tối đa một file tải lên trang web |
| `CAI_COMPUTER_MAX_ACTIONS_PER_RUN` | 300 | thao tác tối đa một run |
| `CAI_COMPUTER_TRACE_RETENTION_DAYS` | 30 | số ngày giữ trace của phiên |
| `CAI_COMPUTER_ALLOWED_PORTS` | 80,443 | cổng trình duyệt của agent được mở |
| `CAI_COMPUTER_DENY_DOMAINS` | (trống) | tên miền trình duyệt của agent không được mở, phân cách dấu phẩy |

## Biến đã bỏ

| Biến | Thay bằng |
|---|---|
| `CAI_MEETING_TIMEZONE` | Cài đặt › Tổ chức (Múi giờ) |
| `CAI_MEETING_WORKDAY_START` | Cài đặt › Tổ chức (Giờ làm việc) |
| `CAI_MEETING_WORKDAY_END` | Cài đặt › Tổ chức (Giờ làm việc) |
| `CAI_MEETING_WORKDAYS` | Cài đặt › Tổ chức (Ngày làm việc) |
| `CAI_APPROVAL_TTL_HOURS` | Cài đặt › Tổ chức (Hạn duyệt) |
| `CAI_ORG_ID` | worker luôn phục vụ mọi tổ chức |
| `CAI_DEV_SEED` | `npm run dev:all` chỉ tạo org trống `org-new` (Spec 178) |
| `VITE_CAI_POLL_INTERVAL_MS` | hằng số trong apps/web/src/api/runtimeConfig.ts |
| `VITE_CAI_POLL_MAX_ATTEMPTS` | hằng số trong apps/web/src/api/runtimeConfig.ts |
| `VITE_CAI_STREAM_RECONNECT_BASE_MS` | hằng số trong apps/web/src/api/runtimeConfig.ts |
| `VITE_CAI_STREAM_RECONNECT_MAX_MS` | hằng số trong apps/web/src/api/runtimeConfig.ts |
| `VITE_CAI_STREAM_RECONNECT_ATTEMPTS` | hằng số trong apps/web/src/api/runtimeConfig.ts |
| `VITE_CAI_STREAM_IDLE_TIMEOUT_MS` | hằng số trong apps/web/src/api/runtimeConfig.ts |
