"""URL của tool đọc trang phải đến từ người hoặc nguồn link tin được, không do model tự ghép (Spec 111 §6).

Tool đọc chạy không cần duyệt, nên model bị prompt injection có thể nhét dữ liệu riêng vào URL của một tool đọc trang
(`https://ke-xau.example/?d=<dữ liệu>`): chỉ cần server của kẻ xấu nhận request là dữ liệu đã rò. Cách chặn theo OpenAI
(link safety) và tool `web_fetch` của Anthropic: chỉ mở URL đã **xuất hiện nguyên văn** trong tin của người dùng hoặc
trong kết quả tìm kiếm (cAI tính thêm file requester đính kèm và tài liệu corpus). Kẻ xấu không biết trước dữ liệu riêng
nên không thể đặt sẵn URL chứa nó; URL do model ghép thêm dữ liệu không trùng chỗ nào. Link trong trang đã đọc **không**
tính: trang của kẻ xấu liệt kê sẵn một link cho mỗi ký tự thì model chọn dần được cả chuỗi dữ liệu (lỗ Anthropic đóng
cho `web_fetch` 07/2026).

Module thuần: không DB, không quyền. Gateway (`McpToolGateway.url_refusal`) chọn kết quả nào là nguồn link, áp cho đối
số khai `url_args` ở mục danh mục connector và tra thêm tin của requester.
"""

import re
from collections.abc import Iterable, Mapping
from typing import Any
from urllib.parse import quote, unquote

# Ký tự đứng ngay trước chỗ trùng mà vẫn thuộc một URL/host khác (`xexample.com`, `a.example.com` khi tìm `example.com`):
# không tính là đã thấy.
_BOUNDARY = r"(?<![A-Za-z0-9._~%+-])"
# Ký tự giữ nguyên khi mã hóa lại một URL đã giải mã (`quote`), để so với bản %-mã hóa trong dữ liệu.
_URL_SAFE = ":/?#[]@!$&'()*+,;=~%"
# Đối số của chính lời gọi (chữ model viết) dài từ chừng này ký tự bị xóa khỏi kết quả của lời gọi đó trước khi tính là
# "đã đọc": server hay nhắc lại đối số (câu tìm kiếm, mã lỗi kèm giá trị), không được thành nguồn của URL.
ECHO_MIN_CHARS = 8


def url_forms(url: str) -> set[str]:
    """Các dạng của cùng một URL mà không thêm dữ liệu: bỏ fragment, bỏ `/` cuối, giải mã/mã hóa %, bỏ scheme, bỏ `www.`
    (người dùng hay gõ `example.com/gia` còn model đọc `https://example.com/gia`)."""
    base = url.strip().split("#", 1)[0]
    decoded = unquote(base)
    forms: set[str] = set()
    for form in {base, decoded, quote(decoded, safe=_URL_SAFE)}:
        for item in (form, form.rstrip("/")):
            rest = item.split("://", 1)[1] if "://" in item else item
            forms.update({item, rest, rest.removeprefix("www.")})
    return {form for form in forms if form}


def url_seen(url: str, texts: Iterable[str]) -> bool:
    """URL (một trong `url_forms`) có nguyên văn trong `texts`. Một tiền tố của URL đã thấy cũng tính (chỉ cắt bớt, không
    thêm dữ liệu)."""
    patterns = [re.compile(_BOUNDARY + re.escape(form)) for form in url_forms(url)]
    return any(pattern.search(text) for text in texts for pattern in patterns)


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list | tuple):
        for item in value:
            yield from _strings(item)


def _without_echo(text: str, args: Mapping[str, Any] | None) -> str:
    for value in _strings(args or {}):
        for piece in {value, *value.split()}:
            if len(piece) >= ECHO_MIN_CHARS:
                text = re.sub(re.escape(piece), " ", text, flags=re.IGNORECASE)
    return text


def read_texts(results: Iterable[Mapping[str, Any]]) -> list[str]:
    """Chữ run đã đọc (Spec 111 §6): trích đoạn `evidence` của kết quả tool/tài liệu (dạng JSON của `ToolCallResult`,
    `KnowledgeResult`), đã xóa phần nhắc lại đối số của chính lời gọi. Không lấy `args`, `error`, `limitations` (chữ do
    model viết hoặc server nhắc lại đối số)."""
    texts = []
    for result in results:
        args = result.get("args")
        for item in result.get("evidence") or []:
            excerpt = item.get("excerpt") if isinstance(item, Mapping) else None
            if isinstance(excerpt, str) and excerpt:
                texts.append(_without_echo(excerpt, args if isinstance(args, Mapping) else None))
    return texts

