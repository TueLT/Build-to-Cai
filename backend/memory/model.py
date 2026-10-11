r"""Model và quy ước của persistent memory (F16, clone cơ chế memory của Claude).

Memory là **kho file ảo** theo (org, agent): mỗi file một bản ghi DB với path chuẩn hóa bên dưới thư mục
gốc ảo `/memories` (không đụng filesystem). Model nhìn thấy đúng một tool `memory` với sáu lệnh
`view`/`create`/`str_replace`/`insert`/`delete`/`rename` — cùng behavior và chuỗi trả về tham chiếu của
Claude. Chỉ mục `MEMORY.md` là một file thường trong kho; harness cắt phần đầu đưa vào instructions đầu
run (trần dòng/ký tự), file chi tiết model tự đọc on-demand bằng `view`.

Path luôn được chuẩn hóa trước khi chạm store: bắt buộc nằm trong `/memories`, chặn traversal
(`..`, `\`, chuỗi encode `%2e`), ẩn segment (`.` đầu) và ký tự `@` (dùng trong ID nguồn
`memory:<path>@<revision>`). Store là DB nên traversal không chạm được dữ liệu ngoài, nhưng vẫn chặn để
giữ ngữ nghĩa và nhãn nguồn sạch.
"""

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

MEMORY_ROOT = "/memories"
# Spec 063 §3 (C6): hai kho dưới gốc ảo — `shared/` = kiến thức làm việc của agent (ai dùng agent cũng thấy), `user/` = sở
# thích riêng của requester hiện tại (chỉ người đó và agent khi làm việc cho người đó; kể cả admin cũng không thấy).
SHARED_ROOT = f"{MEMORY_ROOT}/shared"
USER_ROOT = f"{MEMORY_ROOT}/user"
# Chỉ mục của mỗi kho: phần đầu (trần theo `MemorySettings`) được đưa vào instructions mỗi run;
# phần còn lại model đọc on-demand. Đúng cơ chế `MEMORY.md` của Claude.
INDEX_PATH = f"{SHARED_ROOT}/MEMORY.md"
USER_INDEX_PATH = f"{USER_ROOT}/MEMORY.md"
# Owner của kho chung (cột `owner_id`).
SHARED_OWNER = ""
MAX_PATH_CHARS = 512
# Trần thô đối số văn bản ở lớp schema (lớp service mới áp trần store thật).
MAX_TEXT_CHARS = 200_000

MemoryCommandName = Literal["view", "create", "str_replace", "insert", "delete", "rename"]


class MemoryCommand(BaseModel):
    """Một lệnh trên kho memory; schema của đối số model gọi tool `memory`.

    Cùng hình dạng với tool `memory` của Claude: `rename` dùng `old_path`/`new_path`, các lệnh khác dùng
    `path`. Structured output strict của protocol decision bị bọc lại ở `_MemoryQueryDecision`
    (openai_model) — model ở đây là nguồn schema chuẩn cho ToolDefinition và outcome.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    command: MemoryCommandName
    path: str | None = Field(default=None, max_length=MAX_PATH_CHARS,
                             description=f"Đường dẫn bên dưới {SHARED_ROOT} (chung) hoặc {USER_ROOT} (riêng của requester), "
                                         f"vd {INDEX_PATH}; không dùng cho rename.")
    view_range: list[int] | None = Field(default=None, description=(
        "Chỉ với view file: [dòng_đầu, dòng_cuối] đếm từ 1; dòng_cuối = -1 đọc đến hết file."))
    file_text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS, description="Chỉ với create: nội dung file.")
    old_str: str | None = Field(default=None, max_length=MAX_TEXT_CHARS,
                                description="Chỉ với str_replace: văn bản cần thay, phải xuất hiện đúng một lần.")
    new_str: str | None = Field(default=None, max_length=MAX_TEXT_CHARS,
                                description="str_replace: văn bản thay thế; bỏ trống/null = xóa old_str.")
    insert_line: int | None = Field(default=None, description=(
        "Chỉ với insert: chèn insert_text SAU dòng này (đếm từ 1); 0 = chèn đầu file."))
    insert_text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS, description="Chỉ với insert: nội dung chèn.")
    old_path: str | None = Field(default=None, max_length=MAX_PATH_CHARS, description="Chỉ với rename: path hiện tại.")
    new_path: str | None = Field(default=None, max_length=MAX_PATH_CHARS, description="Chỉ với rename: path đích mới.")


class InvalidMemoryPath(ValueError):
    """Path không nằm trong `/memories` hoặc sai hình dạng; caller trả lỗi có cấu trúc cho model."""


def normalize_memory_path(raw: str | None, *, required: bool = True) -> str:
    """Chuẩn hóa path của kho memory ảo; sai → `InvalidMemoryPath`.

    Quy tắc: bắt đầu bằng `/memories` (đúng thư mục gốc hoặc bên dưới nó), không `..`, không `\\`, không
    chuỗi encode traversal (`%2e`, `%2f` — kể cả viết hoa), không segment ẩn (bắt đầu bằng `.`), không
    `//`, không đuôi `/` (trừ gốc), không `@` (xung đột ID nguồn). Trả path canonical.
    """
    if raw is None or not raw.strip():
        if required:
            raise InvalidMemoryPath("path bắt buộc cho lệnh này")
        raise InvalidMemoryPath("path thiếu")
    path = raw.strip()
    if len(path) > MAX_PATH_CHARS:
        raise InvalidMemoryPath(f"path dài quá {MAX_PATH_CHARS} ký tự")
    lowered = path.lower()
    if "%2e" in lowered or "%2f" in lowered or "\\" in path:
        raise InvalidMemoryPath("path chứa chuỗi encode hoặc dấu \\ không được phép")
    if path != MEMORY_ROOT and not path.startswith(f"{MEMORY_ROOT}/"):
        raise InvalidMemoryPath(f"path phải là {MEMORY_ROOT} hoặc nằm bên dưới {MEMORY_ROOT}/")
    if "@" in path:
        raise InvalidMemoryPath("path không được chứa '@'")
    segments = path.split("/")
    if any(segment == ".." for segment in segments):
        raise InvalidMemoryPath("path không được chứa '..'")
    if any(segment.startswith(".") for segment in segments[1:]):
        raise InvalidMemoryPath("path không được chứa segment ẩn")
    if "node_modules" in segments[1:]:
        raise InvalidMemoryPath("path không được chứa 'node_modules'")
    if path != MEMORY_ROOT and (path.endswith("/") or "//" in path):
        raise InvalidMemoryPath("path sai hình dạng")
    return path


def is_index(path: str) -> bool:
    return path in (INDEX_PATH, USER_INDEX_PATH)


@dataclass(frozen=True)
class MemorySettings:
    """Trần kho memory của một agent (env, F16): kích thước file, tổng kho và trần chỉ mục.

    Mặc định bám Claude: chỉ mục 200 dòng / 25KB; view cắt ở 16.000 ký tự.
    """

    max_file_chars: int = 65_536
    max_total_chars: int = 1_048_576
    index_max_lines: int = 200
    index_max_chars: int = 25_600
    view_max_chars: int = 16_000

    @classmethod
    def from_env(cls, env: dict[str, str] | None = None) -> "MemorySettings":
        import os

        source = os.environ if env is None else env

        def _int(name: str, default: int) -> int:
            try:
                return int(source.get(name, "") or default)
            except ValueError:
                return default

        return cls(
            max_file_chars=_int("CAI_MEMORY_MAX_FILE_CHARS", cls.max_file_chars),
            max_total_chars=_int("CAI_MEMORY_MAX_TOTAL_CHARS", cls.max_total_chars),
            index_max_lines=_int("CAI_MEMORY_INDEX_MAX_LINES", cls.index_max_lines),
            index_max_chars=_int("CAI_MEMORY_INDEX_MAX_CHARS", cls.index_max_chars),
            view_max_chars=_int("CAI_MEMORY_VIEW_MAX_CHARS", cls.view_max_chars),
        )


def memory_tool_parameters() -> dict[str, Any]:
    """JSON Schema đối số của tool `memory` cho ToolDefinition (nguồn thật là model này)."""
    return MemoryCommand.model_json_schema()
