<a href="https://peak.fo/?utm_source=github&utm_medium=readme&utm_campaign=packages&utm_content=botasaurus-turnstile">
  <img src="https://raw.githubusercontent.com/CircuitSavage/botasaurus-turnstile/master/assets/peak-banner.png" alt="Peak: a solver API for Cloudflare Turnstile and the 5-second challenge" width="100%">
</a>

# botasaurus-turnstile

**botasaurus-turnstile** solves Cloudflare Turnstile on a [Botasaurus](https://github.com/omkarcloud/botasaurus) driver. It reads the sitekey, gets a token from Peak, and writes it into the widget so the protected form or navigation proceeds.

## Why

Botasaurus drives an anti-detect Chrome and has its own Cloudflare handling: `driver.get(url, bypass_cloudflare=True)` detects the challenge and clicks through it. On a clean residential IP that click is often enough.

On a datacenter IP it often isn't. The Turnstile widget renders, the click lands, and no token arrives, because Cloudflare scores the IP and the session before it scores the click. For those pages this package asks Peak for a token and injects it as the `cf-turnstile-response` value, then calls the widget's success callback.

## Powered by Peak

This package uses [Peak](https://peak.fo/?utm_source=github&utm_medium=readme&utm_campaign=packages&utm_content=botasaurus-turnstile) to solve Turnstile.

- $0.90 per 1,000 successful Turnstile solves, down to $0.35 at volume
- A failed solve is not billed
- 1,000 free solves to start, no card

→ [Get your free API key](https://peak.fo/?utm_source=github&utm_medium=readme&utm_campaign=packages&utm_content=botasaurus-turnstile) · [Docs](https://peak.fo/docs/turnstile?utm_source=github&utm_medium=readme&utm_campaign=packages&utm_content=botasaurus-turnstile) · [Pricing](https://peak.fo/?utm_source=github&utm_medium=readme&utm_campaign=packages&utm_content=botasaurus-turnstile#pricing)

## Install

```bash
pip install botasaurus-turnstile botasaurus
```

Use 0.1.2 or later. Version 0.1.0 fails on every call made without a proxy, and 0.1.1 finds no sitekey on pages that draw the widget with `turnstile.render()` (see Troubleshooting). The `botasaurus` package provides the `@browser` decorator used below and pulls in `botasaurus-driver`. With a standalone `botasaurus_driver.Driver()`, `pip install botasaurus-turnstile botasaurus-driver` is enough.

## Quickstart

```python
import os
from botasaurus.browser import browser, Driver
from botasaurus_turnstile import solve_turnstile, watch_turnstile

os.environ["PEAK_API_KEY"] = "pk_your_api_key"


@browser
def scrape(driver: Driver, data):
    # Before the page loads: record turnstile.render() calls.
    watch_turnstile(driver)
    driver.get("https://protected.example/login")

    # Reads the sitekey from the page, solves via Peak, injects the token.
    solve_turnstile(driver)

    # the form / navigation can now proceed


scrape()
```

It works the same with a standalone `botasaurus_driver.Driver()`. `solve_turnstile` needs `run_js` and `current_url` from the driver, and `watch_turnstile` needs `run_cdp_command`.

## Widgets drawn with `turnstile.render()`

Many sites skip the `<div class="cf-turnstile" data-sitekey="...">` markup and call `turnstile.render(el, {sitekey, callback})` from their own JavaScript. Those pages have no `data-sitekey` and no `data-callback` attribute. Cloudflare puts the iframe in a closed shadow root, so a DOM query can't see it, and the success callback is a closure with no global name.

0.1.2 handles both halves:

- **Sitekey.** `read_sitekey` reads the widget iframe's URL from the browser's resource timing list (`performance.getEntriesByType('resource')`). The sitekey is a path segment of that URL. No setup needed.
- **Callback.** `watch_turnstile(driver)` registers a script through `Page.addScriptToEvaluateOnNewDocument` that wraps `turnstile.render` and keeps each call's sitekey and callback. `solve_turnstile` then runs the site's own callback with the token. Call it once per tab, before `driver.get`.

This runs against Peak's public test page, which draws its widgets with `render()`:

```python
import os
from botasaurus_driver import Driver
from botasaurus_turnstile import solve_turnstile, watch_turnstile

driver = Driver(headless=True)
watch_turnstile(driver)
driver.get("https://peak.fo/demo/cloudflare-turnstile")

token = solve_turnstile(driver, api_key=os.environ["PEAK_API_KEY"])
print(len(token))  # the page's token box is filled; Submit shows "Verified valid"
driver.close()
```

`watch_turnstile` sends `Page.enable` and the script command itself, as raw DevTools messages. We tried Botasaurus's own `driver.run_on_new_document(...)` and `driver.get(url, js_to_run_before_new_document=...)` first. On Chrome 158 with botasaurus-driver 4.0.101 both raised `ChromeException: Invalid parameters [code: -32602]`, because the driver sends `Page.enable` with a list in `params` and Chrome wants an object. Botasaurus tracks that error in [issue #257](https://github.com/omkarcloud/botasaurus/issues/257).

## How it works

1. **Read the sitekey.** One `run_js` call checks, in order: a `render()` call recorded by `watch_turnstile`, the `data-sitekey` attribute, the widget iframe's URL in the resource timing list, and a sitekey literal in the page source. `solve_turnstile` repeats the check for up to `sitekey_wait` seconds (default 10) so a widget that loads late is still found.
2. **Solve via Peak.** `POST https://api.peak.fo/solve` with the sitekey and the driver's current URL. Without a proxy the task is `turnstiletaskproxyless`. Pass `proxy=` to mint the token from your browser's egress IP, and the task becomes `turnstiletask`. Both bill the same rate.
3. **Inject the token.** `run_js` sets every `cf-turnstile-response` field, fires `input`/`change`, and calls the function named in the widget's `data-callback` attribute plus every `render()` callback the watch recorded. Botasaurus runs `run_js` in the page's own JavaScript world, so the page's callback is reachable.

## API

```python
solve_turnstile(
    driver,               # a Botasaurus Driver
    api_key=None,         # defaults to env PEAK_API_KEY
    proxy=None,           # optional http://user:pass@ip:port, forwarded to Peak
    sitekey=None,         # override auto-detection (e.g. widget in a frame)
    url=None,             # defaults to driver.current_url
    task_type=None,       # None follows the proxy: turnstiletask with one,
                          # turnstiletaskproxyless without
    timeout=180.0,
    sitekey_wait=10.0,    # seconds to wait for the widget to show up
) -> str                  # the injected token

watch_turnstile(driver)                     # record turnstile.render() calls; call before driver.get
read_sitekey(driver, wait=0.0) -> str | None
inject_token(driver, token) -> bool
sitekey_from_src(iframe_url) -> str | None  # parse a challenges.cloudflare.com iframe URL
```

`read_sitekey` checks once by default; pass `wait=` to keep looking. `inject_token` returns `True` when a callback ran with the token (a `data-callback` function or a recorded `render()` callback), and `False` when it only filled the field.

The API key is read from `PEAK_API_KEY` by default; you can also pass it explicitly. Never hardcode a real key.

## Troubleshooting

Every failure raises `PeakError` with a string you can grep for. The last four cases raise no `PeakError`.

- **`PeakError: No Turnstile sitekey found on the page. Pass sitekey= explicitly ...` on a page that shows a widget.** That is 0.1.1 on a `turnstile.render()` page. It looked for `data-sitekey` and for a sitekey literal in the HTML, and such a page has neither. On `https://peak.fo/demo/cloudflare-turnstile` 0.1.1 returned `None` from `read_sitekey` right after `driver.get` and again 6 seconds later. 0.1.2 reads the key from the resource timing list: 0.25 seconds on the same page, with botasaurus-driver 4.0.101 and headless Chrome 158. Run `pip install -U botasaurus-turnstile`.
- **`PeakError: Missing required fields: sitekey, url, proxy`** Version 0.1.0 sent `turnstiletask` on every call. Peak requires a proxy for that task, so each call without `proxy=` failed, and that includes the quickstart. 0.1.1 sends `turnstiletaskproxyless` when you pass no proxy, and an explicit `task_type="turnstiletask"` with no proxy falls back the same way. We checked it against botasaurus 4.0.97 and botasaurus-driver 4.0.101 on a live headless Chrome with a real Peak solve: 752-character token, field filled, callback fired, 1.7 seconds. Run `pip install -U botasaurus-turnstile`.
- **`PeakError: No Turnstile sitekey found on the page after 10s.`** (0.1.2) No widget loaded within `sitekey_wait` seconds. Check that the page has a widget at all: a full-page "Just a moment..." screen is the 5-second challenge (last entry below). Raise `sitekey_wait=` for a page that loads the widget after a click, or pass `sitekey=`. [How to find a Cloudflare Turnstile sitekey](https://blog.peak.fo/how-to-find-a-cloudflare-turnstile-sitekey/) shows where sites hide it.
- **`PeakError: No Peak API key.`** Neither `api_key=` nor `PEAK_API_KEY` held a key. Keys start with `pk_`; the free one comes from the [dashboard](https://peak.fo/?utm_source=github&utm_medium=readme&utm_campaign=packages&utm_content=botasaurus-turnstile).
- **`PeakError: Peak request failed: ...`** The HTTPS call to `api.peak.fo` failed on your side: DNS, TLS, a firewall, or the `timeout=`. The `proxy=` argument is forwarded to Peak for the solve and is not used for this call. `urllib` does honour an `HTTPS_PROXY` variable in the environment.
- **`PeakError:` followed by Peak's own reason, or `Peak solve failed`.** Peak answered with `success: false`. The usual causes are an unknown key, an empty balance, a sitekey that does not belong to the page URL, or a `proxy=` Peak could not connect through. The [Cloudflare Turnstile error codes](https://blog.peak.fo/cloudflare-turnstile-error-codes/) post covers the widget-side codes (110200, 300030, 600010 and the rest).
- **The token came back and the form still does nothing.** `inject_token` returned `False`: the field is filled, but the site passed a closure to `turnstile.render({callback: ...})` and nothing recorded it. Call `watch_turnstile(driver)` before `driver.get`, and call it again on a tab you open later. On the demo page without the watch, the hidden field held the token, the page's own token box stayed empty, and Submit answered "That is not a valid token". With the watch, Submit answered "Verified valid". [cf-turnstile-response is empty](https://blog.peak.fo/cf-turnstile-response-empty/) and [the cf-turnstile-response token explained](https://blog.peak.fo/the-cf-turnstile-response-token-explained/) cover the field.
- **`ChromeException: Invalid parameters [code: -32602]` from `run_on_new_document` or `js_to_run_before_new_document`.** That error comes from Botasaurus, before this package runs. See the note under "Widgets drawn with `turnstile.render()`". `watch_turnstile` does not go through that path.
- **The submit returns 403 or the form page again.** The site refused the token. A token works once and expires 300 seconds after Cloudflare issues it. Pass `proxy=` with the browser's own egress so Peak mints the token from the address that submits it. [Cloudflare Turnstile 403](https://blog.peak.fo/cloudflare-turnstile-403-scraper-fix/) walks through the refusal.
- **The page shows "Just a moment..." and has no widget.** That page is the managed 5-second challenge, a separate check from the Turnstile widget. It wants a `cf_clearance` cookie, and this package injects widget tokens. Try `driver.get(url, bypass_cloudflare=True)` for that page. [Turnstile token vs cookie](https://blog.peak.fo/cloudflare-turnstile-token-vs-cookie/) explains the difference, and [the Cloudflare 5-second challenge explained](https://blog.peak.fo/the-cloudflare-5-second-challenge-explained/) covers the interstitial.

Two longer reads: [How to scrape Cloudflare-protected sites without getting blocked](https://blog.peak.fo/how-to-scrape-cloudflare-protected-sites-without-getting-blocked/) and the [2026 Turnstile developer guide](https://blog.peak.fo/how-to-solve-cloudflare-turnstile-in-2026-dev-guide/).

## Related

Other CDP and browser wrappers for the same API: [nodriver-turnstile](https://github.com/CircuitSavage/nodriver-turnstile) · [drissionpage-turnstile](https://github.com/CircuitSavage/drissionpage-turnstile) · [pydoll-turnstile](https://github.com/CircuitSavage/pydoll-turnstile) · [patchright-turnstile](https://github.com/CircuitSavage/patchright-turnstile) · [playwright-turnstile](https://github.com/CircuitSavage/playwright-turnstile) · [camoufox-turnstile](https://github.com/CircuitSavage/camoufox-turnstile) · [selenium-turnstile](https://github.com/CircuitSavage/selenium-turnstile) · [puppeteer-extra-plugin-turnstile](https://github.com/CircuitSavage/puppeteer-extra-plugin-turnstile) · [crawlee-turnstile](https://github.com/CircuitSavage/crawlee-turnstile). No browser: [cloudscraper-turnstile](https://github.com/CircuitSavage/cloudscraper-turnstile) · [turnstile-curl](https://github.com/CircuitSavage/turnstile-curl) · [scrapy-turnstile](https://github.com/CircuitSavage/scrapy-turnstile) · [scrapling-turnstile](https://github.com/CircuitSavage/scrapling-turnstile). Agents: [browser-use-turnstile](https://github.com/CircuitSavage/browser-use-turnstile) · [crewai-turnstile](https://github.com/CircuitSavage/crewai-turnstile) · [langchain-turnstile](https://github.com/CircuitSavage/langchain-turnstile). Full list in [awesome-turnstile-solvers](https://github.com/CircuitSavage/awesome-turnstile-solvers).

[cloudflare-turnstile-reversed](https://github.com/CircuitSavage/cloudflare-turnstile-reversed) documents the challenge flow, the widget parameters and the fingerprinting the widget runs before it hands out a token.

## Legitimate use

For automation, QA, and scraping public data you are allowed to access. Respect each target's Terms of Service and robots directives, and do not use this for credential stuffing or other abuse. Not affiliated with Cloudflare or the Botasaurus project.

## License

MIT. See [LICENSE](./LICENSE).
