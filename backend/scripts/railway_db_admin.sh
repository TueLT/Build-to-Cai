#!/bin/sh
# Service `db-admin` trên Railway (Spec 105 §3): mỗi lần deploy dựng role/database (db_bootstrap) rồi migrate (db_migrate)
# bằng vai trò migration, sau đó nằm chờ để owner mở shell chạy lệnh quản trị (`railway ssh --service db-admin`).
# api chỉ nhận traffic khi /api/health/ready thấy schema ở head; worker chờ trong pre-deploy (`db_migrate --await-head`).
# Lỗi thì thoát mã khác 0: Railway khởi động lại theo restart policy, bản api/worker cũ vẫn chạy.
set -eu
python -m scripts.db_bootstrap --wait 600
python -m scripts.db_migrate --wait 600
exec sleep infinity
