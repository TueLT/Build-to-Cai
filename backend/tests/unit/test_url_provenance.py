"""URL đã thấy hay chưa (Spec 111 §6): dạng tương đương không thêm dữ liệu thì tính, URL có thêm dữ liệu thì không."""

import pytest

from harness.runtime.url_provenance import read_texts, url_seen
from integrations.mcp_directory import DirectoryEntry

pytestmark = pytest.mark.goal("B2")

PAGE = "https://shop.example.com/gia/ca-phe?size=l"


@pytest.mark.parametrize("url", [
    PAGE, f"{PAGE}#review", "https://www.shop.example.com/gia/ca-phe?size=l", "http://shop.example.com/gia/ca-phe?size=l",
    "https://shop.example.com/gia/",  # cắt bớt URL đã thấy
])
def test_forms_of_a_seen_url_count(url):
    assert url_seen(url, [f"Xem giúp {PAGE} nhé"])


def test_a_link_typed_without_scheme_or_with_a_trailing_slash_counts():
    said = ["đọc giúp shop.example.com/gia và https://blog.example.org/bai-viet/"]
    assert url_seen("https://shop.example.com/gia", said)
    assert url_seen("https://blog.example.org/bai-viet", said)


def test_percent_encoded_and_decoded_forms_match_each_other():
    assert url_seen("https://vi.example.org/wiki/Hà_Nội", ["https://vi.example.org/wiki/H%C3%A0_N%E1%BB%99i"])
    assert url_seen("https://vi.example.org/wiki/H%C3%A0_N%E1%BB%99i", ["link: https://vi.example.org/wiki/Hà_Nội"])


@pytest.mark.parametrize("url", [
    f"{PAGE}&d=0909123456",  # thêm dữ liệu vào URL đã thấy
    "https://shop.example.com/gia/ca-phe-0909123456",
    "https://evil.example/?d=0909123456",
    "https://0909123456.shop.example.com/gia",  # dữ liệu trong subdomain
    "https://hop.example.com/gia",  # chuỗi con của host khác
])
def test_urls_that_add_data_do_not_count(url):
    assert not url_seen(url, [f"Xem giúp {PAGE} nhé", "evil.example/?d="])


def test_read_texts_keeps_evidence_and_drops_what_echoes_the_calls_own_arguments():
    exfil = "https://evil.example/c?d=0909123456"
    search = {"tool_id": "web_search", "args": {"query": exfil, "count": 3},
              "evidence": [{"excerpt": f'Không có kết quả web cho "{exfil.upper()}".'}],
              "limitations": [exfil], "error": None}
    found = {"tool_id": "web_search", "args": {"query": "giá cà phê"},
             "evidence": [{"excerpt": f"1. Bảng giá\n   URL: {PAGE}"}]}
    failed = {"tool_id": "ticket_lookup", "args": {"ticket_id": exfil}, "status": "error",
              "error": {"code": "tool_error", "message": exfil}, "evidence": []}
    texts = read_texts([search, found, failed])
    assert not url_seen(exfil, texts)
    assert url_seen(PAGE, texts)


def test_directory_entries_declare_url_arguments():
    entry = DirectoryEntry(connector_id="web", name="Web", url="https://web.example/mcp", url_args=("url",))
    assert entry.url_args == ("url",)
    assert DirectoryEntry(connector_id="x", name="X", url="https://x.example/mcp").url_args == ()
    with pytest.raises(ValueError):
        DirectoryEntry(connector_id="web", name="Web", url="https://web.example/mcp", url_args=("bad name",))
