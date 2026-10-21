#!/usr/bin/env bash
# deploy.sh — Chạy trên VPS Ubuntu để deploy cAI lên hcao.site
# Sử dụng: bash deploy.sh
# Chạy lần đầu: bash deploy.sh --full
# Chạy update: bash deploy.sh

set -euo pipefail

REPO_DIR="/opt/cai"
DOMAIN="cai.hcao.site"
WEB_ROOT="/var/www/cai"
COMPOSE_FILE="$REPO_DIR/infra/environments/production/compose.yaml"
NGINX_CONF="$REPO_DIR/infra/environments/production/nginx.conf"
FULL_INSTALL="${1:-}"

echo "========================================"
echo " cAI Deploy — $DOMAIN"
echo "========================================"

# ── Bước 1: Cài Docker (chỉ lần đầu) ────────────────────────────────────────
if [[ "$FULL_INSTALL" == "--full" ]]; then
  echo ""
  echo "[1/7] Cài Docker Engine..."
  apt-get update -qq
  apt-get install -y ca-certificates curl gnupg lsb-release

  install -m 0755 -d /etc/apt/keyrings
  curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
    | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
  chmod a+r /etc/apt/keyrings/docker.gpg

  echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] \
    https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
    | tee /etc/apt/sources.list.d/docker.list > /dev/null

  apt-get update -qq
  apt-get install -y docker-ce docker-ce-cli containerd.io docker-compose-plugin

  systemctl enable docker
  systemctl start docker
  echo "  ✓ Docker đã cài xong"

  # ── Bước 2: Cài Nginx ─────────────────────────────────────────────────────
  echo ""
  echo "[2/7] Cài Nginx..."
  apt-get install -y nginx
  systemctl enable nginx
  echo "  ✓ Nginx đã cài xong"

  # ── Bước 3: Clone repo ────────────────────────────────────────────────────
  echo ""
  echo "[3/7] Clone repo..."
  if [[ ! -d "$REPO_DIR/.git" ]]; then
    git clone https://github.com/HoangPhong210703/vsf-cAI-prj.git "$REPO_DIR"
  else
    echo "  Repo đã tồn tại, bỏ qua clone."
  fi
  echo "  ✓ Repo tại $REPO_DIR"

else
  echo "[1-3/7] Bỏ qua cài đặt (không có --full)"
fi

# ── Bước 4: Pull code mới nhất ───────────────────────────────────────────────
echo ""
echo "[4/7] Pull code mới nhất..."
cd "$REPO_DIR"
git pull origin main
echo "  ✓ Code đã cập nhật"

# ── Bước 5: Kiểm tra .env ────────────────────────────────────────────────────
echo ""
echo "[5/7] Kiểm tra .env..."
if [[ ! -f "$REPO_DIR/.env" ]]; then
  echo ""
  echo "  ❌ Không tìm thấy $REPO_DIR/.env"
  echo "  Hãy copy file .env lên VPS trước:"
  echo "    scp .env root@167.179.70.164:/opt/cai/.env"
  exit 1
fi
if ! grep -q '^CAI_DB_APP_PASSWORD=.\+' "$REPO_DIR/.env"; then
  echo ""
  echo "  ❌ .env thiếu CAI_DB_APP_PASSWORD (mật khẩu vai trò app cai_app, Spec 110 — khác CAI_DB_PASSWORD)"
  exit 1
fi

# Kiểm tra CAI_DB_PASSWORD
if ! grep -q "^CAI_DB_PASSWORD=" "$REPO_DIR/.env"; then
  echo "  ❌ Thiếu CAI_DB_PASSWORD trong .env"
  echo "  Thêm dòng: CAI_DB_PASSWORD=<mật_khẩu_mạnh>"
  exit 1
fi

if ! grep -q "^OPENAI_API_KEY=sk-" "$REPO_DIR/.env"; then
  echo "  ⚠️  OPENAI_API_KEY không có hoặc rỗng — worker sẽ không gọi được model"
fi
echo "  ✓ .env OK"

# ── Bước 6: Build & restart Docker services ───────────────────────────────────
echo ""
echo "[6/7] Build Docker images và khởi động services..."
cd "$REPO_DIR"
docker compose -f "$COMPOSE_FILE" --env-file .env build --no-cache

echo "  Đợi PostgreSQL sẵn sàng..."
docker compose -f "$COMPOSE_FILE" --env-file .env up -d --wait postgres

# Spec 110: migrate bằng vai trò chủ bảng, tạo bảng checkpoint và vai trò app `cai_app` TRƯỚC khi api/worker khởi động
# (production từ chối khởi động khi vai trò app chưa đúng).
echo "  Chạy database migration, bảng checkpoint và vai trò app..."
docker compose -f "$COMPOSE_FILE" --env-file .env run --rm --no-deps api \
  sh -c "cd /app/backend && .venv/bin/alembic upgrade head && .venv/bin/python -m persistence.checkpoint setup && .venv/bin/python -m persistence.app_role ensure"

docker compose -f "$COMPOSE_FILE" --env-file .env up -d

# Template mẫu `_sample*` đã chuyển thành fixture test (backend/tests/fixtures/templates); templates/ chỉ còn green_sm_fleet.
# Seed cần MCP server fleet-db/google mà Template bind truy cập được từ container api; lỗi chỉ cảnh báo.
echo "  Seed Template green_sm_fleet (bỏ qua org đã có Template)..."
docker compose -f "$COMPOSE_FILE" --env-file .env exec api \
  sh -c "cd /app/backend && .venv/bin/python -m template.cli seed /app/templates/green_sm_fleet --org org-green-sm --people /app/configs/environments/local/people-green-sm.yaml --skip-existing" \
  || echo "  ⚠️  seed Template lỗi — kiểm tra log trước khi dùng"

echo "  ✓ Docker services đang chạy"

# ── Bước 7: Build React và deploy Nginx ───────────────────────────────────────
echo ""
echo "[7/7] Build React frontend và cấu hình Nginx..."

# Cài Node.js nếu chưa có
if ! command -v node &>/dev/null; then
  echo "  Cài Node.js 24..."
  curl -fsSL https://deb.nodesource.com/setup_24.x | bash -
  apt-get install -y nodejs
fi

cd "$REPO_DIR"
npm ci
npm run build

# Copy dist vào Nginx web root
mkdir -p "$WEB_ROOT"
cp -r "$REPO_DIR/apps/web/dist/." "$WEB_ROOT/"

# Cấu hình Nginx
cp "$NGINX_CONF" /etc/nginx/sites-available/cai
ln -sf /etc/nginx/sites-available/cai /etc/nginx/sites-enabled/cai
rm -f /etc/nginx/sites-enabled/default  # xoá default site nếu có

nginx -t
systemctl reload nginx

echo ""
echo "========================================"
echo " ✅ Deploy hoàn tất!"
echo ""
echo "  Frontend : https://$DOMAIN"
echo "  API docs : https://$DOMAIN/api/docs"
echo "  Health   : https://$DOMAIN/api/health"
echo "========================================"
