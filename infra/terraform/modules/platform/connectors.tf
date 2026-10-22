# Danh mục MCP connector (Spec 100 §3.11, step 6 Spec 131) chạy trên ECS từ image backend. Mỗi connector có callback OAuth công khai
# `/oauth/<slug>/*` (mcp-google giữ thêm `/oauth/callback` cho OAuth client hiện có), api/worker gọi qua Service Connect
# `http://<tên>:<port>/mcp` (configs/environments/aws/mcp-directory.yaml, mục `internal: true`). Token người dùng nằm
# trong Secrets Manager; khóa state OAuth, token chia sẻ (main.tf) và sổ chống ghi trùng (database cai_connectors)
# dùng chung giữa các bản sao. Secret của nhà cung cấp (app id/secret, developer token) owner điền vào bundle
# `<env>/mcp/<tên>` (docs/deployment/aws/bootstrap.md).

locals {
  connector_catalog = {
    "mcp-google" = {
      port         = 8766
      script       = "/app/tools/mcp_google/server.py"
      env_prefix   = "CAI_GOOGLE_MCP"
      public_paths = ["/oauth/callback", "/oauth/google/*"]
      redirect     = "/oauth/callback"
      environment  = { CAI_GOOGLE_MCP_AUTH = "oauth" }
    }
    "mcp-meta" = {
      port         = 8770
      script       = "/app/tools/mcp_meta/server.py"
      env_prefix   = "CAI_META_MCP"
      public_paths = ["/oauth/meta/*"]
      redirect     = "/oauth/meta/callback"
      environment  = {}
    }
    "mcp-tiktok" = {
      port         = 8771
      script       = "/app/tools/mcp_tiktok/server.py"
      env_prefix   = "CAI_TIKTOK_MCP"
      public_paths = ["/oauth/tiktok/*"]
      redirect     = "/oauth/tiktok/callback"
      environment  = {}
    }
    "mcp-google-marketing" = {
      port         = 8772
      script       = "/app/tools/mcp_google_marketing/server.py"
      env_prefix   = "CAI_GOOGLE_MARKETING_MCP"
      public_paths = ["/oauth/google-marketing/*"]
      redirect     = "/oauth/google-marketing/callback"
      environment  = {}
    }
    # Spec 124 §1: tìm (Brave Search API) và đọc web, không OAuth nên không có đường công khai. Khóa Brave
    # (`CAI_BRAVE_SEARCH_API_KEY`) owner điền vào bundle `<env>/mcp/mcp-web`; chưa có khóa thì web_search báo lỗi rõ,
    # web_fetch vẫn chạy. Chặn SSRF nằm trong server (mọi địa chỉ phải là địa chỉ công khai, gồm cả sau chuyển hướng).
    "mcp-web" = {
      port         = 8773
      script       = "/app/tools/mcp_web/server.py"
      env_prefix   = "CAI_WEB_MCP"
      public_paths = []
      redirect     = null
      environment  = {}
    }
  }

  mcp_servers = {
    for name, replicas in var.connectors : name => {
      command              = ["python", local.connector_catalog[name].script, "--host", "0.0.0.0", "--port", tostring(local.connector_catalog[name].port)]
      port                 = local.connector_catalog[name].port
      cpu                  = 256
      memory               = 512
      desired_count        = replicas
      health_check_path    = "/healthz"
      public_path_patterns = local.connector_catalog[name].public_paths
      environment = merge(
        { CAI_MCP_ALLOWED_HOSTS = "${name}:${local.connector_catalog[name].port},${var.domain_name}" },
        local.connector_catalog[name].environment,
        var.connector_environment,
      )
      # Connector không có OAuth (mcp-web) không có callback.
      url_environment = {
        for key, value in {
          "${local.connector_catalog[name].env_prefix}_REDIRECT_URI" = local.connector_catalog[name].redirect
          "${local.connector_catalog[name].env_prefix}_RETURN_URL"   = "/connections"
        } : key => value if local.connector_catalog[name].redirect != null
      }
    }
  }
}
