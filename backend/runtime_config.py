"""Đọc thông số vận hành từ environment; uv nạp .env, không tự đọc secret ở đây.

Tên biến, loại và mặc định nằm ở `env_registry` (Spec 177); thiết lập của tổ chức (múi giờ, giờ làm việc, hạn duyệt) đọc
từ `org_settings` qua nguồn API/worker gắn lúc khởi động (`use_org_settings`), không từ env."""

import logging
import math
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from urllib.parse import quote, urlsplit

from env_registry import default_of

logger = logging.getLogger("cai.config")


class ConfigurationError(RuntimeError):
    pass


def public_preview_demo_enabled() -> bool:
    return os.environ.get("CAI_ENV") == "demo" and os.environ.get("CAI_PREVIEW_PUBLIC_DEMO") == "1"


def positive_number(name: str, *, integer: bool = False, default: str | None = None):
    """Số dương hữu hạn từ env; không truyền `default` thì lấy mặc định của registry (Spec 177 §2)."""
    raw = os.environ.get(name, default if default is not None else default_of(name))
    if raw is None:
        raise ConfigurationError(f"Chưa đặt {name}; xem docs/deployment/environment.md")
    try:
        value = int(raw) if integer else float(raw)
        if not math.isfinite(value) or value <= 0:
            raise ValueError
    except (ValueError, TypeError, OverflowError):
        # Không echo giá trị environment vào lỗi/log.
        raise ConfigurationError(f"{name} phải là số {'nguyên ' if integer else ''}dương hữu hạn") from None
    return value


def page_limits() -> tuple[int, int]:
    default = positive_number("CAI_PAGE_DEFAULT_LIMIT", integer=True, default="50")
    maximum = positive_number("CAI_PAGE_MAX_LIMIT", integer=True, default="100")
    if default > maximum:
        raise ConfigurationError("CAI_PAGE_DEFAULT_LIMIT không được vượt CAI_PAGE_MAX_LIMIT")
    return default, maximum


ENVIRONMENT_ENV = "CAI_ENV"
# `test` chỉ dùng cho pytest/E2E. `demo`: deployment dùng thử có đăng nhập demo (X-Dev-User), BẮT BUỘC đặt sau access
# gate (Cloudflare Access / basic auth). `production` chặn đăng nhập demo. Sửa cấu hình (agent, role, Template, connector,
# space, thiết lập model) chạy ở mọi môi trường, chỉ theo quyền của role và có audit (Spec 112 §3.8).
ENVIRONMENTS = ("local", "test", "demo", "production")
# Môi trường được bật nhận diện tạm (demo login).
DEMO_FEATURE_ENVIRONMENTS = frozenset({"local", "test", "demo"})
LEGACY_KNOWLEDGE_ENABLED_ENV = "CAI_LEGACY_KNOWLEDGE_ENABLED"


def deployment_environment() -> str:
    """`CAI_ENV` bắt buộc cho API và worker; không có mặc định để môi trường thật không vô tình
    chạy như local (nhận diện tạm `X-Dev-User`)."""
    value = os.environ.get(ENVIRONMENT_ENV)
    if not value:
        raise ConfigurationError(f"Chưa đặt {ENVIRONMENT_ENV} ({' | '.join(ENVIRONMENTS)}); xem .env.example")
    if value not in ENVIRONMENTS:
        raise ConfigurationError(f"{ENVIRONMENT_ENV} phải là một trong: {', '.join(ENVIRONMENTS)}")
    return value


def legacy_knowledge_enabled() -> bool:
    """Opt-in kho tri thức cũ cho fixture/showcase tổng hợp; production giữ quyết định Spec 176."""
    if not _flag(LEGACY_KNOWLEDGE_ENABLED_ENV):
        return False
    if deployment_environment() not in DEMO_FEATURE_ENVIRONMENTS:
        raise ConfigurationError(
            f"{LEGACY_KNOWLEDGE_ENABLED_ENV}=true chỉ dùng ở CAI_ENV local/test/demo")
    return True


# Spec 167 §4: bộ duyệt giả cho model scripted (E2E, local) — duyệt theo quy tắc Tự cho phép đã khớp phạm vi, không phán
# đoán nội dung. Chỉ nhận ở `local`/`test`; không đặt = không có bộ duyệt khi model là scripted (như trước).
SCRIPTED_APPROVAL_REVIEWER_ENV = "CAI_SCRIPTED_APPROVAL_REVIEWER"


def scripted_approval_reviewer() -> bool:
    value = os.environ.get(SCRIPTED_APPROVAL_REVIEWER_ENV, "").strip()
    if not value:
        return False
    if value != "rules":
        raise ConfigurationError(f"{SCRIPTED_APPROVAL_REVIEWER_ENV} chỉ nhận 'rules'")
    if deployment_environment() not in {"local", "test"}:
        raise ConfigurationError(f"{SCRIPTED_APPROVAL_REVIEWER_ENV} chỉ dùng ở CAI_ENV local/test")
    return True


# --- Tracing (Spec 013 §4 chỗ nối; Spec 038 LangSmith) ---

TRACING_ENABLED_ENV = "CAI_TRACING_ENABLED"
TRACE_URL_TEMPLATE_ENV = "CAI_TRACE_URL_TEMPLATE"
TRACE_ID_PLACEHOLDER = "{trace_id}"
TRACING_HIDE_INPUTS_ENV = "CAI_TRACING_HIDE_INPUTS"
TRACING_HIDE_OUTPUTS_ENV = "CAI_TRACING_HIDE_OUTPUTS"
# Tên biến chuẩn của LangSmith (https://docs.langchain.com/langsmith/trace-with-langgraph); cAI đọc và validate.
LANGSMITH_API_KEY_ENV = "LANGSMITH_API_KEY"
LANGSMITH_ENDPOINT_ENV = "LANGSMITH_ENDPOINT"
LANGSMITH_PROJECT_ENV = "LANGSMITH_PROJECT"
LANGSMITH_WORKSPACE_ID_ENV = "LANGSMITH_WORKSPACE_ID"
# Region US (Project Lead chọn cho PoC/demo, Spec 038). EU: https://eu.api.smith.langchain.com.
DEFAULT_LANGSMITH_ENDPOINT = "https://api.smith.langchain.com"
# Spec 038: chỉ bật được ở môi trường PoC/demo; `production` chờ chính sách dữ liệu riêng.
TRACING_ENVIRONMENTS = frozenset({"local", "test", "demo"})
# Biến môi trường tự bật tracing của LangChain/LangSmith. Luôn ép `false` (kể cả khi cAI bật tracing): tracing tự
# động của LangGraph tạo trace riêng cho mỗi lượt invoke (id ngẫu nhiên, không nối được cây run qua process/lượt chờ
# người), gửi nguyên state graph và đi qua client toàn cục không có lớp che secret của cAI. cAI tự phát span (Spec 038).
EXTERNAL_TRACING_ENVS = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")


def _flag(name: str) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if raw in {"", "false", "0"}:
        return False
    if raw in {"true", "1"}:
        return True
    raise ConfigurationError(f"{name} phải là true hoặc false")


def tracing_enabled() -> bool:
    """`CAI_TRACING_ENABLED` (mặc định `false` = không gửi gì ra ngoài). `true` chỉ nhận ở `CAI_ENV`
    local/test/demo (Spec 038); `production` từ chối khởi động cho tới khi có chính sách dữ liệu."""
    if not _flag(TRACING_ENABLED_ENV):
        return False
    if deployment_environment() not in TRACING_ENVIRONMENTS:
        raise ConfigurationError(
            f"{TRACING_ENABLED_ENV}=true chưa được phép ở CAI_ENV=production: gửi trace ra ngoài cần chính sách dữ liệu")
    return True


@dataclass(frozen=True)
class TracingSettings:
    """Cấu hình gửi trace lên LangSmith (Spec 038). `api_key` là secret: không log, không đưa vào lỗi."""

    api_key: str = field(repr=False)
    endpoint: str
    project: str
    workspace_id: str | None
    hide_inputs: bool
    hide_outputs: bool
    environment: str


def tracing_settings() -> TracingSettings | None:
    """None khi tracing tắt. Bật mà thiếu `LANGSMITH_API_KEY` hoặc endpoint/project sai thì API/worker từ chối khởi
    động. Project mặc định `cai-<CAI_ENV>`, endpoint mặc định LangSmith US."""
    if not tracing_enabled():
        return None
    api_key = os.environ.get(LANGSMITH_API_KEY_ENV, "").strip()
    if not api_key:
        raise ConfigurationError(f"{TRACING_ENABLED_ENV}=true cần {LANGSMITH_API_KEY_ENV} (xem .env.example)")
    endpoint = os.environ.get(LANGSMITH_ENDPOINT_ENV, "").strip() or DEFAULT_LANGSMITH_ENDPOINT
    parts = urlsplit(endpoint)
    if parts.scheme != "https" or not parts.netloc:
        # Không echo giá trị environment vào lỗi/log.
        raise ConfigurationError(f"{LANGSMITH_ENDPOINT_ENV} phải là URL https")
    environment = deployment_environment()
    project = os.environ.get(LANGSMITH_PROJECT_ENV, "").strip() or f"cai-{environment}"
    if len(project) > 200:
        raise ConfigurationError(f"{LANGSMITH_PROJECT_ENV} không được dài quá 200 ký tự")
    workspace = os.environ.get(LANGSMITH_WORKSPACE_ID_ENV, "").strip() or None
    return TracingSettings(api_key=api_key, endpoint=endpoint.rstrip("/"), project=project, workspace_id=workspace,
                           hide_inputs=_flag(TRACING_HIDE_INPUTS_ENV), hide_outputs=_flag(TRACING_HIDE_OUTPUTS_ENV),
                           environment=environment)


def trace_url_template() -> str | None:
    """`CAI_TRACE_URL_TEMPLATE` (mặc định rỗng): URL http(s) chứa `{trace_id}`; rỗng = không có link trace."""
    raw = os.environ.get(TRACE_URL_TEMPLATE_ENV, "").strip()
    if not raw:
        return None
    parts = urlsplit(raw.replace(TRACE_ID_PLACEHOLDER, "trace"))
    if parts.scheme not in {"http", "https"} or not parts.netloc or TRACE_ID_PLACEHOLDER not in raw:
        # Không echo giá trị environment vào lỗi/log.
        raise ConfigurationError(f"{TRACE_URL_TEMPLATE_ENV} phải là URL http(s) chứa {TRACE_ID_PLACEHOLDER}")
    return raw


def trace_url(trace_id: str) -> str | None:
    """Link "Mở trace" của một run; None khi chưa cấu hình template. `trace_id` là id của run trong hệ tracing
    (`observability.ids.trace_id_for`, Spec 038)."""
    template = trace_url_template()
    return None if template is None else template.replace(TRACE_ID_PLACEHOLDER, quote(trace_id, safe=""))


def apply_tracing_policy() -> None:
    """Gọi lúc API/worker khởi động: validate cấu hình tracing (Spec 038) và tắt tracing tự động của LangSmith."""
    tracing_settings()
    trace_url_template()
    for name in EXTERNAL_TRACING_ENVS:
        os.environ[name] = "false"


# --- Stream câu trả lời thật (Spec 021) ---

ANSWER_STREAMING_ENV = "CAI_ANSWER_STREAMING"


def answer_streaming_enabled() -> bool:
    """`CAI_ANSWER_STREAMING` (`true`/`false`): stream chữ câu trả lời cuối của run gốc qua SSE `message.delta`.

    Không đặt: bật ở `CAI_ENV=local`, tắt ở môi trường khác (bật tường minh khi cần). Giá trị lạ thì API và
    worker từ chối khởi động. API và worker phải cùng giá trị: worker phát, API nghe và đẩy cho FE.
    """
    raw = os.environ.get(ANSWER_STREAMING_ENV, "").strip().lower()
    if raw in {"true", "1"}:
        return True
    if raw in {"false", "0"}:
        return False
    if raw:
        raise ConfigurationError(f"{ANSWER_STREAMING_ENV} phải là true hoặc false")
    return deployment_environment() == "local"


# --- Tóm tắt hội thoại (Spec 055 §7) ---

HISTORY_COMPACTION_ENV = "CAI_HISTORY_COMPACTION"


def history_compaction_enabled() -> bool:
    """`CAI_HISTORY_COMPACTION` (`true`/`false`, mặc định `true`): history theo ngân sách token + tóm tắt hội thoại
    (ngưỡng mềm/cứng của org trên cửa sổ context của model). Bật thì trần `CAI_CONTEXT_HISTORY_MESSAGES`/`_CHARS` không
    áp (không bao giờ cắt lượt cũ); tắt thì history theo hai trần đó như Spec 050 §8. Giá trị lạ thì worker từ chối
    khởi động."""
    raw = os.environ.get(HISTORY_COMPACTION_ENV, "").strip().lower()
    if raw in {"", "true", "1"}:
        return True
    if raw in {"false", "0"}:
        return False
    raise ConfigurationError(f"{HISTORY_COMPACTION_ENV} phải là true hoặc false")


# --- Budget lượt model (Spec 015 §2); runner và trang Cài đặt (Spec 033, trần của org) dùng chung ---

DEFAULT_RUN_TREE_MAX_MODEL_STEPS = 48


def run_budgets_from_env() -> tuple[int, int]:
    """`CAI_RUN_MAX_MODEL_STEPS` (mặc định 16, theo run) và `CAI_RUN_TREE_MAX_MODEL_STEPS` (mặc định 48,
    cho cả cây run, Spec 015 §2). Budget cây không nhỏ hơn budget một run: run gốc phải chạy được hết
    budget của chính nó."""
    per_run = positive_number("CAI_RUN_MAX_MODEL_STEPS", integer=True, default="16")
    per_tree = positive_number("CAI_RUN_TREE_MAX_MODEL_STEPS", integer=True,
                               default=str(DEFAULT_RUN_TREE_MAX_MODEL_STEPS))
    if per_tree < per_run:
        raise ConfigurationError("CAI_RUN_TREE_MAX_MODEL_STEPS không được nhỏ hơn CAI_RUN_MAX_MODEL_STEPS")
    return per_run, per_tree


# --- Budget token, thời gian và phần dự trữ cho run gốc (Spec 036) ---

# Giá trị khởi điểm bảo thủ khi chưa có số liệu: ~3 lần một run nặng đo được ở môi trường local. Operator thay bằng
# số gợi ý của `npm run usage:report` (Spec 036 §4).
DEFAULT_RUN_MAX_TOKENS = 400_000
DEFAULT_RUN_TREE_MAX_TOKENS = 1_200_000
DEFAULT_RUN_TREE_MAX_SECONDS = 900
DEFAULT_RUN_TREE_RESERVE_STEPS = 2
DEFAULT_RUN_TREE_RESERVE_TOKENS = 50_000


def token_time_budgets_from_env() -> tuple[int, int, int]:
    """`CAI_RUN_MAX_TOKENS` (token vào + ra của một run), `CAI_RUN_TREE_MAX_TOKENS` (cả cây run) và
    `CAI_RUN_TREE_MAX_SECONDS` (thời gian chạy của cả cây, không tính lúc chờ người). Budget cây không nhỏ hơn
    budget một run, như budget lượt model."""
    per_run = positive_number("CAI_RUN_MAX_TOKENS", integer=True, default=str(DEFAULT_RUN_MAX_TOKENS))
    per_tree = positive_number("CAI_RUN_TREE_MAX_TOKENS", integer=True, default=str(DEFAULT_RUN_TREE_MAX_TOKENS))
    seconds = positive_number("CAI_RUN_TREE_MAX_SECONDS", integer=True, default=str(DEFAULT_RUN_TREE_MAX_SECONDS))
    if per_tree < per_run:
        raise ConfigurationError("CAI_RUN_TREE_MAX_TOKENS không được nhỏ hơn CAI_RUN_MAX_TOKENS")
    return per_run, per_tree, seconds


def tree_reserve_from_env() -> tuple[int, int]:
    """`CAI_RUN_TREE_RESERVE_STEPS` / `CAI_RUN_TREE_RESERVE_TOKENS`: phần budget cây chỉ run gốc được dùng, để run gốc
    luôn còn lượt tổng hợp kết quả của các run con. 0 = không dự trữ. Phải nhỏ hơn budget cây tương ứng."""
    steps = _non_negative_int("CAI_RUN_TREE_RESERVE_STEPS", DEFAULT_RUN_TREE_RESERVE_STEPS)
    tokens = _non_negative_int("CAI_RUN_TREE_RESERVE_TOKENS", DEFAULT_RUN_TREE_RESERVE_TOKENS)
    _, tree_steps = run_budgets_from_env()
    _, tree_tokens, _ = token_time_budgets_from_env()
    if steps >= tree_steps:
        raise ConfigurationError("CAI_RUN_TREE_RESERVE_STEPS phải nhỏ hơn CAI_RUN_TREE_MAX_MODEL_STEPS")
    if tokens >= tree_tokens:
        raise ConfigurationError("CAI_RUN_TREE_RESERVE_TOKENS phải nhỏ hơn CAI_RUN_TREE_MAX_TOKENS")
    return steps, tokens


# --- Trần riêng của agent và agent dùng máy tính (Spec 170 §13) ---

# Mỗi thao tác trên trình duyệt/desktop thường là một lượt model, nên trần chung (16 lượt) dừng agent sau ~16 thao tác dù
# Spec 172 cho 300 thao tác mỗi run. Mặc định máy tính đủ cho việc nhiều trang (mở, đọc, điền vài form, gửi: 20–60 lượt);
# trần platform cho phép Template nâng tới ~2,5 thao tác mỗi lượt của 300 thao tác. Token theo ~25k vào mỗi lượt (cây trang
# rút gọn + ảnh chụp, phần lớn đã cache); thời gian theo ~15–30 giây mỗi lượt (model + thao tác + mở máy).
DEFAULT_AGENT_MAX_MODEL_STEPS_CEILING = 120
DEFAULT_AGENT_MAX_TOKENS_CEILING = 3_000_000
DEFAULT_AGENT_MAX_SECONDS_CEILING = 3600
DEFAULT_COMPUTER_RUN_MAX_MODEL_STEPS = 80
DEFAULT_COMPUTER_RUN_MAX_TOKENS = 2_000_000


@dataclass(frozen=True)
class AgentLimitCeilings:
    """Trần platform cho `budget` của agent và trần một run mặc định của agent có tool máy tính (Spec 170 §13)."""

    steps: int = DEFAULT_AGENT_MAX_MODEL_STEPS_CEILING
    tokens: int = DEFAULT_AGENT_MAX_TOKENS_CEILING
    seconds: int = DEFAULT_AGENT_MAX_SECONDS_CEILING
    computer_steps: int = DEFAULT_COMPUTER_RUN_MAX_MODEL_STEPS
    computer_tokens: int = DEFAULT_COMPUTER_RUN_MAX_TOKENS


def agent_limit_ceilings_from_env() -> AgentLimitCeilings:
    """`CAI_AGENT_MAX_MODEL_STEPS_CEILING` / `CAI_AGENT_MAX_TOKENS_CEILING`: `budget` của agent trong Template nâng hoặc hạ
    trần một run tới tối đa mức này; `CAI_AGENT_MAX_SECONDS_CEILING`: thời gian cây tối đa khi cây có agent như vậy.
    `CAI_COMPUTER_RUN_MAX_MODEL_STEPS` / `CAI_COMPUTER_RUN_MAX_TOKENS`: trần một run của agent có tool `browser` hoặc
    `computer` mà không khai `budget`. Trần platform không nhỏ hơn trần chung; mặc định máy tính không vượt trần platform."""
    run_steps, _ = run_budgets_from_env()
    run_tokens, _, tree_seconds = token_time_budgets_from_env()
    limits = AgentLimitCeilings(
        steps=positive_number("CAI_AGENT_MAX_MODEL_STEPS_CEILING", integer=True,
                              default=str(DEFAULT_AGENT_MAX_MODEL_STEPS_CEILING)),
        tokens=positive_number("CAI_AGENT_MAX_TOKENS_CEILING", integer=True, default=str(DEFAULT_AGENT_MAX_TOKENS_CEILING)),
        seconds=positive_number("CAI_AGENT_MAX_SECONDS_CEILING", integer=True,
                                default=str(DEFAULT_AGENT_MAX_SECONDS_CEILING)),
        computer_steps=positive_number("CAI_COMPUTER_RUN_MAX_MODEL_STEPS", integer=True,
                                       default=str(DEFAULT_COMPUTER_RUN_MAX_MODEL_STEPS)),
        computer_tokens=positive_number("CAI_COMPUTER_RUN_MAX_TOKENS", integer=True,
                                        default=str(DEFAULT_COMPUTER_RUN_MAX_TOKENS)))
    for ceiling, shared, names in ((limits.steps, run_steps, "CAI_AGENT_MAX_MODEL_STEPS_CEILING/CAI_RUN_MAX_MODEL_STEPS"),
                                   (limits.tokens, run_tokens, "CAI_AGENT_MAX_TOKENS_CEILING/CAI_RUN_MAX_TOKENS"),
                                   (limits.seconds, tree_seconds,
                                    "CAI_AGENT_MAX_SECONDS_CEILING/CAI_RUN_TREE_MAX_SECONDS")):
        if ceiling < shared:
            first, second = names.split("/")
            raise ConfigurationError(f"{first} không được nhỏ hơn {second}")
    if limits.computer_steps > limits.steps:
        raise ConfigurationError("CAI_COMPUTER_RUN_MAX_MODEL_STEPS không được vượt CAI_AGENT_MAX_MODEL_STEPS_CEILING")
    if limits.computer_tokens > limits.tokens:
        raise ConfigurationError("CAI_COMPUTER_RUN_MAX_TOKENS không được vượt CAI_AGENT_MAX_TOKENS_CEILING")
    return limits


# --- Context gọn và trọng số token cache (Spec 041) ---

# Giá đọc cache / giá token vào thường của model trong `configs/models.json` (GPT-5.6: 0,1×, tài liệu prompt caching
# của OpenAI). Operator đổi khi đổi model/bảng giá.
DEFAULT_BUDGET_CACHED_INPUT_WEIGHT = 0.1
DEFAULT_CONTEXT_KEEP_TOOL_RESULTS = 3
DEFAULT_CONTEXT_CHILD_EVIDENCE_CHARS = 800
DEFAULT_CONTEXT_CLEAR_TRIGGER_CHARS = 40_000
CONTEXT_CLEAR_TRIGGER_CHARS_CEILING = 1_000_000
CONTEXT_KEEP_TOOL_RESULTS_CEILING = 50
CONTEXT_CHILD_EVIDENCE_CHARS_CEILING = 20_000


def cached_input_weight() -> float:
    """`CAI_BUDGET_CACHED_INPUT_WEIGHT` (0..1, mặc định 0.1): token vào đọc từ prompt cache tính vào ngân sách token với
    trọng số này (1 = như token thường, Spec 036)."""
    name = "CAI_BUDGET_CACHED_INPUT_WEIGHT"
    raw = os.environ.get(name, str(DEFAULT_BUDGET_CACHED_INPUT_WEIGHT)).strip()
    try:
        value = float(raw)
        if not math.isfinite(value) or not 0 <= value <= 1:
            raise ValueError
    except ValueError:
        raise ConfigurationError(f"{name} phải là số trong [0, 1]") from None
    return value


def context_policy_from_env() -> tuple[int, int, int]:
    """`CAI_CONTEXT_KEEP_TOOL_RESULTS` (1..50, mặc định 3): số kết quả tool gần nhất của run luôn giữ nguyên trong
    context; cũ hơn thành dòng tóm tắt. `CAI_CONTEXT_CHILD_EVIDENCE_CHARS` (0..20000, mặc định 800): trần ký tự trích mỗi
    evidence của nguồn run con đã cite trong context run cha (0 = chỉ nguồn). `CAI_CONTEXT_CLEAR_TRIGGER_CHARS`
    (0..1000000, mặc định 40000): chỉ lược kết quả tool cũ khi tổng ký tự kết quả còn nguyên vượt ngưỡng (0 = mọi lượt)."""
    keep = _bounded_int("CAI_CONTEXT_KEEP_TOOL_RESULTS", DEFAULT_CONTEXT_KEEP_TOOL_RESULTS,
                        CONTEXT_KEEP_TOOL_RESULTS_CEILING)
    chars = _non_negative_int("CAI_CONTEXT_CHILD_EVIDENCE_CHARS", DEFAULT_CONTEXT_CHILD_EVIDENCE_CHARS)
    if chars > CONTEXT_CHILD_EVIDENCE_CHARS_CEILING:
        raise ConfigurationError(f"CAI_CONTEXT_CHILD_EVIDENCE_CHARS không được vượt {CONTEXT_CHILD_EVIDENCE_CHARS_CEILING}")
    trigger = _non_negative_int("CAI_CONTEXT_CLEAR_TRIGGER_CHARS", DEFAULT_CONTEXT_CLEAR_TRIGGER_CHARS)
    if trigger > CONTEXT_CLEAR_TRIGGER_CHARS_CEILING:
        raise ConfigurationError(f"CAI_CONTEXT_CLEAR_TRIGGER_CHARS không được vượt {CONTEXT_CLEAR_TRIGGER_CHARS_CEILING}")
    return keep, chars, trigger


def _non_negative_int(name: str, default: int) -> int:
    raw = os.environ.get(name, str(default)).strip()
    try:
        value = int(raw)
        if value < 0:
            raise ValueError
    except ValueError:
        raise ConfigurationError(f"{name} phải là số nguyên không âm") from None
    return value


# --- Giao thức quyết định của model (Spec 043) ---

MODEL_PROTOCOL_ENV = "CAI_MODEL_PROTOCOL"
MODEL_PROTOCOLS = ("decision", "native")
DEFAULT_MODEL_PROTOCOL = "native"


def model_protocol() -> str:
    """`CAI_MODEL_PROTOCOL` (`decision` | `native`, mặc định `native`): `native` = function calling gốc (Spec 043, mỗi
    tool/hành động là một function strict, tool gọi song song được); `decision` = một envelope structured output mỗi
    lượt. Run mới pin giá trị lúc tạo (snapshot); run đang chạy giữ protocol đã pin. Giá trị lạ thì worker từ chối khởi
    động."""
    raw = os.environ.get(MODEL_PROTOCOL_ENV, "").strip().lower() or DEFAULT_MODEL_PROTOCOL
    if raw not in MODEL_PROTOCOLS:
        raise ConfigurationError(f"{MODEL_PROTOCOL_ENV} phải là một trong: {', '.join(MODEL_PROTOCOLS)}")
    return raw


# --- Lỗi tạm thời của provider model (Spec 051) ---

MODEL_TRANSIENT_MAX_ATTEMPTS_ENV = "CAI_MODEL_TRANSIENT_MAX_ATTEMPTS"
MODEL_TRANSIENT_MAX_WAIT_ENV = "CAI_MODEL_TRANSIENT_MAX_WAIT_SECONDS"
MODEL_BACKOFF_SCHEDULE_ENV = "CAI_MODEL_BACKOFF_SCHEDULE_SECONDS"
MODEL_TPM_LIMITS_ENV = "CAI_MODEL_TPM_LIMITS"
# Project Lead chốt 03/10/2026: 3 lần gọi mỗi lượt (tính cả lần đầu), tổng chờ trong lượt 60 giây, lịch chờ ngoài lượt
# 30,30,30 (3 lần chờ, mỗi lần 30 giây).
DEFAULT_MODEL_TRANSIENT_MAX_ATTEMPTS = 3
DEFAULT_MODEL_TRANSIENT_MAX_WAIT_SECONDS = 60
DEFAULT_MODEL_BACKOFF_SCHEDULE_SECONDS = (30, 30, 30)
# Trần an toàn: nhiều lần thử hơn chỉ đốt thêm hạn mức; lịch dài hơn chỉ kéo dài thời gian request giữ slot hội thoại.
MODEL_TRANSIENT_MAX_ATTEMPTS_CEILING = 10
MODEL_BACKOFF_SCHEDULE_MAX_ITEMS = 10
MODEL_BACKOFF_MAX_SECONDS = 3600


@dataclass(frozen=True)
class ProviderRetrySettings:
    """Retry trong lượt (`max_attempts`, `max_wait_seconds`), lịch chờ ngoài lượt và trần TPM ban đầu theo model."""

    max_attempts: int = DEFAULT_MODEL_TRANSIENT_MAX_ATTEMPTS
    max_wait_seconds: float = DEFAULT_MODEL_TRANSIENT_MAX_WAIT_SECONDS
    backoff_schedule: tuple[float, ...] = tuple(float(value) for value in DEFAULT_MODEL_BACKOFF_SCHEDULE_SECONDS)
    tpm_limits: dict[str, int] = field(default_factory=dict)


def provider_retry_settings() -> ProviderRetrySettings:
    """Đọc và validate env của Spec 051 (ADR 007): sai thì API và worker từ chối khởi động; không echo giá trị env.

    - `CAI_MODEL_TRANSIENT_MAX_ATTEMPTS` (mặc định 3, 1..10): số lần gọi tối đa mỗi lượt model, tính cả lần đầu.
    - `CAI_MODEL_TRANSIENT_MAX_WAIT_SECONDS` (mặc định 60): tổng thời gian chờ trong lượt (retry + chờ chỗ bucket TPM);
      không vượt `CAI_RUN_TREE_MAX_SECONDS` (thời gian chờ trong lượt tính vào thời gian chạy của cây).
    - `CAI_MODEL_BACKOFF_SCHEDULE_SECONDS` (mặc định `30,30,30`): lịch chờ provider ngoài lượt; số phần tử = số lần chờ
      tối đa. Mỗi phần tử dương, ≤ 3600; 1..10 phần tử.
    - `CAI_MODEL_TPM_LIMITS` (tùy chọn): trần token/phút theo model, dạng `model=tokens[,model=tokens]`; header
      `x-ratelimit-limit-tokens` của provider chỉ hạ được trần này, không nâng quá. Model không khai thì học từ header.
    """
    attempts = positive_number(MODEL_TRANSIENT_MAX_ATTEMPTS_ENV, integer=True,
                               default=str(DEFAULT_MODEL_TRANSIENT_MAX_ATTEMPTS))
    if attempts > MODEL_TRANSIENT_MAX_ATTEMPTS_CEILING:
        raise ConfigurationError(f"{MODEL_TRANSIENT_MAX_ATTEMPTS_ENV} không được vượt {MODEL_TRANSIENT_MAX_ATTEMPTS_CEILING}")
    max_wait = positive_number(MODEL_TRANSIENT_MAX_WAIT_ENV, default=str(DEFAULT_MODEL_TRANSIENT_MAX_WAIT_SECONDS))
    _, _, tree_seconds = token_time_budgets_from_env()
    if max_wait > tree_seconds:
        raise ConfigurationError(f"{MODEL_TRANSIENT_MAX_WAIT_ENV} không được vượt CAI_RUN_TREE_MAX_SECONDS")
    return ProviderRetrySettings(max_attempts=attempts, max_wait_seconds=float(max_wait),
                                 backoff_schedule=_backoff_schedule(), tpm_limits=_tpm_limits())


def _backoff_schedule() -> tuple[float, ...]:
    name = MODEL_BACKOFF_SCHEDULE_ENV
    raw = os.environ.get(name)
    if raw is None:
        return tuple(float(value) for value in DEFAULT_MODEL_BACKOFF_SCHEDULE_SECONDS)
    parts = [part.strip() for part in raw.split(",")]
    if not raw.strip() or any(not part for part in parts):
        raise ConfigurationError(f"{name} phải là danh sách số giây phân cách bằng dấu phẩy, không rỗng")
    try:
        values = tuple(float(part) for part in parts)
    except ValueError:
        raise ConfigurationError(f"{name} phải là danh sách số giây phân cách bằng dấu phẩy") from None
    if len(values) > MODEL_BACKOFF_SCHEDULE_MAX_ITEMS:
        raise ConfigurationError(f"{name} có tối đa {MODEL_BACKOFF_SCHEDULE_MAX_ITEMS} phần tử")
    if any(not math.isfinite(value) or not 0 < value <= MODEL_BACKOFF_MAX_SECONDS for value in values):
        raise ConfigurationError(f"{name}: mỗi giá trị phải dương và không quá {MODEL_BACKOFF_MAX_SECONDS}")
    return values


_TPM_ITEM = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._:/-]*)=([0-9]+)$")


def _tpm_limits() -> dict[str, int]:
    name = MODEL_TPM_LIMITS_ENV
    raw = (os.environ.get(name) or "").strip()
    if not raw:
        return {}
    limits: dict[str, int] = {}
    for part in raw.split(","):
        match = _TPM_ITEM.match(part.strip())
        if match is None or int(match.group(2)) <= 0 or match.group(1) in limits:
            raise ConfigurationError(f"{name} phải có dạng model=tokens[,model=tokens] (tokens nguyên dương, model không "
                                     "trùng)")
        limits[match.group(1)] = int(match.group(2))
    return limits


# --- Dòng hoạt động của run: tóm tắt suy nghĩ (Spec 025) ---

REASONING_SUMMARY_ENV = "CAI_REASONING_SUMMARY"
REASONING_SUMMARY_MAX_CHARS_ENV = "CAI_REASONING_SUMMARY_MAX_CHARS"
REASONING_SUMMARY_MODES = ("off", "auto", "detailed")
DEFAULT_REASONING_SUMMARY_MAX_CHARS = 8000
# Trần cứng: tóm tắt chỉ để đọc trong dòng hoạt động, không cần dài hơn.
REASONING_SUMMARY_MAX_CHARS_CEILING = 50000


def reasoning_summary_mode() -> str:
    """`CAI_REASONING_SUMMARY` (`off` | `auto` | `detailed`): xin tóm tắt suy nghĩ của model mỗi bước (Responses API
    `reasoning.summary`). Không đặt: `off` ở `CAI_ENV=production`, `auto` ở môi trường khác. Giá trị lạ thì API và
    worker từ chối khởi động. Worker xin/lưu tóm tắt; API mở kênh delta `run.reasoning_delta` khi khác `off`."""
    raw = os.environ.get(REASONING_SUMMARY_ENV, "").strip().lower()
    if not raw:
        return "off" if deployment_environment() == "production" else "auto"
    if raw not in REASONING_SUMMARY_MODES:
        raise ConfigurationError(f"{REASONING_SUMMARY_ENV} phải là một trong: {', '.join(REASONING_SUMMARY_MODES)}")
    return raw


def _bounded_int(name: str, default: int, ceiling: int) -> int:
    value = positive_number(name, integer=True, default=str(default))
    if value > ceiling:
        raise ConfigurationError(f"{name} không được vượt {ceiling}")
    return value


# --- Nhiều việc song song mỗi requester (Spec 062 §4) ---

MAX_ACTIVE_REQUESTS_ENV = "CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER"
# Project Lead chốt 10/10/2026 (D9): 3 việc active mỗi requester mỗi hội thoại/phòng; 1 = hành vi cũ (một việc, còn lại
# xếp hàng). Trần cứng 10.
DEFAULT_MAX_ACTIVE_REQUESTS = 3
MAX_ACTIVE_REQUESTS_CEILING = 10


def max_active_requests_per_requester() -> int:
    """`CAI_MAX_ACTIVE_REQUESTS_PER_REQUESTER` (mặc định 3, 1–10): số request active tối đa của một requester trong một
    hội thoại/phòng; quá trần thì request mới xếp hàng."""
    return _bounded_int(MAX_ACTIVE_REQUESTS_ENV, DEFAULT_MAX_ACTIVE_REQUESTS, MAX_ACTIVE_REQUESTS_CEILING)


# --- Tải file lên hội thoại (Spec 026) ---

UPLOAD_MAX_BYTES_ENV = "CAI_UPLOAD_MAX_BYTES"
UPLOAD_MAX_FILES_ENV = "CAI_UPLOAD_MAX_FILES_PER_MESSAGE"
UPLOAD_PREVIEW_ROWS_ENV = "CAI_UPLOAD_TABLE_PREVIEW_ROWS"
# Giá trị Project Lead chọn (20 MB/file); trần cứng của platform, env không vượt được (ADR 007).
DEFAULT_UPLOAD_MAX_BYTES = 20_000_000
UPLOAD_MAX_BYTES_CEILING = 50_000_000
# Đề xuất khởi điểm, chưa chốt.
DEFAULT_UPLOAD_MAX_FILES = 5
UPLOAD_MAX_FILES_CEILING = 20
DEFAULT_UPLOAD_PREVIEW_ROWS = 5
# Preview lưu sẵn lúc tải lên tối đa ngần này dòng (`conversation_files.table_meta`), nên env không vượt được.
UPLOAD_PREVIEW_ROWS_CEILING = 20


def upload_max_bytes() -> int:
    """`CAI_UPLOAD_MAX_BYTES` (mặc định 20000000, trần cứng 50000000): trần byte của một file tải lên hội thoại."""
    return _bounded_int(UPLOAD_MAX_BYTES_ENV, DEFAULT_UPLOAD_MAX_BYTES, UPLOAD_MAX_BYTES_CEILING)


def upload_max_files_per_message() -> int:
    """`CAI_UPLOAD_MAX_FILES_PER_MESSAGE` (mặc định 5, tối đa 20): số file đính kèm tối đa của một tin nhắn/reply."""
    return _bounded_int(UPLOAD_MAX_FILES_ENV, DEFAULT_UPLOAD_MAX_FILES, UPLOAD_MAX_FILES_CEILING)


def upload_table_preview_rows() -> int:
    """`CAI_UPLOAD_TABLE_PREVIEW_ROWS` (mặc định 5, tối đa 20): số dòng đầu của bảng đưa vào context khi agent không có
    sandbox."""
    return _bounded_int(UPLOAD_PREVIEW_ROWS_ENV, DEFAULT_UPLOAD_PREVIEW_ROWS, UPLOAD_PREVIEW_ROWS_CEILING)


# --- Chữ của tài liệu PDF/DOCX tải lên (Spec 169) ---

DOCUMENT_TEXT_TIMEOUT_ENV = "CAI_DOCUMENT_TEXT_TIMEOUT_SECONDS"
DOCUMENT_TEXT_CONCURRENCY_ENV = "CAI_DOCUMENT_TEXT_CONCURRENCY"
DEFAULT_DOCUMENT_TEXT_TIMEOUT = 30
DOCUMENT_TEXT_TIMEOUT_CEILING = 120
DEFAULT_DOCUMENT_TEXT_CONCURRENCY = 2
DOCUMENT_TEXT_CONCURRENCY_CEILING = 32


def document_text_timeout_seconds() -> int:
    """`CAI_DOCUMENT_TEXT_TIMEOUT_SECONDS` (mặc định 30, tối đa 120): thời gian tối đa rút chữ một PDF/DOCX (process con)."""
    return _bounded_int(DOCUMENT_TEXT_TIMEOUT_ENV, DEFAULT_DOCUMENT_TEXT_TIMEOUT, DOCUMENT_TEXT_TIMEOUT_CEILING)


def document_text_concurrency() -> int:
    """`CAI_DOCUMENT_TEXT_CONCURRENCY` (mặc định 2, tối đa 32): số process rút chữ chạy cùng lúc trong một process API."""
    return _bounded_int(DOCUMENT_TEXT_CONCURRENCY_ENV, DEFAULT_DOCUMENT_TEXT_CONCURRENCY,
                        DOCUMENT_TEXT_CONCURRENCY_CEILING)


def reasoning_summary_max_chars() -> int:
    """`CAI_REASONING_SUMMARY_MAX_CHARS` (mặc định 8000, tối đa 50000): độ dài tối đa của tóm tắt lưu theo bước."""
    value = positive_number(REASONING_SUMMARY_MAX_CHARS_ENV, integer=True,
                            default=str(DEFAULT_REASONING_SUMMARY_MAX_CHARS))
    if value > REASONING_SUMMARY_MAX_CHARS_CEILING:
        raise ConfigurationError(f"{REASONING_SUMMARY_MAX_CHARS_ENV} không được vượt {REASONING_SUMMARY_MAX_CHARS_CEILING}")
    return value


# --- Truy xuất corpus `indexed`: hybrid + rerank LLM (ADR 010, sửa đổi 01/10/2026) ---

RETRIEVAL_MODE_ENV = "CAI_RETRIEVAL_MODE"
RETRIEVAL_MODES = ("hybrid", "vector")
RETRIEVAL_CANDIDATES_ENV = "CAI_RETRIEVAL_CANDIDATES"
RETRIEVAL_RRF_K_ENV = "CAI_RETRIEVAL_RRF_K"
RERANK_ENABLED_ENV = "CAI_RERANK_ENABLED"
RERANK_MODEL_ENV = "CAI_RERANK_MODEL"
RERANK_CANDIDATES_ENV = "CAI_RERANK_CANDIDATES"
RERANK_TIMEOUT_ENV = "CAI_RERANK_TIMEOUT_SECONDS"
RERANK_MIN_SCORE_ENV = "CAI_RERANK_MIN_SCORE"
# Đề xuất khởi điểm theo tài liệu tham khảo của ADR 010 (RRF k=60; 20 ứng viên mỗi danh sách), chưa đo trên eval.
DEFAULT_RETRIEVAL_CANDIDATES = 20
RETRIEVAL_CANDIDATES_CEILING = 100
DEFAULT_RETRIEVAL_RRF_K = 60
RETRIEVAL_RRF_K_CEILING = 1000
# Model rerank mặc định = model của agent chuyên môn trong `configs/models.json` (`model-specialist`).
DEFAULT_RERANK_MODEL = "gpt-5.6-luna"
DEFAULT_RERANK_CANDIDATES = 20
RERANK_CANDIDATES_CEILING = 50
DEFAULT_RERANK_TIMEOUT_SECONDS = 20
RERANK_TIMEOUT_CEILING = 120
# Thang điểm rerank 0..3 (0 = không liên quan, 3 = trả lời trực tiếp); passage dưới ngưỡng bị bỏ sau rerank.
RERANK_MAX_SCORE = 3
DEFAULT_RERANK_MIN_SCORE = 1
_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")
# Spec 053: đọc section corpus `outline`. Mặc định theo spec (6), trần cứng đề xuất, chưa chốt.
OUTLINE_MAX_SECTIONS_ENV = "CAI_OUTLINE_MAX_SECTIONS_PER_CALL"
DEFAULT_OUTLINE_MAX_SECTIONS = 6
OUTLINE_MAX_SECTIONS_CEILING = 20


@dataclass(frozen=True)
class RetrievalSettings:
    """Thông số truy xuất corpus `indexed`. Mặc định = baseline hybrid; rerank tắt (bật qua `retrieval_settings`)."""

    mode: str = "hybrid"
    candidates: int = DEFAULT_RETRIEVAL_CANDIDATES
    rrf_k: int = DEFAULT_RETRIEVAL_RRF_K
    rerank_enabled: bool = False
    rerank_model: str = DEFAULT_RERANK_MODEL
    rerank_candidates: int = DEFAULT_RERANK_CANDIDATES
    rerank_timeout_seconds: float = DEFAULT_RERANK_TIMEOUT_SECONDS
    rerank_min_score: int = DEFAULT_RERANK_MIN_SCORE
    # Spec 053: số section tối đa một lời gọi `knowledge_read(section_refs)` đọc từ corpus `outline`.
    outline_max_sections: int = DEFAULT_OUTLINE_MAX_SECTIONS


def retrieval_settings() -> RetrievalSettings:
    """Đọc và kiểm env truy xuất; sai thì worker từ chối khởi động (ADR 007).

    - `CAI_RETRIEVAL_MODE` (`hybrid` | `vector`, mặc định `hybrid`): `vector` chỉ để so sánh/khắc phục sự cố.
    - `CAI_RETRIEVAL_CANDIDATES` (1..100, mặc định 20): số ứng viên mỗi danh sách (vector, từ khóa) mỗi corpus.
    - `CAI_RETRIEVAL_RRF_K` (1..1000, mặc định 60): hằng số k của Reciprocal Rank Fusion.
    - `CAI_RERANK_ENABLED` (`true`/`false`): không đặt thì bật, trừ `CAI_ENV=test` (test/E2E không gọi OpenAI).
    - `CAI_RERANK_MODEL` (mặc định `gpt-5.6-luna`), `CAI_RERANK_CANDIDATES` (1..50, mặc định 20),
      `CAI_RERANK_TIMEOUT_SECONDS` (1..120, mặc định 20), `CAI_RERANK_MIN_SCORE` (0..3, mặc định 1).
    - `CAI_OUTLINE_MAX_SECTIONS_PER_CALL` (1..20, mặc định 6): số section tối đa mỗi lời gọi đọc corpus `outline`
      (Spec 053).
    """
    mode = os.environ.get(RETRIEVAL_MODE_ENV, "hybrid").strip().lower() or "hybrid"
    if mode not in RETRIEVAL_MODES:
        raise ConfigurationError(f"{RETRIEVAL_MODE_ENV} phải là một trong: {', '.join(RETRIEVAL_MODES)}")
    raw_enabled = os.environ.get(RERANK_ENABLED_ENV, "").strip()
    enabled = _flag(RERANK_ENABLED_ENV) if raw_enabled else deployment_environment() != "test"
    model = os.environ.get(RERANK_MODEL_ENV, DEFAULT_RERANK_MODEL).strip() or DEFAULT_RERANK_MODEL
    if not _MODEL_NAME.match(model):
        raise ConfigurationError(f"{RERANK_MODEL_ENV} phải là tên model hợp lệ (chữ, số, . _ : / -)")
    min_score = _non_negative_int(RERANK_MIN_SCORE_ENV, DEFAULT_RERANK_MIN_SCORE)
    if min_score > RERANK_MAX_SCORE:
        raise ConfigurationError(f"{RERANK_MIN_SCORE_ENV} phải trong 0..{RERANK_MAX_SCORE}")
    return RetrievalSettings(
        mode=mode,
        candidates=_bounded_int(RETRIEVAL_CANDIDATES_ENV, DEFAULT_RETRIEVAL_CANDIDATES, RETRIEVAL_CANDIDATES_CEILING),
        rrf_k=_bounded_int(RETRIEVAL_RRF_K_ENV, DEFAULT_RETRIEVAL_RRF_K, RETRIEVAL_RRF_K_CEILING),
        rerank_enabled=enabled,
        rerank_model=model,
        rerank_candidates=_bounded_int(RERANK_CANDIDATES_ENV, DEFAULT_RERANK_CANDIDATES, RERANK_CANDIDATES_CEILING),
        rerank_timeout_seconds=_bounded_int(RERANK_TIMEOUT_ENV, DEFAULT_RERANK_TIMEOUT_SECONDS, RERANK_TIMEOUT_CEILING),
        rerank_min_score=min_score,
        outline_max_sections=_bounded_int(OUTLINE_MAX_SECTIONS_ENV, DEFAULT_OUTLINE_MAX_SECTIONS,
                                          OUTLINE_MAX_SECTIONS_CEILING),
    )


# --- Đăng nhập bằng Google + phiên cookie (Spec 057 §1) ---

GOOGLE_SIGNIN_CLIENT_ID_ENV = "CAI_GOOGLE_SIGNIN_CLIENT_ID"
GOOGLE_SIGNIN_CLIENT_SECRET_ENV = "CAI_GOOGLE_SIGNIN_CLIENT_SECRET"
GOOGLE_SIGNIN_REDIRECT_URI_ENV = "CAI_GOOGLE_SIGNIN_REDIRECT_URI"
SESSION_SECRET_ENV = "CAI_SESSION_SECRET"
# Đi qua proxy Vite để cookie phiên cùng origin với web (Spec 057 §1).
DEFAULT_GOOGLE_SIGNIN_REDIRECT_URI = "http://localhost:5173/api/v1/auth/google/callback"
MIN_SESSION_SECRET_CHARS = 32
# Q9: phiên đăng nhập 7 ngày; phiên state/nonce của luồng đăng nhập 10 phút (§1).
SESSION_TTL_SECONDS = 7 * 24 * 3600
SIGNIN_STATE_TTL_SECONDS = 600


@dataclass(frozen=True)
class GoogleSigninSettings:
    """OAuth client đăng nhập cAI (client thứ hai, Q8). `client_secret` và `session_secret` là secret: không log, không
    đưa vào lỗi/response."""

    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str
    session_secret: str = field(repr=False)


def google_signin_settings() -> GoogleSigninSettings | None:
    """None = đăng nhập Google tắt (thiếu một trong client id, client secret, `CAI_SESSION_SECRET`): nút Google ẩn, route
    `/auth/google/*` trả 404 `google_signin_disabled`. Đặt đủ mà giá trị sai (redirect URI không phải URL http(s) tuyệt
    đối, `http` ngoài local/test, session secret ngắn hơn 32 ký tự) → API từ chối khởi động (ADR 007)."""
    client_id = os.environ.get(GOOGLE_SIGNIN_CLIENT_ID_ENV, "").strip()
    client_secret = os.environ.get(GOOGLE_SIGNIN_CLIENT_SECRET_ENV, "").strip()
    secret = os.environ.get(SESSION_SECRET_ENV, "").strip()
    if not (client_id and client_secret and secret):
        return None
    if len(secret) < MIN_SESSION_SECRET_CHARS:
        raise ConfigurationError(f"{SESSION_SECRET_ENV} phải dài ít nhất {MIN_SESSION_SECRET_CHARS} ký tự ngẫu nhiên")
    redirect_uri = os.environ.get(GOOGLE_SIGNIN_REDIRECT_URI_ENV, "").strip() or DEFAULT_GOOGLE_SIGNIN_REDIRECT_URI
    parts = urlsplit(redirect_uri)
    if parts.scheme not in {"http", "https"} or not parts.netloc or parts.query or parts.fragment:
        # Không echo giá trị environment vào lỗi/log.
        raise ConfigurationError(f"{GOOGLE_SIGNIN_REDIRECT_URI_ENV} phải là URL http(s) tuyệt đối, không query")
    if parts.scheme == "http" and deployment_environment() not in {"local", "test"}:
        raise ConfigurationError(f"{GOOGLE_SIGNIN_REDIRECT_URI_ENV} phải là https ngoài CAI_ENV local/test")
    return GoogleSigninSettings(client_id=client_id, client_secret=client_secret, redirect_uri=redirect_uri,
                                session_secret=secret)


# Chỉ E2E (plan production 21/10/2026, hành trình J1): Google giả `tools/e2e/fake_google_signin.py` thay ba endpoint
# OIDC của Google; luồng Spec 057 §1 (PKCE, state, nonce, xác minh chữ ký theo JWKS) giữ nguyên.
GOOGLE_SIGNIN_FAKE_URL_ENV = "CAI_GOOGLE_SIGNIN_FAKE_URL"


def google_signin_fake_url() -> str | None:
    """Origin của Google giả cho E2E (`http://127.0.0.1:<cổng>`); None = Google thật. Chỉ nhận ở `CAI_ENV=test` và địa
    chỉ loopback: đặt ở môi trường khác hoặc sai dạng → từ chối khởi động (ADR 007), để không deployment thật nào tin ID
    token ký bằng khóa ngoài Google."""
    value = os.environ.get(GOOGLE_SIGNIN_FAKE_URL_ENV, "").strip()
    if not value:
        return None
    if deployment_environment() != "test":
        raise ConfigurationError(f"{GOOGLE_SIGNIN_FAKE_URL_ENV} chỉ dùng được khi CAI_ENV=test")
    parts = urlsplit(value)
    if (parts.scheme != "http" or parts.hostname not in {"127.0.0.1", "localhost"} or parts.path not in {"", "/"}
            or parts.query or parts.fragment):
        raise ConfigurationError(f"{GOOGLE_SIGNIN_FAKE_URL_ENV} phải là http://127.0.0.1:<cổng>")
    return value.rstrip("/")


def session_secret() -> str | None:
    """Khóa ký phiên cookie (HMAC); None khi chưa đặt hoặc quá ngắn (không phiên nào được tạo hay chấp nhận)."""
    value = os.environ.get(SESSION_SECRET_ENV, "").strip()
    return value if len(value) >= MIN_SESSION_SECRET_CHARS else None


# --- Trợ giúp và trang trạng thái (Spec 140 §7, D13; north-star ER-3) ---

STATUS_PAGE_URL_ENV = "CAI_STATUS_PAGE_URL"
HELP_CENTER_URL_ENV = "CAI_HELP_CENTER_URL"


@dataclass(frozen=True)
class SupportLinks:
    status_page_url: str | None
    help_center_url: str | None


def _public_url(name: str) -> str | None:
    value = os.environ.get(name, "").strip()
    if not value:
        return None
    parts = urlsplit(value)
    if parts.scheme not in {"http", "https"} or not parts.netloc:
        raise ConfigurationError(f"{name} phải là URL http(s) tuyệt đối")
    if parts.scheme == "http" and deployment_environment() not in {"local", "test"}:
        raise ConfigurationError(f"{name} phải là https ngoài CAI_ENV local/test")
    return value


def support_links() -> SupportLinks:
    """Link công khai web hiện ở trang Trợ giúp: trang trạng thái (`CAI_STATUS_PAGE_URL`, dịch vụ ngoài owner chọn) và trung
    tâm trợ giúp ngoài (`CAI_HELP_CENTER_URL`; bỏ trống = bài hướng dẫn trong app). Cấu hình lúc chạy, không lúc build,
    vì bản web của AWS dùng chung cho staging và production. Đặt mà sai → từ chối khởi động (ADR 007)."""
    return SupportLinks(status_page_url=_public_url(STATUS_PAGE_URL_ENV),
                        help_center_url=_public_url(HELP_CENTER_URL_ENV))


# --- Tự đăng ký org (Spec 098) ---

SIGNUP_DAILY_LIMIT_ENV = "CAI_SIGNUP_DAILY_LIMIT"
# Owner chốt 20/10/2026: tối đa 20 org tự đăng ký mỗi ngày trên cả deployment; 0 tắt tự đăng ký.
DEFAULT_SIGNUP_DAILY_LIMIT = 20
SIGNUP_DAILY_LIMIT_CEILING = 10_000
# Cookie `cai_signup` giữa đăng nhập Google và form tạo tổ chức: 30 phút.
SIGNUP_TICKET_TTL_SECONDS = 1800


def signup_daily_limit() -> int:
    """`CAI_SIGNUP_DAILY_LIMIT` (mặc định 20, 0–10000): số org tự đăng ký tối đa mỗi ngày (giờ Việt Nam) trên cả
    deployment; 0 = tắt (tài khoản Google lạ vẫn về `google_not_linked`). Giá trị sai → từ chối khởi động (ADR 007)."""
    value = _non_negative_int(SIGNUP_DAILY_LIMIT_ENV, DEFAULT_SIGNUP_DAILY_LIMIT)
    if value > SIGNUP_DAILY_LIMIT_CEILING:
        raise ConfigurationError(f"{SIGNUP_DAILY_LIMIT_ENV} không được vượt {SIGNUP_DAILY_LIMIT_CEILING}")
    return value


# --- Lời mời vào tổ chức (Spec 114, AD-2) ---

# Gốc của link trong email mời: `app_base_url()` của mục thông báo ngoài app (Spec 168), cùng biến `CAI_APP_BASE_URL`.
INVITE_TTL_SECONDS = 7 * 86400
# Lời mời đang chờ tối đa của một org: chặn script lỗi gửi email hàng loạt, không phải hạn mức kinh doanh.
INVITES_PENDING_LIMIT = 50


# --- Phiên và lớp chặn request (Spec 112) ---

SESSION_IDLE_ENV = "CAI_SESSION_IDLE_SECONDS"
DEFAULT_SESSION_IDLE_SECONDS = 86400
SESSION_IDLE_RANGE = (900, SESSION_TTL_SECONDS)
# `last_seen_at` ghi tối đa một lần mỗi ngần này giây mỗi phiên (không biến mỗi request thành một lần ghi).
SESSION_TOUCH_SECONDS = 300
TRUSTED_PROXY_HOPS_ENV = "CAI_TRUSTED_PROXY_HOPS"
TRUSTED_PROXY_HOPS_CEILING = 5
ALLOWED_ORIGINS_ENV = "CAI_ALLOWED_ORIGINS"
_ORIGIN = re.compile(r"^https?://[a-z0-9.-]+(:[0-9]{1,5})?$")


def session_idle_seconds() -> int:
    """`CAI_SESSION_IDLE_SECONDS` (mặc định 86400 = 24 giờ, 900–604800): phiên không dùng quá ngần này giây thì hết hạn,
    ngoài hạn tuyệt đối 7 ngày. Sai → từ chối khởi động (ADR 007)."""
    value = _non_negative_int(SESSION_IDLE_ENV, DEFAULT_SESSION_IDLE_SECONDS)
    low, high = SESSION_IDLE_RANGE
    if not low <= value <= high:
        raise ConfigurationError(f"{SESSION_IDLE_ENV} phải trong khoảng {low}–{high}")
    return value


def trusted_proxy_hops() -> int:
    """`CAI_TRUSTED_PROXY_HOPS` (mặc định 0, 0–5): số proxy tin cậy nối thêm vào `X-Forwarded-For` (CloudFront + ALB
    = 2). 0 = dùng địa chỉ uvicorn đã xử lý (`request.client.host`)."""
    value = _non_negative_int(TRUSTED_PROXY_HOPS_ENV, 0)
    if value > TRUSTED_PROXY_HOPS_CEILING:
        raise ConfigurationError(f"{TRUSTED_PROXY_HOPS_ENV} không được vượt {TRUSTED_PROXY_HOPS_CEILING}")
    return value


SIGNIN_START_LIMIT_ENV = "CAI_SIGNIN_START_PER_10_MIN"
DEFAULT_SIGNIN_START_LIMIT = 30
SIGNUP_PER_IP_ENV = "CAI_SIGNUP_PER_IP_PER_DAY"
DEFAULT_SIGNUP_PER_IP = 3
ORG_REQUESTS_PER_HOUR_ENV = "CAI_ORG_REQUESTS_PER_HOUR"
DEFAULT_ORG_REQUESTS_PER_HOUR = 600
WRITES_PER_MINUTE_ENV = "CAI_WRITES_PER_MINUTE"
DEFAULT_WRITES_PER_MINUTE = 120
RATE_LIMIT_CEILING = 100000


def _rate_limit(name: str, default: int) -> int:
    value = _non_negative_int(name, default)
    if value > RATE_LIMIT_CEILING:
        raise ConfigurationError(f"{name} không được vượt {RATE_LIMIT_CEILING}")
    return value


def signin_start_limit() -> int:
    """`CAI_SIGNIN_START_PER_10_MIN` (mặc định 30, 0 = tắt): số lần bắt đầu đăng nhập Google mỗi 10 phút của một IP rút
    gọn (Spec 112 §7)."""
    return _rate_limit(SIGNIN_START_LIMIT_ENV, DEFAULT_SIGNIN_START_LIMIT)


def signup_per_ip_limit() -> int:
    """`CAI_SIGNUP_PER_IP_PER_DAY` (mặc định 3, 0 = tắt): số org tự đăng ký tạo được mỗi ngày (giờ Việt Nam) từ một IP rút
    gọn, ngoài trần `CAI_SIGNUP_DAILY_LIMIT` của cả deployment (Spec 112 §7)."""
    return _rate_limit(SIGNUP_PER_IP_ENV, DEFAULT_SIGNUP_PER_IP)


def org_requests_per_hour() -> int:
    """`CAI_ORG_REQUESTS_PER_HOUR` (mặc định 600, 0 = tắt): số request mới một tenant (org gốc + các space) tạo được trong
    60 phút gần nhất (Spec 112 §7, B7)."""
    return _rate_limit(ORG_REQUESTS_PER_HOUR_ENV, DEFAULT_ORG_REQUESTS_PER_HOUR)


def writes_per_minute() -> int:
    """`CAI_WRITES_PER_MINUTE` (mặc định 120, 0 = tắt): số mutation mỗi phút của một principal trên một instance API
    (Spec 112 §7, đếm trong process)."""
    return _rate_limit(WRITES_PER_MINUTE_ENV, DEFAULT_WRITES_PER_MINUTE)


def allowed_origins() -> frozenset[str]:
    """`CAI_ALLOWED_ORIGINS`: origin tin cậy khác origin của chính API (phân cách bằng dấu phẩy, ví dụ
    `https://app.example.com`), cho deployment tách domain web và API. Mặc định rỗng: chỉ cùng origin."""
    raw = os.environ.get(ALLOWED_ORIGINS_ENV, "")
    origins = frozenset(item.strip().lower().rstrip("/") for item in raw.split(",") if item.strip())
    for origin in origins:
        if not _ORIGIN.match(origin):
            raise ConfigurationError(f"{ALLOWED_ORIGINS_ENV} chỉ nhận origin dạng https://host[:port]")
    return origins


# --- Thiết lập của tổ chức (Spec 177 §3; giờ họp Spec 057 §4) ---

# Mặc định trong code khi org gốc chưa đặt (cột NULL hoặc không có dòng `org_settings`); env không ghi đè.
DEFAULT_ORG_TIMEZONE = "Asia/Ho_Chi_Minh"
DEFAULT_WORKDAY_START = "09:30"
DEFAULT_WORKDAY_END = "17:30"
DEFAULT_WORKDAYS = (1, 2, 3, 4, 5)
DEFAULT_APPROVAL_TTL_HOURS = 24
APPROVAL_TTL_HOURS_MAX = 168
_CLOCK_TIME = re.compile(r"^([01][0-9]|2[0-3]):([0-5][0-9])$")

# Nguồn đọc thiết lập của org gốc của một org (`persistence.org_settings.install`); None = mặc định trong code (unit test,
# lệnh quản trị không gắn nguồn).
_org_settings_reader: Callable[[str], Mapping[str, Any]] | None = None


def use_org_settings(reader: Callable[[str], Mapping[str, Any]] | None) -> None:
    global _org_settings_reader
    _org_settings_reader = reader


def org_settings_values(org_id: str | None = None) -> Mapping[str, Any]:
    """Cột đã đặt của `org_settings` cho org gốc của `org_id` (mặc định: org của phạm vi hiện hành — lượt worker của run,
    request của người xem). Không có nguồn, không biết org hay đọc lỗi → {} (mặc định trong code, lỗi chỉ log)."""
    reader = _org_settings_reader
    if reader is None:
        return {}
    if org_id is None:
        from persistence.tenancy import current_org

        org_id = current_org()
    if not org_id:
        return {}
    try:
        return reader(org_id)
    except Exception:  # thiết lập của org không được làm hỏng lượt model hay request
        logger.warning("không đọc được thiết lập của org %s; dùng mặc định", org_id, exc_info=True)
        return {}


@dataclass(frozen=True)
class MeetingSettings:
    """Múi giờ, giờ làm việc (phút từ 0h) và ngày làm việc (ISO: 1 = thứ Hai) khi tìm giờ họp."""

    timezone: str
    workday_start_minutes: int
    workday_end_minutes: int
    workdays: frozenset[int]


def clock_minutes(name: str, value: str) -> int:
    """`HH:MM` (24 giờ) → số phút từ 0h; sai dạng → `ConfigurationError` (không echo giá trị)."""
    match = _CLOCK_TIME.match(value.strip())
    if match is None:
        raise ConfigurationError(f"{name} phải có dạng HH:MM (24 giờ)")
    return int(match.group(1)) * 60 + int(match.group(2))


def org_timezone(org_id: str | None = None) -> str:
    """Múi giờ của tổ chức (IANA, Cài đặt › Tổ chức, mặc định Asia/Ho_Chi_Minh): giờ họp và giờ viết cho model (mốc file
    hội thoại, việc đã giao — issue #186). Múi giờ riêng của người dùng (Spec 140 §8c) đứng trước ở chỗ có requester."""
    return org_settings_values(org_id).get("timezone") or DEFAULT_ORG_TIMEZONE


def meeting_settings(org_id: str | None = None) -> MeetingSettings:
    """Múi giờ, giờ làm việc (mặc định 09:30–17:30, Q11) và ngày làm việc (mặc định thứ Hai–thứ Sáu) của tổ chức khi tìm
    giờ họp. Giá trị đã kiểm lúc lưu (API và ràng buộc của bảng)."""
    values = org_settings_values(org_id)
    start = clock_minutes("workday_start", values.get("workday_start") or DEFAULT_WORKDAY_START)
    end = clock_minutes("workday_end", values.get("workday_end") or DEFAULT_WORKDAY_END)
    if start >= end:
        raise ConfigurationError("Giờ bắt đầu làm việc phải trước giờ kết thúc")
    days = frozenset(values.get("workdays") or DEFAULT_WORKDAYS)
    return MeetingSettings(timezone=values.get("timezone") or DEFAULT_ORG_TIMEZONE, workday_start_minutes=start,
                           workday_end_minutes=end, workdays=days)


def approval_ttl(org_id: str | None = None) -> timedelta:
    """Hạn duyệt của đề xuất mới (Cài đặt › Tổ chức, 1–168 giờ, mặc định 24): tính lúc ghi đề xuất, đề xuất đã ghi giữ
    hạn cũ."""
    return timedelta(hours=org_settings_values(org_id).get("approval_ttl_hours") or DEFAULT_APPROVAL_TTL_HOURS)


# --- Kho file của platform (Spec 064) ---

DATA_DIR_ENV = "CAI_DATA_DIR"
# Dev trên host: dưới thư mục làm việc của API/worker (`backend/`, gitignore). Container đặt `/data` (named volume
# `cai-data`).
DEFAULT_DATA_DIR = "var/data"


def data_dir() -> str:
    """`CAI_DATA_DIR`: gốc kho file của platform — blob nội dung file theo org (`blobs/`) và run files area của sandbox
    docker (`sandbox/`). Trống → `var/data` dưới thư mục làm việc. Trả đường dẫn tuyệt đối; lỗi không echo giá trị."""
    raw = os.environ.get(DATA_DIR_ENV, "").strip() or DEFAULT_DATA_DIR
    if "\x00" in raw:
        raise ConfigurationError(f"{DATA_DIR_ENV} không hợp lệ")
    return os.path.abspath(raw)


def sandbox_data_dir() -> str:
    """Gốc run files area của sandbox docker khi không đặt `CAI_SANDBOX_WORKSPACE_DIR`: `<CAI_DATA_DIR>/sandbox`."""
    return os.path.join(data_dir(), "sandbox")


# --- Quyền dữ liệu của tổ chức (Spec 113) ---

ORG_EXPORT_RETENTION_ENV = "CAI_ORG_EXPORT_RETENTION_DAYS"
DEFAULT_ORG_EXPORT_RETENTION_DAYS = 7
ORG_EXPORT_RETENTION_CEILING = 30


def org_export_retention_days() -> int:
    """`CAI_ORG_EXPORT_RETENTION_DAYS` (mặc định 7, 1–30): số ngày tải được một bản xuất dữ liệu trước khi archive bị xóa
    (Spec 113 §2). Sai → từ chối khởi động (ADR 007)."""
    return _bounded_int(ORG_EXPORT_RETENTION_ENV, DEFAULT_ORG_EXPORT_RETENTION_DAYS, ORG_EXPORT_RETENTION_CEILING)


ORG_DELETION_GRACE_ENV = "CAI_ORG_DELETION_GRACE_DAYS"
DEFAULT_ORG_DELETION_GRACE_DAYS = 14
ORG_DELETION_GRACE_CEILING = 30


def org_deletion_grace_days() -> int:
    """`CAI_ORG_DELETION_GRACE_DAYS` (mặc định 14, 1–30): số ngày ân hạn từ lúc lên lịch xóa tổ chức tới lúc job xóa vĩnh
    viễn (Spec 113 §3.1). Sai → từ chối khởi động (ADR 007)."""
    return _bounded_int(ORG_DELETION_GRACE_ENV, DEFAULT_ORG_DELETION_GRACE_DAYS, ORG_DELETION_GRACE_CEILING)


# --- Thông báo ngoài app: web push và email (Spec 168) ---

VAPID_PUBLIC_KEY_ENV = "CAI_VAPID_PUBLIC_KEY"
VAPID_PRIVATE_KEY_ENV = "CAI_VAPID_PRIVATE_KEY"
VAPID_SUBJECT_ENV = "CAI_VAPID_SUBJECT"
PUSH_ALLOWED_HOSTS_ENV = "CAI_PUSH_ALLOWED_HOSTS"
# Dịch vụ push của Chrome/Android, Firefox, Safari/iOS, Edge (Spec 168 §4); `*.` = mọi host con.
DEFAULT_PUSH_ALLOWED_HOSTS = ("fcm.googleapis.com", "updates.push.services.mozilla.com", "*.push.apple.com",
                              "*.notify.windows.com")
NOTIFY_PUSH_DELAY_ENV = "CAI_NOTIFY_PUSH_DELAY_SECONDS"
NOTIFY_EMAIL_DELAY_ENV = "CAI_NOTIFY_EMAIL_DELAY_SECONDS"
NOTIFY_INTERVAL_ENV = "CAI_NOTIFY_INTERVAL_SECONDS"
# Đang dùng cAI ở thiết bị khác thì push đợi 3 phút; email khi 15 phút vẫn chưa đọc (Spec 168 §3).
DEFAULT_NOTIFY_PUSH_DELAY_SECONDS = 180
DEFAULT_NOTIFY_EMAIL_DELAY_SECONDS = 900
NOTIFY_PUSH_DELAY_CEILING = 3600
NOTIFY_EMAIL_DELAY_CEILING = 6 * 3600
# Nhịp worker xét thông báo chưa đọc để gửi push/email (Spec 168 §3).
DEFAULT_NOTIFY_INTERVAL_SECONDS = 15
NOTIFY_INTERVAL_CEILING = 300
APP_BASE_URL_ENV = "CAI_APP_BASE_URL"
_HOST_PATTERN = re.compile(r"^(\*\.)?[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)*$")


@dataclass(frozen=True)
class WebPushSettings:
    """Khóa VAPID (RFC 8292) của deployment: `public_key` là điểm P-256 không nén, `private_key` là số bí mật 32 byte, cả
    hai base64url. `private_key` là secret: không log, không đưa vào lỗi/response."""

    public_key: str
    private_key: str = field(repr=False)
    subject: str
    allowed_hosts: tuple[str, ...]


def push_allowed_hosts() -> tuple[str, ...]:
    """`CAI_PUSH_ALLOWED_HOSTS` (phẩy ngăn cách; trống = bốn dịch vụ push lớn): host endpoint push được nhận và được gọi
    tới, để server không POST tới URL tùy ý (SSRF). Sai dạng → từ chối khởi động."""
    raw = os.environ.get(PUSH_ALLOWED_HOSTS_ENV, "").strip()
    if not raw:
        return DEFAULT_PUSH_ALLOWED_HOSTS
    hosts = tuple(item.strip().lower() for item in raw.split(",") if item.strip())
    if not hosts or any(not _HOST_PATTERN.match(host) for host in hosts):
        raise ConfigurationError(f"{PUSH_ALLOWED_HOSTS_ENV} phải là danh sách host, phẩy ngăn cách (`*.` cho host con)")
    return hosts


def web_push_settings() -> WebPushSettings | None:
    """None = web push tắt (không đặt khóa VAPID): API báo `enabled: false`, web ẩn phần thiết bị. Đặt một nửa, khóa sai
    dạng, khóa công khai không khớp khóa bí mật, hoặc `CAI_VAPID_SUBJECT` không phải `mailto:`/`https://` → từ chối khởi
    động (ADR 007). Tạo cặp khóa: `python -m notify vapid-keys`."""
    public = os.environ.get(VAPID_PUBLIC_KEY_ENV, "").strip()
    private = os.environ.get(VAPID_PRIVATE_KEY_ENV, "").strip()
    if not public and not private:
        return None
    if not (public and private):
        raise ConfigurationError(f"cần đặt cả {VAPID_PUBLIC_KEY_ENV} và {VAPID_PRIVATE_KEY_ENV}")
    from notify.push import check_vapid_keys  # cryptography chỉ nạp khi bật push

    check_vapid_keys(public, private)
    subject = os.environ.get(VAPID_SUBJECT_ENV, "").strip()
    if not (subject.startswith("mailto:") and "@" in subject) and not subject.startswith("https://"):
        raise ConfigurationError(f"{VAPID_SUBJECT_ENV} phải là mailto:<email> hoặc https://<trang liên hệ>")
    return WebPushSettings(public_key=public, private_key=private, subject=subject, allowed_hosts=push_allowed_hosts())


def notify_push_delay_seconds() -> int:
    """`CAI_NOTIFY_PUSH_DELAY_SECONDS` (mặc định 180, tối đa 3600): người nhận đang dùng cAI ở thiết bị khác thì push đợi
    chừng này kể từ lúc tạo thông báo, và chỉ gửi nếu vẫn chưa đọc."""
    return _bounded_int(NOTIFY_PUSH_DELAY_ENV, DEFAULT_NOTIFY_PUSH_DELAY_SECONDS, NOTIFY_PUSH_DELAY_CEILING)


def notify_interval_seconds() -> int:
    """`CAI_NOTIFY_INTERVAL_SECONDS` (mặc định 15, tối đa 300): nhịp vòng gửi thông báo của worker. E2E đặt 2 để test push
    không phải chờ vòng."""
    return _bounded_int(NOTIFY_INTERVAL_ENV, DEFAULT_NOTIFY_INTERVAL_SECONDS, NOTIFY_INTERVAL_CEILING)


def notify_email_delay_seconds() -> int:
    """`CAI_NOTIFY_EMAIL_DELAY_SECONDS` (mặc định 900, tối đa 6 giờ): email chỉ đi khi thông báo đã tạo chừng này mà vẫn
    chưa đọc."""
    return _bounded_int(NOTIFY_EMAIL_DELAY_ENV, DEFAULT_NOTIFY_EMAIL_DELAY_SECONDS, NOTIFY_EMAIL_DELAY_CEILING)


def app_base_url() -> str:
    """Origin của web để dựng link trong email (`CAI_APP_BASE_URL`, vd `https://cai.hcao.site`). Trống → origin của
    `CAI_GOOGLE_SIGNIN_REDIRECT_URI` (cùng origin với web), không có thì `http://localhost:5173`. Phải là URL http(s)
    tuyệt đối không path/query; `http` chỉ ở local/test."""
    raw = os.environ.get(APP_BASE_URL_ENV, "").strip().rstrip("/")
    source = APP_BASE_URL_ENV
    if not raw:
        source = GOOGLE_SIGNIN_REDIRECT_URI_ENV
        parts = urlsplit(os.environ.get(GOOGLE_SIGNIN_REDIRECT_URI_ENV, "").strip() or DEFAULT_GOOGLE_SIGNIN_REDIRECT_URI)
        raw = f"{parts.scheme}://{parts.netloc}"
    parts = urlsplit(raw)
    if parts.scheme not in {"http", "https"} or not parts.netloc or parts.path or parts.query or parts.fragment:
        raise ConfigurationError(f"{source} phải là origin http(s) tuyệt đối (vd https://cai.example.com)")
    if parts.scheme == "http" and deployment_environment() not in {"local", "test"}:
        raise ConfigurationError(f"{source} phải là https ngoài CAI_ENV local/test")
    return f"{parts.scheme}://{parts.netloc}"
