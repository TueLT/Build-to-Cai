"""Nhận diện người dùng TẠM cho môi trường local, thay cho SSO còn bị chặn ở T05.

Chỉ bật khi `CAI_DEV_IDENTITY=1`, và chỉ cho phép khi `CAI_ENV` (bắt buộc, không có mặc định) là
`local`, `test` hoặc `demo` (demo login; deployment `demo` phải nằm sau access gate như Cloudflare
Access / basic auth). `production` từ chối khởi động. Khi tắt, mọi request tới route nghiệp vụ trả 401. **Xóa nguyên file này khi có SSO thật**:
đây là bước authentication giả, các bước authorize/approval/audit phía sau vẫn là thật.
"""

import os
from typing import Annotated

from fastapi import Header

from api.errors import ApiError, unauthorized
from runtime_config import DEMO_FEATURE_ENVIRONMENTS, ENVIRONMENT_ENV, deployment_environment

DEV_IDENTITY_ENV = "CAI_DEV_IDENTITY"
DEV_USER_HEADER = "X-Dev-User"
ALLOWED_ENVIRONMENTS = DEMO_FEATURE_ENVIRONMENTS


def dev_identity_enabled() -> bool:
    return os.environ.get(DEV_IDENTITY_ENV) == "1"


def assert_dev_identity_is_safe() -> None:
    """Chặn khởi động nếu bật nhận diện tạm ngoài môi trường local/test/demo.

    `CAI_ENV` thiếu/sai đã bị `create_app()` từ chối trước; đọc lại ở đây để hàm tự đứng được.
    """
    if not dev_identity_enabled():
        return
    environment = deployment_environment()
    if environment not in ALLOWED_ENVIRONMENTS:
        raise RuntimeError(
            f"{DEV_IDENTITY_ENV}=1 chỉ dùng được khi {ENVIRONMENT_ENV} là {sorted(ALLOWED_ENVIRONMENTS)}; "
            f"hiện tại là {environment!r}. Dùng SSO thật cho môi trường này."
        )


def verified_user_id(
    x_dev_user: Annotated[str | None, Header(alias=DEV_USER_HEADER)] = None,
) -> str:
    """Danh tính 'đã xác minh' của request; header chỉ được tin khi dev identity đang bật."""
    if not dev_identity_enabled():
        raise unauthorized("Chưa cấu hình authentication (SSO chưa sẵn sàng, T05).")
    if not x_dev_user:
        raise ApiError(401, "unauthenticated", f"Thiếu header {DEV_USER_HEADER}.")
    return x_dev_user
