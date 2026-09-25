"""Embedding cho corpus `indexed` (ADR 010 §11): model độc lập với model của agent.

Model/dimension pin trong `configs/models.json` (`embeddings`); index và query phải cùng
`embedding_config_version`, đổi thì phải reindex (retrieval từ chối index lệch version).
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


class EmbeddingError(RuntimeError):
    pass


@dataclass(frozen=True)
class EmbeddingConfig:
    model: str
    dimension: int
    version: str


def load_embedding_config(config_dir: Path) -> EmbeddingConfig:
    models = json.loads((Path(config_dir) / "models.json").read_text(encoding="utf-8"))
    embed = models.get("embeddings") or {}
    missing = [key for key in ("model", "dimension", "embedding_config_version") if not embed.get(key)]
    if missing:
        raise EmbeddingError(
            "configs/models.json thiếu pin embeddings: " + ", ".join(missing)
            + " (đề xuất T06 trong ADR 008 §6 — chờ Project Lead chốt trước khi ingest)"
        )
    return EmbeddingConfig(model=str(embed["model"]), dimension=int(embed["dimension"]),
                           version=str(embed["embedding_config_version"]))


class Embedder(Protocol):
    config: EmbeddingConfig

    def embed(self, texts: list[str]) -> list[list[float]]: ...


def validate_vectors(vectors: list[list[float]], count: int, dimension: int) -> list[list[float]]:
    if len(vectors) != count or any(
        len(vector) != dimension or not all(math.isfinite(v) for v in vector) for vector in vectors
    ):
        raise EmbeddingError("Embedding response sai số lượng/dimension hoặc chứa giá trị không hợp lệ")
    return vectors


class OpenAIEmbedder:
    """Embedder qua OpenAI embeddings API; chỉ gọi mạng khi embed."""

    def __init__(self, client: Any, config: EmbeddingConfig) -> None:
        self._client = client
        self.config = config

    def embed(self, texts: list[str]) -> list[list[float]]:
        response = self._client.embeddings.create(model=self.config.model, input=texts, dimensions=self.config.dimension)
        return validate_vectors([item.embedding for item in response.data], len(texts), self.config.dimension)


def vector_literal(vector: list[float]) -> str:
    return json.dumps([float(x) for x in vector])
