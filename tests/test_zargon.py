"""Zargon tools v2 (M5): monster movement, the one-call Zargon turn, narration, rulings, placing monsters."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from hqgm import dice
from hqgm import gm_tools as zg
from hqgm.rules import Illegal
from hqgm.rules import zargon as rz
from hqgm.rules.intents import new_game
from hqgm.rules.movement import attack_options, monster_reach
from hqgm.store import DocStore

ROOT = Path(__file__).resolve().parent.parent
QUEST = json.loads((ROOT / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))
CARDS = json.loads((ROOT / "data" / "cards.json").read_text(encoding="utf-8"))
FX = {"id": "z9", "ts": 0}
# Heroes start on the stairway in room O: barbarian 1,14  dwarf 2,14  elf 1,15  wizard 2,15.


class Fixed:
    """Scripted dice for zargon tests."""

    def __init__(self, face: str, d20: int = 18, d6: int = 4):
        self.face, self.d20, self.d6 = face, d20, d6

    def choice(self, seq):
        return self.face

    def randint(self, a, b):
        if b == 20:
            return self.d20
        return self.d6


@pytest.fixture
def skulls():
    prev = dice.set_rng(Fixed("skull", d20=18, d6=4))
    yield
    dice.set_rng(prev)


@pytest.fixture
def blanks():
    prev = dice.set_rng(Fixed("white", d20=1, d6=1))
    yield
    dice.set_rng(prev)


def orc(mid: str, x: int, y: int, **kw) -> dict:
    m = {"id": mid, "t": "orc", "x": x, "y": y, "name": None,
         "hp": 7, "maxHp": 7, "movement": 6, "accuracy": 2, "power": 2, "evasion": 11, "armor": 2}
    if "move" in kw:
        kw = {**kw, "movement": kw["move"]}
    return {**m, **kw}


def zstate(*monsters: dict, doors: dict | None = None) -> dict:
    s = new_game(QUEST)
    s.update(phase="zargon", active=None, turn=None, zargonDone=False)
    s["monsters"] = {m["id"]: m for m in monsters}
    s["seenM"] = [m["id"] for m in monsters]
    if doors:
        s["doors"].update(doors)
    return s


# ----- movement -----

def test_closed_door_stops_a_monster_and_an_open_one_lets_it_through():
    s = zstate(orc("or9", 3, 18))
    assert "3,17" not in monster_reach(s, QUEST, "or9")
    s["doors"]["H:3:18"] = "open"
    reach = monster_reach(s, QUEST, "or9")
    assert reach["3,17"] == 1 and reach["3,14"] == 4


def test_heroes_and_monsters_block_but_fallen_heroes_do_not():
    s = zstate(orc("or9", 4, 14), orc("or8", 4, 15))
    reach = monster_reach(s, QUEST, "or9")
    assert "2,14" not in reach and "4,15" not in reach          # dwarf and the other orc
    s["heroes"]["dwarf"]["alive"] = False
    assert "2,14" in monster_reach(s, QUEST, "or9")


def test_attack_options_weakest_hero_first():
    s = zstate(orc("or9", 4, 16))
    opts = attack_options(s, QUEST, "or9")
    assert [o["hero"] for o in opts][0] == "wizard"             # Body 4, the weakest
    assert all(o["steps"] <= 8 for o in opts)


# ----- zargon_turn -----

def test_zargon_turn_moves_attacks_and_resolves_immediately(skulls):
    s = zstate(orc("or9", 4, 16))
    before = s["heroes"]["wizard"]["hp"]
    out = rz.zargon_turn(s, QUEST, [{"monster": "or9", "to": [3, 15], "attack": "wizard"}], "The orc charges!", FX)
    assert (s["monsters"]["or9"]["x"], s["monsters"]["or9"]["y"]) == (3, 15)
    assert not s.get("pending")
    move, ev = s["fx"]["ev"]
    assert move["type"] == "move" and move["a"]["id"] == "or9" and (move["a"]["x"], move["a"]["y"]) == (4, 16)
    assert move["to"] == [3, 15] and move["path"][0] == [4, 16] and move["path"][-1] == [3, 15] and len(move["path"]) == 3
    assert ev["type"] == "mattack" and ev["a"]["x"] == 3 and ev["d"]["id"] == "wizard" and ev["hit"] is True
    assert s["heroes"]["wizard"]["hp"] < before and out["nextRoundStarted"] and s["round"] == 2
    assert any("The orc charges!" in e["m"] for e in s["log"])


def test_a_route_through_unexplored_squares_is_not_sent(blanks):
    """The route only goes to the board over squares the heroes have explored; the hidden map stays hidden."""
    s = zstate(orc("or9", 0, 14))                              # in the corridor, which nobody has seen yet
    rz.zargon_turn(s, QUEST, [{"monster": "or9", "to": [0, 16]}], "", FX)
    move = s["fx"]["ev"][0]
    assert move["type"] == "move" and move["to"] == [0, 16] and "path" not in move


def test_all_misses_start_the_next_round(blanks):
    s = zstate(orc("or9", 3, 15))
    out = rz.zargon_turn(s, QUEST, [{"monster": "or9", "attack": "wizard"}], "", FX)
    assert out["nextRoundStarted"] and s["round"] == 2 and s["phase"] == "heroes"
    assert s["fx"]["ev"][0]["hit"] is False and "pid" not in s["fx"]["ev"][0]


def test_later_monsters_move_around_earlier_ones(skulls):
    s = zstate(orc("or9", 4, 17), orc("or8", 4, 16))
    rz.zargon_turn(s, QUEST, [{"monster": "or8", "to": [3, 15]}, {"monster": "or9", "to": [4, 16]}], "", FX)
    assert (s["monsters"]["or9"]["x"], s["monsters"]["or9"]["y"]) == (4, 16)


@pytest.mark.parametrize("actions, msg", [
    ([{"monster": "or9", "to": [3, 13]}], "cannot reach"),                      # through room O's north wall
    ([{"monster": "or9", "to": [2, 14]}], "cannot reach"),                      # onto the dwarf
    ([{"monster": "or9", "attack": "wizard"}], "not next to"),
    ([{"monster": "xx1"}], "no monster"),
    ([{"monster": "or9"}, {"monster": "or9"}], "already acted"),
    ([{"monster": "or9", "to": [3, 15], "attack": "rogue"}], "no hero"),
])
def test_illegal_actions_are_refused_with_a_reason(actions, msg):
    s = zstate(orc("or9", 4, 17))
    with pytest.raises(Illegal, match=msg):
        rz.zargon_turn(s, QUEST, actions, "", FX)


def test_only_on_zargons_turn_and_only_once():
    s = new_game(QUEST)
    with pytest.raises(Illegal, match="not Malakor's turn"):
        rz.zargon_turn(s, QUEST, [], "", FX)
    s = zstate()
    s["zargonDone"] = True
    with pytest.raises(Illegal, match="already done"):
        rz.zargon_turn(s, QUEST, [], "", FX)


def test_skip_round_monster_cannot_act_and_the_effect_wears_off(skulls):
    s = zstate(orc("or9", 4, 17, skipRound=1))
    with pytest.raises(Illegal, match="no Actions left"):
        rz.zargon_turn(s, QUEST, [{"monster": "or9", "to": [3, 15]}], "", FX)
    rz.zargon_turn(s, QUEST, [], "", FX)
    assert "skipRound" not in s["monsters"]["or9"]


def test_rejected_turn_changes_nothing_in_the_store(skulls):
    async def go(tmp: Path):
        store = DocStore(tmp / "s.json")
        await store.set("zargon/quest1", QUEST)
        await store.set("game/state", zstate(orc("or9", 4, 17)))
        before = store.get("game/state")
        out = await zg.zargon_turn(store, [{"monster": "or9", "to": [3, 15], "attack": "wizard"},
                                           {"monster": "or9", "to": [4, 17]}])
        assert out["ok"] is False and "action 2" in out["message"]
        assert store.get("game/state") is before          # same object: nothing was written
        ok = await zg.zargon_turn(store, [{"monster": "or9", "to": [3, 15], "attack": "wizard"}], "Grr.")
        assert ok["ok"] and ok["serverMs"] < 3000 and store.get("game/state").data["by"] == "zargon"
    import tempfile
    with tempfile.TemporaryDirectory() as d:
        asyncio.run(go(Path(d)))


# ----- situation, narrate, gm_adjust, place_monster -----

def test_situation_lists_reach_and_private_notes_for_requests():
    s = zstate(orc("or9", 4, 17))
    s["requests"] = [{"hero": "elf", "kind": "treasure", "round": 1, "x": 10, "y": 3}]   # room E, note D's room
    out = rz.situation(s, QUEST)
    orc_entry = out["monsters"][0]
    assert orc_entry["canAttack"][0]["hero"] == "wizard"
    note = out["requests"][0]["questNote"]
    assert note["letter"] == "D" and note["kind"] == "treasure" and note["taken"] is False
    assert "can attack Wizard" in out["summary"]


def test_next_says_what_go_should_do():
    """The players' one command "go" (3 Dec 2026): get_situation's next says resolve, zargon_turn or wait."""
    s = new_game(QUEST)                                   # the Barbarian's turn, nothing asked
    assert rz.next_step(s) == {"do": "wait", "why": "it is the Barbarian's turn"}
    s["requests"] = [{"hero": "elf", "kind": "secret", "round": 1, "x": 1, "y": 15}]
    assert rz.next_step(s) == {"do": "resolve", "why": "the Elf's secret door search is waiting"}
    s["requests"] = []
    s["pending"] = [{"id": "p1", "mid": "or9", "hero": "elf", "hits": 1}]
    assert rz.next_step(s)["why"] == "the players roll Defend on the board first"
    z = zstate(orc("or9", 4, 17))
    assert rz.next_step(z) == {"do": "zargon_turn", "why": "it is Malakor's turn"}
    out = rz.situation(z, QUEST)
    assert out["next"]["do"] == "zargon_turn" and "Next: zargon_turn (it is Malakor's turn)" in out["summary"]
    z["zargonDone"] = True
    assert rz.next_step(z)["do"] == "wait"
    z["phase"] = "armory"
    assert rz.next_step(z)["why"].startswith("between quests")


def test_narrate_writes_every_key_of_note_and_card():
    s = zstate()
    rz.narrate(s, "The dust settles.", 7, 123, CARDS, note={"title": "Chest", "text": "Empty."},
               card={"card": "Potion of Healing", "hero": "elf"})
    assert s["note"] == {"id": "n7", "title": "Chest", "text": "Empty.", "gold": 0, "hero": None, "ts": 123}
    assert s["reveal"]["deck"] == "treasure" and s["reveal"]["caption"] == "" and s["reveal"]["id"] == "r7"
    with pytest.raises(Illegal, match="No card named"):
        rz.narrate(s, "", 8, 0, CARDS, card={"card": "Potion of Flying"})


def test_gm_adjust_rules():
    s = zstate(orc("or9", 4, 17))
    rz.gm_adjust(s, QUEST, {"heroes": {"elf": {"body": 0}}}, "The pit was deeper than it looked.")
    assert s["heroes"]["elf"]["alive"] is False and "Malakor rules: The pit" in s["log"][-1]["m"]
    rz.gm_adjust(s, QUEST, {"heroes": {"elf": {"body": 3}}, "monsters": {"or9": {"__delete__": True}}}, "Potion.")
    assert s["heroes"]["elf"]["alive"] and "or9" in s["dead"] and "or9" not in s["monsters"]
    for patch, msg in [({"heroes": {"elf": {"speed": 3}}}, "cannot be adjusted"),
                       ({"heroes": {"rogue": {"body": 1}}}, "No hero"),
                       ({"round": 5}, "Cannot adjust round"),
                       ({"heroes": {"elf": {"x": 0, "y": 0}}}, "rock"),
                       ({"doors": {"V:1:1": "open"}}, "door of this quest")]:
        with pytest.raises(Illegal, match=msg):
            rz.gm_adjust(s, QUEST, patch, "test")
    with pytest.raises(Illegal, match="reason"):
        rz.gm_adjust(s, QUEST, {"won": True}, " ")


def test_place_monster_uses_card_stats_and_a_free_square():
    s = zstate()
    m = rz.place_monster(s, QUEST, "orc", [3, 16])
    assert m["id"] == "wm1" and m["movement"] == 6 and m["power"] == 2 and m["hp"] == 7 and "wm1" in s["seenM"]
    with pytest.raises(Illegal, match="taken"):
        rz.place_monster(s, QUEST, "goblin", [3, 16])
    with pytest.raises(Illegal, match="Unknown monster type"):
        rz.place_monster(s, QUEST, "dragon", [3, 17])
    assert rz.place_monster(s, QUEST, "goblin", [3, 17])["id"] == "wm2"


def test_monsters_pass_through_other_monsters_but_not_heroes():
    """Dave's ruling (24 Nov 2026): rulebook p.20 forbids passing over heroes only."""
    # Room O: an orc at 4,17 with another orc at 4,16 in the way north; the room's east wall is solid.
    s = zstate(orc("or9", 4, 17, move=2), orc("or8", 4, 16))
    reach = monster_reach(s, QUEST, "or9")
    assert "4,15" in reach and reach["4,15"] == 2           # straight through or8's square
    assert "4,16" not in reach                               # but it cannot stop there


def test_zargon_speaks_his_own_words_only():
    """narrate and zargon_turn's narration go to state.speech (the board says them in Zargon's voice);
    a turn without narration, and the rules' own log lines, leave it alone."""
    s = zstate(orc("or9", 4, 17))
    rz.narrate(s, "You hear laughter in the dark.", 7, 123, CARDS)
    assert s["speech"] == {"id": "z7", "text": "You hear laughter in the dark.", "ts": 123}
    quiet = zstate(orc("or9", 4, 17))
    rz.zargon_turn(quiet, QUEST, [{"monster": "or9", "to": [4, 16]}], "", FX)
    assert "speech" not in quiet
    rz.zargon_turn(s, QUEST, [{"monster": "or9", "to": [4, 16]}], "The orc creeps closer.", FX)
    assert s["speech"] == {"id": "z9", "text": "The orc creeps closer.", "ts": 0}
    rz.narrate(s, "", 8, 0, CARDS, note={"text": "A dusty shelf."})
    assert s["speech"]["id"] == "z9"


# ----- gm_adjust refuses malformed patches with a reason (issue #119) -----

@pytest.mark.parametrize("patch, msg", [
    ({"heroes": {"elf": {"hp": None}}}, "cannot be cleared"),
    ({"monsters": {"or9": {"hp": None}}}, "cannot be cleared"),
    ({"heroes": {"elf": 5}}, "must be an object of fields"),
    ({"heroes": [1]}, "heroes must be an object"),
    ({"monsters": "or9"}, "monsters must be an object"),
    ({"doors": ["H:3:18"]}, "doors must be an object"),
    ({"heroes": {"elf": {"hp": True}}}, "whole number"),
    ({"heroes": {"elf": {"maxHp": -3}}}, "at least 1"),
    ({"heroes": {"elf": {"gold": -1}}}, "at least 0"),
    ({"allies": {"ragnar": {"x": None}}}, "cannot be cleared"),
])
def test_gm_adjust_refuses_a_malformed_patch(patch, msg):
    s = zstate(orc("or9", 4, 17))
    s["allies"] = {"ragnar": {"id": "ragnar", "x": 4, "y": 14, "body": 2, "maxBody": 2, "alive": True,
                              "escort": "elf", "safe": True}}
    before = json.dumps(s, sort_keys=True)
    with pytest.raises(Illegal, match=msg):
        rz.gm_adjust(s, QUEST, patch, "test")
    assert json.dumps(s, sort_keys=True) == before


def test_gm_adjust_null_removes_an_optional_field_of_an_ally_too():
    s = zstate()
    s["allies"] = {"ragnar": {"id": "ragnar", "x": 4, "y": 14, "body": 2, "maxBody": 2, "alive": True,
                              "escort": "elf", "safe": True}}
    rz.gm_adjust(s, QUEST, {"allies": {"ragnar": {"safe": None, "body": 1}}}, "He trips.")
    assert "safe" not in s["allies"]["ragnar"] and s["allies"]["ragnar"]["body"] == 1


def test_a_tool_that_hits_a_bug_answers_server_error_and_changes_nothing(tmp_path, monkeypatch):
    async def go():
        store = DocStore(tmp_path / "s.json")
        await store.set("zargon/quest1", QUEST)
        await store.set("game/state", zstate(orc("or9", 4, 17)))
        before = store.get("game/state")

        def broken(*a, **kw):
            raise KeyError("body")
        monkeypatch.setattr(rz, "gm_adjust", broken)
        out = await zg.gm_adjust(store, {"heroes": {"elf": {"body": 3}}}, "test")
        assert out["ok"] is False and out["error"] == "server_error" and "KeyError" in out["message"]
        assert store.get("game/state") is before
    asyncio.run(go())


# ----- expect_rev: a call repeated after a lost reply is not applied twice (issue #118) -----

def test_expect_rev_refuses_a_call_once_the_game_moved_on(tmp_path):
    async def go():
        store = DocStore(tmp_path / "s.json")
        await store.set("zargon/quest1", QUEST)
        await store.set("game/state", {**zstate(), "rev": 7})
        rev = (await zg.get_situation(store))["rev"]
        assert rev == 7
        first = await zg.place_monster(store, "orc", [4, 17], expect_rev=rev)
        assert first["ok"] and first["rev"] == 8
        again = await zg.place_monster(store, "orc", [4, 17], expect_rev=rev)      # the same call, sent twice
        assert again["ok"] is False and again["error"] == "rev_moved" and again["rev"] == 8
        assert "get_situation" in again["message"]
        assert list(store.get("game/state").data["monsters"]) == [first["monster"]["id"]]
        assert (await zg.narrate(store, CARDS, "Hm.", expect_rev=8))["ok"]
    asyncio.run(go())


# ----- a campaign opened in the middle of a change (issue #120) -----

def test_a_change_is_refused_when_another_campaign_opens_while_it_waits(tmp_path):
    from hqgm.changes import change

    async def go():
        a = DocStore(tmp_path / "a.json")
        await a.set("game/state", zstate())                    # no quest map stored: change() loads it, and waits
        b = DocStore(tmp_path / "b.json")
        await b.set("game/state", {**zstate(), "marker": "b"})
        b_before = (tmp_path / "b.json").read_text(encoding="utf-8")
        gate, waiting = asyncio.Event(), asyncio.Event()

        async def slow_board(path, doc):                         # a board that takes its time over the quest map
            if path == "zargon/quest1" and doc is not None:
                waiting.set()
                await gate.wait()
        a.add_listener(slow_board)

        def fn(d):
            d.state["round"] = 99
        task = asyncio.create_task(change(a, "zargon", fn))
        await waiting.wait()
        await a.switch(tmp_path / "b.json")                     # the players open campaign b meanwhile
        gate.set()
        out = await zg._guard(lambda: task)
        assert out["ok"] is False and out["error"] == "version_conflict"
        assert a.get("game/state").data.get("round") != 99
        assert "zargon/quest1" not in a.paths()
        assert (tmp_path / "b.json").read_text(encoding="utf-8") == b_before
    asyncio.run(go())
