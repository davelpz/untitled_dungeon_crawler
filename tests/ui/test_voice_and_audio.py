"""Browser tests of what the board says and plays: the browser voice and the server's, call-outs,
Zargon's lines and their timing, and the sound effects.

Split out of tests/test_ui_smoke.py (issue #160); the fixtures are in conftest.py, the helpers in ui_helpers.py.
"""

from __future__ import annotations

import re
import time

import pytest

from hqgm import dice

sync_api = pytest.importorskip("playwright.sync_api")

from ui_helpers import LOAD_3D, AllSkulls, end_turn_and_expect, mcp_call, mcp_merge  # noqa: E402


def test_the_quest_story_is_read_aloud_when_the_voice_is_on(page, live_server):
    """Playtest (Dave, 29 Nov 2026): with the Voice toggle on, the story is read whenever its scroll opens
    (quest start, Quest button); closing the scroll stops it. With the voice off it stays silent.
    The test stands in for the speech engine (headless Chromium has no voices) and checks what it was asked."""
    expect = sync_api.expect
    # This stand-in never finishes a line: the story is still being read when the scroll is closed.
    page.evaluate("""() => { window.__said = []; window.__cancels = 0;
        speechSynthesis.speak = u => window.__said.push(u.text);
        speechSynthesis.cancel = () => { window.__cancels++; }; }""")
    page.locator("#questBtn").click()                                  # voice off: nothing read
    expect(page.locator("#qnote.open")).to_be_visible()
    assert page.evaluate("window.__said") == []
    page.locator("#qnote").click()
    expect(page.locator("#qnote")).to_be_hidden()
    page.locator("#voiceBtn").click()
    page.wait_for_function("window.__said.length >= 1")              # "Voice on."
    page.locator("#questBtn").click()
    page.wait_for_function("window.__said.length >= 2")
    said = page.evaluate("window.__said")                              # read a sentence or two at a time
    assert said[1].startswith("Quest 1: The Trial. You have learned well"), said
    cancels = page.evaluate("window.__cancels")
    page.locator("#qnote").click()                                     # closing the scroll stops the voice
    expect(page.locator("#qnote")).to_be_hidden()
    assert page.evaluate("window.__cancels") > cancels
    # A new quest (here a restart) reads its story by itself.
    n = len(page.evaluate("window.__said"))
    page.locator("#menuBtn").click()                                  # Restart quest is in the Menu, two clicks
    page.locator("#tsRestart").click()
    expect(page.locator("#tsRestartSub")).to_contain_text("Click again")
    page.locator("#tsRestart").click()
    expect(page.locator("#title")).to_be_hidden()
    expect(page.locator("#qnote.parchment.open")).to_be_visible()
    page.wait_for_function(f"window.__said.length > {n}")
    assert page.evaluate("window.__said")[n].startswith("Quest 1: The Trial.")


def test_voice_call_outs_are_off_until_turned_on_then_speak_as_the_dice_land(page, live_server):
    """Playtest (Dave, 29 Nov 2026): short spoken lines for attacks, kills, falls and traps. Off by default
    and remembered per browser. The test stands in for the speech engine and checks what it was asked."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    page.evaluate("""() => { window.__said = [];
        speechSynthesis.speak = u => { window.__said.push(u.text); setTimeout(() => u.onend && u.onend(), 0); };
        speechSynthesis.cancel = () => {}; }""")
    expect(page.locator("#voiceBtn")).to_have_attribute("aria-pressed", "false")
    def say_lines():
        return page.evaluate("window.__said")
    page.evaluate("say('Should not be heard.')")
    assert say_lines() == []
    page.locator("#voiceBtn").click()
    expect(page.locator("#voiceBtn")).to_have_attribute("aria-pressed", "true")
    assert say_lines() == ["Voice on."]
    assert page.evaluate("localStorage.getItem('bs.voice')") == "on"
    # A monster attacks the Dwarf: the attack roll, then the defense, each spoken when its dice land.
    dx, dy = page.evaluate("[S.heroes.dwarf.x, S.heroes.dwarf.y]")
    res = mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [dx + 1, dy]})
    assert res["ok"], res
    end_turn_and_expect(page, "Dwarf's turn")
    end_turn_and_expect(page, "Elf's turn")
    end_turn_and_expect(page, "Wizard's turn")
    end_turn_and_expect(page, "Type go in Claude")
    previous = dice.set_rng(AllSkulls())
    try:
        res = mcp_call(live_server.mcp_url, "zargon_turn", {"actions": [{"monster": "wm1", "attack": "dwarf"}]})
        assert res["ok"], res
        expect(page.locator("#cbx button.cbbtn")).to_be_visible()
        page.wait_for_function("window.__said.length >= 2")
        assert say_lines()[1] == "The Orc attacks the Dwarf! Three skulls."
        page.locator("#cbx button.cbbtn").click()
        page.wait_for_function("window.__said.length >= 3")
    finally:
        dice.set_rng(previous)
    assert say_lines()[2] == "The Dwarf loses three Body."            # all skulls: nothing blocked
    # Hero attack lines (the same code the battle panel calls when the dice land).
    kill = page.evaluate("""combatLine('attack', {type: 'attack', a: {k: 'h', id: 'barbarian'},
        d: {k: 'm', id: 'x', t: 'goblin'}, hits: 2, dmg: 1, kill: true, left: 0}, null, 'a')""")
    assert kill in ("The Goblin is slain!", "The Barbarian destroys the Goblin!", "The Goblin falls!")
    named = page.evaluate("""combatLine('attack', {type: 'attack', a: {k: 'h', id: 'elf'},
        d: {k: 'm', id: 'v', t: 'gargoyle', name: 'Verag'}, hits: 2, dmg: 2, kill: false, left: 1}, null, 'a')""")
    assert named == "Two wounds! Verag has one Body left."
    titled = page.evaluate("""combatLine('attack', {type: 'attack', a: {k: 'h', id: 'elf'},
        d: {k: 'm', id: 'w', t: 'dread_sorcerer', name: 'Witch Lord', titled: true}, hits: 2, dmg: 2, kill: false,
        left: 1}, null, 'a')""")
    assert titled == "Two wounds! The Witch Lord has one Body left."
    # Turning it off silences it, and the setting is remembered.
    page.locator("#voiceBtn").click()
    page.evaluate("say('Not heard either.')")
    assert "Not heard either." not in say_lines()
    assert page.evaluate("localStorage.getItem('bs.voice')") == "off"


def test_sound_effects_button_and_clips(page, live_server):
    """Issue #59: the Effects button beside the voice button steps Off, Low, Medium, High and is remembered; every
    clip sfx.js plays is served from web/sounds/ and decodes."""
    sync_api.expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    btn = page.locator("#sfxBtn")
    sync_api.expect(btn).to_have_attribute("data-level", "medium")
    btn.click()
    sync_api.expect(btn).to_have_attribute("data-level", "high")
    btn.click()
    sync_api.expect(btn).to_have_attribute("data-level", "off")
    sync_api.expect(btn).not_to_have_class(re.compile(r"(^|\s)on(\s|$)"))
    assert page.evaluate("localStorage.getItem('bs.sfx')") == "0"
    page.reload()
    sync_api.expect(page.locator("#sfxBtn")).to_have_attribute("data-level", "off")
    bad = page.evaluate("""async () => {
        const names = ["dice","swing","hit","block","slay","fall","step1","step2","step3","door","shot","trap"];
        const ac = new OfflineAudioContext(1, 44100, 44100), bad = [];
        for (const n of names) {
          try { const r = await fetch(`sounds/${n}.ogg`); await ac.decodeAudioData(await r.arrayBuffer()); }
          catch (e) { bad.push(n + ": " + e); }
        }
        return bad;
    }""")
    assert bad == []


def test_the_server_voice_reads_the_story_and_speaks_for_zargon(page, live_server):
    """Dave, 7 Dec 2026: the voice comes from the server (hqgm.tts, here a fake engine) when it can speak. The
    story goes a sentence or two at a time in the story voice; Claude's narration is spoken in Zargon's voice,
    once, on every board with the voice on. The browser's own voice stays quiet."""
    np = pytest.importorskip("numpy")

    class Tone:
        def create(self, text, voice, speed, lang):
            return np.zeros(2400, dtype=np.float32), 24000          # a tenth of a second of silence

    expect = sync_api.expect
    live_server.speaker.set_engine(Tone())
    page.reload()                                                     # the board asks the server once, at load
    expect(page.locator("#qnote.parchment.open")).to_be_visible()
    page.locator("#qnote").click()
    asked: list[tuple[str, str]] = []

    def on_request(req):
        if "/api/tts?" in req.url:
            from urllib.parse import parse_qs, urlparse
            q = parse_qs(urlparse(req.url).query)
            asked.append((q["role"][0], q["text"][0]))
    page.on("request", on_request)
    page.evaluate("""() => { window.__said = []; speechSynthesis.speak = u => window.__said.push(u.text); }""")
    expect(page.locator("#voiceBtn")).to_be_visible()
    page.locator("#voiceBtn").click()
    page.locator("#questBtn").click()
    deadline = time.time() + 10
    while not any(r == "story" for r, _ in asked) and time.time() < deadline:
        page.wait_for_timeout(100)
    story = [t for r, t in asked if r == "story"]
    assert story and story[0].startswith("Quest 1: The Trial. You have learned well"), asked
    assert all(len(t) < 400 for t in story)                          # a sentence or two, not the whole parchment
    page.locator("#qnote").click()
    res = mcp_call(live_server.mcp_url, "narrate", {"text": "You hear laughter in the dark."})
    assert res["ok"], res
    deadline = time.time() + 10
    while ("zargon", "You hear laughter in the dark.") not in asked and time.time() < deadline:
        page.wait_for_timeout(100)
    assert ("zargon", "You hear laughter in the dark.") in asked, asked
    page.reload()                                                     # an old line is not said again on reload
    expect(page.locator("#voiceBtn")).to_be_visible()
    page.wait_for_timeout(500)
    assert asked.count(("zargon", "You hear laughter in the dark.")) == 1
    assert page.evaluate("window.__said || []") == []


def test_zargons_parting_line_comes_after_mentors_epilogue(page, live_server):
    """Dave, 16 Dec 2026: Mentor closes the quest (the scroll, in the story voice) and Zargon has the last word. His line
    waits for the scroll, and closing the scroll early does not lose it. The browser's voice is replaced by one that
    speaks until it is cancelled."""
    expect = sync_api.expect
    page.evaluate("""() => {
      window.__said = []; let now = null;
      speechSynthesis.speak = u => { window.__said.push(u.text); now = u; };
      speechSynthesis.cancel = () => { const u = now; now = null; if (u && u.onend) u.onend(); };
    }""")
    page.locator("#voiceBtn").click()
    page.evaluate("window.__said.length = 0")
    mcp_merge(live_server.mcp_url, {
        "note": {"id": "end1-x", "kind": "ending", "eyebrow": "Victory!", "title": "Quest 1: The Trial",
                 "text": "Well done, my friends.", "lines": [], "gold": 0, "hero": None, "ts": "$now"},
        "speech": {"id": "zx", "text": "Enjoy it while it lasts.", "ts": "$now"}})
    expect(page.locator("#qnote.ending.open")).to_be_visible()
    page.wait_for_function("window.__said.some(t => t.includes('my friends'))")
    page.wait_for_timeout(300)
    assert not any("while it lasts" in t for t in page.evaluate("window.__said"))      # Mentor is still reading
    page.locator("#qnote").click()
    page.wait_for_function("window.__said.some(t => t.includes('while it lasts'))")


def test_zargon_speaks_before_his_monsters_act(page, live_server):
    """Dave, 12 Dec 2026: Zargon's narration came after the animations, telling what had already happened. Now
    the board waits for his words (voice.js narrationDone), then plays the attack."""
    np = pytest.importorskip("numpy")

    class Slow:
        def create(self, text, voice, speed, lang):
            return np.zeros(24000 * 2, dtype=np.float32), 24000     # two seconds of silence for every line

    expect = sync_api.expect
    live_server.speaker.set_engine(Slow())
    page.reload()
    expect(page.locator("#qnote.parchment.open")).to_be_visible()
    page.locator("#qnote").click()
    page.locator("#voiceBtn").click()                                 # also the click browsers want before audio
    assert mcp_call(live_server.mcp_url, "place_monster", {"type": "orc", "at": [1, 16]})["ok"]
    for nxt in ("Dwarf's turn", "Elf's turn", "Wizard's turn", "Type go in Claude"):
        end_turn_and_expect(page, nxt)
    page.wait_for_timeout(2500)                                       # "Voice on." has had its say
    page.evaluate("""() => { window.__t = {};
      new MutationObserver(() => { if (!__t.panel && document.querySelector('#cbx.show')) __t.panel = performance.now(); })
        .observe(document.querySelector('#cbx'), {attributes: true});
      const play = HTMLMediaElement.prototype.play;
      HTMLMediaElement.prototype.play = function () {
        if (!__t.voice) {
          __t.voice = performance.now();
          this.addEventListener('ended', () => { __t.ended = performance.now(); });
        }
        return play.call(this);
      }; }""")
    res = mcp_call(live_server.mcp_url, "zargon_turn", {"actions": [{"monster": "wm1", "attack": "elf"}],
                                                        "narration": "The orc lunges at the Elf."})
    assert res["ok"], res
    page.wait_for_function("window.__t.panel", timeout=LOAD_3D)
    t = page.evaluate("window.__t")
    assert t.get("voice") and t.get("ended"), t                       # he spoke, and finished ...
    assert t["panel"] >= t["ended"] - 50, t                           # ... before the attack played
