"""Browser tests of playing the game on the board: a hero round and a Zargon turn, the table playing
Zargon, combat and weapons, traps, Sir Ragnar, death, fog of war, a dropped connection and the keys.

Split out of tests/test_ui_smoke.py (issue #160); the fixtures are in conftest.py, the helpers in ui_helpers.py.
"""

from __future__ import annotations

import re
import time

import pytest

from hqgm import backups, dice

sync_api = pytest.importorskip("playwright.sync_api")

from ui_helpers import LOAD_3D, QUEST1, FixedRolls, back_to_game, end_turn_and_expect, expect_picked, mcp_call, mcp_merge, pick  # noqa: E402


@pytest.mark.smoke
def test_board_plays_a_hero_round_and_a_zargon_turn(page, live_server):
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")

    # Hero turn: Move spends 1 Action and grants the hero's fixed movement allowance (6 sq for the Barbarian).
    page.locator("#actions button", has_text="Move (6 sq)").click()
    page.wait_for_function("S.turn.moveLeft === 6 && S.turn.actionsLeft === 1")

    # M3: the quest map is off limits to the page, and moves and doors go through the server.
    denied = page.evaluate("db.doc('zargon/quest1').get().then(() => 'read', e => e.code)")
    assert denied == "permission-denied"
    expect(page.locator("#qname")).to_have_text("Quest 1: The Trial")
    # M4: the page cannot write game/state at all; a known move budget is set the way Claude would set it.
    assert page.evaluate("db.doc('game/state').merge({round: 9}).then(() => 'wrote', e => e.code)") == "permission-denied"
    mcp_merge(live_server.mcp_url, {"turn": {"moveRoll": 8, "moveLeft": 8, "actionsLeft": 2}})
    page.wait_for_function("S.turn.moveLeft === 8")
    page.evaluate("async () => { await moveHero('3,17'); }")                      # 5 server steps
    assert page.evaluate("[S.heroes.barbarian.x, S.heroes.barbarian.y, S.turn.moveLeft]") == [3, 17, 3]
    page.evaluate("async () => { await openDoor('H:3:18'); }")
    assert page.evaluate("S.doors['H:3:18']") == "open"
    page.evaluate("async () => { await moveHero('3,18'); }")
    assert page.evaluate("S.doors['H:7:18']") == "closed"           # the corridor came into view
    assert page.evaluate("Object.values(S.blocked).map(b => b.id)") == ["b4"]

    # A search resolves at once on the server (8 Dec 2026): its scroll opens and nothing waits for Claude.
    page.locator("#actions button", has_text="Search traps & doors").click()
    expect(page.locator("#qnote.open")).to_be_visible()
    expect(page.locator("#qnTitle")).to_have_text("Traps & Secret Doors")
    expect(page.locator("#requests")).to_be_empty()
    expect(page.locator("#log")).to_contain_text("find no traps or secret doors")
    page.locator("#qnote").click()
    expect(page.locator("#qnote")).to_be_hidden()
    sk = next(m for m in QUEST1["monsters"] if m["id"] == "sk1")
    # A monster on the board, so the round does not skip Malakor's turn.
    mcp_merge(live_server.mcp_url, {"monsters": {"sk1": {
        **sk, "x": 6, "y": 18, "hp": 5, "maxHp": 5, "body": 5, "maxBody": 5,
        "movement": 6, "accuracy": 2, "power": 1, "evasion": 10, "armor": 0}}})

    end_turn_and_expect(page, "Dwarf's turn")
    end_turn_and_expect(page, "Elf's turn")
    end_turn_and_expect(page, "Wizard's turn")
    end_turn_and_expect(page, "Type go in Claude")

    # Malakor's turn: the skeleton walks up the corridor and attacks using v1.4 passive Evasion/Armor.
    previous = dice.set_rng(FixedRolls(d20=18, d6=4))
    try:
        res = mcp_call(live_server.mcp_url, "zargon_turn", {
            "actions": [{"monster": "sk1", "to": [4, 18], "attack": "barbarian"}],
            "narration": "A skeleton rattles out of the dark."})
        assert res["ok"], res
        expect(page.locator("#round")).to_have_text("Round 2")
    finally:
        dice.set_rng(previous)
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    assert page.evaluate("S.heroes.barbarian.hp") == 10                 # 14 - 4 damage (0 Armor)
    expect(page.locator("#log")).to_contain_text("A skeleton rattles out of the dark.")

    # The round-2 backup is written by the server as the round starts; give the file a moment.
    deadline = time.time() + 5
    while True:
        labels = [p.name.rsplit("-", 1)[-1] for p in backups.list_backups(live_server.save)]
        if labels == ["r1.json", "r2.json"] or time.time() > deadline:
            break
        time.sleep(0.05)
    assert labels == ["r1.json", "r2.json"]


def test_zargon_plays_by_himself_when_the_setting_is_on(page, live_server):
    """Issue #105 step 1: switched on in Settings, the last hero's End turn is enough. Malakor plays
    automatically, the orc attacks with passive defense, and round 2 begins."""
    expect = sync_api.expect
    page.locator("#menuBtn").click()
    page.locator("#tsSettingsBtn").click()
    expect_picked(page, "stWho", "app")                              # Claude in the Claude app, by default
    pick(page, "stWho", "table")
    page.wait_for_function("S.autoZargon === true")
    back_to_game(page)
    assert mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [3, 15]})["ok"]
    previous = dice.set_rng(FixedRolls(d20=18, d6=3))
    try:
        for nxt in ("Dwarf's turn", "Elf's turn", "Wizard's turn"):
            end_turn_and_expect(page, nxt)
        page.locator("#actions button", has_text="End turn").click()
        expect(page.locator("#round")).to_have_text("Round 2")
    finally:
        dice.set_rng(previous)
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    page.reload()                                                     # kept in the save, not in this browser
    page.wait_for_function("window.S && S.autoZargon === true")


def test_the_board_recovers_when_the_connection_drops_during_an_action(page, live_server):
    """Issue #72: a request whose socket closed before the reply never settled, so every later action queued
    behind it and the board froze until a reload. Now it fails with "disconnected" and the next one goes through."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    # The next action frame closes the socket instead of going out, as if the network dropped mid-action.
    page.evaluate("""() => {
      const send = WebSocket.prototype.send;
      WebSocket.prototype.send = function (text) {
        if (/"op":"act"/.test(text)) { WebSocket.prototype.send = send; this.close(); return; }
        return send.call(this, text);
      };
    }""")
    page.locator("#actions button", has_text="Move (6 sq)").click()
    expect(page.locator("#status")).to_contain_text("Synced")      # reconnected and resynced
    assert page.evaluate("S.turn.moveLeft || 0") == 0
    page.locator("#actions button", has_text="Move (6 sq)").click()
    page.wait_for_function("S.turn.moveLeft === 6")
    assert page.evaluate("ui.busy") is False


def test_armor_found_mid_quest_is_put_on_from_the_hero_popup(page, live_server):
    """Armor found mid-quest sits in the Backpack; the hero popup offers Equip (1A) on the hero's own turn."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    assert mcp_call(live_server.mcp_url, "gm_adjust", {"patch": {"items": {"barbarian": ["Chainmail"]}},
                                                       "reason": "Test kit."})["ok"]
    armor = page.evaluate("S.heroes.barbarian.armor")
    page.locator('#heroes [data-hero="barbarian"]').click()
    page.locator('#heroModal button[data-wear="0"]').click()
    page.wait_for_function("S.heroes.barbarian.slots && S.heroes.barbarian.slots.body === 'Chainmail'")
    assert page.evaluate("S.heroes.barbarian.armor") == armor + 2
    assert page.evaluate("S.items.barbarian") == []
    expect(page.locator('#heroModal button[data-wear]')).to_have_count(0)


def test_a_fallen_hero_is_offered_a_save_at_the_moment_of_death(page, live_server):
    """When a hero drops to 0 HP with a Potion of Healing (GDD section 3.3), the board offers the immediate
    death save and Let them fall."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    assert mcp_call(live_server.mcp_url, "gm_adjust", {
        "patch": {"items": {"wizard": ["Potion of Healing"]}, "heroes": {"wizard": {"hp": 0, "body": 0}}},
        "reason": "Verag's claws."})["ok"]
    expect(page.locator("#dyingModal")).to_be_visible()
    expect(page.locator("#dyingTitle")).to_have_text("The Wizard has fallen!")
    page.locator("#dyingModal button", has_text="Drink Potion of Healing").click()
    expect(page.locator("#dyingModal")).to_be_hidden()
    page.wait_for_function("S.heroes.wizard.alive === true && S.heroes.wizard.hp === 4")
    # The Dwarf has no Potion of Healing: nothing to ask.
    assert mcp_call(live_server.mcp_url, "gm_adjust", {"patch": {"heroes": {"dwarf": {"hp": 0, "body": 0}}},
                                                       "reason": "A spear."})["ok"]
    page.wait_for_function("S.heroes.dwarf.alive === false")
    page.wait_for_timeout(800)
    expect(page.locator("#dyingModal")).to_be_hidden()
    # Give the Elf a Potion of Healing: asked at death, and let fall this time.
    assert mcp_call(live_server.mcp_url, "gm_adjust", {
        "patch": {"items": {"elf": ["Potion of Healing"]}, "heroes": {"elf": {"hp": 0, "body": 0}}},
        "reason": "An arrow."})["ok"]
    expect(page.locator("#dyingModal button", has_text="Drink Potion of Healing")).to_be_visible()
    page.locator("#dyingModal button", has_text="Let the Elf fall").click()
    expect(page.locator("#dyingModal")).to_be_hidden()
    page.wait_for_function("(S.options.dying || []).length === 0 && S.heroes.elf.alive === false")


def test_a_crossbow_shot_is_offered_without_picking_the_monster(page, live_server):
    """Every monster in reach of the equipped weapon is ringed, and when there is only one it is the target straight away."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    mcp_merge(live_server.mcp_url, {
        "heroes": {"barbarian": {"slots": {"mainHand": "Crossbow", "offHand": None, "body": None, "accessory": None},
                                 "weapon": "Crossbow", "weapons": ["Crossbow"]},
                   "dwarf": {"x": 1, "y": 17}, "elf": {"x": 2, "y": 17}, "wizard": {"x": 3, "y": 17}}})
    assert mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [4, 14]})["ok"]
    page.wait_for_function("Object.keys(S.monsters || {}).length === 1 && S.options.turn.near.length === 1")
    shoot = page.locator("#actions button", has_text="Shoot Orc (Crossbow)")
    expect(shoot).to_be_enabled()
    shoot.click()
    expect(page.locator("#log")).to_contain_text("Barbarian attacks Orc")


def test_the_hero_panel_shows_every_weapon_the_hero_owns(page, live_server):
    """The hero panel shows the 4 Active Equipment slots (Main Hand, Off-Hand, Body, Accessory) and Backpack items."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    mcp_merge(live_server.mcp_url, {
        "heroes": {"wizard": {"slots": {"mainHand": "Staff", "offHand": None, "body": None, "accessory": None},
                              "weapon": "Staff"}},
        "items": {"wizard": ["Dagger"]}})
    page.wait_for_function("(S.items.wizard || []).includes('Dagger')")
    page.locator('#heroes [data-hero="wizard"]').click()
    equip_cells = page.locator("#heroModal .cardgrid").nth(0).locator(".cardcell")
    expect(equip_cells).to_have_count(4)
    expect(equip_cells.nth(0).locator("button.card")).to_have_attribute("data-card", "Staff")
    expect(equip_cells.nth(0).locator(".cap")).to_have_text("Main Hand")
    bag_cells = page.locator("#heroModal .cardgrid").nth(1).locator(".cardcell")
    expect(bag_cells.nth(0).locator("button.card")).to_have_attribute("data-card", "Dagger")


def test_throwing_a_dagger_from_the_board(page, live_server):
    """A hero throws a Dagger at range; it is marked Thrown (auto-recovered out of combat)."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    mcp_merge(live_server.mcp_url, {
        "heroes": {"wizard": {"slots": {"mainHand": "Dagger", "offHand": None, "body": None, "accessory": None},
                              "weapon": "Dagger", "weapons": ["Dagger"]}}})
    assert mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [4, 17]})["ok"]
    end_turn_and_expect(page, "Dwarf's turn")
    end_turn_and_expect(page, "Elf's turn")
    end_turn_and_expect(page, "Wizard's turn")
    page.evaluate("ui.selected = 'wm1'; render();")                  # the same as clicking the orc on the board
    page.locator("#actions button", has_text="Throw Dagger at Orc").click()
    page.wait_for_function("S.turn.actionsLeft === 1")
    assert page.evaluate("S.heroes.wizard.thrownWeapons") == ["Dagger"]
    assert page.evaluate("S.fx.ev[0].a.ranged") is True


def test_a_found_trap_on_the_board_jump_squares_and_disarm(page, live_server):
    """M7 traps: a found trap is drawn, jump landings are offered, and the Dwarf disarms it with a button."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    # A found, unsprung pit east of the Dwarf (2,14), as a search for traps would leave it.
    mcp_merge(live_server.mcp_url, {"traps": {"3,14": {"x": 3, "y": 14, "kind": "pit", "sprung": False}}})
    end_turn_and_expect(page, "Dwarf's turn")
    page.wait_for_function("[...document.querySelectorAll('#board title')].some(t => t.textContent === 'Found: pit trap')")
    previous = dice.set_rng(FixedRolls(d20=15, d6=4))             # 4 succeeds for Dwarf's Dungeon Delver (2-6)
    try:
        page.locator("#actions button", has_text="Move (5 sq)").click()
        page.wait_for_function("S.turn.moveLeft === 5")
        assert sorted(j["to"] for j in page.evaluate("S.options.turn.jumps")) == [[3, 15], [4, 14]]
        assert page.evaluate("S.options.turn.move.ends.includes('3,14') && S.options.turn.move.prev['4,14'] !== '3,14'")
        page.locator("#actions button", has_text="Disarm the pit trap").click()
        page.wait_for_function("S.turn.actionsLeft === 0")
    finally:
        dice.set_rng(previous)
    assert page.evaluate("[S.heroes.dwarf.x, S.heroes.dwarf.y]") == [2, 14]
    assert page.evaluate("Object.keys(S.traps || {}).length") == 0 and page.evaluate("S.trapsGone") == ["3,14"]


def test_sir_ragnar_is_drawn_and_his_escort_moves_him(page, live_server):
    """Sir Ragnar uses fixed v1.4 movement (4 sq) and passive Evasion/Armor defense."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    mcp_merge(live_server.mcp_url, {"allies": {"ragnar": {
        "id": "ragnar", "name": "Sir Ragnar", "x": 3, "y": 14, "hp": 6, "maxHp": 6, "body": 6, "maxBody": 6,
        "movement": 4, "evasion": 10, "armor": 1, "escort": "barbarian", "alive": True}}})
    expect(page.locator('#board g.ally[data-ally="ragnar"]')).to_have_count(1)
    expect(page.locator('#heroes [data-hero="barbarian"] .ally-chip')).to_contain_text("Escorting Sir Ragnar")
    page.locator("#actions button", has_text="Move Sir Ragnar").click()
    page.wait_for_function("S.turn.allyRoll === 4")
    expect(page.locator("#actions button", has_text="Move (6 sq)")).to_have_count(0)   # own turn over
    assert page.evaluate("S.options.turn.ally.ends.includes('3,15')")
    page.locator('#board rect.ally-reach[x="123"][y="603"]').click()                    # square 3,15
    page.wait_for_function("S.allies.ragnar.y === 15 && S.turn.allyLeft === 0")
    assert mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [4, 15]})["ok"]
    end_turn_and_expect(page, "Dwarf's turn")
    end_turn_and_expect(page, "Elf's turn")
    end_turn_and_expect(page, "Wizard's turn")
    end_turn_and_expect(page, "Type go in Claude")
    # The orc crits (nat 20, 2d6 = 12 dmg, ignores Armor) and fells Sir Ragnar immediately.
    previous = dice.set_rng(FixedRolls(d20=20, d6=6))
    try:
        res = mcp_call(live_server.mcp_url, "zargon_turn", {"actions": [{"monster": "wm1", "attack": "ragnar"}]})
        assert res["ok"], res
        expect(page.locator("#round")).to_have_text("Round 2")
    finally:
        dice.set_rng(previous)
    assert page.evaluate("S.allies.ragnar.alive") is False
    expect(page.locator("#log")).to_contain_text("Sir Ragnar has fallen!")


def test_the_quest_button_shows_the_parchment_again(page, live_server):
    """Playtest (Dave, 29 Nov 2026): the quest's story can be read again at any time."""
    expect = sync_api.expect
    page.locator("#questBtn").click()
    expect(page.locator("#qnote.parchment.open")).to_be_visible()
    expect(page.locator("#qnText")).to_contain_text("Tread carefully, my friends.")
    page.locator("#qnote").click()
    expect(page.locator("#qnote")).to_be_hidden()


def test_fog_of_war_covers_what_the_heroes_have_not_explored(page, live_server):
    """Fog of war: only room O (the stairway) is explored at the start; the move highlights stay out of the fog."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    assert page.evaluate("exploredSet().size") == 16                 # room O, 4 x 4
    assert page.locator("#board path.fog").count() == 1
    page.locator("#actions button", has_text="Move (6 sq)").click()
    page.wait_for_function("S.turn.moveLeft === 6")
    assert page.evaluate("S.options.turn.move.ends.every(k => exploredSet().has(k))")


@pytest.mark.smoke
def test_a_named_hero_who_falls_is_called_by_name(page, live_server):
    """Issue #126: since hero names (#98) the fall toast and the dying dialog said "The Borin has fallen!"."""
    expect = sync_api.expect
    page.evaluate("""() => { window.toasts = [];
      new MutationObserver(() => toasts.push(document.querySelector('#toast .big').textContent))
        .observe(document.querySelector('#toast .big'), {childList: true, characterData: true, subtree: true}); }""")
    mcp_merge(live_server.mcp_url, {"heroes": {"elf": {"name": "Lirien"}}, "items": {"elf": ["Potion of Healing"]}})
    page.wait_for_function("S.heroes.elf.name === 'Lirien'")
    assert mcp_call(live_server.mcp_url, "gm_adjust", {"patch": {"heroes": {"elf": {"hp": 0, "body": 0}}},
                                                       "reason": "An arrow."})["ok"]
    expect(page.locator("#dyingTitle")).to_have_text("Lirien has fallen!")
    page.locator("#dyingModal button", has_text="Let Lirien fall").click()
    page.wait_for_function("toasts.includes('Lirien has fallen!')")
    assert not [t for t in page.evaluate("toasts") if "The Lirien" in t]


def test_a_hero_who_falls_to_a_monster_gets_no_rises_banner(page, live_server):
    """Playtest (Dave, 2 Dec 2026): the Elf fell, the board said "has fallen!" and then "rises!". With passive
    defense, her card holds standing until the attack dice land on the battle panel, then falls with no rise toast."""
    expect = sync_api.expect
    page.evaluate("""() => { window.toasts = [];
      new MutationObserver(() => toasts.push(document.querySelector('#toast .big').textContent))
        .observe(document.querySelector('#toast .big'), {childList: true, characterData: true, subtree: true}); }""")
    mcp_merge(live_server.mcp_url, {"heroes": {"elf": {"hp": 1, "body": 1}}})
    assert mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [1, 16]})["ok"]
    for nxt in ("Dwarf's turn", "Elf's turn", "Wizard's turn", "Type go in Claude"):
        end_turn_and_expect(page, nxt)
    previous = dice.set_rng(FixedRolls(d20=20, d6=6))
    try:
        page.emulate_media(reduced_motion="no-preference")     # the dice must roll for the hold to show
        res = mcp_call(live_server.mcp_url, "zargon_turn", {"actions": [{"monster": "wm1", "attack": "elf"}]})
        assert res["ok"], res
        page.wait_for_function("S.heroes.elf.alive === false")
        card = '#heroes [data-hero="elf"]'
        page.wait_for_function(f"document.querySelector('{card}').classList.contains('dead')")
        expect(page.locator("#round")).to_have_text("Round 2")
    finally:
        dice.set_rng(previous)
    assert page.evaluate("S.heroes.elf.alive") is False
    # Toasts queue one after another; the round's toast is queued after the fall's, so wait for it.
    page.wait_for_function("toasts.includes(\"Malakor's turn is over\")", timeout=LOAD_3D)
    toasts = page.evaluate("toasts")
    assert "The Elf has fallen!" in toasts and not [t for t in toasts if "rises" in t], toasts


@pytest.mark.slots
def test_a_right_click_shows_no_browser_menu_except_in_a_text_box(page, live_server):
    """Dave, 10 Dec 2026: a right-click on the action bar opened the browser's menu ("Save Page As...") over the
    game. The board blocks it everywhere but text boxes (the campaign and hero names), which keep it for paste."""
    sync_api.expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    blocked = """sel => {
        const el = document.querySelector(sel);
        const ev = new MouseEvent("contextmenu", { bubbles: true, cancelable: true });
        el.dispatchEvent(ev);
        return ev.defaultPrevented;
    }"""
    for sel in ("#actions button", "#heroes .hero", "#board", "#menuBtn", "body"):
        assert page.evaluate(blocked, sel) is True, sel
    page.locator("#menuBtn").click()
    page.locator("#tsNew").click()
    page.locator("#ncNext").click()
    page.locator("#ncNext").click()
    assert page.evaluate(blocked, "#ncName") is False                  # the campaign name box keeps its menu


def test_shortcut_keys_press_the_action_bar_buttons(page, live_server):
    """Dave, 10 Dec 2026: Space starts Move, Enter ends the turn, a letter for each common action. A key only
    presses its own button on the action bar, so a greyed-out action ignores it; each button shows its key."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    move = page.locator("#actions button[data-key=' ']")
    expect(move).to_contain_text("Space")
    expect(move).to_have_attribute("title", re.compile(r"Move.*\(Space\)"))
    expect(page.locator("#actions button[data-key='Enter']")).to_contain_text("End turn")
    page.keyboard.press("u")                                              # nothing to take back: no effect
    page.keyboard.press("Space")
    page.wait_for_function("S.turn && S.turn.moveLeft > 0")
    page.keyboard.press("Space")                                          # already moving: the key does nothing
    page.keyboard.press("Enter")
    expect(page.locator("#banner")).to_contain_text("Dwarf's turn")
    assert page.evaluate("S.turn.moveLeft || 0") == 0

    page.locator("#menuBtn").click()                                      # the title screen: Enter is Continue,
    expect(page.locator("#tsContinue")).to_be_focused()
    page.keyboard.press("Enter")                                          # its focused button, not End turn
    expect(page.locator("#title")).to_be_hidden()
    expect(page.locator("#banner")).to_contain_text("Dwarf's turn")
    page.locator("#menuBtn").click()
    page.locator("#tsSettingsBtn").click()
    expect(page.locator(".st-keys")).to_contain_text("Space Move")
    expect(page.locator(".st-keys")).to_contain_text("Enter End turn")
    page.keyboard.press("Escape")
    page.locator("#tsContinue").click()
    expect(page.locator("#banner")).to_contain_text("Dwarf's turn")       # Enter on the title did not end a turn


def test_enter_or_space_closes_a_scroll_without_also_ending_the_turn(page, live_server):
    """Dave, 10 Dec 2026: the scrolls (a search result, a quest note) closed only by a click or Escape. Enter and
    Space close them too, and the key that closes a scroll does nothing else (Enter is also End turn)."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    for key in ("Enter", "Space"):
        page.reload()                                                     # the parchment opens again (under 45 s old)
        expect(page.locator("#qnote.open")).to_be_visible()
        expect(page.locator("#qnote .hint")).to_have_text("Click, or press Enter, to close")
        page.keyboard.press(key)
        expect(page.locator("#qnote")).to_be_hidden()
        expect(page.locator("#banner")).to_contain_text("Barbarian's turn")   # no turn ended, no move started
        assert page.evaluate("S.turn.moveLeft || 0") == 0


def test_custom_layout_renders_dynamically_and_hides_unexplored_rooms(page, live_server):
    """Phase 1 flexible map: a custom 12x10 quest resizes the 2D SVG board, omits void floor tiles, keeps
    unexplored rooms out of the browser's game/state, and dynamically reveals them when a door opens."""
    from hqgm.rules import intents as r_intents

    expect = sync_api.expect
    custom_q = {
        "id": 99,
        "name": "Sunken Cavern",
        "goal": "Explore the cavern.",
        "parchment": "",
        "layout": {
            "width": 12,
            "height": 10,
            "theme": "cavern",
            "rooms": {"entry": [[1, 1, 4, 4]], "vault": [[5, 1, 8, 4]]},
            "walls": ["V:3:2"],
            "openEdges": [],
            "void": ["0,0", "11,9"],
        },
        "stairs": {"x": 1, "y": 1},
        "rock": [],
        "doors": [{"key": "V:5:2", "d": "V", "x": 5, "y": 2}],
        "blocked": [],
        "furniture": [],
        "monsters": [{"id": "g1", "t": "goblin", "x": 6, "y": 2}],
        "letters": {},
        "wandering": "goblin",
        "notes": {},
    }
    state = r_intents.new_game(custom_q)
    state["heroes"]["barbarian"]["x"], state["heroes"]["barbarian"]["y"] = 4, 2
    mcp_call(live_server.mcp_url, "write_doc", {"path": "zargon/quest99", "data": custom_q})
    mcp_call(live_server.mcp_url, "write_doc", {"path": "game/state", "data": state})

    page.wait_for_function("S && S.board && S.board.quest === 99")
    expect(page.locator("#board")).to_have_attribute("viewBox", "0 0 480 400")
    # Fog-of-war secrecy: unrevealed room "vault" is NOT in the browser's S.board.layout.rooms.
    assert page.evaluate("'entry' in S.board.layout.rooms && !('vault' in S.board.layout.rooms)") is True
    # Void cell 0,0 is adjacent to explored entry (1,1), so it is excluded from floor rects (12*10 - 1 = 119).
    floor_count = page.locator("#board g[data-layer='floor'] rect").count()
    assert floor_count == 119

    # Open door V:5:2 -> vault is revealed in S.board.layout.rooms and goblin appears.
    page.evaluate("async () => { await openDoor('V:5:2'); }")
    page.wait_for_function("S && S.board && S.board.layout && 'vault' in S.board.layout.rooms")
    assert page.evaluate("'g1' in S.monsters") is True


def test_multi_zone_transition_switches_board_and_preserves_state(page, live_server):
    """Phase 2 multi-zone: clicking a zone transition button moves the whole party to the destination zone,
    resizes the 2D board, updates the quest header, and preserves previous zone state on return."""
    from hqgm.rules import intents as r_intents

    expect = sync_api.expect
    multi_q = {
        "id": 100,
        "name": "Two-Tier Keep",
        "goal": "Explore both floors.",
        "parchment": "",
        "startZone": "upper",
        "zones": {
            "upper": {
                "name": "Upper Keep",
                "layout": {"width": 10, "height": 8, "theme": "dungeon", "rooms": {"entry": [[1, 1, 4, 4]]}},
                "stairs": {"x": 1, "y": 1},
                "rock": [],
                "doors": [],
                "blocked": [],
                "furniture": [],
                "monsters": [],
                "letters": {},
                "notes": {},
                "transitions": [
                    {"id": "down", "x": 3, "y": 2, "toZone": "crypt", "to": [[1, 1], [2, 1], [1, 2], [2, 2]],
                     "label": "Descend to the Crypt", "kind": "stairs"}
                ],
            },
            "crypt": {
                "name": "The Crypt",
                "layout": {"width": 14, "height": 9, "theme": "crypt", "rooms": {"landing": [[1, 1, 5, 4]]}},
                "rock": [],
                "doors": [],
                "blocked": [],
                "furniture": [],
                "monsters": [],
                "letters": {},
                "notes": {},
                "transitions": [
                    {"id": "up", "x": 1, "y": 1, "toZone": "upper", "to": [[3, 2], [2, 2], [3, 3], [2, 3]],
                     "label": "Ascend to Upper Keep", "kind": "portal"}
                ],
            },
        },
        "wandering": "goblin",
        "notes": {},
    }
    state = r_intents.new_game(multi_q)
    state["heroes"]["barbarian"]["x"], state["heroes"]["barbarian"]["y"] = 3, 2
    mcp_call(live_server.mcp_url, "write_doc", {"path": "zargon/quest100", "data": multi_q})
    mcp_call(live_server.mcp_url, "write_doc", {"path": "game/state", "data": state})

    page.wait_for_function("S && S.board && S.board.quest === 100")
    expect(page.locator("#qname")).to_have_text("Quest 100: Two-Tier Keep - Upper Keep")
    expect(page.locator("#board")).to_have_attribute("viewBox", "0 0 400 320")
    # Inactive zone snapshots are never sent to the browser.
    assert page.evaluate("!('zones' in S)") is True

    # Click the transition button -> whole party moves to The Crypt (14x9 -> 560x360).
    page.locator("#actions button", has_text="Descend to the Crypt").click()
    page.wait_for_function("S && S.zone === 'crypt'")
    expect(page.locator("#qname")).to_have_text("Quest 100: Two-Tier Keep - The Crypt")
    expect(page.locator("#board")).to_have_attribute("viewBox", "0 0 560 360")
    assert page.evaluate("[S.heroes.barbarian.x, S.heroes.barbarian.y, S.heroes.dwarf.x, S.heroes.dwarf.y]") == [1, 1, 2, 1]

    # Ascend back to Upper Keep -> board returns to 10x8 (400x320).
    page.locator("#actions button", has_text="Ascend to Upper Keep").click()
    page.wait_for_function("S && S.zone === 'upper'")
    expect(page.locator("#qname")).to_have_text("Quest 100: Two-Tier Keep - Upper Keep")
    expect(page.locator("#board")).to_have_attribute("viewBox", "0 0 400 320")
