-- =====================================================================================================================
-- Green SM Fleet mock DB — đồng hồ mô phỏng của platform (Spec 028 §2, Spec 035). Chạy SAU 001_schema.sql.
--
-- sim.clock_control (một dòng) điều khiển đồng hồ mô phỏng:
--   mode = real        → giờ thật (now())
--   mode = frozen      → frozen_at
--   mode = accelerated → anchor_sim + (now() − anchor_wall) × speed
-- sim.sim_now() = giờ theo mode, không vượt data_end (hết dữ liệu đã nạp, bộ đủ gồm 92 ngày tương lai): đồng hồ dừng ở data_end,
-- sim.clock_status() báo clamped = true.
-- Đổi đồng hồ bằng CLI: npm run fleet:clock -- --real | --freeze "YYYY-MM-DD HH:MM" | --speed N [--from "…"] | --status
-- Quyền trên clock_control cấp ở 011 (role tạo ở đó).
-- =====================================================================================================================

BEGIN;

SET LOCAL client_min_messages = warning;

CREATE TABLE sim.clock_control (
    id           boolean          PRIMARY KEY DEFAULT true CHECK (id),
    mode         text             NOT NULL DEFAULT 'real' CHECK (mode IN ('real', 'frozen', 'accelerated')),
    frozen_at    timestamptz,
    anchor_sim   timestamptz,
    anchor_wall  timestamptz,
    speed        double precision CHECK (speed > 0),
    data_end     timestamptz,
    updated_at   timestamptz      NOT NULL DEFAULT now(),
    CHECK (mode <> 'frozen' OR frozen_at IS NOT NULL),
    CHECK (mode <> 'accelerated' OR (anchor_sim IS NOT NULL AND anchor_wall IS NOT NULL AND speed IS NOT NULL))
);
COMMENT ON TABLE  sim.clock_control IS 'Đồng hồ mô phỏng của platform (Spec 028 §2). Một dòng. Đổi bằng npm run fleet:clock.';
COMMENT ON COLUMN sim.clock_control.mode IS 'real | frozen | accelerated.';
COMMENT ON COLUMN sim.clock_control.frozen_at IS 'Mốc đóng băng (mode = frozen).';
COMMENT ON COLUMN sim.clock_control.anchor_sim IS 'Giờ mô phỏng tại anchor_wall (mode = accelerated).';
COMMENT ON COLUMN sim.clock_control.anchor_wall IS 'Giờ thật lúc bắt đầu tua nhanh (mode = accelerated).';
COMMENT ON COLUMN sim.clock_control.speed IS 'Hệ số tua: 60 = 1 phút thật bằng 1 giờ mô phỏng.';
COMMENT ON COLUMN sim.clock_control.data_end IS 'Hết dữ liệu đã nạp (0:00 giờ VN sau ngày cuối; bộ đủ: sau ngày tương lai cuối). Đồng hồ không vượt mốc này.';

INSERT INTO sim.clock_control (id, mode) VALUES (true, 'real');

-- Giờ mô phỏng theo clock_control, chưa áp trần data_end.
CREATE FUNCTION sim.clock_raw_now() RETURNS timestamptz
LANGUAGE sql STABLE AS $$
    SELECT COALESCE((
        SELECT CASE c.mode
                   WHEN 'frozen' THEN c.frozen_at
                   WHEN 'accelerated' THEN c.anchor_sim + (now() - c.anchor_wall) * c.speed
                   ELSE now()
               END
        FROM sim.clock_control c WHERE c.id), now())
$$;

-- Đồng hồ hiện hành. STABLE: điều kiện dùng index tính một lần mỗi câu truy vấn. Một truy vấn duy nhất (không gọi lồng
-- hàm khác) vì view lọc theo giờ/ca gọi hàm này cho từng dòng.
CREATE FUNCTION sim.sim_now() RETURNS timestamptz
LANGUAGE sql STABLE AS $$
    SELECT COALESCE((
        SELECT LEAST(CASE c.mode
                         WHEN 'frozen' THEN c.frozen_at
                         WHEN 'accelerated' THEN c.anchor_sim + (now() - c.anchor_wall) * c.speed
                         ELSE now()
                     END,
                     COALESCE(c.data_end, 'infinity'::timestamptz))
        FROM sim.clock_control c WHERE c.id), now())
$$;

-- Trạng thái đồng hồ cho CLI và MCP server (mode, giờ mô phỏng, trần dữ liệu, bị chặn ở trần hay không).
CREATE FUNCTION sim.clock_status()
RETURNS TABLE (mode text, sim_now timestamptz, raw_now timestamptz, data_end timestamptz, clamped boolean,
               speed double precision)
LANGUAGE sql STABLE AS $$
    SELECT c.mode,
           sim.sim_now(),
           sim.clock_raw_now(),
           c.data_end,
           c.data_end IS NOT NULL AND sim.clock_raw_now() > c.data_end,
           CASE WHEN c.mode = 'accelerated' THEN c.speed END
    FROM sim.clock_control c
    WHERE c.id
$$;

-- Thời điểm kết thúc một giờ (ngày + giờ theo giờ Việt Nam).
CREATE FUNCTION sim.gio_ket_thuc(p_ngay date, p_gio smallint) RETURNS timestamptz
LANGUAGE sql IMMUTABLE AS $$
    SELECT ((p_ngay + (p_gio + 1) * interval '1 hour') AT TIME ZONE 'Asia/Ho_Chi_Minh')
$$;

-- Thời điểm kết thúc một ca. sang 06–14, chieu 14–22, dem 22–06 hôm sau (ca đêm thuộc ngày bắt đầu ca).
CREATE FUNCTION sim.ca_ket_thuc(p_ngay date, p_ca text) RETURNS timestamptz
LANGUAGE sql IMMUTABLE AS $$
    SELECT ((p_ngay + CASE p_ca WHEN 'sang' THEN interval '14 hour'
                                WHEN 'chieu' THEN interval '22 hour'
                                WHEN 'dem' THEN interval '30 hour' END) AT TIME ZONE 'Asia/Ho_Chi_Minh')
$$;

COMMIT;
