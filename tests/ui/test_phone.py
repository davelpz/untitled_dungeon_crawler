"""Browser tests of the phone controller (issue #106, step 1): a phone joins as a hero, shows that hero, defends from
the phone when a monster attacks, and the big screen (the ``page`` fixture's board) follows on the same server. Step 4:
the big screen marks the heroes played from a phone and opens the join panel. Step 2: the hero's turn from the phone
(roll to move, attack with thrown dice, the Potion of Battle, search, ask Zargon, end the turn).

The phone is a second browser context in the same browser: a phone-sized window with touch, as Playwright's mobile
emulation gives it. The server side (the page is served, loads no 3D, every figure has a portrait) is
tests/test_phone_server.py.
"""

from __future__ import annotations

import pytest

from hqgm import dice

sync_api = pytest.importorskip("playwright.sync_api")

from ui_helpers import ACTION_TIMEOUT, AllSkulls, end_turn_and_expect, mcp_merge  # noqa: E402

PHONE = {"viewport": {"width": 390, "height": 844}, "device_scale_factor": 2, "has_touch": True, "is_mobile": True}
_OPEN: list = []                # the phone contexts a test opened, closed after it (close_phones)


@pytest.fixture(autouse=True)
def close_phones():
    """Close every phone a test opened. Left open, the earlier tests' phones kept running (and animating) in the same
    browser, and now and then a later test's dice never landed."""
    yield
    while _OPEN:
        try:
            _OPEN.pop().close()
        except Exception:      # already gone with the browser
            pass


def open_phone(page, live_server, heroes=None, **ctx):
    """A phone beside the big screen: a new context in the same browser, on /phone. ``heroes``: already joined
    (remembered on the phone, as after a reload), else it opens on the join screen. ``ctx``: another device than a
    phone (a tablet). Returns (phone page, the URLs it asked for, its script errors)."""
    c = page.context.browser.new_context(**(ctx or PHONE))
    _OPEN.append(c)
    if heroes:
        c.add_init_script(f"localStorage.setItem('bs.phone.heroes', JSON.stringify({heroes!r}))")
    ph = c.new_page()
    ph.set_default_timeout(ACTION_TIMEOUT)
    seen: list[str] = []
    errors: list[str] = []
    ph.on("request", lambda r: seen.append(r.url))
    ph.on("pageerror", lambda e: errors.append(str(e)))
    ph.goto(live_server.url + "phone")
    return ph, seen, errors


def attack(live_server, page, hero: str, hits: int = 2) -> None:
    """Zargon's turn leaves an attack on ``hero`` waiting for its defense: an orc beside them, and the pending entry."""
    h = page.evaluate(f"S.heroes.{hero}")
    mcp_merge(live_server.mcp_url, {
        "phase": "zargon", "active": None,
        "monsters": {"or9": {"id": "or9", "t": "orc", "x": h["x"] + 1, "y": h["y"], "body": 1, "maxBody": 1,
                             "attack": 3, "defend": 2, "move": 8, "mind": 2}},
        "pending": [{"id": "p9", "mid": "or9", "hero": hero, "hits": hits}]})


def test_a_phone_joins_as_the_dwarf_and_defends_while_the_big_screen_follows(page, live_server):
    expect = sync_api.expect
    ph, seen, errors = open_phone(page, live_server)
    # Join: the party as portraits; nothing to play until a hero is ticked.
    expect(ph.locator(".jtile")).to_have_count(4)
    expect(ph.locator(".jhead p")).to_contain_text("The Trial")
    expect(ph.locator('[data-act="join"]')).to_be_disabled()
    ph.locator('.jtile[data-hero="dwarf"]').tap()
    expect(ph.locator('[data-act="join"]')).to_have_text("Play as Dwarf")
    ph.locator('[data-act="join"]').tap()
    # My hero: the card, whose turn it is, what they carry.
    expect(ph.locator(".hhead .name")).to_have_text("Dwarf")
    expect(ph.locator(".banner")).to_contain_text("Barbarian's turn")
    expect(ph.locator(".banner")).to_contain_text("You play next")
    expect(ph.locator(".pips .body")).to_have_text("7")
    expect(ph.locator(".cardbtn .cap")).to_contain_text(["Shortsword"])
    assert ph.evaluate("localStorage.getItem('bs.phone.heroes')") == '["dwarf"]'
    # A card opens full size and closes again.
    ph.locator(".cardbtn").first.tap()
    expect(ph.locator("#cardview img.big")).to_have_attribute("alt", "Shortsword")
    ph.locator('[data-act="cardclose"]').tap()
    expect(ph.locator("#cardview")).to_be_hidden()

    # An orc attacks the Dwarf: the phone flashes red, the Orc's two skulls drop in, and the Dwarf's two Defend dice
    # wait on the tray; they wake a moment later (the big screen plays the blow first).
    previous = dice.set_rng(AllSkulls())
    try:
        attack(live_server, page, "dwarf", hits=2)
        expect(ph.locator(".defend .foe .who b")).to_have_text("The Orc attacks you")
        expect(ph.locator("#flash")).to_have_class("on attack")
        expect(ph.locator(".foedice .die")).to_have_count(2)
        expect(ph.locator(".tray .d3")).to_have_count(2)
        expect(ph.locator(".trayhint")).to_contain_text("Hold your 2 Defend dice")
        # Hold the dice, then flick them up the tray: the defense goes to the server as they leave the hand.
        box = ph.locator(".tray").bounding_box()
        x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] * 0.7
        ph.mouse.move(x, y)
        ph.mouse.down()
        for i in range(1, 5):
            ph.mouse.move(x + i * 5, y - i * 40)
        ph.mouse.up()
        # The dice land on the server's roll (every die a skull, so no shield), then both skulls strike: 2 Body.
        expect(ph.locator(".tray .d3.landed.skull")).to_have_count(2)
        expect(ph.locator(".tray .pop.on")).to_contain_text("-2")
        expect(ph.locator(".defend .me .heart.lost")).to_have_count(2)
    finally:
        dice.set_rng(previous)
    # The big screen follows: the defense happened on the server, the attack is gone.
    page.wait_for_function("S.heroes.dwarf.body === 5 && !(S.pending || []).length")
    ph.locator('[data-act="back"]').tap()
    expect(ph.locator(".pips .body")).to_have_text("5")
    expect(ph.locator(".feed")).to_contain_text("loses 2 Body")

    # A reload goes straight back to the hero (remembered on the phone), and does not replay the old defense.
    ph.reload()
    expect(ph.locator(".screen.hero")).to_be_visible()
    expect(ph.locator(".screen.defend")).to_have_count(0)
    expect(ph.locator("#tapsound")).to_be_visible()          # a reload needs a tap before the phone can sound
    # The phone loaded no 3D: no three.js, no models.
    assert not [u for u in seen if u.endswith(".glb") or "/vendor/three/" in u or "/board3d/" in u], seen
    assert not errors, errors


def test_a_defense_rolled_on_the_big_screen_is_thrown_on_the_phone_too(page, live_server):
    """The mouse defends for the Dwarf on the big screen: the phone's dice throw themselves onto that roll, with the
    Roll button (the way to throw without a flick) gone, and the outcome plays."""
    expect = sync_api.expect
    ph, _, errors = open_phone(page, live_server, heroes=["dwarf"])
    expect(ph.locator(".hhead .name")).to_have_text("Dwarf")
    previous = dice.set_rng(AllSkulls())
    try:
        attack(live_server, page, "dwarf", hits=1)
        expect(ph.locator(".rollbtn")).to_be_enabled()
        page.evaluate("import('/js/board/core.js').then(m => m.act('defend', {pid: 'p9'}))")
        expect(ph.locator(".tray .d3.landed.skull")).to_have_count(2)
        expect(ph.locator(".rollbtn")).to_be_hidden()
        expect(ph.locator(".tray .pop.on")).to_contain_text("-1")
    finally:
        dice.set_rng(previous)
    # Back to the hero by the Back button (it also goes back by itself after a few seconds).
    ph.locator('[data-act="back"]').tap()
    expect(ph.locator(".pips .body")).to_have_text("6")
    assert not errors, errors


def test_a_phone_only_offers_its_own_heroes_defense(page, live_server):
    """The Elf's phone shows nothing to press when the Dwarf is attacked; the big screen still has the Defend button."""
    expect = sync_api.expect
    ph, _, errors = open_phone(page, live_server, heroes=["elf"])
    expect(ph.locator(".hhead .name")).to_have_text("Elf")
    attack(live_server, page, "dwarf")
    expect(ph.locator(".banner")).to_contain_text("Zargon's turn")
    expect(ph.locator(".screen.defend")).to_have_count(0)
    expect(ph.locator("#flash")).not_to_have_class("on attack")
    assert not errors, errors


def test_one_phone_plays_two_heroes_and_is_called_when_one_of_them_starts(page, live_server):
    expect = sync_api.expect
    ph, _, errors = open_phone(page, live_server)
    ph.locator('.jtile[data-hero="dwarf"]').tap()
    ph.locator('.jtile[data-hero="elf"]').tap()
    expect(ph.locator('[data-act="join"]')).to_have_text("Play as Dwarf and Elf")
    ph.locator('[data-act="join"]').tap()
    expect(ph.locator(".tab")).to_have_count(2)
    ph.locator('.tab[data-hero="elf"]').tap()
    expect(ph.locator(".hhead .name")).to_have_text("Elf")
    expect(ph.locator(".orn", has_text="Spells")).to_be_visible()     # the Elf casts: her spell cards show
    # The Barbarian ends his turn on the big screen: the Dwarf starts, so the phone flashes gold and shows his turn.
    end_turn_and_expect(page, "Dwarf's turn")
    expect(ph.locator(".screen.turn .banner.mine")).to_contain_text("Your turn")
    expect(ph.locator('.tab.on[data-hero="dwarf"]')).to_be_visible()
    expect(ph.locator("#flash")).to_have_class("on turn")
    expect(ph.locator('.tab[data-hero="dwarf"] .dot')).to_be_visible()
    # Change hero from the menu: back to the join screen with both still ticked.
    ph.locator('[data-act="menu"]').tap()
    ph.locator('[data-act="change"]').tap()
    expect(ph.locator(".jtile.on")).to_have_count(2)
    assert not errors, errors


def test_a_tablet_held_sideways_shows_the_hero_sheet_beside_the_cards(page, live_server):
    expect = sync_api.expect
    ph, _, errors = open_phone(page, live_server, heroes=["wizard"],
                       viewport={"width": 1180, "height": 820}, has_touch=True)
    expect(ph.locator(".screen.hero")).to_be_visible()
    assert ph.evaluate("getComputedStyle(document.querySelector('.screen.hero')).flexDirection") == "row"
    cols = ph.locator(".screen.hero > .col")
    a, b = cols.nth(0).bounding_box(), cols.nth(1).bounding_box()
    assert a and b and b["x"] > a["x"] + a["width"] - 1       # side by side
    assert not errors, errors


def test_the_big_screen_shows_who_plays_from_a_phone_and_how_to_join(page, live_server):
    """Step 4: a phone's hero is marked on the big screen's hero card and in the Phones panel, which has the
    address phones open (no QR code here: the test server answers only this computer, and the panel says so)."""
    expect = sync_api.expect
    expect(page.locator("#phonesBtn .pcount")).to_have_count(0)
    ph, _, errors = open_phone(page, live_server, heroes=["dwarf"])
    expect(ph.locator(".hhead .name")).to_have_text("Dwarf")
    expect(page.locator('#heroes .hero[data-hero="dwarf"] .onphone').first).to_be_attached()
    expect(page.locator('#heroes .hero[data-hero="elf"] .onphone')).to_have_count(0)
    expect(page.locator("#phonesBtn .pcount")).to_have_text("1")
    page.locator("#phonesBtn").click()
    panel = page.locator("#phonesPanel")
    expect(panel.locator('.pj-row[data-hero="dwarf"] .pj-tag')).to_have_text("On a phone")
    expect(panel.locator('.pj-row[data-hero="elf"] .pj-tag')).to_have_text("This screen")
    expect(panel.locator(".pj-scan")).to_contain_text("--host 0.0.0.0")
    # Joining a second hero from the menu updates the big screen at once.
    ph.locator('[data-act="menu"]').tap()
    ph.locator('[data-act="change"]').tap()
    ph.locator('.jtile[data-hero="elf"]').tap()
    ph.locator('[data-act="join"]').tap()
    expect(panel.locator('.pj-row[data-hero="elf"] .pj-tag')).to_have_text("On a phone")
    page.keyboard.press("Escape")
    expect(panel).to_be_hidden()
    # The phone goes away (its page closes): the marks go with it.
    ph.context.close()
    expect(page.locator("#heroes .onphone")).to_have_count(0)
    expect(page.locator("#phonesBtn .pcount")).to_have_count(0)
    assert not errors, errors


def test_a_phone_lets_its_heroes_go(page, live_server):
    """A phone playing several heroes unticks some in "Change heroes", Cancel changes nothing, and "Stop playing on
    this phone" frees every hero: the big screen stops marking them and the phone is back on Choose your hero."""
    expect = sync_api.expect
    ph, _, errors = open_phone(page, live_server, heroes=["barbarian", "dwarf", "elf", "wizard"])
    expect(page.locator("#heroes .hero:has(.onphone)")).to_have_count(4)
    # Untick two, keep two.
    ph.locator('[data-act="menu"]').tap()
    ph.locator('[data-act="change"]').tap()
    expect(ph.locator(".jtile.on")).to_have_count(4)
    ph.locator('.jtile[data-hero="elf"]').tap()
    ph.locator('.jtile[data-hero="wizard"]').tap()
    expect(ph.locator('[data-act="join"]')).to_have_text("Play as Barbarian and Dwarf")
    ph.locator('[data-act="join"]').tap()
    expect(page.locator("#heroes .hero:has(.onphone)")).to_have_count(2)
    expect(page.locator('#heroes .hero[data-hero="elf"] .onphone')).to_have_count(0)
    # Cancel leaves things as they were, even after unticking.
    ph.locator('[data-act="menu"]').tap()
    ph.locator('[data-act="change"]').tap()
    ph.locator('.jtile[data-hero="dwarf"]').tap()
    ph.locator('[data-act="joincancel"]').tap()
    expect(ph.locator(".tabs, .hhead").first).to_be_visible()
    expect(page.locator("#heroes .hero:has(.onphone)")).to_have_count(2)
    # Stop playing on this phone: every hero goes, and the phone forgets them (a reload would not bring them back; not
    # reloaded here, because open_phone's setup script would put the four heroes back on every load).
    ph.locator('[data-act="menu"]').tap()
    ph.locator('[data-act="change"]').tap()
    ph.locator('[data-act="leave"]').tap()
    expect(ph.locator(".screen.join")).to_be_visible()
    expect(ph.locator(".jtile.on")).to_have_count(0)
    expect(ph.locator('[data-act="leave"]')).to_have_count(0)        # nothing left to stop playing
    expect(page.locator("#heroes .hero:has(.onphone)")).to_have_count(0)
    assert ph.evaluate("localStorage.getItem('bs.phone.heroes')") == "[]"
    assert not errors, errors


# ---------- step 2: the hero's turn from the phone ----------

def dwarf_turn(live_server, page, monster: bool = True, **extra) -> None:
    """The Dwarf's turn, nothing done yet; with ``monster``, an orc right beside him (east)."""
    h = page.evaluate("S.heroes.dwarf")
    st = {"phase": "heroes", "active": "dwarf", "pending": [],
          "turn": {"hero": "dwarf", "moveRoll": None, "moveLeft": 0, "actionDone": False, "moved": False}, **extra}
    if monster:
        st["monsters"] = {"or9": {"id": "or9", "t": "orc", "x": h["x"] + 1, "y": h["y"], "body": 1, "maxBody": 1,
                                  "attack": 3, "defend": 2, "move": 8, "mind": 2}}
        st["seenM"] = ["or9"]
    mcp_merge(live_server.mcp_url, st)


def throw_dice(ph) -> None:
    """Hold the dice on the tray and flick them up, as a player does."""
    box = ph.locator(".tray").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] * 0.7
    ph.mouse.move(x, y)
    ph.mouse.down()
    for i in range(1, 5):
        ph.mouse.move(x + i * 5, y - i * 40)
    ph.mouse.up()


def test_my_turn_on_the_phone_rolls_to_move_attacks_with_thrown_dice_and_ends(page, live_server):
    expect = sync_api.expect
    ph, _, errors = open_phone(page, live_server, heroes=["dwarf"])
    expect(ph.locator(".hhead .name")).to_have_text("Dwarf")
    previous = dice.set_rng(AllSkulls())                  # red dice all 1s; combat dice all skulls
    try:
        dwarf_turn(live_server, page)
        # My turn: the banner, Roll to move, and only what the Dwarf can do now (an orc beside him: Attack; a monster
        # in the room: no Search, with the server's reason).
        expect(ph.locator(".screen.turn .banner.mine")).to_contain_text("Your turn")
        expect(ph.locator('.tile[data-act="attack"]')).to_contain_text("The Orc beside you")
        expect(ph.locator('.tile[data-act="search"]')).to_have_count(0)
        expect(ph.locator(".why")).not_to_be_empty()
        ph.locator('[data-act="roll"]').tap()
        # The red dice roll across the whole screen, land on the server's roll (two 1s), and the total pops up; then the
        # turn shows the squares to walk.
        expect(ph.locator("#rollfx .d3.red")).to_have_count(2)
        expect(ph.locator('#rollfx .d3.red.landed[data-face="1"]')).to_have_count(2)
        expect(ph.locator("#rollfx .total b")).to_have_text("2")
        expect(ph.locator("#rollfx")).to_be_hidden()
        # Rolled here, so the map opens to walk: the orc beside him is a target; Actions goes back to the turn.
        expect(ph.locator(".screen.map .mt small")).to_contain_text("2 of 2 squares left")
        expect(ph.locator('[data-act="maptarget"][data-mid="or9"]')).to_have_count(1)
        ph.locator('.row2 [data-act="mapclose"]').tap()
        expect(ph.locator(".panel.moved")).to_contain_text("2 squares left")
        expect(ph.locator(".panel.moved .rdie")).to_have_text(["1", "1"])
        page.wait_for_function("S.turn.moveRoll === 2")              # the big screen has the roll too
        # Attack: the sheet names the orc and the weapon with its dice; Roll opens the Attack screen with 2 dice.
        ph.locator('.tile[data-act="attack"]').tap()
        expect(ph.locator("#sheet .foehead h1")).to_have_text("Attack the Orc")
        expect(ph.locator("#sheet .wpn.on")).to_contain_text("2 Attack dice")
        ph.locator('[data-act="attackgo"]').tap()
        expect(ph.locator("#sheet")).to_be_hidden()
        expect(ph.locator(".attack.live .tray .d3")).to_have_count(2)
        expect(ph.locator(".trayhint")).to_contain_text("flick them at the Orc")
        throw_dice(ph)
        # Both dice land on skulls; the orc's Defend dice (skulls too) block nothing; it falls.
        expect(ph.locator(".tray .d3.landed.skull")).to_have_count(2)
        expect(ph.locator(".attack .foedice .die")).to_have_count(2)
        expect(ph.locator(".tray .pop.on")).to_contain_text("Slain!")
    finally:
        dice.set_rng(previous)
    page.wait_for_function("!(S.monsters || {}).or9 && S.turn.actionDone")
    # Back at the turn: the action is taken, so only Ask Zargon is left; End turn passes to the Elf.
    ph.locator('[data-act="back"]').tap()
    expect(ph.locator(".screen.turn .banner.mine")).to_contain_text("Action taken")
    expect(ph.locator('.tile[data-act="attack"]')).to_have_count(0)
    ph.locator('[data-act="end"]').tap()
    page.wait_for_function("S.active === 'elf'")
    expect(ph.locator(".screen.hero .banner")).to_contain_text("Elf's turn")
    assert not errors, errors


def test_an_attack_made_on_the_big_screen_is_thrown_on_the_phone_too(page, live_server):
    expect = sync_api.expect
    ph, _, errors = open_phone(page, live_server, heroes=["dwarf"])
    expect(ph.locator(".hhead .name")).to_have_text("Dwarf")
    previous = dice.set_rng(AllSkulls())
    try:
        dwarf_turn(live_server, page)
        expect(ph.locator(".screen.turn")).to_be_visible()
        page.evaluate("import('/js/board/core.js').then(m => m.act('attack', {hero: 'dwarf', monster: 'or9'}))")
        expect(ph.locator(".attack.live .tray .d3.landed.skull")).to_have_count(2)
        expect(ph.locator(".rollbtn")).to_be_hidden()
        expect(ph.locator(".tray .pop.on")).to_contain_text("Slain!")
    finally:
        dice.set_rng(previous)
    assert not errors, errors


def test_the_potion_of_battle_lets_the_phone_keep_or_reroll_the_attack(page, live_server):
    """With a Potion of Battle the attack stops after the roll: the dice land and wait, the player keeps them (or
    rerolls), and only then does the monster defend."""
    expect = sync_api.expect
    ph, _, errors = open_phone(page, live_server, heroes=["dwarf"])
    expect(ph.locator(".hhead .name")).to_have_text("Dwarf")
    previous = dice.set_rng(AllSkulls())
    try:
        dwarf_turn(live_server, page, items={"dwarf": ["Potion of Battle"]})
        ph.locator('.tile[data-act="attack"]').tap()
        ph.locator('[data-act="attackgo"]').tap()
        ph.locator(".attack .rollbtn").tap()                         # the Roll button throws without a flick
        expect(ph.locator(".attack .me .choose")).to_be_visible()
        expect(ph.locator('[data-act="keep"]')).to_have_text("Keep 2")
        page.wait_for_function("!!S.turn.attackRoll && !!(S.monsters || {}).or9")      # the orc has not defended
        ph.locator('[data-act="keep"]').tap()
        expect(ph.locator(".tray .pop.on")).to_contain_text("Slain!")
    finally:
        dice.set_rng(previous)
    page.wait_for_function("!(S.monsters || {}).or9 && !S.turn.attackRoll")
    assert page.evaluate("S.items.dwarf") == ["Potion of Battle"]    # kept, not drunk
    assert not errors, errors


def test_the_phone_searches_and_asks_zargon(page, live_server):
    expect = sync_api.expect
    ph, _, errors = open_phone(page, live_server, heroes=["dwarf"])
    expect(ph.locator(".hhead .name")).to_have_text("Dwarf")
    dwarf_turn(live_server, page, monster=False)
    # Ask Zargon: the question goes to the server as the "other" request and waits for him.
    expect(ph.locator('.tile[data-act="ask"]')).to_have_count(0)     # not a tile: a small button under the cards
    ph.locator('.askz[data-act="ask"]').tap()
    ph.locator("#askText").fill("Can I jump over the table?")
    ph.locator('[data-act="asksend"]').tap()
    expect(ph.locator("#sheet")).to_be_hidden()
    page.wait_for_function("(S.requests || []).some(r => r.hero === 'dwarf' && r.kind === 'other')")
    expect(ph.locator(".waitz")).to_contain_text("Can I jump over the table?")
    # Search: the sheet offers the three searches; the server takes one as the action.
    ph.locator('.tile[data-act="search"]').tap()
    expect(ph.locator("#sheet .srow")).to_have_count(3)
    ph.locator('#sheet [data-kind="traps"]').tap()
    expect(ph.locator("#sheet")).to_be_hidden()
    page.wait_for_function("S.turn.actionDone || (S.requests || []).some(r => r.hero === 'dwarf' && r.kind === 'traps')")
    expect(ph.locator('.tile[data-act="search"]')).to_have_count(0)
    assert not errors, errors


def _walk_target(page, n: int) -> str:
    """A square the active hero can end a move on, ``n`` squares away along the server's path (options turn.move)."""
    return page.evaluate("""n => {
      const m = S.options.turn.move, h = S.heroes[S.active], from = h.x + "," + h.y;
      const len = k => { let i = 0; while (k && k !== from) { k = m.prev[k]; i++; } return i; };
      return m.ends.find(k => len(k) === n);
    }""", n)


def test_the_phone_walks_the_hero_on_the_map(page, live_server):
    expect = sync_api.expect
    ph, _, errors = open_phone(page, live_server, heroes=["dwarf"])
    previous = dice.set_rng(AllSkulls())                  # the red dice roll 1 and 1: two squares
    try:
        dwarf_turn(live_server, page, monster=False)
        ph.locator('[data-act="roll"]').tap()
        expect(ph.locator(".screen.map .mt small")).to_contain_text("2 of 2 squares left")
    finally:
        dice.set_rng(previous)
    k = _walk_target(page, 2)
    assert k, "no square two steps away"
    # One tap picks the square: the path and its length show; Walk sends one step per square.
    ph.locator(f'[data-act="mappick"][data-k="{k}"]').tap()
    expect(ph.locator(".panel.pick")).to_contain_text("Walk 2 squares")
    ph.locator('[data-act="mapwalk"]').tap()
    x, y = map(int, k.split(","))
    page.wait_for_function(f"S.heroes.dwarf.x === {x} && S.heroes.dwarf.y === {y} && S.turn.moveLeft === 0")
    expect(ph.locator(".screen.map .mt small")).to_contain_text("0 of 2 squares left")
    expect(ph.locator('[data-act="mappick"]')).to_have_count(0)
    # The zoom buttons change how much of the dungeon shows.
    before = ph.locator("svg.minimap").get_attribute("viewBox")
    ph.locator('[data-act="zoomout"]').tap()
    expect(ph.locator("svg.minimap")).not_to_have_attribute("viewBox", before)
    assert not errors, errors


def test_the_map_opens_a_door_and_picks_a_monster_to_attack(page, live_server):
    expect = sync_api.expect
    ph, _, errors = open_phone(page, live_server, heroes=["dwarf"])
    # The Dwarf beside a closed door the rules let him open (options turn.doors), with an orc in reach.
    doors = page.evaluate("Object.keys(S.doors || {}).filter(k => S.doors[k] === 'closed')")
    spot = None
    for key in doors:
        d, x, y = key.split(":")
        x, y = int(x), int(y)
        for sx, sy in ((x - 1, y), (x, y)) if d == "V" else ((x, y - 1), (x, y)):
            dwarf_turn(live_server, page, monster=False, heroes={"dwarf": {"x": sx, "y": sy}})
            page.wait_for_function(f"S.heroes.dwarf.x === {sx} && S.heroes.dwarf.y === {sy}")
            if page.evaluate(f"(S.options.turn.doors || []).includes({key!r})"):
                spot = (key, sx, sy)
                break
        if spot:
            break
    assert spot, "no door the Dwarf can open"
    key, sx, sy = spot
    ph.locator('[data-act="menu"]').first.tap()
    ph.locator('[data-act="openmap"]').tap()
    expect(ph.locator(".screen.map.mine")).to_be_visible()
    # The door: gold-edged, one tap opens it on the server.
    ph.locator(f'[data-act="mapdoor"][data-key="{key}"]').tap()
    page.wait_for_function(f"S.doors[{key!r}] === 'open'")
    expect(ph.locator(f'[data-act="mapdoor"][data-key="{key}"]')).to_have_count(0)
    # A monster in reach: tapping it opens the attack sheet on it. (A square beside him the rules call in reach: not
    # through a wall, not another hero's.)
    h = page.evaluate("S.heroes.dwarf")
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        orc = {"id": "or9", "t": "orc", "x": h["x"] + dx, "y": h["y"] + dy, "body": 1, "maxBody": 1,
               "attack": 3, "defend": 2, "move": 8, "mind": 2}
        mcp_merge(live_server.mcp_url, {"monsters": {"or9": orc}, "seenM": ["or9"]})
        page.wait_for_function(f"S.monsters.or9 && S.monsters.or9.x === {h['x'] + dx} && S.monsters.or9.y === {h['y'] + dy}")
        if page.evaluate("(S.options.turn.near || []).includes('or9')"):
            break
    else:
        raise AssertionError("no square beside the Dwarf for the orc")
    ph.locator('[data-act="maptarget"][data-mid="or9"]').tap()
    expect(ph.locator("#sheet .foehead h1")).to_have_text("Attack the Orc")
    assert not errors, errors


def test_the_phone_gives_a_card_to_another_hero_on_its_turn(page, live_server):
    expect = sync_api.expect
    ph, _, errors = open_phone(page, live_server, heroes=["dwarf"])
    dwarf_turn(live_server, page, monster=False)
    weapon = page.evaluate("S.heroes.dwarf.weapon")
    assert weapon, "the Dwarf carries no weapon"
    # The weapon's card, full size: on his turn it can be given; the other heroes show as portraits.
    ph.locator(f'.screen.turn .cardbtn[aria-label^="{weapon}"]').tap()
    expect(ph.locator("#cardview")).to_be_visible()
    ph.locator('[data-act="giveopen"]').tap()
    expect(ph.locator('[data-act="giveto"]')).to_have_count(3)
    ph.locator('[data-act="giveto"][data-hero="barbarian"]').tap()
    page.wait_for_function(f"(S.heroes.barbarian.weapons || []).includes({weapon!r})")
    expect(ph.locator("#cardview")).to_be_hidden()
    # Not his turn any more: the cards show, with nothing to give.
    page.evaluate("db.act('end_turn', {hero: 'dwarf'})")
    page.wait_for_function("S.active !== 'dwarf'")
    expect(ph.locator(".screen.hero")).to_be_visible()
    cards = ph.locator(".screen.hero .cardbtn")
    if cards.count():
        cards.first.tap()
        expect(ph.locator("#cardview")).to_be_visible()
        expect(ph.locator('[data-act="giveopen"]')).to_have_count(0)
    assert not errors, errors
