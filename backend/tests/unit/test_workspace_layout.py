"""Spec 068 §1: bố cục workspace dạng lưới `{ref, x, y, w, h}` (12 cột, widget dồn lên) — đổi bố cục cũ `{ref, size}`
khi đọc, bố cục mặc định, ghim widget mới vào góc trên bên trái, kiểm biên ở contract route. Không cần DB."""

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from task_services import workspace as service
from task_services.workspace import WorkspaceServices, compact_layout, normalize_layout, pack_sizes, pin_to_top


def cell(ref: str, x: int, y: int, w: int, h: int) -> dict:
    return {"ref": ref, "x": x, "y": y, "w": w, "h": h}


DEFAULT = [cell("platform:action", 0, 0, 6, 6), cell("platform:overview", 6, 0, 6, 6),
           cell("platform:agents", 0, 6, 12, 9)]


def test_size_table_matches_the_documented_grid():
    # Bảng cỡ khởi đầu dùng chung với web (widgetSpec.ts SIZE_GRID).
    assert service.SIZE_GRID == {"s": (4, 6), "m": (6, 6), "l": (12, 9)}


def test_old_size_layout_converts_on_read_by_packing_rows_in_saved_order():
    old = [{"ref": "user:wg_a", "size": "s"}, {"ref": "platform:action", "size": "s"},
           {"ref": "platform:overview", "size": "m"}, {"ref": "platform:agents", "size": "l"},
           {"ref": "template:x", "size": "s"}]
    assert normalize_layout(old) == [
        cell("user:wg_a", 0, 0, 4, 6), cell("platform:action", 4, 0, 4, 6),  # m không vừa 4 cột còn lại → xuống hàng
        cell("platform:overview", 0, 6, 6, 6), cell("platform:agents", 0, 12, 12, 9), cell("template:x", 0, 21, 4, 6),
    ]


def test_grid_layout_from_the_database_is_clamped_and_floated_up():
    stored = [cell("user:a", 10, 7, 6, 40), cell("user:b", 0, 30, 4, 0)]
    assert normalize_layout(stored) == [cell("user:b", 0, 0, 4, 1), cell("user:a", 6, 0, 6, 24)]


def test_compaction_floats_widgets_up_and_pushes_overlaps_down():
    # c chồng lên a → xuống ngay dưới a; b không vượt qua c được; d lên tới đáy a (cột 0–1 trống từ hàng 3).
    assert compact_layout([cell("a", 0, 0, 6, 3), cell("b", 6, 9, 6, 2), cell("c", 3, 1, 6, 2), cell("d", 0, 10, 2, 1)]) == [
        cell("a", 0, 0, 6, 3), cell("d", 0, 3, 2, 1), cell("c", 3, 3, 6, 2), cell("b", 6, 5, 6, 2)]


def test_default_layout_is_platform_then_template_cards_by_default_size():
    assert WorkspaceServices._default_layout({}) == DEFAULT
    assert pack_sizes(service.DEFAULT_PLATFORM_SIZES) == DEFAULT
    cards = {"template:huong-dan": SimpleNamespace(default_size="s", default_in_workspace=True),
             "template:an": SimpleNamespace(default_size="l", default_in_workspace=False)}
    assert WorkspaceServices._default_layout(cards) == [*DEFAULT, cell("template:huong-dan", 0, 15, 4, 6)]


def test_pinned_widget_goes_top_left_and_the_rest_move_down():
    assert pin_to_top(DEFAULT, "user:wg_1", "m") == [
        cell("user:wg_1", 0, 0, 6, 6), cell("platform:overview", 6, 0, 6, 6),  # không nằm dưới thẻ mới: về chỗ cũ
        cell("platform:action", 0, 6, 6, 6), cell("platform:agents", 0, 12, 12, 9)]
    assert pin_to_top(DEFAULT, "user:wg_1", "l") == [
        cell("user:wg_1", 0, 0, 12, 9), cell("platform:action", 0, 9, 6, 6), cell("platform:overview", 6, 9, 6, 6),
        cell("platform:agents", 0, 15, 12, 9)]


# --- Contract `PUT /me/workspace/layout` (không cần DB) ---


@pytest.fixture
def stub_client(monkeypatch):
    """Service giả cho danh tính + authorize; `save_layout` trả lại bố cục nhận được (không chạm DB)."""
    monkeypatch.setenv("CAI_DEV_IDENTITY", "1")
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setattr(WorkspaceServices, "save_layout",
                        lambda self, caller, *, items, expected_version: {"items": items, "version": expected_version + 1})

    class Stub:
        engine = None

    with TestClient(create_app()) as client:
        client.app.state.services = Stub()
        yield client


def put_layout(client: TestClient, items: list[dict]):
    return client.put("/api/v1/me/workspace/layout", headers={"X-Dev-User": "user-x"},
                      json={"items": items, "expected_version": 0})


def test_layout_inside_the_grid_is_accepted(stub_client):
    items = [cell("platform:action", 0, 0, 6, 6), cell("user:wg_1", 6, 0, 6, 24), cell("platform:agents", 0, 6, 12, 1)]
    response = put_layout(stub_client, items)
    assert response.status_code == 200 and response.json() == {"items": items, "version": 1}


@pytest.mark.parametrize("item", [
    cell("user:wg_1", 8, 0, 6, 6),   # x + w > 12
    cell("user:wg_1", 0, 0, 13, 6),  # w > 12
    cell("user:wg_1", 0, 0, 0, 6),   # w < 1
    cell("user:wg_1", -1, 0, 4, 6),  # x < 0
    cell("user:wg_1", 0, -1, 4, 6),  # y < 0
    cell("user:wg_1", 0, 0, 4, 0),   # h < 1
    cell("user:wg_1", 0, 0, 4, 25),  # h > 24
    cell("user:wg_1", 0, 1201, 4, 6),  # y > 1200
    {"ref": "user:wg_1", "size": "m"},  # dạng cũ: client phải gửi ô lưới
    {**cell("user:wg_1", 0, 0, 4, 6), "size": "m"},
], ids=["past-right-edge", "too-wide", "zero-width", "negative-x", "negative-y", "zero-height", "too-tall", "too-low",
        "old-shape", "extra-field"])
def test_layout_outside_the_grid_is_rejected(stub_client, item):
    assert put_layout(stub_client, [item]).status_code == 422
