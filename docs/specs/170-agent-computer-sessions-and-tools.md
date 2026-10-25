# SPEC 170 — Máy tính của agent: phiên, vòng đời, lưu trạng thái, tool trình duyệt và desktop

- Trạng thái: **Approved** — decided under the owner's standing approval of 21/10 (round 1 kế hoạch production, bước 5)
- Issue/PR: PR của thread bước 5 (nhánh `claude/project-thread-82dsl9`)
- Owner và nhóm phối hợp: BE/AI (thread bước 5); bước 4 (provider, `ModelBinding.computer_tool`), bước 3 (RLS, bộ test
  injection), bước 2 (AgentCore, ECS, KMS, S3), bước 8 (UI)
- Người/ngày phê duyệt: owner (Project Lead), 21/10/2026, phê duyệt chung cho round 1
- Quyết định nền: [ADR 032](../decisions/032-agent-computer-architecture.md); [Spec 043](043-native-function-calling.md)
  (function calling gốc), [Spec 046](046-append-only-model-input.md) (transcript chỉ thêm),
  [Spec 054](054-approval-modes-and-live-progress.md) (duyệt bước), [Spec 064](064-storage-refactor.md) (kho blob)
- Spec cùng bộ: [Spec 171](171-computer-live-view-take-over-and-sign-in.md) (xem trực tiếp, tiếp quản, đăng nhập),
  [Spec 172](172-computer-action-approvals-and-safety.md) (duyệt hành động, chính sách mạng, trace)

Nguồn nghiên cứu ở ADR 032 mục "Cách ngành làm". Đường dẫn code tính từ gốc repo.

## Bối cảnh

Owner (21/10/2026): "i want the agent to be able to use desktop/browser actions", lấy Grok Bot và dots làm chuẩn. Kế
hoạch: check G1 (agent làm xong việc trên site không có API trong trình duyệt cloud cách ly; mỗi agent một phiên; đăng
nhập được lưu mã hoá giữa các task), G2 (agent điều khiển desktop ảo để làm xong việc trong ứng dụng desktop), G6
(chạy được trên tool computer-use gốc của cả hai provider và trên mọi model có function calling).

Hiện nay agent chỉ có tool platform (file, ticket, tìm kiếm…) và tool connector MCP; không có trình duyệt hay desktop.

## Mục tiêu

1. Mỗi agent có **máy tính riêng** gồm hai loại phiên: `browser` (trình duyệt headless) và `desktop` (màn hình Linux có
   trình duyệt và ứng dụng văn phòng nhẹ).
2. Agent dùng tool trình duyệt đọc cây accessibility và thao tác theo `ref`, và tool màn hình (ảnh chụp, chuột, phím).
3. Đăng nhập và file làm việc còn lại giữa các task, mã hoá.
4. Backend local chạy được trong container cloud (test), backend AWS viết sẵn và tắt.
5. Cùng một bộ tool chạy trên OpenAI (tool `computer` gốc), Anthropic (toolset gốc) và function calling thường.

Ngoài phạm vi: máy tính cá nhân nối vào (§12, chỉ thiết kế), terminal trong desktop (cAI đã có sandbox chạy code riêng,
ADR 013), ghi lại video phiên.

## 1. Khóa phiên và quyền

- Khóa: `(org_id, agent_id, principal_id, kind)`. `principal_id` là người yêu cầu run gốc của cây run (người đã giao
  việc). Run do lịch/trigger chạy dưới tên người tạo trigger. Hai người dùng cùng một agent có hai máy riêng.
- Tối đa một phiên đang sống cho mỗi khóa. Một run lái phiên tại một thời điểm (lease `driver_run_id`, hết hạn 60 giây
  nếu không gia hạn). Run khác cần cùng phiên chờ tối đa 20 giây rồi nhận lỗi `computer_busy` ("Máy tính của agent đang
  bận với việc khác").
- Agent chỉ dùng được loại phiên ứng với tool đã bind trong Template: tool id `browser` → loại `browser`, tool id
  `computer` → loại `desktop`. Hai tool là tool platform built-in (`backend/agents/tool_catalog.py`), cần
  `source.read` trên `tool:browser` / `tool:computer` như các built-in khác; Template khởi đầu không bind sẵn.
- Người xem/tiếp quản phiên: chính `principal_id` của phiên, và admin org có quyền `connector.manage` (chỉ xem danh
  sách, kết thúc phiên; không tiếp quản phiên của người khác — Spec 171 §1).

## 2. Vòng đời

| Giai đoạn | Quy tắc |
| --- | --- |
| Bắt đầu | Lười: call tool computer đầu tiên của run. Khôi phục hồ sơ đã lưu (§4) nếu có. |
| Đang chạy | `last_active_at` cập nhật ở mỗi hành động của agent hoặc người. Một run lái phiên tại một thời điểm (lease 60 giây, gia hạn ở mỗi hành động); run khác của cùng khóa chờ tối đa 20 giây rồi nhận `computer_busy`. Run giữ lease đã dừng (xong, lỗi, chờ người) thì lease coi như trả: run kế tiếp nhận ngay, không chờ hết hạn — người nhắn tiếp ngay sau câu trả lời vẫn có máy. |
| Chờ người | Khi run dừng ở thẻ duyệt/tiếp quản/đăng nhập của phiên, phiên được giữ tới `CAI_COMPUTER_HOLD_SECONDS` (mặc định 1800). |
| Rảnh | Không hoạt động quá `CAI_COMPUTER_IDLE_SECONDS` (mặc định 600) và không đang giữ → kết thúc, lưu hồ sơ. |
| Tối đa | Sống quá `CAI_COMPUTER_MAX_SECONDS` (mặc định 3600) → kết thúc, lưu hồ sơ; call kế tiếp mở phiên mới. |
| Kết thúc tay | Người dùng hoặc admin bấm "Kết thúc phiên" (Spec 171). |

- Bộ quét chạy ở leader của worker (cùng nhịp dọn sandbox/GC blob), dưới `system_scope("computer.sweep")` khi RLS có
  mặt. `sessiond` tự tắt khi quá hạn tối đa cộng 5 phút (phòng worker chết); bộ quét vẫn lưu hồ sơ còn trên đĩa.
- Phiên hết hạn giữa chừng: call kế tiếp mở phiên mới (khôi phục hồ sơ) và kết quả tool báo model: "Phiên trước đã kết
  thúc; trang đang mở không còn. Mở lại trang cần thiết."
- Giới hạn tài nguyên: `CAI_COMPUTER_MAX_SESSIONS` (mặc định 20 phiên sống trên cả deployment),
  `CAI_COMPUTER_MAX_SESSIONS_PER_ORG` (mặc định 5). Vượt → lỗi `computer_capacity` cho model.

## 3. Kiến trúc và backend

Theo ADR 032: mỗi phiên là một `sessiond`; driver nói CDP.

| Backend | Loại | Cách lấy endpoint | Trạng thái round 1 |
| --- | --- | --- | --- |
| `local` | browser, desktop | spawn `python -m computer.sessiond` (process tách rời), đọc cổng từ file ready | **Bật** (mặc định) |
| `agentcore` | browser | `StartBrowserSession` trên custom browser (`CAI_AGENTCORE_BROWSER_ID`), websocket automation stream ký SigV4 | Viết, **tắt**, chờ AWS |
| `ecs` | browser, desktop | `ecs:RunTask` task definition `cai-desktop` (image `Dockerfile.desktop`, `sessiond` cổng 7070, loại phiên qua `CAI_SESSIOND_KIND`), IP private của task | Viết, **tắt**, chờ AWS |

- Chọn backend: `CAI_COMPUTER_BROWSER_BACKEND=local|agentcore|ecs`, `CAI_COMPUTER_DESKTOP_BACKEND=local|ecs`. Terraform
  (`agent_computer.enabled`) đặt cả hai thành `ecs` cho api/worker: trình duyệt trên AWS chạy được ngay bằng task
  Fargate, không cần tạo custom browser AgentCore hay dịch vụ proxy egress riêng. AgentCore (khởi động nhanh hơn task
  Fargate) là lựa chọn sau: đặt `agent_computer.browser_backend = "agentcore"` cùng id custom browser và proxy egress.
- Token của `sessiond`: 32 byte ngẫu nhiên, lưu **đã mã hoá** trong `computer_sessions.token_sealed` (purpose
  `computer.session`), để API mở live view mà không đi qua worker.
- Sandbox local: Chromium và ứng dụng desktop chạy trong bubblewrap (namespace riêng, `/usr` `/etc` chỉ đọc, `/tmp` và
  home riêng, chỉ thấy thư mục phiên của mình). Thiếu bubblewrap: loại desktop bị từ chối; loại browser chạy không
  sandbox chỉ khi `CAI_ENV` là dev/test. `CAI_ENV=production` với backend local luôn cần bubblewrap (fail closed).
- Chromium: `CAI_COMPUTER_CHROMIUM` hoặc tự tìm (`chromium`, `chromium-browser`, `google-chrome`, Chromium của
  Playwright). Cờ: `--remote-debugging-pipe`, `--proxy-server` tới proxy phiên, `--proxy-bypass-list=<-loopback>`,
  `--disable-quic`, `--force-webrtc-ip-handling-policy=disable_non_proxied_udp`, `--disable-background-networking`,
  `--no-first-run`, không sync, không password manager của Chromium; `--no-sandbox` chỉ khi chạy dưới root trong
  sandbox ngoài (bubblewrap/Fargate).
- Màn hình: `CAI_COMPUTER_VIEWPORT` mặc định `1280x800` cho cả hai loại (dưới giới hạn ảnh của cả hai provider; một
  ảnh ~1.334 visual token với Anthropic).
- Desktop: Xvfb `:N -nolisten tcp -extension MIT-SHM` (ứng dụng trong sandbox có namespace IPC riêng nên không dùng
  được bộ nhớ chung với X; số `N` giữ bằng `flock` để nhiều phiên khởi động cùng lúc không trùng display), openbox với
  menu chỉ có "Trình duyệt" và "Soạn thảo văn bản" (l3afpad), không terminal; xdotool cho chuột/phím, ảnh chụp từ X
  root. Font Noto (tiếng Việt).
- AgentCore: `viewPort` 1280×800, `sessionTimeoutSeconds` = `CAI_COMPUTER_MAX_SECONDS`, `profileConfiguration` của
  khóa phiên, `proxyConfiguration` trỏ proxy egress của cAI (`CAI_COMPUTER_EGRESS_PROXY`, chạy trong VPC). Không dùng
  endpoint Live View của AgentCore (ADR 032).
- ECS: task trong subnet riêng của bước 2, biến môi trường `CAI_SESSIOND_TOKEN`, `CAI_SESSIOND_POLICY` (JSON), không
  public IP; worker và API nối tới `http://<ip private>:7070`.

## 4. Lưu trạng thái

- Loại browser (local): thư mục `--user-data-dir` (bỏ cache, `Crash Reports`, `GrShaderCache`, `Service Worker/CacheStorage`)
  nén tar.gz, mã hoá phong bì purpose `computer.profile`, cất vào kho blob của org; `computer_profiles` giữ digest mới
  nhất theo khóa phiên. Giải mã và giải nén khi mở phiên.
- Loại desktop: thư mục `~/Documents` và hồ sơ trình duyệt của desktop, cùng cách (purpose `computer.profile`, loại
  `desktop`).
- AgentCore: một browser profile resource cho mỗi khóa phiên (`CreateBrowserProfile` lần đầu, `SaveBrowserSessionProfile`
  trước `StopBrowserSession`); `computer_profiles.external_profile_id` giữ id.
- Trần: `CAI_COMPUTER_MAX_PROFILE_BYTES` (mặc định 100 MB sau nén). Vượt → không lưu, ghi audit `computer.profile_too_large`,
  giữ bản cũ.
- Mã hoá: module chung với BYOK `backend/governance/crypto.py` (Spec 121 §2) — `seal(org_id, purpose, plaintext) ->
  Sealed` / `open_sealed(org_id, purpose, sealed) -> bytes`, `seal_text`/`open_text` cho cột JSONB. AES-256-GCM, data
  key ngẫu nhiên mỗi lần, ngữ cảnh `{cai:org, cai:purpose}` ở cả AAD lẫn `EncryptionContext` của KMS. Dạng lưu:
  `Sealed.to_json()` `{v: 1, key_id, wrapped_key, ciphertext}` (JSONB) và `Sealed.to_bytes()` (kho blob, hồ sơ trình
  duyệt). Khóa chủ: `CAI_KMS_KEY_ID` (AWS) hoặc `CAI_LOCAL_ENVELOPE_KEY` (dev/test; `CAI_ENV=local` tự tạo file
  `.local/envelope.key`; production từ chối). Mục đích: `computer.profile`, `computer.login`, `computer.session`,
  `computer.live`. Deployment chưa có khóa chủ → không mở phiên (`computer_unavailable`), vé live view và lưu mật khẩu
  trả 503.
- Xoá: xoá agent hoặc người khỏi org xoá hồ sơ và mật khẩu đã lưu của khóa tương ứng; xoá/xuất dữ liệu org (bước 3) đi
  qua `blob_references()` có thêm hai bảng mới.

## 5. Tool trình duyệt (tool id `browser`)

Dạng chuẩn là function `browser_<member>`; input trùng member của `browser_toolset_20260801` để mapper Anthropic chỉ đổi
tên. Đích (`target`) là `{"type": "ref", "ref": "ref_12"}` (từ `read_page`/`find`) hoặc
`{"type": "coordinate", "x": …, "y": …}` (pixel viewport của `screenshot`).

| Member | Input | Kết quả |
| --- | --- | --- |
| `navigate` | `url` (http/https; không scheme → https), hoặc `"back"`/`"forward"`/`"reload"`, `tab_id?` | "Đã mở <url> (<tiêu đề>)" |
| `screenshot` | `tab_id?` | ảnh JPEG viewport |
| `zoom` | `region [x0,y0,x1,y1]`, `tab_id?` | ảnh vùng phóng to |
| `read_page` | `filter?` `interactive`/`all`, `depth?` (mặc định 15), `ref?`, `tab_id?` | cây accessibility dạng `role "tên" [ref_N]`, tối đa 12.000 ký tự |
| `find` | `query`, `tab_id?` | tối đa 20 phần tử khớp, có `ref` |
| `get_page_text` | `tab_id?` | chữ hiển thị của trang, tối đa 20.000 ký tự |
| `left_click`, `right_click`, `middle_click`, `double_click`, `triple_click` | `target`, `modifiers?`, `tab_id?` | "Đã bấm …" |
| `hover`, `mouse_move` | `target`, `tab_id?` | |
| `left_click_drag` | `from`, `target` (toạ độ), `tab_id?` | |
| `scroll` | `target` (toạ độ), `scroll_direction`, `scroll_amount?` (1–10), `tab_id?` | |
| `scroll_to` | `target` (ref), `tab_id?` | |
| `type` | `text`, `tab_id?` | gõ vào ô đang focus |
| `key` | `text` (`Enter`, `ctrl+a`, `Backspace Backspace`), `repeat?` (1–100), `tab_id?` | |
| `wait` | `duration` (0–30 giây) | |
| `form_input` | `target` (ref), `value` (chuỗi, số, bool) | đặt giá trị ô/ô chọn/checkbox |
| `file_upload` | `target` (ref ô file), `files` (tên file trong hội thoại) | **cần duyệt** (Spec 172) |
| `new_tab`, `list_tabs`, `switch_tab` (`tab_id`), `close_tab` (`tab_id`) | | danh sách tab `[{tab_id, title, url, active}]` |
| `request_sign_in` | `reason`, `site?` | dừng chờ người đăng nhập (Spec 171 §3) |
| `handoff` | `reason`, `kind` `captcha`/`verification`/`payment`/`other` | dừng chờ người làm bước bị chặn (Spec 171 §5) |

- `ref` theo tab, giữ tới khi tab điều hướng hoặc DOM đổi nhiều; ref cũ → lỗi "ref_N đã cũ hoặc không còn trên trang.
  Đọc lại trang để lấy ref mới." (đúng hướng dẫn của Anthropic).
- Không có `javascript_exec`, `read_console`, `read_network`.
- File tải xuống: platform bắt sự kiện tải của Chromium; file xong (≤ giới hạn Spec 172 §6) được lưu vào file của hội
  thoại và kết quả tool báo "Đã tải <tên> (<cỡ>) vào file của hội thoại".
- Mỗi kết quả kèm `browser_state` (tab, `state_changes`: `tab_opened`, `download_started`, `download_completed`,
  `download_failed`), và ghi chú khi người vừa tiếp quản ("Người dùng đã điều khiển máy tính từ … tới …; chụp màn hình
  để xem trạng thái mới").
- Chạy theo lô: nhiều call trong một lượt chạy tuần tự, dừng ở lỗi đầu; call sau nhận "Not executed: an earlier action
  in this turn failed." (chuỗi Anthropic quy định).

## 6. Tool desktop (tool id `computer`)

Dạng chuẩn là tool `{type: "computer"}` của Responses; member theo `computer_toolset_20260801`:

`screenshot`, `zoom (region)`, `left_click / right_click / middle_click / double_click / triple_click (coordinate?, text?
= phím bổ trợ)`, `left_click_drag (start_coordinate, coordinate)`, `mouse_move (coordinate)`, `left_mouse_down`,
`left_mouse_up`, `cursor_position`, `scroll (scroll_direction, scroll_amount, coordinate?, text?)`, `type (text)`,
`key (text, repeat?)`, `hold_key (text, duration ≤ 30)`, `wait (duration ≤ 30)`.

Thêm ba function của cAI: `computer_handoff (reason, kind)`, `computer_export_file (path)` — chép file trong
`~/Documents` của desktop vào file hội thoại, `computer_import_file (file)` — chép file hội thoại vào `~/Documents`.

- Toạ độ là pixel của ảnh chụp 1280×800 (không scale). `type` nhận Unicode (xdotool `type`), tiếng Việt đúng: trước
  khi gõ, `sessiond` gán sẵn và giữ keysym của mọi chữ ngoài ASCII vào keycode trống/phím đa phương tiện (`computer.xkeys`,
  mỗi keycode một cặp thường/hoa) vì cách xdotool gán tạm rồi trả keycode làm ứng dụng bận mất chữ có dấu.
- Kết quả mỗi lô kết thúc bằng một ảnh chụp (OpenAI bắt buộc; Anthropic khuyến nghị).

## 7. Ảnh trong kết quả và ngữ cảnh

- `ToolCallResult` thêm `images: list[str]` (digest blob, không phải byte). Lúc gửi model, ảnh thành part
  `{type: "input_image", blob: <digest>}` của `function_call_output.output` / `computer_call_output` (thỏa thuận với bước
  4); resolver đọc blob và gửi data URL.
- Chỉ **3 ảnh gần nhất** của cây run được gửi lại model; ảnh cũ hơn thay bằng chữ "[ảnh chụp cũ đã lược]" (theo hướng
  dẫn quản lý ngữ cảnh của Anthropic). Transcript vẫn giữ digest đầy đủ (Spec 046).
- Ảnh chụp lưu JPEG chất lượng 80.

## 8. Provider (G6)

Thỏa thuận với bước 4 (Spec 120): item Responses là dạng chuẩn; registry `backend/harness/runtime/providers/native_tools.py`
có `tools_for / output_to_items / items_to_provider`; bước 5 đăng ký mapper `browser` và `computer`.

| Model | Trình duyệt | Desktop |
| --- | --- | --- |
| OpenAI có tool computer (`ModelBinding.computer_tool = "native"`) | function `browser_*` | `{type: "computer"}`; `computer_call.actions` (click, double_click, drag, move, scroll, keypress, type, wait, screenshot) đổi sang member; `pending_safety_checks` → thẻ duyệt → `acknowledged_safety_checks` |
| Anthropic có toolset | `{type: "browser_toolset_20260801", configs: tắt left_mouse_down/up, hold_key; bật file_upload}` + function `browser_request_sign_in`, `browser_handoff`; `tool_use` có `toolset_name: "browser"` ↔ `function_call browser_<member>` | `{type: "computer_toolset_20260801"}`; mỗi `tool_use` member ↔ một `computer_call` một action; kết quả `tool_result` có `toolset_name` và ảnh |
| Anthropic trên Bedrock (chưa có toolset) | function `browser_*` | `computer_20251124` (input có `action`) |
| Mọi model khác / `computer_tool` không đặt | function `browser_*` | function `computer_<member>` |

- `computer_tool` đọc từ `registry.model_binding(ref).computer_tool` (bước 4 thêm); thiếu → `functions`.
- Fixture ghi sẵn cho hai provider: `backend/tests/fixtures/computer/` (yêu cầu, phản hồi, kết quả gửi lại); test chạy
  vòng lặp agent đầy đủ trên fixture và trên function calling.

## 9. Dữ liệu

| Bảng | Cột chính |
| --- | --- |
| `computer_sessions` | `id`, `org_id`, `agent_id`, `principal_id`, `kind`, `backend`, `status` (`starting/ready/ended/failed`), `endpoint`, `token_sealed`, `external_id`, `controller` (`agent/user`), `controller_principal_id`, `driver_run_id`, `driver_lease_until`, `hold_until`, `viewport`, `current_url`, `current_title`, `created_at`, `last_active_at`, `expires_at`, `ended_at`, `end_reason` |
| `computer_profiles` | `org_id`, `agent_id`, `principal_id`, `kind`, `digest`, `size`, `external_profile_id`, `updated_at` |
| `computer_actions` | Spec 172 §7 |
| `computer_saved_logins` | Spec 171 §4 |
| `computer_policies` | Spec 172 §4 |

Mọi bảng có `org_id`; có policy RLS khi helper của bước 3 vào main. `blob_references()` thêm
`computer_profiles.digest` và `computer_actions.screenshot_digest`.

## 10. Lỗi trả cho model

`computer_busy`, `computer_capacity`, `computer_unavailable` (backend lỗi/chưa cấu hình), `computer_session_lost`,
`navigation_blocked` (Spec 172), `action_refused` (cần người: mật khẩu/thẻ/CAPTCHA), `stale_ref`, `bad_input`. Mỗi lỗi
có câu tiếng Việt + tiếng Anh cho UI và câu hướng dẫn cho model.

## 11. Cấu hình

| Biến | Mặc định | Ý nghĩa |
| --- | --- | --- |
| `CAI_COMPUTER_BROWSER_BACKEND` | `local` | `local` / `agentcore` / `ecs` |
| `CAI_COMPUTER_DESKTOP_BACKEND` | `local` | `local` / `ecs` |
| `CAI_COMPUTER_IDLE_SECONDS` / `_MAX_SECONDS` / `_HOLD_SECONDS` | 600 / 3600 / 1800 | §2 |
| `CAI_COMPUTER_MAX_SESSIONS` / `_PER_ORG` | 20 / 5 | §2 |
| `CAI_COMPUTER_VIEWPORT` | `1280x800` | §3 |
| `CAI_COMPUTER_CHROMIUM` | tự tìm | §3 |
| `CAI_COMPUTER_MAX_PROFILE_BYTES` | 104857600 | §4 |
| `CAI_AGENTCORE_REGION`, `CAI_AGENTCORE_BROWSER_ID`, `CAI_COMPUTER_EGRESS_PROXY` | — | backend `agentcore` |
| `CAI_ECS_CLUSTER`, `CAI_ECS_DESKTOP_TASK_DEFINITION`, `CAI_ECS_SUBNETS`, `CAI_ECS_SECURITY_GROUPS` | — | backend `ecs` |
| `CAI_KMS_KEY_ID`, `CAI_LOCAL_ENVELOPE_KEY` (Spec 121 §2) | — | §4 |
| `CAI_COMPUTER_RUN_MAX_MODEL_STEPS` / `CAI_COMPUTER_RUN_MAX_TOKENS` | 80 / 2000000 | §13 |
| `CAI_AGENT_MAX_MODEL_STEPS_CEILING` / `_TOKENS_CEILING` / `_SECONDS_CEILING` | 120 / 3000000 / 3600 | §13 |

## 12. Máy tính cá nhân nối vào (thiết kế, không làm round 1)

> Đã làm ở [Spec 173](173-personal-computer-helper.md) và ADR 033 (helper `cai-helper` chạy trình duyệt riêng trên máy
> của người dùng, relay chỉ nối ra, duyệt theo site trên máy). Phần dưới giữ làm lịch sử thiết kế.

dots cho nối một máy cá nhân (app ChatGPT mở, "Allow access", một máy một lúc, thu hồi được); Grok Bot chạy lệnh local
khi người bật và duyệt. Hướng cho cAI: app helper desktop (Windows/macOS) đăng nhập bằng tài khoản cAI, mở kết nối ra
(websocket) tới API, chạy cùng giao thức `sessiond` (screen + CDP của trình duyệt riêng do helper mở) — nên driver, duyệt
và trace dùng lại nguyên. Mặc định mọi hành động cần duyệt, người thu hồi bất cứ lúc nào, không bao giờ dùng hồ sơ
trình duyệt chính của người. Cần ký code và phát hành app: để sau khi máy cloud ổn định (kế hoạch bước 5).

## 13. Ngân sách run của agent dùng máy tính

Trần chung của một run (Spec 036: 16 lượt model, 400k token; cây 48 lượt, 1,2M token, 900 giây) hợp với hội thoại. Mỗi
thao tác trên trang thường là một lượt model, nên với trần chung agent dừng sau khoảng 16 thao tác dù §5 cho 300 thao tác
mỗi run. Quyết định theo phê duyệt chung của owner (21/10), từ đề xuất của bước 4 (Spec 125 §6):

- Agent có tool `browser` hoặc `computer` không khai `budget` dùng trần một run của máy tính:
  `CAI_COMPUTER_RUN_MAX_MODEL_STEPS` (80) và `CAI_COMPUTER_RUN_MAX_TOKENS` (2.000.000), không thấp hơn trần chung.
  80 lượt đủ cho việc nhiều trang (mở, đọc, điền vài form, gửi thường 20–60 lượt).
- `budget` của agent trong Template thay trần một run của agent đó, nâng hoặc hạ, tới trần platform
  `CAI_AGENT_MAX_MODEL_STEPS_CEILING` (120, khoảng 2,5 thao tác mỗi lượt của 300 thao tác) và
  `CAI_AGENT_MAX_TOKENS_CEILING` (3.000.000, khoảng 25k token vào mỗi lượt, phần lớn đã cache). Validator Template báo lỗi
  khi vượt; editor agent kéo tới trần platform và hiện mức mặc định của agent.
- Cây run nới theo agent rộng nhất của Template đã pin: lượt cây ≥ trần chung của run gốc + trần của agent đó + dự trữ;
  token tương tự; thời gian cây tăng cùng tỉ lệ lượt (trần agent / trần chung), tối đa `CAI_AGENT_MAX_SECONDS_CEILING`
  (3600 giây; mỗi lượt máy tính ~15–30 giây gồm model, thao tác và mở máy). Recursion limit của LangGraph theo agent dài
  nhất, để budget lượt luôn chặn trước.
- Chi phí vẫn có trần: hạn mức tháng của org (Spec 122) và giới hạn thao tác của Spec 172. Không có pool hay số liệu đo
  thật: các mặc định là điểm xuất phát, operator chỉnh theo `npm run usage:report` (Spec 036 §4).

Code: `agents/run_limits.py` (trần theo agent, cây nới), `runtime_config.agent_limit_ceilings_from_env`, `tree_limits` và
recursion limit trong `harness/coordination/runner.py`, `template/validate.py` (`_budget_issues`),
`task_services/agent_configuration.py` (`budget_ceilings` có `default_*`), `AgentTuningFields.tsx`.

## Kiểm thử

- Unit: crypto (local provider, AAD sai → lỗi), mapper provider, phân loại (Spec 172), parse cây accessibility.
- Tích hợp Chromium thật (local backend): điều hướng, đọc trang, điền, bấm, tải lên/xuống, tab, hồ sơ lưu và khôi phục
  (đăng nhập còn ở phiên sau — G1), hai agent không thấy cookie của nhau.
- Desktop thật (Xvfb + openbox + l3afpad): mở soạn thảo, gõ, lưu, `computer_export_file` (G2).
- DB: vòng đời phiên, lease, bộ quét, xoá hồ sơ.
- Vòng lặp agent với scripted model và fixture hai provider (G6).
- Ngân sách (§13): trần theo agent (máy tính, `budget` nâng/hạ, trần platform), cây nới theo agent rộng nhất, validator
  Template, `budget_ceilings` của editor (`tests/unit/test_run_budgets.py`, `tests/integration/test_template_changes.py`).
