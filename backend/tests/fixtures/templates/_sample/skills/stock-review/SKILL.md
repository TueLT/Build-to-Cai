---
skill_id: stock-review
name: Rà soát tồn kho theo kho
description: Dùng khi được giao rà soát tồn kho hoặc đơn xuất của một kho trong một khoảng ngày
required_tools: [metrics_query]
---

1. Xác định kho và khoảng ngày cần rà soát; thiếu thì hỏi lại, không tự chọn.
2. Gọi metrics_query cho tồn kho và đơn xuất của kho đó, cả kỳ này và tuần trước.
3. So sánh hai kỳ: nêu con số và nguồn đúng như kết quả tool trả về.
4. Chênh lệch chưa rõ nguyên nhân thì ghi là giả thuyết, không kết luận.
