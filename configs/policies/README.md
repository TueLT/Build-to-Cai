# Policy document theo org

Mỗi org một file `<org_id>.json`, đọc bởi `FilePolicyRepository` (đường dẫn đổi bằng `CAI_POLICY_DIR`).
`policy_version` **không** ghi trong file: nó được tính từ nội dung cùng action registry trong code.

```json
{
  "org_id": "org-vi-du",
  "grants": [
    {
      "grant_id": "g-vi-du",
      "principal_type": "user",
      "principal_id": "user-vi-du",
      "action": "task.read",
      "resource_type": "task",
      "resource_id": "user-nhan-viec"
    }
  ],
  "approval_rules": []
}
```

Quy ước hiện tại, **đề xuất chờ chốt cùng registry (T04)**:

- Grant trỏ tới resource cụ thể; wildcard bị từ chối khi load.
- Resource của `task.*` và `notification.*` mang ID của **người nhận**: "được giao việc cho người này".
- `approval.*` và `handoff.read` mang ID của **người duyệt/người yêu cầu**.
- Quyền theo từng conversation/task cụ thể do membership trong DB quyết định, không đặt trong file này.
- Grant của agent và của người yêu cầu giao nhau tạo thành execution scope của run (`governance/auth/scopes.py`).

Không commit file policy của môi trường thật vào repo khi nó chứa danh tính thật; giá trị demo do
Project Lead cung cấp (T04). Chưa có file nào ở đây: tài khoản và grant demo chưa được chốt.
