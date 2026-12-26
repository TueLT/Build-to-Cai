"""Kho tri thức đã tháo khỏi sản phẩm (Spec 176), như Telegram (ADR 012).

Agent không có tool `knowledge_*`, run không nạp corpus (`full_context`, `outline`) và không ghim snapshot, không route
`/corpora`, worker không tự nạp. Template version cũ còn `corpora.yaml` vẫn nạp được nhưng runtime bỏ qua. Code và bảng
`knowledge_*` giữ để tham khảo.

`WIRED` mặc định tắt. Spec 180 cho deployment local/test/demo chủ động bật lại bằng
`CAI_LEGACY_KNOWLEDGE_ENABLED=true` để chạy fixture/showcase tổng hợp; production bị từ chối. Test vẫn có thể
`monkeypatch.setattr(legacy, "WIRED", True)`. Người đọc cờ tra `legacy.WIRED` lúc gọi (không chép giá trị lúc import).
"""

from runtime_config import legacy_knowledge_enabled

WIRED = legacy_knowledge_enabled()
