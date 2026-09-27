# Provenance: phần harness chuyển thể từ Hermes Agent

- Nguồn: Hermes Agent (Nous Research), commit `be59f0411e8fffa1e6f48425f7885c5c6badb705`, MIT License (toàn văn bên dưới).
- Đường vào cAI: PR #61 (tác giả Tri Tue) ghi nguồn này trong `docs/implementation/hermes-harness-provenance.md` của nhánh PR; [Spec 017](../specs/017-harness-reliability.md) chỉ mang sang phần đã wire và đã làm lại trên graph hợp nhất (Spec 015).
- Bảng dưới chỉ liệt kê phần **thực sự có trong code cAI**. Các hàng khác trong bảng provenance của PR #61 (tool dispatch, parallel batch, summary/context budget, iteration budget, schema sanitizer, stale monitor) không được mang sang.

| Nguồn Hermes | Đích cAI | Phân loại và khác biệt |
| --- | --- | --- |
| `tools/async_delegation.py`: `sweep_orphaned_completions`, `restore_undelivered_completions`; regression `tests/tools/test_async_delegation_orphan_sweep.py` | `backend/harness/coordination/worker.py` (`Worker.resume_completed_assignments`), `backend/harness/coordination/orchestrator.py` (`Coordinator.resume_completed_assignments`), bước "resume completed assignments" trong `runner.py`; test `backend/tests/integration/test_harness_recovery.py`, `backend/tests/unit/test_harness_topology.py::test_lost_parent_wakeup_is_resumed_once_by_sweep` | **Chuyển thể hành vi, không copy code.** Giữ ý: kết quả con đã bền nhưng chưa giao được cho cha thì một vòng quét định kỳ tìm lại và giao lại đúng một lần nhờ claim nguyên tử. **Khác Hermes:** nguồn sự thật là PostgreSQL (run cha `waiting_children` mà mọi assignment đã có `result`), claim bằng lease request gốc (`_in_pass`) + CAS `waiting_children → running` sẵn có; không có hàng đợi/SQLite/PID/profile routing, không ack/defer riêng |

Code ở đích viết theo contract cAI, không phải bản sao file Hermes. Chỗ chuyển thể có comment ghi nguồn và MIT notice ngay tại `Worker.resume_completed_assignments`. Khi mang thêm hành vi hoặc đoạn code từ Hermes, thêm hàng vào bảng này và giữ notice.

## MIT License của nguồn Hermes

MIT License

Copyright (c) 2025 Nous Research

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
