"""Eval của platform (Spec 123): bộ ca JSON ở `evals/suites`, runner `npm run eval`, scorer, kết quả JSON cho scorecard.

Ca chạy qua stack thật (API + worker + PostgreSQL + fixture MCP, `tools/e2e/start-backend.mjs`): model scripted mặc định
(kiểm đường ống platform và chính bộ chấm, không gọi provider), model thật khi `--live` và có khóa. Không ghi prompt,
khóa hay câu trả lời của model vào repo; kết quả nằm ở `.local/evals/`.
"""
