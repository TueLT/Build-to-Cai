# Image sandbox chạy code của agent (Spec 031 §2, ADR 013): `npm run sandbox:build`.
# Container chạy `--network none`, rootfs read-only (chỉ /work qua volume và /tmp tmpfs), user non-root,
# không credential của platform. Thư viện: bộ phân tích dữ liệu dùng chung cho các Template.
FROM python:3.12-slim

RUN pip install --no-cache-dir \
        pandas==2.3.3 \
        numpy==2.3.4 \
        openpyxl==3.1.5 \
        matplotlib==3.10.7 \
    && useradd --create-home --uid 10001 sandbox

# `/work` là volume platform mount vào lúc tạo container; mặc định để trống.
WORKDIR /work
USER 10001
