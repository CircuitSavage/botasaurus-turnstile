"""Solve Cloudflare Turnstile on a live Botasaurus driver via the Peak API.

Botasaurus drives an anti-detect Chrome and is a common pick against
Cloudflare. When the Turnstile widget still stalls, this reads the sitekey,
gets a token from Peak, and injects it so the form or navigation proceeds.

Works with the Botasaurus ``Driver`` (uses ``run_js`` and ``current_url``;
``watch_turnstile`` also uses ``run_cdp_command``). Botasaurus itself is
never imported here.
"""

from __future__ import annotations

import json
import os
import re
import time
from typing import Optional
from urllib.parse import unquote

from .peak import DEFAULT_API_URL, PeakClient, PeakError

# Looks for a Turnstile sitekey. Order: a turnstile.render() call recorded by
# watch_turnstile(), a data-sitekey attribute, an iframe the DOM can see, the
# widget iframe's entry in the resource timing list, a sitekey literal in the
# page source, then the managed-challenge options. turnstile.render() puts the
# iframe in a closed shadow root where selectors can't reach it, but Chrome
# still lists the frame's URL as a resource, and that URL holds the sitekey.
# Returns a bare sitekey or an iframe URL; sitekey_from_src() handles the URL.
_READ_SITEKEY_JS = r"""
var seen = window.__ptWidgets || [];
for (var i = seen.length - 1; i >= 0; i--) {
    if (seen[i] && seen[i].sitekey) { return String(seen[i].sitekey); }
}
var el = document.querySelector('[data-sitekey]');
if (el && el.getAttribute('data-sitekey')) { return el.getAttribute('data-sitekey'); }
var f = document.querySelector('iframe[src*="challenges.cloudflare.com"]');
if (f && f.getAttribute('src')) { return f.getAttribute('src'); }
try {
    var entries = performance.getEntriesByType('resource');
    for (var k = entries.length - 1; k >= 0; k--) {
        var e = entries[k];
        if (e.initiatorType === 'iframe' &&
            e.name.indexOf('challenges.cloudflare.com') !== -1) { return e.name; }
    }
} catch (err) {}
var m = (document.documentElement.outerHTML || '').match(
    /(?:sitekey|render)\s*[:=]\s*["']((?:0x|1x)[^"']+)["']/i);
if (m) { return m[1]; }
if (window.__cfChlOpt && window.__cfChlOpt.sitekey) {
    return String(window.__cfChlOpt.sitekey);
}
return null;
"""

# Script for watch_turnstile(). Runs before the page's own scripts and wraps
# turnstile.render so the sitekey and the success callback of an explicitly
# rendered widget are kept on the page. Those widgets carry no data-sitekey
# and no data-callback attribute.
_WATCH_RENDER_JS = r"""(function () {
  if (window.top !== window || window.__ptWatching) { return; }
  window.__ptWatching = true;
  window.__ptWidgets = [];
  var wrap = function (ts) {
    try {
      if (!ts || ts.__ptWrapped || typeof ts.render !== 'function') { return; }
      var render = ts.render;
      ts.render = function (container, params) {
        try {
          var p = params || {};
          window.__ptWidgets.push({ sitekey: p.sitekey, callback: p.callback });
        } catch (e) {}
        return render.apply(this, arguments);
      };
      ts.__ptWrapped = true;
    } catch (e) {}
  };
  // api.js refuses to start when "turnstile" is already a property of window,
  // so no setter trap. A script's load event fires before api.js runs the
  // site's onload callback, which is early enough to wrap render.
  var check = function () { try { wrap(window.turnstile); } catch (e) {} };
  document.addEventListener('load', check, true);
  document.addEventListener('readystatechange', check, true);
})();"""

# Injects a solved token: sets every cf-turnstile-response field, fires
# input/change so listeners react, and runs the success callback: the
# data-callback global, plus any callback passed to turnstile.render() that
# watch_turnstile() recorded.
# The token is embedded as a JSON literal in inject_token.
_INJECT_TOKEN_BODY = r"""
var fields = document.querySelectorAll(
    'input[name="cf-turnstile-response"], textarea[name="cf-turnstile-response"], ' +
    'input#cf-turnstile-response, [name="cf-turnstile-response"]');
if (!fields.length) {
    var holder = document.querySelector('.cf-turnstile') || document.body;
    var inp = document.createElement('input');
    inp.type = 'hidden';
    inp.name = 'cf-turnstile-response';
    holder.appendChild(inp);
    fields = [inp];
}
fields.forEach(function (f) {
    f.value = token;
    f.dispatchEvent(new Event('input', { bubbles: true }));
    f.dispatchEvent(new Event('change', { bubbles: true }));
});
var called = false;
document.querySelectorAll('[data-callback]').forEach(function (w) {
    var name = w.getAttribute('data-callback');
    try {
        if (name && typeof window[name] === 'function') {
            window[name](token);
            called = true;
        }
    } catch (e) {}
});
(window.__ptWidgets || []).forEach(function (w) {
    if (w && typeof w.callback === 'function') {
        try { w.callback(token); called = true; } catch (e) {}
    }
});
return called;
"""



_SRC_QUERY_RE = re.compile(r"[?&]sitekey=([^&#]+)")
_SRC_PATH_RE = re.compile(r"/([0-9]x[0-9A-Za-z_-]{16,})(?=[/?#]|$)")


def sitekey_from_src(src: Optional[str]) -> Optional[str]:
    """Pull the sitekey out of a Turnstile iframe URL.

    Cloudflare puts it in the path today
    (``.../turnstile/f/av0/rch/abcde/0x4AAAAAAA.../auto/...``). Older widgets
    used a ``?sitekey=`` parameter. Both forms are read.
    """
    if not src or "challenges.cloudflare.com" not in src:
        return None
    match = _SRC_QUERY_RE.search(src)
    if match:
        return unquote(match.group(1))
    match = _SRC_PATH_RE.search(src)
    return match.group(1) if match else None


def _clean_sitekey(value) -> Optional[str]:
    """Accept a bare sitekey or an iframe URL that holds one."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    if "challenges.cloudflare.com" in value:
        return sitekey_from_src(value)
    return value or None


def _cdp(method: str, params: dict):
    """A raw DevTools command in the generator form ``run_cdp_command`` takes."""
    result = yield {"method": method, "params": params}
    return result


def watch_turnstile(driver) -> None:
    """Record ``turnstile.render()`` calls on every page ``driver`` loads.

    Call it once on the driver, before the ``driver.get`` that shows the
    widget. Sites that draw the widget from JavaScript pass the sitekey and
    the success callback to ``render``, so neither shows up as an attribute.
    With the watch in place ``solve_turnstile`` reads the sitekey from the
    recorded call and runs the recorded callback with the token.

    The script is registered on the driver's current tab with the DevTools
    command ``Page.addScriptToEvaluateOnNewDocument`` and stays active for
    the life of that tab. A tab opened later needs its own call.

    The two commands are sent as raw dicts through ``run_cdp_command``.
    Botasaurus's ``run_on_new_document`` sends ``Page.enable`` with a list
    for ``params``, and current Chrome answers that with "Invalid
    parameters".
    """
    send = getattr(driver, "run_cdp_command", None)
    if send is None:
        raise PeakError(
            "watch_turnstile needs a Botasaurus Driver (run_cdp_command)"
        )
    # Chrome ignores the script on a session where the Page domain is off.
    send(_cdp("Page.enable", {}))
    send(_cdp("Page.addScriptToEvaluateOnNewDocument", {"source": _WATCH_RENDER_JS}))


def read_sitekey(driver, wait: float = 0.0, poll: float = 0.25) -> Optional[str]:
    """Return the Turnstile sitekey on the current page, or None.

    ``wait`` is how many seconds to keep looking for a widget that loads
    late. The default checks once.
    """
    deadline = time.monotonic() + max(wait, 0.0)
    while True:
        sitekey = _clean_sitekey(driver.run_js(_READ_SITEKEY_JS))
        if sitekey:
            return sitekey
        if time.monotonic() >= deadline:
            return None
        time.sleep(poll)


def inject_token(driver, token: str) -> bool:
    """Inject a solved token into the page's Turnstile widget.

    Returns True when a success callback ran with the token: a
    ``data-callback`` function, or a ``turnstile.render()`` callback recorded
    by ``watch_turnstile``. False when the token went to the field(s) only.
    """
    called = driver.run_js(
        "var token = " + json.dumps(token) + ";\n" + _INJECT_TOKEN_BODY
    )
    return bool(called)


def _current_url(driver) -> Optional[str]:
    try:
        url = getattr(driver, "current_url", None)
        if url:
            return url
    except Exception:
        pass
    try:
        return driver.run_js("return window.location.href")
    except Exception:
        return None


def solve_turnstile(
    driver,
    api_key: Optional[str] = None,
    proxy: Optional[str] = None,
    sitekey: Optional[str] = None,
    url: Optional[str] = None,
    task_type: Optional[str] = None,
    api_url: Optional[str] = None,
    timeout: float = 180.0,
    sitekey_wait: float = 10.0,
) -> str:
    """Solve the Turnstile challenge on ``driver``'s current page.

    Reads the sitekey from the page (unless ``sitekey`` is given), waiting up
    to ``sitekey_wait`` seconds for the widget to show up, asks Peak
    for a token, injects it, and returns the token. ``api_key`` defaults to
    the ``PEAK_API_KEY`` environment variable; ``url`` defaults to the
    driver's current URL. Pass ``proxy`` to mint the token from the browser's
    egress IP; omit it and Peak solves without one. ``task_type=None``
    follows the proxy: ``turnstiletask`` with one, ``turnstiletaskproxyless``
    without.

    Raises :class:`~botasaurus_turnstile.peak.PeakError` on failure.
    """
    api_key = api_key or os.environ.get("PEAK_API_KEY")

    if sitekey is None:
        sitekey = read_sitekey(driver, wait=sitekey_wait)
    if not sitekey:
        raise PeakError(
            "No Turnstile sitekey found on the page after "
            f"{sitekey_wait:g}s. Is the widget on this page? Pass sitekey= "
            "if you already know it."
        )

    if url is None:
        url = _current_url(driver)

    client = PeakClient(
        api_key, api_url=api_url or DEFAULT_API_URL, proxy=proxy, timeout=timeout
    )
    token = client.solve(sitekey, url, proxy=proxy, task_type=task_type)
    inject_token(driver, token)
    return token
