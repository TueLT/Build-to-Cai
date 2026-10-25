# SPEC 173 — Máy tính của chính người dùng: helper, ghép nối, relay, duyệt theo site (PC-11)

- Trạng thái: **Draft** — thiết kế theo phương án owner được đề xuất (thẻ chọn trong thread bước 5, 23/10/2026); owner
  chưa chọn. Code nằm ở PR riêng, không merge khi owner chưa chọn.
- Issue/PR: PR của thread bước 5 (xếp sau PR #272)
- Owner và nhóm phối hợp: BE/AI (thread bước 5); bước 3 (RLS, bộ test injection), bước 8 (UI Cài đặt và hội thoại)
- Người/ngày phê duyệt: chưa
- Quyết định nền: [ADR 032](../decisions/032-agent-computer-architecture.md), [ADR 033](../decisions/033-personal-computer-relay.md),
  [Spec 170](170-agent-computer-sessions-and-tools.md) §12 (hướng thiết kế), [Spec 171](171-computer-live-view-take-over-and-sign-in.md),
  [Spec 172](172-computer-action-approvals-and-safety.md)

## Bối cảnh

North star PC-11: "Connect the user's own computer (files, apps, signed-in browser)", kế hoạch ghi "later". Owner
(23/10/2026, 07:27): "Continue any work that doesnt require my local machine"; coordinator chuyển: làm PC-11, xếp trên
#272, không merge.

Lợi ích chính của máy người dùng so với máy cloud: IP nhà/văn phòng của người (site chặn IP cloud, Meta/TikTok
Business hay hỏi xác minh khi đăng nhập từ IP lạ), và đăng nhập nằm trên máy của họ chứ không trong kho của cAI.

## Cách ngành làm (nguồn)

- **ChatGPT desktop (OpenAI):** trình duyệt dựng sẵn trong app, agent dùng trình duyệt đó với dữ liệu duyệt web riêng;
  người đăng nhập trong đó (https://help.openai.com/en/articles/20001277-using-the-built-in-browser-in-the-chatgpt-desktop-app,
  https://learn.chatgpt.com/docs/browser).
- **dots:** nối một máy cá nhân, một máy một lúc, "Allow access", thu hồi được
  (https://learn.chatgpt.com/codex/dots/computers-and-apps).
- **Claude in Chrome (Anthropic):** extension chạy trong Chrome thường của người với mọi đăng nhập; quyền theo site,
  hỏi "allow this action" / luôn cho phép site, chặn site rủi ro cao, hỏi trước hành động hệ trọng
  (https://support.claude.com/en/articles/12902446-claude-in-chrome-permissions-guide, https://www.anthropic.com/news/claude-for-chrome).
- **Grok Bot (xAI):** máy cloud là mặc định; chạy lệnh local khi người bật và duyệt, "Allow once / Always allow / Deny"
  (https://docs.x.ai/grok-bot/computer-and-apps, https://docs.x.ai/grok-bot/security).
- **Bài học bảo mật:** OpenClaw mở gateway websocket trên localhost; trang web lạ mở websocket tới đó và chiếm agent
  ("ClawJacked", Oasis Security, 02/2026) (https://www.oasis.security/resources/cross-origin-websocket-exploitation-openclaw,
  https://www.bleepingcomputer.com/news/security/clawjacked-attack-let-malicious-websites-hijack-openclaw-to-steal-data/).
  Agent điều khiển từ xa qua kênh ra ngoài dễ bị dùng làm C2 khi token lộ
  (https://www.beyondtrust.com/blog/entry/open-ai-codex-remote-control-c2-abuse).
- **Ghép thiết bị:** OAuth device grant (RFC 8628) cho máy không có trình duyệt nhập mã do máy hiện ra; §5.4 nêu rủi ro
  lừa người duyệt mã của kẻ tấn công (https://www.rfc-editor.org/rfc/rfc8628#section-5.4). cAI làm chiều ngược lại: mã
  sinh trong trình duyệt đã đăng nhập, người dán vào helper, nên kẻ lạ không đẩy được mã của họ cho người duyệt.

## Phương án (thẻ chọn của owner)

| # | Phương án | Được | Mất |
| --- | --- | --- | --- |
| 0 (đề xuất) | Trình duyệt riêng trên máy người | IP của người, đăng nhập ở lại máy người, dùng lại nguyên driver/duyệt/trace của máy cloud, không cần store hay ký code | Người đăng nhập lại một lần trong trình duyệt riêng |
| 1 | Chrome thường của người (extension) | Mọi đăng nhập sẵn có | Mọi tài khoản đang đăng nhập bị lộ khi bị injection; Chrome Web Store review; viết lại driver trên API extension |
| 2 | Toàn bộ desktop (file, app) | Mạnh nhất | Rủi ro cao nhất; app ký code cho Windows/macOS; driver desktop mới cho từng OS |
| 3 | Để sau | — | — |

Spec này viết phương án 0. Phương án 1 và 2 dùng lại §2–§4 (ghép nối, relay, chọn máy), chỉ đổi phần chạy trên máy.

## Kiến trúc

```mermaid
flowchart LR
  subgraph Cloud["cAI"]
    W["Worker: executor, driver CDP"]
    API["API: relay, hub helper"]
    DB[("Postgres: devices, sessions")]
  end
  subgraph PC["Máy người dùng"]
    H["cai-helper"]
    S["sessiond"]
    C["Chromium, hồ sơ riêng"]
  end
  W -- "websocket relay, token phiên" --> API
  H -- "websocket ra ngoài, token máy" --> API
  API -- "mở luồng" --> H
  H -- "ws 127.0.0.1, token phiên" --> S
  S -- "CDP pipe hoặc cổng local" --> C
  API --- DB
  W --- DB
```

- Helper **chỉ mở kết nối ra** tới API (không nghe cổng nào ngoài loopback, không cần mở router). `sessiond` trên máy
  người là đúng module của máy cloud, nghe `127.0.0.1` cổng ngẫu nhiên và kiểm bearer token của phiên.
- Mỗi kênh của phiên (`rpc`, `cdp`, `frames`) là một websocket riêng: consumer (worker, API live view) nối vào relay,
  relay gửi lệnh `open` qua kênh điều khiển, helper **nối ngược** một websocket mới cho luồng đó, relay ghép hai đầu.
  Không ghép kênh trên một kết nối (không lo chặn đầu dòng, không tự làm flow control).
- Driver, phân loại, duyệt, trace, live view, tiếp quản, đăng nhập riêng dùng lại nguyên: backend `device` chỉ đổi
  địa chỉ `sessiond` thành địa chỉ relay.

## 1. Phạm vi round này

- Loại phiên `browser` trên máy người. `desktop` (phương án 2) ngoài phạm vi.
- Helper: chương trình dòng lệnh Python (`cai-helper.pyz`, một file zipapp, cần Python 3.12+, chạy được bằng
  `uv run --python 3.12`), Windows, macOS, Linux. App desktop ký code để sau.
- Máy người dùng **không** thay máy cloud: agent dùng máy người chỉ trong hội thoại người đã chọn "Dùng máy của tôi"
  (§5). Lịch/trigger không có hội thoại → máy cloud.

## 2. Ghép nối máy

1. Cài đặt › Máy tính của agent › **Máy của bạn** › "Nối máy tính": API tạo **mã ghép** 8 ký tự (bảng chữ Crockford
   base32, dạng `ABCD-EFGH`, 40 bit), sống 10 phút, dùng một lần, lưu sha256. Tạo mã mới xoá mã chưa dùng cũ của người
   đó. UI hiện lệnh tải helper và lệnh ghép.
2. Trên máy: `python cai-helper.pyz pair --server https://<cAI> --code ABCD-EFGH [--name "Laptop văn phòng"]`. Helper
   gọi `POST /api/v1/computer/helper/pair` (không cần đăng nhập; mã là bằng chứng): mã đúng, chưa dùng, chưa hết hạn,
   người tạo mã còn là thành viên → tạo `computer_devices` (org + người của mã), trả `device_id` và **token máy** (32 byte
   ngẫu nhiên, tiền tố `cdt_`, chỉ trả một lần, DB lưu sha256). Sai mã: trả 400 chung, mỗi IP tối đa 10 lần sai / 10
   phút (429). Audit `computer.device_paired`.
3. Helper lưu `{server, device_id, token}` vào `~/.cai-helper/config.json` (Windows `%APPDATA%\cai-helper`), quyền
   0600 trên POSIX. Token không in ra màn hình, không vào log.
4. Thu hồi: người (hoặc admin org có `connector.manage`) bấm "Ngắt máy" → `revoked`, kết nối đang mở bị đóng (mã 4401
   `revoked`), phiên đang chạy trên máy kết thúc. Helper nhận 4401 `revoked` thì xoá token và hồ sơ trình duyệt local.
   Người rời org → mọi máy của họ trong org bị thu hồi ngay sau khi xoá thành viên (`revoke_member_devices`);
   heartbeat cũng thu hồi máy của người không còn hoạt động. Audit `computer.device_revoked`. Xoá tổ chức (Spec
   113): dòng máy bị xoá cùng tenant; helper nối lại nhận 4401 `invalid_token` và báo ghép lại, hồ sơ trình duyệt
   local còn tới khi người xoá thư mục helper (helper không xoá dữ liệu khi chỉ thấy token sai).
5. Mỗi người tối đa `CAI_COMPUTER_MAX_DEVICES_PER_PERSON` (mặc định 5) máy đang hoạt động trong một org.

## 3. Kênh điều khiển và relay

- `GET /api/v1/computer/helper/connect` (websocket), header `Authorization: Bearer cdt_…`. Request có header `Origin`
  (mọi trình duyệt đều gửi) bị từ chối: trang web không mở được kênh của helper (bài học ClawJacked). Token sai/máy đã
  thu hồi → đóng 4401. Máy đã có kết nối → kết nối cũ bị đóng (4409 `replaced`), kết nối mới thắng.
- Helper gửi `hello` `{version, platform, sessions: [{session_id, token_sha256}]}` (phiên còn sống sau khi mất mạng);
  API ghi `connected_at`, `last_seen_at`, `relay_url`, `helper_version`, `platform`.
- Lệnh từ API (`{id, op, ...}`, helper trả `{id, result|error}`): `start` (tham số phiên, §4), `stop`, `open`
  (`stream_id`, `session_id`, `channel`, `authorization`), `forget_profiles` (`profile_ids`). Helper đẩy `event`
  `session_ended` khi `sessiond` thoát.
- Luồng nối ngược: `GET /api/v1/computer/helper/streams/{stream_id}` (websocket, token máy, không `Origin`); `stream_id`
  128 bit, chờ tối đa 15 giây, chỉ máy được gửi `open` mới nhận được luồng.
- Consumer: `GET /api/v1/computer/relay/{session_id}/{channel}` (websocket, không `Origin`).
  - `control`: `Authorization: Bearer <vé>`; vé là JSON `{sid, exp}` mã hoá phong bì purpose `computer.relay` của org
    phiên (chỉ thành phần có khóa chủ của deployment — worker, API — tạo được vé; sống 2 phút). Dùng cho
    `start`/`stop`.
  - `rpc`/`cdp`/`frames`: `Authorization: Bearer <token phiên>`; relay so sha256 với hash helper đã báo cho phiên đó,
    rồi chuyển header cho helper; `sessiond` trên máy kiểm lại token.
- Đóng một đầu → đóng đầu kia. Tin tối đa 16 MiB (giới hạn mặc định của uvicorn): phiên trên máy người giới hạn tải
  xuống 10 MB mỗi file (tải lên đã ≤ 10 MB).
- Nhiều instance API (sau này): `computer_devices.relay_url` ghi địa chỉ nội bộ của instance đang giữ kết nối
  (`CAI_COMPUTER_RELAY_URL`); worker nối đúng instance đó. Một instance hôm nay, không cần đổi gì khi tăng.

## 4. Phiên trên máy người

- Khóa phiên thêm `device_id`: `(org, agent, người, loại, máy)`; phiên cloud có `device_id` rỗng. Unique index phiên
  sống đổi theo.
- Backend `device` (`computer/backends/device.py`): `start` sinh token phiên, gửi `start` qua `control` với `{kind,
  token_sha256, viewport, rules, max_seconds, max_download_bytes, max_downloads, profile_id}`; helper chạy
  `python -m computer.sessiond` local, chờ sẵn sàng, trả `ok`; worker gọi RPC `start` qua relay như backend local.
  `endpoint` = `<relay_url>/api/v1/computer/relay/<session_id>`.
- Hồ sơ trình duyệt **ở lại máy người**: thư mục `profiles/<profile_id>` của helper, `profile_id` = sha256 của khóa phiên
  (không lộ org/agent trong tên thư mục). Không tải lên cAI, không vào `computer_profiles`. "Đặt lại máy của agent"
  gửi `forget_profiles` cho máy đang nối; máy đang tắt nhận lệnh khi nối lại (`computer_devices.pending_forget`).
- Mật khẩu đã lưu của cAI (Spec 171 §4) vẫn dùng được trên máy người (người bấm xác nhận như cũ).
- Sandbox: Linux có bubblewrap thì dùng; macOS/Windows chạy Chromium như một trình duyệt thường của người dùng, với
  thư mục hồ sơ riêng. Chromium: `--chromium`, hoặc tự tìm Chrome/Chromium/Edge đã cài.
- CDP: pipe (`--remote-debugging-pipe`) trên Linux/macOS; Windows không truyền được fd 3/4 từ Python nên dùng
  `--remote-debugging-port=0` trên `127.0.0.1` và đọc `DevToolsActivePort` (process khác cùng máy có thể nối cổng này —
  ghi trong giới hạn, §11).
- Mặc định headless như máy cloud (người xem và tiếp quản trên live view của cAI); `run --show-browser` mở cửa sổ
  trình duyệt thật trên máy người.
- Mỗi máy tối đa `CAI_COMPUTER_MAX_SESSIONS_PER_DEVICE` (mặc định 3) phiên sống; phiên trên máy người không tính vào
  trần phiên cloud của deployment/org.
- Proxy egress của `sessiond` vẫn chặn địa chỉ không public: agent không tới được router, NAS, máy khác trong mạng nhà.
  Chính sách domain của org (Spec 172 §4) áp như máy cloud.

## 5. Chọn máy trong hội thoại

- Bảng `computer_device_uses` `(org_id, conversation_id, principal_id) → device_id`. Chip "máy tính" cạnh ô nhập (như
  chip chế độ duyệt, chỉ hiện khi người đã ghép ít nhất một máy): "Máy cloud" hoặc tên máy; menu chọn "Máy tính cloud"
  hoặc từng máy (kèm bật/tắt). Khung Máy tính của phiên trên máy người ghi "Trình duyệt chạy trên <tên máy>".
- Hội thoại mới (chưa có id): lựa chọn ở chip được giữ trong tab và áp ngay sau khi tạo hội thoại, trước tin nhắn đầu
  tiên, nên lần chạy đầu của agent đã mở trình duyệt đúng máy.
- Run của hội thoại (cả run con) lấy máy theo `runs.conversation_id` + người yêu cầu. Máy thu hồi → coi như chưa chọn.
  Máy đã chọn mà đang tắt → lỗi `computer_device_offline` cho model ("Máy tính của người dùng đang tắt hoặc chưa chạy
  cai-helper; báo người dùng bật helper hoặc chuyển sang máy cloud"), không tự chuyển sang máy cloud.

## 6. Duyệt theo site

- Trên máy người, host chưa được cho phép tính như domain `ask` của Spec 172 với lý do `device_site`: `navigate` tới đó
  và mọi hành động trên trang đó chờ duyệt (đọc trang không cần).
- Thẻ duyệt ghi "Cho agent mở <site> trên máy của bạn?" kèm ô "Luôn cho phép site này trên máy này". Duyệt → site vào
  danh sách của **phiên** (`computer_sessions.approved_sites`); có tích ô → thêm `computer_device_sites` (Cài đặt hiện và
  xoá được). Site = host bỏ `www.`, khớp cả subdomain.
- Hành động hệ trọng (gửi, đăng, mua) vẫn luôn hỏi như Spec 172, dù site đã cho phép.

## 7. Dữ liệu

| Bảng | Cột chính |
| --- | --- |
| `computer_devices` | `device_id` (`cd_…`), `org_id`, `principal_id`, `name`, `platform`, `helper_version`, `token_hash` (unique), `status` (`active/revoked`), `relay_url`, `connected_at`, `last_seen_at`, `pending_forget` (JSONB), `created_at`, `revoked_at`, `revoked_by` |
| `computer_device_pairings` | `pairing_id`, `org_id`, `principal_id`, `code_hash` (unique), `expires_at`, `used_at`, `device_id` |
| `computer_device_sites` | `org_id`, `device_id`, `site`, `created_by`, `created_at` (PK `device_id, site`) |
| `computer_device_uses` | `org_id`, `conversation_id`, `principal_id`, `device_id`, `updated_at` |
| `computer_sessions` | thêm `device_id`, `approved_sites` (JSONB) |

Mọi bảng có RLS theo org. Tra token máy, mã ghép và vé relay chạy trước khi biết org: `system_scope` có tên trong
`tests/rls_system_scopes.py`, chỉ đọc cột cần để tìm org rồi làm tiếp trong `acting_in_org`. Xuất dữ liệu org (Spec 113):
`computer_devices.token_hash` và `computer_device_pairings.code_hash` không xuất.

## 8. API

| Route | Quyền |
| --- | --- |
| `GET /api/v1/computer/devices` | máy của chính mình (`identity.read` trên mình); `?scope=org` admin (`connector.manage`) |
| `POST /api/v1/computer/devices/pairings` | `identity.link` trên mình |
| `PATCH /api/v1/computer/devices/{device_id}` (đổi tên) | chủ máy |
| `DELETE /api/v1/computer/devices/{device_id}` (thu hồi) | chủ máy hoặc admin |
| `GET/POST/DELETE /api/v1/computer/devices/{device_id}/sites` | chủ máy |
| `GET/PUT /api/v1/computer/conversations/{conversation_id}/device` | người đọc được hội thoại, máy của chính mình |
| `GET /api/v1/computer/helper/download` | thành viên đã đăng nhập (file `cai-helper.pyz` dựng từ chính code của API) |
| `POST /api/v1/computer/helper/pair` | công khai, mã ghép là bằng chứng, giới hạn theo IP |
| websocket `helper/connect`, `helper/streams/{id}`, `relay/{session_id}/{channel}` | token máy / vé relay / token phiên (§3) |

Máy của người khác → 404 (che sự tồn tại). Mọi thay đổi có audit (`computer.device_paired`, `computer.device_renamed`,
`computer.device_revoked`, `computer.device_site_added`, `computer.device_site_removed`, `computer.device_selected`).

## 9. Lỗi

`computer_device_offline` (model và UI), `computer_device_revoked`, `pairing_invalid` (400), `pairing_rate_limited`
(429), `device_limit` (409). Câu tiếng Việt + tiếng Anh như Spec 170 §10.

## 10. Cấu hình

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `CAI_COMPUTER_RELAY_URL` | `http://127.0.0.1:8000` | địa chỉ nội bộ của API cho worker (§3) |
| `CAI_COMPUTER_MAX_DEVICES_PER_PERSON` | 5 | §2 |
| `CAI_COMPUTER_MAX_SESSIONS_PER_DEVICE` | 3 | §4 |

## 11. Giới hạn biết trước

- Trên máy người, Chromium chạy với quyền của người dùng (không sandbox ngoài trên macOS/Windows): lỗ hổng trình duyệt
  bị khai thác có quyền như một trình duyệt thường của họ.
- Windows: cổng debug local có thể bị process khác cùng máy nối tới (Chrome đã chặn trang web qua kiểm `Host`/`Origin`).
- Helper cần Python 3.12+. App cài đặt một cú bấm, ký code, tự cập nhật: để sau.
- Máy tắt giữa chừng: phiên mất như máy cloud chết (`computer_session_lost`), hồ sơ còn trên máy.

## Kiểm thử

- Unit: mã ghép (định dạng, hết hạn, dùng một lần), token máy chỉ lưu hash, vé relay (sai org, hết hạn), site
  (`www.`, subdomain), CDP qua cổng (đường Windows) chạy trên Linux.
- Tích hợp (Chromium thật): helper thật nối API thật (uvicorn trong test), agent điều hướng trên máy người qua relay,
  duyệt site, "luôn cho phép", máy tắt → `computer_device_offline`, thu hồi → helper xoá hồ sơ.
- DB: RLS các bảng mới, xoá thành viên thu hồi máy, xuất dữ liệu bỏ hash.
- Trình duyệt (Playwright, `tests/e2e/computer-device.spec.ts`): ghép máy trong Cài đặt, chọn "Dùng máy của tôi" trong
  hội thoại, thẻ duyệt site, live view qua relay, ngắt máy.

## Câu hỏi mở cho owner

1. Phương án 0, 1, 2 hay để sau (thẻ chọn trong thread).
2. Admin org có cần công tắc "cho thành viên nối máy riêng" (mặc định bật) hay chỉ cần danh sách và thu hồi như spec này.
