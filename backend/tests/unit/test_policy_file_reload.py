import json
import os
import pytest
from governance.auth.repository import FilePolicyRepository, PolicyNotFound


def test_policy_reload_and_invalid_update_do_not_keep_old_allow(tmp_path):
    path = tmp_path / "org-reload.json"
    data = {"org_id": "org-reload", "grants": []}
    path.write_text(json.dumps(data), encoding="utf-8")
    repository = FilePolicyRepository(tmp_path)
    first = repository.current_policy("org-reload")
    data["grants"] = [{"grant_id": "g", "principal_type": "user", "principal_id": "u",
        "action": "source.read", "resource_type": "source", "resource_id": "s"}]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert repository.current_policy("org-reload").policy_version != first.policy_version
    path.write_text("{invalid json}", encoding="utf-8")
    with pytest.raises(ValueError):
        repository.current_policy("org-reload")
    path.unlink()
    with pytest.raises(PolicyNotFound):
        repository.current_policy("org-reload")


def test_wrong_org_rejected(tmp_path):
    (tmp_path / "org-a.json").write_text('{"org_id":"org-b","grants":[]}', encoding="utf-8")
    with pytest.raises(PolicyNotFound):
        FilePolicyRepository(tmp_path).current_policy("org-a")
