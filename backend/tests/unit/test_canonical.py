import unicodedata

import pytest
from pydantic import BaseModel

from api.schemas.canonical import (
    canonical_bytes,
    canonical_json,
    content_digest,
    proposal_content_digest,
)

PAYLOAD = {
    "title": "Chuyển HR",
    "observations": [{"metric_id": "m1", "value": 12, "dimension_values": ["hn", "hcm"]}],
    "assignee_user_id": "u_hr",
}


def test_output_is_compact_sorted_utf8():
    assert canonical_json({"b": 1, "a": {"d": [1, 2], "c": None}}) == '{"a":{"c":null,"d":[1,2]},"b":1}'
    assert canonical_bytes({"t": "Hà Nội"}) == '{"t":"Hà Nội"}'.encode("utf-8")


def test_key_order_does_not_change_digest():
    reordered = {
        "assignee_user_id": "u_hr",
        "observations": [{"dimension_values": ["hn", "hcm"], "value": 12, "metric_id": "m1"}],
        "title": "Chuyển HR",
    }
    assert content_digest(PAYLOAD) == content_digest(reordered)


def test_list_order_is_significant():
    other = {**PAYLOAD, "observations": [{**PAYLOAD["observations"][0], "dimension_values": ["hcm", "hn"]}]}
    assert content_digest(PAYLOAD) != content_digest(other)


def test_nested_maps_are_sorted_recursively():
    left = {"outer": {"z": {"y": 1, "x": 2}, "a": [{"k2": 1, "k1": 2}]}}
    right = {"outer": {"a": [{"k1": 2, "k2": 1}], "z": {"x": 2, "y": 1}}}
    assert canonical_json(left) == canonical_json(right)
    assert canonical_json(left) == '{"outer":{"a":[{"k1":2,"k2":1}],"z":{"x":2,"y":1}}}'


def test_recipient_change_changes_digest():
    base = proposal_content_digest(action="assign_task", recipient_ref="u_a", canonical_payload=PAYLOAD)
    other = proposal_content_digest(action="assign_task", recipient_ref="u_b", canonical_payload=PAYLOAD)
    assert base != other


def test_content_change_changes_digest():
    base = proposal_content_digest(action="a", recipient_ref="u", canonical_payload=PAYLOAD)
    changed = proposal_content_digest(action="a", recipient_ref="u", canonical_payload={**PAYLOAD, "title": "Khác"})
    assert base != changed


def test_integral_float_equals_int_but_fraction_differs():
    assert canonical_json({"v": 1.0}) == canonical_json({"v": 1}) == '{"v":1}'
    assert canonical_json({"v": -0.0}) == '{"v":0}'
    assert canonical_json({"v": 1.5}) == '{"v":1.5}'
    assert content_digest({"v": 1.5}) != content_digest({"v": 1})


def test_bool_is_not_number():
    assert canonical_json([True, 1, False, 0]) == "[true,1,false,0]"
    assert content_digest({"v": True}) != content_digest({"v": 1})


def test_big_int_is_exact():
    assert canonical_json(2**64 + 1) == str(2**64 + 1)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_non_finite_float_rejected(value):
    with pytest.raises(ValueError):
        canonical_json({"v": value})


def test_null_is_kept_not_dropped():
    assert canonical_json({"a": None}) == '{"a":null}'
    assert content_digest({"a": None}) != content_digest({})


def test_unicode_nfc_and_nfd_give_same_digest():
    text = "Nghỉ việc ở Hà Nội"
    nfc = unicodedata.normalize("NFC", text)
    nfd = unicodedata.normalize("NFD", text)
    assert nfc != nfd
    assert content_digest({"t": nfc, nfd: 1}) == content_digest({"t": nfd, nfc: 1})
    assert canonical_json(nfd) == f'"{nfc}"'


def test_keys_colliding_after_nfc_rejected():
    key = "Việt"
    with pytest.raises(ValueError, match="NFC"):
        canonical_json({unicodedata.normalize("NFC", key): 1, unicodedata.normalize("NFD", key): 2})


def test_unsupported_types_rejected():
    with pytest.raises(TypeError):
        canonical_json({"s": {1, 2}})
    with pytest.raises(TypeError):
        canonical_json({1: "non-str key"})


def test_lone_surrogate_rejected():
    with pytest.raises(ValueError):
        canonical_bytes({"t": "\ud800"})


class _Payload(BaseModel):
    title: str
    priority: int = 0
    note: str | None = None


def test_model_defaults_are_materialized():
    omitted = _Payload(title="x")
    explicit = _Payload(title="x", priority=0, note=None)
    assert content_digest(omitted) == content_digest(explicit)
    assert canonical_json(omitted) == '{"note":null,"priority":0,"title":"x"}'
    assert content_digest(omitted) == content_digest({"title": "x", "priority": 0, "note": None})


def test_digest_is_sha256_hex():
    digest = content_digest(PAYLOAD)
    assert len(digest) == 64 and digest == digest.lower()
    assert content_digest(PAYLOAD) == digest
