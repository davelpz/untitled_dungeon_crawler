"""End-to-end golden game smoke test for Untitled Dungeon Crawler (GDD v1.4):
plays a full multi-hero round with fixed movement, door reveal, d20+d6 combat, Hero Abilities,
cooldown spells, monster 2-action GM turn, out-of-combat cooldown recovery, and quest completion."""

from __future__ import annotations

import json
from pathlib import Path

from rigs import FX, Dice

from hqgm import dice
from hqgm.actions import apply_action
from hqgm.rules import campaign as camp
from hqgm.rules import ending, tactics
from hqgm.rules.intents import new_game

ROOT = Path(__file__).resolve().parent.parent
Q1 = json.loads((ROOT / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))


def test_golden_game_full_gdd_v14_loop():
    prev = dice.set_rng(Dice(reds=(18, 4, 4, 4, 15, 3, 3)))
    try:
        s = new_game(Q1)
        assert s["phase"] == "heroes" and s["active"] == "barbarian"
        assert s["turn"]["actionsLeft"] == 2

        # 1. Barbarian moves (1 Action) to the stairway door and opens it (Free):
        apply_action(s, Q1, "start_move", {}, FX)
        assert s["turn"]["actionsLeft"] == 1 and s["turn"]["moveLeft"] == 6
        for sq in ([2, 14], [3, 14], [3, 15], [3, 16], [3, 17]):
            apply_action(s, Q1, "step", {"to": sq}, FX)
        apply_action(s, Q1, "open_door", {"key": "H:3:18"}, FX)
        assert s["doors"]["H:3:18"] == "open"
        # Place a tough orc right in the doorway corridor so it survives into Round 2:
        s["monsters"]["or_test"] = {
            "id": "or_test", "t": "orc", "x": 3, "y": 18, "name": None,
            "hp": 30, "maxHp": 30, "movement": 6, "accuracy": 2, "power": 2, "evasion": 11, "armor": 2,
        }
        s["seenM"].append("or_test")

        # 2. Barbarian uses Reckless Strike (2nd Action, CD 3):
        apply_action(s, Q1, "use_ability", {"ability": "Reckless Strike", "target": "or_test"}, FX)
        assert s["turn"]["actionsLeft"] == 0
        assert s["heroes"]["barbarian"]["cooldowns"]["Reckless Strike"] == 3
        apply_action(s, Q1, "end_turn", {}, FX)

        # 3. Dwarf, Elf, Wizard take turns (Wizard casts Tempest to stagger surviving orc if alive):
        assert s["active"] == "dwarf"
        apply_action(s, Q1, "end_turn", {}, FX)
        assert s["active"] == "elf"
        apply_action(s, Q1, "end_turn", {}, FX)
        assert s["active"] == "wizard"
        if "or_test" in s["monsters"]:
            s["heroes"]["wizard"].update(x=3, y=16)
            apply_action(s, Q1, "cast_spell", {"spell": "Tempest", "target": "or_test"}, FX)
            assert s["heroes"]["wizard"]["cooldowns"]["Tempest"] == 4
            assert s["monsters"]["or_test"]["actionsPenalty"] == 1
        apply_action(s, Q1, "end_turn", {}, FX)

        # 4. Zargon's turn plays via Auto-GM (tactics.play_turn) with passive defense -> Round 2:
        if s["phase"] == "zargon":
            tactics.play_turn(s, Q1, FX)
        assert s["phase"] == "heroes" and s["round"] == 2 and s["active"] == "barbarian"
        # Barbarian's cooldown ticked down at start of Round 2:
        assert s["heroes"]["barbarian"]["cooldowns"].get("Reckless Strike", 0) <= 2

        # 5. Clear monsters -> out-of-combat LoS reset clears all cooldowns:
        s["monsters"] = {}
        apply_action(s, Q1, "end_turn", {}, FX)
        assert s["heroes"]["barbarian"].get("cooldowns") == {}
        assert s["heroes"]["wizard"].get("cooldowns") == {}

        # 6. Mark Verag dead and return everyone to the stairway -> Quest won + Armory transition:
        s["dead"].append("ga1")
        st = s["board"]["stairs"]
        for h in s["heroes"].values():
            h.update(x=st["x"], y=st["y"])
        ending.check(s, Q1)
        assert s["questOver"]["outcome"] == "won"
        c = camp.new_campaign()
        camp.end_quest(c, s, Q1, "won")
        assert 1 in c["completed"]
    finally:
        dice.set_rng(prev)
