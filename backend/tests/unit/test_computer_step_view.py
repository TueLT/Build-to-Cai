"""Thẻ máy tính trong view duyệt bước (Spec 172 §3): lấy đúng trường từ payload đã bind, hình dạng lạ thì bỏ."""

from api.mappers import _computer_step, _step_view

ACTION = {"kind": "action", "action_id": "ca_" + "a" * 32, "session_id": "cs_" + "b" * 32, "tool": "browser",
          "member": "click", "args_digest": "sha256:x", "url": "https://shop.example/cart", "title": "Giỏ hàng",
          "domain": "shop.example", "target_name": "Đặt hàng", "target": {"backend_node_id": 7, "name": "Đặt hàng"},
          "highlight": {"x": 10, "y": 20, "width": 80, "height": 24}, "reason": "submit_button",
          "reason_detail": "nút gửi", "viewport": [1280, 800], "description": "Bấm \"Đặt hàng\""}


def test_action_card_fields_and_unknown_keys_dropped():
    view = _computer_step(ACTION)
    assert view is not None and view.kind == "action" and view.highlight is not None
    assert (view.highlight.x, view.highlight.width) == (10, 80) and view.viewport == [1280, 800]
    assert view.reason == "submit_button" and view.target_name == "Đặt hàng"
    dumped = view.model_dump()
    assert "args_digest" not in dumped and "target" not in dumped


def test_sign_in_card_and_bad_shapes():
    sign_in = {**{k: v for k, v in ACTION.items() if k not in ("highlight", "reason", "target_name")},
               "kind": "sign_in", "member": "request_sign_in", "origin": "https://shop.example", "handoff_kind": "other"}
    view = _computer_step(sign_in)
    assert view is not None and view.kind == "sign_in" and view.highlight is None and view.origin == "https://shop.example"
    assert _computer_step(None) is None and _computer_step("x") is None
    assert _computer_step({**ACTION, "kind": "pay"}) is None
    assert _computer_step({**ACTION, "highlight": {"x": 1}}).highlight is None
    step = _step_view({"summary": "s", "reason": "r", "origin": "approval_rule", "agent_id": "agent", "computer": ACTION})
    assert step.computer is not None and step.computer.action_id == ACTION["action_id"]
    assert _step_view({"summary": "s", "reason": "r", "origin": "agent_request", "agent_id": "agent"}).computer is None
