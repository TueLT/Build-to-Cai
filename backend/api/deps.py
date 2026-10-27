"""Dependency dựng PlatformServices từ môi trường.

Không có CAI_DATABASE_URL thì route nghiệp vụ trả 503, còn `/api/health` vẫn chạy: health chỉ
xác nhận process sống, không chứng minh DB/model/integration sẵn sàng.
"""

from functools import lru_cache

from fastapi import Request

from api.errors import unavailable
from persistence.db import DatabaseNotConfigured, create_engine_from_env, require_rls_role
from persistence.org_settings import install as install_org_settings
from runtime_config import deployment_environment
from task_services.platform import PlatformServices
from template.repository import policy_repository


@lru_cache(maxsize=1)
def _services_from_env() -> PlatformServices:
    engine = create_engine_from_env()
    # Spec 110: lần đầu dựng service ở production cũng kiểm vai trò (khi DB chưa sẵn lúc khởi động).
    if deployment_environment() == "production":
        require_rls_role(engine, "production")
    # Spec 177 §3: múi giờ, giờ làm việc và hạn duyệt theo tổ chức.
    install_org_settings(engine)
    # Policy chỉ sinh từ Template version hiện hành; org chưa có Template → 409 template_not_configured.
    return PlatformServices(engine, policies=policy_repository(engine))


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
