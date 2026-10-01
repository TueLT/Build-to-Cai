"""Gateway sửa dạng đối số hay sai của model trước khi validate (null ở field tùy chọn, object ở field chuỗi JSON)."""

from integrations.mcp_gateway import normalize_args

SCHEMA = {
    "type": "object",
    "properties": {
        "view": {"type": "string"},
        "filters": {"type": "string"},
        "limit": {"type": "integer"},
        "note": {"type": ["string", "null"]},
    },
    "required": ["view"],
}


def test_optional_null_is_dropped_required_null_is_kept():
    assert normalize_args(SCHEMA, {"view": "x", "limit": None}) == {"view": "x"}
    assert normalize_args(SCHEMA, {"view": None}) == {"view": None}  # validate báo lỗi, không tự đoán
    assert normalize_args(SCHEMA, {"view": "x", "note": None}) == {"view": "x", "note": None}  # schema nhận null


def test_object_for_string_field_becomes_json_string():
    out = normalize_args(SCHEMA, {"view": "x", "filters": {"diem_id": ["D05", "D06"]}})
    assert out == {"view": "x", "filters": '{"diem_id": ["D05", "D06"]}'}
    assert normalize_args(SCHEMA, {"view": "x", "filters": '{"a": 1}'})["filters"] == '{"a": 1}'
    # Field không khai trong schema: giữ nguyên để validate quyết định.
    assert normalize_args(SCHEMA, {"view": "x", "extra": {"a": 1}})["extra"] == {"a": 1}


def test_no_schema_passes_through():
    assert normalize_args(None, {"a": None}) == {"a": None}
