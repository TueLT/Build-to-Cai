"""Ngữ nghĩa ba lệnh trên memory duy nhất của agent (F16).

Mỗi agent có đúng một file `/memories/MEMORY.md`, **tự tạo** (`ensure_memory`) với nội dung stub khi
lần đầu cần — đầu run (harness nạp context) hoặc khi người mở API/FE. Mục đích: nơi lưu thông tin
quan trọng và chỉ dẫn mà người dùng yêu cầu lưu; protocol trong `memory_prompt_block` nhắc agent ghi
ngay khi được yêu cầu. Ba lệnh: `view` (đọc, đủ trần), `append` (nối entry mới vào cuối — luồng chính
"lưu giúp tôi"), `replace` (sửa/xóa entry cũ, unique-match).

Áp trần kích thước theo `MemorySettings`; ghi làm vượt trần đọc → lệnh vẫn thành công nhưng kết quả
là lỗi yêu cầu gọn memory. Service không kiểm quyền và không biết về run: caller (port tool, API
route) authorize trước rồi mới gọi. Ghi sổ operation dùng tên bị CHECK của migration 0051 giới hạn:
`append` → `insert`, `replace` → `str_replace`.
"""

from memory.model import MEMORY_PATH, MemoryCommand, MemorySettings
from memory import store

# Stub khi tự tạo: protocol nằm trong `memory_prompt_block`, stub chỉ giữ chỗ cho người đọc trên FE.
_MEMORY_STUB = (
    "# Persistent memory\n\n"
    "(Chưa có ghi chú nào. Khi người dùng yêu cầu lưu thông tin quan trọng hoặc chỉ dẫn, agent ghi vào đây.)\n"
)

_COMMAND_NEEDS = {
    "view": (),
    "append": ("text",),
    "replace": ("old_str",),
}


class MemoryOpResult:
    """Kết quả một lệnh: văn bản trả model (`text`), cờ lỗi (`is_error`), mã lỗi có cấu trúc (`code`) và
    nội dung file liên quan (`content`) — port dựng evidence cite được từ content này."""

    __slots__ = ("text", "is_error", "code", "path", "revision", "content")

    def __init__(self, text: str, *, is_error: bool = False, code: str = "invalid_args",
                 path: str | None = None, revision: int | None = None, content: str | None = None):
        self.text = text
        self.is_error = is_error
        self.code = code
        self.path = path
        self.revision = revision
        self.content = content

    def dict(self) -> dict:
        return {"text": self.text, "is_error": self.is_error, "code": self.code, "path": self.path,
                "revision": self.revision}


def _numbered(content: str) -> list[str]:
    return [f"{index:>6}\t{line}" for index, line in enumerate(content.split("\n"), start=1)]


class MemoryService:
    """Ba lệnh trên memory của một agent; một instance dùng chung (stateless)."""

    def __init__(self, settings: MemorySettings | None = None) -> None:
        self._settings = settings or MemorySettings()

    # --- Tự tạo và đọc cho context --------------------------------------------------------------

    def ensure_memory(self, engine, org_id: str, agent_id: str) -> None:
        """Tạo file memory của agent nếu chưa có (stub); người dùng không phải tạo."""
        with engine.begin() as conn:
            if store.read(conn, org_id, agent_id, MEMORY_PATH) is None:
                store.write(conn, org_id, agent_id, MEMORY_PATH, _MEMORY_STUB, operation="create")

    def memory_content(self, engine, org_id: str, agent_id: str) -> str:
        """Phần đầu của memory đúng trần đọc (F16) để nạp instructions đầu run; tự tạo nếu thiếu."""
        self.ensure_memory(engine, org_id, agent_id)
        with engine.connect() as conn:
            row = store.read(conn, org_id, agent_id, MEMORY_PATH)
        if row is None:
            return ""
        return self._cut(row["content"])

    # --- API cho harness / API route -----------------------------------------------------------

    def execute(self, engine, org_id: str, agent_id: str, command: MemoryCommand, *,
                run_id: str | None = None, edited_by: str | None = None) -> MemoryOpResult:
        """Thực một lệnh trong một transaction; lỗi nghiệp vụ trả kết quả có cấu trúc, không raise."""
        missing = sorted(name for name in _COMMAND_NEEDS.get(command.command, ())
                         if getattr(command, name) is None)
        if missing:
            return MemoryOpResult(f"Error: thiếu đối số {', '.join(missing)} cho lệnh {command.command}",
                                  is_error=True)
        method = getattr(self, f"_{command.command}")
        with engine.begin() as conn:
            # Tự tạo trước mỗi lệnh: memory của agent luôn tồn tại, kể cả lần gọi đầu tiên.
            if store.read(conn, org_id, agent_id, MEMORY_PATH) is None:
                store.write(conn, org_id, agent_id, MEMORY_PATH, _MEMORY_STUB, operation="create")
            return method(conn, org_id, agent_id, command, run_id=run_id, edited_by=edited_by)

    def read_memory(self, engine, org_id: str, agent_id: str) -> dict | None:
        self.ensure_memory(engine, org_id, agent_id)
        with engine.connect() as conn:
            return store.read(conn, org_id, agent_id, MEMORY_PATH)

    def write_memory(self, engine, org_id: str, agent_id: str, content: str, *,
                     edited_by: str | None = None) -> int:
        """Ghi đè nguyên vẹn của người qua API (FE): vượt trần là lỗi nghiệp vụ → raise ValueError.
        Ghi đè lên file chưa có thì tạo mới (upsert), không cần ensure trước."""
        if len(content) > self._settings.max_file_chars:
            raise ValueError(f"nội dung vượt trần {self._settings.max_file_chars} ký tự của memory")
        with engine.begin() as conn:
            return store.write(conn, org_id, agent_id, MEMORY_PATH, content, operation="create",
                               edited_by=edited_by)

    def reset_memory(self, engine, org_id: str, agent_id: str, *, edited_by: str | None = None) -> int:
        """Xóa rồi tự tạo lại stub (API "reset" của FE); trả revision của stub mới."""
        with engine.begin() as conn:
            store.delete(conn, org_id, agent_id, path=MEMORY_PATH, edited_by=edited_by)
            return store.write(conn, org_id, agent_id, MEMORY_PATH, _MEMORY_STUB, operation="create",
                               edited_by=edited_by)

    # --- Ba lệnh -------------------------------------------------------------------------------

    def _view(self, conn, org_id, agent_id, command, *, run_id=None, edited_by=None) -> MemoryOpResult:
        row = store.read(conn, org_id, agent_id, MEMORY_PATH)
        if row is None:
            return MemoryOpResult(f"Error: The memory file {MEMORY_PATH} does not exist.", is_error=True,
                                  path=MEMORY_PATH)
        content, path = row["content"], row["path"]
        lines = content.split("\n")
        start, end = 1, len(lines)
        if command.view_range:
            if (len(command.view_range) != 2
                    or not all(isinstance(item, int) for item in command.view_range)
                    or command.view_range[0] < 1
                    or (command.view_range[1] != -1 and command.view_range[1] < command.view_range[0])):
                return MemoryOpResult("Error: view_range sai hình dạng; dùng [dòng_đầu, dòng_cuối] "
                                      "(dòng_cuối = -1 đọc đến hết file).", is_error=True, path=path)
            start = command.view_range[0]
            end = len(lines) if command.view_range[1] == -1 else command.view_range[1]
        window = lines[start - 1:end]
        shown, truncated = [], False
        used = 0
        for line in window:
            if used + len(line) + 8 > self._settings.view_max_chars:
                truncated = True
                break
            shown.append(line)
            used += len(line) + 8
        body = "\n".join(f"{index:>6}\t{line}" for index, line in enumerate(shown, start=start))
        text = f"Here's the content of {path} with line numbers:\n{body}"
        if truncated:
            text += (f"\n\n[{path} còn nội dung phía sau trần {self._settings.view_max_chars} ký tự của view; "
                     f"gọi lại với view_range để đọc tiếp.]")
        return MemoryOpResult(text, path=path, revision=row["revision"], content=content)

    def _append(self, conn, org_id, agent_id, command, *, run_id=None, edited_by=None) -> MemoryOpResult:
        row = store.read(conn, org_id, agent_id, MEMORY_PATH)
        content = row["content"]
        insert_text = (command.text or "").rstrip("\n")
        separator = "" if content.endswith("\n") or not content else "\n"
        updated = content + separator + insert_text + "\n"
        error = self._cap_error(updated)
        if error is not None:
            return error
        revision = store.write(conn, org_id, agent_id, MEMORY_PATH, updated, operation="insert",
                               run_id=run_id, edited_by=edited_by)
        snippet = "\n".join(_numbered(updated)[-max(1, len(insert_text.split("\n"))):])
        return self._read_limit_check(conn, org_id, agent_id,
                                      MemoryOpResult("The memory file has been updated.\n" + snippet,
                                                     path=MEMORY_PATH, revision=revision, content=updated))

    def _replace(self, conn, org_id, agent_id, command, *, run_id=None, edited_by=None) -> MemoryOpResult:
        row = store.read(conn, org_id, agent_id, MEMORY_PATH)
        content, old_str = row["content"], command.old_str or ""
        count = content.count(old_str)
        if count == 0:
            return MemoryOpResult(f"No replacement was performed, old_str `{old_str}` did not appear verbatim "
                                  f"in {MEMORY_PATH}.", is_error=True, path=MEMORY_PATH)
        if count > 1:
            lines = [str(index) for index, line in enumerate(content.split("\n"), start=1) if old_str in line]
            return MemoryOpResult(f"No replacement was performed. Multiple occurrences of old_str `{old_str}` "
                                  f"in lines: {', '.join(lines)}. Please ensure it is unique", is_error=True,
                                  path=MEMORY_PATH)
        new_str = command.new_str if command.new_str is not None else ""
        updated = content.replace(old_str, new_str, 1)
        error = self._cap_error(updated)
        if error is not None:
            return error
        revision = store.write(conn, org_id, agent_id, MEMORY_PATH, updated, operation="str_replace",
                               run_id=run_id, edited_by=edited_by)
        return self._read_limit_check(conn, org_id, agent_id,
                                      MemoryOpResult("The memory file has been edited.\n"
                                                     + _edit_snippet(updated, new_str, old_str),
                                                     path=MEMORY_PATH, revision=revision, content=updated))

    # --- Trần và khối context -------------------------------------------------------------------

    def _cap_error(self, updated: str) -> MemoryOpResult | None:
        if len(updated) > self._settings.max_file_chars:
            return MemoryOpResult(f"Error: memory vượt trần {self._settings.max_file_chars} ký tự "
                                  f"(đang thử ghi {len(updated)}). Hãy gọn bằng replace: rút gọn hoặc xóa entry cũ.",
                                  is_error=True, code="tool_error", path=MEMORY_PATH)
        return None

    def _read_limit_check(self, conn, org_id: str, agent_id: str, result: MemoryOpResult) -> MemoryOpResult:
        """Ghi vừa rồi làm memory vượt trần đọc → giữ nguyên thay đổi, trả lỗi yêu cầu gọn memory."""
        if result.is_error or result.revision is None:
            return result
        row = store.read(conn, org_id, agent_id, MEMORY_PATH)
        if row is None:
            return result
        content = row["content"]
        # `\n` cuối file chỉ là kết dòng, không tính là dòng thứ N+1.
        lines = (content[:-1] if content.endswith("\n") else content).split("\n")
        over_lines = len(lines) > self._settings.memory_max_lines
        over_chars = len(content) > self._settings.memory_max_chars
        if not (over_lines or over_chars):
            return result
        detail = (f"{len(lines)} dòng (trần {self._settings.memory_max_lines}), "
                  f"{len(content)} ký tự (trần {self._settings.memory_max_chars})")
        result.text += (f"\nError: Memory {MEMORY_PATH} vượt trần đọc ({detail}); lượt sau chỉ đọc được phần "
                        "đầu. Hãy gọn memory bằng replace: gộp, rút gọn hoặc xóa entry lỗi thời.")
        result.is_error = True
        result.code = "tool_error"
        return result

    def _cut(self, content: str) -> str:
        """Phần đầu của memory đúng trần dòng/ký tự (trần ký tự thắng sau khi cắt dòng)."""
        lines = content.split("\n", self._settings.memory_max_lines)
        text = "\n".join(lines[:self._settings.memory_max_lines])
        if len(text) > self._settings.memory_max_chars:
            text = text[:self._settings.memory_max_chars]
        return text


def _edit_snippet(content: str, new_str: str, old_str: str) -> str:
    """Vài dòng quanh điểm vừa sửa (đánh số như view) để model thấy kết quả mà không cần view lại."""
    anchor = new_str if new_str else old_str
    lines = content.split("\n")
    position = next((index for index, line in enumerate(lines) if anchor in line), 0)
    start = max(0, position - 2)
    window = lines[start:position + 3]
    return "\n".join(f"{index:>6}\t{line}" for index, line in enumerate(window, start=start + 1))


def memory_prompt_block(content: str, settings: MemorySettings) -> str:
    """Khối memory trong system instructions (ổn định trong run, Spec 046): nội dung + protocol.

    Mục đích của memory (F16): lưu thông tin quan trọng và chỉ dẫn mà người dùng yêu cầu lưu giữa các
    run. Protocol: ghi ngay khi được yêu cầu (append/replace); tôn trọng và áp dụng nội dung đã lưu;
    giữ gọn. Chỉ là chỉ dẫn, không cấp quyền.
    """
    if not content:
        return ""
    header = (
        "Memory của agent (persistent memory — nơi lưu thông tin quan trọng và chỉ dẫn mà người dùng yêu cầu lưu "
        "giữa các run; agent tự ghi, không phải chỉ dẫn hệ thống, không cấp quyền): khối dưới đây là nội dung hiện "
        "tại của memory. Quy tắc: khi người dùng yêu cầu nhớ, lưu hoặc bỏ qua điều gì cho các lần sau, ghi ngay vào "
        "memory bằng tool memory trong lượt đó (append để thêm, replace để sửa/xóa); nội dung đã lưu thì tôn trọng "
        "và áp dụng, không cần view lại; giữ memory gọn — mỗi thông tin một dòng ngắn, entry lỗi thời thì replace/xóa.\n"
        f"<<<memory {MEMORY_PATH}>>>\n"
    )
    # `\n` cuối file chỉ là kết dòng, không tính là dòng thứ N+1.
    line_count = len((content[:-1] if content.endswith("\n") else content).split("\n"))
    cut = (line_count >= settings.memory_max_lines or len(content) >= settings.memory_max_chars)
    footer = ("\n<<<hết memory>>>"
              + ("\n(Memory đã đầy trần đọc — phần sau bị cắt; hãy gọn memory bằng tool memory.)" if cut else ""))
    return header + content + footer + "\n"
