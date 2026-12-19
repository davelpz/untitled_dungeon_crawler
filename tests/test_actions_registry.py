"""The action registry (issue #9): every action is known in one place, and bad arguments are refused with
a message that shows the right shape."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hqgm import actions
from hqgm.rules import Illegal, fx_rev
from hqgm.rules.intents import new_game

ROOT = Path(__file__).resolve().parent.parent
Q1 = json.loads((ROOT / "data" / "quests" / "base" / "quest1.json").read_text(encoding="utf-8"))
FX = {"id": "s1", "ts": 0}

# Handled by act() itself, not apply_action: they do more than change game/state.
STORE_ACTIONS = {"new_game", "buy", "equip", "rename_hero", "start_quest", "set_spell_schools"}


def test_every_action_has_a_handler_except_the_ones_act_runs():
    without = {name for name, a in actions.REGISTRY.items() if a.run is None}
    assert without == STORE_ACTIONS


@pytest.mark.parametrize("action", sorted(STORE_ACTIONS) + ["no_such_action"])
def test_apply_action_refuses_what_it_does_not_run(action):
    with pytest.raises(Illegal, match="Unknown action"):
        actions.apply_action(new_game(Q1), Q1, action, {}, FX)


@pytest.mark.parametrize("action,args,shape", [
    ("step", {}, '"to": [x, y]'),
    ("step", {"to": [1, 2, 3]}, '"to": [x, y]'),
    ("jump", {}, '"trap": [x, y]'),
    ("jump", {"trap": [3, 15]}, '"to": [x, y], the landing square'),
    ("disarm", {"trap": "3,15"}, '"trap": [x, y]'),
    ("open_door", {}, '"key"'),
    ("adjust_body", {"hero": "elf", "delta": "lots"}, '"delta"'),
])
def test_bad_arguments_say_what_to_send(action, args, shape):
    s = new_game(Q1)
    s["turn"]["moveLeft"] = 5
    with pytest.raises(Illegal) as e:
        actions.apply_action(s, Q1, action, args, FX)
    assert shape in str(e.value)


def test_fx_rev_reads_board_and_zargon_ids():
    assert fx_rev({"id": "s12"}) == 12
    assert fx_rev({"id": "z7"}) == 7
