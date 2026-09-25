"""Tập con JSON Schema cho `payload_schema` của effect (Spec 009 §5) và `inputSchema` của tool MCP.

Tool connector MCP (Spec 012) dùng cùng tập con cho `inputSchema` đã pin: schema ngoài tập con bị từ
chối lúc seed (coi là schema không hợp lệ), args của model được kiểm bằng `validate_instance`.

Không thêm dependency `jsonschema`: nội dung task là object phẳng gồm scalar nên chỉ cần một tập
con nhỏ. Keyword ngoài tập con bị từ chối lúc load Template (không lặng lẽ bỏ qua), nên schema
đã qua `schema_issues` thì `validate_instance` hiểu đúng toàn bộ ràng buộc của nó.

- Mức object: `type: object`, `properties`, `required`, `additionalProperties` (bool).
- Mức field: `type` ∈ string/integer/number/boolean, `enum`, `minLength`, `maxLength`,
  `minimum`, `maximum`, `format: date` (YYYY-MM-DD).
- `title`/`description` chỉ là chú thích.
"""

from datetime import date
from typing import Any

OBJECT_KEYWORDS = frozenset({"type", "properties", "required", "additionalProperties", "title", "description"})
FIELD_KEYWORDS = frozenset({"type", "enum", "minLength", "maxLength", "minimum", "maximum", "format", "title", "description"})
FIELD_TYPES = frozenset({"string", "integer", "number", "boolean"})
FORMATS = frozenset({"date"})


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def schema_issues(schema: Any) -> list[str]:
    """Lỗi hình dạng của schema; rỗng nghĩa là schema nằm trong tập con được hỗ trợ."""
    if not isinstance(schema, dict):
        return ["payload_schema phải là object"]
    issues = [f"keyword '{key}' không được hỗ trợ" for key in sorted(set(schema) - OBJECT_KEYWORDS)]
    if schema.get("type") != "object":
        issues.append("type phải là object")
    properties = schema.get("properties", {})
    if not isinstance(properties, dict):
        return [*issues, "properties phải là object"]
    required = schema.get("required", [])
    if not isinstance(required, list) or not all(isinstance(name, str) for name in required):
        issues.append("required phải là danh sách tên field")
    else:
        issues += [f"required '{name}' không có trong properties" for name in required if name not in properties]
    if not isinstance(schema.get("additionalProperties", True), bool):
        issues.append("additionalProperties chỉ nhận true/false")
    for name, field in properties.items():
        if not isinstance(field, dict):
            issues.append(f"properties.{name} phải là object")
            continue
        issues += [f"properties.{name}: keyword '{key}' không được hỗ trợ" for key in sorted(set(field) - FIELD_KEYWORDS)]
        kind = field.get("type")
        if kind not in FIELD_TYPES:
            issues.append(f"properties.{name}.type phải thuộc {sorted(FIELD_TYPES)}")
            continue
        if "enum" in field and (not isinstance(field["enum"], list) or not field["enum"]
                                or any(_type_issue(kind, item) for item in field["enum"])):
            issues.append(f"properties.{name}.enum phải là danh sách giá trị kiểu {kind}")
        for key in ("minLength", "maxLength"):
            if key in field and (kind != "string" or not isinstance(field[key], int) or isinstance(field[key], bool)
                                 or field[key] < 0):
                issues.append(f"properties.{name}.{key} chỉ dùng cho string, là số nguyên không âm")
        for key in ("minimum", "maximum"):
            if key in field and (kind not in {"integer", "number"} or not _is_number(field[key])):
                issues.append(f"properties.{name}.{key} chỉ dùng cho integer/number")
        if "format" in field and (kind != "string" or field["format"] not in FORMATS):
            issues.append(f"properties.{name}.format chỉ hỗ trợ {sorted(FORMATS)} cho string")
    return issues


def _type_issue(kind: str, value: Any) -> bool:
    if kind == "string":
        return not isinstance(value, str)
    if kind == "boolean":
        return not isinstance(value, bool)
    if kind == "integer":
        return not (isinstance(value, int) and not isinstance(value, bool))
    return not _is_number(value)


def validate_instance(schema: dict[str, Any], instance: dict[str, Any]) -> list[str]:
    """Vi phạm của `instance` theo schema đã qua `schema_issues`; rỗng nghĩa là hợp lệ."""
    properties: dict[str, dict[str, Any]] = schema.get("properties", {})
    issues = [f"thiếu field bắt buộc '{name}'" for name in schema.get("required", []) if name not in instance]
    if schema.get("additionalProperties", True) is False:
        issues += [f"field '{name}' không có trong payload_schema" for name in sorted(set(instance) - set(properties))]
    for name, value in instance.items():
        field = properties.get(name)
        if field is None:
            continue
        kind = field["type"]
        if _type_issue(kind, value):
            issues.append(f"field '{name}' phải có kiểu {kind}")
            continue
        if "enum" in field and value not in field["enum"]:
            issues.append(f"field '{name}' phải thuộc {field['enum']}")
        if kind == "string":
            if len(value) < field.get("minLength", 0):
                issues.append(f"field '{name}' ngắn hơn {field['minLength']} ký tự")
            if "maxLength" in field and len(value) > field["maxLength"]:
                issues.append(f"field '{name}' dài hơn {field['maxLength']} ký tự")
            if field.get("format") == "date":
                try:
                    date.fromisoformat(value)
                    valid = len(value) == 10
                except ValueError:
                    valid = False
                if not valid:
                    issues.append(f"field '{name}' phải là ngày dạng YYYY-MM-DD")
        else:
            if "minimum" in field and value < field["minimum"]:
                issues.append(f"field '{name}' nhỏ hơn {field['minimum']}")
            if "maximum" in field and value > field["maximum"]:
                issues.append(f"field '{name}' lớn hơn {field['maximum']}")
    return issues
