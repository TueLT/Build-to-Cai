"""PolicyRepository đọc policy document có version từ file trong repo.

Matrix demo nằm ở `configs/policies/<org_id>.json` để review được qua PR (grant cụ thể là T04).
Lỗi đọc/validate phải raise để caller deny, không thay bằng policy rỗng.
"""

import json
from pathlib import Path

from governance.auth.policy import PolicyDocument, load_policy


class PolicyNotFound(LookupError):
    pass


class FilePolicyRepository:
    def __init__(self, directory: Path) -> None:
        self._directory = directory
        self._cache: dict[str, PolicyDocument] = {}

    def current_policy(self, org_id: str) -> PolicyDocument:
        if org_id not in self._cache:
            path = self._directory / f"{org_id}.json"
            if not path.is_file():
                raise PolicyNotFound(f"không có policy cho org {org_id} tại {path}")
            self._cache[org_id] = load_policy(json.loads(path.read_text(encoding="utf-8")))
        return self._cache[org_id]

    def get_policy(self, org_id: str, policy_version: str) -> PolicyDocument | None:
        """Chỉ tra được version hiện hành; lịch sử policy chưa lưu (cần cho audit decision cũ)."""
        current = self.current_policy(org_id)
        return current if current.policy_version == policy_version else None
