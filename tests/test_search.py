"""Searching: quest notes, Treasure deck draws, secret doors and traps."""

from __future__ import annotations

import pytest
from rigs import FX, QUEST, orc, search_state, turn_of

from hqgm import deck as deckmod
from hqgm import dice
from hqgm.actions import apply_action
from hqgm.rules import Illegal
from hqgm.rules.search import resolve_request
from hqgm.rules.zargon import next_step


def test_quest_note_treasure_once_then_nothing():
    s = search_state("elf", 10, 3)                      # room E holds note D: 84 gold, once
    out, patch = resolve_request(s, QUEST, None, None, None, 9, 0, FX)
    assert out["gold"] == 84 and s["heroes"]["elf"]["gold"] == 84 and s["notesTaken"] == ["D"] and patch is None
    assert s["note"]["gold"] == 84 and s["requests"] == []
    s["requests"] = [{"hero": "dwarf", "kind": "treasure", "round": 1, "x": 10, "y": 3}]
    out, _ = resolve_request(s, QUEST, None, None, None, 10, 0, FX)
    assert out["alreadyTaken"] and s["heroes"]["dwarf"]["gold"] == 0


def test_deck_draws_gold_potion_hazard_wandering(rig):
    for card, check in [("Gold Coins (25)", lambda s, o: s["heroes"]["elf"]["gold"] == 25),
                        ("Potion of Healing", lambda s, o: s["items"]["elf"] == ["Potion of Healing"]),
                        ("Hazard! (pit)", lambda s, o: s["heroes"]["elf"]["hp"] == 9 and s["active"] != "elf"),
                        ("Wandering Monster", lambda s, o: (
                            s["monsters"][o["monster"]]["t"] == "orc" and s["fx"]["ev"][0]["type"] == "mattack"))]:
        s = search_state("elf", 2, 16)                  # room O has no quest note
        s["active"] = "elf"
        d = {"quest": 1, "remaining": {card: 1}, "drawn": []}
        prev = dice._rng
        dice.set_rng(type("One", (), {"choice": lambda self, seq: seq[0], "randint": lambda self, a, b: 18 if b == 20 else 4})())
        try:
            out, patch = resolve_request(s, QUEST, d, None, None, 9, 0, FX)
        finally:
            dice.set_rng(prev)
        assert out["card"] == card and patch["drawn"][-1]["card"] == card, card
        assert check(s, out), card


def test_secret_doors_and_traps_none_in_quest_1():
    s = search_state("dwarf", 2, 16, "secret")
    out, _ = resolve_request(s, QUEST, None, None, None, 9, 0, FX)
    assert out["found"] == [] and "no secret doors" in s["note"]["text"]


def test_board_intents_for_spells_and_items(rig):
    rig(reds=(1,))
    s = turn_of("wizard", orc("or9", 4, 17))
    apply_action(s, QUEST, "cast_spell", {"spell": "Tempest", "target": "or9"}, FX)
    assert s["monsters"]["or9"]["actionsPenalty"] == 1
    s = turn_of("elf")
    s["items"] = {"elf": ["Potion of Defense"]}
    apply_action(s, QUEST, "give_item", {"item": "Potion of Defense", "to": "dwarf"}, FX)
    assert s["items"]["dwarf"] == ["Potion of Defense"]


def test_full_deck_still_works_with_draw():
    d = deckmod.new_deck(1)
    card, patch = deckmod.draw(d, "elf", 1)
    assert patch["drawn"][0]["card"] == card


# ----- searches resolve on the spot (8 Dec 2026) -----

def _one_card(card: str) -> dict:
    return {"quest": 1, "remaining": {card: 1}, "drawn": []}


def test_a_board_search_resolves_at_once_with_a_deck_draw():
    """The request action resolves treasure searches immediately on the server."""
    s = turn_of("elf")
    s["heroes"]["elf"].update(x=2, y=16)               # room O has no quest note: a deck draw
    out = apply_action(s, QUEST, "request", {"kind": "treasure"}, FX, deck=_one_card("Gold Coins (25)"))
    assert s["requests"] == [] and s["turn"]["actionsLeft"] == 1
    assert s["heroes"]["elf"]["gold"] == 25
    assert out["deck"]["drawn"][-1]["card"] == "Gold Coins (25)"
    assert not any("Type go" in e["m"] for e in s["log"])


def test_a_board_search_uses_the_quest_note_and_finds_traps():
    s = turn_of("elf")
    s["heroes"]["elf"].update(x=10, y=3)               # room E: note D, 84 gold
    out = apply_action(s, QUEST, "request", {"kind": "treasure"}, FX, deck=_one_card("Gold Coins (25)"))
    assert s["heroes"]["elf"]["gold"] == 84 and s["note"]["gold"] == 84 and "deck" not in out
    s = turn_of("dwarf")
    s["heroes"]["dwarf"].update(x=2, y=16)
    apply_action(s, QUEST, "request", {"kind": "traps_and_secrets"}, FX)
    assert s["requests"] == [] and "Traps" in s["note"]["title"]


def test_a_hazard_on_the_last_heros_search_passes_an_empty_zargon_turn():
    """Quest 5 playtest (9 Dec 2026): the Wizard, last in turn order, drew Hazard! with no monsters on the board.
    The card ended his turn while his search was still an open request, so the board said "Type go in Claude"
    for a Zargon turn with nothing to do. The request now leaves the list first, and the empty turn passes."""
    s = turn_of("wizard")
    s["monsters"] = {}
    s["heroes"]["wizard"].update(x=2, y=16)
    apply_action(s, QUEST, "request", {"kind": "treasure"}, FX, deck=_one_card("Hazard! (pit)"))
    assert s["phase"] == "heroes" and s["active"] == s["order"][0] and s["requests"] == []
    assert any("Malakor's turn passes" in e["m"] for e in s["log"])


def test_spells_and_questions_still_wait_for_claude():
    s = turn_of("wizard")
    apply_action(s, QUEST, "request", {"kind": "other"}, FX)
    apply_action(s, QUEST, "request", {"kind": "spell"}, FX)
    assert [r["kind"] for r in s["requests"]] == ["other", "spell"]
    assert s["log"][-1]["m"].endswith("Type go in Claude.")


def test_a_search_the_server_cannot_finish_waits_for_a_ruling():
    """The quest's wandering monster has no stat card: the card stays drawn and a "ruling" request, with the
    reason, waits for Claude (get_situation says resolve); resolve_request clears it."""

    q = {**QUEST, "wandering": "dragon"}
    s = turn_of("elf")
    s["heroes"]["elf"].update(x=2, y=16)
    out = apply_action(s, q, "request", {"kind": "treasure"}, FX, deck=_one_card("Wandering Monster"))
    assert out["deck"]["drawn"][-1]["card"] == "Wandering Monster"
    [r] = s["requests"]
    assert r["kind"] == "ruling" and "dragon" in r["need"] and r["card"] == "Wandering Monster"
    assert next_step(s)["do"] == "resolve"
    resolve_request(s, q, None, None, "A shadow passes over you, and is gone.", 10, 0, FX)
    assert s["requests"] == [] and s["log"][-1]["m"] == "A shadow passes over you, and is gone."


# ----- when a hero may search (rulebook pp.15-16; Dave, 9 Dec 2026) -----
# Room O is the stairway (1..4, 14..17); the door H:3:18 leads from its square 3,17 to the corridor square 3,18.

def test_no_treasure_search_with_a_monster_in_the_room():
    """p.15: "you may search a room for treasure only if the room is uninhabited by monsters"."""
    s = turn_of("elf", orc("or1", 4, 14))
    s["heroes"]["elf"].update(x=2, y=16)
    with pytest.raises(Illegal, match="monster is in this room"):
        apply_action(s, QUEST, "request", {"kind": "treasure"}, FX, deck=_one_card("Gold!"))
    assert not s["turn"].get("actionDone") and not s.get("searched")


def test_each_room_is_searched_for_treasure_once_by_the_party():
    """GDD v1.4 section 11.2: Treasure search is once per room for the entire party."""
    s = turn_of("elf")
    s["heroes"]["elf"].update(x=2, y=16)
    apply_action(s, QUEST, "request", {"kind": "treasure"}, FX, deck=_one_card("Gold Coins (25)"))
    assert s["searched"] == {"O": ["elf"]}
    with pytest.raises(Illegal, match="already been searched"):
        apply_action(s, QUEST, "request", {"kind": "treasure"}, FX, deck=_one_card("Gold Coins (25)"))
    s["active"] = "dwarf"
    s["turn"].update(hero="dwarf", actionsLeft=2, actionDone=False)
    with pytest.raises(Illegal, match="already been searched"):
        apply_action(s, QUEST, "request", {"kind": "treasure"}, FX, deck=_one_card("Gold Coins (25)"))


@pytest.mark.parametrize("kind", ["secret", "traps"])
def test_no_door_or_trap_search_with_a_monster_in_sight(kind):
    """p.16: secret doors and traps only "if there are no monsters visible to you". A closed door hides it."""
    s = turn_of("dwarf", orc("or1", 3, 18))
    s["heroes"]["dwarf"].update(x=3, y=17)
    s["doors"] = {"H:3:18": "open"}
    with pytest.raises(Illegal, match="monster is in sight"):
        apply_action(s, QUEST, "request", {"kind": kind}, FX)
    s["doors"] = {"H:3:18": "closed"}
    apply_action(s, QUEST, "request", {"kind": kind}, FX)
    assert s["turn"]["actionsLeft"] == 1 and s["requests"] == []


def test_a_wandering_monster_appears_past_the_heroes_around_the_searcher():
    """Dave, 12 Dec 2026 (Quest 12): the Barbarian searched in a corner with his friends beside him, and the
    server found nowhere for the wandering monster. The heroes fill their squares; the floor past them is free."""
    s = turn_of("elf")
    h = s["heroes"]
    h["elf"].update(x=1, y=17)                           # room O's corner: walls to the west and south
    h["dwarf"].update(x=2, y=17)
    h["barbarian"].update(x=1, y=16)
    out = apply_action(s, QUEST, "request", {"kind": "treasure"}, FX, deck=_one_card("Wandering Monster"))
    assert not s.get("requests"), s.get("requests")      # no ruling needed
    [m] = [m for m in s["monsters"].values() if m["id"].startswith("wm")]
    assert (m["x"], m["y"]) in {(3, 17), (2, 16), (1, 15)}   # two squares away, past a friend
    assert not s.get("pending")                          # not next to the Elf: it cannot attack at once
    assert out["deck"]["drawn"][-1]["card"] == "Wandering Monster"
