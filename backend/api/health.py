"""Readiness của API cho load balancer và deploy (Spec 103 §4): `GET /api/health/ready`.

200 khi kết nối được DB và schema đã ở head của Alembic; 503 kèm mã lý do (không lộ chi tiết hạ tầng) khi chưa cấu
hình DB, DB không trả lời hoặc còn migration chưa chạy. `/api/health` (liveness) giữ nguyên: chỉ xác nhận process sống.
"""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text

from api.deps import get_services
from api.errors import ApiError

router = APIRouter()
BACKEND_DIR = Path(__file__).resolve().parents[1]


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    reason: Literal["database_not_configured", "database_unavailable", "migrations_pending"] | None = None


@lru_cache(maxsize=1)
def migration_heads() -> frozenset[str]:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return frozenset(ScriptDirectory.from_config(config).get_heads())


def _app_engine(request: Request):
    """Engine (và pool) mà các route nghiệp vụ dùng; None khi API chưa cấu hình DB."""
    try:
        return get_services(request).engine
    except ApiError:
        return None


def readiness(engine) -> ReadinessResponse:
    if engine is None:
        return ReadinessResponse(status="not_ready", reason="database_not_configured")
    try:
        with engine.connect() as conn:
            current = set(conn.execute(text("SELECT version_num FROM alembic_version")).scalars())
    except Exception:
        return ReadinessResponse(status="not_ready", reason="database_unavailable")
    if current != set(migration_heads()):
        return ReadinessResponse(status="not_ready", reason="migrations_pending")
    return ReadinessResponse(status="ready")


@router.get("/api/health/ready", response_model=ReadinessResponse, tags=["health"],
            responses={503: {"model": ReadinessResponse}})
def ready(request: Request) -> JSONResponse:
    """Readiness: DB trả lời và schema ở head của Alembic."""
    result = readiness(_app_engine(request))
    return JSONResponse(result.model_dump(exclude_none=True), status_code=200 if result.status == "ready" else 503)
