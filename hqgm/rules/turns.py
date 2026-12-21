"""Turn order, 2-action economy, cooldown ticking, and out-of-combat resets (docs/GDD.md sections 3, 12, 13).

* :func:`fresh_turn`: reset ``state.turn`` for a hero with 2 Actions.
* :func:`spend_action` / :func:`finish_action`: consume 1 Action (and stop an in-progress move if any).
* :func:`tick_cooldowns`: at the start of a hero's turn, decrement all active spell/ability cooldowns by 1.
* :func:`reset_out_of_combat`: whenever no living hero has any awake monster in Line of Sight, reset all
  hero cooldowns to 0 and auto-recover thrown weapons (Daggers); also fade Courage if no monster is in LoS.
* :func:`end_turn`, :func:`start_round`, :func:`settle`: round progression.
"""

from __future__ import annotations

from .. import cards
from . import Illegal, effects, equipment
from .figures import The, can_see, label, the
from .reveal import log
from .schema import GameState, Quest

ACTIONS_PER_TURN = 2


def alive_order(state: GameState) -> list[str]:
    return [h for h in state.get("order", []) if state["heroes"][h].get("alive")]


def fresh_turn(state: GameState, hero: str) -> None:
    h = state["heroes"][hero]
    state["turn"] = {
        "hero": hero,
        "actionsLeft": ACTIONS_PER_TURN,
        "freeAttacks": 0,
        "freeSteps": 0,
        "movedThisTurn": False,
        "usedTriggered": [],
        "moveRoll": None,
        "moveLeft": 0,
        "moved": False,
        "actionDone": False,
        "sx": h["x"],
        "sy": h["y"],
    }


def actions_left(state: GameState) -> int:
    """Remaining standard Actions for the active hero this turn."""
    turn = state.get("turn") or {}
    return int(turn.get("actionsLeft", 0))


def require_action(state: GameState) -> None:
    """Raise Illegal if the active hero has no Actions left this turn."""
    if actions_left(state) <= 0:
        raise Illegal("You have no Actions left this turn.")


def clear_move_undo(state: GameState) -> None:
    """Commit any prior move once a non-Move action happens so it can no longer be taken back."""
    turn = state.get("turn")
    if not turn:
        return
    hid = turn.get("hero")
    if hid and hid in (state.get("heroes") or {}) and (turn.get("moved") or (turn.get("moveLeft") or 0) > 0):
        for kind in effects.MOVE_ONLY:
            effects.remove(state["heroes"][hid], kind)
    turn["moved"] = False
    turn["moveLeft"] = 0
    turn["moveRoll"] = None
    turn.pop("moveActionSpent", None)
    turn.pop("moveEffects", None)
    turn.pop("freeStepsRoll", None)
    turn.pop("hadMovedBefore", None)


def spend_action(state: GameState, *, keep_move: bool = False) -> int:
    """Consume 1 Action from the active hero's turn. Unless ``keep_move`` is True (when starting a Move
    action), any remaining squares of an earlier Move action are ended and committed. Returns actions remaining."""
    require_action(state)
    turn = state["turn"]
    left = actions_left(state) - 1
    turn["actionsLeft"] = left
    turn["actionDone"] = left <= 0
    if not keep_move:
        clear_move_undo(state)
    return left


def finish_action(state: GameState) -> None:
    """Spend 1 Action (compat name used across rules modules)."""
    spend_action(state)


def tick_cooldowns(state: GameState, hero: str) -> list[str]:
    """Reduce all active spell/ability cooldowns on ``hero`` by 1 at turn start. Returns names now ready."""
    h = state["heroes"][hero]
    cds = dict(h.get("cooldowns") or {})
    if not cds:
        return []
    ready: list[str] = []
    updated: dict[str, int] = {}
    for name, turns_left in cds.items():
        nxt = int(turns_left) - 1
        if nxt <= 0:
            ready.append(name)
        else:
            updated[name] = nxt
    h["cooldowns"] = updated
    return ready


def reset_out_of_combat(state: GameState, quest: Quest) -> bool:
    """Out-of-combat LoS reset (GDD sections 9, 12.1, 13.1):

    * Whenever NO living hero has any awake monster in Line of Sight:
      - reset all hero spell/ability cooldowns to 0;
      - auto-recover all thrown weapons (Daggers);
      - fade Courage buffs.
    * During combat, also fade Courage on any individual hero who has no awake monster in LoS.
    Returns True if a party-wide out-of-combat reset cleared anything."""
    monsters = [m for m in (state.get("monsters") or {}).values() if m.get("statue") != "asleep"]
    living = [(hid, h) for hid, h in (state.get("heroes") or {}).items() if h.get("alive")]
    if not living:
        return False

    hero_sees: dict[str, bool] = {}
    for hid, h in living:
        pos = (h["x"], h["y"])
        hero_sees[hid] = any(can_see(state, quest, pos, (m["x"], m["y"]), viewer_side="hero") for m in monsters)

    # Per-hero Courage check:
    for hid, h in living:
        if not hero_sees[hid] and any(e.get("breakNoLos") for e in effects.effects(h)):
            h["effects"] = [e for e in effects.effects(h) if not e.get("breakNoLos")]
            if not h["effects"]:
                del h["effects"]
            log(state, f"No monster in sight: {the(hid, state)}'s Courage fades.", True)

    if any(hero_sees.values()):
        return False

    cleared = False
    for hid, h in living:
        if h.get("cooldowns"):
            h["cooldowns"] = {}
            cleared = True
        if h.get("thrownWeapons"):
            from . import equipment
            recovered = list(h["thrownWeapons"])
            h["thrownWeapons"] = []
            equipment.sync_stats(hid, h)
            log(state, f"Out of combat: {the(hid, state)} recovers {', '.join(recovered)}.", True)
            cleared = True
    return cleared


def start_round(state: GameState) -> None:
    state["round"] = (state.get("round") or 1) + 1
    state["phase"] = "heroes"
    state["zargonDone"] = False
    order = alive_order(state)
    if not order:
        state["phase"] = "over"
        gone = any(h.get("escaped") for h in state["heroes"].values())
        log(state, "Every hero has left the board." if gone else "All heroes have fallen.")
        return
    state["active"] = order[0]
    fresh_turn(state, order[0])
    state.setdefault("log", []).append({"r": state["round"], "m": f"Malakor's turn is over. Round {state['round']} begins.",
                                        "h": True})
    log(state, f"{label(order[0], state)}'s turn.")
    _turn_begins(state, order[0])


def _turn_begins(state: GameState, hero: str) -> None:
    """Start-of-turn hooks: tick cooldowns, expire until-next-turn buffs/debuffs, apply Dread Tempest
    action penalties, resync stats, and check disabling status effects."""
    tick_cooldowns(state, hero)
    why = effects.hero_turn_starts(state, hero)
    equipment.sync_stats(hero, state["heroes"][hero])
    if why:
        log(state, f"{The(hero, state)} {why}.")
        end_turn(state)
        return
    penalties = effects.remove(state["heroes"][hero], "actionsPenalty")
    if penalties:
        lost = sum(int(e.get("n") or 1) for e in penalties)
        left = max(0, actions_left(state) - lost)
        state["turn"]["actionsLeft"] = left
        state["turn"]["actionDone"] = left <= 0
        src = penalties[0].get("src") or "Tempest"
        log(state, f"{The(hero, state)} is staggered by {src} and starts with {left} Action{'s' if left != 1 else ''}.")
        if left <= 0:
            end_turn(state)


def end_turn(state: GameState) -> None:
    order = alive_order(state)
    active = state.get("active")
    turn = state.get("turn") or {}
    if active and active in (state.get("heroes") or {}) and (turn.get("moved") or (turn.get("moveLeft") or 0) > 0):
        for kind in effects.MOVE_ONLY:
            effects.remove(state["heroes"][active], kind)
    i = order.index(active) if active in order else -1
    if i < 0 and active in (state.get("order") or []):
        full = state["order"]
        later = [h for h in full[full.index(active) + 1:] if h in order]
        i = order.index(later[0]) - 1 if later else len(order) - 1
    state["dice"] = None
    gone = active in (state.get("order") or []) and active not in order
    if (0 <= i or (gone and i == -1)) and i < len(order) - 1:
        nxt = order[i + 1]
        state["active"] = nxt
        fresh_turn(state, nxt)
        log(state, f"{label(nxt, state)}'s turn.")
        _turn_begins(state, nxt)
    elif not awake(state) and not state.get("requests") and not state.get("pending"):
        state["turn"] = None  # type: ignore[typeddict-item]
        log(state, "Nothing stirs. Malakor's turn passes." if state.get("monsters")
            else "No monsters on the board. Malakor's turn passes.")
        state["dice"] = None
        start_round(state)
    else:
        state["phase"] = "zargon"
        state["active"] = None
        state["zargonDone"] = False
        state["turn"] = None  # type: ignore[typeddict-item]
        log(state, "The heroes have moved. Malakor's turn.")


def awake(state: GameState) -> list[str]:
    """The monsters on the board that can act on the GM turn: all but a statue still asleep."""
    return [mid for mid, m in (state.get("monsters") or {}).items() if m.get("statue") != "asleep"]


def has_death_save(state: GameState) -> bool:
    """True while any hero at 0 HP (``state.dying``) can still drink an at-death potion (Potion of Healing)."""
    heroes = state.get("heroes") or {}
    items = state.get("items") or {}
    for hid in effects.dying(state):
        h = heroes.get(hid)
        if not h or equipment.taken(h):
            continue
        if any(cards.flag(it, "atDeath") for it in items.get(hid, [])):
            return True
    return False


def settle(state: GameState) -> bool:
    """Start the next round when the GM is done and no defense or death save is pending. Returns True if it did."""
    if (state.get("phase") == "zargon" and state.get("zargonDone")
            and not state.get("pending") and not has_death_save(state)):
        state["dice"] = None
        start_round(state)
        return True
    return False
