"""Tests for the seeded procedural dungeon generator (Phase 3 of issue #24)."""

from __future__ import annotations

import pytest

from hqgm import actions, quests
from hqgm.generator import (
    DIFFICULTIES,
    STYLES,
    THEMES,
    GenConfig,
    generate_quest,
    is_solvable,
)
from hqgm.rules import intents, options
from hqgm.server import browser_view
from hqgm.store import Doc

FX = {"id": "s1", "ts": 1000}


def test_generator_is_deterministic_per_seed():
    cfg = GenConfig(seed=42, style="classic", theme="dungeon", difficulty="normal")
    q1 = generate_quest(cfg)
    q2 = generate_quest(cfg)
    q3 = generate_quest(GenConfig(seed=43, style="classic", theme="dungeon", difficulty="normal"))
    assert q1 == q2
    assert q1 != q3


@pytest.mark.parametrize("style", STYLES)
@pytest.mark.parametrize("theme", THEMES)
def test_single_floor_styles_and_themes_validate_and_are_solvable(style, theme):
    for seed in (1, 7, 19):
        q = generate_quest(GenConfig(seed=seed, style=style, theme=theme, room_count=5, width=16, height=12))
        assert quests.validate(q) == [], f"seed={seed} style={style} theme={theme}"
        assert is_solvable(q) is True, f"unsolvable seed={seed} style={style} theme={theme}"
        assert q["layout"]["theme"] == theme
        if style == "cavern":
            assert q["layout"].get("void"), "cavern style should carve void cells"


@pytest.mark.parametrize("difficulty", DIFFICULTIES)
def test_difficulties_and_clear_win_mode(difficulty):
    q = generate_quest(GenConfig(seed=11, difficulty=difficulty, win_mode="clear", room_count=6))
    assert quests.validate(q) == []
    assert is_solvable(q) is True
    assert q["win"] == {"killed": "all", "home": False}
    assert len(q["monsters"]) >= 2


def test_multi_floor_generated_quest_validates_solves_and_plays():
    q = generate_quest(GenConfig(seed=99, floors=3, style="open", theme="crypt", difficulty="hard", room_count=5))
    assert quests.validate(q) == []
    assert is_solvable(q) is True
    assert list(q["zones"].keys()) == ["floor_1", "floor_2", "floor_3"]

    state = intents.new_game(q)
    assert state["zone"] == "floor_1"
    opts = options.hero_options(state)
    assert "heroes" in opts

    # Browser view strips inactive zones and hides unexplored rooms.
    pub = browser_view("game/state", Doc(state, 1, 0))
    assert pub is not None
    assert "zones" not in pub
    assert pub["board"]["layout"]["partial"] is True

    # Move active hero to floor_1's transition square and descend to floor_2, then back up.
    tr_down = q["zones"]["floor_1"]["transitions"][0]
    state["heroes"]["barbarian"]["x"] = tr_down["x"]
    state["heroes"]["barbarian"]["y"] = tr_down["y"]
    actions.apply_action(state, q, "change_zone", {"transition": tr_down["id"], "hero": "barbarian"}, FX)
    assert state["zone"] == "floor_2"

    tr_up = next(t for t in q["zones"]["floor_2"]["transitions"] if t["toZone"] == "floor_1")
    state["heroes"]["barbarian"]["x"] = tr_up["x"]
    state["heroes"]["barbarian"]["y"] = tr_up["y"]
    actions.apply_action(state, q, "change_zone", {"transition": tr_up["id"], "hero": "barbarian"}, FX)
    assert state["zone"] == "floor_1"


def test_invalid_config_raises_value_error():
    with pytest.raises(ValueError, match="width"):
        generate_quest(GenConfig(width=6, height=6))
    with pytest.raises(ValueError, match="style"):
        generate_quest(GenConfig(style="maze"))
    with pytest.raises(ValueError, match="floors"):
        generate_quest(GenConfig(floors=0))
