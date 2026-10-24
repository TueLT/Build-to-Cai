"""Máy tính của agent: phiên trình duyệt và desktop (Spec 170–172, ADR 032).

- `netpolicy`: chính sách domain theo org, kiểm URL và địa chỉ không public (thuần, không I/O).
- `egress`: proxy egress của mỗi phiên.
- `sessiond`: daemon của một phiên (Chromium qua pipe CDP, Xvfb/desktop, proxy, API có token).
- `cdp`: client CDP (đồng bộ cho worker, bất đồng bộ cho API).
- `browser`, `desktop`: driver thao tác; `classify`: phân loại hành động trước mỗi call.
- `backends`: `local` (spawn sessiond), `agentcore`, `ecs` (tắt tới khi có AWS).
- `service`: phiên trong DB, lease, lưu hồ sơ mã hoá, bộ quét.
"""
