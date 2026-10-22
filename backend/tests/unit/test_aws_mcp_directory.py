"""Danh mục MCP của môi trường AWS (Spec 100 §3.11, Spec 130 §9.7): mọi mục là server nội bộ gọi qua Service Connect, và
mọi `auth_ref` là token chia sẻ mà Terraform tiêm vào api/worker (`<env_prefix>_SHARED_TOKEN` của connectors.tf)."""

import re
from pathlib import Path

from integrations.mcp_directory import load_directory

REPO = Path(__file__).resolve().parents[3]
CONNECTORS_TF = REPO / "infra/terraform/modules/platform/connectors.tf"


def _catalog() -> dict[str, tuple[str, str]]:
    """Tên service → (cổng, env_prefix) trong connector_catalog của Terraform."""
    text = CONNECTORS_TF.read_text(encoding="utf-8")
    entries = re.findall(r'"(mcp-[a-z-]+)"\s*=\s*\{(.*?)\n    \}', text, re.S)
    catalog = {}
    for name, body in entries:
        port = re.search(r"port\s*=\s*(\d+)", body).group(1)
        prefix = re.search(r'env_prefix\s*=\s*"([A-Z_]+)"', body).group(1)
        catalog[name] = (port, prefix)
    return catalog


def test_aws_directory_points_only_at_internal_services_with_injected_tokens(monkeypatch):
    monkeypatch.setenv("CAI_MCP_DIRECTORY_FILE", "configs/environments/aws/mcp-directory.yaml")
    directory = load_directory()
    catalog = _catalog()
    assert set(catalog) >= {"mcp-google", "mcp-meta", "mcp-tiktok", "mcp-google-marketing", "mcp-web"}
    assert {entry.connector_id for entry in directory.connectors} >= {"google-workspace", "google-personal",
                                                                      "meta-pages", "meta-ads", "web",
                                                                      "tiktok-content", "tiktok-ads"}
    for entry in directory.connectors:
        assert entry.internal and entry.origin in directory.internal_origins()
        service, port = re.fullmatch(r"http://([a-z-]+):(\d+)", entry.origin).groups()
        assert catalog[service][0] == port, entry.connector_id
        assert entry.auth_ref == f"env:{catalog[service][1]}_SHARED_TOKEN", entry.connector_id
