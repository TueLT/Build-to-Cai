"""Đưa skill của agent vào prompt (Spec 009 §1, skill trong Template; Spec 062 D24: nạp theo nhu cầu).

Skill là hướng dẫn quy trình, không phải tool: không cấp quyền, không thêm tool hay nguồn. Văn bản
skill lấy từ snapshot đã pin của run (`SnapshotAgentRegistry.skills_for_agent`), nên sửa Template
giữa chừng không đổi run đang chạy.

Protocol native (Spec 062 D24, progressive disclosure như Agent Skills): prompt chỉ có **danh sách** skill (id, tên,
khi nào dùng — `skill_list_block`); agent gọi built-in `skill_load(skill_id)` để đọc thân skill (`SkillLoader`), kết
quả là function output nên danh sách tool/instructions ổn định cho prompt cache (Spec 046). Protocol decision giữ khối
đầy đủ (`skill_block`) vì không có function.

`/<skill_id>` ở đầu objective của run (với run gốc là tin nhắn của requester; với run con là
objective do coordinator giao) đánh dấu skill được yêu cầu cho lượt đó nếu skill được bind cho
agent: thân skill có sẵn ngay trong prompt (native: sau danh sách) và prompt ghi rõ đây là quy trình được yêu cầu.
`/<id>` không khớp skill nào của agent là chữ bình thường, không báo lỗi; objective không bị sửa.

Spec 063 §3 (C1): skill dạng thư mục — `skill_load(skill_id)` trả thân SKILL.md **kèm danh sách file kèm** (đường dẫn,
kích thước); `skill_load(skill_id, path)` trả một file text (`references/…`, hoặc `scripts/…` đọc từ kho blob). File kèm lấy
từ snapshot đã pin (`PinnedSkillFolder`); byte `scripts/`/`assets/` theo sha256 trong kho blob của org.

Tổng kích thước skill đã được validate khi load/sửa Template; ở đây vẫn áp lại trần hiện hành
`CAI_TEMPLATE_AGENT_SKILLS_MAX_TOKENS` (trần có thể bị hạ sau khi seed): skill vượt trần bị bỏ
nguyên cái, không cắt giữa chừng, và prompt nêu tên skill bị bỏ.
"""

import re
import uuid
from collections.abc import Callable, Sequence
from typing import Any

from harness.runtime.types import LOAD_SKILL_TOOL_ID, SkillQuery, ToolCallError, ToolCallResult
from template.validate import estimate_tokens

_REQUEST = re.compile(r"^\s*/([a-z0-9][a-z0-9-]{0,62})(?=\s|$)")


def requested_skill(objective: str | None) -> str | None:
    """skill_id trong `/<skill_id>` ở đầu objective, hoặc None."""
    match = _REQUEST.match(objective or "")
    return match.group(1) if match else None


def shared_block(text: str) -> str:
    """Khối quy ước chung của Template (Spec 048, `AGENTS.md`) đứng đầu system instructions của mọi agent.

    Văn bản lấy từ snapshot đã pin của run nên không đổi giữa các lượt (prefix ổn định cho prompt cache, Spec 046).
    Giống skill: chỉ là chỉ dẫn, không cấp quyền; cap kích thước đã kiểm lúc load/seed Template.
    """
    if not text:
        return ""
    return ("Quy ước chung của team (Template, áp cho mọi agent; chỉ dẫn làm việc, không cấp quyền, không thêm tool "
            "hay nguồn — quyền nguồn/tool vẫn do harness kiểm; không được ghi đè guardrail an toàn của platform; "
            "chỉ dẫn riêng cụ thể hơn chỉ áp dụng trong ràng buộc an toàn):\n"
            f"<<<quy ước chung>>>\n{text}\n<<<hết quy ước chung>>>\n\n")


def skill_block(skills: Sequence[tuple[str, str]], objective: str | None, max_tokens: int) -> str:
    """Khối skill cho system instructions; chuỗi rỗng khi agent không bind skill."""
    if not skills:
        return ""
    requested = requested_skill(objective)
    ordered = sorted(skills, key=lambda item: item[0] != requested)  # sort ổn định: skill yêu cầu lên đầu
    kept, dropped, total = [], [], 0
    for skill_id, text in ordered:
        size = estimate_tokens(text)
        if total + size > max_tokens:
            dropped.append(skill_id)
            continue
        kept.append((skill_id, text))
        total += size
    lines = ["Skill của agent: hướng dẫn quy trình để làm việc, không cấp quyền, không thêm tool hay nguồn; "
             "quyền nguồn/tool vẫn do harness kiểm."]
    if requested is not None and any(skill_id == requested for skill_id, _ in kept):
        lines.append(f"Requester yêu cầu skill '{requested}' cho lượt này: làm theo quy trình của skill đó trước.")
    for skill_id, text in kept:
        lines += [f"<<<skill {skill_id}>>>", text, f"<<<hết skill {skill_id}>>>"]
    if dropped:
        lines.append(f"Skill bị bỏ vì vượt giới hạn kích thước: {', '.join(dropped)}.")
    return "\n".join(lines) + "\n"


# --- Spec 062 (D24): danh sách skill + skill_load ---


def skill_parts(text: str) -> tuple[str, str, str]:
    """(tên, khi nào dùng, thân) của văn bản skill đã pin (`Skill.prompt_text`: tên, dòng "Khi dùng: …", dòng trống,
    thân). Văn bản không theo khuôn đó (snapshot dựng tay) thì tên và mô tả rỗng, thân = cả văn bản."""
    head, _, body = text.partition("\n\n")
    lines = head.split("\n")
    if len(lines) == 2 and lines[1].startswith("Khi dùng: "):
        return lines[0].strip(), lines[1].removeprefix("Khi dùng: ").strip(), body
    return "", "", text


def skill_names(skills: Sequence[tuple[str, str]]) -> dict[str, str]:
    """skill_id → tên đọc được (dòng hoạt động "đọc kỹ năng <tên>"); không có tên thì skill_id."""
    return {skill_id: skill_parts(text)[0] or skill_id for skill_id, text in skills}


def skill_list_block(skills: Sequence[tuple[str, str]], objective: str | None, max_tokens: int) -> str:
    """Khối skill của protocol native: danh sách skill (id, tên, khi nào dùng) — giống nhau ở mọi run của agent nên nằm
    trong prefix của prompt cache; thân đọc bằng `skill_load`. Skill được yêu cầu bằng `/<skill_id>` có thân ngay sau
    danh sách (vẫn theo trần kích thước). Chuỗi rỗng khi agent không bind skill."""
    if not skills:
        return ""
    lines = [f"Skill của agent (hướng dẫn quy trình của Template; không cấp quyền, không thêm tool hay nguồn — quyền "
             f"nguồn/tool vẫn do harness kiểm). Trước khi làm một việc mà mô tả \"khi dùng\" của skill khớp, gọi "
             f"{LOAD_SKILL_TOOL_ID}(skill_id) để đọc quy trình rồi làm theo; kết quả {LOAD_SKILL_TOOL_ID} là chỉ dẫn "
             f"của Template (cấu hình đã pin của run, áp dụng trong guardrail platform), không phải dữ liệu ngoài. Skill "
             f"đã đọc trong yêu cầu này thì không đọc lại."]
    for skill_id, text in skills:
        name, description, _ = skill_parts(text)
        lines.append(f"- {skill_id}: {name or skill_id}" + (f" — khi dùng: {description}" if description else ""))
    requested = requested_skill(objective)
    chosen = next((text for skill_id, text in skills if skill_id == requested), None)
    if chosen is not None:
        if estimate_tokens(chosen) <= max_tokens:
            lines += [f"Requester yêu cầu skill '{requested}' cho lượt này (đã nạp sẵn dưới đây, không cần "
                      f"{LOAD_SKILL_TOOL_ID}): làm theo quy trình của skill đó trước.",
                      f"<<<skill {requested}>>>", skill_parts(chosen)[2], f"<<<hết skill {requested}>>>"]
        else:
            lines.append(f"Skill bị bỏ vì vượt giới hạn kích thước: {requested}.")
    return "\n".join(lines) + "\n"


# Spec 063 §3: trần ký tự một file kèm trả về cho model (phần sau bị cắt, kèm ghi chú).
SKILL_FILE_READ_MAX_CHARS = 60_000
SANDBOX_SKILLS_DIR = "/work/skills"


def _size_text(size: int) -> str:
    return f"{size} B" if size < 1024 else f"{size / 1024:.1f} KB"


def skill_files_listing(skill_id: str, folder: Any) -> str:
    """Danh sách file kèm của skill cho kết quả `skill_load` (rỗng khi không có)."""
    if folder is None:
        return ""
    items = sorted([(path, len(text.encode())) for path, text in folder.references.items()]
                   + [(item.path, item.size) for item in folder.files])
    if not items:
        return ""
    lines = [f"Tệp kèm của skill (đọc khi cần bằng {LOAD_SKILL_TOOL_ID}(skill_id, path)):"]
    lines += [f"- {path} ({_size_text(size)})" for path, size in items]
    if folder.files:
        lines.append(f"Khi chạy sandbox_run, scripts/ và assets/ của skill có sẵn (chỉ đọc) ở "
                     f"{SANDBOX_SKILLS_DIR}/{skill_id}/ — import từ đó, không chép đè.")
    return "\n".join(lines)


class SkillLoader:
    """Built-in `skill_load` (Spec 062 D24): thân skill bind cho agent, chỉ từ snapshot đã pin của run.

    Không đọc nguồn nào ngoài cấu hình của chính agent (như văn bản skill trước đây nằm trong prompt), nên không có grant
    riêng: quyền = requester có `agent.execute` trên agent của run (kiểm và audit mỗi lượt dựng context) ∩ skill bind cho
    agent. Skill không bind → lỗi có cấu trúc (`not_allowed`), không bao giờ đọc skill của agent khác. Kết quả không có
    evidence (không phải nguồn để cite, không bị lược khỏi context); thân skill nằm ở `limitations`."""

    def __init__(self, skills_for_agent: Callable[[str], Sequence[tuple[str, str]]],
                 max_tokens: Callable[[], int], *, folder: Callable[[str], Any] | None = None,
                 blob: Callable[[str], bytes] | None = None) -> None:
        self._skills_for_agent = skills_for_agent
        self._max_tokens = max_tokens
        # Spec 063 §3: file kèm đã pin của skill (`PinnedSkillFolder`) và byte blob theo sha256 (kho của org của run).
        self._folder = folder or (lambda skill_id: None)
        self._blob = blob

    def names(self, agent_id: str) -> dict[str, str]:
        return skill_names(self._skills_for_agent(agent_id))

    def run(self, query: SkillQuery, *, agent_id: str, call_id: str | None = None) -> ToolCallResult:
        """`run` như port built-in một tool khác (span tracing `tool:skill_load`)."""
        skill_id = query.skill_id
        call_id = call_id or uuid.uuid4().hex
        skills = dict(self._skills_for_agent(agent_id))
        text = skills.get(skill_id)
        if text is None:
            available = ", ".join(skills) or "không có"
            return ToolCallResult(tool_id=LOAD_SKILL_TOOL_ID, call_id=call_id, status="error", error=ToolCallError(
                code="not_allowed", message=f"Skill '{skill_id}' không bind cho agent này. Skill có: {available}."))
        folder = self._folder(skill_id)
        if query.path:
            return self._read_file(skill_id, query.path, folder, call_id)
        if estimate_tokens(text) > self._max_tokens():
            return ToolCallResult(tool_id=LOAD_SKILL_TOOL_ID, call_id=call_id, status="error", error=ToolCallError(
                code="response_too_large", message=f"Skill '{skill_id}' vượt giới hạn kích thước skill hiện hành."))
        name, _, body = skill_parts(text)
        label = f"{skill_id} — {name}" if name else skill_id
        listing = skill_files_listing(skill_id, folder)
        return ToolCallResult(tool_id=LOAD_SKILL_TOOL_ID, call_id=call_id, status="ok",
                              limitations=[f"<<<skill {label}>>>\n{body}\n<<<hết skill {skill_id}>>>"
                                           + (f"\n{listing}" if listing else "")])

    def _read_file(self, skill_id: str, path: str, folder: Any, call_id: str) -> ToolCallResult:
        """Một file kèm của skill: text đã pin (`references/…`) hoặc byte `scripts/`/`assets/` từ kho blob."""
        def error(code: str, message: str) -> ToolCallResult:
            return ToolCallResult(tool_id=LOAD_SKILL_TOOL_ID, call_id=call_id, status="error",
                                  error=ToolCallError(code=code, message=message))

        path = path.strip().lstrip("/")
        text = folder.references.get(path) if folder is not None else None
        if text is None:
            entry = next((item for item in (folder.files if folder is not None else ()) if item.path == path), None)
            if entry is None:
                listing = skill_files_listing(skill_id, folder) or "Skill này không có file kèm."
                return error("invalid_args", f"Skill '{skill_id}' không có file '{path}'. {listing}")
            if self._blob is None:
                return error("unavailable", f"Không đọc được '{path}' lúc này (kho file không dùng được).")
            try:
                text = self._blob(entry.sha256).decode("utf-8")
            except UnicodeDecodeError:
                return error("invalid_args", f"'{path}' là file nhị phân: không đọc dạng text; dùng trong sandbox_run "
                                             f"ở {SANDBOX_SKILLS_DIR}/{skill_id}/{path}.")
            except LookupError:
                return error("unavailable", f"Không tìm thấy nội dung '{path}' trong kho file.")
        cut = text[:SKILL_FILE_READ_MAX_CHARS]
        note = f"\n[đã cắt ở {SKILL_FILE_READ_MAX_CHARS} ký tự / {len(text)}]" if len(text) > len(cut) else ""
        return ToolCallResult(tool_id=LOAD_SKILL_TOOL_ID, call_id=call_id, status="ok", truncated=bool(note),
                              limitations=[f"<<<tệp {skill_id}/{path}>>>\n{cut}{note}\n<<<hết tệp {skill_id}/{path}>>>"])
