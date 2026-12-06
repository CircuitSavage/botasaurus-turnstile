"""Unit tests that stub out the driver and the network.

Run with: pytest -q
"""

import re

import pytest

from botasaurus_turnstile import PeakError, solve_turnstile
from botasaurus_turnstile import peak, solver


def _extract_token(script):
    m = re.search(r'var token = "(.*?)";', script)
    return m.group(1) if m else None


class FakeDriver:
    """Just enough of a Botasaurus Driver for the solver."""

    def __init__(self, sitekey=None, url="https://protected.example/login"):
        self._sitekey = sitekey
        self.current_url = url
        self.injected = None

    def run_js(self, script):
        if "cf-turnstile-response" in script and "forEach" in script:
            self.injected = _extract_token(script)
            return True
        return self._sitekey


def test_solves_and_injects(monkeypatch):
    class FakeClient:
        def __init__(self, api_key, api_url=None, proxy=None, timeout=180.0):
            pass

        def solve(self, sitekey, url, proxy=None, task_type="turnstiletask"):
            assert sitekey == "0x4AAAAAAABkMYinukE8nzKd"
            return "SOLVED-TOKEN"

    monkeypatch.setattr(solver, "PeakClient", FakeClient)

    driver = FakeDriver(sitekey="0x4AAAAAAABkMYinukE8nzKd")
    token = solve_turnstile(driver, api_key="pk_test")
    assert token == "SOLVED-TOKEN"
    assert driver.injected == "SOLVED-TOKEN"


def test_raises_when_no_sitekey():
    driver = FakeDriver(sitekey=None)
    with pytest.raises(PeakError):
        solve_turnstile(driver, api_key="pk_test")


def test_read_sitekey_returns_none_when_absent():
    driver = FakeDriver(sitekey=None)
    assert solver.read_sitekey(driver) is None


def test_build_solve_payload_shape():
    body = peak.build_solve_payload(
        "0xSITEKEY", "https://x.example/", "http://u:p@h:1"
    )
    assert body == {
        "task_type": "turnstiletask",
        "url": "https://x.example/",
        "sitekey": "0xSITEKEY",
        "proxy": "http://u:p@h:1",
    }


def test_build_solve_payload_omits_proxy_when_absent():
    body = peak.build_solve_payload("0xSITEKEY", "https://x.example/")
    assert "proxy" not in body


def test_client_requires_api_key():
    with pytest.raises(PeakError):
        peak.PeakClient(api_key="")


def test_no_proxy_sends_proxyless_task():
    body = peak.build_solve_payload("0xSITEKEY", "https://x.example/")
    assert body["task_type"] == "turnstiletaskproxyless"


def test_proxy_sends_proxied_task():
    body = peak.build_solve_payload(
        "0xSITEKEY", "https://x.example/", "http://u:p@h:1"
    )
    assert body["task_type"] == "turnstiletask"


def test_explicit_turnstiletask_without_proxy_falls_back():
    body = peak.build_solve_payload(
        "0xSITEKEY", "https://x.example/", task_type="TurnstileTask"
    )
    assert body["task_type"] == "turnstiletaskproxyless"


def test_other_task_type_is_kept():
    body = peak.build_solve_payload(
        "0xSITEKEY", "https://x.example/", "http://u:p@h:1",
        task_type="cloudflare5stask",
    )
    assert body["task_type"] == "cloudflare5stask"


def test_client_proxy_picks_proxied_task(monkeypatch):
    sent = {}

    def fake_post(self, payload):
        sent.update(payload)
        return {"success": True, "data": {"token": "T"}}

    monkeypatch.setattr(peak.PeakClient, "_post", fake_post)
    client = peak.PeakClient("pk_test", proxy="http://u:p@h:1")
    assert client.solve("0xSITEKEY", "https://x.example/") == "T"
    assert sent["task_type"] == "turnstiletask"
    assert sent["proxy"] == "http://u:p@h:1"


def test_inject_token_reports_callback():
    driver = FakeDriver(sitekey="0xSITEKEY")
    assert solver.inject_token(driver, "TOK") is True
    assert driver.injected == "TOK"
