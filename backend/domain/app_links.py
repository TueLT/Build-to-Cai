"""Link tới trang/đối tượng của app trong chữ của agent (Spec 083).

Model viết link Markdown thường, nhãn là chữ người đọc, đích dùng scheme `cai:`:
`[ticket xin quyền](cai:ticket/3)`, `[hội thoại hôm qua](cai:conversation/<conversation_id>)`,
`[tab Role & quyền](cai:page/admin/roles)`.

- **Loại** (danh sách đóng): `ticket/<số>`, `conversation/<conversation_id>`, `page/<key>` với key trong `PAGE_KEYS`.
  Agent, skill, mã ticket `T-n` và việc `#n` không phải link: web tự nhận diện trong chữ thường (Spec 082).
- **Trước khi lưu tin** (`sanitize_links`): link có đích `cai:` sai dạng, loại/key lạ, hoặc đối tượng mà `keep` trả False
  (persistence kiểm ticket/hội thoại có trong org của run) → thay cả link bằng nhãn. Ảnh `![…](cai:…)` luôn chỉ còn
  nhãn. Link khác (https…) giữ nguyên; link nằm trong code span hoặc khối code rào (``` / ~~~) không đụng.
- **Kênh chỉ có chữ** (`plain_links`, Telegram): `nhãn (<base>/<path>)`, hoặc chỉ nhãn khi không có base URL;
  `draft_links` cho bản nháp đang stream (chưa kiểm): chỉ nhãn, bỏ cả link `cai:` đang viết dở ở cuối.

Parser chỉ nhận link inline `[nhãn](đích "tiêu đề")` trên một dòng (nhãn có tối đa một lớp ngoặc vuông lồng); link kiểu
tham chiếu (`[nhãn][ref]`) và autolink `<cai:…>` không xử lý. Module thuần (không DB, không harness) để persistence,
harness (quy tắc prompt) và gateway cùng dùng.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass

SCHEME = "cai:"
TICKET = "ticket"
CONVERSATION = "conversation"
PAGE = "page"
# Danh sách trang cố định (đóng) do platform định nghĩa; web map key → route.
PAGE_KEYS = (
    "workspace", "tasks", "members", "tickets", "overview", "template", "settings", "settings/connectors",
    "settings/approval", "settings/appearance", "admin", "admin/runs", "admin/trace", "admin/approvals",
    "admin/connectors", "admin/roles", "admin/changes", "admin/audit",
)
_PAGE_KEY_SET = frozenset(PAGE_KEYS)

_TARGET = re.compile(
    r"cai:(?:ticket/(?P<ticket>[1-9][0-9]{0,8})|conversation/(?P<conversation>[A-Za-z0-9_-]{1,128})"
    r"|page/(?P<page>[a-z]+(?:/[a-z]+)?))"
)
# Link inline: `!`? `[nhãn](đích "tiêu đề"?)`. Nhãn: ký tự thường, ký tự escape, hoặc một lớp `[…]`; đích: `<…>` hoặc
# chuỗi không khoảng trắng (cho một lớp ngoặc tròn cân bằng).
_LINK = re.compile(
    r"(?<!\\)(?P<bang>!?)\[(?P<label>(?:[^\[\]\n\\]|\\.|\[[^\[\]\n]*\])*)\]"
    r"\([ \t]*(?P<dest><[^<>\n]*>|(?:[^\s()<>]|\([^\s()<>]*\))*)"
    r"(?:[ \t]+(?:\"[^\"\n]*\"|'[^'\n]*'|\([^()\n]*\)))?[ \t]*\)"
)
# Link `cai:` đang viết dở ở cuối bản nháp (chưa có `)`).
_PARTIAL = re.compile(r"!?\[(?P<label>(?:[^\[\]\n\\]|\\.|\[[^\[\]\n]*\])*)\]\([ \t]*<?[cC][aA][iI]:[^\s()<>]*$")
_FENCE = re.compile(r" {0,3}(`{3,}|~{3,})(.*)")
_TICKS = re.compile(r"`+")
_BLANK_LINE = re.compile(r"\n[ \t]*\n")


@dataclass(frozen=True)
class AppLink:
    """Đích `cai:` đúng dạng: `kind` ∈ {ticket, conversation, page}; `ref` = số ticket (chuỗi), conversation_id hoặc
    key của trang."""

    kind: str
    ref: str

    @property
    def target(self) -> str:
        return f"{SCHEME}{self.kind}/{self.ref}"

    @property
    def web_path(self) -> str:
        """Đường dẫn trên web: `/tickets/<n>`, `/conversations/<id>`, trang admin (mọi tab) → `/admin`, còn lại
        `/<key>` (vd `/settings/connectors`)."""
        if self.kind == TICKET:
            return f"/tickets/{self.ref}"
        if self.kind == CONVERSATION:
            return f"/conversations/{self.ref}"
        if self.ref == "admin" or self.ref.startswith("admin/"):
            return "/admin"
        return f"/{self.ref}"


def parse_target(target: str) -> AppLink | None:
    """`cai:ticket/3` → AppLink; sai dạng, loại lạ hoặc key trang ngoài danh sách → None."""
    match = _TARGET.fullmatch(target)
    if match is None:
        return None
    if match.group("ticket"):
        return AppLink(TICKET, match.group("ticket"))
    if match.group("conversation"):
        return AppLink(CONVERSATION, match.group("conversation"))
    page = match.group("page")
    return AppLink(PAGE, page) if page in _PAGE_KEY_SET else None


def _has_scheme(text: str) -> bool:
    return SCHEME in text.lower()


def _code_ranges(text: str) -> list[tuple[int, int]]:
    """Vùng code (khối rào ``` / ~~~ và code span) theo vị trí ký tự; link trong đó là chữ của code."""
    ranges: list[tuple[int, int]] = []
    prose: list[tuple[int, int]] = []
    fence: tuple[str, int, int] | None = None  # (ký tự, độ dài, vị trí mở)
    offset = prose_start = 0
    for line in text.splitlines(keepends=True):
        match = _FENCE.match(line.rstrip("\r\n"))
        if fence is None:
            if match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
                prose.append((prose_start, offset))
                fence = (match.group(1)[0], len(match.group(1)), offset)
        elif (match and match.group(1)[0] == fence[0] and len(match.group(1)) >= fence[1]
              and not match.group(2).strip()):
            ranges.append((fence[2], offset + len(line)))
            fence, prose_start = None, offset + len(line)
        offset += len(line)
    if fence is not None:
        ranges.append((fence[2], len(text)))  # khối rào chưa đóng kéo tới hết tin
    else:
        prose.append((prose_start, len(text)))
    for start, end in prose:
        runs = [(item.start(), len(item.group(0))) for item in _TICKS.finditer(text, start, end)]
        index = 0
        while index < len(runs):
            position, size = runs[index]
            closer = next((later for later in range(index + 1, len(runs)) if runs[later][1] == size), None)
            if closer is None or _BLANK_LINE.search(text, position, runs[closer][0]):
                index += 1
                continue
            ranges.append((position, runs[closer][0] + size))
            index = closer + 1
    return ranges


def _rewrite(text: str, replace: Callable[[str, AppLink | None, bool, str], str]) -> str:
    """Thay từng link có đích scheme `cai:` (không phân biệt hoa thường) ngoài vùng code bằng
    `replace(nhãn, link | None, là ảnh, nguyên văn)`. Link khác giữ nguyên."""
    if not _has_scheme(text):
        return text
    code = _code_ranges(text)

    def in_code(position: int) -> bool:
        return any(start <= position < end for start, end in code)

    parts: list[str] = []
    cursor = position = 0
    while (match := _LINK.search(text, position)) is not None:
        dest = match.group("dest")
        dest = dest[1:-1].strip() if dest.startswith("<") else dest
        if not dest.lower().startswith(SCHEME) or any(
                in_code(point) for point in (match.start(), match.end("label"), match.end() - 1)):
            position = match.start() + 1
            continue
        parts.append(text[cursor:match.start()])
        parts.append(replace(match.group("label"), parse_target(dest), bool(match.group("bang")), match.group(0)))
        cursor = position = match.end()
    parts.append(text[cursor:])
    return "".join(parts)


def find_links(text: str) -> list[AppLink]:
    """Link `cai:` đúng dạng (ngoài code, không tính ảnh) theo thứ tự xuất hiện."""
    found: list[AppLink] = []

    def collect(label: str, link: AppLink | None, image: bool, original: str) -> str:
        if link is not None and not image:
            found.append(link)
        return original

    _rewrite(text, collect)
    return found


def sanitize_links(text: str, keep: Callable[[AppLink], bool] = lambda link: True) -> str:
    """Giữ nguyên link `cai:` đúng dạng mà `keep` chấp nhận; link sai dạng/loại lạ/key lạ, ảnh `cai:` và link bị `keep`
    từ chối chỉ còn nhãn."""
    return _rewrite(text, lambda label, link, image, original: (
        original if link is not None and not image and keep(link) else label))


def plain_links(text: str, base_url: str | None) -> str:
    """Kênh chỉ có chữ: `[nhãn](cai:…)` → `nhãn (<base>/<path>)`; không có base URL hoặc đích sai dạng → chỉ nhãn."""
    base = (base_url or "").rstrip("/")

    def render(label: str, link: AppLink | None, image: bool, original: str) -> str:
        if link is None or image or not base:
            return label
        url = base + link.web_path
        return f"{label} ({url})" if label.strip() else url

    return _rewrite(text, render)


def draft_links(text: str) -> str:
    """Bản nháp đang stream (chưa kiểm tồn tại): link `cai:` chỉ còn nhãn, kể cả link đang viết dở ở cuối."""
    if not _has_scheme(text):
        return text
    text = _PARTIAL.sub(lambda match: match.group("label"), text)
    return plain_links(text, None)
