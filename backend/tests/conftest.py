"""Cấu hình chung cho unit + integration test.

`CAI_ENV` là bắt buộc cho API/worker (không có mặc định, `runtime_config.deployment_environment`).
Test chạy như môi trường `test` trừ khi shell đã đặt giá trị khác; test cần kiểm nhánh thiếu/sai
`CAI_ENV` tự `monkeypatch.delenv`/`setenv`.
"""

import os

os.environ.setdefault("CAI_ENV", "test")
