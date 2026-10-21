"""Spec 140 §1 (ON-8): `starters` của agent trong Template — việc gợi ý khi hội thoại trống, chỉ hiển thị.

Tối đa 6 câu, mỗi câu 1..200 ký tự (bỏ khoảng trắng hai đầu), không trùng; không khai thì không ghi vào nội dung Template
(Template cũ giữ nguyên digest).
"""

import pytest
from pydantic import ValidationError

from template.model import MAX_STARTERS, AgentMember

BASE = {"member_id": "helper", "display_name": "Trợ lý", "position": "Trợ lý", "supervisor_role": "ops-manager",
        "model_ref": "model-coordinator", "instructions": "Giúp người dùng."}


def test_starters_are_trimmed_and_omitted_when_empty():
    member = AgentMember(**BASE, starters=["  Rà soát kho A  ", "Báo cáo tuần"])
    assert member.starters == ("Rà soát kho A", "Báo cáo tuần")
    assert member.model_dump()["starters"] == ("Rà soát kho A", "Báo cáo tuần")
    assert "starters" not in AgentMember(**BASE).model_dump()


@pytest.mark.parametrize("starters", [
    [f"Việc {index}" for index in range(MAX_STARTERS + 1)],
    ["x" * 201],
    ["   "],
    ["Rà soát kho A", "Rà soát kho A"],
])
def test_invalid_starters_are_rejected(starters):
    with pytest.raises(ValidationError):
        AgentMember(**BASE, starters=starters)
