# ADR 033 — Máy tính của chính người dùng: helper nối ra ngoài, relay theo luồng, `sessiond` dùng lại

- Trạng thái: Proposed — chờ owner chọn phương án PC-11 (thẻ chọn trong thread bước 5, 23/10/2026)
- Ngày soạn: 23/10/2026
- Decision owner: owner (Project Lead)
- Spec liên quan: [Spec 173](../specs/173-personal-computer-helper.md); [ADR 032](032-agent-computer-architecture.md)
  (máy cloud), [Spec 170](../specs/170-agent-computer-sessions-and-tools.md) §12

## Bối cảnh

Máy người dùng nằm sau NAT/tường lửa, không có địa chỉ cho worker nối vào. Máy cloud đã có giao thức `sessiond`
(websocket `/rpc`, `/cdp`, `/frames`, bearer token) mà driver, duyệt, trace, live view đều dùng. Agent local nghe cổng
trên localhost đã bị trang web chiếm qua websocket (OpenClaw, "ClawJacked", 02/2026, nguồn ở Spec 173).

## Quyết định

1. **Helper chỉ nối ra.** Helper mở websocket điều khiển tới API bằng token máy; không nghe cổng nào ngoài loopback.
   Route của helper và relay từ chối mọi request có `Origin` (trang web luôn gửi `Origin` khi mở websocket).
2. **Một websocket cho mỗi luồng, nối ngược.** Consumer nối vào relay; relay gửi `open` cho helper; helper mở websocket
   mới tới `helper/streams/{id}`; relay ghép hai đầu. Không ghép kênh trên một kết nối.
3. **`sessiond` dùng lại nguyên** trên máy người (module Python giống máy cloud, chạy local, nghe 127.0.0.1, kiểm token
   phiên). Backend `device` chỉ đổi địa chỉ thành relay; mọi luật duyệt và trace của Spec 172 giữ nguyên.
4. **Hai lớp xác thực ở relay:** vé `computer.relay` mã hoá phong bì (chỉ thành phần có khóa chủ tạo được) cho
   `start`/`stop`; token phiên (relay so hash do helper báo, `sessiond` kiểm lại) cho luồng dữ liệu.
5. **Hồ sơ trình duyệt ở lại máy người**; cAI chỉ giữ danh sách site đã cho phép.
6. **Ghép bằng mã sinh trong trình duyệt đã đăng nhập** (không phải mã do helper hiện ra như RFC 8628), để kẻ lạ không
   đưa được mã của họ cho người duyệt.

## Hệ quả

- Không cần mở cổng, VPN hay dịch vụ tunnel bên ngoài. Một instance API giữ kết nối của một máy; khi có nhiều instance,
  `computer_devices.relay_url` chỉ worker tới đúng instance (chưa cần lúc này).
- Mọi luồng đi qua API nên băng thông live view của máy người tính vào API; tin tối đa 16 MiB nên file tải xuống trên
  máy người giới hạn 10 MB.
- Helper là code Python mở (zipapp dựng từ module của API); app desktop ký code là việc sau.

## Phương án đã loại

- **Ghép kênh trên một websocket:** ít kết nối hơn nhưng phải tự làm flow control và chịu chặn đầu dòng (khung hình
  live view chặn RPC).
- **Tunnel ngoài (Tailscale, Cloudflare Tunnel, ngrok):** thêm tài khoản và dịch vụ thứ ba cho mỗi người dùng.
- **Helper nghe cổng local cho trang cAI gọi:** đúng mô hình đã bị ClawJacked khai thác.
