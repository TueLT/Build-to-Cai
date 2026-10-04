"""Persistent memory của agent (F16): một file duy nhất `/memories/MEMORY.md` theo (org, agent),
tự tạo, nơi lưu thông tin quan trọng và chỉ dẫn mà người dùng yêu cầu lưu giữa các run.

- `model`: ba lệnh (view/append/replace, không cần path), trần cấu hình.
- `store`: DB (`memory_files`, `memory_file_revisions`).
- `service`: tự tạo (`ensure_memory`), ngữ nghĩa ba lệnh, trần, khối context (`memory_prompt_block`).
- `port`: gate quyền cho graph (`source.read` trên resource `memory`, có audit).
"""
