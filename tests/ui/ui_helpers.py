"""Helpers shared by the browser tests in tests/ui/ (split out of tests/test_ui_smoke.py, issue #160): talking to the
live server's MCP endpoint, fixed dice, opening screens and the 3D view, picking settings, clicking in 3D, and
waiting on the board's own state. The ``page`` fixture is in conftest.py.

Playwright is imported if it is there: each test module skips itself without it (``pytest.importorskip``), and
this module must still import for the conftest to load.
"""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path

import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

try:
    from playwright import sync_api
except ImportError:                 # each test module skips itself then
    sync_api = None  # type: ignore[assignment]

# Room to breathe (Dave's machine runs his own server and its voice while the suite runs; the 3D view renders
# in software, on the CPU, so a busy machine makes everything slower). The defaults only cap how long a test waits
# for something that does happen, so a passing test is no slower; a broken one fails later, not never.
EXPECT_TIMEOUT = 20_000          # expect(...): was Playwright's 5 s

ACTION_TIMEOUT = 60_000          # clicks and wait_for_function: was 30 s

LOAD_3D = 90_000                 # the 3D view loading its models, painted textures and room dressing

if sync_api is not None:
    sync_api.expect.set_options(timeout=EXPECT_TIMEOUT)

QUEST1 = json.loads((Path(__file__).resolve().parents[2] / "data/quests/base/quest1.json").read_text(encoding="utf-8"))

# The browser tests draw with WebGL 2, whatever this computer offers (issue #135 step 6): the WebGPU picture is checked
# by eye. Only when nothing is chosen yet, so a test that picks a renderer and reloads keeps it.
ON_WEBGL = "if (localStorage.getItem('bs.renderer') === null) localStorage.setItem('bs.renderer', 'webgl')"

class AllSkulls:
    """Fixed dice for the test: every combat die a skull, every red die a 1."""

    def choice(self, seq):
        return "skull"

    def randint(self, a, b):
        return a


class FixedRolls:
    """Deterministic v1.4 d20 + d6 RNG: returns ``d20`` for 1..20 rolls and ``d6`` for 1..6 (or other) rolls."""

    def __init__(self, d20: int = 18, d6: int = 5):
        self.d20 = d20
        self.d6 = d6

    def choice(self, seq):
        return seq[0]

    def randint(self, a: int, b: int) -> int:
        if b == 20:
            return max(a, min(b, self.d20))
        return max(a, min(b, self.d6))


def mcp_call(url: str, tool: str, args: dict) -> dict:
    """Call one MCP tool from a separate thread (Playwright's sync API owns this thread's event loop)."""
    out: dict = {}

    async def go() -> None:
        async with streamable_http_client(url) as streams:
            async with ClientSession(streams[0], streams[1]) as s:
                await s.initialize()
                out.update((await s.call_tool(tool, args)).structured_content)

    t = threading.Thread(target=lambda: asyncio.run(go()))
    t.start()
    t.join(timeout=ACTION_TIMEOUT / 1000)
    return out


def mcp_merge(url: str, patch: dict) -> dict:
    """Read game/state and merge ``patch`` into it over MCP, like Claude does.

    Runs in its own thread with its own event loop, because Playwright's sync API owns this one.
    """
    out: dict = {}

    async def go() -> None:
        async with streamable_http_client(url) as streams:
            async with ClientSession(streams[0], streams[1]) as s:
                await s.initialize()
                state = (await s.call_tool("get_doc", {"path": "game/state"})).structured_content
                res = await s.call_tool("write_doc", {"path": "game/state", "data": patch, "if_version": state["version"]})
                out.update(res.structured_content)

    t = threading.Thread(target=lambda: asyncio.run(go()))
    t.start()
    t.join(timeout=ACTION_TIMEOUT / 1000)
    assert out.get("ok"), out
    return out


def end_turn_and_expect(page, banner_text: str) -> None:
    button = page.locator("#actions button", has_text="End turn")
    sync_api.expect(button).to_be_enabled()
    button.click()
    sync_api.expect(page.locator("#banner")).to_contain_text(banner_text)


def wait_until(page, expr: str, timeout: int = ACTION_TIMEOUT) -> None:
    """Wait until ``expr`` resolves to something true: an expression that gives a promise, such as
    ``import('/js/board/core.js').then(m => ...)`` to read a module's state. ``page.wait_for_function`` cannot do that:
    it takes the promise itself for true and returns at once, so such a wait never waited (found in the Firestorm test,
    which then read the log before the spell was done). Polls in the page every 100 ms."""
    page.evaluate("""async ([expr, ms]) => {
        const test = new Function(`return (${expr});`), end = performance.now() + ms;
        while (!(await test())) {
            if (performance.now() > end) throw new Error(`timed out after ${ms} ms waiting for ${expr}`);
            await new Promise(r => setTimeout(r, 100));
        }
    }""", [expr, timeout])


def keep_cards_up(page) -> None:
    """A revealed card closes by itself after 13 seconds. On a busy machine a test that checks what the board holds back
    while the card is up, then clicks it away, could see it close first and wait for nothing (issue #159). Keep cards
    up until clicked, for this page (not after a reload)."""
    page.evaluate("import('/js/board/cards.js').then(m => { m.REVEAL.ms = 10 * 60 * 1000; })")


def dismiss_card(page, card: str) -> None:
    """Spells and potions flip their card up big for everyone; at the table a player clicks it away."""
    view = page.locator("#cardView")
    sync_api.expect(view).to_be_visible()
    sync_api.expect(page.locator("#cvFront img")).to_have_attribute("alt", card)
    view.click()
    sync_api.expect(view).to_be_hidden()


def cast_spell_on(page, spell: str, target_id: str, kind: str = "monster") -> None:
    """Cast a single-target v1.4 spell via the two-step board targeting flow."""
    page.locator("#actions button", has_text="Cast spell").click()
    sync_api.expect(page.locator("#spellModal")).to_be_visible()
    page.locator(f'#spellModal [data-spell="{spell}"]').click()
    sync_api.expect(page.locator("#spellModal")).to_be_hidden()
    if kind == "hero":
        page.locator(f'#heroes [data-hero="{target_id}"]').click()
    else:
        page.evaluate("([id, k]) => import('/js/board/spells.js').then(m => m.pickSpellTarget(id, k))", [target_id, kind])
    confirm = page.locator("#actions button.sc-confirm")
    sync_api.expect(confirm).to_be_visible()
    confirm.click()


def close_ending(page) -> None:
    """The ending scroll end_quest puts up stays until clicked (the players read it before the armory). Then the
    title screen opens by itself at the quest book (issue #69; Dave, 11 Dec 2026: everything between quests is on
    the title screen); Back to its between-quests menu, as a player going to the armory first would."""
    expect = sync_api.expect
    expect(page.locator("#qnote.ending")).to_be_visible()
    page.locator("#qnote").click()
    expect(page.locator("#qnote")).to_be_hidden()
    expect(page.locator("#tsBookPanel")).to_be_visible()
    page.locator("#tsBookPanel [data-back]").click()
    expect(page.locator("#tsMenu")).to_be_visible()
    expect(page.locator("#tsContinue")).to_be_hidden()                # no quest to go back to
    expect(page.locator("#tsRestart")).to_be_hidden()
    expect(page.locator("#tsArmoryBtn")).to_be_visible()


def open_armory(page):
    """The between-quests menu's Armory: the armory panel on the title screen."""
    page.locator("#tsArmoryBtn").click()
    sync_api.expect(page.locator("#tsArmoryPanel")).to_be_visible()
    return page.locator("#armoryBody")


# ---------- Playing from the 3D view (phase 3, issue #24) ----------
# These click the 3D canvas with the real mouse, at the screen point of a square, door or figure
# (b3d.screenOf), so the picking is tested as a player uses it.

def go_3d(page) -> None:
    sync_api.expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    if not page.evaluate("!!document.createElement('canvas').getContext('webgl2')"):
        pytest.skip("no WebGL 2 in this headless browser")
    choose_view(page, "3d")
    page.wait_for_function("window.b3d && b3d.stats().dungeon > 0 && b3d.stats().figures > 0", timeout=LOAD_3D)


def open_settings(page) -> None:
    """Menu > Settings: the one place the view and the 3D options are chosen (the game screen has no switch)."""
    if not page.locator("#title").is_visible():
        page.locator("#menuBtn").click()
    page.locator("#tsSettingsBtn").click()
    sync_api.expect(page.locator("#tsSettings")).to_be_visible()


def show_setting(page, name: str) -> None:
    """Issue #157: Settings has tabs and an Advanced fold. Open the tab (and the fold) that holds control ``name``."""
    page.evaluate("""n => { const el = document.getElementById(n), pane = el.closest('[data-pane]');
        document.querySelector(`#stBody .st-tab[data-tab="${pane.dataset.pane}"]`).click();
        const fold = el.closest('details'); if (fold) fold.open = true; }""", name)


def pick(page, name: str, value) -> None:
    """Choose ``value`` in the row of buttons ``name`` (radio inputs underneath)."""
    show_setting(page, name)
    page.locator(f'#{name} input[value="{value}"]').check()


def expect_picked(page, name: str, value) -> None:
    sync_api.expect(page.locator(f"#{name} input:checked")).to_have_value(str(value))


def back_to_game(page) -> None:
    """Back from Settings to the menu (Escape), then Continue."""
    page.keyboard.press("Escape")
    page.locator("#tsContinue").click()
    sync_api.expect(page.locator("#title")).to_be_hidden()


def choose_view(page, view: str) -> None:
    open_settings(page)
    pick(page, "stView", view)
    back_to_game(page)


def click_3d(page, x: float, z: float, y: float = 0, *, until: str) -> None:
    """Click the 3D view where board point (x, z) at height y is on screen (squares are 1 unit, y up), until
    ``until`` (a JS condition: the board took the click) holds. The screen point is worked out just before the
    click; on a busy machine the view can still be settling then, and the click lands on nothing. So it is tried
    again, a few times. ``until`` must also be true once the click's work is done (or under way), so a click
    that did land is never repeated as a second move."""
    for attempt in range(4):
        _click_3d_once(page, x, z, y)
        try:
            page.wait_for_function(until, timeout=15_000)
            return
        except sync_api.TimeoutError:
            if attempt == 3:
                raise


def _click_3d_once(page, x: float, z: float, y: float) -> None:
    page.wait_for_timeout(300)                                       # let the camera settle after a rebuild
    page.wait_for_function("!b3d.stats().panning")                   # and finish gliding after the hero
    # The HUD floats over the 3D view (issue #57). A point under one of its panels is brought into view first, as
    # a player pans; the camera keeps its angle, so a figure in front may then hide the one behind it.
    under = f"(p => (e => e && (e.id || e.className))(document.elementFromPoint(p.x, p.y)))(b3d.screenOf({x}, {z}, {y}))"
    if page.evaluate(under) != "view3d":
        page.evaluate(f"b3d.centerOn({x}, {z})")
        page.wait_for_timeout(300)
    on = page.evaluate(under)
    assert on == "view3d", f"board point {x},{z} is under {on!r}, not the 3D view"
    pt = page.evaluate(f"b3d.screenOf({x}, {z}, {y})")
    page.mouse.click(pt["x"], pt["y"])


SETTINGS_NOW = "[b3d.opt.gfx, b3d.opt.walls, b3d.opt.torches, b3d.controls.rotateSpeed, b3d.opt.tex]"

def post_json(base: str, path: str, body: dict | None = None, method: str = "POST") -> dict:
    """A JSON request to the test server (the campaign endpoints, hqgm.server /api/campaigns)."""
    import urllib.error
    import urllib.request
    data = json.dumps(body).encode() if body is not None else (b"{}" if method == "POST" else None)
    req = urllib.request.Request(base + path.lstrip("/"), data=data, headers={"Content-Type": "application/json"},
                                 method=method)
    try:
        with urllib.request.urlopen(req) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        return json.loads(e.read())
