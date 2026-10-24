"""Route mới phải được review authorization trước khi thêm (scope §5 bước 5).

Không cần database: chỉ so tập route của app với bảng `tests/route_authorization.py`. Hành vi thật
(gọi từng route bằng member không role) nằm ở test integration cùng tên.
"""

from api.main import create_app
from tests.route_authorization import PUBLIC_ROUTES, ROUTES, app_routes


def test_every_route_has_exactly_one_reviewed_entry():
    routes = app_routes(create_app())
    missing = sorted(routes - ROUTES.keys() - PUBLIC_ROUTES.keys())
    stale = sorted((ROUTES.keys() | PUBLIC_ROUTES.keys()) - routes)
    assert not missing, f"Route chưa có entry authorization trong tests/route_authorization.py: {missing}"
    assert not stale, f"Entry không còn route tương ứng: {stale}"
    assert not ROUTES.keys() & PUBLIC_ROUTES.keys()


def test_enumeration_covers_every_openapi_operation():
    """Phòng việc cách duyệt route bỏ sót router được include (dựa vào cấu trúc nội bộ FastAPI)."""
    app = create_app()
    documented = {(method.upper(), path) for path, operations in app.openapi()["paths"].items()
                  for method in operations}
    assert documented <= app_routes(app)


def test_every_non_403_expectation_documents_its_reason():
    for key, expectation in ROUTES.items():
        # 201: route chỉ ghi item của chính viewer (góp ý, Spec 140 §7); vẫn cần lý do như 200.
        # 409: route chỉ đụng dữ liệu của chính viewer nhưng trạng thái của viewer không hợp (đăng xuất thiết bị khác khi
        # không đi bằng phiên Google, Spec 112 §3); vẫn cần lý do.
        # 204: route chỉ ghi dữ liệu của chính viewer và không trả body (hiện diện thiết bị, Spec 168 §2); vẫn cần lý do.
        assert expectation.status in {200, 201, 204, 403, 404, 409}, key
        assert (expectation.status == 403) or expectation.reason, f"{key}: thiếu lý do cho {expectation.status}"
