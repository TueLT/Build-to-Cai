"""Kiểm quyền và validation của Google RAG; không gọi Google/OpenAI thật."""

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from harness.runtime.types import KnowledgeQuery, SourceRef
from integrations.google_drive import GoogleDriveKnowledgePort, GoogleSourceError, _embed_texts, _match_document_id


def test_embedding_response_must_cover_every_chunk():
    client = MagicMock()
    client.embeddings.create.return_value.data = [SimpleNamespace(embedding=[1.0, 0.0])]
    with pytest.raises(GoogleSourceError):
        _embed_texts(client, {"model": "test", "dimension": 2}, ["one", "two"])


@pytest.mark.parametrize("vector", [[1.0], [float("nan"), 0.0]])
def test_embedding_rejects_invalid_vector(vector):
    client = MagicMock()
    client.embeddings.create.return_value.data = [SimpleNamespace(embedding=vector)]
    with pytest.raises(GoogleSourceError):
        _embed_texts(client, {"model": "test", "dimension": 2}, ["one"])


def test_canonical_matching_does_not_grant_access_from_loose_filename():
    canon = {"doc": {"text": "Nội dung Fixture", "title": "Approved", "locator": "policy"}}
    assert _match_document_id("NỘI DUNG FIXTURE", "other", canon) == "doc"
    assert not _match_document_id("private unrelated data", "private-policy-copy", canon)


def make_port(monkeypatch, *, allow_source=True, rows=None):
    monkeypatch.setattr("integrations.google_drive._load_embed_config", lambda _: {
        "model": "test", "dimension": 2, "embedding_config_version": "v1"})
    engine = MagicMock()
    result = engine.connect.return_value.__enter__.return_value.execute.return_value
    result.first.return_value = SimpleNamespace(index_generation="g1", embedding_config_version="v1", dimension=2)
    ref = SourceRef(source_id="private-doc", provider="google", connection_ref="demo",
                    locator="google-drive://demo/doc", source_version="v1", citation_ref="doc",
                    synthetic=True, access_ref="corpus", content_hash="sha256:test")
    result.mappings.return_value.all.return_value = rows if rows is not None else [{
        "chunk_id": "c1", "content": "private text", "passage_locator": "section",
        "source_ref_json": ref.model_dump()}]
    client = MagicMock()
    client.embeddings.create.return_value.data = [SimpleNamespace(embedding=[1.0, 0.0])]
    port = GoogleDriveKnowledgePort(MagicMock(), folder_id="folder", engine=engine,
        embed_client=client, config_dir=Path("."), corpus_ref="corpus", min_similarity=0.7,
        access_check=lambda scope, action, kind, resource: action == "knowledge.retrieve" or allow_source)
    return port, engine


def test_document_denied_never_returns_excerpt(monkeypatch):
    port, _ = make_port(monkeypatch, allow_source=False)
    result = port.retrieve_evidence(KnowledgeQuery(query="query", corpus_refs=["corpus"]), scope_ref="scope")
    assert result.status == "denied"
    assert result.evidence == []
    assert "private text" not in result.model_dump_json()


def test_no_similar_rows_returns_no_evidence(monkeypatch):
    port, engine = make_port(monkeypatch, rows=[])
    result = port.retrieve_evidence(KnowledgeQuery(query="query", corpus_refs=["corpus"]), scope_ref="scope")
    assert result.status == "no_evidence"
    args = engine.connect.return_value.__enter__.return_value.execute.call_args
    assert args.args[1]["min_similarity"] == 0.7
    assert ">= :min_similarity" in str(args.args[0])
