"""Persistent memory của agent (Spec 054): kho file ảo `/memories` theo (org, agent), clone cơ chế
memory tool + auto memory của Claude.

- `model`: lệnh, quy tắc path, trần cấu hình.
- `store`: DB (`memory_files`, `memory_file_revisions`).
- `service`: ngữ nghĩa sáu lệnh + trần + chỉ mục `MEMORY.md`.
- `port`: gate quyền cho graph (`source.read` trên resource `memory`, có audit).
"""
