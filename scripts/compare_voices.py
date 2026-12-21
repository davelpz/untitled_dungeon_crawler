"""Hear the models Malakor can speak with side by side, on the same six moments of a game (issue #105, step 2).

    .venv\\Scripts\\python scripts\\compare_voices.py                  every model, every moment (18 paid requests)
    .venv\\Scripts\\python scripts\\compare_voices.py opus haiku       only these models
    .venv\\Scripts\\python scripts\\compare_voices.py --show           print what Claude is sent; asks nothing, costs nothing

It uses the game's own report, texts and request (hqgm.rules.brief, data/zargon_character.md and zargon_turn.md, hqgm.mind), so
what it prints is what the table would hear. Each line comes with its waiting time and price, and the totals are at the
end. It touches no save. It needs the same Claude API account as the game.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path
from typing import Any

from hqgm.mind import MODELS, ClaudeMind, MindError
from hqgm.roster import new_monster
from hqgm.rules.brief import SCHEMA, brief, check_answer
from hqgm.rules.intents import new_game
from hqgm.zargon_voice import task_text

QUEST = json.loads((Path(__file__).resolve().parent.parent / "data/quests/base/quest1.json").read_text(encoding="utf-8"))


def moment(log: list[str], monsters: list[dict[str, Any]], round_no: int = 4, **hps: int) -> dict[str, Any]:
    """A game of Quest 1 in the middle of Malakor's turn, with this log, these monsters and the heroes this hurt."""
    s: Any = new_game(QUEST)
    s.update(phase="zargon", active=None, turn=None, round=round_no, monsters={m["id"]: m for m in monsters},
             log=[{"r": round_no, "m": line} for line in log])
    for hid, hp in hps.items():
        s["heroes"][hid].update(hp=hp, body=hp, alive=hp > 0)
    return s


def monster(kind: str, mid: str, x: int, y: int, name: str | None = None, **extra: Any) -> dict[str, Any]:
    return {**new_monster(kind, mid, x, y, name), **extra}


BALUR = monster("dread_sorcerer", "balur", 1, 16, "Balur", hp=4, spells={"Ball of Flame": 1, "Fear": 1, "Tempest": 1})
OLD = {"notes": ["The Dwarf slew Ulag, my warlord, in Quest 3.",
                 "The Elf fled down the stairs in Quest 2 and left the Wizard behind.",
                 "I promised the Barbarian a cell with no window."], "grudge": "dwarf",
       "lines": ["Ulag snored, Dwarf, but he was my snorer."]}

# (title, game, notebook, news between his turns)
MOMENTS: list[tuple[str, dict[str, Any], dict[str, Any], str]] = [
    ("The first turn ever", moment(["Barbarian opens a door: 2 Goblins.",
                                    "Barbarian attacks Goblin: rolls 5+4=9 vs Evasion 11, miss!"],
                                   [monster("goblin", "g1", 3, 15), monster("goblin", "g2", 3, 16)], 1), {}, ""),
    ("A hero nearly dies", moment(["Orc attacks the Wizard: rolls 15+2=17 vs Evasion 11, hit for 7(4+3) = 7 dmg (1 HP left).",
                                   "Wizard drinks a Potion of Healing: 4 HP restored."],
                                  [monster("orc", "o1", 3, 15)], wizard=5), {}, ""),
    ("The heroes search instead of fighting",
     moment(["Dwarf searches for treasure: 25 gold.", "Elf searches for treasure: nothing.",
             "Barbarian moves (up to 6 squares)."],
            [monster("orc", "o1", 3, 15)]), OLD, ""),
    ("A sorcerer with spells, and an old grudge",
     moment(["Dwarf attacks Balur: rolls 14+4=18 vs Evasion 11, hit for 8(5+3) - 1 Armor = 7 dmg (4 HP left)."],
            [BALUR, monster("orc", "o1", 3, 15)], dwarf=5, elf=2), OLD, ""),
    ("The Elf falls", moment(["Orc attacks the Elf: rolls 16+2=18 vs Evasion 12, hit for 10(5+5) = 10 dmg (0 HP left). "
                              "The Elf has fallen!"],
                             [monster("orc", "o1", 3, 15)], elf=0), OLD, "Elf just fell."),
    ("His gargoyle is destroyed",
     moment(["Barbarian attacks Verag: rolls 20+4=24 vs Evasion 10 CRITICAL HIT! Verag is destroyed!"], [], barbarian=2), OLD,
     "The heroes just destroyed Verag, one of your own."),
]


async def compare(models: list[str]) -> int:
    mind = ClaudeMind()
    why = mind.unavailable_reason()
    if why:
        print(why)
        return 1
    character = task_text("turn")
    totals = {k: [0.0, 0.0, 0] for k in models}                # dollars, seconds, answers
    for title, state, memory, news in MOMENTS:
        print(f"\n== {title} ==")
        for key in models:                                     # one at a time: the waiting times are the table's
            try:
                r = await mind.ask(key, character, brief(state, QUEST, memory, news), SCHEMA)  # type: ignore[arg-type]
            except MindError as e:
                print(f"  {MODELS[key].label}: no answer ({e})")
                continue
            a = check_answer(state, r.data, memory)            # type: ignore[arg-type]
            extras = [f"grudge: {a.grudge}" if a.grudge else "", f"wishes: {a.wish.spell} on {a.wish.target}" if a.wish else "",
                      f"notes: {' / '.join(a.remember)}" if a.remember else ""]
            print(f"  {MODELS[key].label} ({r.seconds:.1f} s, ${r.cost:.4f})\n    {a.line}")
            print("".join(f"    {x}\n" for x in extras if x), end="")
            totals[key][0] += r.cost
            totals[key][1] += r.seconds
            totals[key][2] += 1
    print("\n== Totals ==")
    for key, (cost, seconds, n) in totals.items():
        if n:
            print(f"  {MODELS[key].label}: {seconds / n:.1f} s and ${cost / n:.4f} an answer, "
                  f"${20 * cost / n:.2f} for 20")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Compare the models Malakor can speak with.")
    ap.add_argument("models", nargs="*", help=f"any of {', '.join(MODELS)} (default: all)")
    ap.add_argument("--show", action="store_true", help="print the character text and the reports, and ask nothing")
    args = ap.parse_args()
    if args.show:
        print(task_text("turn"))
        for title, state, memory, news in MOMENTS:
            print(f"\n======== {title} ========\n{brief(state, QUEST, memory, news)}")      # type: ignore[arg-type]
        return 0
    unknown = [m for m in args.models if m not in MODELS]
    if unknown:
        ap.error(f"unknown model {', '.join(unknown)}: choose from {', '.join(MODELS)}")
    return asyncio.run(compare(args.models or list(MODELS)))


if __name__ == "__main__":
    sys.exit(main())
