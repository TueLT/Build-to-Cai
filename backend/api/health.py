"""Readiness của API cho load balancer và deploy (Spec 103 §4): `GET /api/health/ready`.

200 khi kết nối được DB và schema không cũ hơn image: ở head của Alembic, hoặc ở revision image không biết (DB đã được
image mới hơn migrate; migration theo kiểu expand/contract nên code cũ vẫn chạy được, nhờ vậy task cũ không rớt khỏi ALB
giữa lúc deploy và rollback không cần hạ schema). 503 kèm mã lý do (không lộ chi tiết hạ tầng) khi chưa cấu hình DB, DB
không trả lời hoặc DB còn ở revision cũ hơn head của image. `/api/health` (liveness) giữ nguyên: chỉ xác nhận process
sống.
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
def _script_directory():
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    return ScriptDirectory.from_config(config)


@lru_cache(maxsize=1)
def migration_heads() -> frozenset[str]:
    return frozenset(_script_directory().get_heads())


@lru_cache(maxsize=1)
def known_revisions() -> frozenset[str]:
    return frozenset(revision.revision for revision in _script_directory().walk_revisions())


def schema_behind(current: set[str]) -> bool:
    """DB cũ hơn image: chưa có revision nào, hoặc có revision image biết mà không phải head."""
    if not current:
        return True
    return any(version in known_revisions() and version not in migration_heads() for version in current)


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
    if schema_behind(current):
        return ReadinessResponse(status="not_ready", reason="migrations_pending")
    return ReadinessResponse(status="ready")


@router.get("/api/health/ready", response_model=ReadinessResponse, tags=["health"],
            responses={503: {"model": ReadinessResponse}})
def ready(request: Request) -> JSONResponse:
    """Readiness: DB trả lời và schema không cũ hơn head Alembic của image."""
    result = readiness(_app_engine(request))
    return JSONResponse(result.model_dump(exclude_none=True), status_code=200 if result.status == "ready" else 503)
