"""Tests for multi-floor / multi-zone quests (Phase 2 of issue #24)."""

from __future__ import annotations

from typing import Any

import pytest

from hqgm import actions, quests
from hqgm.rules import Illegal, ending, intents, options, zones
from hqgm.server import browser_view
from hqgm.store import Doc

FX = {"id": "s1", "ts": 1000}


def _two_floor_quest() -> dict[str, Any]:
    """A 2-zone quest: Upper Keep (10x8) connected via stairs to The Crypt (12x8)."""
    return {
        "id": 101,
        "name": "The Two-Tier Keep",
        "goal": "Descend to the crypt and destroy the skeleton.",
        "parchment": "Descend below the keep.",
        "startZone": "upper",
        "zones": {
            "upper": {
                "name": "Upper Keep",
                "layout": {
                    "width": 10,
                    "height": 8,
                    "theme": "dungeon",
                    "rooms": {
                        "entry": [[1, 1, 4, 4]],
                        "stair_hall": [[5, 1, 8, 4]],
                    },
                },
                "stairs": {"x": 1, "y": 1},
                "rock": [],
                "doors": [{"key": "V:5:2", "d": "V", "x": 5, "y": 2}],
                "blocked": [],
                "furniture": [],
                "monsters": [{"id": "g1", "t": "goblin", "x": 6, "y": 2}],
                "letters": {},
                "notes": {},
                "transitions": [
                    {
                        "id": "to_crypt",
                        "x": 7,
                        "y": 2,
                        "toZone": "crypt",
                        "to": [[1, 1], [2, 1], [1, 2], [2, 2]],
                        "label": "Descend to the Crypt",
                        "kind": "stairs",
                    }
                ],
            },
            "crypt": {
                "name": "The Crypt",
                "layout": {
                    "width": 12,
                    "height": 8,
                    "theme": "crypt",
                    "rooms": {
                        "landing": [[1, 1, 4, 4]],
                        "tomb": [[5, 1, 10, 5]],
                    },
                },
                "rock": [],
                "doors": [{"key": "V:5:2", "d": "V", "x": 5, "y": 2}],
                "blocked": [],
                "furniture": [],
                "monsters": [{"id": "sk1", "t": "skeleton", "x": 7, "y": 3}],
                "letters": {},
                "notes": {},
                "transitions": [
                    {
                        "id": "to_upper",
                        "x": 1,
                        "y": 1,
                        "toZone": "upper",
                        "to": [[7, 2], [7, 3], [6, 3], [8, 2]],
                        "label": "Ascend to Upper Keep",
                        "kind": "portal",
                    }
                ],
            },
        },
        "wandering": "goblin",
        "win": {"killed": ["sk1"], "home": False},
    }


def test_validate_multi_zone_quest_and_catch_bad_transitions():
    q = _two_floor_quest()
    assert quests.validate(q) == []

    bad = _two_floor_quest()
    bad["startZone"] = "missing"
    bad["zones"]["upper"]["transitions"][0]["toZone"] = "nowhere"
    bad["zones"]["crypt"]["transitions"][0]["kind"] = "teleporter"
    errs = quests.validate(bad)
    assert any("startZone" in e for e in errs)
    assert any("target zone" in e for e in errs)
    assert any("kind must be one of" in e for e in errs)


def test_multi_zone_whole_party_transition_persistence_and_fog_secrecy():
    q = _two_floor_quest()
    state = intents.new_game(q)
    assert state["zone"] == "upper"
    assert state["board"]["zone"] == "upper"
    assert state["board"]["zoneName"] == "Upper Keep"

    # Unexplored transition in stair_hall is NOT leaked to browsers yet!
    pub0 = browser_view("game/state", Doc(state, 1, 0))
    assert pub0 is not None
    assert "zones" not in pub0
    assert pub0["board"].get("transitions") == []

    # Open door V:5:2 to reveal stair_hall (contains goblin g1 and transition to_crypt at 7,2).
    state["heroes"]["barbarian"]["x"], state["heroes"]["barbarian"]["y"] = 4, 2
    actions.apply_action(state, q, "open_door", {"key": "V:5:2", "hero": "barbarian"}, FX)
    assert "g1" in state["monsters"]
    pub1 = browser_view("game/state", Doc(state, 2, 0))
    assert pub1 is not None
    assert [t["id"] for t in pub1["board"]["transitions"]] == ["to_crypt"]

    # Cannot transition when not standing on the transition square.
    with pytest.raises(Illegal, match="Stand on the stairs or portal"):
        actions.apply_action(state, q, "change_zone", {"transition": "to_crypt", "hero": "barbarian"}, FX)

    # Stand on (7, 2) -> options offer to_crypt, then transition the whole party to "crypt".
    state["heroes"]["barbarian"]["x"], state["heroes"]["barbarian"]["y"] = 7, 2
    opts = options.hero_options(state)
    assert [t["id"] for t in opts["turn"]["transitions"]] == ["to_crypt"]

    actions.apply_action(state, q, "change_zone", {"transition": "to_crypt", "hero": "barbarian"}, FX)
    assert state["zone"] == "crypt"
    assert state["board"]["zone"] == "crypt"
    assert state["board"]["zoneName"] == "The Crypt"
    assert state["board"]["layout"]["width"] == 12
    assert state["board"]["layout"]["theme"] == "crypt"
    # Whole living party moved together to the crypt landing squares; Upper Keep's goblin is NOT in Crypt.
    assert (state["heroes"]["barbarian"]["x"], state["heroes"]["barbarian"]["y"]) == (1, 1)
    assert (state["heroes"]["dwarf"]["x"], state["heroes"]["dwarf"]["y"]) == (2, 1)
    assert "g1" not in state["monsters"]
    assert "landing" in state["rooms"]
    assert "tomb" not in state["rooms"]

    # Server browser_view never leaks inactive "upper" zone snapshot.
    pub2 = browser_view("game/state", Doc(state, 3, 0))
    assert pub2 is not None
    assert "zones" not in pub2
    assert "tomb" not in pub2["board"]["layout"]["rooms"]
    assert [t["id"] for t in pub2["board"]["transitions"]] == ["to_upper"]

    # Return to Upper Keep -> previous doors, revealed rooms, and goblin g1 are preserved!
    actions.apply_action(state, q, "change_zone", {"transition": "to_upper", "hero": "barbarian"}, FX)
    assert state["zone"] == "upper"
    assert state["doors"].get("V:5:2") == "open"
    assert "stair_hall" in state["rooms"]
    assert "g1" in state["monsters"]


def test_multi_zone_win_condition_tracks_monsters_across_zones():
    q = _two_floor_quest()
    q["win"] = {"killed": "all", "home": False}
    state = intents.new_game(q)
    assert len(zones.all_quest_monsters(q)) == 2
    state["dead"] = ["g1"]
    assert ending.outcome(state, q) is None
    state["dead"] = ["g1", "sk1"]
    res = ending.outcome(state, q)
    assert res is not None and res["outcome"] == "won"
