# ensuring-accessibility guard asset test_a11y_axe.py v1
"""axe over the repo's pages in a real browser: the `browser` tier.

Copied unedited by the ensuring-accessibility skill's `guard` mode, beside
`axe_check.py` and `vendor/axe-core-<version>.min.js`. It runs only when
`A11Y_TIERS` names `browser` (the contract's guard row sets it, and
`a11y-gate.sh` runs that row at ship), and skips with the reason otherwise or
when Playwright is missing. The skill's `audit` counts a skip as not run.

Fixtures from the drafted `conftest.py`:

- `a11y_base_url`: the running app (a live server the conftest starts);
- `a11y_urls`: the paths to sweep;
- `a11y_axe_tags`: the contract target's tags (`axe_check.tags_for`);
- `a11y_prepare_page`: a callable run on each new page before the sweep (log
  in, set a cookie); a no-op when nothing is needed;
- `a11y_min_pages`: the floor; sweeping fewer pages fails as vacuous.

The page bypasses the app's Content-Security-Policy, as axe's own Playwright
bindings do: axe is injected as an inline script, which a `script-src 'self'`
or nonce policy would block in every frame. A redirect fails, because the
page reached (a login form, usually) isn't the page named.
"""

import importlib.util
import os
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent


def _helper():
    name = "_a11y_axe_check"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, HERE / "axe_check.py")
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def test_pages_have_no_axe_violations(request):
    if "browser" not in os.environ.get("A11Y_TIERS", "").split(","):
        pytest.skip("set A11Y_TIERS=browser to run the axe tier")
    sync_api = pytest.importorskip(
        "playwright.sync_api",
        reason="playwright is not installed: add it to the test group",
    )
    # Looked up only now, so a skipped run never starts the live server.
    a11y_urls = request.getfixturevalue("a11y_urls")
    a11y_axe_tags = request.getfixturevalue("a11y_axe_tags")
    a11y_prepare_page = request.getfixturevalue("a11y_prepare_page")
    a11y_min_pages = request.getfixturevalue("a11y_min_pages")
    a11y_base_url = request.getfixturevalue("a11y_base_url")
    helper = _helper()
    _, source = helper.load_axe(HERE / "vendor")
    problems, swept = [], 0
    with sync_api.sync_playwright() as p:
        browser = p.chromium.launch()
        try:
            page = browser.new_page(bypass_csp=True)
            a11y_prepare_page(page)
            for url in a11y_urls:
                response = page.goto(a11y_base_url.rstrip("/") + url)
                status = response.status if response else None
                if status != 200:
                    problems.append(f"{url}: status {status}, not 200")
                    continue
                if response.request.redirected_from is not None:
                    problems.append(f"{url}: redirected to {page.url}")
                    continue
                violations = helper.axe_violations(page, source, a11y_axe_tags)
                if violations:
                    problems.append(helper.format_violations(url, violations))
                swept += 1
        finally:
            browser.close()
    assert not problems, "\n".join(problems)
    floor = f"{swept} pages swept, below the floor of {a11y_min_pages}"
    assert swept >= a11y_min_pages, floor
