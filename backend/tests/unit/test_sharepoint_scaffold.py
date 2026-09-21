"""Kiểm thử scaffold cho SharePoint integration (F22)."""

from datetime import date
from unittest.mock import MagicMock
import pytest

from integrations.sharepoint.client import DriveItemContent, ItemMetadata, SharePointClient
from integrations.sharepoint.metrics_port import SharePointMetricsPort
from harness.runtime.types import MetricQuery


def test_sharepoint_client_auth_not_configured_raises():
    client = SharePointClient(tenant_id="test-tenant", client_id="test-client", client_secret=None)
    try:
        client._get_token()
        assert False, "Cần raise NotImplementedError khi thiếu secret"
    except NotImplementedError as err:
        assert "T05" in str(err)


def test_sharepoint_scaffold_never_sends_placeholder_token():
    client = SharePointClient("tenant", "client", "test-secret")
    with pytest.raises(NotImplementedError, match="token exchange"):
        client._get_token()


def test_sharepoint_metrics_port_access_check_denied():
    mock_client = MagicMock()
    port = SharePointMetricsPort(
        client=mock_client,
        site_id="test-site",
        drive_id="test-drive",
        file_path_map={"driver_inactive_count": "item_123"},
        definitions={"driver_inactive_count": {"unit": "tài xế", "formula_ref": "sum(count)"}},
        access_check=lambda scope, action, resource_type, resource_id: False,
    )
    query = MetricQuery(
        metric_id="driver_inactive_count",
        window_start=date(2026, 9, 15),
        window_end=date(2026, 9, 16),
        region_ids=["hanoi"],
    )
    res = port.read_metrics(query, scope_ref="scope_test")
    assert res.status == "denied"
    assert "không cho phép" in res.limitations[0]


def test_sharepoint_metrics_port_reads_csv():
    mock_client = MagicMock()
    csv_content = (
        "metric_id,date,region_id,value,row_id\n"
        "driver_inactive_count,2026-09-15,hanoi,15,row_1\n"
        "driver_inactive_count,2026-09-16,hanoi,25,row_2\n"
        "driver_inactive_count,2026-09-15,danang,5,row_3\n"
    ).encode("utf-8")

    meta = ItemMetadata(
        item_id="item_123",
        name="metrics.csv",
        size=len(csv_content),
        etag="v1",
        web_url="https://sharepoint.example.com",
        last_modified_at=date(2026, 9, 16),
    )
    mock_client.fetch_drive_item.return_value = DriveItemContent(
        metadata=meta,
        content=csv_content,
        sha256="hash123",
        version="v1",
    )

    port = SharePointMetricsPort(
        client=mock_client,
        site_id="test-site",
        drive_id="test-drive",
        file_path_map={"driver_inactive_count": "item_123"},
        definitions={"driver_inactive_count": {"unit": "tài xế", "formula_ref": "sum(count)", "baseline_value": 10}},
        access_check=lambda scope, action, resource_type, resource_id: True,
    )
    query = MetricQuery(
        metric_id="driver_inactive_count",
        window_start=date(2026, 9, 15),
        window_end=date(2026, 9, 16),
        region_ids=["hanoi"],
    )
    res = port.read_metrics(query, scope_ref="scope_test")
    assert res.status == "ok"
    assert res.value == 40.0
    assert res.baseline_value == 10.0
    assert res.delta == 30.0
    assert len(res.row_refs) == 2
