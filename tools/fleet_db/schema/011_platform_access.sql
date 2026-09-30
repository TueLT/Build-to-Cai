-- =====================================================================================================================
-- Green SM Fleet mock DB — phần platform bổ sung cho connector fleet-db (Spec 028 §1, §3). Chạy SAU 010.
--
-- 1. Role fleet_tool_shared cho tool miền `shared` (geo, calendar — mọi agent A02–A04 dùng): chỉ đọc hai view đó,
--    không đọc kpi_snapshot, không đọc raw. 001 không có role cho miền dùng chung nên platform thêm ở đây.
-- 2. Chú thích cột của view api_* = chú thích cột cùng tên của bảng nguồn (raw/derived) — tool describe_* đọc
--    chú thích từ view (data dictionary), role tool không cần quyền trên raw.
-- 3. sim.dataset_info: bộ dữ liệu đã nạp (full | slice, khoảng ngày, digest) — bộ nạp ghi, verify đọc.
-- =====================================================================================================================

BEGIN;

SET LOCAL client_min_messages = warning;

-- ---------------------------------------------------------------------------------------------------------------------
-- 1. Role của miền dùng chung
-- ---------------------------------------------------------------------------------------------------------------------
DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fleet_tool_shared') THEN
        CREATE ROLE fleet_tool_shared NOLOGIN;
    END IF;
END $$;

GRANT USAGE ON SCHEMA api_shared, sim TO fleet_tool_shared;
GRANT SELECT ON api_shared.geo, api_shared.calendar TO fleet_tool_shared;
GRANT SELECT ON sim.sim_clock, sim.clock_control TO fleet_tool_shared;

-- ---------------------------------------------------------------------------------------------------------------------
-- 2. Chú thích view (data dictionary)
-- ---------------------------------------------------------------------------------------------------------------------
DO $$
DECLARE
    v record;
    c record;
BEGIN
    -- Mỗi view api_* đọc đúng một bảng raw/derived (001 §8).
    FOR v IN
        SELECT DISTINCT view_cls.oid AS view_oid, vn.nspname AS view_schema, view_cls.relname AS view_name,
               src.oid AS src_oid
        FROM pg_class view_cls
        JOIN pg_namespace vn ON vn.oid = view_cls.relnamespace
        JOIN pg_rewrite r ON r.ev_class = view_cls.oid
        JOIN pg_depend d ON d.objid = r.oid AND d.classid = 'pg_rewrite'::regclass
                        AND d.refclassid = 'pg_class'::regclass
        JOIN pg_class src ON src.oid = d.refobjid AND src.relkind = 'r'
        JOIN pg_namespace sn ON sn.oid = src.relnamespace AND sn.nspname IN ('raw', 'derived')
        WHERE view_cls.relkind = 'v' AND vn.nspname LIKE 'api\_%'
    LOOP
        IF obj_description(v.src_oid, 'pg_class') IS NOT NULL THEN
            EXECUTE format('COMMENT ON VIEW %I.%I IS %L', v.view_schema, v.view_name,
                           obj_description(v.src_oid, 'pg_class'));
        END IF;
        FOR c IN
            SELECT a.attname, col_description(v.src_oid, sa.attnum) AS note
            FROM pg_attribute a
            JOIN pg_attribute sa ON sa.attrelid = v.src_oid AND sa.attname = a.attname AND NOT sa.attisdropped
            WHERE a.attrelid = v.view_oid AND a.attnum > 0 AND NOT a.attisdropped
              AND col_description(v.src_oid, sa.attnum) IS NOT NULL
        LOOP
            EXECUTE format('COMMENT ON COLUMN %I.%I.%I IS %L', v.view_schema, v.view_name, c.attname, c.note);
        END LOOP;
        IF EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = v.view_oid AND attname = 'cap_nhat_luc') THEN
            EXECUTE format('COMMENT ON COLUMN %I.%I.cap_nhat_luc IS %L', v.view_schema, v.view_name,
                           'available_at của phiên bản mới nhất đã công bố tới sim_now (lúc hệ thống biết phiên bản này).');
        END IF;
    END LOOP;
END $$;

-- ---------------------------------------------------------------------------------------------------------------------
-- 3. Bộ dữ liệu đã nạp
-- ---------------------------------------------------------------------------------------------------------------------
CREATE TABLE sim.dataset_info (
    id                 boolean     PRIMARY KEY DEFAULT true CHECK (id),
    kind               text        NOT NULL CHECK (kind IN ('full', 'slice')),
    first_day          date        NOT NULL,
    last_day           date        NOT NULL,
    generator_sha256   text        NOT NULL,
    digest             text,
    loaded_at          timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE sim.dataset_info IS 'Bộ dữ liệu đã nạp (Spec 028 §1): full = đủ D−395…D+92; slice = khoảng ngày cho test.';

GRANT SELECT ON sim.dataset_info TO fleet_tool_a02, fleet_tool_a03, fleet_tool_a04, fleet_tool_a05,
    fleet_tool_scenario, fleet_tool_shared, fleet_test;

COMMIT;
