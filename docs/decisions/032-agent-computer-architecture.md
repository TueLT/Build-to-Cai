# ADR 032 — Máy tính của agent: phiên trình duyệt và desktop, daemon phiên, backend local và AWS

- Trạng thái: Accepted — decided under the owner's standing approval of 21/10 (round 1 của kế hoạch production)
- Ngày soạn: 21/10/2026
- Decision owner: owner (Project Lead)
- Người/ngày phê duyệt: owner (Hoang Phong), 21/10/2026 — phê duyệt chung cho round 1 ("Approve everything for me while
  executing the plan"); thread bước 5 tự quyết theo luật 1 của `/mnt/project-files/plans/streams/README.md`
- Spec liên quan: [Spec 170](../specs/170-agent-computer-sessions-and-tools.md) (phiên, vòng đời, tool, provider),
  [Spec 171](../specs/171-computer-live-view-take-over-and-sign-in.md) (xem trực tiếp, tiếp quản, đăng nhập riêng),
  [Spec 172](../specs/172-computer-action-approvals-and-safety.md) (duyệt hành động, chính sách domain, egress, trace);
  thay phần trình duyệt của [ADR 013](013-self-hosted-sandbox-and-browser.md) (MCP trình duyệt chỉ đọc)

## Bối cảnh

- Owner (21/10/2026, 11:47): "i want the agent to be able to use desktop/browser actions. I want grok bot (from xAI) and
  dots (from open ai) to be your north star of feature set and UX". AGENTS.md cấm computer use trước đây; lệnh này thay
  lệnh cấm đó.
- Kế hoạch production (bước 5, check G1–G6, hành trình J8): mỗi agent có máy tính riêng trên cloud; agent làm xong việc
  trên website và ứng dụng desktop không có API; người dùng xem trực tiếp và tiếp quản được; không hành động hệ trọng nào
  chạy khi chưa duyệt. Kế hoạch đã chốt "một máy tính cho mỗi agent" như dots.
- ADR 013 chọn trình duyệt qua MCP, chỉ đọc ở phase 1, allowlist domain mặc định rỗng, coi nội dung web là dữ liệu (D9).
  Hai nguyên tắc cuối vẫn giữ; phần "chỉ đọc qua MCP" không đủ cho G1–G4.
- Ràng buộc round 1: chưa có AWS (bước 2 viết Terraform, owner tạo tài khoản ở round 2), không có Docker daemon trong
  container cloud, không có key model thật (dùng scripted model và fixture ghi sẵn).

## Cách ngành làm (nguồn)

- **dots (OpenAI):** "Your dot has its own computer and browser in the cloud"; **Take over** / **Return control**; khi
  site cần đăng nhập, dot gửi yêu cầu với form riêng, "Your credentials go to the browser outside the conversation";
  **Save to Passwords** tùy chọn, "Using a saved login for a new sign-in requires your confirmation"; "review determines
  whether your dot can proceed, needs your approval, or must hand a step over to you"
  (https://learn.chatgpt.com/docs/dots, https://learn.chatgpt.com/codex/dots/computers-and-apps,
  https://learn.chatgpt.com/codex/dots/controls).
- **Grok Bot (xAI):** máy tính cloud bền với browser, filesystem, terminal; mọi Bot của một tài khoản dùng chung một máy,
  "Screens are separate work surfaces, not security boundaries"; Bot giao bước cho người với mật khẩu, mã 2 lớp, CAPTCHA,
  thanh toán; Auto Review cho hành động rủi ro, "Allow once / Always allow / Deny"; chính sách mạng "Allow All Network
  Access" mặc định, hoặc allowlist (https://docs.x.ai/grok-bot/overview, https://docs.x.ai/grok-bot/computer-and-apps,
  https://docs.x.ai/grok-bot/security).
- **Amazon Bedrock AgentCore Browser:** trình duyệt managed, mỗi phiên một microVM riêng; timeout mặc định 15 phút, tối
  đa 8 giờ; điều khiển qua CDP trên websocket ký SigV4 (automation stream), có live view, `InvokeBrowser` cho chuột/phím
  mức OS, profile lưu cookie/local storage qua `SaveBrowserSessionProfile`, proxy riêng qua `proxyConfiguration`
  (https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/browser-tool.html,
  https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/browser-resource-session-management.html,
  https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/browser-profiles.html,
  https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/browser-proxies.html,
  https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/browser-invoke.html).
- **Anthropic:** `computer_toolset_20260801` (17 member: screenshot, chuột, phím, zoom) và `browser_toolset_20260801`
  (navigate, read_page với `[ref_N]`, find, form_input, tab…) là toolset phía client, ứng dụng tự chạy; khuyến nghị
  container/VM riêng, allowlist domain ở tầng mạng, chặn loopback/link-local/dải riêng, người xác nhận hành động hệ trọng
  ngay trước mỗi call (https://platform.claude.com/docs/en/agents-and-tools/tool-use/computer-use-tool,
  https://platform.claude.com/docs/en/agents-and-tools/tool-use/browser-use-tool). Bản demo tham chiếu: Xvfb + window
  manager + xdotool trong Docker (https://github.com/anthropics/anthropic-quickstarts/tree/main/computer-use-demo).
- **OpenAI:** tool `{type: "computer"}` trong Responses API; `computer_call` có `actions` (click, double_click, drag,
  move, scroll, keypress, type, wait, screenshot), kết quả `computer_call_output` mang ảnh chụp; `pending_safety_checks`
  phải được người xác nhận rồi gửi lại `acknowledged_safety_checks`; "Treat screen content as untrusted"
  (https://developers.openai.com/api/docs/guides/tools-computer-use,
  https://learn.microsoft.com/en-my/Azure/foundry-classic/openai/how-to/computer-use).
- **OWASP Top 10 for Agentic Applications 2026:** lạm dụng tool, chiếm mục tiêu qua nội dung độc, lộ dữ liệu
  (https://genai.owasp.org/resource/owasp-top-10-for-agentic-applications-for-2026).

## Phương án

| Phương án | Kết quả |
| --- | --- |
| Giữ MCP trình duyệt chỉ đọc (ADR 013) | Bác bỏ — không điền form, không đăng nhập, không tiếp quản (G1, G3) |
| Một máy dùng chung cho mọi agent của người dùng (Grok Bot) | Bác bỏ — kế hoạch đã chốt một máy mỗi agent; Grok tự cảnh báo màn hình không phải ranh giới bảo mật |
| Playwright trong process worker | Bác bỏ — phiên chết theo worker, API không xem trực tiếp được, không có ranh giới sandbox |
| Mỗi phiên một daemon riêng (`sessiond`), driver nói CDP, backend thay được | **Chọn** |
| Live view qua VNC (noVNC) | Bác bỏ cho round 1 — thêm server VNC và client; screencast CDP + khung hình desktop đủ cho xem và tiếp quản |
| Live view của AgentCore (URL ký AWS mở thẳng trong trình duyệt người dùng) | Hoãn — hai kiểu UX và người dùng phải cầm URL ký AWS; cAI relay screencast qua API của mình cho mọi backend |

## Quyết định

1. **Một máy tính cho mỗi agent, theo từng người.** Khóa phiên là `(org, agent, người yêu cầu run gốc, loại)`; loại là
   `browser` (trình duyệt headless) hoặc `desktop` (màn hình Linux có trình duyệt và ứng dụng). Không agent nào dùng
   phiên, cookie hay file của agent khác; hai người dùng cùng một agent cũng có máy riêng (cookie đăng nhập là của
   người). Một run lái một phiên tại một thời điểm.
2. **`sessiond` là ranh giới.** Mỗi phiên là một process `sessiond` (Python, `backend/computer/sessiond.py`) chạy ngoài
   sandbox, sở hữu: Chromium nối qua `--remote-debugging-pipe` (không mở cổng debug), Xvfb + openbox + ứng dụng (loại
   desktop), proxy egress của phiên, và API HTTP/websocket có bearer token (relay CDP đa client, thao tác màn hình,
   khung hình live view, nạp file, đổi chính sách, tắt). Chromium và ứng dụng desktop chạy trong sandbox: bubblewrap ở
   backend local, microVM Fargate ở ECS. `sessiond` tự tắt khi quá hạn.
3. **Driver nói CDP, backend thay được.** Worker và API dùng chung driver (`backend/computer/browser.py`,
   `desktop.py`) trên một endpoint websocket CDP. Backend chỉ khác cách lấy endpoint: `local` (spawn `sessiond`),
   `agentcore` (StartBrowserSession, websocket automation stream ký SigV4), `ecs` (RunTask image `cai-desktop` có
   `sessiond` làm entrypoint, cổng 7070). Backend AWS viết theo API đã công bố và **tắt** tới khi có AWS
   (`CAI_COMPUTER_BROWSER_BACKEND=local`, `CAI_COMPUTER_DESKTOP_BACKEND=local` mặc định).
4. **Mạng đi qua proxy egress của cAI.** Mọi request của Chromium đi qua proxy theo phiên (`--proxy-server`,
   `--proxy-bypass-list=<-loopback>`, tắt QUIC, chặn UDP WebRTC không qua proxy). Proxy tra DNS một lần, chặn mọi địa
   chỉ không public (loopback, RFC 1918, link-local gồm 169.254.169.254, CGNAT, ULA, multicast) và chỉ nối tới IP đã
   kiểm, áp danh sách domain của org. Trên AWS, bước 2 thêm chặn tầng mạng (subnet riêng, NACL, SG chỉ 80/443).
5. **Lưu trạng thái mã hoá.** Hồ sơ trình duyệt (cookie, local storage) và thư mục làm việc của desktop được nén, mã
   hoá phong bì (AES-256-GCM, data key theo org từ `backend/governance/crypto.py`; KMS ở AWS) và cất vào kho blob khi
   phiên kết thúc; phiên sau giải mã và khôi phục. AgentCore dùng resource profile của nó.
6. **Model không bao giờ thấy bí mật.** Đăng nhập riêng và tiếp quản đi qua API cAI thẳng vào phiên; khung hình lúc
   người tiếp quản không lưu, không gửi model; phím người gõ không ghi log. Mật khẩu đã lưu mã hoá theo
   `(org, agent, người)` và chỉ dùng lại khi người bấm xác nhận.
7. **Hành động hệ trọng dừng chờ người.** Trước mỗi call, platform phân loại hành động từ DOM (không tin model); submit,
   đăng, mua, gửi, tải file lên dừng ở thẻ duyệt bước (luồng duyệt hiện có, luôn là người); mật khẩu, thẻ thanh toán,
   CAPTCHA chuyển cho người. Mỗi hành động và ảnh chụp sau nó vào trace (kho blob).
8. **Provider.** Dạng chuẩn là item Responses (thỏa thuận với bước 4): trình duyệt là nhóm function `browser_<member>`
   cùng input với `browser_toolset_20260801`; desktop là `{type: "computer"}`. Mapper trong
   `backend/harness/runtime/providers/native_tools.py` đổi sang toolset gốc của Anthropic và tool `computer` của OpenAI;
   model khác dùng function `computer_<member>`.
9. **Máy tính cá nhân nối vào (như dots):** chỉ ghi thiết kế trong Spec 170 §12; không làm ở round 1.

```mermaid
flowchart LR
  subgraph App[cAI]
    W[Worker: run agent, tool browser/computer]
    A[API: live view, tiếp quản, đăng nhập riêng]
    DB[(PostgreSQL: computer_*)]
    BS[(Kho blob: ảnh, hồ sơ mã hoá)]
  end
  subgraph S[Phiên: sessiond]
    D[sessiond API có token]
    P[Proxy egress]
    subgraph SB[Sandbox]
      C[Chromium pipe CDP]
      X[Xvfb và ứng dụng desktop]
    end
  end
  U[Người dùng] -->|cookie phiên, websocket| A
  W -->|CDP qua token| D
  A -->|screencast, input| D
  D --> C
  D --> X
  C -->|mọi request| P
  P -->|chỉ IP public, theo chính sách org| Web[(Internet)]
  W --> DB
  W --> BS
  A --> DB
```

## Lý do và hệ quả

- Một daemon mỗi phiên cho phép phiên sống qua nhiều lượt chat và qua lúc chờ người, worker khởi động lại không mất
  phiên, API xem trực tiếp mà không đi qua worker, và cùng một code chạy local lẫn trong container ECS.
- CDP là giao thức chung của Chromium local và AgentCore, nên một driver phục vụ cả hai; tool trình duyệt đọc cây
  accessibility (ít token, chính xác hơn toạ độ) đúng như toolset của Anthropic.
- Ranh giới sandbox local là bubblewrap: thiếu bubblewrap thì loại desktop bị từ chối, và ở `CAI_ENV=production` mọi
  phiên local bị từ chối (fail closed). Môi trường production dự kiến là AgentCore + ECS.
- Rủi ro còn lại: ở chế độ "cho mọi domain public", model bị tiêm lệnh vẫn có thể đưa dữ liệu vào URL điều hướng; org
  có dữ liệu nhạy cảm bật allowlist (Spec 172 §4). Phân loại DOM không bắt được nút hệ trọng tên lạ; danh sách động từ
  hai ngôn ngữ và submit form POST giảm rủi ro này, provider safety check của OpenAI bổ sung.
- Kiểm chứng: G1–G5 bằng test trên stack local với scripted model; G6 bằng fixture ghi sẵn cho hai provider; J8 bằng
  test Playwright.

## Quan hệ với quyết định khác

- Thay phần trình duyệt của [ADR 013](013-self-hosted-sandbox-and-browser.md); D9 (nội dung web là dữ liệu) và nguyên
  tắc không cho dải mạng nội bộ giữ nguyên. Sandbox chạy code của ADR 013 không đổi.
- Dùng luồng duyệt bước của [Spec 054](../specs/054-approval-modes-and-live-progress.md) và kho blob của
  [Spec 064](../specs/064-storage-refactor.md); hành động hệ trọng là `step.approval` nên bộ duyệt tự động của
  [ADR 014](014-approval-classifier-auto-mode.md) không duyệt thay.
- Bảng org mới theo RLS của bước 3 (`persistence/rls.py`) khi migration 0075 vào main.
