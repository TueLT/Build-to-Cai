"""Registry biến môi trường của backend (Spec 177): mọi tên biến code đọc, loại, mặc định và ý nghĩa.

Registry chỉ mô tả; mỗi module vẫn tự đọc và kiểm giá trị (`runtime_config.positive_number` lấy mặc định ở đây khi caller
không truyền). `tests/unit/test_env_registry.py` giữ registry, code và `.env.example` khớp nhau;
`python -m scripts.env_docs` sinh `docs/deployment/environment.md` từ registry.

Loại (Spec 177 §1):

- `deployment`: khác nhau giữa các deployment (chỗ ở, secret, tích hợp nào bật, tên môi trường). Có trong `.env.example`;
  `required` = API hoặc worker không chạy được khi thiếu.
- `limit`: chính sách của cả deployment mà người vận hành có thể chỉnh (hạn mức, rate limit, trần của run, lưu giữ). Mặc
  định trong code, env ghi đè; không có trong `.env.example`.
- `tuning`: tinh chỉnh nội bộ giống nhau ở mọi deployment. Mặc định trong code; env ghi đè chỉ là lối thoát cho test và
  sự cố.
- `test`: chỉ cho test, E2E, eval, fixture, seed dev.
- `legacy`: code còn giữ nhưng đã gỡ nối (Telegram, kho tri thức của Spec 176).

Thiết lập của tổ chức (múi giờ, giờ làm việc, hạn duyệt) nằm trong app ở Cài đặt › Tổ chức (`org_settings`), không có env
ghi đè. Biến đã bỏ hẳn nằm ở `REMOVED`: API và worker cảnh báo khi còn đặt, không từ chối khởi động.

Không thuộc registry: env riêng của server MCP (`tools/mcp_*`), daemon phiên máy tính (`computer/sessiond.py`, biến
`CAI_SESSIOND_*` do `computer/backends/ecs.py` ghi cho task desktop), helper máy cá nhân (`computer/helper.py`) và job dựng
database (`scripts/db_bootstrap.py`, biến `CAI_DB_*` của Terraform/Railway).
"""

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal

Kind = Literal["deployment", "limit", "tuning", "test", "legacy"]


@dataclass(frozen=True)
class EnvVar:
    kind: Kind
    default: str | None = None
    secret: bool = False
    required: bool = False
    note: str = ""
    group: str = ""


def _deployment(note: str, *, required: bool = False, secret: bool = False, default: str | None = None) -> EnvVar:
    return EnvVar("deployment", default=default, secret=secret, required=required, note=note)


def _limit(default: str, note: str) -> EnvVar:
    return EnvVar("limit", default=default, note=note)


def _tuning(default: str, note: str = "") -> EnvVar:
    return EnvVar("tuning", default=default, note=note)


def _test(note: str) -> EnvVar:
    return EnvVar("test", note=note)


def _legacy(note: str) -> EnvVar:
    return EnvVar("legacy", note=note)


ENV_VARS: dict[str, EnvVar] = {}


def _add(group: str, **entries: EnvVar) -> None:
    for name, var in entries.items():
        if name in ENV_VARS:
            raise ValueError(f"{name} khai hai lần trong registry")
        ENV_VARS[name] = replace(var, group=group)


# --- deployment ---

_add(
    "Cơ sở dữ liệu",
    CAI_DATABASE_URL=_deployment("URL PostgreSQL của vai trò app (API, worker; dưới row-level security, Spec 110)",
                                 required=True, secret=True),
    CAI_ADMIN_DATABASE_URL=_deployment("URL của vai trò chủ bảng cho migration và lệnh quản trị; trống = CAI_DATABASE_URL",
                                       secret=True),
    CAI_DB_USER=_deployment("user PostgreSQL của Docker Compose (`npm run db:up`, `compose.yaml`)", default="cai"),
    CAI_DB_NAME=_deployment("tên database của Docker Compose", default="cai"),
    CAI_DB_PORT=_deployment("cổng PostgreSQL trên máy của Docker Compose", default="5433"),
    CAI_DB_PASSWORD=_deployment("mật khẩu vai trò migration của `compose.yaml` (production một máy)", secret=True),
    CAI_DB_APP_PASSWORD=_deployment("mật khẩu vai trò app `cai_app` của `compose.yaml`", secret=True),
)
_add(
    "Môi trường",
    CAI_ENV=_deployment("local | test | demo | production; không có mặc định", required=True),
    CAI_DEV_IDENTITY=_deployment("1 = đăng nhập bằng người mẫu (X-Dev-User), chỉ local/test/demo"),
    CAI_PREVIEW_PUBLIC_DEMO=_deployment("1 = preview công khai chỉ dùng người mẫu và địa chỉ Google tổng hợp, chỉ demo"),
    CAI_DEPLOYMENT_NAME=_deployment("tên deployment trong log, metric và span (vd staging, production)"),
    CAI_LOG_FORMAT=_deployment("`json` = log JSON có trace_id, che secret; trống = log chữ"),
    CAI_LOG_LEVEL=_deployment("mức log của process", default="INFO"),
    CAI_OTEL_ENABLED=_deployment("true = phát span OpenTelemetry (collector ở OTEL_EXPORTER_OTLP_ENDPOINT)",
                                 default="false"),
    CAI_SECRETS_SOURCE=_deployment("`aws-secretsmanager` = nạp secret từ AWS Secrets Manager lúc khởi động"),
    CAI_SECRETS_IDS=_deployment("ARN các secret cần nạp, phân cách dấu phẩy"),
    CAI_CONFIG_DIR=_deployment("thư mục chứa catalog model `models.json`", default="configs/ của repo"),
    CAI_DATA_DIR=_deployment("gốc kho file của platform (blob theo org, run files area của sandbox)",
                             default="var/data"),
    AWS_REGION=_deployment("region AWS (SES, S3, AgentCore) khi chạy trên AWS"),
    AWS_DEFAULT_REGION=_deployment("region AWS dự phòng khi không có AWS_REGION"),
)
_add(
    "Đăng nhập, phiên và mã hóa",
    CAI_SESSION_SECRET=_deployment("khóa ký cookie phiên (HMAC), tối thiểu 32 ký tự; cần cho đăng nhập Google",
                                   secret=True),
    CAI_GOOGLE_SIGNIN_CLIENT_ID=_deployment("OAuth client đăng nhập Google; thiếu = ẩn nút đăng nhập Google"),
    CAI_GOOGLE_SIGNIN_CLIENT_SECRET=_deployment("secret của OAuth client đăng nhập Google", secret=True),
    CAI_GOOGLE_SIGNIN_REDIRECT_URI=_deployment("redirect URI của client đăng nhập; ngoài local/test bắt buộc https",
                                               default="http://localhost:5173/api/v1/auth/google/callback"),
    CAI_TRUSTED_PROXY_HOPS=_deployment("số proxy tin cậy trước API (CloudFront + ALB = 2, Railway = 1)", default="0"),
    CAI_ALLOWED_ORIGINS=_deployment("origin khác được gọi API có cookie khi web và API khác domain"),
    CAI_DATA_KEY_PROVIDER=_deployment("khóa chủ mã hóa phong bì: `kms` | `env`; trống = theo CAI_KMS_KEY_ID"),
    CAI_KMS_KEY_ID=_deployment("ARN khóa KMS của mã hóa phong bì (AWS)"),
    CAI_LOCAL_ENVELOPE_KEY=_deployment("khóa chủ 32 byte base64 (local, Railway); API và worker cùng giá trị",
                                       secret=True),
    CAI_LOCAL_ENVELOPE_KEY_FILE=_deployment("file khóa chủ tự tạo ở local khi không có CAI_LOCAL_ENVELOPE_KEY",
                                            default=".local/envelope.key"),
    CAI_LOCAL_ENVELOPE_KEY_PREVIOUS=_deployment("khóa chủ cũ khi xoay khóa", secret=True),
)
_add(
    "URL công khai",
    CAI_APP_BASE_URL=_deployment("origin của web cho link trong email và push",
                                 default="origin của CAI_GOOGLE_SIGNIN_REDIRECT_URI"),
    CAI_STATUS_PAGE_URL=_deployment("URL https trang trạng thái hệ thống; trống = ẩn link"),
    CAI_HELP_CENTER_URL=_deployment("URL https trung tâm trợ giúp ngoài; trống = bài trong app"),
)
_add(
    "Model",
    OPENROUTER_API_KEY=_deployment("khóa API OpenRouter của endpoint model/embedding mặc định", required=True,
                                   secret=True),
    OPENAI_API_KEY=_deployment("khóa API OpenAI trực tiếp; cần khi dùng model OpenAI trực tiếp hoặc sandbox hosted",
                               secret=True),
    ANTHROPIC_API_KEY=_deployment("khóa API Anthropic; trống = bỏ model Claude khỏi chuỗi dự phòng", secret=True),
    CAI_MODEL_TPM_LIMITS=_deployment("trần token/phút theo model `model=tokens[,…]` theo hạn mức của tài khoản provider"),
)
_add(
    "Connector MCP",
    CAI_MCP_DIRECTORY_FILE=_deployment("danh mục connector (allowlist MCP server); trống = không server nào"),
    CAI_GOOGLE_MCP_SHARED_TOKEN=_deployment("bearer chia sẻ với server Google Workspace", secret=True),
    CAI_META_MCP_SHARED_TOKEN=_deployment("bearer chia sẻ với server Meta", secret=True),
    CAI_TIKTOK_MCP_SHARED_TOKEN=_deployment("bearer chia sẻ với server TikTok", secret=True),
    CAI_GOOGLE_MARKETING_MCP_SHARED_TOKEN=_deployment("bearer chia sẻ với server Google marketing", secret=True),
    CAI_WEB_MCP_SHARED_TOKEN=_deployment("bearer chia sẻ với server tìm và đọc web", secret=True),
    CAI_LOCAL_DATA_MCP_SHARED_TOKEN=_deployment("bearer chia sẻ với connector dữ liệu cục bộ chỉ đọc", secret=True),
    CAI_BRAVE_SEARCH_API_KEY=_deployment("khóa Brave Search API của server web (`npm run dev:all` chuyển cho server)",
                                         secret=True),
)
_add(
    "Email",
    CAI_EMAIL_BACKEND=_deployment("console | file | ses | disabled", default="console"),
    CAI_EMAIL_FROM=_deployment("địa chỉ gửi; bắt buộc với ses"),
    CAI_EMAIL_FILE_DIR=_deployment("thư mục .eml của backend file", default="<CAI_DATA_DIR>/mail"),
    CAI_EMAIL_SES_CONFIGURATION_SET=_deployment("configuration set của SES"),
)
_add(
    "Web push",
    CAI_VAPID_PUBLIC_KEY=_deployment("khóa công khai VAPID; trống cả hai khóa = tắt web push"),
    CAI_VAPID_PRIVATE_KEY=_deployment("khóa bí mật VAPID", secret=True),
    CAI_VAPID_SUBJECT=_deployment("liên hệ của dịch vụ push (mailto: hoặc https:), bắt buộc khi bật push"),
    CAI_PUSH_ALLOWED_HOSTS=_deployment("host dịch vụ push được nhận; trống = Chrome, Firefox, Safari, Edge"),
)
_add(
    "Tracing",
    CAI_TRACING_ENABLED=_deployment("true = gửi span lên LangSmith (local/test/demo)", default="false"),
    CAI_TRACING_HIDE_INPUTS=_deployment("ẩn input của mọi span", default="false"),
    CAI_TRACING_HIDE_OUTPUTS=_deployment("ẩn output của mọi span", default="false"),
    CAI_TRACE_URL_TEMPLATE=_deployment("URL chứa `{trace_id}` cho link Mở trace ở Quản trị"),
    LANGSMITH_API_KEY=_deployment("khóa LangSmith, cần khi bật tracing", secret=True),
    LANGSMITH_ENDPOINT=_deployment("endpoint LangSmith", default="https://api.smith.langchain.com"),
    LANGSMITH_PROJECT=_deployment("project LangSmith", default="cai-<CAI_ENV>"),
    LANGSMITH_WORKSPACE_ID=_deployment("workspace LangSmith khi khóa thuộc nhiều workspace"),
)
_add(
    "Kho file",
    CAI_BLOB_STORE=_deployment("`local` (CAI_DATA_DIR) hoặc `s3`", default="local"),
    CAI_BLOB_S3_BUCKET=_deployment("bucket S3, bắt buộc với s3"),
    CAI_BLOB_S3_PREFIX=_deployment("tiền tố khóa trong bucket"),
    CAI_BLOB_S3_COMPAT=_deployment("`aws` hoặc `basic` (kho tương thích S3 không có tính năng riêng của AWS)",
                                   default="aws"),
    CAI_BLOB_S3_ADDRESSING=_deployment("`virtual` | `path`; trống = theo SDK"),
)
_add(
    "Sandbox chạy code",
    CAI_SANDBOX_BACKEND=_deployment("docker | agentcore | openai_code_interpreter | off",
                                    default="docker ở local, off ở môi trường khác"),
    CAI_SANDBOX_IMAGE=_deployment("image của backend docker", default="cai-sandbox-python:latest"),
    CAI_SANDBOX_WORKSPACE_DIR=_deployment("gốc run files area của backend docker", default="<CAI_DATA_DIR>/sandbox"),
    CAI_SANDBOX_AGENTCORE_INTERPRETER_ID=_deployment("id custom interpreter của AgentCore"),
    CAI_SANDBOX_AGENTCORE_REGION=_deployment("region của AgentCore", default="AWS_REGION"),
)
_add(
    "Máy tính của agent",
    CAI_COMPUTER_BROWSER_BACKEND=_deployment("local | ecs | agentcore", default="local"),
    CAI_COMPUTER_DESKTOP_BACKEND=_deployment("local | ecs", default="local"),
    CAI_COMPUTER_CHROMIUM=_deployment("đường dẫn Chromium của backend local; trống = tự tìm"),
    CAI_COMPUTER_EGRESS_PROXY=_deployment("proxy ra Internet của trình duyệt AgentCore"),
    CAI_COMPUTER_RELAY_URL=_deployment("địa chỉ API mà worker gọi để tới máy của người dùng",
                                       default="http://127.0.0.1:8000"),
    CAI_ECS_REGION=_deployment("region của cluster ECS chạy desktop"),
    CAI_ECS_CLUSTER=_deployment("cluster ECS"),
    CAI_ECS_DESKTOP_TASK_DEFINITION=_deployment("task definition của desktop"),
    CAI_ECS_SUBNETS=_deployment("subnet của task desktop, phân cách dấu phẩy"),
    CAI_ECS_SECURITY_GROUPS=_deployment("security group của task desktop, phân cách dấu phẩy"),
    CAI_AGENTCORE_REGION=_deployment("region của AgentCore Browser"),
    CAI_AGENTCORE_BROWSER_ID=_deployment("id AgentCore Browser"),
)
_add(
    "Worker",
    CAI_WORKER_PROCESSES=_deployment("số runner trong một process supervisor (AWS, Railway)", default="1"),
    CAI_WORKER_COUNT=_deployment("số process worker của `npm run dev:all`", default="2 ở local, 1 ở môi trường khác"),
    CAI_WORKER_HEARTBEAT_FILE=_deployment("file heartbeat cho health check của container"),
    CAI_WORKER_METRICS_ENABLED=_deployment("true = metric hàng đợi dạng CloudWatch EMF", default="false"),
)

# --- limit ---

_add(
    "Đăng ký, phiên và tần suất",
    CAI_SIGNUP_DAILY_LIMIT=_limit("20", "org tự đăng ký tối đa mỗi ngày trên cả deployment; 0 = tắt"),
    CAI_SIGNUP_PER_IP_PER_DAY=_limit("3", "org tự đăng ký mỗi ngày theo IP; 0 = tắt"),
    CAI_SIGNIN_START_PER_10_MIN=_limit("30", "lần bắt đầu đăng nhập Google mỗi 10 phút theo IP; 0 = tắt"),
    CAI_SESSION_IDLE_SECONDS=_limit("86400", "phiên hết hạn khi không dùng quá ngần này giây (900–604800)"),
    CAI_ORG_REQUESTS_PER_HOUR=_limit("600", "request mới của một tenant trong 60 phút; 0 = tắt"),
    CAI_WRITES_PER_MINUTE=_limit("120", "mutation mỗi phút của một người trên mỗi instance API; 0 = tắt"),
)
_add(
    "Chi phí và trần của run",
    CAI_FREE_TIER_MONTHLY_CAP_USD=_limit("10", "hạn mức chi tiêu tháng mặc định của mỗi org gốc (USD)"),
    CAI_DISPATCH_MAX_CONCURRENCY=_limit("4", "số assignment dispatch song song mỗi run cha (1–16)"),
    CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER=_limit("3", "việc đang chạy tối đa của một requester trong một hội thoại"),
    CAI_RUN_MAX_MODEL_STEPS=_limit("16", "lượt model tối đa một run (org hạ được ở Cài đặt model)"),
    CAI_RUN_TREE_MAX_MODEL_STEPS=_limit("48", "lượt model tối đa cả cây run"),
    CAI_RUN_MAX_TOKENS=_limit("400000", "token tối đa một run"),
    CAI_RUN_TREE_MAX_TOKENS=_limit("1200000", "token tối đa cả cây run"),
    CAI_RUN_TREE_MAX_SECONDS=_limit("900", "giây chạy tối đa cả cây run (không tính lúc chờ người)"),
    CAI_COMPUTER_RUN_MAX_MODEL_STEPS=_limit("80", "lượt model tối đa một run của agent có tool máy tính"),
    CAI_COMPUTER_RUN_MAX_TOKENS=_limit("2000000", "token tối đa một run của agent có tool máy tính"),
    CAI_AGENT_MAX_MODEL_STEPS_CEILING=_limit("120", "trần `budget.max_model_steps` của agent trong Template"),
    CAI_AGENT_MAX_TOKENS_CEILING=_limit("3000000", "trần `budget.max_tokens` của agent trong Template"),
    CAI_AGENT_MAX_SECONDS_CEILING=_limit("3600", "thời gian tối đa của cây có agent chạy dài"),
)
_add(
    "Connector và file",
    CAI_MCP_MAX_OUTPUT_CHARS_CEILING=_limit("50000", "trần `max_output_chars` của mục danh mục connector"),
    CAI_MCP_MAX_RESPONSE_BYTES_CEILING=_limit("5000000", "trần `max_response_bytes` của mục danh mục connector"),
    CAI_MCP_TIMEOUT_SECONDS_CEILING=_limit("120", "trần `timeout_seconds` của mục danh mục connector"),
    CAI_UPLOAD_MAX_BYTES=_limit("20000000", "byte tối đa một file tải lên (trần cứng 50000000)"),
    CAI_UPLOAD_MAX_FILES_PER_MESSAGE=_limit("5", "file đính kèm tối đa mỗi tin nhắn (tối đa 20)"),
    CAI_BUNDLE_MAX_BYTES=_limit("25000000", "byte tối đa của gói Template tải lên"),
)
_add(
    "Dữ liệu của tổ chức",
    CAI_ORG_EXPORT_RETENTION_DAYS=_limit("7", "số ngày tải được bản xuất dữ liệu (1–30)"),
    CAI_ORG_DELETION_GRACE_DAYS=_limit("14", "số ngày ân hạn trước khi xóa tổ chức (1–30)"),
)
_add(
    "Máy tính của agent",
    CAI_COMPUTER_MAX_SECONDS=_limit("3600", "thời gian sống tối đa một phiên máy tính (300–28800)"),
    CAI_COMPUTER_MAX_SESSIONS=_limit("20", "phiên máy tính cùng lúc trên cả deployment"),
    CAI_COMPUTER_MAX_SESSIONS_PER_ORG=_limit("5", "phiên máy tính cùng lúc của một org"),
    CAI_COMPUTER_MAX_SESSIONS_PER_DEVICE=_limit("3", "phiên cùng lúc trên một máy của người dùng"),
    CAI_COMPUTER_MAX_DEVICES_PER_PERSON=_limit("5", "máy cá nhân tối đa một người nối được (1–50)"),
    CAI_COMPUTER_MAX_PROFILE_BYTES=_limit("104857600", "byte tối đa hồ sơ trình duyệt đã lưu"),
    CAI_COMPUTER_MAX_DOWNLOAD_BYTES=_limit("26214400", "byte tối đa một file tải về"),
    CAI_COMPUTER_MAX_DOWNLOADS=_limit("20", "file tải về tối đa một phiên"),
    CAI_COMPUTER_MAX_UPLOAD_BYTES=_limit("10485760", "byte tối đa một file tải lên trang web"),
    CAI_COMPUTER_MAX_ACTIONS_PER_RUN=_limit("300", "thao tác tối đa một run"),
    CAI_COMPUTER_TRACE_RETENTION_DAYS=_limit("30", "số ngày giữ trace của phiên"),
    CAI_COMPUTER_ALLOWED_PORTS=_limit("80,443", "cổng trình duyệt của agent được mở"),
    CAI_COMPUTER_DENY_DOMAINS=_limit("", "tên miền trình duyệt của agent không được mở, phân cách dấu phẩy"),
)

# --- tuning ---

_add(
    "Tinh chỉnh",
    CAI_PAGE_DEFAULT_LIMIT=_tuning("50"),
    CAI_PAGE_MAX_LIMIT=_tuning("100"),
    CAI_WORKER_POLL_SECONDS=_tuning("1", "nhịp poll hàng đợi của worker"),
    CAI_WORKER_LEASE_SECONDS=_tuning("600", "lease một lượt xử lý; lớn hơn CAI_WORKER_POLL_SECONDS"),
    CAI_WORKER_MAX_ATTEMPTS=_tuning("3"),
    CAI_WORKER_RETRY_BACKOFF_SECONDS=_tuning("30,120,480"),
    CAI_WORKER_HEARTBEAT_MAX_AGE_SECONDS=_tuning("300"),
    CAI_WORKER_STOP_GRACE_SECONDS=_tuning("110"),
    CAI_WORKER_INDEX=_tuning("0", "supervisor đặt cho từng runner con; không đặt tay"),
    CAI_OUTBOX_DISPATCH_BATCH=_tuning("100"),
    CAI_STREAM_HEARTBEAT_SECONDS=_tuning("15"),
    CAI_STREAM_POLL_SECONDS=_tuning("1"),
    CAI_STREAM_MAX_DURATION_SECONDS=_tuning("900"),
    CAI_STREAM_RETENTION_SECONDS=_tuning("86400"),
    CAI_STREAM_BATCH_LIMIT=_tuning("200"),
    CAI_ANSWER_STREAMING=_tuning("", "stream chữ câu trả lời; trống = chỉ bật ở local"),
    CAI_REASONING_SUMMARY=_tuning("", "off | auto | detailed; trống = off ở production, auto ở môi trường khác"),
    CAI_REASONING_SUMMARY_MAX_CHARS=_tuning("8000"),
    CAI_MODEL_TIMEOUT_SECONDS=_tuning("120", "giây im lặng tối đa giữa hai event stream của provider"),
    CAI_MODEL_MAX_OUTPUT_TOKENS=_tuning("25000", "trần token đầu ra (tính cả suy nghĩ); org hạ được"),
    CAI_MODEL_TRANSIENT_MAX_ATTEMPTS=_tuning("3"),
    CAI_MODEL_TRANSIENT_MAX_WAIT_SECONDS=_tuning("60"),
    CAI_MODEL_BACKOFF_SCHEDULE_SECONDS=_tuning("30,30,30"),
    CAI_MODEL_PROTOCOL=_tuning("native", "native | decision"),
    CAI_PROVIDER_KEY_CACHE_SECONDS=_tuning("60"),
    CAI_RUN_TREE_RESERVE_STEPS=_tuning("2"),
    CAI_RUN_TREE_RESERVE_TOKENS=_tuning("50000"),
    CAI_BUDGET_CACHED_INPUT_WEIGHT=_tuning("0.1"),
    CAI_CONTEXT_KEEP_TOOL_RESULTS=_tuning("3"),
    CAI_CONTEXT_CLEAR_TRIGGER_CHARS=_tuning("40000"),
    CAI_CONTEXT_CHILD_EVIDENCE_CHARS=_tuning("800"),
    CAI_CONTEXT_HISTORY_MESSAGES=_tuning("40"),
    CAI_CONTEXT_HISTORY_CHARS=_tuning("40000"),
    CAI_HISTORY_COMPACTION=_tuning("true"),
    CAI_DELEGATION_MAX_DEPTH=_tuning("3"),
    CAI_DEBATE_MAX_ROUNDS=_tuning("5"),
    CAI_MAX_MEMBER_QUESTIONS=_tuning("3"),
    CAI_HANDED_TASKS_LIMIT=_tuning("10"),
    CAI_TASK_MESSAGES_PER_RUN=_tuning("10"),
    CAI_TEMPLATE_SKILL_MAX_TOKENS=_tuning("2000"),
    CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS=_tuning("12000"),
    CAI_TEMPLATE_SKILL_FILE_MAX_BYTES=_tuning("1000000"),
    CAI_TEMPLATE_SKILL_MAX_BYTES=_tuning("5000000"),
    CAI_TEMPLATE_SHARED_INSTRUCTIONS_MAX_TOKENS=_tuning("2000"),
    CAI_NOTIFY_MAX_PER_RUN=_tuning("3"),
    CAI_NOTIFY_PUSH_DELAY_SECONDS=_tuning("180"),
    CAI_NOTIFY_EMAIL_DELAY_SECONDS=_tuning("900"),
    CAI_NOTIFY_INTERVAL_SECONDS=_tuning("15"),
    CAI_MCP_TIMEOUT_SECONDS=_tuning("20"),
    CAI_MCP_MAX_RESPONSE_BYTES=_tuning("1000000"),
    CAI_MCP_MAX_OUTPUT_CHARS=_tuning("8000"),
    CAI_UPLOAD_TABLE_PREVIEW_ROWS=_tuning("5"),
    CAI_DOCUMENT_TEXT_TIMEOUT_SECONDS=_tuning("30"),
    CAI_DOCUMENT_TEXT_CONCURRENCY=_tuning("2"),
    CAI_SANDBOX_CPU=_tuning("1.0"),
    CAI_SANDBOX_MEMORY_MB=_tuning("1024"),
    CAI_SANDBOX_EXEC_TIMEOUT_SECONDS=_tuning("120"),
    CAI_SANDBOX_MAX_OUTPUT_CHARS=_tuning("20000"),
    CAI_SANDBOX_IDLE_TTL_SECONDS=_tuning("1200"),
    CAI_SANDBOX_MAX_FILE_BYTES=_tuning("5000000"),
    CAI_SANDBOX_MAX_FILES_PER_RUN=_tuning("20"),
    CAI_SANDBOX_FILE_RETENTION_HOURS=_tuning("0"),
    CAI_SANDBOX_AGENTCORE_SESSION_TIMEOUT_SECONDS=_tuning("3600"),
    CAI_COMPUTER_IDLE_SECONDS=_tuning("600"),
    CAI_COMPUTER_HOLD_SECONDS=_tuning("1800"),
    CAI_COMPUTER_VIEWPORT=_tuning("1280x800"),
    CAI_MEMORY_MAX_FILE_CHARS=_tuning("65536"),
    CAI_MEMORY_MAX_TOTAL_CHARS=_tuning("1048576"),
    CAI_MEMORY_INDEX_MAX_LINES=_tuning("200"),
    CAI_MEMORY_INDEX_MAX_CHARS=_tuning("25600"),
    CAI_MEMORY_VIEW_MAX_CHARS=_tuning("16000"),
    LANGSMITH_TRACING=_tuning("false", "API và worker luôn ép false (cAI tự phát span)"),
    LANGSMITH_TRACING_V2=_tuning("false", "API và worker luôn ép false"),
)

# --- test ---

_add(
    "Test",
    CAI_MODEL_PROVIDER=_test("`scripted` = model giả lập đọc kịch bản (chỉ CAI_ENV=test)"),
    CAI_MODEL_SCRIPT=_test("file hoặc thư mục kịch bản của model scripted"),
    CAI_SCRIPTED_APPROVAL_REVIEWER=_test("`rules` = bộ duyệt giả của model scripted"),
    CAI_GOOGLE_SIGNIN_FAKE_URL=_test("Google giả cho đăng nhập (E2E)"),
    CAI_COMPUTER_ALLOW_LOOPBACK=_test("trình duyệt của agent vào được loopback (chỉ local/test)"),
    CAI_PEOPLE_FILE=_test("people file của `npm run template:seed`"),
    CAI_TEMPLATE_CATALOG_DIRS=_test("thư mục Template thêm vào thư viện (chỉ CAI_ENV=test), phân cách theo hệ điều hành"),
    MCP_SERVICEDESK_URL=_test("URL fixture MCP server của Template fixture `_sample_b`"),
    CAI_E2E_API_PORT=_test("cổng API của stack E2E/eval"),
    CAI_E2E_COMPUTER_SITE_PORT=_test("cổng site fixture của máy tính"),
    CAI_E2E_DATABASE_URL=_test("database của E2E"),
    CAI_E2E_GOOGLE_MARKETING_PORT=_test("cổng server Google marketing giả"),
    CAI_E2E_GOOGLE_PORT=_test("cổng server Google giả"),
    CAI_E2E_LIVE_MODELS=_test("1 = eval dùng model thật"),
    CAI_E2E_MCP_PORT=_test("cổng fixture MCP"),
    CAI_E2E_META_PORT=_test("cổng server Meta giả"),
    CAI_E2E_MODEL_SCRIPT=_test("thư mục kịch bản model của stack"),
    CAI_E2E_PROVIDER_PORT=_test("cổng provider giả"),
    CAI_E2E_SIGNIN_PORT=_test("cổng Google giả cho đăng nhập"),
    CAI_E2E_STATE_DIR=_test("thư mục log và trạng thái của stack"),
    CAI_E2E_TIKTOK_PORT=_test("cổng server TikTok giả"),
    CAI_E2E_WEB_MCP_PORT=_test("cổng server web giả"),
    CAI_EVAL_DATABASE_URL=_test("database của eval"),
    CAI_EVAL_JSON=_test("file kết quả của eval lịch sử dài"),
    CAI_FIXTURE_CHAT_API_KEY=_test("khóa API khi ghi fixture provider"),
    CAI_FIXTURE_CHAT_BASE_URL=_test("endpoint khi ghi fixture provider"),
    CAI_FIXTURE_CHAT_MODEL=_test("model khi ghi fixture provider"),
)

# --- legacy ---

_add(
    "Legacy",
    CAI_TELEGRAM_BOT_TOKEN=_legacy("Telegram gateway (Spec 027), tháo khỏi app"),
    CAI_TELEGRAM_DEFAULT_AGENT_ID=_legacy("Telegram gateway"),
    CAI_TELEGRAM_EDIT_INTERVAL_SECONDS=_legacy("Telegram gateway"),
    CAI_TELEGRAM_POLL_TIMEOUT_SECONDS=_legacy("Telegram gateway"),
    CAI_TELEGRAM_SERVICE_PRINCIPAL=_legacy("Telegram gateway"),
    CAI_API_BASE_URL=_legacy("Telegram gateway"),
    CAI_WEB_BASE_URL=_legacy("Telegram gateway"),
    CAI_IDENTITY_LINK_CODE_TTL_SECONDS=_legacy("liên kết tài khoản Telegram"),
    CAI_LEGACY_KNOWLEDGE_ENABLED=_legacy(
        "true = bật lại runtime corpus cũ cho fixture/showcase tổng hợp; chỉ local/test/demo (Spec 180)"),
    CAI_RETRIEVAL_MODE=_legacy("kho tri thức (Spec 176)"),
    CAI_RETRIEVAL_CANDIDATES=_legacy("kho tri thức"),
    CAI_RETRIEVAL_RRF_K=_legacy("kho tri thức"),
    CAI_RERANK_ENABLED=_legacy("kho tri thức"),
    CAI_RERANK_MODEL=_legacy("kho tri thức"),
    CAI_RERANK_CANDIDATES=_legacy("kho tri thức"),
    CAI_RERANK_TIMEOUT_SECONDS=_legacy("kho tri thức"),
    CAI_RERANK_MIN_SCORE=_legacy("kho tri thức"),
    CAI_OUTLINE_MAX_SECTIONS_PER_CALL=_legacy("kho tri thức"),
    CAI_CORPUS_AUTOLOAD_SECONDS=_legacy("kho tri thức"),
    CAI_TEMPLATE_FULL_CONTEXT_MAX_TOKENS=_legacy("kho tri thức"),
    CAI_GOOGLE_CLIENT_ID=_legacy("nguồn Google Drive cũ của kho tri thức (ADR 008)"),
    CAI_GOOGLE_CLIENT_SECRET=_legacy("nguồn Google Drive cũ của kho tri thức"),
    CAI_GOOGLE_INGESTION_REFRESH_TOKEN=_legacy("nguồn Google Drive cũ của kho tri thức"),
)

ORG_SETTINGS = "Cài đặt › Tổ chức"
_WEB_CONSTANT = "hằng số trong apps/web/src/api/runtimeConfig.ts"

# Biến code thôi đọc → chỗ thay thế.
REMOVED: dict[str, str] = {
    "CAI_MEETING_TIMEZONE": f"{ORG_SETTINGS} (Múi giờ)",
    "CAI_MEETING_WORKDAY_START": f"{ORG_SETTINGS} (Giờ làm việc)",
    "CAI_MEETING_WORKDAY_END": f"{ORG_SETTINGS} (Giờ làm việc)",
    "CAI_MEETING_WORKDAYS": f"{ORG_SETTINGS} (Ngày làm việc)",
    "CAI_APPROVAL_TTL_HOURS": f"{ORG_SETTINGS} (Hạn duyệt)",
    "CAI_ORG_ID": "worker luôn phục vụ mọi tổ chức",
    "CAI_DEV_SEED": "`npm run dev:all` chỉ tạo org trống `org-new` (Spec 178)",
    "VITE_CAI_POLL_INTERVAL_MS": _WEB_CONSTANT,
    "VITE_CAI_POLL_MAX_ATTEMPTS": _WEB_CONSTANT,
    "VITE_CAI_STREAM_RECONNECT_BASE_MS": _WEB_CONSTANT,
    "VITE_CAI_STREAM_RECONNECT_MAX_MS": _WEB_CONSTANT,
    "VITE_CAI_STREAM_RECONNECT_ATTEMPTS": _WEB_CONSTANT,
    "VITE_CAI_STREAM_IDLE_TIMEOUT_MS": _WEB_CONSTANT,
}


def default_of(name: str) -> str | None:
    var = ENV_VARS.get(name)
    return var.default if var is not None else None


def warn_removed(environ: Mapping[str, str] | None = None, *, logger: logging.Logger | None = None) -> list[str]:
    """Một cảnh báo cho mỗi biến `REMOVED` còn đặt (giá trị bị bỏ qua); không từ chối khởi động. Trả tên các biến đó."""
    source = os.environ if environ is None else environ
    found = sorted(name for name in REMOVED if source.get(name, "").strip())
    log = logger or logging.getLogger("cai.config")
    for name in found:
        log.warning("%s không còn được đọc (giá trị bị bỏ qua); thay bằng: %s", name, REMOVED[name])
    return found
