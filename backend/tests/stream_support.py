"""Client Responses giả cho model port: lượt model luôn đi qua `responses.stream` (Spec 125 §2).

`StreamViaCall` cho fake chỉ viết `parse`/`create` một `stream` không phát delta nào: request native (không có
`text_format`) đi qua `create`, request structured output qua `parse`, nên `calls` và lỗi giả của fake giữ nguyên.
"""

from typing import Any


class FinalOnlyStream:
    """Stream không có event; `get_final_response` trả response dựng sẵn."""

    def __init__(self, response: Any) -> None:
        self._response = response

    def __enter__(self) -> "FinalOnlyStream":
        return self

    def __exit__(self, *_: Any) -> bool:
        return False

    def __iter__(self):
        return iter(())

    def get_final_response(self) -> Any:
        return self._response


class StreamViaCall:
    def stream(self, **request: Any) -> FinalOnlyStream:
        call = self.parse if "text_format" in request or not hasattr(self, "create") else self.create
        return FinalOnlyStream(call(**request))
