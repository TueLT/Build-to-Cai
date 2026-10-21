"""Template email vi/en (Spec 102 §2): `mailer/templates/<tên>.toml`, mỗi ngôn ngữ một bảng `subject`, `text`, `html`.

Biến viết `$tên` (`string.Template`: không có truy cập thuộc tính hay biểu thức). Giá trị đi vào `html` được escape; biến
tên kết thúc `_url` phải là URL http(s). Thiếu biến thì lỗi ngay lúc enqueue (lỗi lập trình, không đợi tới lúc gửi).
`_layout.toml` bọc phần `html` trong khung chung (style inline cho mail client) và thêm chân email theo ngôn ngữ.
"""

from __future__ import annotations

import html
import re
import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from string import Template
from typing import Mapping

TEMPLATE_DIR = Path(__file__).with_name("templates")
LOCALES = ("vi", "en")
DEFAULT_LOCALE = "vi"
PARTS = ("subject", "text", "html")
_NAME = re.compile(r"^_?[a-z][a-z0-9_]{0,63}$")
_URL = re.compile(r"^https?://[^\s<>\"']+$")


class TemplateError(ValueError):
    pass


@dataclass(frozen=True)
class RenderedEmail:
    subject: str
    text: str
    html: str


def normalize_locale(locale: str | None) -> str:
    return locale if locale in LOCALES else DEFAULT_LOCALE


@lru_cache(maxsize=64)
def load_template(name: str) -> dict[str, dict[str, str]]:
    if not _NAME.match(name):
        raise TemplateError(f"tên template không hợp lệ: {name!r}")
    path = TEMPLATE_DIR / f"{name}.toml"
    if not path.is_file():
        raise TemplateError(f"không có template email {name}")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    for locale in LOCALES:
        parts = data.get(locale)
        if not isinstance(parts, dict) or any(not isinstance(parts.get(part), str) for part in PARTS):
            raise TemplateError(f"template {name} thiếu {locale}.subject/text/html")
    return {locale: {part: data[locale][part] for part in PARTS} for locale in LOCALES}


def template_names() -> list[str]:
    return sorted(path.stem for path in TEMPLATE_DIR.glob("*.toml") if not path.stem.startswith("_"))


def placeholders(text: str) -> set[str]:
    return {match.group("named") or match.group("braced") for match in Template.pattern.finditer(text)
            if match.group("named") or match.group("braced")}


def _values(context: Mapping[str, object]) -> dict[str, str]:
    values: dict[str, str] = {}
    for key, value in context.items():
        text = "" if value is None else str(value)
        if key.endswith("_url") and not _URL.match(text):
            raise TemplateError(f"{key} phải là URL http(s)")
        values[key] = text
    return values


def _substitute(template: str, values: Mapping[str, str], where: str) -> str:
    try:
        return Template(template).substitute(values)
    except KeyError as missing:
        raise TemplateError(f"{where} thiếu biến {missing.args[0]}") from None


def render(name: str, locale: str | None, context: Mapping[str, object]) -> RenderedEmail:
    locale = normalize_locale(locale)
    parts = load_template(name)[locale]
    layout = load_template("_layout")[locale]
    values = _values(context)
    escaped = {key: html.escape(value, quote=True) for key, value in values.items()}
    where = f"template {name}/{locale}"
    # Tiêu đề một dòng: bỏ xuống dòng để không chèn được header.
    subject = " ".join(_substitute(parts["subject"], values, where).split())
    text = _substitute(parts["text"], values, where).strip() + "\n\n-- \n" + layout["text"].strip() + "\n"
    body = _substitute(parts["html"], escaped, where).strip()
    page = _substitute(layout["html"], {"lang": locale, "title": html.escape(subject, quote=True), "body": body},
                       f"template _layout/{locale}")
    return RenderedEmail(subject=subject, text=text, html=page)
