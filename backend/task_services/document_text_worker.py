"""Process con rút chữ PDF/DOCX (Spec 169): `python -m task_services.document_text_worker <đuôi> <giây CPU>`, byte file
qua stdin, JSON `{ok, text, pages, truncated}` hoặc `{ok: false, code, message}` qua stdout. Tự đặt trần bộ nhớ và CPU
trước khi đọc byte; chỉ import phần thuần (`domain`) để khởi động nhanh. Cha: `task_services.document_text`."""

import json
import logging
import sys

from domain.documents import extract_text
from domain.uploads import UploadRejected

MEMORY_BYTES = 512_000_000  # đo: PDF 300 trang dùng khoảng 40 MB RSS
UNREADABLE = "Không đọc được chữ trong tài liệu này (quá nặng hoặc quá lâu). Thử bản nhẹ hơn hoặc lưu lại thành PDF mới."


def _limit_self(cpu_seconds: int) -> None:
    # `resource` chỉ có trên POSIX. Trên Windows process cha vẫn áp trần thời gian;
    # không được để worker chết trước khi trả JSON chỉ vì thiếu module này.
    try:
        import resource
    except ModuleNotFoundError:
        return

    for limit, value in ((resource.RLIMIT_AS, MEMORY_BYTES), (resource.RLIMIT_CPU, cpu_seconds)):
        try:
            resource.setrlimit(limit, (value, value))
        except (ValueError, OSError):  # nền tảng không hỗ trợ (macOS với RLIMIT_AS): vẫn còn trần thời gian của cha
            pass


def main(argv: list[str]) -> int:
    extension = argv[1] if len(argv) > 1 else ""
    cpu = int(argv[2]) if len(argv) > 2 and argv[2].isdigit() else 30
    _limit_self(cpu)
    logging.disable(logging.CRITICAL)  # pypdf log cảnh báo theo nội dung file: không để lọt ra stderr/log
    content = sys.stdin.buffer.read()
    try:
        result = extract_text(extension, content)
        payload = {"ok": True, "text": result.text, "pages": result.pages, "truncated": result.truncated}
    except UploadRejected as rejected:
        payload = {"ok": False, "code": rejected.code, "message": rejected.message}
    except (MemoryError, RecursionError):
        payload = {"ok": False, "code": "file_unreadable", "message": UNREADABLE}
    sys.stdout.write(json.dumps(payload, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
