"""Alias effect của org legacy (file-based, chưa có Template) — xóa ở Phase F (Spec 009).

Org legacy không có catalog effect: coordinator legacy đề xuất action cố định này với người
nhận tường minh trong prompt. Harness ánh xạ alias sang effect tổng quát (task + notification
cho `recipient_ref`), cùng port, gate và idempotency như effect của Template.
"""

LEGACY_EFFECT_TYPE = "create_hr_handoff"
