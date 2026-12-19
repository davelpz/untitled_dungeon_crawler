"""Quest 14, Return to Barak Tor: the Witch Lord with his own stats and spells, harmed only by the Spirit Blade; the
Spell Ring for whoever destroys him (note X); the win and the title of Champion for every survivor."""

from __future__ import annotations

import json
from pathlib import Path

from rigs import FX

from hqgm.quests import validate
from hqgm.rules import campaign as camp
from hqgm.rules import effects as fx_
from hqgm.rules import ending, events
from hqgm.rules.intents import new_game

Q14 = json.loads((Path(__file__).resolve().parents[1] / "data" / "quests" / "base" / "quest14.json")
                 .read_text(encoding="utf-8"))


def witch_lord(s: dict) -> dict:
    from hqgm import roster
    wl = next(m for m in Q14["monsters"] if m["id"] == "witch_lord")
    base = roster.new_monster(wl["t"], wl["id"], wl["x"], wl["y"], name=wl.get("name"))
    s["monsters"]["witch_lord"] = {**base, **wl, "maxHp": wl.get("hp", base["hp"])}
    return s["monsters"]["witch_lord"]


def test_quest_14_is_valid_with_the_witch_lords_stats_and_spells():
    assert validate(Q14) == []
    wl = next(m for m in Q14["monsters"] if m["id"] == "witch_lord")
    assert (wl["hp"], wl["movement"], wl["accuracy"], wl["power"], wl["evasion"], wl["armor"]) == (20, 7, 4, 4, 12, 4)
    assert wl["spells"] == {"Summon Undead": 1, "Fear": 2, "Ball of Flame": 1, "Command": 1, "Tempest": 1}
    assert wl["harmedOnlyBy"] == "Spirit Blade" and Q14["wandering"] == "mummy"


def test_only_the_spirit_blade_harms_him():
    wl = witch_lord(new_game(Q14))
    assert fx_.immune(wl, weapon="Broadsword") and fx_.immune(wl, spell="Ball of Flame")
    assert fx_.immune(wl, weapon="Spirit Blade") is None


def test_his_destroyer_gets_the_spell_ring_and_the_survivors_are_named_champion():
    s = new_game(Q14)
    fx_.record_kill(s, "witch_lord", witch_lord(s), "barbarian")
    events.check(s, Q14, FX, 5, 0)
    assert s["items"]["barbarian"] == ["Spell Ring"]
    assert s["note"]["title"] == "The Witch Lord is destroyed!"
    st = s["board"]["stairs"]
    for h in s["heroes"].values():
        h.update(x=st["x"], y=st["y"])
    s["heroes"]["elf"].update(alive=False, hp=0)          # the Elf fell on the way
    ending.check(s, Q14)
    assert s["questOver"]["outcome"] == "won"
    c = camp.new_campaign()
    camp.end_quest(c, s, Q14, "won")
    assert c["heroes"]["barbarian"]["titles"] == ["Champion"] and "Spell Ring" in c["heroes"]["barbarian"]["items"]
    assert not c["heroes"]["elf"].get("titles")
