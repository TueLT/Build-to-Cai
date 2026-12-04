"""Embedding cho corpus `indexed` (ADR 010 §11): model độc lập với model của agent.

Model/dimension pin trong `configs/models.json` (`embeddings`); index và query phải cùng
`embedding_config_version`, đổi thì phải reindex (retrieval từ chối index lệch version).
"""

import json
import math
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol


class EmbeddingError(RuntimeError):
    pass


@dataclass(frozen=True)
class EmbeddingConfig:
    model: str
    dimension: int
    version: str
    provider: str = "openai"
    endpoint: str | None = None
    base_url: str | None = None
    api_key_env: str = "OPENAI_API_KEY"


def load_embedding_config(config_dir: Path) -> EmbeddingConfig:
    models = json.loads((Path(config_dir) / "models.json").read_text(encoding="utf-8"))
    embed = models.get("embeddings") or {}
    missing = [key for key in ("model", "dimension", "embedding_config_version") if not embed.get(key)]
    if missing:
        raise EmbeddingError(
            "configs/models.json thiếu pin embeddings: " + ", ".join(missing)
            + " (đề xuất T06 trong ADR 008 §6 — chờ Project Lead chốt trước khi ingest)"
        )
    endpoint_name = str(embed.get("endpoint") or "").strip() or None
    if endpoint_name is None:
        if embed.get("provider") not in (None, "openai"):
            raise EmbeddingError("embeddings.provider chỉ được khác openai khi có embeddings.endpoint")
        return EmbeddingConfig(model=str(embed["model"]), dimension=int(embed["dimension"]),
                               version=str(embed["embedding_config_version"]))

    endpoint = (models.get("endpoints") or {}).get(endpoint_name)
    if not isinstance(endpoint, dict):
        raise EmbeddingError(f"embeddings.endpoint không tồn tại: {endpoint_name}")
    base_url = str(endpoint.get("base_url") or "").strip()
    api_key_env = str(endpoint.get("api_key_env") or "").strip()
    if not base_url.startswith(("http://", "https://")):
        raise EmbeddingError(f"endpoint {endpoint_name} thiếu base_url http(s)")
    if not api_key_env:
        raise EmbeddingError(f"endpoint {endpoint_name} thiếu api_key_env cho embedding")
    provider = str(embed.get("provider") or "openai_compatible")
    if provider != "openai_compatible":
        raise EmbeddingError("embeddings có endpoint phải dùng provider openai_compatible")
    return EmbeddingConfig(model=str(embed["model"]), dimension=int(embed["dimension"]),
                           version=str(embed["embedding_config_version"]), provider=provider,
                           endpoint=endpoint_name, base_url=base_url, api_key_env=api_key_env)


def embedding_api_key(config: EmbeddingConfig, env: Mapping[str, str] | None = None) -> str | None:
    """Khóa deployment của endpoint embedding; không ghi hoặc đưa giá trị vào lỗi."""
    value = (os.environ if env is None else env).get(config.api_key_env)
    return value.strip() if value and value.strip() else None


def embedding_client(config: EmbeddingConfig, env: Mapping[str, str] | None = None,
                     factory: Callable[..., Any] | None = None) -> Any:
    """Dựng OpenAI SDK cho OpenAI trực tiếp hoặc endpoint tương thích đã pin trong catalog."""
    key = embedding_api_key(config, env)
    if key is None:
        raise EmbeddingError(f"Chưa đặt {config.api_key_env} cho embedding")
    if factory is None:
        from openai import OpenAI

        factory = OpenAI
    options: dict[str, Any] = {"api_key": key}
    if config.base_url is not None:
        options["base_url"] = config.base_url
    return factory(**options)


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
