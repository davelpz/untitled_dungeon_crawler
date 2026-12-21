"""Browser tests of spells on the board: hero and Dread spells cast, their cards, what the board holds
back until a spell lands, lasting looks, Firestorm, Lightning Bolt, summons and Escape, the Genie, and spell fire.

Split out of tests/test_ui_smoke.py (issue #160); the fixtures are in conftest.py, the helpers in ui_helpers.py.
"""

from __future__ import annotations

import pytest

from hqgm import dice

sync_api = pytest.importorskip("playwright.sync_api")

from ui_helpers import (  # noqa: E402
    LOAD_3D,
    FixedRolls,
    cast_spell_on,
    choose_view,
    dismiss_card,
    end_turn_and_expect,
    go_3d,
    keep_cards_up,
    mcp_call,
    mcp_merge,
    wait_until,
)


def test_spells_and_items_from_the_board(page, live_server):
    """M6: the spell picker + two-step board targeting, Use/Give in the hero popup, and effect badges."""
    keep_cards_up(page)
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    assert mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [4, 17]})["ok"]      # wm1
    assert mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [4, 14]})["ok"]      # wm2
    assert mcp_call(live_server.mcp_url, "gm_adjust", {
        "patch": {"items": {"wizard": ["Potion of Strength", "Potion of Defense"]},
                  "heroes": {"barbarian": {"x": 4, "y": 16}}},
        "reason": "Test kit."})["ok"]

    end_turn_and_expect(page, "Dwarf's turn")
    end_turn_and_expect(page, "Elf's turn")
    end_turn_and_expect(page, "Wizard's turn")

    # Spell picker + two-step board targeting: Tempest on wm2.
    cast_spell_on(page, "Tempest", "wm2", "monster")
    dismiss_card(page, "Tempest")
    assert page.evaluate("S.monsters.wm2.actionsPenalty") == 1
    assert page.evaluate("S.heroes.wizard.cooldowns.Tempest") == 4
    # On cooldown: the card is stamped and cannot be picked again this turn.
    page.evaluate("openSpells()")
    expect(page.locator('#spellModal [data-spell="Tempest"]')).to_be_disabled()
    page.evaluate("closeSpells()")

    # Hero popup: drink the Potion of Strength, give the Potion of Defense to the Elf.
    page.locator('#heroes [data-hero="wizard"]').click()
    page.locator('#heroModal button[data-use="0"]').click()
    dismiss_card(page, "Potion of Strength")
    expect(page.locator("#heroModal .fxchip")).to_contain_text("+2d6 Power")
    page.locator('#heroModal button[data-give="0"]').click()
    page.locator("#heroModal button.tgt", has_text="Elf").click()
    page.wait_for_function("S.items.elf && S.items.elf.includes('Potion of Defense')")
    assert page.evaluate("S.items.wizard") == []
    expect(page.locator('#heroes [data-hero="wizard"] .fxchip')).to_contain_text("+2d6 Power")
    # Give the Wizard's Main Hand weapon to the Dwarf.
    held = page.evaluate("S.heroes.wizard.slots.mainHand")
    page.locator('#heroModal button[data-givew="mainHand"]').click()
    page.locator("#heroModal button.tgt", has_text="Dwarf").click()
    page.wait_for_function(
        f"((S.items || {{}}).dwarf || []).includes({held!r}) || (S.heroes.dwarf.slots || {{}}).mainHand === {held!r}"
    )
    assert page.evaluate("S.heroes.wizard.slots.mainHand") != held


def test_a_spell_plays_after_its_card_is_closed(page, live_server):
    """Dave, 14 Dec 2026: the spell card hid the monster falling. A fire spell's outcome waits for the card: while
    it is up the slain orc still stands (held) and the dice are not thrown; once it is closed the fire plays,
    the dice are thrown and then the orc falls."""
    keep_cards_up(page)
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    assert mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [4, 17]})["ok"]      # wm1
    end_turn_and_expect(page, "Dwarf's turn")
    end_turn_and_expect(page, "Elf's turn")
    end_turn_and_expect(page, "Wizard's turn")
    choose_view(page, "3d")
    page.wait_for_function("window.b3d && b3d.stats().figures > 0", timeout=LOAD_3D)
    page.evaluate("""import('/js/board3d/board3d.js').then(m => { const play = m.fx.spell; window.played = [];
        m.fx.spell = r => { const ms = play(r); window.played.push({ ...r, ms }); return ms; }; })""")
    previous = dice.set_rng(FixedRolls(d20=20, d6=6))
    try:
        cast_spell_on(page, "Firebolt", "wm1", "monster")
        expect(page.locator("#cardView")).to_be_visible()
        page.wait_for_function("S.fx && S.fx.ev && S.fx.ev[0].type === 'spell'")
    finally:
        dice.set_rng(previous)
    ev = page.evaluate("S.fx.ev[0]")
    assert ev["fx"] == "firebolt" and ev["d"]["id"] == "wm1" and ev["kill"], ev
    ghosts = "import('/js/board/fx.js').then(m => Object.keys(m.held.ghosts))"
    thrown = "!!document.querySelector('#diceThrow.on')"
    page.wait_for_timeout(600)
    assert page.evaluate(thrown) is False              # the dice wait for the card
    assert page.evaluate(ghosts) == ["wm1"]            # gone from the state, still drawn while the card is up
    assert page.evaluate("window.played") == []        # and so does the fire
    expect(page.locator("#log")).to_contain_text("casts Firebolt")
    expect(page.locator("#log")).not_to_contain_text("destroyed")
    shown = "import('/js/board/core.js').then(m => 'wm1' in m.shownState().monsters)"
    assert page.evaluate(shown)
    page.evaluate("""() => new MutationObserver(() => { if (document.querySelector('#diceThrow.on')) window.thrown = true; })
        .observe(document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['class'] })""")
    dismiss_card(page, "Firebolt")
    page.wait_for_function("window.played.length === 1")
    cast = page.evaluate("window.played[0]")
    assert cast["fx"] == "firebolt" and cast["at"] == [4, 17] and cast["ms"] > 0, cast
    page.wait_for_function("window.thrown === true")
    wait_until(page, f"{ghosts}.then(k => k.length === 0)")
    wait_until(page, f"{shown}.then(there => !there)")
    expect(page.locator("#log")).to_contain_text("destroyed")


def test_a_wounded_monster_keeps_its_body_until_the_spell_lands(page, live_server):
    """Dave, 15 Dec 2026: a mummy's HP dropped while the fire was still flying. The board draws the HP it
    had until then; once the spell has played nothing is held back any more."""
    keep_cards_up(page)
    expect = sync_api.expect
    r = mcp_call(live_server.mcp_url, "place_monster", {"type": "mummy", "at": [4, 17]})
    full = r["monster"]["maxHp"]
    for who in ("Dwarf", "Elf", "Wizard"):
        end_turn_and_expect(page, f"{who}'s turn")
    previous = dice.set_rng(FixedRolls(d20=18, d6=2))             # hits for 2d6 = 4 fire damage (Mummy has 8 HP)
    try:
        cast_spell_on(page, "Firebolt", "wm1", "monster")
        expect(page.locator("#cardView")).to_be_visible()
        page.wait_for_function(f"S.monsters.wm1.hp === {full - 4}")
    finally:
        dice.set_rng(previous)
    shown = "import('/js/board/core.js').then(m => m.shownState().monsters.wm1.hp)"
    assert page.evaluate(shown) == full
    expect(page.locator("#board title", has_text=f"HP {full}/{full}").first).to_be_attached()
    dismiss_card(page, "Firebolt")
    wait_until(page, f"{shown}.then(b => b === {full - 4})")
    page.wait_for_function("!ui.heldLog.length && !ui.heldDice && !Object.keys(ui.heldMonsters).length")
    expect(page.locator("#log")).to_contain_text("takes 4 damage")


def test_a_spell_that_lasts_shows_on_the_figure_until_it_ends(page, live_server):
    """Issue #146: the look that stays on a figure comes from its effects in game/state alone, and goes with them. Only
    Courage has its glints (a Potion of Strength's powerBonus does not)."""
    go_3d(page)
    looks = "JSON.stringify(b3d.stats().looks)"
    assert page.evaluate(looks) == "[]"
    wm = mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [4, 15]})
    assert wm["ok"], wm
    mcp_merge(live_server.mcp_url, {
        "monsters": {"wm1": {"actionsPenalty": 1, "effects": [{"kind": "sleep", "src": "Sleep"}]}},
        "heroes": {"barbarian": {"effects": [{"kind": "rockSkin", "src": "Rock Skin", "n": 2}]},
                   "dwarf": {"effects": [{"kind": "courage", "src": "Courage", "accuracy": 1, "power": 1, "breakNoLos": True}]},
                   "elf": {"effects": [{"kind": "powerBonus", "src": "Potion of Strength", "n": 2}]}}})
    page.wait_for_function(f"{looks} === '[\"m:wm1 sleep\",\"m:wm1 tempest\",\"h:barbarian rockSkin\",\"h:dwarf courage\"]'")
    # The stone bursts off the Barbarian when the spell breaks. Counted, not caught while it plays: one slow frame of
    # software rendering can start and finish it (issue #166).
    made = page.evaluate("b3d.stats().effectsMade")
    mcp_merge(live_server.mcp_url, {"monsters": {"wm1": {"actionsPenalty": 0, "effects": []}},
                                    "heroes": {"barbarian": {"effects": []}, "dwarf": {"effects": []}}})
    page.wait_for_function(f"{looks} === '[]' && b3d.stats().effectsMade > {made}")


def test_a_heros_lasting_spell_waits_for_its_animation(page, live_server):
    """Issue #146: a hero's lasting effect waits for the spell's animation, like a wound does, so the courage look and
    the effect's label are not there while the card is still up."""
    keep_cards_up(page)
    expect = sync_api.expect
    assert mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [4, 15]})["ok"]
    for who in ("Dwarf", "Elf", "Wizard"):
        end_turn_and_expect(page, f"{who}'s turn")
    choose_view(page, "3d")
    page.wait_for_function("window.b3d && b3d.stats().figures > 0", timeout=LOAD_3D)
    page.evaluate("""import('/js/board3d/board3d.js').then(m => { const play = m.fx.spell; window.played = [];
        m.fx.spell = r => { const ms = play(r); window.played.push({ ...r, ms, looks: b3d.stats().looks }); return ms; }; })""")
    cast_spell_on(page, "Courage", "barbarian", "hero")
    expect(page.locator("#cardView")).to_be_visible()
    page.wait_for_function("S.heroes.barbarian.effects && S.heroes.barbarian.effects.length === 1")
    page.wait_for_timeout(500)
    chip = page.locator('#heroes [data-hero="barbarian"] .fxchip')
    expect(chip).to_have_count(0)
    dismiss_card(page, "Courage")
    page.wait_for_function("window.played.length === 1")
    cast = page.evaluate("window.played[0]")
    assert cast["fx"] == "courage" and cast["ms"] > 0 and cast["dread"] is False and cast["looks"] == [], cast
    page.wait_for_function("b3d.stats().looks.includes('h:barbarian courage')")
    expect(chip).to_have_count(1)


def test_a_firestorm_burns_before_it_shows_whom_it_hurt(page, live_server):
    """Issue #146: Firestorm strikes everybody in the room (3d6 fire, ignores Armor). Nobody's wound shows while the
    card is up; then the fire plays and the damage lands."""
    keep_cards_up(page)
    expect = sync_api.expect
    go_3d(page)
    url = live_server.mcp_url
    assert mcp_call(url, "place_monster", {"type": "orc", "at": [4, 17]})["ok"]       # wm1, the caster
    assert mcp_call(url, "place_monster", {"type": "goblin", "at": [4, 16]})["ok"]    # wm2, burned too (4 HP)
    mcp_merge(url, {"phase": "zargon", "active": None})
    page.evaluate("""import('/js/board3d/board3d.js').then(m => { const play = m.fx.spell; window.played = [];
        m.fx.spell = r => { const ms = play(r); window.played.push({ ...r, ms }); return ms; }; })""")
    shown = ("import('/js/board/core.js').then(m => { const s = m.shownState(); "
             "return [s.heroes.barbarian.hp, s.heroes.wizard.hp, 'wm2' in s.monsters]; })")
    before = page.evaluate(shown)
    previous = dice.set_rng(FixedRolls(d20=15, d6=2))               # 3d6 = 6 fire damage each (ignores Armor)
    try:
        out = mcp_call(url, "cast_spell", {"caster": "wm1", "spell": "Firestorm"})
        assert out["ok"], out
    finally:
        dice.set_rng(previous)
    expect(page.locator("#cardView")).to_be_visible()
    page.wait_for_function("!('wm2' in S.monsters)")
    page.wait_for_timeout(500)
    assert page.evaluate(shown) == before and before[2] and page.evaluate("window.played") == []
    dismiss_card(page, "Firestorm")
    page.wait_for_function("window.played.length === 1")
    cast = page.evaluate("window.played[0]")
    assert cast["fx"] == "firestorm" and cast["from"] == [4, 17] and cast["ms"] > 0, cast
    page.wait_for_function("b3d.stats().particles.glow > 0")
    wait_until(page, f"{shown}.then(s => !s[2] && s[0] === {before[0] - 6} && s[1] === {before[1] - 6})", LOAD_3D)
    page.wait_for_function("!ui.heldLog.length", timeout=LOAD_3D)
    expect(page.locator("#log")).to_contain_text("Firestorm (rolled 6(2+2+2)")


def test_a_lightning_bolt_is_drawn_and_goes_out(page, live_server):
    """Issue #146: the bolt is drawn along its path and nothing of it stays; one into the wall beside the caster draws no
    bolt."""
    go_3d(page)
    cast = "import('/js/board3d/board3d.js').then(m => m.fx.spell({fx: 'lightning', from: [4, 14], at: [4, 14], path: %s}))"
    assert page.evaluate(cast % "[]") > 0 and page.evaluate("b3d.stats().effects") == 0
    assert page.evaluate(cast % "[[3, 14], [2, 14], [1, 14]]") > 0 and page.evaluate("b3d.stats().effects") == 1
    page.wait_for_function("b3d.stats().effects === 0 && b3d.stats().particles.light === 0")


def test_summoned_monsters_come_with_their_smoke_and_escape_takes_one_away(page, live_server, rig):
    """Issue #146: nobody is on the board before the smoke rises, though game/state has them already; then they climb out
    of the floor. Escape: the caster stands there until its smoke has closed over it."""
    keep_cards_up(page)
    expect = sync_api.expect
    rig(reds=(1,))                                                  # four orcs
    page.emulate_media(reduced_motion="no-preference")              # with reduced motion nobody climbs or sinks
    go_3d(page)
    url = live_server.mcp_url
    assert mcp_call(url, "place_monster", {"type": "orc", "at": [4, 15]})["ok"]       # wm1, the caster
    mcp_merge(url, {"phase": "zargon", "active": None})
    page.evaluate("""Promise.all([import('/js/board3d/board3d.js'), import('/js/board3d/anim.js')]).then(([m, a]) => {
        const play = m.fx.spell; window.played = [];
        const rise = m.fx.rise; window.risen = [];
        m.fx.rise = w => { rise(w); window.risen.push([w.id, a.anims.get('m:' + w.id)?.kind]); };
        m.fx.spell = r => { const ms = play(r); window.played.push({ ...r, ms, anim: a.anims.get('m:' + r.id)?.kind });
            return ms; }; })""")
    shown = "import('/js/board/core.js').then(m => Object.keys(m.shownState().monsters).sort().join())"
    out = mcp_call(url, "cast_spell", {"caster": "wm1", "spell": "Summon Orcs"})
    assert out["ok"] and len(out["placed"]) == 4, out
    expect(page.locator("#cardView")).to_be_visible()
    page.wait_for_function("Object.keys(S.monsters).length === 5")
    page.wait_for_timeout(500)
    assert page.evaluate(shown) == "wm1" and page.evaluate("b3d.figPos('m:sm1')") is None
    expect(page.locator("#log")).not_to_contain_text("appear around")
    dismiss_card(page, "Summon Orcs")
    page.wait_for_function("window.played.length === 1")
    cast = page.evaluate("window.played[0]")
    assert cast["fx"] == "summon" and len(cast["squares"]) == 4 and cast["ms"] > 0, cast
    page.wait_for_function("[1, 2, 3, 4].every(n => (b3d.figPos('m:sm' + n) || { y: 1 }).y === 0)")
    assert page.evaluate("window.risen") == [[f"sm{n}", "emerge"] for n in range(1, 5)]
    expect(page.locator("#log")).to_contain_text("appear around")

    quest = mcp_call(url, "get_doc", {"path": "zargon/quest1"})
    assert mcp_call(url, "write_doc", {"path": "zargon/quest1", "op": "merge", "data": {"escapeTo": [12, 9]},
                                       "if_version": quest["version"]})["ok"]
    mcp_merge(url, {"monsters": {"wm1": {"castRound": None}}})
    assert mcp_call(url, "cast_spell", {"caster": "wm1", "spell": "Escape"})["ok"]
    expect(page.locator("#cardView")).to_be_visible()
    page.wait_for_function("!('wm1' in S.monsters)")
    page.wait_for_timeout(500)
    assert "wm1" in page.evaluate(shown) and page.evaluate("b3d.figPos('m:wm1').y") == 0
    dismiss_card(page, "Escape")
    page.wait_for_function("b3d.figPos('m:wm1') === null")
    gone = page.evaluate("window.played")[1:]
    assert [(p["fx"], p["anim"], p["at"]) for p in gone] == [("escape", "sink", [4, 15])]      # and no smoke anywhere else
    expect(page.locator("#log")).to_contain_text("vanishes!")


def test_the_spells_for_one_move_stay_on_the_hero_until_it_is_made(page, live_server):
    """Issue #146: Swift Wind, Veil of Mist and Pass Through Rock show on the hero, and dust bursts from a wall they cross."""
    go_3d(page)
    url = live_server.mcp_url
    looks = "b3d.stats().looks.filter(l => l.startsWith('h:barbarian')).sort().join()"
    mcp_merge(url, {"heroes": {"barbarian": {"x": 3, "y": 17, "effects": [
        {"kind": "moveMult", "src": "Swift Wind", "mult": 2}, {"kind": "passThroughRock", "src": "Pass Through Rock"},
        {"kind": "veilOfMist", "src": "Veil of Mist"}]}}})
    page.wait_for_function(f"{looks} === 'h:barbarian rockWalk,h:barbarian swiftWind,h:barbarian veil'")
    assert page.evaluate("b3d.stats().particles.smoke") == 0
    # Through the south wall of the room (no door there), the last step of the move: the spell is spent, the dust flies.
    mcp_merge(url, {"seenCells": ["3,18"], "heroes": {"barbarian": {"x": 3, "y": 18, "effects": []}}})
    page.wait_for_function(f"{looks} === ''")
    page.wait_for_function("b3d.stats().particles.smoke > 20")
    # A non-Swift-Wind moveMult effect does not draw Swift Wind streaks.
    mcp_merge(url, {"heroes": {"barbarian": {"effects": [{"kind": "moveMult", "src": "Potion of Speed", "mult": 2}]}}})
    page.wait_for_timeout(500)
    assert page.evaluate(looks) == ""


def test_zargons_grip_shows_on_the_hero_only_once_its_spell_has_played(page, live_server, rig):
    """Issue #146 step 5: Command's threads stay off the hero until the card is closed and the spell has played; Rust
    tells the board what it ate; every Dread look comes and goes with the hero's effects."""
    keep_cards_up(page)
    rig(reds=(1,))                                                  # nobody breaks anything at once
    go_3d(page)
    url = live_server.mcp_url
    looks = "b3d.stats().looks.filter(l => l.startsWith('h:')).sort().join()"
    assert mcp_call(url, "place_monster", {"type": "orc", "at": [4, 15]})["ok"]       # wm1
    mcp_merge(url, {"phase": "zargon", "active": None, "heroes": {"barbarian": {"x": 3, "y": 16}}})     # in the orc's sight
    page.evaluate("""import('/js/board3d/board3d.js').then(m => { const play = m.fx.spell; window.played = [];
        m.fx.spell = r => { const ms = play(r); window.played.push({ ...r, ms }); return ms; }; })""")
    assert mcp_call(url, "cast_spell", {"caster": "wm1", "spell": "Command", "target": "barbarian"})["ok"]
    sync_api.expect(page.locator("#cardView")).to_be_visible()
    page.wait_for_function("S.heroes.barbarian.effects.some(e => e.kind === 'commanded')")
    page.wait_for_timeout(400)
    assert page.evaluate(looks) == ""
    dismiss_card(page, "Command")
    page.wait_for_function(f"{looks} === 'h:barbarian command'")
    cast = page.evaluate("window.played[0]")
    assert (cast["fx"], cast["id"], cast["at"]) == ("command", "barbarian", [3, 16]) and cast["ms"] > 0, cast
    mcp_merge(url, {"monsters": {"wm1": {"castRound": None}}})
    assert mcp_call(url, "cast_spell", {"caster": "wm1", "spell": "Rust", "target": "barbarian"})["ok"]
    dismiss_card(page, "Rust")
    page.wait_for_function("window.played.length === 2")
    assert page.evaluate("[window.played[1].fx, window.played[1].item]") == ["rust", "Shortsword"]
    grip = [{"kind": k, "src": "x"} for k in ("fear", "restrained", "dreadlights")]
    held = [{"kind": "paralyzed", "src": "Cloud of Dread"}]
    mcp_merge(url, {"heroes": {"barbarian": {"effects": grip}, "dwarf": {"effects": held}}})
    page.wait_for_function(f"{looks} === 'h:barbarian dreadlights,h:barbarian fear,h:barbarian grasp,h:dwarf cloud'")
    mcp_merge(url, {"heroes": {"barbarian": {"effects": []}, "dwarf": {"effects": []}}})
    page.wait_for_function(f"{looks} === ''")


def test_spell_fire_is_as_dense_on_a_fast_screen(page, live_server):
    """The fire was emitted per frame, so a 144 Hz screen drew more than twice what a 60 Hz one did (15 Dec 2026).
    Here the particles are stepped by hand, half a second of Fire of Wrath at each rate."""
    go_3d(page)
    counts = page.evaluate("""import('/js/board3d/board3d.js').then(async b => {
        const p = await import('/js/board3d/particles.js');
        b.setRunning(false);
        let now = performance.now() + 1000;
        const run = (hz, secs) => { for (let i = 0; i < hz * secs; i++) p.step(now += 1000 / hz); };
        const out = [];
        for (const hz of [60, 144]) {
            run(60, 4);                                  // whatever was alive burns out
            p.spell({ fx: 'fireWrath', from: [3, 16], at: [3, 16] });
            run(hz, .5);
            out.push(p.liveCounts().glow);
        }
        return out;
    })""")
    assert counts[0] > 200 and abs(counts[0] - counts[1]) < counts[0] * .15, counts
    assert page.evaluate("b3d.stats().particles.gpu") == 0              # gpufire.js is for WebGPU only: not here


def test_spell_fire_lights_the_room_and_goes_out(page, live_server):
    """Issue #135 step 6: in full graphics a fire spell lights the room, and the lamp is out again afterwards. It is
    always in the scene, so casting changes no light count (that would rebuild every shader); light graphics have
    none. Stepped by hand: a frame takes seconds without a graphics card."""
    go_3d(page)
    seen = page.evaluate("""import('/js/board3d/board3d.js').then(async b => {
        const p = await import('/js/board3d/particles.js'), l = await import('/js/board3d/lights.js');
        b.setRunning(false);
        let now = performance.now() + 1000;
        const run = secs => { for (let i = 0; i < 60 * secs; i++) p.step(now += 1000 / 60); return p.liveCounts().light; };
        const out = { there: !!l.fireLight.parent };
        for (const fx of ['fireWrath', 'fireball']) {
            run(4);
            p.spell({ fx, from: [1, 16], at: [3, 16] });
            out[fx] = [run(.5), run(9)];
        }
        b.setGraphics('light');
        out.light = !!l.fireLight.parent;
        return out;
    })""")
    assert seen["there"] and not seen["light"], seen
    for fx in ("fireWrath", "fireball"):
        assert seen[fx][0] > 5 and seen[fx][1] == 0, seen
