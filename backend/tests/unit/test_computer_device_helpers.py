"""Phần thuần của máy người dùng (Spec 173): mã ghép, site, vé relay, cổng site trên máy, gói helper."""

import io
import zipfile

import pytest

from computer.classify import CONSEQUENTIAL, DEVICE_SITE, classify_browser
from computer.devices import code_hash, format_code, normalize_code, profile_id, site_allowed, site_of
from computer.executor import _device_site
from computer.helper import HelperError, check_server
from computer.helper_bundle import helper_bundle
from computer.netpolicy import HostDecision
from computer.relay import RelayError, open_relay_ticket, relay_ticket


def test_pairing_code_tolerates_how_people_type_it():
    assert normalize_code("abcd-efgh") == "ABCDEFGH"
    assert normalize_code(" 0OI1-L2 ") == "001112"
    assert code_hash("ab0d-1111") == code_hash("ABOD IIL1")
    assert format_code("ABCDEFGH") == "ABCD-EFGH"


def test_site_is_the_host_without_www_and_covers_subdomains():
    assert site_of("WWW.Shop.Example") == "shop.example"
    assert site_of("www.example") == "www.example"  # không bỏ khi còn lại một nhãn
    assert site_allowed("app.shop.example", ["shop.example"])
    assert site_allowed("shop.example", ["shop.example"])
    assert not site_allowed("evilshop.example", ["shop.example"])
    assert not site_allowed("shop.example.evil", ["shop.example"])
    assert not site_allowed("", ["shop.example"])


def test_profile_folder_name_does_not_reveal_org_or_agent():
    folder = profile_id("org-a\x1fagent-web\x1fu-an\x1fbrowser")
    assert len(folder) == 32 and "org" not in folder and folder == profile_id("org-a\x1fagent-web\x1fu-an\x1fbrowser")


def test_relay_ticket_is_bound_to_the_session_and_expires(monkeypatch):
    monkeypatch.setenv("CAI_ENV", "test")
    monkeypatch.setenv("CAI_LOCAL_ENVELOPE_KEY", "MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=")
    monkeypatch.delenv("CAI_KMS_KEY_ID", raising=False)
    ticket = relay_ticket("org-a", "cs_1", now=1000)
    assert open_relay_ticket(ticket, "cs_1", now=1100) == "org-a"
    for wrong in ((ticket, "cs_2", 1100), (ticket, "cs_1", 1121), ("không-phải-vé", "cs_1", 1100)):
        with pytest.raises(RelayError):
            open_relay_ticket(*wrong[:2], now=wrong[2])


def test_site_not_allowed_on_the_device_waits_for_the_person():
    allow = HostDecision("allow", "allow_all")
    asked = _device_site(allow, "shop.example", [])
    assert asked.verdict == "ask" and asked.reason == DEVICE_SITE
    assert _device_site(allow, "app.shop.example", ["shop.example"]) is allow
    deny = HostDecision("deny", "org_deny")
    assert _device_site(deny, "shop.example", []) is deny  # chặn của org vẫn thắng
    classified = classify_browser("navigate", {"url": "https://shop.example/"}, None, destination=asked)
    assert classified.level == CONSEQUENTIAL and classified.reason == DEVICE_SITE


def test_helper_talks_only_https_except_on_this_machine():
    assert check_server("https://cai.example/") == "https://cai.example"
    assert check_server("http://127.0.0.1:8000") == "http://127.0.0.1:8000"
    with pytest.raises(HelperError):
        check_server("http://cai.example")


def test_helper_bundle_holds_only_the_device_side():
    with zipfile.ZipFile(io.BytesIO(helper_bundle())) as archive:
        names = set(archive.namelist())
    assert {"__main__.py", "computer/helper.py", "computer/sessiond.py", "websockets/__init__.py"} <= names
    assert not any(name.startswith(("api/", "persistence/", "governance/")) for name in names)
    assert not any(name.endswith((".so", ".pyd", ".pyc")) for name in names)
    assert helper_bundle().startswith(b"#!/usr/bin/env python3\n")
