"""Ingest một corpus `indexed` của Template vào pgvector (ADR 010 §4, §10; Spec 009 §7).

Chạy: `npm run google:ingest -- --org <org_id> --corpus <corpus_id>`  (cần .env có OPENAI_API_KEY;
corpus nguồn Google Drive cần thêm CAI_GOOGLE_* và biến `env:` mà Template khai).

Cấu hình corpus đọc từ DB (bảng `corpora` của Template version hiện hành), không đọc file: nguồn
(`fixture_file` trong Template hoặc thư mục Drive), `top_k`, `min_similarity`. Tài liệu chunk theo
heading (tiền tố tiêu đề + đường dẫn heading, locator duy nhất), embed bằng model pin trong
`configs/models.json`, rồi ghi generation mới cho (org, corpus) trong một transaction. Ingest lỗi
thì generation cũ giữ nguyên (Spec 006 §4). Corpus `full_context` không cần ingest.
"""

import argparse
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

from integrations.google_drive import drive_loader_from_env  # noqa: E402
from knowledge.corpora import CorpusNotFound  # noqa: E402
from knowledge.documents import SourceUnavailable  # noqa: E402
from knowledge.embedding import EmbeddingError, OpenAIEmbedder, load_embedding_config  # noqa: E402
from knowledge.ingest import IngestError, ingest_corpus  # noqa: E402
from persistence.db import create_admin_engine_from_env  # noqa: E402
from persistence.tenancy import system_entry  # noqa: E402


@system_entry("cli: nạp corpus demo cho org được chọn")
def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest corpus indexed của Template vào pgvector.")
    parser.add_argument("--org", required=True, help="org_id có Template đã seed.")
    parser.add_argument("--corpus", required=True, help="corpus_id trong corpora.yaml (strategy: indexed).")
    args = parser.parse_args()
    api_key = os.environ.get("OPENAI_API_KEY")
    if not api_key:
        raise SystemExit("Chưa đặt OPENAI_API_KEY trong .env (xem .env.example)")
    config_dir = Path(os.environ.get("CAI_CONFIG_DIR", REPO_ROOT / "configs"))
    try:
        embedder = OpenAIEmbedder(OpenAI(api_key=api_key), load_embedding_config(config_dir))
        summary = ingest_corpus(create_admin_engine_from_env(), org_id=args.org, corpus_id=args.corpus,
                                embedder=embedder, drive_loader=drive_loader_from_env())
    except (CorpusNotFound, SourceUnavailable, EmbeddingError, IngestError) as error:
        raise SystemExit(f"Ingest thất bại: {error}") from None
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print("\nIngest xong. Run mới truy xuất generation mới ngay; không cần restart worker.")


if __name__ == "__main__":
    main()
