"""Trạng thái proposal dùng chung cho api, governance và persistence."""

from enum import StrEnum


class ProposalStatus(StrEnum):
    """Spec 005: pending → approved/rejected/superseded."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


# Spec 058: action của proposal "yêu cầu sửa Template"; có dấu chấm nên không trùng effect_type của Template. Người duyệt
# là nhóm admin (`template-admins:<org_id>`), không phải requester.
TEMPLATE_CHANGE_ACTION = "template.change"
