"""Danh mục MCP của Railway (Spec 105 §2) là danh mục AWS với địa chỉ mạng riêng của Railway: cùng mục, cùng chính sách,
chỉ host đổi từ `<service>` (Service Connect) sang `<service>.railway.internal`."""

from pathlib import Path

from integrations.mcp_directory import load_directory

REPO = Path(__file__).resolve().parents[3]


def _load(monkeypatch, env: str):
    monkeypatch.setenv("CAI_MCP_DIRECTORY_FILE", str(REPO / f"configs/environments/{env}/mcp-directory.yaml"))
    return {entry.connector_id: entry for entry in load_directory().connectors}


def test_railway_directory_matches_aws_except_private_host(monkeypatch):
    aws, railway = _load(monkeypatch, "aws"), _load(monkeypatch, "railway")
    assert set(railway) == set(aws)
    for connector_id, entry in railway.items():
        expected = aws[connector_id]
        service = expected.url.split("//", 1)[1].split(":", 1)[0]
        assert entry.url == expected.url.replace(f"//{service}:", f"//{service}.railway.internal:", 1), connector_id
        assert entry.internal, connector_id
        assert entry.model_dump(exclude={"url"}) == expected.model_dump(exclude={"url"}), connector_id
