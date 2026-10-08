# Image sandbox chạy code của agent (Spec 031 §2, ADR 013): `npm run sandbox:build`.
# Container chạy `--network none`, rootfs read-only (chỉ /work qua volume và /tmp tmpfs), user non-root,
# không credential của platform. Thư viện: bộ phân tích dữ liệu + tạo tài liệu dùng chung cho các Template
# (python-docx/python-pptx để agent xuất file Word/PowerPoint vào /work; lxml/Pillow kéo theo tự động).
FROM python:3.12-slim

RUN pip install --no-cache-dir \
        pandas==2.3.3 \
        numpy==2.3.4 \
        openpyxl==3.1.5 \
        matplotlib==3.10.7 \
        python-docx==1.2.0 \
        python-pptx==1.0.2 \
    && useradd --create-home --uid 10001 sandbox

# Rootfs read-only: matplotlib cần nơi ghi cache (font) — trỏ sang /tmp (tmpfs), tránh rebuild cache mỗi lần chạy.
ENV MPLCONFIGDIR=/tmp/mplconfig

# `/work` là volume platform mount vào lúc tạo container; mặc định để trống.
WORKDIR /work
USER 10001
