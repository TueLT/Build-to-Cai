"""Tích hợp SharePoint qua Microsoft Graph API (F22).

Bao gồm:
- SharePointClient: HTTP client tương tác Microsoft Graph API.
- SharePointMetricsPort: Triển khai MetricsPort để đọc chỉ số định lượng từ SharePoint.
"""

from integrations.sharepoint.client import DriveItemContent, ItemMetadata, SharePointClient
from integrations.sharepoint.metrics_port import SharePointMetricsPort

__all__ = [
    "DriveItemContent",
    "ItemMetadata",
    "SharePointClient",
    "SharePointMetricsPort",
]
