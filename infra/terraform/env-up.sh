#!/usr/bin/env bash
# Dựng mới hoặc cập nhật một môi trường AWS bằng một lệnh (check A1, Spec 104 §5):
#
#   infra/terraform/env-up.sh production [SHA] [--auto-approve] [--infra-only]
#
# 1. build image của SHA trên máy này và đẩy lên ECR (`aws_release build`; image đã có thì bỏ qua);
# 2. terraform init + apply cho environments/<env> (release ban đầu = SHA khi môi trường mới tạo);
# 3. deploy SHA: db-bootstrap (role, extension, database connector), migrate, service, web, smoke.
#
# `--infra-only`: chỉ bước 1, 2 và task db-bootstrap (database trống, chưa migrate) — dùng khi chuyển dữ liệu từ VPS
# (docs/deployment/aws/cutover-from-vps.md), sau đó chạy lại không có cờ này.
#
# Cần trên máy chạy: Terraform >= 1.11, AWS CLI v2, Docker (Docker Desktop có buildx), uv, git; credential quản trị của
# tài khoản (AWS_PROFILE); trên Windows chạy trong Git Bash hoặc WSL. infra/terraform/backend.hcl và
# environments/<env>/terraform.tfvars đã điền (runbook docs/deployment/aws/bootstrap.md). SHA mặc định: origin/main.
set -euo pipefail

usage() { echo "Cách dùng: $0 <staging|production> [SHA] [--auto-approve] [--infra-only]" >&2; exit 2; }
[[ $# -ge 1 ]] || usage
env_name=$1; shift
[[ "$env_name" == "staging" || "$env_name" == "production" ]] || usage
sha=""; approve=(); infra_only=false
for arg in "$@"; do
  case "$arg" in
    --auto-approve) approve=(-auto-approve) ;;
    --infra-only) infra_only=true ;;
    *) sha=$arg ;;
  esac
done

here=$(cd "$(dirname "$0")" && pwd)
root=$(git -C "$here" rev-parse --show-toplevel)
if [[ -z "$sha" ]]; then
  git -C "$root" fetch -q origin main
  sha=$(git -C "$root" rev-parse origin/main)
fi
[[ "$sha" =~ ^[0-9a-f]{40}$ ]] || { echo "SHA phải đủ 40 ký tự hex: $sha" >&2; exit 2; }
for tool in terraform aws docker uv git; do
  command -v "$tool" >/dev/null || { echo "Thiếu công cụ: $tool" >&2; exit 2; }
done
[[ -f "$here/backend.hcl" ]] || { echo "Chưa có $here/backend.hcl (sao chép từ backend.hcl.example)" >&2; exit 2; }
release() { uv run --directory "$root/backend" --no-dev python -m scripts.aws_release "$@"; }

echo "== image của $sha"
release build --sha "$sha"

dir="$here/environments/$env_name"
echo "== terraform apply $env_name (release ban đầu $sha)"
terraform -chdir="$dir" init -input=false -backend-config=../../backend.hcl \
  -backend-config="key=$env_name/terraform.tfstate"
terraform -chdir="$dir" apply -input=false -var "initial_release=$sha" "${approve[@]}"

# Từ đây aws_release đọc cấu hình deploy từ tham số SSM /cai-<env>/deploy-config mà Terraform vừa ghi.
if [[ "$infra_only" == "true" ]]; then
  echo "== db-bootstrap (chưa migrate, chưa deploy)"
  release run-task --env "$env_name" db-bootstrap
  echo "== xong phần hạ tầng; chạy lại không có --infra-only để migrate và deploy"
  exit 0
fi

echo "== deploy $sha"
release deploy --env "$env_name" --sha "$sha" --bootstrap-db
echo "== xong: $(terraform -chdir="$dir" output -raw app_url)"
