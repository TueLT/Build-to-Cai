"""Preference thông báo (Spec 140 §5): chuẩn hóa, nhóm theo kind, quyết định theo kênh × nhóm (không cần DB)."""

from persistence.notification_preferences import CATEGORIES, DEFAULTS, category_of, decide, normalize, view


def test_normalize_fills_defaults_and_drops_unknown_or_invalid_values():
    assert normalize(None) == DEFAULTS
    assert normalize({}) == DEFAULTS
    raw = {"channels": {"email": False, "browser": "yes", "sms": True},
           "categories": {"approvals": {"email": False}, "marketing": {"email": True}, "tickets": "off"}}
    result = normalize(raw)
    assert result["channels"] == {"email": False, "browser": False}
    assert result["categories"]["approvals"] == {"email": False, "browser": True}
    assert set(result["categories"]) == set(CATEGORIES)
    assert result["categories"]["tickets"] == DEFAULTS["categories"]["tickets"]
    # Không sửa DEFAULTS khi chuẩn hóa.
    assert DEFAULTS["channels"]["email"] is True


def test_category_of_maps_known_kinds_and_falls_back_to_approvals():
    assert category_of("approval.requested") == "approvals"
    assert category_of("access.requested") == "approvals"
    assert category_of("room.question") == "questions"
    assert category_of("task.assigned") == "questions"
    assert category_of("task.result") == "task_results"
    assert category_of("request.failed") == "task_results"
    assert category_of("agent.message") == "task_results"
    assert category_of("org.export_ready") == "task_results"
    assert category_of("room.mention") == "mentions"
    assert category_of("ticket.updated") == "tickets"
    assert category_of("routine.failed") == "routines"
    assert category_of("something.new") == "approvals"


def test_decide_needs_channel_and_category_and_in_app_is_always_on():
    stored = {"channels": {"email": True, "browser": False},
              "categories": {"mentions": {"email": True, "browser": True}}}
    assert decide(stored, "room.mention", "email") is True
    assert decide(stored, "room.mention", "browser") is False  # kênh tắt
    assert decide(stored, "task.result", "email") is False  # nhóm tắt theo mặc định
    assert decide({"channels": {"email": False, "browser": False}}, "approval.requested", "in_app") is True
    assert view({})["channels"] == {"in_app": True, "email": True, "browser": False}
