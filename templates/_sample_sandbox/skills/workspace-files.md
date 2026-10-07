---
skill_id: workspace-files
name: Thao tác file trong workspace
description: Quy trình list/read/write file của cây run bằng workspace_files; ranh giới và quy tắc phiên bản
required_tools: [workspace_files]
---
# Thao tác file trong workspace (Spec 031 §1)

## Phạm vi

Workspace của một yêu cầu = file của run hiện tại + run con đã kết thúc (kết quả trả về cha) + file được cha truyền
qua `input_refs`. Không thấy file của run cha hay run anh em — đây là chủ đích, không xin "mở rộng".

## Ba thao tác

- `op: list` — luôn làm trước khi động vào file: tên, file_id, loại, số dòng/cột, lời gọi đã sinh ra file.
- `op: read` — đọc theo đoạn (`offset`/`limit` ký tự), theo `name` hoặc `file_id`; đọc tiếp bằng `offset` khi còn.
  Chỉ dùng cho text; bảng/nhị phân lớn dùng `code_sandbox`.
- `op: write` — tạo **file mới** (tên phẳng, không đường dẫn). Không có thao tác xóa hay sửa: ghi cùng tên tạo phiên
  mới; cần "sửa" thì viết file mới có hậu tố rõ nghĩa (`-v2`, `-filtered`).

## Khi giao việc

Cho run con thấy file bằng `input_refs` dạng `file:<file_id>` trong assignment — chỉ truyền file con thực sự cần.
