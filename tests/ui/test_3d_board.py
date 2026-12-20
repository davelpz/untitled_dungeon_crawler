"""Browser tests of the 3D view: switching to it, clicking and moving in it, attacking, Zargon's turn,
its settings and renderer, the camera, room dressing, figures, reveals and recovering from a drawing error.

Split out of tests/test_ui_smoke.py (issue #160); the fixtures are in conftest.py, the helpers in ui_helpers.py.
"""

from __future__ import annotations

import re

import pytest

from hqgm import dice

sync_api = pytest.importorskip("playwright.sync_api")

from ui_helpers import (  # noqa: E402
    LOAD_3D,
    ON_WEBGL,
    SETTINGS_NOW,
    AllSkulls,
    back_to_game,
    choose_view,
    click_3d,
    end_turn_and_expect,
    expect_picked,
    go_3d,
    mcp_call,
    mcp_merge,
    open_settings,
    pick,
    show_setting,
)


def test_the_3d_switch_draws_the_game_and_follows_it(page, live_server):
    """Phase 2 of the 3D board (issue #23): choosing 3D (Menu > Settings) draws the same game in three.js, follows
    state pushes, remembers the choice in this browser, and goes back to the SVG board."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    if not page.evaluate("!!document.createElement('canvas').getContext('webgl2')"):
        pytest.skip("no WebGL 2 in this headless browser")
    assert page.evaluate("window.b3d") is None                      # three.js is not loaded until 3D is chosen
    expect(page.locator("#view3dBtn")).to_have_count(0)             # no switch on the game screen (Dave, 10 Dec)
    choose_view(page, "3d")
    page.wait_for_function("window.b3d && b3d.stats().dungeon > 0 && b3d.stats().figures > 0", timeout=LOAD_3D)
    expect(page.locator("#board")).to_be_hidden()
    expect(page.locator("#view3dBox canvas")).to_be_visible()
    assert page.evaluate("b3d.stats().running") is True
    assert page.evaluate("localStorage.getItem('bs.boardView')") == "3d"

    # A change made by Claude reaches the 3D view (the figures layer follows every push).
    mcp_merge(live_server.mcp_url, {"heroes": {"barbarian": {"x": 3, "y": 16}}})
    page.wait_for_function("b3d.state().heroes.barbarian.y === 16")

    # The performance baseline (issue #135, DESIGN.md 3.1) measures frames and reads the renderer's counts.
    base = page.evaluate("b3d.baseline(10000)")                     # software rendering can take 3 seconds a frame
    assert base["fps"] > 0 and base["cpuMsAvg"] > 0 and base["cpuMsMax"] >= base["cpuMsP95"]
    assert base["drawCalls"] > 0 and base["triangles"] > 0 and base["shaders"] > 0
    assert base["gfx"] in ("full", "light")

    # The atmosphere (issue #58): full graphics draw through the glow, darker, and every wall torch has a flame;
    # light graphics draw straight to the canvas with the old even light.
    page.wait_for_function("b3d.stats().flames > 0", timeout=LOAD_3D)
    page.wait_for_function("b3d.stats().glow === true")
    full_fill = page.evaluate("b3d.stats().fill")
    # Torch shadows (issue #135 step 5): torches by the active hero cast them, and the shadow maps are drawn again
    # when a figure moves but not while the board is still.
    page.wait_for_function("b3d.stats().shadows.torches.some(t => t[2] > 0)")
    page.wait_for_function("(n => new Promise(r => setTimeout(() => r(b3d.stats().shadows.draws === n), 800)))"
                           "(b3d.stats().shadows.draws)")
    draws = page.evaluate("b3d.stats().shadows.draws")
    mcp_merge(live_server.mcp_url, {"heroes": {"barbarian": {"x": 3, "y": 15}}})
    page.wait_for_function(f"b3d.stats().shadows.draws > {draws}")
    mcp_merge(live_server.mcp_url, {"heroes": {"barbarian": {"x": 3, "y": 16}}})
    page.evaluate("import('/js/board3d/board3d.js').then(m => m.setGraphics('light'))")
    page.wait_for_function("b3d.stats().glow === false")
    assert page.evaluate("b3d.stats().fill") > full_fill
    assert page.evaluate("b3d.stats().shadows.torches") == []       # light graphics: no torch casts shadows
    page.evaluate("import('/js/board3d/board3d.js').then(m => m.setGraphics('full'))")
    page.wait_for_function("b3d.stats().glow === true")

    # Particles (issue #135 step 4): sparks on a hit, a dust puff for a kill, a spell's fire. The tests run with
    # reduced motion, so there are no ambient embers and every particle here came from these calls.
    fx = "import('/js/board3d/board3d.js').then(m => m.fx.%s)"
    page.evaluate(fx % "flash(3, 16, '#e0483f')")
    page.wait_for_function("b3d.stats().particles.glow > 0")
    page.evaluate(fx % "burst({x: 3, y: 16})")
    page.wait_for_function("b3d.stats().particles.smoke > 0")
    page.wait_for_function("b3d.stats().particles.glow === 0 && b3d.stats().particles.smoke === 0", timeout=LOAD_3D)
    page.evaluate(fx % "spell({fx: 'fireball', from: [3, 16], at: [6, 16]})")
    page.wait_for_function("b3d.stats().particles.glow > 0")

    choose_view(page, "2d")
    expect(page.locator("#board")).to_be_visible()
    expect(page.locator("#view3dBox")).to_be_hidden()
    assert page.evaluate("b3d.stats().running") is False            # no frame loop while hidden
    assert page.evaluate("localStorage.getItem('bs.boardView')") == "2d"


def test_a_hero_turn_and_a_door_from_the_3d_view(page, live_server):
    """Move highlights from S.options as gold tiles; clicking one walks the hero there step by step; the
    glowing door opens when clicked. The same intents as the 2D board."""
    go_3d(page)
    assert page.evaluate("b3d.stats().reach") == 0                    # nothing to click before the roll
    mcp_merge(live_server.mcp_url, {"turn": {"moveRoll": 8, "moveLeft": 8}})
    page.wait_for_function("b3d.stats().reach > 0")
    assert page.evaluate("b3d.stats().reach") == page.evaluate("S.options.turn.move.ends.length")
    hover = page.evaluate("b3d.screenOf(3.5, 17.5)")
    page.mouse.move(hover["x"], hover["y"])
    sync_api.expect(page.locator(".hover3d")).to_contain_text("Move here")
    click_3d(page, 3.5, 17.5, until="ui.busy || (S.heroes.barbarian.x === 3 && S.heroes.barbarian.y === 17)")
    page.wait_for_function("S.heroes.barbarian.x === 3 && S.heroes.barbarian.y === 17 && !ui.busy")
    assert page.evaluate("S.turn.moveLeft") == 3
    assert page.evaluate("S.options.turn.doors").count("H:3:18") == 1
    click_3d(page, 3.5, 18, 0.45, until="ui.busy || S.doors['H:3:18'] === 'open'")   # the door south of him
    page.wait_for_function("S.doors['H:3:18'] === 'open'")


def test_selecting_and_attacking_a_monster_from_the_3d_view(page, live_server):
    """A monster in reach gets a red ring; clicking its figure selects it for the side panel's attack button."""
    go_3d(page)
    # The Barbarian stands beside the orc, not south of it: there, between it and the camera, his taller figure
    # (1.1 squares since #104, the orc 1.05) took the click meant for the orc.
    mcp_merge(live_server.mcp_url, {"heroes": {"barbarian": {"x": 4, "y": 14}}})
    assert mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [3, 14]})["ok"]
    page.wait_for_function("b3d.state().monsters && b3d.state().monsters.wm1")
    assert page.evaluate("S.options.turn.near").count("wm1") == 1     # next to the Barbarian
    page.wait_for_function("b3d.stats().marks > 0")                  # its red ring
    click_3d(page, 3.5, 14.5, 0.5, until="ui.selected === 'wm1'")
    page.wait_for_function("ui.selected === 'wm1'")
    previous = dice.set_rng(AllSkulls())
    try:
        page.locator("#actions button", has_text="Attack Orc").click()
        page.wait_for_function("S.turn.actionDone === true")
    finally:
        dice.set_rng(previous)
    assert page.evaluate("S.monsters.wm1") is None                    # three skulls, no shields: the orc falls


@pytest.mark.smoke
def test_a_drawing_error_mid_move_does_not_freeze_the_board(page, live_server):
    """Issue #121: render() threw during a move, ui.busy stayed set and every click was ignored from then on. Now
    the move goes on, the footer says what went wrong, and the board takes the next click."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    mcp_merge(live_server.mcp_url, {"turn": {"moveRoll": 8, "moveLeft": 8}})
    page.wait_for_function("S.turn.moveLeft === 8")
    # render() reads ui.lastRound near its end: make it throw while the move holds the board, as a state the board
    # does not expect would. (Before the fix the first throw ended the move and left ui.busy set.)
    page.evaluate("""() => { let v = ui.lastRound; window.drawErrors = 0;
      Object.defineProperty(ui, 'lastRound', { configurable: true, set(x) { v = x; },
        get() { if (ui.busy) { drawErrors++; throw new Error('drawing went wrong'); } return v; } }); }""")
    page.evaluate("async () => { await moveHero('3,17'); }")
    assert page.evaluate("[S.heroes.barbarian.x, S.heroes.barbarian.y, ui.busy]") == [3, 17, False]
    assert page.evaluate("drawErrors") > 0
    page.evaluate("async () => { await openDoor('H:3:18'); }")         # the next click still works
    assert page.evaluate("S.doors['H:3:18']") == "open"


def test_a_zargon_turn_plays_in_the_3d_view(page, live_server):
    """Phase 5 (issue #26): Zargon's move comes with its route (an fx "move" event); the board plays it, then the
    attack, holds for the Defend roll, and starts round 2, with the 3D view on screen. (The page runs with reduced
    motion, so the walking itself is off; the order of events and the end state are what is checked.)"""
    go_3d(page)
    assert mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [4, 17]})["ok"]
    for nxt in ("Dwarf's turn", "Elf's turn", "Wizard's turn", "Type go in Claude"):
        end_turn_and_expect(page, nxt)
    previous = dice.set_rng(AllSkulls())
    try:
        res = mcp_call(live_server.mcp_url, "zargon_turn", {
            "actions": [{"monster": "wm1", "to": [3, 15], "attack": "wizard"}], "narration": "An orc charges!"})
        assert res["ok"], res
        assert page.evaluate("S.fx.ev.map(e => e.type)") == ["move", "mattack"]
        assert page.evaluate("S.fx.ev[0].path.length") == 4                  # three steps: start, two between, end
        page.locator("#cbx button.cbbtn").click()
        sync_api.expect(page.locator("#round")).to_have_text("Round 2")
    finally:
        dice.set_rng(previous)
    assert page.evaluate("[b3d.state().monsters.wm1.x, b3d.state().monsters.wm1.y]") == [3, 15]


def test_the_3d_settings_apply_at_once_and_are_remembered(page, live_server):
    """Phase 8 (issue #29): the 3D options, set on the Settings screen (Menu > Settings; the in-game panel is gone,
    Dave 10 Dec 2026). Light graphics keep only the nearest torches (Dave's laptop: 10 frames a second in full);
    walls, camera speed, torchlight and the painted or simple textures go to the 3D view; all of it, and 3D itself,
    survives a reload."""
    expect = sync_api.expect
    go_3d(page)
    page.wait_for_function("b3d.painted().length === 3", timeout=LOAD_3D)   # the painted textures, by default
    assert page.evaluate("b3d.opt.tex") == "painted"
    expect(page.locator("#set3dBtn")).to_have_count(0)
    open_settings(page)
    pick(page, "stGfx", "light")
    page.wait_for_function("b3d.stats().lightsUsed <= 10 && b3d.stats().lights <= 12")
    pick(page, "stWalls", "low")
    pick(page, "stCam", "1.6")
    page.locator("#stTorch").uncheck()
    pick(page, "stTex", "drawn")
    assert page.evaluate(SETTINGS_NOW) == ["light", "low", False, 1.6, "drawn"]
    assert page.evaluate("b3d.stats().torches") == 0
    back_to_game(page)

    page.reload()
    page.wait_for_function("S && S.board")
    # The parchment opens again only while it is under 45 seconds old (board/cards.js checkNote); on a busy
    # machine getting into 3D takes longer, so close it only if it is up.
    if page.locator("#qnote.open").is_visible():
        page.locator("#qnote").click()
    page.wait_for_function("window.b3d && b3d.stats().dungeon > 0", timeout=LOAD_3D)
    expect(page.locator("#board")).to_be_hidden()                    # still 3D
    assert page.evaluate(SETTINGS_NOW) == ["light", "low", False, 1.6, "drawn"]
    open_settings(page)
    expect_picked(page, "stWalls", "low")
    expect(page.locator("#stTorch")).not_to_be_checked()
    expect_picked(page, "stTex", "drawn")
    back_to_game(page)


def test_the_renderer_choice_is_kept_and_asks_for_a_reload(page, live_server):
    """Issue #135 step 6: Settings > Renderer. The renderer is made once, when the 3D view loads, so another choice
    offers a reload instead of doing nothing; going back to the one in use takes the offer away."""
    expect = sync_api.expect
    go_3d(page)
    assert page.evaluate("b3d.stats().backend") == "webgl"
    open_settings(page)
    show_setting(page, "stRenderer")
    expect_picked(page, "stRenderer", "webgl")
    expect(page.locator("#stRendererNote")).to_contain_text("Drawing with WebGL 2")
    pick(page, "stRenderer", "auto")
    expect(page.locator("#stReload")).to_be_visible()
    assert page.evaluate("localStorage.getItem('bs.renderer')") == "auto"
    pick(page, "stRenderer", "webgl")
    expect(page.locator("#stReload")).to_have_count(0)
    page.evaluate("localStorage.setItem('bs.renderer', 'nonsense')")
    assert page.evaluate("import('/js/renderer.js').then(m => m.rendererChoice())") == "auto"


def test_a_new_browser_starts_in_3d_and_falls_back_to_2d_when_3d_cannot_start(page, live_server):
    """Phase 8 (issue #29): 3D is the default view. If the 3D view cannot start (here its script is blocked), the
    board shows the 2D view with a note, and does not remember 2D, so 3D is tried again next time."""
    expect = sync_api.expect
    if not page.evaluate("!!document.createElement('canvas').getContext('webgl2')"):
        pytest.skip("no WebGL 2 in this headless browser")
    browser = page.context.browser
    for broken in (False, True):
        ctx = browser.new_context(reduced_motion="reduce", viewport={"width": 1400, "height": 900})
        ctx.add_init_script(ON_WEBGL)
        try:
            pg = ctx.new_page()
            if broken:
                pg.route("**/js/board3d/board3d.js", lambda route: route.abort())
            pg.goto(live_server.url)
            expect(pg.locator("#banner")).to_contain_text("Barbarian's turn")
            if not broken:
                pg.wait_for_function("window.b3d && b3d.stats().dungeon > 0", timeout=LOAD_3D)
                expect(pg.locator("#board")).to_be_hidden()
                expect(pg.locator("body")).to_have_class(re.compile(r"\bis3d\b"))
            else:
                expect(pg.locator("#board")).to_be_visible()
                expect(pg.locator("body")).not_to_have_class(re.compile(r"\bis3d\b"))
                expect(pg.locator("#toast .big")).to_have_text("The 3D view could not start")
                expect(pg.locator("#toast .small")).to_contain_text("Menu, Settings")
                assert pg.evaluate("localStorage.getItem('bs.boardView')") is None
        finally:
            ctx.close()


def test_an_empty_room_is_dressed_the_same_every_time_and_furniture_clears_it(page, live_server):
    """Room dressing (models.json "decor"): the Barbarian's start room O (x 1-4, y 14-17) has no furniture in
    Quest 1, so it gets a hanging or two on its walls and maybe a heap of skulls in a corner, all inside the room
    and the same after every rebuild. Furniture in the room takes the dressing away. Only for show: nothing of it
    is in game/state."""
    go_3d(page)
    page.wait_for_function("b3d.decor().length === 4", timeout=LOAD_3D)
    page.wait_for_function("b3d.dressed().length > 0")
    first = page.evaluate("b3d.dressed()")
    assert all(0.9 <= d["x"] <= 5.1 and 13.9 <= d["z"] <= 18.1 for d in first), first
    assert any(d["t"] in ("banner", "chains", "weapon_shield") for d in first)
    page.evaluate("b3d.build()")
    assert page.evaluate("b3d.dressed()") == first
    mcp_merge(live_server.mcp_url, {"furniture": {"t1": {"id": "t1", "t": "table", "x": 2, "y": 15, "w": 2, "h": 1}}})
    page.wait_for_function("b3d.dressed().length === 0")


def test_the_camera_follows_the_hero_whose_turn_it_is(page, live_server):
    """Issue #59: when the turn passes, the camera glides over to the next hero (only the spot it looks at moves).
    With "Camera follows the action" off in Settings it stays where the player left it."""
    go_3d(page)
    page.evaluate("b3d.centerOn(13, 9)")
    page.locator("#actions button", has_text="End turn").click()
    sync_api.expect(page.locator("#banner")).to_contain_text("Dwarf's turn")
    dwarf = page.evaluate("S.heroes.dwarf")
    near = f"(t => Math.hypot(t.x - {dwarf['x'] + .5}, t.z - {dwarf['y'] + .5}) < .2)(b3d.target())"
    page.wait_for_function(near)
    open_settings(page)
    show_setting(page, "stFollow")
    page.locator("#stFollow").uncheck()
    back_to_game(page)
    page.evaluate("b3d.centerOn(13, 9)")
    page.locator("#actions button", has_text="End turn").click()
    sync_api.expect(page.locator("#banner")).to_contain_text("Elf's turn")
    page.wait_for_timeout(900)
    assert page.evaluate("b3d.target()") == {"x": 13, "z": 9}
    assert page.evaluate("JSON.parse(localStorage.getItem('bs.settings3d')).follow") is False


def test_a_room_filled_with_rock_gets_no_dressing(page, live_server):
    """Dave, 9 Dec 2026: at the end of Quest 2 every room counts as seen, and the rooms the quest leaves out of
    play (filled with rock) got hangings and skull heaps floating in the dark. A rock room is not dressed."""
    go_3d(page)
    page.wait_for_function("b3d.decor().length === 4", timeout=LOAD_3D)
    page.wait_for_function("b3d.dressed().length > 0")
    room_o = [f"{x},{y}" for y in range(14, 18) for x in range(1, 5)]
    mcp_merge(live_server.mcp_url, {"board": {"rock": room_o}})
    page.wait_for_function("b3d.dressed().every(d => !(d.x > 0.9 && d.x < 5.1 && d.z > 13.9 && d.z < 18.1))")


def test_every_figure_fits_its_square_and_its_rings_show_round_the_base(page, live_server):
    """Dave, 3 Dec 2026: Verag's broad base hid the ring that shows the monster picked for an attack. A base is
    now at most 0.46 squares across from the centre (the model scaled down if needed), and the rings round a
    figure (selected, in reach, the active hero) start just outside its base."""
    go_3d(page)
    page.wait_for_function("b3d.models().includes('verag') && b3d.models().includes('gargoyle')", timeout=LOAD_3D)
    bases = page.evaluate("b3d.bases()")
    assert max(bases.values()) <= 0.46 + 1e-3, bases
    for key in ("verag", "gargoyle", "dread_warrior", "elf"):
        assert page.evaluate(f"b3d.ringOf('{key}')") > bases[key], key
    assert page.evaluate("b3d.ringOf('elf')") == 0.36                   # small bases keep the old ring


def test_a_reveal_lifts_the_dark_in_the_3d_view(page, live_server):
    """Phase 4 (issue #25): opening the door reveals the corridor beyond under veils that fade away (with motion
    on), and the corridor's open ends shade off into the dark. Nothing unexplored is drawn."""
    go_3d(page)
    page.emulate_media(reduced_motion="no-preference")              # the fixture turns motion off; reveals need it
    assert page.evaluate("b3d.stats().fogEdges") == 0                # room O is closed all round
    mcp_merge(live_server.mcp_url, {"heroes": {"barbarian": {"x": 3, "y": 17}}, "turn": {"moveRoll": 6, "moveLeft": 6}})
    page.wait_for_function("S.heroes.barbarian.y === 17")
    # Counted, not caught: without a graphics card one frame can take longer than the veils last, so a test that
    # looks for them while they are up (once a frame, or on a timer) can miss them (issue #166).
    veils = page.evaluate("b3d.stats().veils")
    page.evaluate("async () => { await openDoor('H:3:18'); }")
    page.wait_for_function(f"b3d.stats().veils > {veils}")          # the veils over the new squares
    page.wait_for_function("b3d.stats().effects === 0")
    assert page.evaluate("b3d.stats().fogEdges") > 0                 # the corridor runs on into the dark
