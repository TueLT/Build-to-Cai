"""Sinh artifact contract từ Pydantic/FastAPI; không sửa tay file sinh ra.

Chạy: `uv run --directory backend python -m api.export_contracts [--check]`.
`--check` không ghi file, trả exit code 1 nếu artifact trên đĩa lệch bản sinh.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from api.main import build_app
from api.schemas.events import CONTROL_FRAME_MODELS, EPHEMERAL_FRAME_MODELS, EVENT_MODELS

REPO_ROOT = Path(__file__).resolve().parents[2]
EVENT_SCHEMA_SUFFIX = ".schema.json"


def _dump(document: Any) -> str:
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def build_artifacts() -> dict[str, str]:
    """Map đường dẫn tương đối (từ repo root, dùng `/`) → nội dung file."""
    artifacts = {"contracts/openapi.json": _dump(build_app().openapi())}
    for name, model in {**EVENT_MODELS, **CONTROL_FRAME_MODELS, **EPHEMERAL_FRAME_MODELS}.items():
        artifacts[f"contracts/events/{name}{EVENT_SCHEMA_SUFFIX}"] = _dump(model.model_json_schema())
    return artifacts


def _stale_event_schemas(root: Path, artifacts: dict[str, str]) -> list[str]:
    events_dir = root / "contracts" / "events"
    if not events_dir.is_dir():
        return []
    existing = {
        path.relative_to(root).as_posix() for path in events_dir.glob(f"*{EVENT_SCHEMA_SUFFIX}")
    }
    return sorted(existing - artifacts.keys())


def check(root: Path = REPO_ROOT) -> list[str]:
    """Danh sách file lệch (thiếu, khác nội dung hoặc schema event thừa)."""
    artifacts = build_artifacts()
    drift = []
    for relative, content in artifacts.items():
        path = root / relative
        if not path.is_file() or path.read_bytes() != content.encode("utf-8"):
            drift.append(relative)
    return sorted(drift + _stale_event_schemas(root, artifacts))


def write(root: Path = REPO_ROOT) -> list[str]:
    """Ghi artifact và xóa schema event không còn model tương ứng."""
    artifacts = build_artifacts()
    for relative in _stale_event_schemas(root, artifacts):
        (root / relative).unlink()
    for relative, content in artifacts.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content.encode("utf-8"))
    return sorted(artifacts)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export OpenAPI + SSE event schemas.")
    parser.add_argument("--check", action="store_true", help="only check drift, do not write")
    args = parser.parse_args(argv)
    if args.check:
        drift = check()
        if drift:
            print("Contract artifacts drift from schema source:", file=sys.stderr)
            for relative in drift:
                print(f"  {relative}", file=sys.stderr)
            print("Regenerate: uv run --directory backend python -m api.export_contracts", file=sys.stderr)
            return 1
        print("Contract artifacts match schema source.")
        return 0
    for relative in write():
        print(f"wrote {relative}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
