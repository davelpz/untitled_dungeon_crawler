"""Shared test helpers for the rules tests: Quest 1, scripted dice, a hero's or Zargon's turn with given
monsters. The ``rig`` fixture that installs scripted dice is in conftest.py. Also ``free_port`` for the servers the tests
start (here, not in conftest.py: tests/ui/ has a conftest.py too, so ``from conftest import`` may find the wrong one)."""

from __future__ import annotations

import json
import socket
from pathlib import Path

from hqgm.rules.intents import new_game

ROOT = Path(__file__).resolve().parent.parent
QUEST = json.loads((ROOT / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))
FX = {"id": "s5", "ts": 0}
# Room O (the stairway) holds all four heroes at the start: barbarian 1,14  dwarf 2,14  elf 1,15  wizard 2,15.


class Dice:
    """Scripted dice. ``faces`` for combat dice (cycled), ``reds`` for red dice (cycled)."""

    def __init__(self, faces=("skull",), reds=(1,)):
        self.faces, self.reds, self.i, self.j = list(faces), list(reds), 0, 0

    def choice(self, seq):
        f = self.faces[self.i % len(self.faces)]
        self.i += 1
        return f

    def randint(self, a, b):
        r = self.reds[self.j % len(self.reds)]
        self.j += 1
        return r


class FixedRng:
    """Scripted sequence of randint() values for deterministic d20+d6 tests."""

    def __init__(self, ints: list[int]):
        self._ints = list(ints)

    def randint(self, a: int, b: int) -> int:
        return self._ints.pop(0)

    def choice(self, seq):
        return seq[0]


def orc(mid, x, y, **kw):
    m = {"id": mid, "t": "orc", "x": x, "y": y, "name": None,
         "hp": 7, "maxHp": 7, "movement": 6, "accuracy": 2, "power": 2, "evasion": 10, "armor": 1}
    if "move" in kw:
        kw = {**kw, "movement": kw["move"]}
    if "body" in kw:
        kw = {**kw, "hp": kw["body"], "maxHp": kw.get("maxBody", kw.get("maxHp", kw["body"]))}
    return {**m, **kw}


def turn_of(hero: str, *monsters, moves: int = 0) -> dict:
    s = new_game(QUEST)
    s["active"] = hero
    s["turn"].update(hero=hero, moveLeft=moves, moveRoll=moves or None)
    s["monsters"] = {m["id"]: m for m in monsters}
    s["seenM"] = [m["id"] for m in monsters]
    return s


def zturn(*monsters) -> dict:
    s = new_game(QUEST)
    s.update(phase="zargon", active=None, turn=None, zargonDone=False)
    s["monsters"] = {m["id"]: m for m in monsters}
    s["seenM"] = [m["id"] for m in monsters]
    return s


def search_state(hero: str, x: int, y: int, kind: str = "treasure") -> dict:
    s = turn_of(hero)
    s["heroes"][hero].update(x=x, y=y)
    s["requests"] = [{"hero": hero, "kind": kind, "round": 1, "x": x, "y": y}]
    return s


def free_port() -> int:
    """A TCP port nobody listens on now, for a test server."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
