# Image sandbox chạy code của agent (Spec 031 §2, ADR 013): `npm run sandbox:build`.
# Container chạy `--network none`, rootfs read-only (chỉ /work qua volume và /tmp tmpfs), user non-root,
# không credential của platform. Thư viện: bộ phân tích dữ liệu + tạo tài liệu dùng chung cho các Template
# (python-docx/python-pptx để agent xuất file Word/PowerPoint vào /work; lxml/Pillow kéo theo tự động).
# Base ghim theo digest; thư viện ghim cả gói kéo theo, kèm hash (requirements.txt sinh từ requirements.in), chỉ cài wheel.
FROM python:3.12.15-slim@sha256:cb33f7f771ecec2ef1225cf39b159591a040391bd73e4c01f00fdfc4c47611d2

COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir --require-hashes --only-binary :all: -r /tmp/requirements.txt \
    && rm /tmp/requirements.txt \
    && useradd --create-home --uid 10001 sandbox

# Rootfs read-only: matplotlib cần nơi ghi cache (font) — trỏ sang /tmp (tmpfs), tránh rebuild cache mỗi lần chạy.
ENV MPLCONFIGDIR=/tmp/mplconfig

# `/work` là volume platform mount vào lúc tạo container; mặc định để trống.
WORKDIR /work
USER 10001
