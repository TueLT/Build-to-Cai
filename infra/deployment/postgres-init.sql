-- Khởi tạo database cho local dev / testing
-- Kích hoạt extension vector (pgvector) theo ADR 005
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
