"""Trạng thái proposal dùng chung cho api, governance và persistence."""

from enum import StrEnum


class ProposalStatus(StrEnum):
    """Spec 005: pending → approved/rejected/superseded."""

    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"
