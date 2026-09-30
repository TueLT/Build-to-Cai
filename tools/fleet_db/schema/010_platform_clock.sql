-- =====================================================================================================================
-- Green SM Fleet mock DB — lớp đồng hồ của platform (Spec 028 §2). Chạy SAU 001_schema.sql (không sửa 001).
--
-- sim.clock_control (một dòng) điều khiển đồng hồ mô phỏng:
--   mode = real        → giờ thật (now())
--   mode = frozen      → frozen_at
--   mode = accelerated → anchor_sim + (now() − anchor_wall) × speed
-- sim.sim_now() được định nghĩa lại (cùng chữ ký, view của 001 không đổi):
--   - sim.sim_clock.frozen_at của 001 (mốc đóng băng cho test của team AI) vẫn được ưu tiên nếu có giá trị;
--   - không có thì theo clock_control;
--   - không vượt data_end (hết dữ liệu D+92): đồng hồ dừng ở data_end, sim.clock_status() báo clamped = true.
-- Đổi đồng hồ bằng CLI: npm run fleet:clock -- --real | --freeze "YYYY-MM-DD HH:MM" | --speed N [--from "…"] | --status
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
COMMENT ON COLUMN sim.clock_control.data_end IS 'Hết dữ liệu (0:00 giờ VN sau ngày cuối của calendar). Đồng hồ không vượt mốc này.';

INSERT INTO sim.clock_control (id, mode) VALUES (true, 'real');

-- Giờ mô phỏng theo clock_control, chưa áp trần data_end và chưa xét sim_clock.frozen_at.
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

-- Đồng hồ hiện hành (định nghĩa lại hàm của 001). STABLE: điều kiện dùng index tính một lần mỗi câu truy vấn. Một
-- truy vấn duy nhất (không gọi lồng hàm khác) vì view lọc theo giờ/ca (gio_ket_thuc, ca_ket_thuc) gọi hàm này cho
-- từng dòng.
CREATE OR REPLACE FUNCTION sim.sim_now() RETURNS timestamptz
LANGUAGE sql STABLE AS $$
    SELECT LEAST(COALESCE(s.frozen_at,
                          CASE c.mode
                              WHEN 'frozen' THEN c.frozen_at
                              WHEN 'accelerated' THEN c.anchor_sim + (now() - c.anchor_wall) * c.speed
                              ELSE now()
                          END),
                 COALESCE(c.data_end, 'infinity'::timestamptz))
    FROM sim.clock_control c
    LEFT JOIN sim.sim_clock s ON s.id
    WHERE c.id
$$;

-- Trạng thái đồng hồ cho CLI và MCP server (mode, giờ mô phỏng, trần dữ liệu, bị chặn ở trần hay không).
CREATE FUNCTION sim.clock_status()
RETURNS TABLE (mode text, sim_now timestamptz, raw_now timestamptz, data_end timestamptz, clamped boolean,
               legacy_frozen_at timestamptz, speed double precision)
LANGUAGE sql STABLE AS $$
    SELECT CASE WHEN s.frozen_at IS NOT NULL THEN 'frozen' ELSE c.mode END,
           sim.sim_now(),
           COALESCE(s.frozen_at, sim.clock_raw_now()),
           c.data_end,
           c.data_end IS NOT NULL AND COALESCE(s.frozen_at, sim.clock_raw_now()) > c.data_end,
           s.frozen_at,
           CASE WHEN s.frozen_at IS NULL AND c.mode = 'accelerated' THEN c.speed END
    FROM sim.clock_control c
    LEFT JOIN sim.sim_clock s ON s.id
    WHERE c.id
$$;

-- Hàm của đồng hồ chạy bằng quyền người gọi: role đọc view phải đọc được clock_control (như sim_clock ở 001).
GRANT SELECT ON sim.clock_control TO fleet_sim, fleet_tool_a02, fleet_tool_a03, fleet_tool_a04, fleet_tool_a05,
    fleet_tool_scenario, fleet_test;
-- Chỉ role test (CLI fleet:clock) đổi đồng hồ; data_end do bộ nạp dữ liệu (chủ database) đặt.
GRANT UPDATE (mode, frozen_at, anchor_sim, anchor_wall, speed, updated_at) ON sim.clock_control TO fleet_test;

COMMIT;
