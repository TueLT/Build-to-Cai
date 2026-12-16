"""Validation embedding và truy vấn pgvector theo (org, corpus); không gọi Google/OpenAI/DB thật."""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from knowledge.embedding import EmbeddingConfig, EmbeddingError, OpenAIEmbedder, embedding_client, load_embedding_config
from knowledge.indexed import IndexNotReady, PgCorpusIndex

CONFIG = EmbeddingConfig(model="test", dimension=2, version="v1")


def _client(vectors):
    client = MagicMock()
    client.embeddings.create.return_value.data = [SimpleNamespace(embedding=v) for v in vectors]
    return client


def test_embedding_response_must_cover_every_chunk():
    with pytest.raises(EmbeddingError):
        OpenAIEmbedder(_client([[1.0, 0.0]]), CONFIG).embed(["one", "two"])


@pytest.mark.parametrize("vector", [[1.0], [float("nan"), 0.0]])
def test_embedding_rejects_invalid_vector(vector):
    with pytest.raises(EmbeddingError):
        OpenAIEmbedder(_client([vector]), CONFIG).embed(["one"])


def test_embedding_endpoint_uses_catalog_key_env_without_exposing_the_key(tmp_path):
    (tmp_path / "models.json").write_text(json.dumps({
        "models": {},
        "endpoints": {"gateway": {"base_url": "https://gateway.test/v1", "api_key_env": "GATEWAY_KEY"}},
        "embeddings": {"provider": "openai_compatible", "endpoint": "gateway", "model": "vendor/embed",
                       "dimension": 1536, "embedding_config_version": "gateway-v1"},
    }), encoding="utf-8")
    config = load_embedding_config(tmp_path)
    made = []
    client = embedding_client(config, {"GATEWAY_KEY": "test-only-not-sent"},
                              factory=lambda **options: made.append(options) or object())
    assert client is not None
    assert (config.provider, config.endpoint, config.api_key_env) == (
        "openai_compatible", "gateway", "GATEWAY_KEY")
    assert made == [{"api_key": "test-only-not-sent", "base_url": "https://gateway.test/v1"}]


def test_embedding_endpoint_requires_its_declared_key(tmp_path):
    (tmp_path / "models.json").write_text(json.dumps({
        "models": {}, "endpoints": {"gateway": {"base_url": "https://gateway.test/v1",
                                                    "api_key_env": "GATEWAY_KEY"}},
        "embeddings": {"provider": "openai_compatible", "endpoint": "gateway", "model": "vendor/embed",
                       "dimension": 1536, "embedding_config_version": "gateway-v1"},
    }), encoding="utf-8")
    with pytest.raises(EmbeddingError, match="GATEWAY_KEY"):
        embedding_client(load_embedding_config(tmp_path), {})


def _engine(current, rows=()):
    engine = MagicMock()
    result = engine.connect.return_value.__enter__.return_value.execute.return_value
    result.first.return_value = current
    result.mappings.return_value.all.return_value = list(rows)
    return engine


def test_search_is_scoped_to_org_corpus_generation_and_threshold():
    engine = _engine(SimpleNamespace(index_generation="g1", embedding_config_version="v1"))
    found = PgCorpusIndex(engine).search("org-x", "corpus-y", [1.0, 0.0], embedding_version="v1",
                                         top_k=3, min_similarity=0.7)
    assert found.index_generation == "g1" and found.passages == []
    statement, params = engine.connect.return_value.__enter__.return_value.execute.call_args.args
    assert ">= :min_similarity" in str(statement) and "org_id = :org AND corpus_id = :corpus" in str(statement)
    assert (params["org"], params["corpus"], params["generation"], params["limit"], params["min_similarity"]) == (
        "org-x", "corpus-y", "g1", 3, 0.7)


@pytest.mark.parametrize("current", [None, SimpleNamespace(index_generation="g1", embedding_config_version="old")])
def test_missing_or_stale_index_is_refused(current):
    with pytest.raises(IndexNotReady):
        PgCorpusIndex(_engine(current)).search("org-x", "corpus-y", [1.0, 0.0], embedding_version="v1",
                                               top_k=3, min_similarity=0.0)
