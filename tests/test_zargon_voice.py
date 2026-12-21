"""Zargon's words from Claude (issue #105, step 2): the report he gets and what his answer may do (hqgm.rules.brief),
the request (hqgm.mind, against a pretend API), and when he speaks (hqgm.zargon_voice). Nothing here goes online."""

from __future__ import annotations

import asyncio
import json

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient
from rigs import FX, QUEST, orc, zturn

from hqgm import actions, auto_zargon, mind
from hqgm.auto_zargon import AutoZargon
from hqgm.changes import start_quest
from hqgm.mind import ClaudeMind, MindError, Reply
from hqgm.rules import Illegal, brief, tactics
from hqgm.rules.brief import Answer, Wish
from hqgm.server import create_app
from hqgm.store import DocStore
from hqgm.zargon_voice import MEMORY, ZargonVoice


def said(**parts) -> dict:
    return {"line": "Run, little elf.", "grudge": "", "caster": "", "spell": "", "target": "", "remember": [],
            "forget": []} | parts


def balur(x=4, y=14, **extra) -> dict:
    return orc("balur", x, y) | {"t": "dread_sorcerer", "name": "Balur", "body": 3, "maxBody": 3,
                                 "spells": {"Ball of Flame": 1, "Fear": 1, "Escape": 1}} | extra


# ----- the report -----

def test_the_report_tells_what_the_board_shows():
    s = zturn(balur(), orc("or1", 3, 15), orc("or2", 4, 15))
    s["heroes"]["wizard"].update(name="Merla", effects=[{"kind": "fear", "src": "Fear"}])
    s["heroes"]["elf"].update(alive=False, body=0)
    text = brief.brief(s, QUEST, {"notes": ["The Dwarf ran in Quest 1."], "lines": ["Welcome."], "grudge": "dwarf"})
    assert "Merla the Wizard (id wizard)" in text and "under Fear" in text
    assert "Elf (id elf): fallen" in text
    assert "Balur (id balur, " in text and "spells left: Ball of Flame, Fear; sees" in text      # Escape is the monster's own
    assert "2 x Orc" in text
    assert "1. The Dwarf ran in Quest 1." in text and "Your grudge since last turn: dwarf" in text and "- Welcome." in text


def test_the_report_gives_nothing_away_that_the_heroes_have_not_found():
    secret = {**QUEST, "notes": {"A": {"text": "SECRET-NOTE"}},
              "monsters": [{**orc("hidden", 20, 2), "name": "SECRET-MONSTER"}]}
    text = brief.brief(zturn(orc("or1", 4, 14)), secret, {})
    assert "SECRET" not in text


def test_between_turns_the_report_says_what_to_speak_about():
    assert "Balur is dead." in brief.brief(zturn(orc("or1", 4, 14)), QUEST, {}, "Balur is dead.")


# ----- his answer -----

def test_only_what_makes_sense_on_this_board_counts():
    s = zturn(balur())
    s["heroes"]["elf"]["alive"] = False
    ok = brief.check_answer(s, said(grudge="dwarf", caster="balur", spell="fear", target="wizard"), {})
    assert (ok.grudge, ok.wish) == ("dwarf", Wish("balur", "Fear", "wizard"))
    assert brief.check_answer(s, said(grudge="elf"), {}).grudge is None                          # fallen
    assert brief.check_answer(s, said(grudge="gandalf"), {}).grudge is None
    assert brief.check_answer(s, said(caster="balur", spell="Firestorm"), {}).wish is None       # not one of his
    assert brief.check_answer(s, said(caster="balur", spell="Escape"), {}).wish is None
    assert brief.check_answer(s, said(caster="nobody", spell="Fear"), {}).wish is None
    for junk in (None, [], "hello", {}, {"line": 3, "remember": [1], "forget": ["x", True, 99]}):
        assert brief.check_answer(s, junk, {"notes": ["a"]}) == Answer()


def test_his_line_is_fit_to_be_read_aloud():
    s = zturn()
    assert brief.check_answer(s, said(line=' "Ah \u2014 the\nDwarf." '), {}).line == "Ah, the Dwarf."
    long = brief.check_answer(s, said(line="Tremble before me, fools. " * 40), {}).line
    assert len(long) <= brief.LINE_CHARS and long.endswith("fools.")


def test_his_notebook_grows_shrinks_and_stays_small():
    memory = {"notes": ["one", "two", "three"], "calls": 4, "cost": 0.5}
    a = brief.check_answer(zturn(), said(line="Hm.", grudge="elf", remember=["four", "five", "six"], forget=[2]), memory)
    new = brief.remember(memory, a)
    assert new == {"notes": ["one", "three", "four", "five"], "lines": ["Hm."], "grudge": "elf", "calls": 4, "cost": 0.5}
    for n in range(60):
        new = brief.remember(new, Answer(f"line {n}", remember=[f"note {n} " + "word " * 18]))
    assert sum(len(n.split()) for n in new["notes"]) <= brief.MEMORY_WORDS and new["notes"][-1].startswith("note 59")
    assert len(new["lines"]) == brief.LINES_KEPT


def test_his_wish_is_tried_before_the_monsters_own_choice():
    s = zturn(balur(1, 16))
    own = tactics.decide(s, QUEST, "balur")["cast"]
    assert own["spell"] == "Ball of Flame"
    assert tactics.decide(s, QUEST, "balur", wish=Wish("balur", "Fear", "elf"))["cast"] == {"spell": "Fear", "target": "elf"}
    s["dreadUsed"] = {"balur": ["Fear"]}                                                          # spent: its own choice
    assert tactics.decide(s, QUEST, "balur", wish=Wish("balur", "Fear", "elf"))["cast"] == own
    tactics.play_turn(zturn(balur(1, 16)), QUEST, FX, "elf", "Burn.", Wish("balur", "Fear", "elf"))


def test_what_he_cannot_let_pass():
    before, after = zturn(balur(), orc("or1", 3, 15)), zturn()
    after["dead"] = ["balur", "or1"]
    after["heroes"]["elf"]["alive"] = False
    news = brief.big_news(before, after)
    assert "Elf just fell" in news and "destroyed Balur" in news and "Orc" not in news
    after["heroes"]["elf"]["escaped"] = True
    assert "Elf" not in brief.big_news(before, after)
    assert brief.big_news(after, after) == ""


# ----- the request -----

def pretend_api(answer, seen: list | None = None) -> ClaudeMind:
    """ClaudeMind with the network replaced: ``answer`` is (status, JSON body)."""
    def handle(request: httpx2.Request) -> httpx2.Response:
        if seen is not None:
            seen.append((dict(request.headers), json.loads(request.content)))
        return httpx2.Response(answer[0], json=answer[1])
    m = ClaudeMind()
    m._client = anthropic.AsyncAnthropic(api_key="test-key", max_retries=0, http_client=anthropic.DefaultAsyncHttpxClient(
        transport=httpx2.MockTransport(handle)))
    return m


def message(text: str, stop="end_turn", model="claude-opus-5-5") -> dict:
    return {"id": "msg_1", "type": "message", "role": "assistant", "model": model, "stop_reason": stop, "stop_sequence": None,
            "content": [{"type": "text", "text": text}] if text else [], "usage": {"input_tokens": 1000, "output_tokens": 100}}


@pytest.mark.parametrize("key", list(mind.MODELS))
def test_one_request_with_the_schema_an_effort_and_a_fallback_where_there_is_one(key):
    seen: list = []
    reply = asyncio.run(pretend_api((200, message('{"line": "Hm."}')), seen).ask(key, "SYS", "PROMPT", brief.SCHEMA))
    headers, body = seen[0]
    model = mind.MODELS[key]
    assert len(seen) == 1 and body["model"] == model.id and body["system"] == "SYS"
    assert body["output_config"]["effort"] == model.effort and body["output_config"]["format"]["schema"] == brief.SCHEMA
    assert body.get("fallbacks") == ("default" if key != "haiku" else None)
    assert (mind.FALLBACK_BETA in headers.get("anthropic-beta", "")) == (key != "haiku")
    assert reply.data == {"line": "Hm."} and reply.tokens_out == 100


def test_the_cost_comes_from_the_price_list():
    reply = asyncio.run(pretend_api((200, message("{}"))).ask("opus", "", "x", {}))
    assert reply.cost == pytest.approx((1000 * 4 + 100 * 20) / 1e6)


@pytest.mark.parametrize("answer, words", [
    ((401, {"type": "error", "error": {"type": "authentication_error", "message": "invalid"}}), "key or sign-in"),
    ((429, {"type": "error", "error": {"type": "rate_limit_error", "message": "slow"}}), "too many requests"),
    ((400, {"type": "error", "error": {"type": "invalid_request_error", "message": "Your credit balance is too low"}}), "credit"),
    ((529, {"type": "error", "error": {"type": "overloaded_error", "message": "busy"}}), "had a problem"),
    ((200, message("", stop="refusal")), "would not say"),
    ((200, message('{"line": "Tre', stop="max_tokens")), "cut off"),
])
def test_every_failure_is_one_the_players_can_read(answer, words):
    with pytest.raises(MindError, match=words) as e:
        asyncio.run(pretend_api(answer).ask("opus", "", "x", {}))
    assert "test-key" not in str(e.value)


def test_without_an_account_nothing_is_sent_and_a_key_set_later_is_found(monkeypatch):
    m = ClaudeMind()
    assert mind.KEY_VARIABLE in (m.unavailable_reason() or "")
    with pytest.raises(MindError):
        asyncio.run(m.ask("opus", "", "x", {}))
    monkeypatch.setenv(mind.KEY_VARIABLE, "test-key")
    assert m.unavailable_reason() is None


# ----- when he speaks -----

@pytest.fixture(autouse=True)
def _every_attack_hits(rig):
    """The tests wait for the Defend roll a hit leaves; with real dice an orc sometimes misses."""
    rig()


class Fake:
    """A Mind that answers ``data`` (or raises it) after ``wait`` seconds, and keeps the prompts."""
    def __init__(self, data=None, wait=0.0, why=None):
        self.data, self.wait, self.why, self.prompts = data if data is not None else said(), wait, why, []

    def unavailable_reason(self):
        return self.why

    async def ask(self, model, system, prompt, schema):
        self.prompts.append(prompt)
        await asyncio.sleep(self.wait)
        if isinstance(self.data, Exception):
            raise self.data
        return Reply(self.data, "fake", 1000, 100, 0.006, self.wait)


async def table(fake: Fake, limit=1.0, **state) -> tuple[DocStore, AutoZargon]:
    """Quest 1 with Zargon's turn due and an orc next to nobody in particular, played by itself with ``fake``."""
    store = DocStore()
    await start_quest(store, 1, "zargon")
    auto = AutoZargon(store, pause=0.0, voice=ZargonVoice(store, fake, limit))
    store.add_listener(auto)
    s = zturn(orc("or1", 3, 15)) | {"autoZargon": True, "zargonVoice": "opus"} | state
    s["rev"] = store.get("game/state").data["rev"]
    await store.set("game/state", s)
    return store, auto


async def until(check, seconds=3.0) -> None:
    for _ in range(int(seconds / 0.01)):
        if check():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("it never happened")


def game(store: DocStore) -> dict:
    return store.get("game/state").data


def logged(store: DocStore, words: str) -> int:
    return sum(words in e["m"] for e in game(store)["log"])


def test_his_words_and_his_grudge_go_into_the_turn():
    async def run():
        fake = Fake(said(line="Your axe is mine, Dwarf.", grudge="dwarf", remember=["The Dwarf owes me an axe."]))
        store, auto = await table(fake)
        await until(lambda: game(store).get("round") == 2)
        s = game(store)
        assert s["speech"]["text"] == "Your axe is mine, Dwarf."
        assert any(e.get("type") == "mattack" and e["d"]["id"] == "dwarf" for e in (s.get("fx") or {}).get("ev") or [])
        memory = store.get(MEMORY).data
        assert memory["notes"] == ["The Dwarf owes me an axe."] and (memory["calls"], memory["cost"]) == (1, 0.006)
        assert len(fake.prompts) == 1
        await auto.stop()
    asyncio.run(run())


def test_a_slow_answer_never_holds_up_the_monsters_and_is_said_when_it_comes():
    async def run():
        store, auto = await table(Fake(said(line="At last, words."), wait=0.3), limit=0.05)
        await until(lambda: game(store).get("round") == 2)
        assert "speech" not in game(store) or not game(store)["speech"]
        await until(lambda: logged(store, "At last, words."))
        assert game(store)["speech"]["text"] == "At last, words."
        await auto.stop()
    asyncio.run(run())


@pytest.mark.parametrize("trouble", [MindError("the Claude API could not be reached"), RuntimeError("a bug")])
def test_without_an_answer_the_turn_is_silent_and_the_table_is_told_once(trouble):
    async def run():
        store, auto = await table(Fake(trouble))
        await until(lambda: game(store).get("round") == 2)
        await until(lambda: logged(store, "Malakor is silent"))
        assert game(store)["autoZargon"] is True
        s = zturn(orc("or1", 3, 15)) | {"autoZargon": True, "zargonVoice": "opus", "round": 2, "rev": game(store)["rev"],
                                        "log": game(store)["log"]}
        await store.set("game/state", s)
        await until(lambda: game(store).get("round") == 3)
        await asyncio.sleep(0.05)
        assert logged(store, "Malakor is silent") == 1
        await auto.stop()
    asyncio.run(run())


@pytest.mark.parametrize("off", [{"zargonVoice": ""}, {"zargonVoice": "gpt"}])
def test_with_no_voice_chosen_claude_is_never_asked(off):
    async def run():
        fake = Fake()
        store, auto = await table(fake, **off)
        await until(lambda: game(store).get("round") == 2)
        assert fake.prompts == [] and store.get(MEMORY) is None
        await auto.stop()
    asyncio.run(run())


def test_the_fall_of_a_hero_gets_one_extra_line_a_round():
    async def run():
        fake = Fake(said(line="One down."))
        store, auto = await table(fake, phase="heroes", active="dwarf")
        for hid in ("elf", "wizard"):
            await store.merge("game/state", {"heroes": {hid: {"alive": False, "hp": 0}}})
            await asyncio.sleep(0.05)
        assert logged(store, "One down.") == 1 and len(fake.prompts) == 1 and "Elf just fell" in fake.prompts[0]
        await auto.stop()
    asyncio.run(run())


def test_a_line_for_a_game_that_is_gone_is_not_said(tmp_path):
    async def run():
        store, auto = await table(Fake(said(line="Too late."), wait=0.2), limit=0.0)
        await until(lambda: game(store).get("round") == 2)
        await store.switch(tmp_path / "other.json")                  # another campaign is opened
        await start_quest(store, 1, "zargon")
        await asyncio.sleep(0.3)
        assert logged(store, "Too late.") == 0 and store.get(MEMORY) is None
        await auto.stop()
    asyncio.run(run())


def test_his_notebook_and_his_voice_last_from_quest_to_quest():
    async def run():
        store, auto = await table(Fake(), phase="heroes", active="dwarf")
        await store.set(MEMORY, {"notes": ["The Elf fled."]})
        await start_quest(store, 2, "zargon")
        assert store.get(MEMORY).data["notes"] == ["The Elf fled."] and game(store)["zargonVoice"] == "opus"
        await auto.stop()
    asyncio.run(run())


# ----- the setting and the browser -----

def test_the_setting_takes_a_known_model_or_nobody():
    s = zturn()
    actions.run_action(s, QUEST, "zargon_voice", {"model": "sonnet"}, FX)
    assert s["zargonVoice"] == "sonnet"
    actions.run_action(s, QUEST, "zargon_voice", {"model": ""}, FX)
    assert s["zargonVoice"] == ""
    for bad in ("claude", None, ["opus"]):
        with pytest.raises(Illegal):
            actions.run_action(s, QUEST, "zargon_voice", {"model": bad}, FX)


def test_his_notebook_never_goes_to_a_browser(tmp_path, monkeypatch):
    monkeypatch.setattr(auto_zargon, "PAUSE", 0.0)
    app = create_app(tmp_path / "s.json", mind=Fake(why="No account here."))
    with TestClient(app) as c:
        asyncio.run(app.state.store.set(MEMORY, {"notes": ["SECRET-GRUDGE"], "calls": 2, "cost": 0.0123}))
        info = c.get("/api/zargon").json()
        assert info["why"] == "No account here." and info["ok"] is False and (info["calls"], info["cost"]) == (2, 0.0123)
        assert [m["key"] for m in info["models"]] == list(mind.MODELS) and "SECRET" not in json.dumps(info)
        with c.websocket_connect("/ws") as ws:
            ws.send_json({"op": "sub", "id": 1, "path": MEMORY})
            assert "SECRET" not in json.dumps(ws.receive_json())
            ws.send_json({"op": "get", "id": 2, "path": MEMORY})
            assert "SECRET" not in json.dumps(ws.receive_json())


def test_zargon_voice_answer_clears_turn_after_consuming():
    async def run():
        store, auto = await table(Fake(said(line="Fear me.")))
        voice = auto.voice
        voice.prepare()
        assert voice._turn is not None
        ans = await voice.answer()
        assert ans is not None and ans.line == "Fear me."
        assert voice._turn is None
        await auto.stop()
    asyncio.run(run())
