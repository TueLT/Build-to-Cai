"""Kho tri thức đã tháo khỏi sản phẩm (Spec 176), như Telegram (ADR 012).

Agent không có tool `knowledge_*`, run không nạp corpus (`full_context`, `outline`) và không ghim snapshot, không route
`/corpora`, worker không tự nạp. Template version cũ còn `corpora.yaml` vẫn nạp được nhưng runtime bỏ qua. Code và bảng
`knowledge_*` giữ để tham khảo.

`WIRED` chỉ test legacy bật lại (`monkeypatch.setattr(legacy, "WIRED", True)`), như test Telegram tự gắn router; không biến
môi trường nào bật được. Người đọc cờ tra `legacy.WIRED` lúc gọi (không chép giá trị lúc import).
"""

WIRED = False
