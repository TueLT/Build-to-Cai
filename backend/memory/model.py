r"""Model và quy ước của persistent memory (F16) — **một file duy nhất cho mỗi agent**.

Mỗi agent có đúng một file memory `/memories/MEMORY.md` lưu trong DB (`memory_files`, khóa
(org, agent, path) nhưng path luôn là hằng `MEMORY_PATH` — không có file thứ hai, không thư mục ảo).
File được **tự tạo** lần đầu cần (`MemoryService.ensure_memory`: đầu run hoặc khi người mở API/FE),
người dùng không phải tạo. Mục đích của memory là nơi lưu **thông tin quan trọng và chỉ dẫn mà
người dùng yêu cầu lưu** giữa các run.

Model nhìn thấy một tool `memory` với ba lệnh, không cần `path` (path là hằng của agent):

- `view` — đọc nội dung với số dòng (trần theo `MemorySettings`), hỗ trợ `view_range`;
- `append` — nối `text` vào cuối memory (luồng chính "lưu giúp tôi điều này");
- `replace` — sửa `old_str` → `new_str` (unique-match) để sửa/xóa entry cũ.

Phần đầu của memory (đúng trần đọc) được harness nạp vào instructions đầu run; phần vượt trần model
đọc on-demand bằng `view`. Trần thô đối số văn bản ở lớp schema (lớp service mới áp trần store thật).
"""

from dataclasses import dataclass
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# Path canonical của file memory duy nhất của mỗi agent (cũng là nhãn nguồn `memory:<path>@<revision>`).
MEMORY_PATH = "/memories/MEMORY.md"
MAX_TEXT_CHARS = 200_000

MemoryCommandName = Literal["view", "append", "replace"]


class MemoryCommand(BaseModel):
    """Một lệnh trên memory của agent; schema của đối số model gọi tool `memory`.

    Không có `path`: memory của agent là một file duy nhất nên lệnh luôn tác động lên đúng file đó.
    Structured output strict của protocol decision bọc lại ở `_MemoryQueryDecision` (openai_model) —
    model ở đây là nguồn schema chuẩn cho ToolDefinition và outcome.
    """

    model_config = ConfigDict(extra="forbid", frozen=True)

    command: MemoryCommandName
    view_range: list[int] | None = Field(default=None, description=(
        "Chỉ với view: [dòng_đầu, dòng_cuối] đếm từ 1; dòng_cuối = -1 đọc đến hết file."))
    text: str | None = Field(default=None, max_length=MAX_TEXT_CHARS,
                             description="Chỉ với append: nội dung nối vào cuối memory.")
    old_str: str | None = Field(default=None, max_length=MAX_TEXT_CHARS,
                                description="Chỉ với replace: văn bản cần thay, phải xuất hiện đúng một lần trong memory.")
    new_str: str | None = Field(default=None, max_length=MAX_TEXT_CHARS,
                                description="replace: văn bản thay thế; bỏ trống/null = xóa old_str.")


@dataclass(frozen=True)
class MemorySettings:
    """Trần memory của một agent (env, F16): kích thước file và trần đọc khối nạp vào instructions.

    Trần đọc (`memory_max_lines`/`memory_max_chars`) là phần đầu của memory được đưa vào context đầu
    run; vượt trần thì phần sau chỉ đọc được bằng `view`, và lần ghi làm vượt trần sẽ trả lỗi yêu cầu
    gọn memory.
    """

    max_file_chars: int = 65_536
    memory_max_lines: int = 200
    memory_max_chars: int = 25_600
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
            memory_max_lines=_int("CAI_MEMORY_MAX_LINES", cls.memory_max_lines),
            memory_max_chars=_int("CAI_MEMORY_MAX_CHARS", cls.memory_max_chars),
            view_max_chars=_int("CAI_MEMORY_VIEW_MAX_CHARS", cls.view_max_chars),
        )


def memory_tool_parameters() -> dict[str, Any]:
    """JSON Schema đối số của tool `memory` cho ToolDefinition (nguồn thật là model này)."""
    return MemoryCommand.model_json_schema()
