"""Server-side actions ("intents") the board and Claude can ask for. Pure functions, no I/O.

Since M4 every change a player makes on the board is one of these (the browser cannot write game/state):
* :func:`new_game`: the starting ``game/state`` for a quest.
* :func:`roll_move`: 2 red dice for movement.
* :func:`step`: the active hero moves one square. The board sends one step per square so reveals appear
  square by square. Each step is checked against the FULL quest map, so something the heroes cannot see
  yet (a hidden monster, a blocked square) still stops them. ``last`` marks the final square of a move.
* :func:`undo_move`: take the move back (before acting).
* :func:`open_door`: the active hero opens an adjacent door, which reveals what lies beyond.
* attack / defend: :mod:`hqgm.rules.combat`.
* :func:`request`: ask Zargon (searches, spells, questions); Claude resolves it.
* :func:`hero_end_turn`; the round logic itself is in :mod:`hqgm.rules.turns`.
* :func:`adjust_body`: the +1 / -1 Body buttons in the hero popup (a hand fix, allowed any time).

The checks mirror the buttons board.js disabled, so the server refuses what the board never offered.

Every function takes ``state`` (a deep copy of game/state, mutated in place) and ``quest`` (the private
zargon/questN map) and raises :class:`hqgm.rules.Illegal` with a message a player can read.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .. import roster
from ..board import cell_key, layout_for
from . import STATE_SCHEMA, Illegal, allies, ask, effects, ending, equipment, traps, turns, zones
from .figures import (
    The,
    blocker_at,
    can_see,
    door_refusal,
    fig_hp,
    fig_max_hp,
    hero_step_refusal,
    label,
    on_stairs,
    search_refusal,
    set_fig_hp,
    the,
)
from .geometry import can_melee
from .reveal import log, open_door_reveal, quest_door, reveal_from, rock_set
from .schema import GameState, Hero, PublicBoard, Quest, QuestMonster
from .turns import end_turn, finish_action, fresh_turn

# Where the four heroes start on the 2 x 2 stairway, in turn order (same as board.js).
STAIR_OFFSETS = [(0, 0), (1, 0), (0, 1), (1, 1)]


def public_board(quest: Quest) -> PublicBoard:
    """The parts of the quest map the browser needs and the players may know.

    ``rock`` (squares outside this quest) is public on purpose: the browser still computes reachable
    squares itself until M4 and must not offer them. ``parchment`` is the story text the Quest Book says
    to read aloud to all players at the start (Dave, 29 Nov 2026). Doors, furniture, monsters, blocked
    squares, letters, notes and hero stats stay private.
    """
    board: PublicBoard = {"quest": quest["id"], "name": quest["name"], "goal": quest.get("goal", ""),
                          "parchment": quest.get("parchment", ""), "rock": list(quest.get("rock", []))}
    if quest.get("stairs"):
        board["stairs"] = quest["stairs"]
    if quest.get("layout"):
        board["layout"] = quest["layout"]
    if quest.get("teleport"):
        board["teleport"] = True              # Quest 10: the doors teleport (the numbered squares stay private)
    if quest.get("zoneId"):
        board["zone"] = quest["zoneId"]
        board["zoneName"] = quest.get("zoneName") or quest["zoneId"]
    if quest.get("transitions"):
        board["transitions"] = zones.public_transitions(quest)
    return board


def parchment_note(quest: Quest, rev: int, now: int) -> dict[str, Any] | None:
    """The quest's parchment as a scroll (game/state.note, ``kind`` "quest"): every open board shows it as
    the quest starts. None when the quest has no parchment text."""
    if not quest.get("parchment"):
        return None
    return {"id": f"q{quest['id']}-{rev}", "kind": "quest", "title": f"Quest {quest['id']}: {quest['name']}",
            "text": quest["parchment"], "gold": 0, "hero": None, "ts": now}


def new_game(quest: Quest, prev_rev: int = 0, now: int | None = None,
             party: list[str] | None = None) -> GameState:
    """The starting state for ``quest``: heroes on the stairs, the first hero's turn, the stairway revealed
    (a quest with its own ``start`` puts them there instead, and the stairway stays hidden until seen).

    ``party``: the hero ids in turn order (the campaign's, hqgm.rules.campaign.party); the default party when
    None. Stats come from the character cards (data/heroes.json); the campaign's kit goes on top
    (hqgm.rules.campaign.apply_to_state).

    ``rev`` continues from the previous state so a board tab that is open accepts the new game. ``now``
    (server time, ms): when given, the quest's parchment is shown as a scroll (:func:`parchment_note`).
    """
    multi = zones.is_multi_zone(quest)
    start_zone = zones.default_zone_id(quest) if multi else None
    zquest = zones.active_zone_quest(quest, start_zone) if multi else quest

    order = list(roster.default_party() if party is None else party)
    if not 1 <= len(order) <= len(STAIR_OFFSETS) or len(set(order)) != len(order):
        raise Illegal(f"A party has 1 to {len(STAIR_OFFSETS)} different heroes (the stairway holds four), not {order}.")
    st = zquest.get("stairs")
    sx, sy = (st["x"], st["y"]) if st else (0, 0)
    # Quests 6 and 9 start in a room, not on the stairway: the quest's "start" lists the squares in party order.
    starts = [tuple(p) for p in zquest.get("start") or []] or [(sx + ox, sy + oy) for ox, oy in STAIR_OFFSETS]
    if len(starts) < len(order):
        raise Illegal(f"Quest {zquest['id']} has start squares for {len(starts)} heroes, not {len(order)}.")
    heroes: dict[str, Hero] = {}
    for hid, (hx, hy) in zip(order, starts, strict=False):
        gear = roster.hero_starting_gear(hid)
        h: Hero = {
            "x": int(hx), "y": int(hy), "gold": 0, "alive": True,
            "slots": {
                "mainHand": gear.get("mainHand"),
                "offHand": gear.get("offHand"),
                "body": gear.get("body"),
                "accessory": gear.get("accessory"),
            },
            "cooldowns": {},
            "spellSchools": roster.spell_schools(hid),
            "abilities": roster.hero_abilities(hid),
            "talismanMode": "accuracy",
            "thrownWeapons": [],
        }
        equipment.sync_stats(hid, h, full_heal=True)
        heroes[hid] = h
    state: GameState = {
        "quest": zquest["id"], "board": public_board(zquest), "round": 1, "phase": "heroes", "order": order,
        "heroes": heroes, "active": order[0], "monsters": {}, "furniture": {}, "blocked": {}, "doors": {},
        "rooms": {}, "seenM": [], "dead": [], "pending": [], "requests": [], "log": [], "dice": None,
        "zargonDone": False, "rev": prev_rev, "notesTaken": [], "schemaVersion": STATE_SCHEMA,
    }
    if multi and start_zone is not None:
        state["zone"] = start_zone
        state["zones"] = {}
    fresh_turn(state, order[0])
    equipment.take(state, zquest)              # Quest 6: the heroes start in a cell, robbed
    note = parchment_note(zquest, prev_rev + 1, now) if now is not None else None
    if note:
        state["note"] = note
    if zquest.get("start") and zquest.get("stairs"):
        state["board"]["stairsHidden"] = True    # the heroes start away from it: unseen until a hero sees it
    reveal_from(state, zquest, int(starts[0][0]), int(starts[0][1]))
    log(state, f"Quest {zquest['id']}: {zquest['name']}. {zquest.get('goal', '')}")
    log(state, f"{label(order[0], state)}'s turn.")
    return state


def _active_hero(state: GameState, hero: str | None, own_turn: bool = True) -> tuple[str, Hero]:
    """The hero whose turn it is. ``hero``, when given, must be that hero.

    ``own_turn``: the hero is doing something of their own (move, act). Refused once they have rolled to move
    an ally (Quest 2: the escort takes their own turn first, then moves Sir Ragnar; hqgm.rules.allies).
    """
    if state.get("phase") != "heroes" or not state.get("active") or not state.get("turn"):
        raise Illegal("It is not a hero's turn.")
    if own_turn and state["turn"].get("allyRoll") is not None:
        raise Illegal("Your own turn is over: you are moving your ally now. End the turn when he has moved.")
    active = state["active"] or ""
    if hero and hero != active:
        raise Illegal(f"It is {the(active, state)}'s turn, not {the(hero, state)}'s.")
    h = state["heroes"][active]
    if not h.get("alive", True):
        raise Illegal(f"{The(active, state)} has fallen.")
    return active, h


def sight(state: GameState, quest: Quest) -> Callable[[tuple[int, int], tuple[int, int]], bool]:
    """Line of sight between two squares on the full private map, as the ``sees`` that
    :func:`hqgm.rules.figures.search_refusal` takes. The board's options use the public map instead
    (options._public_sight), so they never hint at what the heroes have not found."""
    return lambda a, b: can_see(state, quest, a, b)


def active_hero(state: GameState, hero: str | None = None) -> tuple[str, Hero]:
    """Public name for the turn check, used by the combat intents too."""
    return _active_hero(state, hero)


def no_open_defense(state: GameState) -> None:
    """Refuse a hero action while a legacy defense roll is pending."""
    if state.get("pending"):
        raise Illegal("Resolve the pending defense first.")


def start_move(state: GameState, hero: str | None = None) -> int:
    """Spend 1 Action to begin a Move action using the hero's fixed Movement attribute (GDD sections 2, 3).
    Swift Wind doubles Movement for this Move action. Returns movement squares granted."""
    hid, h = _active_hero(state, hero)
    no_open_defense(state)
    turn = state["turn"]
    had_moved = bool(turn.get("movedThisTurn"))
    turns.spend_action(state, keep_move=True)
    st = equipment.effective_stats(hid, h)
    move_mults = effects.get(h, "moveMult")
    mult = max([int(e.get("mult", 1)) for e in move_mults] or [1])
    srcs = [e["src"] for e in move_mults]
    steps = st["movement"] * mult
    if h.get("carrying"):
        steps = max(1, steps // 2)
    consumed_fx = effects.remove(h, "moveMult")
    turn["moveRoll"] = turn["moveLeft"] = steps
    turn["sx"], turn["sy"] = h["x"], h["y"]
    turn["moved"] = False
    turn["noUndo"] = False
    turn["moveActionSpent"] = True
    turn["hadMovedBefore"] = had_moved
    turn.pop("freeStepsRoll", None)
    if consumed_fx:
        turn["moveEffects"] = consumed_fx
    else:
        turn.pop("moveEffects", None)
    log(state, f"{label(hid, state)} moves (up to {steps} squares)."
        + (f" ({', '.join(srcs)})" if srcs else ""))
    return steps


def roll_move(state: GameState, hero: str | None = None) -> list[int]:
    """Compat wrapper for :func:`start_move` (fixed movement; no dice rolled)."""
    return [start_move(state, hero)]


def step(state: GameState, quest: Quest, to: list[int] | tuple[int, int],
         hero: str | None = None, last: bool = False, fx: dict[str, Any] | None = None) -> list[QuestMonster]:
    """Move the active hero one square to ``to`` and look around. Returns monsters revealed.

    Uses ``turn.freeSteps`` (Elf's Nimble Step) if available; otherwise uses ``turn.moveLeft`` (automatically
    spending 1 Action via :func:`start_move` if ``moveLeft == 0`` and an Action remains).
    """
    hid, h = _active_hero(state, hero)
    no_open_defense(state)
    turn = state["turn"]
    using_free = int(turn.get("freeSteps") or 0) > 0
    if using_free and not turn.get("moved"):
        turn["sx"], turn["sy"] = h["x"], h["y"]
        turn["freeStepsRoll"] = int(turn.get("freeSteps") or 0)
        turn["hadMovedBefore"] = bool(turn.get("movedThisTurn"))
        if not turn.get("moveActionSpent"):
            turn["moveActionSpent"] = False
            turn["noUndo"] = False
        turn.pop("moveEffects", None)
    if not using_free and (turn.get("moveLeft") or 0) <= 0:
        if turns.actions_left(state) > 0:
            start_move(state, hid)
        else:
            raise Illegal("No movement or Actions left this turn.")
    x, y = int(to[0]), int(to[1])
    if effects.has(h, "restrained"):
        raise Illegal("Held fast by the vines. Free yourself (or have a hero next to you do it) first.")
    rock_walk = effects.has(h, "passThroughRock")
    veil = effects.has(h, "veilOfMist")
    if last and rock_walk and cell_key(x, y) in rock_set(quest):
        raise Illegal("You cannot end your movement inside a wall or solid rock.")
    why = hero_step_refusal(state, hid, (h["x"], h["y"]), (x, y),
                            lambda bx, by: blocker_at(state, quest, bx, by, rock_walk, veil and not last),
                            last=last, through_rock=rock_walk)
    if why:
        raise Illegal(why)
    leaving_rubble = turn.get("leaveBlock")
    came_from_stairs = on_stairs(state, h["x"], h["y"])
    h["x"], h["y"] = x, y
    if using_free:
        turn["freeSteps"] = int(turn.get("freeSteps") or 1) - 1
    else:
        turn["moveLeft"] = int(turn.get("moveLeft") or 1) - 1
    turn["moved"] = True
    turn["movedThisTurn"] = True
    found = reveal_from(state, quest, x, y)
    if last:
        for kind in effects.MOVE_ONLY:
            removed = effects.remove(h, kind)
            if removed:
                turn.setdefault("moveEffects", []).extend(removed)
    if quest.get("escape") and on_stairs(state, x, y) and not came_from_stairs:
        ending.escape(state, hid)
        end_turn(state)
        return found
    traps.on_step(state, quest, hid, fx)
    if leaving_rubble and state.get("turn") is turn:
        traps.left_block(state, hid)
    return found


def equip_gear(state: GameState, item: str, hero: str | None = None) -> str:
    """Equip / swap ``item`` from the hero's Backpack into its active slot (costs 1 Action; GDD section 3)."""
    hid, _ = _active_hero(state, hero)
    no_open_defense(state)
    turns.require_action(state)
    line = equipment.equip_from_backpack(state, hid, item)
    turns.spend_action(state)
    return line


def unequip_gear(state: GameState, slot: str, hero: str | None = None) -> str:
    """Move an equipped item from ``slot`` back to the Backpack (costs 1 Action; GDD section 3)."""
    hid, _ = _active_hero(state, hero)
    no_open_defense(state)
    turns.require_action(state)
    line = equipment.unequip_slot(state, hid, slot)
    turns.spend_action(state)
    return line


def set_talisman_mode(state: GameState, mode: str, hero: str | None = None) -> str:
    """Toggle equipped Arcane Talisman between ``"accuracy"`` and ``"power"`` (free hero-card toggle)."""
    hid = hero or state.get("active") or ""
    if hid not in (state.get("heroes") or {}):
        raise Illegal(f"No hero {hid!r}.")
    return equipment.set_talisman_mode(state, hid, mode)


def take_gold(state: GameState, hero: str | None = None) -> None:
    """Quest 10's mine (note B, played as the "mine" event when a hero enters its room): the active hero standing in
    the room takes the gold. While carrying it they may not attack or defend (hqgm.rules.combat). No action used."""
    hid, h = _active_hero(state, hero)
    mine = state.get("mine")
    if not mine or layout_for(state).reg(h["x"], h["y"]) != mine.get("room"):
        raise Illegal("There is no gold to take here.")
    if h.get("mineGold"):
        raise Illegal(f"{The(hid, state)} already carries the gold.")
    h["mineGold"] = int(mine.get("gold") or 0)
    log(state, f"{The(hid, state)} takes {h['mineGold']:,} gold coins from the mine. Carrying them, "
               f"{the(hid, state)} may not attack or defend.")


def drop_gold(state: GameState, hero: str | None = None) -> None:
    """Put the mine's gold down: it disappears back into the mine (Quest 10, note B). No action used."""
    hid, h = _active_hero(state, hero)
    if not h.get("mineGold"):
        raise Illegal(f"{The(hid, state)} carries no gold from the mine.")
    del h["mineGold"]
    log(state, f"{The(hid, state)} puts the gold down, and it vanishes back into the mine.")


def pick_up(state: GameState, quest: Quest, furniture: str, hero: str | None = None) -> None:
    """Lift a piece the quest lets heroes carry (Quest 4's royal chests): the active hero stands next to it
    (side, front or rear, no wall between). Picking things up is not an action (rulebook p.12). A hero carries
    one at a time and rolls only 1 red die for movement while carrying it."""
    hid, h = _active_hero(state, hero)
    no_open_defense(state)
    f = (state.get("furniture") or {}).get(furniture)
    qf = next((x for x in quest.get("furniture", []) if x["id"] == furniture), None)
    note = ((quest.get("notes") or {}).get((qf or {}).get("note") or "") or {})
    if not f or not qf or note.get("kind") != "carry":
        raise Illegal("There is nothing here the heroes can carry.")
    if h.get("carrying"):
        raise Illegal(f"{The(hid, state)} already carries a {h['carrying']}: one at a time.")
    if not can_melee(state.get("doors") or {}, h["x"], h["y"], qf["x"], qf["y"], layout=layout_for(quest)):
        raise Illegal("Stand right next to it to pick it up.")
    item = note.get("item") or "Chest"
    del state["furniture"][furniture]
    state["furnitureGone"] = (state.get("furnitureGone") or []) + [furniture]
    state.setdefault("items", {}).setdefault(hid, []).append(item)
    h["carrying"] = item
    log(state, f"{The(hid, state)} picks up a {item}. Carrying it, they move at half speed.")


def free_hero(state: GameState, target: str, hero: str | None = None) -> None:
    """Creeping Grasp: the vine-held hero, or a hero next to them, spends their action to free them."""
    hid, h = _active_hero(state, hero)
    no_open_defense(state)
    t = state["heroes"].get(target)
    if not t or not effects.has(t, "restrained"):
        raise Illegal("That hero is not held by vines.")
    turns.require_action(state)
    if target != hid and abs(t["x"] - h["x"]) + abs(t["y"] - h["y"]) != 1:
        raise Illegal("Stand next to the hero to cut them free.")
    effects.remove(t, "restrained")
    log(state, f"{The(hid, state)} tears away the vines" + ("." if target == hid else f" holding {the(target, state)}."))
    finish_action(state)


def undo_move(state: GameState, hero: str | None = None) -> None:
    hid, h = _active_hero(state, hero)
    no_open_defense(state)
    turn = state["turn"]
    can_cancel = bool(turn.get("moveActionSpent")) and int(turn.get("moveLeft") or 0) > 0
    if not turn.get("moved") and not can_cancel:
        raise Illegal("Nothing to take back (or you have already acted).")
    if turn.get("noUndo"):
        raise Illegal("A trap was sprung or dice were rolled on this move: it cannot be taken back.")
    was_moved = bool(turn.get("moved"))
    h["x"], h["y"] = turn["sx"], turn["sy"]
    had_free_roll = bool(turn.get("freeStepsRoll"))
    if had_free_roll:
        turn["freeSteps"] = int(turn.pop("freeStepsRoll"))
    if turn.get("moveActionSpent"):
        left = min(turns.ACTIONS_PER_TURN, turns.actions_left(state) + 1)
        turn["actionsLeft"] = left
        turn["actionDone"] = left <= 0
        turn["moveLeft"] = 0
        turn["moveRoll"] = None
        turn["moveActionSpent"] = False
    elif not had_free_roll:
        turn["moveLeft"] = turn["moveRoll"] or 0
    if turn.get("moveEffects"):
        h.setdefault("effects", []).extend(turn.pop("moveEffects"))
    if "hadMovedBefore" in turn:
        turn["movedThisTurn"] = bool(turn.pop("hadMovedBefore"))
    turn["moved"] = False
    traps.unwatch(state, hid)                 # Quest 12: a self-dropping block they stepped onto is not passed
    log(state, f"{label(hid, state)} takes the move back." if was_moved else f"{label(hid, state)} cancels the move.")


REQUEST_LABELS = {
    "treasure": "searches for treasure",
    "secret": "searches for secret doors",
    "traps": "searches for traps",
    "traps_and_secrets": "searches for traps and secret doors",
    "spell": "wants to cast a spell",
    "other": "asks Malakor something",
}


def no_treasure_here(quest: Quest | None, x: int, y: int) -> bool:
    """Does a quest note forbid treasure searches in the room holding (x, y)? (Quest 2's and Quest 6's cells.)
    Only the room's own letters count; a note's ``noTreasure`` says so."""
    if not quest:
        return False
    layout = layout_for(quest)
    room = layout.reg(x, y)
    if not room:
        return False
    return any(layout.reg(int(at[0]), int(at[1])) == room and ((quest.get("notes") or {}).get(letter) or {}).get("noTreasure")
               for letter, at in (quest.get("letters") or {}).items())


def request(state: GameState, kind: str, hero: str | None = None, *, quest: Quest, text: Any = "") -> None:
    """A hero asks for a search, a spell or a question. Everything but a question uses the action. The
    request action then resolves searches on the spot (hqgm.rules.search.resolve_now); spells and questions
    stay open for Claude (hqgm.rules.ask has the questions; ``text`` is what the player asks).
    ``quest`` is the private map: line of sight for the monsters-in-sight check, and the treasure search a
    quest forbids, refused before the action is spent; nothing about the room is given away beyond what the
    Quest Book tells the players."""
    hid, h = _active_hero(state, hero)
    no_open_defense(state)
    if kind not in REQUEST_LABELS:
        raise Illegal(f"Unknown request {kind!r}. Use one of: {', '.join(REQUEST_LABELS)}.")
    if kind == "other":
        ask.put(state, hid, ask.question(text))
        return
    turns.require_action(state)
    if kind == "spell" and not (h.get("spellSchools") or roster.spell_schools(hid)):
        casters = [label(h_id, state) for h_id in state.get("order") or [] if roster.spell_school_count(h_id)]
        raise Illegal(f"{The(hid, state)} casts no spells" + (f" (spellcasters: {', '.join(casters)})." if casters else "."))
    if kind in ("treasure", "secret", "traps", "traps_and_secrets"):
        if why := search_refusal(state, hid, kind, sight(state, quest)):
            raise Illegal(why)
    if kind == "treasure" and no_treasure_here(quest, h["x"], h["y"]):
        raise Illegal("Heroes cannot search for treasure in this room.")
    if kind == "treasure":
        room = layout_for(quest).reg(h["x"], h["y"])
        assert room   # search_refusal checked it
        state.setdefault("searched", {}).setdefault(room, []).append(hid)
    state.setdefault("requests", []).append({"hero": hid, "kind": kind, "round": state.get("round"), "x": h["x"], "y": h["y"]})
    # Searches resolve at once (hqgm.rules.search.resolve_now, run by the request action); only a spell
    # request or a question waits for Claude.
    log(state, f"{label(hid, state)} {REQUEST_LABELS[kind]}." + (" Type go in Claude." if kind == "spell" else ""))
    finish_action(state)


def hero_end_turn(state: GameState, hero: str | None = None) -> None:
    hid, _ = _active_hero(state, hero, own_turn=False)
    no_open_defense(state)
    if traps.must_leave_block(state, hid):
        raise Illegal("The ceiling has come down on you: step off the rubble first, ahead or back.")
    if allies.must_leave_block(state):
        raise Illegal("The ceiling has come down on your ally: move him off the rubble first, ahead or back.")
    end_turn(state)


def adjust_hp(state: GameState, hero: str, delta: int) -> None:
    """A hand fix from the hero popup: +1 or -1 HP, any time. 0 HP fells the hero, >0 revives them."""
    h = (state.get("heroes") or {}).get(hero)
    if h is None:
        raise Illegal(f"No hero {hero!r}.")
    if delta not in (-1, 1):
        raise Illegal("Adjust HP by +1 or -1.")
    cur, top = fig_hp(h), fig_max_hp(h)
    nb = max(0, min(top, cur + delta))
    if nb == cur:
        raise Illegal("HP is already at its limit.")
    set_fig_hp(h, nb)
    who = label(hero, state)
    if nb == 0 and h.get("alive"):
        effects.fall(state, hero)
        log(state, f"{who}'s HP set to 0 by hand. {who} has fallen.")
    elif nb > 0 and not h.get("alive"):
        h["alive"] = True
        log(state, f"{who} restored to {nb} HP by hand.")
    else:
        log(state, f"{who}'s HP adjusted by hand to {nb}.")
    if state.get("phase") == "heroes" and state.get("active") == hero and not h.get("alive"):
        end_turn(state)


def adjust_body(state: GameState, hero: str, delta: int) -> None:
    """Compat alias for :func:`adjust_hp`."""
    adjust_hp(state, hero, delta)


def open_door(state: GameState, quest: Quest, key: str, hero: str | None = None,
              check_turn: bool = True) -> list[QuestMonster]:
    """Open a door and reveal both sides.

    From the board (``check_turn``): the active hero must stand on one side of a door the heroes know
    about. From Claude (Genie spell, a ruling) the turn checks are skipped, and the door need not be
    revealed yet; the active hero, if any, still looks through it.
    """
    door = quest_door(quest, key)          # a found secret door opens like any other (playtest, 28 Nov 2026)
    if door is None:
        raise Illegal(f"There is no door {key} in this quest.")
    doors = state.setdefault("doors", {})
    if doors.get(key) == "open":
        raise Illegal("That door is already open.")
    viewer = None
    if check_turn:
        hid, h = _active_hero(state, hero)
        why = door_refusal(state, hid, key)        # what the board's options offer (hqgm.rules.options)
        if why:
            raise Illegal(why)
        viewer = (h["x"], h["y"])
    if door.get("false"):
        raise Illegal("This door is false: it cannot be opened at all.")      # Quest 12's A
    if check_turn:
        if state.get("turn") is not None:
            state["turn"]["noUndo"] = True
        log(state, f"{label(hid, state)} opens a door.")
    else:
        active = state.get("active")
        if active and state.get("heroes", {}).get(active, {}).get("alive"):
            viewer = (state["heroes"][active]["x"], state["heroes"][active]["y"])
    return open_door_reveal(state, quest, key, viewer)
