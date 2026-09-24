"""Dependency dựng PlatformServices từ môi trường.

Không có CAI_DATABASE_URL thì route nghiệp vụ trả 503, còn `/api/health` vẫn chạy: health chỉ
xác nhận process sống, không chứng minh DB/model/integration sẵn sàng.
"""

import os
from functools import lru_cache
from pathlib import Path

from fastapi import Request

from api.errors import unavailable
from persistence.db import DatabaseNotConfigured, create_engine_from_env
from task_services.platform import PlatformServices
from template.repository import policy_repository

POLICY_DIR_ENV = "CAI_POLICY_DIR"
DEFAULT_POLICY_DIR = Path(__file__).resolve().parents[2] / "configs" / "policies"


def policy_directory() -> Path:
    return Path(os.environ.get(POLICY_DIR_ENV, DEFAULT_POLICY_DIR))


@lru_cache(maxsize=1)
def _services_from_env() -> PlatformServices:
    engine = create_engine_from_env()
    # Quy tắc chuyển tiếp Spec 009: org có Template dùng policy sinh từ Template, org khác dùng file.
    return PlatformServices(engine, policies=policy_repository(engine, policy_directory()))


def reset_services_cache() -> None:
    _services_from_env.cache_clear()


def get_services(request: Request) -> PlatformServices:
    override = getattr(request.app.state, "services", None)
    if override is not None:
        return override
    try:
        return _services_from_env()
    except DatabaseNotConfigured as exc:
        raise unavailable("Chưa cấu hình database cho API.") from exc
