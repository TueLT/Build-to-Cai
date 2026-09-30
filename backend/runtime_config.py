"""Đọc thông số vận hành từ environment; uv nạp .env, không tự đọc secret ở đây."""

import math
import os
from urllib.parse import quote, urlsplit


class ConfigurationError(RuntimeError):
    pass


def positive_number(name: str, *, integer: bool = False, default: str | None = None):
    raw = os.environ.get(name, default)
    if raw is None:
        raise ConfigurationError(f"Chưa đặt {name}; xem .env.example")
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
# `test` chỉ dùng cho pytest/E2E. `demo`: deployment dùng thử có đăng nhập demo (X-Dev-User) và
# config editor, BẮT BUỘC đặt sau access gate (Cloudflare Access / basic auth). `production` chặn cả hai.
ENVIRONMENTS = ("local", "test", "demo", "production")
# Môi trường được bật nhận diện tạm (demo login) và config editor lưu trực tiếp.
DEMO_FEATURE_ENVIRONMENTS = frozenset({"local", "test", "demo"})


def deployment_environment() -> str:
    """`CAI_ENV` bắt buộc cho API và worker; không có mặc định để môi trường thật không vô tình
    chạy như local (nhận diện tạm `X-Dev-User`, config editor demo)."""
    value = os.environ.get(ENVIRONMENT_ENV)
    if not value:
        raise ConfigurationError(f"Chưa đặt {ENVIRONMENT_ENV} ({' | '.join(ENVIRONMENTS)}); xem .env.example")
    if value not in ENVIRONMENTS:
        raise ConfigurationError(f"{ENVIRONMENT_ENV} phải là một trong: {', '.join(ENVIRONMENTS)}")
    return value


def demo_features_allowed() -> bool:
    """Demo login và config editor chỉ chạy ở local/test/demo; `production` luôn chặn."""
    return deployment_environment() in DEMO_FEATURE_ENVIRONMENTS


# --- Chỗ nối tracing (Spec 013 §4) ---

TRACING_ENABLED_ENV = "CAI_TRACING_ENABLED"
TRACE_URL_TEMPLATE_ENV = "CAI_TRACE_URL_TEMPLATE"
TRACE_ID_PLACEHOLDER = "{trace_id}"
# Biến môi trường tự bật tracing của LangChain/LangSmith. `langsmith` có sẵn qua dependency bắc cầu của
# LangGraph, nên khi cAI tắt tracing thì các biến này bị ép `false` để không gì được gửi ra ngoài.
EXTERNAL_TRACING_ENVS = ("LANGSMITH_TRACING", "LANGSMITH_TRACING_V2", "LANGCHAIN_TRACING_V2", "LANGCHAIN_TRACING")


def tracing_enabled() -> bool:
    """`CAI_TRACING_ENABLED` (mặc định `false`). `true` chưa được hỗ trợ: gửi trace ra ngoài cần spec và
    chính sách dữ liệu riêng (Spec 013 §4), nên API/worker từ chối khởi động thay vì bật nửa vời."""
    raw = os.environ.get(TRACING_ENABLED_ENV, "").strip().lower()
    if raw in {"", "false", "0"}:
        return False
    if raw in {"true", "1"}:
        raise ConfigurationError(
            f"{TRACING_ENABLED_ENV}=true chưa được hỗ trợ: gửi trace ra ngoài cần spec và chính sách dữ liệu riêng")
    raise ConfigurationError(f"{TRACING_ENABLED_ENV} phải là true hoặc false")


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
    """Link "Mở trace" của một run; None khi chưa cấu hình template."""
    template = trace_url_template()
    return None if template is None else template.replace(TRACE_ID_PLACEHOLDER, quote(trace_id, safe=""))


def apply_tracing_policy() -> None:
    """Gọi lúc API/worker khởi động: validate hai biến tracing và tắt tracing tự động của LangSmith."""
    tracing_enabled()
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


# --- Budget lượt model (Spec 015 §2); runner và trang Cài đặt (Spec 032, trần của org) dùng chung ---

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


def reasoning_summary_max_chars() -> int:
    """`CAI_REASONING_SUMMARY_MAX_CHARS` (mặc định 8000, tối đa 50000): độ dài tối đa của tóm tắt lưu theo bước."""
    value = positive_number(REASONING_SUMMARY_MAX_CHARS_ENV, integer=True,
                            default=str(DEFAULT_REASONING_SUMMARY_MAX_CHARS))
    if value > REASONING_SUMMARY_MAX_CHARS_CEILING:
        raise ConfigurationError(f"{REASONING_SUMMARY_MAX_CHARS_ENV} không được vượt {REASONING_SUMMARY_MAX_CHARS_CEILING}")
    return value
