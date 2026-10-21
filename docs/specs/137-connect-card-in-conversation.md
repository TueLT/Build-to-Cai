# SPEC 137 — Thẻ "Kết nối" trong hội thoại khi việc cần tài khoản connector

- Trạng thái: **Approved** — quyết định theo ủy quyền thường trực của owner ngày 21/10/2026 ("Approve everything for me
  while executing the plan"; decided under the owner's standing approval of 21/10). Không có Q&A riêng: owner yêu cầu
  các thread tự quyết và ghi lại quyết định.
- Issue/PR: PR "thẻ Kết nối" (bước 6, north star AP-4)
- Owner và nhóm phối hợp: BE (gateway MCP, dòng hoạt động), FE (hội thoại, trang Kết nối)
- Người/ngày phê duyệt: owner (Hoang Phong), cũng là Project Lead, ủy quyền 21/10/2026
- Quyết định nền: [Spec 130](130-connector-standard.md) (mã lỗi tài khoản, nhiều tài khoản, sức khỏe);
  [Spec 092](092-connector-reconnect-keeps-tools.md) (kết nối lại giữ tool, câu cố định cho model);
  [Spec 032](032-per-user-google-oauth.md) (tài khoản riêng `account: user`);
  [Spec 025](025-run-activity-timeline.md) (dòng hoạt động của run); [Spec 094](094-missing-tool-is-not-missing-permission.md).
- Kế hoạch: `/mnt/project-files/plans/cai-production-plan.md` bước 6; north star AP-4 (Grok: thẻ Connect ngay trong
  cuộc trò chuyện khi việc cần một app).

## Bối cảnh

Trước spec này, khi tool của agent cần tài khoản connector chưa kết nối (hoặc đã hết hạn, hoặc thiếu quyền), model nhận
câu cố định "admin bấm Kết nối lại ở Cài đặt › Kết nối" (Spec 092) và trả lời bằng chữ. Người dùng phải tự rời hội thoại,
tìm trang Kết nối, đăng nhập, quay lại và gõ lại yêu cầu. Với tài khoản riêng (`account: user`) người dùng còn không biết
phải kết nối connector nào.

Thực tiễn ngành:

- MCP SEP-1036 (URL-mode elicitation): server báo cần một bước ngoài luồng (đăng nhập OAuth với bên thứ ba); client hiện
  lời nhắn, đưa người dùng tới URL, theo dõi bước đã xong rồi gọi lại tool; token không đi qua client hay model
  ([SEP-1036](https://modelcontextprotocol.io/seps/1036-url-mode-elicitation-for-secure-out-of-band-intera),
  [WorkOS](https://workos.com/blog/mcp-url-mode-elicitation), [Arcade](https://arcade.dev/blog/mcp-server-authorization-guide)).
- Grok, ChatGPT apps: kết nối app ngay trong cuộc trò chuyện bằng nút Connect, OAuth ở cửa sổ riêng, sau đó tiếp tục việc
  ([ví dụ ChatGPT](https://developers.pricelabs.co/mcp/connectors/connect-to-chat-gpt)).

cAI khác ở một điểm: client MCP chạy ở worker (không phải trình duyệt), và URL đăng nhập phải đi qua route của nền tảng
(kiểm quyền admin/owner, cảnh báo tài khoản dùng chung, state OAuth ký ở server connector). Vì vậy thẻ dùng **mã lỗi có
cấu trúc** của server (Spec 130 §4) và route `account-link` có sẵn, không nhận URL từ server.

## Quyết định

1. **Tín hiệu.** Gateway MCP đổi mã lỗi tài khoản của server thành `connection_needed` trên kết quả tool:
   `google_not_connected`, `account_not_connected`, `user_account_not_connected` → `not_connected`;
   `google_reauth_required`, `account_reauth_required` → `reauth_required`; `insufficient_scope` → `missing_scopes`.
   Chỉ binding `directory:<id>` (cần `connector_id`); `account` lấy từ binding (`org` | `user`); tên hiển thị từ danh mục.
   Mã khác (quyền trên tài sản, đối số, giới hạn tốc độ) không có thẻ.
2. **Model.** Model không thấy `connection_needed` (bỏ khỏi view như `args`). Model thấy câu cố định do cAI viết:
   `CONNECT_CARD_NOTE` ("cAI tự hiện thẻ Kết nối dưới câu trả lời: nói ngắn gọn cần kết nối gì") và, với tài khoản riêng,
   `USER_ACCOUNT_NOTE`; câu admin của Spec 092 giữ nguyên cho tài khoản tổ chức.
3. **Lưu và đọc.** Graph truyền `connection_needed` vào `tool_finished`; dòng hoạt động lưu ở `run_steps.detail`
   (không có migration) và `GET /runs/{id}/activity` trả trên `RunActivityItemView.connection_needed`. Event
   `tool.call_finished` không đổi (payload khóa chặt; event chỉ báo có thay đổi, web đọc lại dòng hoạt động).
4. **Vị trí thẻ.** Dưới câu trả lời của đoạn cuối mỗi lượt (cạnh thẻ tranh luận), gom từ dòng hoạt động của cả cây run
   (agent con cũng tính). Mỗi connector theo loại tài khoản một thẻ.
5. **Ai thấy gì.**
   - Tài khoản riêng: chỉ người yêu cầu của lượt thấy thẻ (người khác trong phòng không thấy tài khoản của người đó).
   - Tài khoản tổ chức: admin (đọc được `GET /connectors/{id}/accounts`) thấy nút; người khác (403) thấy câu nhờ admin
     kết nối ở Cài đặt › Kết nối, không có nút.
   - Đã dùng được từ trước khi thẻ hiện (lượt cũ, người khác đã kết nối): không vẽ thẻ.
6. **Đăng nhập.** Nút "Kết nối" / "Kết nối lại" / "Cấp thêm quyền" gọi route `account-link` hiện có (org hoặc `/my`);
   kết nối lại / cấp quyền gửi `account_id` của tài khoản mặc định (server đa tài khoản), thêm mới thì không. URL mở ở
   cửa sổ con `cai-connect`; trình duyệt chặn cửa sổ con thì đi thẳng trong tab như trang Kết nối. Server đưa cửa sổ con
   về trang Kết nối (`?connector=…&oauth=…`); trang này thấy mình là cửa sổ `cai-connect` có `opener` → `postMessage`
   (chỉ cùng origin) kết quả rồi tự đóng. Thẻ nghe tin đó (bỏ qua origin khác) hoặc thấy cửa sổ đã đóng → đọc lại tài
   khoản. Từ chối / lỗi / sai tài khoản: thẻ giữ nút và nói lý do.
7. **Làm tiếp.** Kết nối xong thẻ thành "Đã kết nối" (nhãn tài khoản) kèm "Làm tiếp": gửi agent đã trả lời một câu nhờ
   làm tiếp, như gõ ở ô soạn (phòng nhóm kèm @agent). Không tự chạy lại: người dùng quyết định, và lượt mới đi qua mọi
   kiểm tra như yêu cầu thường.
8. **Ngoài phạm vi.** Nhận lỗi URL-elicitation (SEP-1036) của server MCP bên thứ ba và đổi thành thẻ: để sau, khi có
   connector ngoài dùng cơ chế đó (URL phải qua kiểm tra origin của danh mục trước khi hiện).

```mermaid
sequenceDiagram
  participant W as Worker (graph)
  participant G as Gateway MCP
  participant S as Server connector
  participant A as API cAI
  participant B as Trình duyệt (hội thoại)
  participant P as Cửa sổ đăng nhập
  W->>G: tool call
  G->>S: tools/call
  S-->>G: lỗi account_not_connected
  G-->>W: kết quả lỗi + connection_needed + câu cố định
  W->>A: tool_finished (detail.connection_needed)
  B->>A: GET runs/id/activity
  A-->>B: connection_needed
  B->>A: POST connectors/my/id/account-link
  A-->>B: authorization_url
  B->>P: mở cửa sổ con
  P->>S: đồng ý, callback
  S-->>P: chuyển về trang Kết nối
  P-->>B: postMessage kết quả, tự đóng
  B->>A: GET accounts, Làm tiếp gửi tin mới
```

## Contract

- `RunActivityItemView.connection_needed: ConnectionNeededView | null` với `connector_id`, `connector_name`,
  `account: org | user`, `reason: not_connected | reauth_required | missing_scopes`.
- `ToolCallResult.connection_needed` (harness, không vào view của model).
- Tin `postMessage` của cửa sổ đăng nhập: `{type: "cai:oauth-return", connector, result, reason}`; chỉ nhận cùng origin.

## Kiểm chứng

- Unit: mapping mã → lý do, binding `env:` không có thẻ, model view bỏ field (`tests/unit/test_mcp_write_tools.py`).
- PostgreSQL + HTTP: Google tổ chức chưa kết nối / hết hạn và Google cá nhân chưa kết nối → dòng hoạt động có
  `connection_needed`, model có câu cố định (`tests/integration/test_connectors.py`, `test_connectors_personal.py`).
- Web: `ConnectCard.test.tsx` (gom thẻ, người yêu cầu, admin/không phải admin, cửa sổ con, bị chặn, từ chối, origin
  lạ, chuyển kết quả từ cửa sổ con), `ConversationView.test.tsx` (thẻ dưới câu trả lời, "Làm tiếp" gửi agent).
- Trình duyệt: `tests/e2e/connect-card.spec.ts` (`@goal:J2`, `@goal:H2`, `@ns:AP-4`): tài khoản riêng chưa kết nối →
  thẻ → cửa sổ đăng nhập giả → "Đã kết nối" → "Làm tiếp" → lượt mới gọi tool thành công; điện thoại 390 px, giao diện tối.
