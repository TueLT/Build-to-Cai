"""Validation embedding và truy vấn pgvector theo (org, corpus); không gọi Google/OpenAI/DB thật."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from knowledge.embedding import EmbeddingConfig, EmbeddingError, OpenAIEmbedder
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
