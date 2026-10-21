"""Bộ khung chung cho MCP server connector của cAI (Spec 130, ADR 024): chuẩn connector.

Mỗi connector (Meta, TikTok, Google marketing, Google Workspace) là một MCP server riêng dưới `tools/`, dựng trên các
module này để mọi connector cùng đạt chuẩn của plan (mục 6):

- `vault`: kho token (bộ nhớ cho fake/test, file mã hóa Fernet cho local, AWS Secrets Manager cho production).
- `accounts`: OAuth theo org (và theo người), nhiều tài khoản mỗi connector, tài khoản mặc định, làm mới token, phát
  hiện hết hạn/thu hồi/thiếu scope, trạng thái sức khỏe để trang Kết nối nhắc kết nối lại.
- `http`: gọi API nhà cung cấp với backoff khi bị giới hạn tốc độ; không bao giờ gửi lại một lời gọi ghi có thể đã tới
  nhà cung cấp (kết quả không rõ → `outcome_unknown`, effect thành `unconfirmed` để con người đối soát).
- `cassette`: contract test bằng response ghi sẵn (phát lại, kiểm request khớp), chế độ ghi có lọc secret.
- `ledger`: sổ chống trùng lời gọi ghi theo idempotency key (`effect_key` của cAI), bộ nhớ hoặc PostgreSQL.
- `app`: dựng MCP server (bearer chia sẻ, giao thức quản trị tài khoản, callback OAuth, trang đồng ý giả, `healthz`).
- `oauth2`: adapter OAuth 2.0 + PKCE + refresh token dùng chung (Google, TikTok).
- `simulator`: nền cho nhà cung cấp giả (chế độ fake, test): route theo đường dẫn, OAuth giả, tiêm lỗi.
- `smoke`: smoke test sống trên tài khoản canary, chỉ chạy khi có credential.

Viết connector mới (chi tiết: `README.md` cùng thư mục):

1. `ProductConfig` cho mỗi product (scope bắt buộc / ghi / tùy chọn), adapter `OAuthProvider` (thường là
   `oauth2.StandardOAuth2Provider` với `OAuth2Config` của nhà cung cấp).
2. `AccountManager(product, provider, vault_from_env(...), sealer_from_env())` cho mỗi product; `ConnectorApp(...)`.
3. Tool: `connector.read(ctx, product, account, action)` / `connector.write(ctx, product, account, tool, args, action)`,
   annotation `READ_ONLY` / `PUBLISH` / `UPDATE_LIVE` / `DELETE_LIVE` / `PRIVATE_WRITE`; `register_list_accounts`,
   `register_preview`.
4. Simulator kế thừa `SimulatedApi` cho chế độ fake; cassette + test hợp đồng; `SmokePlan`.

Server import gói này bằng cách thêm thư mục `tools/` vào `sys.path` (như module cùng thư mục của `mcp_google`).
"""
