"""Múi giờ của org trong chỉ dẫn hệ thống của agent: Template/skill không ghi cứng múi giờ, tool cần IANA timezone
(lịch họp, lịch chạy) lấy từ dòng này (`CAI_MEETING_TIMEZONE`)."""

from harness.runtime.openai_model import timezone_line


def test_timezone_line_follows_org_config(monkeypatch):
    monkeypatch.setenv("CAI_MEETING_TIMEZONE", "Asia/Bangkok")
    assert timezone_line().startswith("Múi giờ của org: Asia/Bangkok ")
    monkeypatch.delenv("CAI_MEETING_TIMEZONE")
    assert "Asia/Ho_Chi_Minh" in timezone_line()


def test_invalid_timezone_is_left_out(monkeypatch):
    monkeypatch.setenv("CAI_MEETING_TIMEZONE", "Not/AZone")
    assert timezone_line() == ""


def test_requester_timezone_goes_in_the_request_message_only_when_chosen():
    """Spec 140 §8c (ST-3): múi giờ requester đã chọn đi trong message của yêu cầu (`requester_timezone`), không trong
    instructions (prefix prompt cache dùng chung giữa các requester); chưa chọn thì không gửi."""
    import json

    from harness.runtime.openai_model import _payload_body
    from harness.runtime.transcript import begin_turn
    from harness.runtime.types import ModelContext

    assert "requester_timezone trong message của yêu cầu" in timezone_line()
    base = ModelContext(run_id="r", agent_id="sample-orchestrator", phase="act", objective="o", scope_ref="s")
    for context, expected in ((base.model_copy(update={"requester_timezone": "Asia/Tokyo"}), "Asia/Tokyo"),
                              (base, None)):
        entries = begin_turn(context, protocol="native", model="m", step="s")["entries"]
        request = json.loads(next(entry for entry in entries if entry.get("r") == "request")["i"]["content"][0]["text"])
        assert request.get("requester_timezone") == expected
        assert _payload_body(context).get("requester_timezone") == expected
        assert "requester_timezone" not in entries[0]["i"]["content"][0]["text"]
