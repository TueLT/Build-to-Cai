import pytest

from runtime_config import ConfigurationError, legacy_knowledge_enabled


def test_legacy_knowledge_is_opt_in_and_limited_to_demo_environments(monkeypatch):
    monkeypatch.delenv("CAI_LEGACY_KNOWLEDGE_ENABLED", raising=False)
    monkeypatch.setenv("CAI_ENV", "local")
    assert legacy_knowledge_enabled() is False

    monkeypatch.setenv("CAI_LEGACY_KNOWLEDGE_ENABLED", "true")
    assert legacy_knowledge_enabled() is True

    monkeypatch.setenv("CAI_ENV", "production")
    with pytest.raises(ConfigurationError, match="local/test/demo"):
        legacy_knowledge_enabled()


def test_legacy_knowledge_rejects_invalid_flag(monkeypatch):
    monkeypatch.setenv("CAI_ENV", "local")
    monkeypatch.setenv("CAI_LEGACY_KNOWLEDGE_ENABLED", "yes")
    with pytest.raises(ConfigurationError, match="true hoặc false"):
        legacy_knowledge_enabled()
