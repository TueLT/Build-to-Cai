"""PolicyRepository đọc policy document có version từ file JSON `<dir>/<org_id>.json`.

API/worker không dùng adapter này: policy của platform sinh từ Template
(`template.repository.TemplatePolicyRepository`, Spec 009 §9). Adapter giữ lại để test cơ chế
platform (queue, stream, approval, phân trang) với policy tổng hợp viết tay trong thư mục tạm.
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
        self._fingerprints: dict[str, tuple[int, int]] = {}

    def current_policy(self, org_id: str) -> PolicyDocument:
        # Reload file khi admin thay policy; run pin config không được pin quyền.
        # Đọc lỗi/JSON dở dang => fail closed, không dùng cache cũ để cho phép.
        path = self._directory / f"{org_id}.json"
        if path.parent.resolve() != self._directory.resolve() or not path.is_file():
            raise PolicyNotFound(f"không có policy cho org {org_id}")
        stat = path.stat()
        fingerprint = (stat.st_mtime_ns, stat.st_size)
        if org_id not in self._cache or self._fingerprints.get(org_id) != fingerprint:
            policy = load_policy(json.loads(path.read_text(encoding="utf-8")))
            if policy.org_id != org_id:
                raise PolicyNotFound("policy không cùng org")
            self._cache[org_id] = policy
            self._fingerprints[org_id] = fingerprint
        return self._cache[org_id]

    def get_policy(self, org_id: str, policy_version: str) -> PolicyDocument | None:
        """Chỉ tra được version hiện hành; lịch sử policy chưa lưu (cần cho audit decision cũ)."""
        current = self.current_policy(org_id)
        return current if current.policy_version == policy_version else None
