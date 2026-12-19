"""The shared figures module (issue #4): occupancy, step checks, stepping off rubble, free squares.

Most of hqgm.rules.figures is covered through the intents, traps and allies tests. These pin down what
the module decides on its own, including the two places where merging the copies changed behaviour:
an ally now counts as taken when a hero steps off rubble, and summoned or wandering monsters are no longer
placed on an ally's square.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hqgm.rules import Illegal
from hqgm.rules import figures as fg
from hqgm.rules.intents import new_game

ROOT = Path(__file__).resolve().parent.parent
Q1 = json.loads((ROOT / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))


def corridor_state() -> dict:
    """Quest 1 with the Barbarian alone in the open corridor at (12, 12), the others parked far away."""
    s = new_game(Q1)
    s["monsters"] = {}
    s["heroes"]["barbarian"].update(x=12, y=12)
    for hid, (x, y) in zip(("dwarf", "elf", "wizard"), [(0, 0), (25, 0), (0, 18)], strict=True):
        s["heroes"][hid].update(x=x, y=y)
    return s


def ally(x: int, y: int) -> dict:
    return {"ragnar": {"id": "ragnar", "name": "Sir Ragnar", "x": x, "y": y, "body": 2, "maxBody": 2, "defend": 2,
                       "moveDice": 1, "escort": "barbarian", "alive": True}}


def test_label_names_heroes_and_passes_unknown_ids_through():
    assert fg.label("barbarian") == "Barbarian"
    assert fg.label("ragnar") == "ragnar"
    assert fg.label(None) == ""


def test_occupied_counts_heroes_monsters_and_allies_but_not_the_fallen():
    s = corridor_state()
    s["monsters"] = {"go1": {"id": "go1", "t": "goblin", "x": 14, "y": 12}}
    s["allies"] = ally(12, 13)
    s["heroes"]["dwarf"]["alive"] = False
    taken = fg.occupied(s)
    assert {"12,12", "14,12", "12,13"} <= taken
    assert "0,0" not in taken                       # the fallen Dwarf


def test_hero_at_and_on_stairs():
    s = corridor_state()
    assert fg.hero_at(s, 12, 12) == "barbarian"
    assert fg.hero_at(s, 12, 12, except_hero="barbarian") is None
    st = s["board"]["stairs"]
    assert fg.on_stairs(s, st["x"] + 1, st["y"] + 1)
    assert not fg.on_stairs(s, st["x"] + 2, st["y"])


def test_check_step_refuses_diagonals_and_walls():
    s = corridor_state()
    with pytest.raises(Illegal, match="never diagonally"):
        fg.check_step(s, Q1, (12, 12), (13, 13))
    with pytest.raises(Illegal, match="never diagonally"):
        fg.check_step(s, Q1, (12, 12), (14, 12))
    fg.check_step(s, Q1, (12, 12), (13, 12))     # open corridor: fine


def test_check_step_is_stopped_by_a_monster_unless_passing_through():
    s = corridor_state()
    s["monsters"] = {"go1": {"id": "go1", "t": "goblin", "x": 13, "y": 12}}
    with pytest.raises(Illegal, match="a monster"):
        fg.check_step(s, Q1, (12, 12), (13, 12))
    fg.check_step(s, Q1, (12, 12), (13, 12), through_monsters=True)   # Veil of Mist


def test_free_neighbours_skips_figures_but_not_the_one_standing_there():
    s = corridor_state()
    around = set(fg.free_neighbours(s, 12, 12))
    s["monsters"] = {"go1": {"id": "go1", "t": "goblin", "x": 13, "y": 12}}
    s["allies"] = ally(11, 12)
    now = set(fg.free_neighbours(s, 12, 12))
    assert (13, 12) in around and (13, 12) not in now
    assert (11, 12) in around and (11, 12) not in now     # merged copies: an ally is taken too
    assert now == around - {(13, 12), (11, 12)}


def test_free_squares_around_never_uses_an_ally_square():
    s = corridor_state()
    s["allies"] = ally(13, 12)
    squares = fg.free_squares_around(s, Q1, 12, 12, 6)
    assert (13, 12) not in squares and (12, 12) not in squares
    assert len(squares) == len(set(squares))


def test_can_see_along_an_open_corridor_but_not_through_a_figure():
    s = corridor_state()
    assert fg.can_see(s, Q1, (12, 12), (12, 12))
    assert fg.can_see(s, Q1, (12, 12), (15, 12))
    s["monsters"] = {"go1": {"id": "go1", "t": "goblin", "x": 13, "y": 12}}
    assert not fg.can_see(s, Q1, (12, 12), (15, 12))


def test_sir_ragnar_does_not_block_hero_los_but_blocks_monster_los():
    """GDD v1.4 section 5.3: Allies do not block hero Line of Sight; enemies do."""
    s = corridor_state()
    s["allies"] = ally(13, 12)
    assert fg.can_see(s, Q1, (12, 12), (15, 12), viewer_side="hero")
    assert not fg.can_see(s, Q1, (12, 12), (15, 12), viewer_side="monster")
    s["allies"]["ragnar"]["alive"] = False          # a fallen ally blocks nobody
    assert fg.can_see(s, Q1, (12, 12), (15, 12), viewer_side="monster")
