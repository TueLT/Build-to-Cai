"""MCP server fleet cho Template Green SM Fleet Intelligence (spec v3 §3): 9 tool tất định, chỉ đọc, Streamable HTTP.

Tool (mỗi agent chỉ được bind tool của mình trong Template):

| Agent | Tool |
| --- | --- |
| A05 NOTI_BOT | `evaluate_alert_rules` |
| A02 TINH_TRANG_XE | `get_vehicle_snapshot`, `get_maintenance_snapshot`, `validate_plan_vehicle` |
| A03 HA_TANG_SAC | `get_charging_snapshot`, `validate_plan_charging` |
| A04 NHU_CAU_KHU_VUC | `get_regional_demand`, `validate_plan_demand` |
| A01 QUAN_LY_DOI_XE | `run_scenario` |

- Không LLM, không ghi dữ liệu; cùng input + cùng dữ liệu → cùng output. Mọi tool khai `readOnlyHint: true`.
- `inputSchema` phẳng, chỉ scalar, không `default` (tập con cAI nhận, `domain.payload_schema`): tham số tùy chọn chỉ
  không nằm trong `required`. Danh sách (phương án, plan_part) truyền dạng chuỗi JSON.
- Kết quả là MỘT JSON contract ≤ 7.500 ký tự (dưới trần 8.000 của cAI). Lỗi nghiệp vụ trong payload (`status`,
  `errors`); không đọc được dữ liệu → contract `status: FAILED`, `errors[0].code = data_unavailable`.
- Nguồn dữ liệu `CAI_FLEET_DATA_SOURCE` (hoặc `--source`), mặc định `sync`:
  - `sync`: thư mục `CAI_FLEET_DATA_DIR` (mặc định `.local/fleet_data`, do `npm run fleet:sync` tải), thiếu thì dùng
    bản seed đóng băng `fixtures/seed` (in ra stderr nguồn đã dùng). Nạp lại khi file đổi.
  - `seed`: luôn dùng bản seed đóng băng.
  - `drive`: đọc thẳng thư mục Drive `CAI_FLEET_DRIVE_FOLDER_ID` (link-share, chỉ cho mock data), cache
    `CAI_FLEET_DRIVE_CACHE_SECONDS` giây — xem `drive_source.py`.
  `--data-dir` luôn chọn `sync` với thư mục đó.
- Xác thực: mọi request phải có `Authorization: Bearer <CAI_FLEET_MCP_SHARED_TOKEN>` (cùng giá trị với `auth_ref` của
  mục `fleet` trong danh mục connector); thiếu/sai → 401. Chỉ lắng nghe loopback.
- Nhật ký gọi tool cho quan sát (`observe.py`): JSONL ở `CAI_FLEET_CALL_LOG` (mặc định
  `.local/observations/fleet_calls.jsonl`, gitignored; đặt `off` để tắt): thời điểm, tool, args, status,
  quality_flag, số ký tự, truncated, thời lượng. Không ghi nội dung trả về.

Chạy: `npm run mcp:fleet` (= `uv run --directory backend python ../tools/mcp_fleet/server.py --port 8767`),
endpoint `http://127.0.0.1:8767/mcp`. Test gọi `start_in_thread()` / `stop()`.
"""

import argparse
import hmac
import json
import os
import sys
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any

import uvicorn
from mcp.server.mcpserver import Context, MCPServer
from mcp.types import CallToolResult, TextContent, ToolAnnotations
from pydantic import Field
from starlette.responses import JSONResponse

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fleet_scenario  # noqa: E402 — module cùng thư mục
import fleet_tools  # noqa: E402
from drive_source import DriveDatasetProvider  # noqa: E402
from fleet_contracts import envelope, finalize  # noqa: E402
from fleet_data import FIXTURE_DIR, REPO_ROOT, DataError, DatasetProvider  # noqa: E402
from fleet_rules import VEHICLE_RULE_VERSION  # noqa: E402

MCP_PATH = "/mcp"
DEFAULT_PORT = 8767
SHARED_TOKEN_ENV = "CAI_FLEET_MCP_SHARED_TOKEN"
CALL_LOG_ENV = "CAI_FLEET_CALL_LOG"
DEFAULT_CALL_LOG = REPO_ROOT / ".local" / "observations" / "fleet_calls.jsonl"
SOURCE_ENV = "CAI_FLEET_DATA_SOURCE"
SOURCES = ("sync", "seed", "drive")
DEFAULT_SOURCE = "sync"
# Contract + rule_version của từng tool, dùng khi không đọc được dữ liệu (status FAILED).
CONTRACTS = {
    "evaluate_alert_rules": ("AlertEvaluation", fleet_tools.ALERT_RULE_VERSION),
    "get_vehicle_snapshot": ("VehicleSnapshot", VEHICLE_RULE_VERSION),
    "get_charging_snapshot": ("ChargingSnapshot", fleet_tools.CHARGING_RULE_VERSION),
    "get_regional_demand": ("RegionalDemand", fleet_tools.DEMAND_RULE_VERSION),
    "get_maintenance_snapshot": ("MaintenanceSnapshot", fleet_tools.MAINTENANCE_RULE_VERSION),
    "run_scenario": ("ScenarioComparison", fleet_scenario.SCENARIO_RULE_VERSION),
    "validate_plan_vehicle": ("PlanValidationResult", fleet_scenario.VEHICLE_VALIDATION_VERSION),
    "validate_plan_charging": ("PlanValidationResult", fleet_scenario.CHARGING_VALIDATION_VERSION),
    "validate_plan_demand": ("PlanValidationResult", fleet_scenario.DEMAND_VALIDATION_VERSION),
}
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)

Str = Annotated[str, Field(max_length=200)]


class CallLog:
    def __init__(self, path: Path | None) -> None:
        self.path = path
        self._lock = threading.Lock()

    def write(self, record: dict[str, Any]) -> None:
        if self.path is None:
            return
        line = json.dumps(record, ensure_ascii=False)
        with self._lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("a", encoding="utf-8") as handle:
                handle.write(line + "\n")


def call_log_from_env() -> CallLog:
    raw = os.environ.get(CALL_LOG_ENV, "").strip()
    if raw.lower() in {"off", "0", "false", "none"}:
        return CallLog(None)
    path = Path(raw) if raw else DEFAULT_CALL_LOG
    return CallLog(path if path.is_absolute() else REPO_ROOT / path)


def make_provider(data_dir: str | Path | None = None, source: str | None = None):
    """Provider theo nguồn: `data_dir` tường minh → sync; không thì `source` > `CAI_FLEET_DATA_SOURCE` > sync."""
    if data_dir:
        return DatasetProvider(data_dir)
    chosen = (source or os.environ.get(SOURCE_ENV, "").strip() or DEFAULT_SOURCE).lower()
    if chosen == "sync":
        return DatasetProvider()
    if chosen == "seed":
        return DatasetProvider(FIXTURE_DIR)
    if chosen == "drive":
        return DriveDatasetProvider()
    raise ValueError(f"{SOURCE_ENV} phải là một trong {', '.join(SOURCES)}, nhận {chosen!r}")


def data_unavailable(tool: str, message: str) -> str:
    """Contract status FAILED khi không đọc được dữ liệu (lỗi dữ liệu, không phải lỗi input)."""
    contract, rule_version = CONTRACTS[tool]
    payload = envelope(contract, status="FAILED", data_as_of=None, quality_flag="partial_missing",
                       rule_version=rule_version, dataset=None,
                       errors=[{"code": "data_unavailable", "message": message}],
                       limitations=["Không có dữ liệu để tính; không suy đoán số liệu"])
    return finalize(payload)


def build_server(provider, log: CallLog | None = None) -> MCPServer:
    server = MCPServer(name="cai-fleet-green-sm", version="1.0.0", log_level="WARNING")
    log = log or CallLog(None)

    def run(tool: str, ctx: Context | None, args: dict[str, Any], fn) -> CallToolResult:
        started = time.perf_counter()
        headers = (ctx.headers or {}) if ctx is not None else {}
        record: dict[str, Any] = {"ts": datetime.now(UTC).isoformat(timespec="milliseconds"), "tool": tool, "args": args,
                                  "org": headers.get("x-cai-org-id")}
        try:
            dataset = provider.get()  # một Dataset cố định cho cả lượt gọi
            text = fn(dataset)
        except DataError as error:
            text = data_unavailable(tool, str(error))
            record["error"] = "data_unavailable"
        payload = json.loads(text)
        record.update(status=payload.get("status"), quality_flag=payload.get("quality_flag"), chars=len(text),
                      truncated=payload.get("truncated"), dataset=payload.get("dataset"), duration_ms=_ms(started))
        log.write(record)
        return CallToolResult(content=[TextContent(type="text", text=text)])

    @server.tool(description=(
        "A05 NOTI_BOT. Đánh giá tất định các quy tắc cảnh báo (noti_bot/quy_tac_canh_bao) trên bảng KPI chung "
        "00_shared/kpi_snapshot tại một mốc đầu ca. Trả AlertEvaluation: alerts[] (rule_id, scope, kpi, value, threshold, "
        "severity, role_nhan), suppressed[] (bị chặn do cooldown), not_evaluated[] (thiếu dữ liệu), snapshots_available."),
        annotations=READ_ONLY)
    def evaluate_alert_rules(
        kpi_snapshot_ts: Annotated[str, Field(max_length=40, description=(
            "Mốc kpi_snapshot, ISO giờ VN (ví dụ 2026-12-28T06:00) hoặc 'latest' cho mốc mới nhất"))],
        ctx: Context,
    ) -> CallToolResult:
        return run("evaluate_alert_rules", ctx, {"kpi_snapshot_ts": kpi_snapshot_ts},
                   lambda ds: fleet_tools.evaluate_alert_rules(ds, kpi_snapshot_ts))

    @server.tool(description=(
        "A02 TINH_TRANG_XE. Ảnh chụp tình trạng xe tại một thời điểm: mỗi xe đúng một trạng thái theo thứ tự ưu tiên "
        "(ngừng khai thác > khóa pháp lý > sửa chữa > bảo dưỡng > chờ sạc > đang sạc > điều chuyển > sẵn sàng/đang chạy). "
        "Trả VehicleSnapshot: counts_by_state, readiness_ratio (tử số, mẫu số), cause_breakdown (tổng 100%), by_diem, "
        "soc_buckets, legal_locks, highlights (tối đa top_n xe). Dữ liệu cũ/mất kết nối → CHUA_RO, không tính sẵn sàng."),
        annotations=READ_ONLY)
    def get_vehicle_snapshot(
        scope: Annotated[str, Field(max_length=100, description="ALL, mã khu vực (KV01..) hoặc mã điểm (D01..), "
                                                                "nhiều mục cách nhau dấu phẩy")],
        ctx: Context,
        at: Annotated[str, Field(max_length=40, description="Thời điểm ISO giờ VN, ví dụ 2026-12-28T06:00; bỏ trống = "
                                                            "mốc dữ liệu mới nhất")] = "",
        filter: Annotated[str, Field(max_length=120, description=(  # noqa: A002
            "Tùy chọn: chua_san_sang | trang_thai=SUA_CHUA | soc_duoi=30 | vehicle_id=V001,V002 | loai_xe=taxi"))] = "",
        top_n: Annotated[int, Field(ge=1, le=25, description="Số xe nổi bật tối đa (mặc định 10)")] = 10,
    ) -> CallToolResult:
        return run("get_vehicle_snapshot", ctx, {"scope": scope, "at": at, "filter": filter, "top_n": top_n},
                   lambda ds: fleet_tools.get_vehicle_snapshot(ds, scope, at, filter, top_n))

    @server.tool(description=(
        "A03 HA_TANG_SAC. Phía cung của hạ tầng sạc theo trạm trong một khung giờ: ports_total/active/down, công suất, "
        "occupancy_by_hour, wait_stats (trung bình, P90), overstay_stats, bottleneck_hours. Không có SoC, không danh "
        "sách xe."), annotations=READ_ONLY)
    def get_charging_snapshot(
        stations: Annotated[str, Field(max_length=100, description="ALL, mã trạm (ST01..), hoặc mã khu vực/điểm để lấy "
                                                                   "các trạm của khu vực đó")],
        ctx: Context,
        window: Annotated[str, Field(max_length=60, description=(
            "YYYY-MM-DD | YYYY-MM-DD/YYYY-MM-DD | YYYY-MM-DDTHH:MM/YYYY-MM-DDTHH:MM | 'YYYY-MM-DD sang|chieu|dem'; bỏ trống "
            "= ngày dữ liệu mới nhất"))] = "",
    ) -> CallToolResult:
        return run("get_charging_snapshot", ctx, {"stations": stations, "window": window},
                   lambda ds: fleet_tools.get_charging_snapshot(ds, stations, window))

    @server.tool(description=(
        "A04 NHU_CAU_KHU_VUC. Cung–cầu đã tổng hợp theo điểm × ca: factors_applied (hệ số ngày/giờ), required_vehicles "
        "(số xe cần sau hệ số và tối thiểu), driver_supply (tài xế đăng ký/thực tế), failed_requests (theo giờ, kèm dự "
        "báo đã áp hệ số), fulfillment_ratio (tử số, mẫu số), uncertainty."), annotations=READ_ONLY)
    def get_regional_demand(
        areas: Annotated[str, Field(max_length=100, description="ALL, mã khu vực hoặc mã điểm, cách nhau dấu phẩy")],
        window: Annotated[str, Field(max_length=60, description=(
            "YYYY-MM-DD | YYYY-MM-DD/YYYY-MM-DD | 'YYYY-MM-DD sang|chieu|dem' | YYYY-MM-DDTHH:MM/YYYY-MM-DDTHH:MM"))],
        ctx: Context,
        day_type: Annotated[str, Field(max_length=20, description=(
            "Tùy chọn: thuong | cuoi_tuan | le | su_kien để giả định loại ngày; bỏ trống = theo calendar"))] = "",
    ) -> CallToolResult:
        return run("get_regional_demand", ctx, {"areas": areas, "window": window, "day_type": day_type},
                   lambda ds: fleet_tools.get_regional_demand(ds, areas, window, day_type))

    @server.tool(description=(
        "A02 TINH_TRANG_XE. Bảo dưỡng/sửa chữa/pháp lý trong một khung ngày: due_count, due_highlights (hạng mục, cơ sở "
        "km/tháng/nội bộ, ngày đến hạn ước tính), in_workshop, parts_wait (theo mã phụ tùng: số xe, tồn kho, lead time), "
        "workshop_capacity_by_day, legal_expiring, deferrable (max_defer_days)."), annotations=READ_ONLY)
    def get_maintenance_snapshot(
        scope: Annotated[str, Field(max_length=100, description="ALL, mã khu vực hoặc mã điểm")],
        ctx: Context,
        window: Annotated[str, Field(max_length=60, description=(
            "YYYY-MM-DD/YYYY-MM-DD (gồm hai đầu); bỏ trống = 7 ngày từ ngày dữ liệu mới nhất"))] = "",
        filter: Annotated[str, Field(max_length=120, description=(  # noqa: A002
            "Tùy chọn: vehicle_id=V001,V002 | xuong_id=X01 | loai=km|thang|noi_bo | loai_xe=taxi"))] = "",
        top_n: Annotated[int, Field(ge=1, le=25, description="Số xe đến hạn tối đa trong danh sách (mặc định 10)")] = 10,
    ) -> CallToolResult:
        return run("get_maintenance_snapshot", ctx, {"scope": scope, "window": window, "filter": filter, "top_n": top_n},
                   lambda ds: fleet_tools.get_maintenance_snapshot(ds, scope, window, filter, top_n))

    @server.tool(description=(
        "A01 QUAN_LY_DOI_XE. Mô phỏng tất định và so sánh các phương án. Chỉ truyền phương án; tool tự đọc dữ liệu "
        "mock theo scope và time_window (input chứa số liệu/trường lạ bị từ chối). Trả ScenarioComparison: baseline, "
        "theo từng phương án thiếu xe theo điểm×ca, hàng chờ sạc dự báo, quá tải xưởng, vi phạm ràng buộc cứng, điểm, "
        "hạng; recommended_option; so_vong_dieu_chinh_toi_da."), annotations=READ_ONLY)
    def run_scenario(
        scenario_id: Annotated[str, Field(min_length=1, max_length=60, description="Mã kịch bản do A01 đặt")],
        plan_version: Annotated[int, Field(ge=1, le=99, description="Phiên bản phương án (tăng mỗi vòng điều chỉnh)")],
        scope: Annotated[str, Field(max_length=100, description="ALL, mã khu vực hoặc mã điểm")],
        time_window: Annotated[str, Field(max_length=40, description="YYYY-MM-DD/YYYY-MM-DD, tối đa 14 ngày")],
        options: Annotated[str, Field(min_length=2, max_length=6000, description=(
            'Chuỗi JSON: danh sách tối đa 4 phương án [{"option_id":"A","ten":"...","actions":[{"vehicle_id":"V001",'
            '"action":"bao_duong|dang_kiem|dieu_chuyen","ngay":"YYYY-MM-DD","xuong_id":"X01" hoặc "diem_id":"D01"}]}]. '
            "Không kèm số liệu nghiệp vụ"))],
        ctx: Context,
        sim_params_version: Annotated[str, Field(max_length=20, description="Tùy chọn: phiên bản tham số mô phỏng "
                                                                            "mong đợi")] = "",
    ) -> CallToolResult:
        args = {"scenario_id": scenario_id, "plan_version": plan_version, "scope": scope, "time_window": time_window,
                "options": options, "sim_params_version": sim_params_version}
        return run("run_scenario", ctx, args, lambda ds: fleet_scenario.run_scenario(
            ds, scenario_id, plan_version, scope, time_window, options, sim_params_version))

    plan_id_field = Annotated[str, Field(min_length=1, max_length=60, description="Mã phương án (plan_id) của A01")]
    version_field = Annotated[int, Field(ge=1, le=99, description="Phiên bản phương án")]

    @server.tool(description=(
        "A02 TINH_TRANG_XE. Vòng xác nhận: kiểm phần phương án về xe (xe đang ở xưởng, suất xưởng theo ngày, hạn bảo "
        "dưỡng km/tháng, hạn đăng kiểm). Trả PlanValidationResult: verdict OK | OK_WITH_NOTE | VETO, reasons."),
        annotations=READ_ONLY)
    def validate_plan_vehicle(
        plan_id: plan_id_field, version: version_field,
        plan_part: Annotated[str, Field(min_length=2, max_length=6000, description=(
            'Chuỗi JSON danh sách hành động [{"vehicle_id":"V001","action":"bao_duong|dang_kiem|dieu_chuyen",'
            '"ngay":"YYYY-MM-DD","xuong_id":"X01"}]'))],
        ctx: Context,
    ) -> CallToolResult:
        return run("validate_plan_vehicle", ctx, {"plan_id": plan_id, "version": version, "plan_part": plan_part},
                   lambda ds: fleet_scenario.validate_plan_vehicle(ds, plan_id, version, plan_part))

    @server.tool(description=(
        "A03 HA_TANG_SAC. Vòng xác nhận: kiểm tải sạc thêm theo trạm/khu vực × ngày × ca (giờ mở cửa, cổng lỗi, lịch sử "
        "nghẽn). Không nhận danh sách xe hay SoC. Trả PlanValidationResult."), annotations=READ_ONLY)
    def validate_plan_charging(
        plan_id: plan_id_field, version: version_field,
        plan_part: Annotated[str, Field(min_length=2, max_length=6000, description=(
            'Chuỗi JSON [{"station_id":"ST02" hoặc "khu_vuc_id":"KV03","ngay":"YYYY-MM-DD","ca":"sang|chieu|dem",'
            '"so_xe_sac_them":2}]'))],
        ctx: Context,
    ) -> CallToolResult:
        return run("validate_plan_charging", ctx, {"plan_id": plan_id, "version": version, "plan_part": plan_part},
                   lambda ds: fleet_scenario.validate_plan_charging(ds, plan_id, version, plan_part))

    @server.tool(description=(
        "A04 NHU_CAU_KHU_VUC. Vòng xác nhận: kiểm việc rút xe theo điểm × ngày × ca với số xe cần (sau hệ số) và tối "
        "thiểu của kế hoạch phân bổ. Trả PlanValidationResult."), annotations=READ_ONLY)
    def validate_plan_demand(
        plan_id: plan_id_field, version: version_field,
        plan_part: Annotated[str, Field(min_length=2, max_length=6000, description=(
            'Chuỗi JSON [{"diem_id":"D01","ngay":"YYYY-MM-DD","ca":"sang|chieu|dem","loai_xe":"taxi","so_xe_rut":1,'
            '"so_xe_con_lai":3}]'))],
        ctx: Context,
    ) -> CallToolResult:
        return run("validate_plan_demand", ctx, {"plan_id": plan_id, "version": version, "plan_part": plan_part},
                   lambda ds: fleet_scenario.validate_plan_demand(ds, plan_id, version, plan_part))

    _flatten_schemas(server)
    return server


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _flatten_schemas(server: MCPServer) -> None:
    """Bỏ `default` khỏi inputSchema (cAI chỉ nhận tập con không `default`); tham số tùy chọn vẫn không bắt buộc."""
    for tool in server._tool_manager.list_tools():  # noqa: SLF001 — SDK không có API công khai để sửa schema
        for spec in tool.parameters.get("properties", {}).values():
            spec.pop("default", None)


class BearerGuard:
    """ASGI: mọi request HTTP phải mang đúng bearer token chia sẻ (so sánh hằng thời gian)."""

    def __init__(self, app: Any, token: str) -> None:
        if not token:
            raise ValueError("thiếu token chia sẻ")
        self.app = app
        self._expected = f"Bearer {token}".encode("utf-8")

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = dict(scope.get("headers") or [])
        if not hmac.compare_digest(headers.get(b"authorization", b""), self._expected):
            await JSONResponse({"error": {"code": "unauthorized", "message": "thiếu hoặc sai bearer token"}},
                               status_code=401, headers={"WWW-Authenticate": "Bearer"})(scope, receive, send)
            return
        await self.app(scope, receive, send)


def build_app(provider, token: str, log: CallLog | None = None):
    # Stateless + JSON response như các MCP server khác trong repo: mỗi request độc lập, kết quả tất định.
    app = build_server(provider, log).streamable_http_app(streamable_http_path=MCP_PATH, stateless_http=True,
                                                          json_response=True, host="127.0.0.1")
    return BearerGuard(app, token)


class FleetServer:
    """Chạy server trong thread (test); `url` là endpoint MCP. `provider` > `data_dir` > nguồn theo env/mặc định."""

    def __init__(self, port: int = 0, *, token: str | None = None, data_dir: str | Path | None = None,
                 call_log: Path | None = None, provider: Any = None) -> None:
        self.token = token or os.environ.get(SHARED_TOKEN_ENV, "").strip()
        if not self.token:
            raise RuntimeError(f"cần token chia sẻ ({SHARED_TOKEN_ENV})")
        self.provider = provider or make_provider(data_dir)
        app = build_app(self.provider, self.token, CallLog(call_log))
        self._server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning",
                                                     lifespan="on"))
        self._thread: threading.Thread | None = None

    @property
    def port(self) -> int:
        return self._server.servers[0].sockets[0].getsockname()[1]

    @property
    def origin(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def url(self) -> str:
        return f"{self.origin}{MCP_PATH}"

    def start(self, timeout: float = 15.0) -> "FleetServer":
        self._thread = threading.Thread(target=self._server.run, name="mcp-fleet", daemon=True)
        self._thread.start()
        deadline = time.monotonic() + timeout
        while not self._server.started:
            if time.monotonic() > deadline or not self._thread.is_alive():
                raise RuntimeError("MCP server fleet không khởi động được")
            time.sleep(0.02)
        return self

    def stop(self) -> None:
        self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=10)


def start_in_thread(port: int = 0, **kwargs: Any) -> FleetServer:
    return FleetServer(port, **kwargs).start()


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="MCP server fleet (Green SM, mock data, chỉ đọc) cho cAI")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--data-dir", help="thư mục dữ liệu (mặc định CAI_FLEET_DATA_DIR hoặc .local/fleet_data); "
                                           "chọn nguồn sync")
    parser.add_argument("--source", choices=SOURCES, help=f"nguồn dữ liệu (mặc định {SOURCE_ENV} hoặc {DEFAULT_SOURCE})")
    args = parser.parse_args()
    if args.host not in {"127.0.0.1", "localhost"}:
        raise SystemExit("Server chỉ lắng nghe trên loopback")
    token = os.environ.get(SHARED_TOKEN_ENV, "").strip()
    if not token:
        raise SystemExit(f"Thiếu {SHARED_TOKEN_ENV} (token chia sẻ với cAI; đặt cùng giá trị trong .env)")
    try:
        provider = make_provider(args.data_dir, args.source)
    except ValueError as error:
        raise SystemExit(f"[mcp-fleet] {error}") from None
    drive = isinstance(provider, DriveDatasetProvider)
    if drive:
        print(f"[mcp-fleet] nguồn drive: thư mục {provider.folder_id} (link-share, CHỈ cho mock data), cache "
              f"{provider.ttl:g} giây", file=sys.stderr)
    try:
        dataset = provider.get()
    except DataError as error:
        if not drive:
            raise SystemExit(f"[mcp-fleet] {error}") from None
        # Drive có thể tạm lỗi lúc khởi động: server vẫn chạy, tool trả FAILED tới khi đọc được.
        print(f"[mcp-fleet] cảnh báo: {error}", file=sys.stderr)
    else:
        for note in dataset.notes:
            print(f"[mcp-fleet] {note}", file=sys.stderr)
        print(f"[mcp-fleet] dữ liệu: {dataset.source} ({dataset.root}), version {dataset.version}", file=sys.stderr)
    if drive:
        # Làm mới nền: lượt gọi tool không chờ Drive (tải đủ ~9–17 giây, sát timeout gọi MCP của cAI).
        provider.start_background()
    log = call_log_from_env()
    if log.path:
        print(f"[mcp-fleet] nhật ký gọi tool: {log.path}", file=sys.stderr)
    uvicorn.run(build_app(provider, token, log), host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
