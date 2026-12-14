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
        solve_turnstile(driver, api_key="pk_test", sitekey_wait=0)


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


IFRAME_URL = (
    "https://challenges.cloudflare.com/cdn-cgi/challenge-platform/h/b/"
    "turnstile/f/av0/rch/bw12y/0x4AAAAAAGSWI6OU6d73zgSI/auto/fbE/new/normal"
    "?lang=auto"
)


def test_sitekey_from_src_path_form():
    assert solver.sitekey_from_src(IFRAME_URL) == "0x4AAAAAAGSWI6OU6d73zgSI"


def test_sitekey_from_src_query_form():
    src = "https://challenges.cloudflare.com/turnstile/v0/x?sitekey=0x4AAAAAAABkMYinukE8nzKd&theme=light"
    assert solver.sitekey_from_src(src) == "0x4AAAAAAABkMYinukE8nzKd"


def test_sitekey_from_src_test_keys_and_junk():
    assert (
        solver.sitekey_from_src(
            "https://challenges.cloudflare.com/x/rch/abc/1x00000000000000000000AA/auto/"
        )
        == "1x00000000000000000000AA"
    )
    assert solver.sitekey_from_src(None) is None
    assert solver.sitekey_from_src("https://example.com/0x4AAAAAAGSWI6OU6d73zgSI/") is None
    assert solver.sitekey_from_src("https://challenges.cloudflare.com/turnstile/v0/api.js") is None


def test_read_sitekey_parses_iframe_url():
    assert solver.read_sitekey(FakeDriver(sitekey=IFRAME_URL)) == "0x4AAAAAAGSWI6OU6d73zgSI"


def test_read_sitekey_rejects_url_without_key():
    driver = FakeDriver(sitekey="https://challenges.cloudflare.com/turnstile/v0/api.js")
    assert solver.read_sitekey(driver) is None


def test_read_sitekey_script_covers_every_source():
    js = solver._READ_SITEKEY_JS
    for needle in (
        "__ptWidgets",
        "data-sitekey",
        "getEntriesByType('resource')",
        "initiatorType === 'iframe'",
        "__cfChlOpt",
    ):
        assert needle in js


class LateDriver(FakeDriver):
    """Returns no sitekey for the first ``misses`` lookups."""

    def __init__(self, misses, sitekey):
        super().__init__(sitekey=None)
        self.misses = misses
        self.late = sitekey
        self.lookups = 0

    def run_js(self, script):
        if script is solver._READ_SITEKEY_JS:
            self.lookups += 1
            return self.late if self.lookups > self.misses else None
        return super().run_js(script)


def test_read_sitekey_waits_for_a_late_widget():
    driver = LateDriver(2, IFRAME_URL)
    assert solver.read_sitekey(driver, wait=5, poll=0.01) == "0x4AAAAAAGSWI6OU6d73zgSI"
    assert driver.lookups == 3


def test_read_sitekey_checks_once_by_default():
    driver = LateDriver(2, IFRAME_URL)
    assert solver.read_sitekey(driver) is None
    assert driver.lookups == 1


def test_no_sitekey_error_names_the_wait():
    with pytest.raises(PeakError, match="after 0.2s"):
        solve_turnstile(FakeDriver(sitekey=None), api_key="pk_test", sitekey_wait=0.2)


def test_explicit_sitekey_skips_the_lookup(monkeypatch):
    seen = {}

    class FakeClient:
        def __init__(self, *a, **k):
            pass

        def solve(self, sitekey, url, proxy=None, task_type=None):
            seen["sitekey"] = sitekey
            return "TOK"

    monkeypatch.setattr(solver, "PeakClient", FakeClient)
    driver = LateDriver(99, None)
    assert solve_turnstile(driver, api_key="pk_test", sitekey="0xGIVEN") == "TOK"
    assert seen["sitekey"] == "0xGIVEN"
    assert driver.lookups == 0


def test_inject_script_runs_recorded_render_callbacks():
    js = solver._INJECT_TOKEN_BODY
    assert "__ptWidgets" in js and "w.callback(token)" in js
    assert "data-callback" in js


def test_watch_script_wraps_render_without_trapping_window_turnstile():
    js = solver._WATCH_RENDER_JS
    assert "ts.render = function" in js
    assert "render.apply(this, arguments)" in js
    # api.js refuses to load when "turnstile" is already defined on window.
    assert "defineProperty" not in js
    assert "window.top !== window" in js


class CdpDriver(FakeDriver):
    def __init__(self):
        super().__init__(sitekey=None)
        self.commands = []

    def run_cdp_command(self, command):
        # Same handshake botasaurus-driver does with a cdp generator.
        self.commands.append(next(command))
        try:
            command.send({"identifier": "1"})
        except StopIteration as stop:
            return stop.value


def test_watch_turnstile_enables_page_then_registers_script():
    driver = CdpDriver()
    assert solver.watch_turnstile(driver) is None
    assert [c["method"] for c in driver.commands] == [
        "Page.enable",
        "Page.addScriptToEvaluateOnNewDocument",
    ]
    # Chrome rejects Page.enable when params is a list; it must be an object.
    assert driver.commands[0]["params"] == {}
    assert driver.commands[1]["params"] == {"source": solver._WATCH_RENDER_JS}


def test_watch_commands_fit_the_botasaurus_request_builder():
    # botasaurus-driver builds the body with: method, *params = dict.values()
    method, *params = next(solver._cdp("Page.enable", {})).values()
    assert method == "Page.enable" and params == [{}]


def test_watch_turnstile_rejects_a_driver_without_devtools():
    with pytest.raises(PeakError, match="run_cdp_command"):
        solver.watch_turnstile(FakeDriver())


def test_public_exports():
    import botasaurus_turnstile as bt

    for name in ("solve_turnstile", "read_sitekey", "inject_token",
                 "watch_turnstile", "sitekey_from_src", "PeakError"):
        assert hasattr(bt, name) and name in bt.__all__
    assert bt.__version__ == "0.1.2"
    assert "botasaurus-turnstile/0.1.2" in open(peak.__file__, encoding="utf-8").read()
