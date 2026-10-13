"""Tool chỉ số của fleet-db (Spec 028, bổ sung 07/10/2026) trên PostgreSQL thật, slice của bộ sinh (tests.fleet_support).

Mỗi tool được đối chiếu với phép tính độc lập trên CSV của `export_<miền>` (cùng view, cùng mốc) và với bảng tính sẵn
của bộ sinh (`kpi_snapshot`, `summary_*`) — số do tool tính từ dữ liệu, không cài sẵn. Thêm: tool chạy bằng role của
miền (role miền khác → PostgreSQL từ chối), mốc sau sim_now kẹp về sim_now, số thực tế của giờ/ca chưa kết thúc không lộ,
đồng hồ frozen khai data_version (tái dùng trong request).
"""

import csv
import importlib.util
import io
import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from integrations.mcp_client import McpSettings, McpTarget, call_tool, remote_error_code
from tests.fleet_support import FLEET_TEMPLATE, load_fleet_db_server, set_clock

server_module = load_fleet_db_server()
TOKEN = "test-fleet-db-metrics"
VN = timezone(timedelta(hours=7))
READY = {"SAN_SANG", "DANG_CHAY", "DANG_SAC"}
NOT_READY = ("so_xe_sua_chua", "so_xe_bao_duong", "so_xe_cho_sac", "so_xe_khoa_phap_ly")


def _skill_script():
    """`build_dashboard.py` của skill building-dashboards (Template), chạy trên host (chỉ thư viện chuẩn)."""
    path = FLEET_TEMPLATE / "skills" / "building-dashboards" / "scripts" / "build_dashboard.py"
    spec = importlib.util.spec_from_file_location("gsm_build_dashboard", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
FROZEN = "2026-09-29 06:10+07"  # như đồng hồ demo: ngay sau snapshot đầu ca sáng
MOMENT, BEFORE = "2026-09-29T06:00:00+07:00", "2026-09-28T06:00:00+07:00"


@pytest.fixture(scope="module")
def fleet(fleet_test_db):
    running = server_module.start_in_thread(token=TOKEN, urls=fleet_test_db["urls"])
    set_clock(fleet_test_db["admin_url"], mode="frozen", at=FROZEN)
    yield fleet_test_db, running
    running.stop()


@pytest.fixture(autouse=True)
def frozen(fleet):
    set_clock(fleet[0]["admin_url"], mode="frozen", at=FROZEN)


def call(server, tool: str, **args):
    target = McpTarget(url=server.url, origin=server.origin, host="127.0.0.1", port=server.port,
                       headers={"Authorization": f"Bearer {TOKEN}"})
    return call_tool(target, McpSettings.from_env(), tool, args)


def metric(server, tool: str, **args) -> dict:
    result = call(server, tool, **args)
    assert not result.is_error, result.content[0].text
    return json.loads(result.content[0].text)


def export(server, tool: str, **args) -> list[dict]:
    result = call(server, tool, **args)
    assert not result.is_error, result.content[0].text
    return list(csv.DictReader(io.StringIO(result.content[0].text)))


def ts(text: str) -> datetime:
    return datetime.fromisoformat(text)


def readiness_from_export(rows: list[dict]) -> tuple[int, int, Counter]:
    not_ready = Counter((row["trang_thai"], row["trang_thai_con"] or None) for row in rows
                        if row["trang_thai"] not in READY)
    return len(rows), sum(1 for row in rows if row["trang_thai"] in READY), not_ready


def test_readiness_is_computed_from_state_as_of_and_matches_kpi_snapshot(fleet):
    built, server = fleet
    result = call(server, "fleet_get_readiness", moc="2026-09-29 06:00",
                  nhom_diem=json.dumps({"Nhóm A": ["D01", "D02", "D03", "D04"]}), theo_diem=True)
    body = json.loads(result.content[0].text)
    assert (body["sim_now"], body["clock_mode"], body["quality_flag"]) == ("2026-09-29T06:10:00+07:00", "frozen", "ok")
    assert result.meta["data_version"].startswith("2026-09-29T06:10:00+07:00|")  # frozen → tái dùng được trong request
    assert body["moc"]["as_of"] == MOMENT and body["moc_so_sanh"]["as_of"] == BEFORE  # mặc định cùng giờ hôm trước
    for key, moment in (("moc", "2026-09-29 06:00"), ("moc_so_sanh", "2026-09-28 06:00")):
        rows = export(server, "fleet_export_vehicles", view="vehicle_status_asof", time_to=moment)
        total, ready, not_ready = readiness_from_export(rows)
        got = body[key]
        assert (got["tong_xe"], got["so_xe_san_sang"], got["so_xe_chua_san_sang"]) == (total, ready, total - ready)
        assert got["ty_le_san_sang"] == round(100 * ready / total, 2)
        assert {(item["trang_thai"], item["trang_thai_con"]): item["so_xe"]
                for item in got["phan_ra_chua_san_sang"]} == dict(not_ready)
        assert round(sum(item["ty_trong"] for item in got["phan_ra_chua_san_sang"]), 1) == 100.0
        assert [item["so_xe"] for item in got["phan_ra_chua_san_sang"]] == sorted(not_ready.values(), reverse=True)
    change = body["chenh_lech"]
    assert change["so_xe_chua_san_sang"] == body["moc"]["so_xe_chua_san_sang"] - body["moc_so_sanh"]["so_xe_chua_san_sang"]
    assert sum(item["chenh"] for item in change["theo_nhom"]) == change["so_xe_chua_san_sang"]
    assert body["data_as_of"] <= body["sim_now"]

    # Nhóm điểm = phạm vi khu vực: khớp snapshot KPI tính sẵn của bộ sinh (cùng định nghĩa, nguồn độc lập).
    (group,) = body["nhom"]
    kpi = {row["kpi"]: float(row["gia_tri"]) for row in export(
        server, "fleet_export_kpi", view="kpi_snapshot", time_from="2026-09-29 06:00", time_to="2026-09-29 06:00",
        filters='{"pham_vi": "khu_vuc", "scope_id": "KV01"}')}
    assert group["moc"]["so_xe_san_sang"] == kpi["so_xe_san_sang"]
    assert group["moc"]["ty_le_san_sang"] == kpi["ty_le_san_sang"]
    by_status = Counter()
    for item in group["moc"]["phan_ra_chua_san_sang"]:
        by_status[item["trang_thai"]] += item["so_xe"]
    assert by_status["SUA_CHUA"] == kpi["so_xe_sua_chua"] and by_status["CHO_SAC"] == kpi["so_xe_cho_sac"]
    assert by_status["KHOA_PHAP_LY"] == kpi["so_xe_khoa_phap_ly"]
    points = {row["diem_id"]: row for row in body["theo_diem"]}
    assert sum(row["tong_xe"] for row in points.values()) == body["moc"]["tong_xe"]
    assert sum(points[p]["so_xe_san_sang"] for p in ("D01", "D02", "D03", "D04")) == group["moc"]["so_xe_san_sang"]

    # Phạm vi diem_id thu hẹp mẫu số; mốc sau sim_now tính tại sim_now; 'khong' bỏ so sánh.
    scoped = metric(server, "fleet_get_readiness", moc="2026-09-29 06:00", diem_id="D01,D02", moc_so_sanh="khong")
    assert scoped["moc"]["tong_xe"] == sum(points[p]["tong_xe"] for p in ("D01", "D02"))
    assert "moc_so_sanh" not in scoped and "chenh_lech" not in scoped
    late = metric(server, "fleet_get_readiness", moc="2026-10-05 08:00", moc_so_sanh="khong")
    assert late["moc"]["as_of"] == "2026-09-29T06:10:00+07:00" and any("sau sim_now" in note for note in late["limitations"])


def test_not_ready_vehicles_follow_state_orders_parts_and_handovers(fleet):
    _, server = fleet
    body = metric(server, "fleet_list_unready_vehicles", moc="2026-09-29 06:00")
    state = export(server, "fleet_export_vehicles", view="vehicle_status_asof", time_to="2026-09-29 06:00")
    expected = defaultdict(set)
    since = {}
    for row in state:
        if row["trang_thai"] not in READY:
            expected[(row["trang_thai"], row["trang_thai_con"] or None)].add(row["vehicle_id"])
            since[row["vehicle_id"]] = row["ts"]
    groups = {(item["trang_thai"], item["trang_thai_con"]): item for item in body["nhom"]}
    assert set(groups) == set(expected) and body["tong_xe_chua_san_sang"] == sum(map(len, expected.values()))
    for key, item in groups.items():
        ids = set(item.get("xe") or [car["vehicle_id"] for car in item["chi_tiet_xe"]])
        assert ids == expected[key] and item["so_xe"] == len(ids) == sum(item["theo_diem"].values())
        assert item["tu"] == {"som_nhat": min(since[v] for v in ids), "muon_nhat": max(since[v] for v in ids)}

    # Lệnh sửa chữa đang mở tại mốc và tồn kho phụ tùng: khớp export của hai view đó.
    orders = {}
    for row in export(server, "fleet_export_vehicles", view="lenh_sua_chua"):
        open_at = ts(row["ts_vao"]) <= ts(MOMENT) and (not row["ts_hoan_thanh"] or ts(row["ts_hoan_thanh"]) > ts(MOMENT))
        if open_at and row["vehicle_id"] in since:
            current = orders.get(row["vehicle_id"])
            if current is None or row["ts_vao"] > current["ts_vao"]:
                orders[row["vehicle_id"]] = row
    stock = {row["ma_phu_tung"]: row for row in export(server, "fleet_export_vehicles", view="ton_kho_phu_tung")}
    with_parts = [item for item in body["nhom"] if item.get("phu_tung")]
    assert with_parts, "tình huống mốc có xe chờ phụ tùng"
    for item in body["nhom"]:
        ids = set(item.get("xe") or [car["vehicle_id"] for car in item["chi_tiet_xe"]])
        own = [orders[v] for v in ids if v in orders]
        assert item.get("lenh_sua_chua", {}).get("so_xe_co_lenh", 0) == len(own)
        if own:
            assert item["lenh_sua_chua"]["du_kien_xong"] == {"som_nhat": min(o["ts_du_kien_xong"] for o in own),
                                                             "muon_nhat": max(o["ts_du_kien_xong"] for o in own)}
        used = Counter(o["ma_phu_tung"] for o in own if o["ma_phu_tung"])
        assert {p["ma_phu_tung"]: p["so_xe"] for p in item.get("phu_tung", [])} == dict(used)
        for part in item.get("phu_tung", []):
            source = stock[part["ma_phu_tung"]]
            assert part["ton_kho"] == int(source["ton_kho"]) and part["lead_time_ngay"] == int(source["lead_time_ngay"])
            if int(source["ton_kho"]) <= 0:
                arrival = ts(source["cap_nhat_luc"]) + timedelta(days=int(source["lead_time_ngay"]))
                assert part["du_kien_co_hang_uoc_tinh"] == arrival.date().isoformat()

    # Lọc một nhóm (≤ 30 xe) → chi tiết từng xe; biên bản giao nhận chưa xong khớp export biên bản.
    pending = {row["vehicle_id"]: row for row in export(server, "fleet_export_vehicles", view="bien_ban_giao_nhan")
               if not row["ts_thuc_te"]}
    handover_group = next(key for key, item in groups.items() if item.get("giao_nhan_chua_xong"))
    narrowed = metric(server, "fleet_list_unready_vehicles", moc="2026-09-29 06:00", trang_thai=handover_group[0],
                      trang_thai_con=handover_group[1] or "")
    (only,) = narrowed["nhom"]
    cars = {car["vehicle_id"]: car for car in only["chi_tiet_xe"]}
    assert set(cars) == expected[handover_group] and "xe" not in only
    for vehicle, car in cars.items():
        assert car["tu"] == since[vehicle] and car.get("wo_id") == (orders[vehicle]["wo_id"] if vehicle in orders else None)
        assert car.get("giao_nhan_du_kien") == (pending[vehicle]["ts_du_kien"] if vehicle in pending else None)


def test_station_metric_matches_port_log_sessions_and_hourly_summary(fleet):
    _, server = fleet
    body = metric(server, "fleet_get_station_metrics", moc="2026-09-29 06:00")
    at = ts(MOMENT)
    assert body["khung"] == {"tu": "2026-09-29T00:00:00+07:00", "den": MOMENT}
    latest = {}
    for row in export(server, "fleet_export_charging", view="cong_sac_status_log"):
        if ts(row["ts"]) <= at and (row["port_id"] not in latest or row["ts"] >= latest[row["port_id"]]["ts"]):
            latest[row["port_id"]] = row
    sessions = export(server, "fleet_export_charging", view="phien_sac", time_from="2026-08-30 06:00",
                      time_to="2026-09-29 06:00")
    ports = defaultdict(set)
    for row in sessions:
        ports[row["station_id"]].add(row["port_id"])
    recent = [row for row in sessions if ts(row["ts_den"]) > at - timedelta(hours=24)]
    stations = {item["station_id"]: item for item in body["tram"]}
    assert set(stations) == set(ports)
    for station, item in stations.items():
        faulty = sorted(p for p in ports[station] if p in latest and latest[p]["trang_thai"] == "loi")
        assert [p["port_id"] for p in item["cong"]["cong_loi"]] == faulty
        assert (item["cong"]["tong"], item["cong"]["hoat_dong"]) == (len(ports[station]), len(ports[station]) - len(faulty))
        own = [row for row in recent if row["station_id"] == station]
        queue = [row for row in own if not row["ts_bat_dau"] or ts(row["ts_bat_dau"]) > at]
        charging = [row for row in own if row["ts_bat_dau"] and ts(row["ts_bat_dau"]) <= at
                    and (not row["ts_ket_thuc"] or ts(row["ts_ket_thuc"]) > at)]
        assert (item["tai_moc"]["dang_cho"], item["tai_moc"]["dang_sac"]) == (len(queue), len(charging))
        if queue:
            waits = [(at - ts(row["ts_den"])).total_seconds() / 60 for row in queue]
            assert item["tai_moc"]["cho_tb_phut"] == round(sum(waits) / len(waits), 1)
    # Trạm có cổng lỗi và hàng chờ dài nhất đứng đầu, được đánh dấu nghẽn; tổng = cộng các trạm.
    first = body["tram"][0]
    assert first["tai_moc"]["dang_cho"] == max(item["tai_moc"]["dang_cho"] for item in body["tram"]) > 0
    assert first["tai_moc"]["nghen"] and first["station_id"] in body["tong"]["tram_nghen"]
    assert body["tong"]["dang_cho"] == sum(item["tai_moc"]["dang_cho"] for item in body["tram"])
    assert body["tong"]["cong_loi"] == sum(item["cong"]["loi"] for item in body["tram"]) > 0
    # Giờ đã kết thúc trong khung: lấp đầy và giờ nghẽn từ summary_tram_theo_gio.
    summary = [row for row in export(server, "fleet_export_charging", view="summary_tram_theo_gio",
                                     time_from="2026-09-29", time_to="2026-09-29")
               if row["station_id"] == first["station_id"] and int(row["gio"]) < 6]
    window = first["trong_khung"]
    assert window["gio_tong_hop"] == len(summary) == 6
    assert window["lap_day_max"] == max(float(row["ty_le_lap_day"]) for row in summary)
    assert len(window["gio_nghen"]) == sum(1 for row in summary if float(row["ty_le_lap_day"]) >= 90
                                           and int(row["so_xe_cho"]) > 0)


def test_demand_metric_matches_hourly_actuals_and_shift_summary(fleet):
    _, server = fleet
    body = metric(server, "fleet_get_demand_fulfillment", ngay="2026-09-28", he_so=1.3,
                  nhom_diem=json.dumps({"Nhóm A": ["D01", "D02"]}))
    hourly = export(server, "fleet_export_demand", view="nhu_cau_theo_gio", time_from="2026-09-28",
                    time_to="2026-09-29")
    supply = export(server, "fleet_export_demand", view="summary_cung_cau_ngay", time_from="2026-09-28",
                    time_to="2026-09-28")

    def shift_of(row):
        hour = int(row["gio"])
        if row["ngay"] == "2026-09-28":
            return "sang" if 6 <= hour < 14 else "chieu" if 14 <= hour < 22 else "dem" if hour >= 22 else None
        return "dem" if hour < 6 else None

    for entry in body["ca"]:
        rows = [row for row in hourly if shift_of(row) == entry["ca"] and row["so_chuyen_thuc_te"]]
        served = sum(int(row["so_chuyen_thuc_te"]) for row in rows)
        failed = sum(int(row["so_yeu_cau_that_bai"]) for row in rows)
        assert entry["trang_thai_ca"] == "da_ket_thuc" and entry["gio_da_co_thuc_te"] == entry["gio_cua_ca"] == 8
        assert (entry["chuyen_thuc_te"], entry["yeu_cau_that_bai"]) == (served, failed)
        assert entry["ty_le_dap_ung"] == round(100 * served / (served + failed), 1)
        own = [row for row in supply if row["ca"] == entry["ca"]]
        assert entry["so_xe_can"] == sum(int(row["so_xe_can"]) for row in own)
        assert entry["so_xe_can_dieu_chinh"] == sum(math.ceil(int(row["so_xe_can"]) * 1.3) for row in own)
        trips = sum(int(row["so_chuyen"]) for row in own)
        lost = sum(int(row["so_yeu_cau_that_bai"]) for row in own)
        assert entry["ty_le_dap_ung_summary"] == round(100 * trips / (trips + lost), 1)
    (group,) = body["nhom"]
    for entry in group["ca"]:
        own = [row for row in supply if row["ca"] == entry["ca"] and row["diem_id"] in ("D01", "D02")]
        assert entry["so_xe_can"] == sum(int(row["so_xe_can"]) for row in own)

    # Ngày của sim_now (06:10): ca sáng đang diễn ra, giờ 6 chưa kết thúc → chưa có số thực tế, không coi là 0.
    today = metric(server, "fleet_get_demand_fulfillment", ca="sang")
    (morning,) = today["ca"]
    assert today["ngay"] == "2026-09-29" and morning["trang_thai_ca"] == "dang_dien_ra"
    assert morning["gio_da_co_thuc_te"] == 0 and morning["ty_le_dap_ung"] is None and morning["tai_xe_thuc_te"] is None
    assert "ty_le_dap_ung_summary" not in morning and today["limitations"]


def _snapshot(rows: list[dict], moment: str, level: str) -> dict[str, dict[str, float]]:
    scopes: dict[str, dict[str, float]] = defaultdict(dict)
    for row in rows:
        if row["ts"] == moment and row["pham_vi"] == level:
            scopes[row["scope_id"]][row["kpi"]] = float(row["gia_tri"])
    return dict(scopes)


def _total(values: dict[str, float]) -> int:
    return int(sum(values.get(kpi, 0) for kpi in ("so_xe_san_sang", *NOT_READY)))


def test_dashboard_reads_the_morning_snapshot_and_builds_with_the_skill_script(fleet, tmp_path):
    """Spec 067 §2 (sửa 13/10/2026): fleet_get_dashboard đọc snapshot 06:00 của bảng KPI một lần, trả spec cho
    build_dashboard (nội dung = file `.json` khi `result: file`) và số chính trong structuredContent. Toàn đội = cộng cấp
    điểm, tỷ lệ = Σ/Σ — khớp tool readiness (nguồn độc lập: vehicle_status_asof); cấp khu vực lấy nguyên từ snapshot."""
    from harness.runtime.sandbox import describe_table

    built, server = fleet
    result = call(server, "fleet_get_dashboard")
    assert not result.is_error, result.content[0].text
    spec, meta = json.loads(result.content[0].text), result.structured_content
    assert (meta["tool"], meta["domain"], meta["sim_now"]) == ("fleet_get_dashboard", "kpi", "2026-09-29T06:10:00+07:00")
    assert meta["snapshot"] == meta["data_as_of"] == spec["data_as_of"] == MOMENT and meta["snapshot_so_sanh"] == BEFORE
    assert result.meta["data_version"].startswith("2026-09-29T06:10:00+07:00|") and meta["quality_flag"] == "ok"
    # `result: file` của cAI: nội dung thành file .json của run; structuredContent vừa trần tóm tắt (2000 ký tự).
    assert describe_table(result.content[0].text.encode("utf-8"))[:2] == ("application/json", "json")
    assert len(json.dumps(meta, ensure_ascii=False)) <= 2000

    rows = export(server, "fleet_export_kpi", view="kpi_snapshot", time_from="2026-09-23 06:00",
                  time_to="2026-09-29 06:00")
    points, areas = _snapshot(rows, MOMENT, "diem"), _snapshot(rows, MOMENT, "khu_vuc")
    ready = int(sum(values["so_xe_san_sang"] for values in points.values()))
    total = sum(_total(values) for values in points.values())
    fleet_now = meta["toan_doi"]
    assert (fleet_now["so_xe_san_sang"], fleet_now["tong_xe"]) == (ready, total)
    assert fleet_now["ty_le_san_sang"] == round(100 * ready / total, 2)
    assert fleet_now["so_xe_cho_sac"] == sum(values["so_xe_cho_sac"] for values in points.values())
    readiness = metric(server, "fleet_get_readiness", moc="2026-09-29 06:00", moc_so_sanh="khong")["moc"]
    assert (readiness["tong_xe"], readiness["so_xe_san_sang"], readiness["ty_le_san_sang"]) == (
        total, ready, fleet_now["ty_le_san_sang"])
    assert meta["khu_vuc"] == {area: {"tong_xe": _total(values), "ty_le_san_sang": values["ty_le_san_sang"],
                                      "ty_le_dap_ung_nhu_cau": values.get("ty_le_dap_ung_nhu_cau")}
                               for area, values in areas.items()}
    before = _snapshot(rows, BEFORE, "diem")
    assert meta["toan_doi_so_sanh"]["so_xe_san_sang"] == sum(values["so_xe_san_sang"] for values in before.values())

    kpis = {kpi["label"]: kpi for kpi in spec["kpis"]}
    rate = kpis["Tỷ lệ sẵn sàng toàn đội"]
    assert rate["value"] == fleet_now["ty_le_san_sang"]
    assert rate["compare"]["value"] == meta["toan_doi_so_sanh"]["ty_le_san_sang"]
    assert kpis["Xe chờ sạc"]["higher_is_better"] is False
    demand = {area: values["ty_le_dap_ung_nhu_cau"] for area, values in areas.items()}
    lowest = min(sorted(demand), key=demand.get)
    served = kpis["Đáp ứng nhu cầu ca đêm qua – khu vực thấp nhất"]
    assert served["value"] == demand[lowest]
    assert served["note"].startswith(lowest if len(set(demand.values())) > 1 else "mọi khu vực bằng nhau")
    trend, reasons, by_area = spec["charts"]
    assert trend["labels"] == [f"{day:02d}/09" for day in range(23, 30)]
    assert trend["series"][0]["name"] == "Toàn đội" and trend["series"][0]["values"][-1] == fleet_now["ty_le_san_sang"]
    assert [series["name"] for series in trend["series"][1:]] == sorted(areas)
    assert sum(reasons["series"][0]["values"]) == total - ready  # lý do chia hết xe chưa sẵn sàng
    assert by_area["labels"] == sorted(areas)

    # Skill dựng HTML từ đúng spec của tool (không sửa): số trong khối JSON của trang = số của tool.
    bd = _skill_script()
    html = Path(bd.build(spec, directory=str(tmp_path))).read_text(encoding="utf-8")
    assert Path(tmp_path, "dashboard-doi-xe_2026-09-29.html").is_file()
    opener = '<script type="application/json" id="cai-dashboard-data">'
    data = json.loads(html[html.index(opener) + len(opener):html.index("</script>", html.index(opener))])
    assert [kpi["value"] for kpi in data["kpis"]] == [kpi["value"] for kpi in spec["kpis"]]
    assert data["data_as_of_text"] == "06:00 ngày 29/09/2026"


def test_dashboard_follows_release_rule_and_requested_day(fleet):
    """Chỉ snapshot ts ≤ sim_now: trước 06:00 → snapshot hôm trước (ghi chú); ngày sau sim_now → kẹp về ngày mới nhất;
    ngày cũ thiếu vài ngày đầu xu hướng → điểm thiếu là null; không có snapshot nào → no_data."""
    built, server = fleet
    set_clock(built["admin_url"], mode="frozen", at="2026-09-29 05:30+07")
    early = call(server, "fleet_get_dashboard")
    meta = early.structured_content
    assert meta["snapshot"] == BEFORE and any("chưa có tại sim_now" in note for note in meta["limitations"])
    assert json.loads(early.content[0].text)["data_as_of"] == BEFORE
    set_clock(built["admin_url"], mode="frozen", at=FROZEN)
    assert call(server, "fleet_get_dashboard", ngay="2026-10-05").structured_content["snapshot"] == MOMENT
    old = call(server, "fleet_get_dashboard", ngay="2026-09-22")
    spec = json.loads(old.content[0].text)
    assert old.structured_content["snapshot"] == "2026-09-22T06:00:00+07:00"
    trend = spec["charts"][0]
    assert trend["labels"][0] == "16/09" and trend["series"][0]["values"][:5] == [None] * 5  # slice bắt đầu 21/09
    assert trend["series"][0]["values"][-1] == old.structured_content["toan_doi"]["ty_le_san_sang"]
    missing = call(server, "fleet_get_dashboard", ngay="2026-08-01")
    assert missing.is_error and remote_error_code(missing) == "no_data"


@pytest.mark.parametrize(("tool", "domain", "other"), [
    ("fleet_get_readiness", "tinh_trang_xe", "ha_tang_sac"),
    ("fleet_list_unready_vehicles", "tinh_trang_xe", "nhu_cau_khu_vuc"),
    ("fleet_get_station_metrics", "ha_tang_sac", "tinh_trang_xe"),
    ("fleet_get_demand_fulfillment", "nhu_cau_khu_vuc", "kpi"),
    ("fleet_get_dashboard", "kpi", "tinh_trang_xe"),
])
def test_metric_tools_read_only_their_domain_role(fleet, tool, domain, other):
    """Tool chỉ số kết nối bằng role của miền mình: đặt URL role miền khác vào miền đó → PostgreSQL từ chối."""
    built, _ = fleet
    db = server_module.Database({domain: built["urls"][other]})
    with pytest.raises(server_module.ToolError) as error:
        getattr(server_module, tool)(db)
    assert error.value.code == "permission_denied"
    # Đúng role thì chạy được.
    assert getattr(server_module, tool)(server_module.Database({domain: built["urls"][domain]})).payload["domain"] == domain
