import json

from api import export_contracts


def test_committed_artifacts_match_schema_source():
    assert export_contracts.check() == []
    assert export_contracts.main(["--check"]) == 0


def test_output_is_deterministic():
    assert export_contracts.build_artifacts() == export_contracts.build_artifacts()


def test_artifacts_sorted_with_trailing_newline():
    for content in export_contracts.build_artifacts().values():
        assert content.endswith("}\n")
        document = json.loads(content)
        assert content == json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def test_check_passes_right_after_write_and_detects_drift(tmp_path):
    written = export_contracts.write(tmp_path)
    assert "contracts/openapi.json" in written
    assert "contracts/events/run.status_changed.schema.json" in written
    assert export_contracts.check(tmp_path) == []

    openapi = tmp_path / "contracts" / "openapi.json"
    openapi.write_text(openapi.read_text(encoding="utf-8") + " ", encoding="utf-8")
    stale = tmp_path / "contracts" / "events" / "gone.schema.json"
    stale.write_text("{}\n", encoding="utf-8")
    assert export_contracts.check(tmp_path) == [
        "contracts/events/gone.schema.json",
        "contracts/openapi.json",
    ]

    export_contracts.write(tmp_path)
    assert not stale.exists()
    assert export_contracts.check(tmp_path) == []
