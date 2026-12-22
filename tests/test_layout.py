"""Tests for data-driven BoardLayout, quest validation, custom-map gameplay, and fog-of-war secrecy (Phase 1)."""

from __future__ import annotations

from typing import Any

from hqgm import board, quests
from hqgm.board import CLASSIC_LAYOUT, BoardLayout, layout_for, layout_from_dict
from hqgm.rules import geometry, intents, movement, options, reveal
from hqgm.server import browser_view
from hqgm.store import Doc


def _custom_quest() -> dict[str, Any]:
    """A compact 12x10 custom cavern quest with openEdges, explicit internal wall, void corner, and hidden room."""
    return {
        "id": 99,
        "name": "The Sunken Cavern",
        "goal": "Clear the cavern.",
        "parchment": "Descend into the sunken cavern.",
        "layout": {
            "width": 12,
            "height": 10,
            "theme": "cavern",
            "rooms": {
                "entry": [[1, 1, 4, 4]],
                "hall": [[5, 1, 8, 4]],
                "vault": [[5, 6, 10, 8]],
            },
            "walls": ["V:3:2"],
            "openEdges": ["V:5:2"],
            "void": ["0,0", "11,9"],
        },
        "stairs": {"x": 1, "y": 1},
        "rock": ["10,1"],
        "doors": [
            {"key": "H:6:6", "d": "H", "x": 6, "y": 6},
            {"key": "H:6:5", "d": "H", "x": 6, "y": 5},
        ],
        "blocked": [],
        "furniture": [
            {"id": "f1", "t": "chest", "x": 9, "y": 7, "w": 1, "h": 1},
        ],
        "monsters": [
            {"id": "m1", "t": "goblin", "x": 7, "y": 7},
        ],
        "letters": {},
        "wandering": "goblin",
        "notes": {},
    }


def test_classic_layout_parity():
    assert CLASSIC_LAYOUT.w == 26
    assert CLASSIC_LAYOUT.h == 19
    assert CLASSIC_LAYOUT.theme == "dungeon"
    assert CLASSIC_LAYOUT.rooms == board.ROOMS
    assert CLASSIC_LAYOUT.region == board.REGION
    assert board.is_wall_edge("V", 0, 0) is True
    assert board.is_wall_edge("V", 26, 0) is True
    assert board.is_wall_edge("H", 0, 0) is True
    assert board.is_wall_edge("H", 0, 19) is True
    assert board.is_wall_edge("V", 5, 1) is True    # between room A and room B
    assert board.is_wall_edge("V", 2, 1) is False   # inside room A


def test_custom_layout_geometry_walls_open_edges_and_void():
    q = _custom_quest()
    lay = layout_for(q)
    assert lay.w == 12 and lay.h == 10 and lay.theme == "cavern"
    assert lay.reg(2, 2) == "entry"
    assert lay.reg(6, 2) == "hall"
    assert lay.reg(6, 5) is None
    assert lay.is_void(0, 0) is True
    assert lay.is_playable(0, 0) is False
    assert lay.is_playable(1, 0) is True

    # Void boundary creates a wall automatically between playable (1,0) and void (0,0),
    # while outer edge of void (V:0:0) has neither side playable so is_wall_edge is False.
    assert lay.is_wall_edge("V", 1, 0) is True
    assert lay.is_wall_edge("V", 0, 0) is False

    # Explicit internal wall V:3:2 blocks movement, melee, and LoS inside "entry".
    assert lay.is_wall_edge("V", 3, 2) is True
    assert geometry.can_melee({}, 2, 2, 3, 2, layout=lay) is False
    assert geometry.los({}, set(), 2, 2, 3, 2, layout=lay) is False

    # Open edge V:5:2 allows doorless movement, melee, and LoS between "entry" and "hall".
    assert lay.is_wall_edge("V", 5, 2) is False
    assert lay.is_wall_edge("V", 5, 3) is True
    assert geometry.can_melee({}, 4, 2, 5, 2, layout=lay) is True
    assert geometry.los({}, set(), 4, 2, 5, 2, layout=lay) is True


def test_validate_custom_quest_and_reject_bad_layouts():
    q = _custom_quest()
    assert quests.validate(q) == []

    svg = quests.overlay_svg(q)
    assert 'width="384"' in svg    # 12 * 32
    assert 'height="350"' in svg   # 10 * 32 + 30

    bad = _custom_quest()
    bad["layout"] = {
        "width": 10,
        "height": 8,
        "rooms": {"A": [[0, 0, 12, 2]]},
        "walls": ["V:3:2"],
        "openEdges": ["V:3:2"],
        "void": ["1,1"],
    }
    errs = quests.validate(bad)
    assert any("out of bounds" in e for e in errs)
    assert any("both walls and openEdges" in e for e in errs)
    assert any("void" in e for e in errs)


def test_custom_quest_gameplay_and_fog_of_war_secrecy():
    q = _custom_quest()
    state = intents.new_game(q)
    assert state["board"]["layout"]["width"] == 12
    assert state["board"]["layout"]["theme"] == "cavern"

    # At start, heroes are on stairs in "entry". "vault" is NOT revealed yet.
    assert "entry" in state["rooms"]
    assert "vault" not in state["rooms"]

    # Server browser_view must project layout so "vault" and far-away rock/void are NOT leaked!
    pub = browser_view("game/state", Doc(state, 1, 0))
    assert pub is not None
    pub_layout = pub["board"]["layout"]
    assert pub_layout["partial"] is True
    assert pub_layout["width"] == 12 and pub_layout["height"] == 10
    assert "entry" in pub_layout["rooms"]
    assert "vault" not in pub_layout["rooms"]
    assert "11,9" not in pub_layout.get("void", [])
    assert "10,1" not in pub["board"].get("rock", [])
    # Explicit wall V:3:2 and openEdge V:5:2 touch explored "entry", so they ARE sent.
    assert "V:3:2" in pub_layout.get("walls", [])
    assert "V:5:2" in pub_layout.get("openEdges", [])

    # Opening door H:6:6 reveals "vault" and its goblin; now browser_view includes "vault".
    reveal.open_door_reveal(state, q, "H:6:6", viewer=(6, 5))
    assert "vault" in state["rooms"]
    assert "m1" in state["monsters"]
    pub2 = browser_view("game/state", Doc(state, 2, 0))
    assert pub2 is not None
    assert "vault" in pub2["board"]["layout"]["rooms"]
    # Monster movement on the custom layout respects custom bounds & walls.
    reach = movement.monster_reach(state, q, "m1")
    assert "7,7" in reach
    assert "11,9" not in reach

    # Options compute cleanly on the custom layout.
    opts = options.hero_options(state)
    assert "heroes" in opts


def test_corridor_wall_against_unrevealed_room_stays_visible_without_leaking_room():
    """When a hero stands in an explored corridor beside an unrevealed room, to_public_dict emits that shared
    wall edge in ``walls`` so the client draws the wall without receiving the unrevealed room's geometry."""
    lay = BoardLayout(
        8, 6,
        rooms={"secret": [[3, 1, 6, 4]]},
    )
    pub = lay.to_public_dict(explored_cells={"2,2"}, revealed_rooms={})
    assert pub["rooms"] == {}
    assert "V:3:2" in pub.get("walls", [])
    # Far side of the unrevealed room is NOT leaked.
    assert "V:7:2" not in pub.get("walls", [])
    # Reconstructing the layout on the client reproduces the wall at V:3:2.
    client_lay = layout_from_dict(pub)
    assert client_lay.is_wall_edge("V", 3, 2) is True
    assert client_lay.reg(3, 2) is None
