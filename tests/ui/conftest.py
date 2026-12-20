"""The browser tests (issue #160: split out of tests/test_ui_smoke.py). Every test in this folder is marked ``ui``, so
`pytest -m "not ui"` (the quick run, and CI) leaves them all out; CI runs the few also marked ``smoke``.

Skipped when Playwright or a usable browser is missing. Playwright's own Chromium is used when installed
(``playwright install chromium``), otherwise the installed Edge or Chrome. ``live_server`` is in tests/conftest.py;
the helpers the tests share are in ui_helpers.py.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from ui_helpers import ACTION_TIMEOUT, ON_WEBGL

HERE = Path(__file__).resolve().parent


@pytest.hookimpl(tryfirst=True)       # before -m picks the tests to run
def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    """Mark every test in tests/ui/ as ``ui`` (the slow browser tests)."""
    for item in items:
        if HERE in Path(item.path).resolve().parents:
            item.add_marker(pytest.mark.ui)


@pytest.fixture
def page(live_server):
    sync_api = pytest.importorskip("playwright.sync_api")
    with sync_api.sync_playwright() as p:
        browser = None
        for kw in ({}, {"channel": "msedge"}, {"channel": "chrome"}):
            try:
                # SwiftShader gives headless Chromium WebGL, for the 3D view.
                browser = p.chromium.launch(args=["--enable-unsafe-swiftshader", "--use-angle=swiftshader"], **kw)
                break
            except Exception:
                continue
        if browser is None:
            pytest.skip("no Chromium, Edge or Chrome available to Playwright")
        ctx = browser.new_context(reduced_motion="reduce", viewport={"width": 1400, "height": 900})
        ctx.add_init_script(ON_WEBGL)
        # 3D is the default view (phase 8); most tests click the 2D board, so a fresh browser starts there here.
        # (Only when nothing is saved yet: a test that picks 3D and reloads keeps it.)
        ctx.add_init_script("if (localStorage.getItem('bs.boardView') === null) localStorage.setItem('bs.boardView', '2d')")
        pg = ctx.new_page()
        pg.set_default_timeout(ACTION_TIMEOUT)
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(live_server.url)
        # A new tab opens on the title screen (issue #67); Continue goes into the game. A reload in the same tab
        # goes straight back to the game, so the tests' page.reload() calls never see it again.
        expect_ = sync_api.expect
        expect_(pg.locator("#title")).to_be_visible()
        pg.locator("#tsContinue").click()
        expect_(pg.locator("#title")).to_be_hidden()
        # A new game opens with the quest's parchment (read aloud to all players); it stays up until clicked.
        expect_(pg.locator("#qnote.parchment.open")).to_be_visible()
        expect_(pg.locator("#qnTitle")).to_have_text("Quest 1: The Trial")
        expect_(pg.locator("#qnText")).to_contain_text("You have learned well, my friends.")
        pg.locator("#qnote").click()
        expect_(pg.locator("#qnote")).to_be_hidden()
        yield pg
        browser.close()
        assert not errors, errors
