"""Ingest corpus Google Drive vào pgvector cho retrieval thật (ADR 008 giai đoạn 1).

Chạy: `npm run google:ingest`  (cần .env có CAI_GOOGLE_* và OPENAI_API_KEY)

Liệt kê Google Docs trong thư mục demo, export markdown, chunk theo heading, embed
bằng model pin trong `configs/models.json` (đề xuất T06 — ADR 008 §6, chờ Project
Lead chốt), rồi ghi generation mới vào PostgreSQL trong một transaction. Ingest lỗi
thì generation cũ giữ nguyên (Spec 006 §4).
"""

import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO_ROOT / "backend"))

for _stream in (sys.stdout, sys.stderr):
    _reconfigure = getattr(_stream, "reconfigure", None)
    if _reconfigure is not None:
        _reconfigure(encoding="utf-8")

from openai import OpenAI  # noqa: E402 — phải chèn backend vào sys.path trước

from integrations.google_auth import GoogleAuthError, GoogleCredentials  # noqa: E402
from integrations.google_drive import (  # noqa: E402
    DEFAULT_CORPUS_REF,
    GoogleSourceError,
    ingest_drive_corpus,
)
from persistence.db import create_engine_from_env  # noqa: E402


def _required(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"Chưa đặt {name} trong .env (xem .env.example)")
    return value


def main() -> None:
    credentials = GoogleCredentials.from_env()
    folder_id = _required("CAI_GOOGLE_DRIVE_FOLDER_ID")
    api_key = _required("OPENAI_API_KEY")
    config_dir = Path(os.environ.get("CAI_CONFIG_DIR", REPO_ROOT / "configs"))
    embed_config = json.loads((config_dir / "models.json").read_text(encoding="utf-8")).get(
        "embeddings"
    ) or {}
    missing = [key for key in ("model", "dimension", "embedding_config_version") if not embed_config.get(key)]
    if missing:
        raise SystemExit(
            "configs/models.json thiếu pin embeddings: " + ", ".join(missing)
            + " (đề xuất T06 — ADR 008 §6)"
        )

    engine = create_engine_from_env()
    client = OpenAI(api_key=api_key)
    try:
        summary = ingest_drive_corpus(
            credentials=credentials,
            folder_id=folder_id,
            corpus_ref=DEFAULT_CORPUS_REF,
            engine=engine,
            embed_client=client,
            embed_config=embed_config,
            config_dir=config_dir,
        )
    except (GoogleAuthError, GoogleSourceError) as error:
        raise SystemExit(f"Ingest thất bại: {error}") from None
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(
        "\nIngest xong. Restart API + worker (để build_worker dựng GoogleDriveKnowledgePort),"
        "\nrồi chạy demo trên browser với CAI_SOURCE_PROVIDER=google."
    )


if __name__ == "__main__":
    main()
