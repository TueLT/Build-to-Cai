"""`cai-helper.pyz`: zipapp của helper dựng từ chính code của API (Spec 173 §2).

Gồm `computer.helper`, `computer.sessiond` và các module thuần nó cần (`egress`, `netpolicy`, `sandbox`, `xkeys`), cùng
gói `websockets` bản thuần Python (bỏ phần C tăng tốc: `websockets` tự dùng bản Python khi thiếu). Chạy được với
Python 3.12+ trên Windows, macOS, Linux; dựng một lần mỗi process rồi giữ trong bộ nhớ.
"""

import functools
import io
import os
import zipfile

import websockets

import computer

MODULES = ("helper", "sessiond", "egress", "netpolicy", "sandbox", "xkeys")
MAIN = "from computer.helper import main\n\nraise SystemExit(main())\n"
INIT = '"""Phần máy tính của cAI chạy trên máy người dùng (cai-helper)."""\n'
SHEBANG = b"#!/usr/bin/env python3\n"


def _package_files(package_dir: str, prefix: str):
    for root, dirs, files in os.walk(package_dir):
        dirs[:] = sorted(d for d in dirs if d != "__pycache__")
        for name in sorted(files):
            if name.endswith(".py"):
                path = os.path.join(root, name)
                yield path, prefix + "/" + os.path.relpath(path, package_dir).replace(os.sep, "/")


@functools.cache
def helper_bundle() -> bytes:
    buffer = io.BytesIO()
    buffer.write(SHEBANG)
    computer_dir = os.path.dirname(computer.__file__)
    with zipfile.ZipFile(buffer, "a", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("__main__.py", MAIN)
        archive.writestr("computer/__init__.py", INIT)
        for module in MODULES:
            archive.write(os.path.join(computer_dir, f"{module}.py"), f"computer/{module}.py")
        for path, name in _package_files(os.path.dirname(websockets.__file__), "websockets"):
            archive.write(path, name)
    return buffer.getvalue()
