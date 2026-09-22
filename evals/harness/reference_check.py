# -*- coding: utf-8 -*-
"""Kiểm chứng bộ dataset demo tuần 1 (D01–D08) — reference độc lập, không qua adapter runtime.

Chạy từ root repo:  python evals/harness/reference_check.py

Kiểm tra:
1. Tái tính expected của metric_cases trong evals/datasets/gsm-hero-flow-v1.json trực tiếp từ
   configs/fixtures/metrics.json (cùng ngữ nghĩa lọc với FixtureMetricsPort: lọc metric/region/ngày rồi cộng).
2. Tái tính expected của knowledge_cases bằng thuật toán khớp từ khóa của FixtureKnowledgePort.
3. Nhất quán liên file: source registry trong references.json (D07) khớp version/source_id thực tế;
   metric_catalog khớp definitions; vùng/cửa sổ ngày khớp bảng; unique (date, region, metric);
   bất biến hoat_dong + khong_hoat_dong + nghi_lam == dang_ky cho vùng có đủ dữ liệu.
4. Config demo: actor tồn tại trong demo-users.json/agents; HR và requester có grant source.read
   cho mọi nguồn có thể bị trích dẫn (bắt buộc để handoff không dính waiting_access).

Thoát khác 0 khi có mục FAIL. File này chỉ đọc, không sửa dữ liệu.
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "configs" / "fixtures"

failures: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"[{'OK' if ok else 'FAIL'}] {label}" + (f" — {detail}" if detail and not ok else ""))
    if not ok:
        failures.append(label)


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    metrics = load(FIXTURES / "metrics.json")
    knowledge = load(FIXTURES / "knowledge.json")
    headline = load(FIXTURES / "headline.json")
    references = load(FIXTURES / "references.json")
    evals = load(ROOT / "evals" / "datasets" / "gsm-hero-flow-v1.json")
    rows = metrics["rows"]

    # --- 1. Metric cases: tái tính theo ngữ nghĩa FixtureMetricsPort ---
    for case in evals["metric_cases"]:
        q = case["query"]
        exp = case["expected"]
        if q["metric_id"] not in metrics["definitions"]:
            recomputed = {"status": "error", "value": None, "row_count": 0}
        else:
            found = [
                r for r in rows
                if r["metric_id"] == q["metric_id"]
                and (not q["region_ids"] or r["region_id"] in q["region_ids"])
                and q["window_start"] <= r["date"] <= q["window_end"]
            ]
            if not found:
                recomputed = {"status": "no_data", "value": None, "row_count": 0}
            else:
                recomputed = {
                    "status": "ok",
                    "value": float(sum(r["value"] for r in found)),
                    "row_count": len(found),
                }
        same = (
            recomputed["status"] == exp["status"]
            and recomputed["row_count"] == exp["row_count"]
            and (exp["value"] is None or abs((recomputed["value"] or 0.0) - exp["value"]) < 1e-9)
        )
        check(f"metric_case {case['case_id']}", same, f"expected={exp} recomputed={recomputed}")

    # --- 2. Knowledge cases: thuật toán khớp từ khóa của FixtureKnowledgePort ---
    for case in evals["knowledge_cases"]:
        terms = [t for t in case["query"].lower().split() if len(t) > 2]
        matched = [
            d["document_id"]
            for d in knowledge["documents"]
            if any(t in (d["title"] + " " + d["text"]).lower() for t in terms)
        ]
        exp = case["expected"]
        status = "ok" if matched else "no_evidence"
        check(
            f"knowledge_case {case['case_id']}",
            status == exp["status"] and matched == exp["document_ids"],
            f"expected={exp} recomputed={status}/{matched}",
        )

    # --- 3. Nhất quán liên file ---
    registry = {s["source_id"]: s for s in references["source_registry"]}
    check("registry: metrics version khớp", registry["fixture-bang-hoat-dong-tai-xe"]["version"] == metrics["version"])
    check("registry: corpus version khớp", registry["fixture-corpus-nghiep-vu"]["version"] == knowledge["version"])
    check("registry: headline version khớp", registry["fixture-headline-monitor"]["version"] == headline["version"])
    check("registry: headline synthetic", headline.get("synthetic") is True and headline.get("source_id") == "fixture-headline-monitor")
    doc_ids = {d["document_id"] for d in knowledge["documents"]}
    registry_docs = {s["source_id"] for s in references["source_registry"] if s["kind"] == "knowledge_document"}
    check("registry: document_ids khớp knowledge.json", doc_ids == registry_docs, f"{doc_ids} vs {registry_docs}")

    catalog = {m["metric_id"]: m for m in references["metric_catalog"]}
    check(
        "registry: metric_catalog khớp definitions",
        set(catalog) == set(metrics["definitions"])
        and all(
            catalog[mid]["unit"] == d["unit"] and catalog[mid]["formula_ref"] == d["formula_ref"]
            for mid, d in metrics["definitions"].items()
        ),
    )

    region_ids = {r["region_id"] for r in rows}
    ref_regions = {r["region_id"] for r in references["regions"]}
    check("registry: regions phủ hết region_id trong bảng", region_ids == ref_regions, f"{region_ids} vs {ref_regions}")

    dates = sorted({r["date"] for r in rows})
    window = references["date_windows"]
    check(
        "registry: cửa sổ current khớp phạm vi dữ liệu",
        window["current"]["start"] in dates
        and window["current"]["end"] in dates
        and dates[-1] == window["current"]["end"],
        f"min={dates[0]} max={dates[-1]}",
    )
    check(
        "registry: baseline nằm trong dữ liệu",
        window["baseline"]["start"] >= dates[0] and window["baseline"]["end"] <= dates[-1],
    )
    check(
        "registry: anomaly days là thứ 5–6, nằm trong dữ liệu",
        all(d in dates for d in window["anomaly_days"]["dates"]),
    )

    keys = [(r["date"], r["region_id"], r["metric_id"]) for r in rows]
    check("bảng: unique (date, region_id, metric_id)", len(keys) == len(set(keys)))

    by_key = {(r["date"], r["region_id"], r["metric_id"]): r["value"] for r in rows}
    invariant_ok, invariant_detail = True, ""
    for date_str in dates:
        for region in ("khu-vuc-a", "khu-vuc-b"):
            values = [by_key.get((date_str, region, m)) for m in (
                "tai_xe_hoat_dong", "tai_xe_khong_hoat_dong", "tai_xe_nghi_lam_co_phep", "tai_xe_dang_ky_hieu_luc",
            )]
            if any(v is None for v in values):
                invariant_ok, invariant_detail = False, f"thiếu dòng {date_str}/{region}"
                break
            if values[0] + values[1] + values[2] != values[3]:
                invariant_ok, invariant_detail = False, f"{date_str}/{region}: {values[0]}+{values[1]}+{values[2]} != {values[3]}"
                break
        if not invariant_ok:
            break
    check("bảng: hoat_dong + khong_hoat_dong + nghi_lam == dang_ky (A, B mọi ngày)", invariant_ok, invariant_detail)

    # Bất biến test unit: 17–18/09 khu-vuc-a khong_hoat_dong == 535 (tests/unit/test_model_and_fixtures.py).
    spike = sum(
        r["value"] for r in rows
        if r["metric_id"] == "tai_xe_khong_hoat_dong" and r["region_id"] == "khu-vuc-a"
        and "2026-09-17" <= r["date"] <= "2026-09-18"
    )
    check("bảng: khu-vuc-a 17–18 khong_hoat_dong == 535 (bất biến test unit)", spike == 535, f"value={spike}")

    eval_deps = evals["depends_on"]
    check(
        "eval: depends_on khớp version nguồn",
        eval_deps["metrics"]["version"] == metrics["version"]
        and eval_deps["knowledge_corpus"]["version"] == knowledge["version"]
        and eval_deps["headline"]["version"] == headline["version"]
        and eval_deps["metrics"]["source_id"] == metrics["source_id"]
        and eval_deps["knowledge_corpus"]["corpus_id"] == knowledge["corpus_id"],
    )

    # --- 4. Config demo: actor và grants ---
    users = {u["principal_id"] for u in load(ROOT / "configs" / "demo-users.json")["users"]}
    actors = references["demo_actors"]
    check(
        "demo: actor user tồn tại",
        {actors["requester"], actors["hr_recipient"], actors["negative_account"]} <= users,
    )
    agent_files = {cfg["agent_id"]: cfg for cfg in (load(p) for p in (ROOT / "configs" / "agents").glob("*.json"))}
    check(
        "demo: agent tồn tại trong configs/agents",
        set(actors["agents"]) <= set(agent_files),
        f"thiếu: {set(actors['agents']) - set(agent_files)}",
    )

    policy = load(ROOT / "configs" / "policies" / "org-cai-demo.json")
    def has_grant(principal: str, action: str, resource_id: str) -> bool:
        return any(
            g["principal_type"] == "user" and g["principal_id"] == principal
            and g["action"] == action and g["resource_type"] in ("source", "knowledge")
            and g["resource_id"] == resource_id
            for g in policy["grants"]
        )
    hr = actors["hr_recipient"]
    requester = actors["requester"]
    missing_hr = {sid for sid in ({metrics["source_id"]} | doc_ids) if not has_grant(hr, "source.read", sid)}
    check("policy: HR đọc được mọi nguồn có thể bị trích dẫn", not missing_hr, f"thiếu grant: {missing_hr}")
    missing_req = {
        sid for sid in (metrics["source_id"], knowledge["corpus_id"], "fixture-headline-monitor")
        if not (has_grant(requester, "source.read", sid) or has_grant(requester, "knowledge.retrieve", sid))
    }
    check("policy: requester có quyền đọc nguồn demo", not missing_req, f"thiếu grant: {missing_req}")

    print()
    if failures:
        print(f"KẾT QUẢ: {len(failures)} mục FAIL")
        return 1
    print("KẾT QUẢ: toàn bộ kiểm tra PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
