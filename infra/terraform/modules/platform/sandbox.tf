# Sandbox chạy code của agent (`sandbox_run`, Spec 124 §3, ADR 023): custom AgentCore Code Interpreter. Worker mở một
# session mỗi cây run và chạy code qua API data plane; code không bao giờ chạy trong task của worker.
#
# Cô lập: network mode VPC trong subnet private-data (không có route ra NAT), security group không ingress và không
# egress, nên code không gọi được Internet, dịch vụ trong VPC hay endpoint metadata. Không gắn execution role: không có
# credential AWS nào trong microVM để lấy ra (chế độ SANDBOX mặc định của AWS vẫn cho đọc S3 và lộ credential của
# execution role qua metadata; nguồn trong ADR 023).

resource "aws_security_group" "code_sandbox" {
  #checkov:skip=CKV2_AWS_5:Gắn vào ENI của AgentCore Code Interpreter (aws_bedrockagentcore_code_interpreter.sandbox).
  count       = var.code_sandbox.enabled ? 1 : 0
  name        = "${local.name}-code-sandbox"
  description = "AgentCore Code Interpreter for sandbox_run: no ingress, no egress"
  vpc_id      = module.network.vpc_id
  tags        = { Name = "${local.name}-code-sandbox" }
  # Không khai rule: Terraform gỡ rule egress mặc định "allow all" của AWS khi tạo security group.
}

resource "aws_bedrockagentcore_code_interpreter" "sandbox" {
  count       = var.code_sandbox.enabled ? 1 : 0
  name        = "${replace(local.name, "-", "_")}_sandbox"
  description = "cAI ${var.environment}: sandbox_run (Spec 124), VPC without egress, no execution role"

  network_configuration {
    network_mode = "VPC"
    vpc_config {
      subnets         = module.network.data_subnet_ids
      security_groups = [aws_security_group.code_sandbox[0].id]
    }
  }
}

data "aws_iam_policy_document" "code_sandbox" {
  count = var.code_sandbox.enabled ? 1 : 0

  statement {
    sid = "CodeSandboxSessions"
    actions = [
      "bedrock-agentcore:StartCodeInterpreterSession",
      "bedrock-agentcore:GetCodeInterpreterSession",
      "bedrock-agentcore:ListCodeInterpreterSessions",
      "bedrock-agentcore:StopCodeInterpreterSession",
      "bedrock-agentcore:InvokeCodeInterpreter",
    ]
    resources = [aws_bedrockagentcore_code_interpreter.sandbox[0].code_interpreter_arn]
  }
}

locals {
  # Biến của api (kiểm Template bind `sandbox_run`) và worker (chạy code); `var.app_environment` vẫn ghi đè được.
  code_sandbox_environment = var.code_sandbox.enabled ? {
    CAI_SANDBOX_BACKEND                           = "agentcore"
    CAI_SANDBOX_AGENTCORE_INTERPRETER_ID          = aws_bedrockagentcore_code_interpreter.sandbox[0].code_interpreter_id
    CAI_SANDBOX_AGENTCORE_SESSION_TIMEOUT_SECONDS = tostring(var.code_sandbox.session_timeout_seconds)
  } : { CAI_SANDBOX_BACKEND = "off" }
}
