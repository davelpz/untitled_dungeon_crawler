"""What the players may do right now, for the board to draw (issue #7).

Before this module the board re-implemented the rules to decide what to highlight and which buttons to
enable (where the hero can move, whom they can attack and with what, which trap they can jump or disarm).
Every rule change had to be made in Python and in JavaScript. Now the server works it out and the board only
draws it. :func:`hero_options` is added to game/state on the way to the browser (hqgm.server.browser_view),
as ``options``; it is never stored.

It reads **only game/state**, never the private quest map, so it cannot tell the players anything they do not
already know: a hidden monster or blocked square is not avoided here; the server refuses the step when it is
sent and the board re-renders with it revealed, exactly as before.

Where a rule decides both what is offered and what is allowed, both sides call one refusal function (issue #76,
the #62 pattern): a step (:func:`hqgm.rules.figures.hero_step_refusal`, where a move may end), a door, a jump, a
disarm, a search. Each takes what it may know as an argument: here only game/state (``public_blocker_at``,
``_public_sight``), in the intent the full map. A few things stay guide-only, never rules: the planner does not
path through a known trap (step onto it on purpose, or jump it), through fog, or into solid rock at the end of
a Pass Through Rock move (allowed, and fatal).

Shape (``None`` parts are left out by the board)::

    {"heroes": {hid: {"spells": [{name, school, target, text, used}], "items": [{name, use, target}],
                      "taken": bool}},                       # equipment taken (Quest 6): no spells, no items
     "turn": None | {
         "hero": hid,
         "move": None | {"ends": ["x,y", ...], "prev": {"x,y": "x,y"}},     # paths: follow prev back
         "ally": None | {"id", "ends", "prev"},                             # the escorted ally's move
         "escort": ally id | None,                                          # the ally this hero escorts
         "doors": [door keys the hero can open],
         "jumps": [{"trap": [x, y], "to": [x, y]}],
         "disarm": [{"x", "y", "kind"}],
         "near": [monster ids the hero can attack now, with any weapon carried: the keys of attacks],
         "attacks": {mid: [{"weapon": name | "fists", "how": "melee" | "shoot" | "throw" | "fists",
                            "dice": Attack dice it rolls}]},
         "canCast": bool, "searchTreasure": bool,
         "freeVines": [hero ids], "pickUp": [furniture ids],
         "giveTo": [hero ids this hero may hand an item or a weapon to]},
     "dying": [{"hero": hid, "choices": [{"label", "action", "args"}]}]}   # see death_saves

What it does not own: whether an action is legal (the intents), and how anything is drawn (web/js/board.js).
"""

from __future__ import annotations

from collections import deque
from typing import Any

from .. import cards, roster
from ..board import cell_key, in_bounds, reg
from . import effects as fx_
from . import ending, equipment, turns
from .combat import FISTS, defend_dice
from .figures import (
    ORTHOGONAL,
    door_refusal,
    hero_at,
    hero_step_refusal,
    known_traps,
    living_allies,
    monster_squares,
    move_end_refusal,
    on_stairs,
    public_blocker_at,
    search_refusal,
    step_refusal,
)
from .geometry import can_melee, can_melee_diagonal, los
from .items import ITEMS, WORN_SLOTS
from .reveal import explored
from .schema import GameState, Hero, Monster
from .teleport import through_door_refusal
from .traps import disarm_refusal, jump_targets

# ----- what the heroes can see of the map -----


def _trap_stops(state: GameState) -> set[str]:
    """Known traps a planned path must not cross (a found trap or an open pit). A move may still end on one
    (stepping in on purpose); to get past, jump it or disarm it."""
    return {k for k, t in known_traps(state).items()
            if t.get("kind") != "chest" and not (t.get("kind") == "block" and t.get("sprung"))}



def _bfs(state: GameState, x0: int, y0: int, left: int, passable: Any) -> tuple[dict[str, int], dict[str, str]]:
    """Breadth-first over orthogonal steps from (x0, y0), at most ``left`` steps. ``passable(x, y, nx, ny,
    d)`` says whether the step is allowed. Returns (distance per square, previous square per square)."""
    start = cell_key(x0, y0)
    dist, prev = {start: 0}, {}
    q = deque([(x0, y0)])
    while q:
        x, y = q.popleft()
        d = dist[cell_key(x, y)]
        if d >= left:
            continue
        for dx, dy in ORTHOGONAL:      # right, left, down, up: the order the board searched, so paths match
            nx, ny = x + dx, y + dy
            k = cell_key(nx, ny)
            if not in_bounds(nx, ny) or k in dist or not passable(x, y, nx, ny, d):
                continue
            dist[k], prev[k] = d + 1, cell_key(x, y)
            q.append((nx, ny))
    return dist, prev


def hero_reach(state: GameState, hid: str) -> dict[str, Any] | None:
    """Where the active hero can end a move now: uses ``freeSteps`` (Nimble Step) if available, else
    ``moveLeft`` of an in-progress Move action, else previews a fresh fixed-Movement action if an Action remains."""
    h = state["heroes"][hid]
    turn = state.get("turn") or {}
    if fx_.has(h, "restrained"):
        return None
    free_steps = int(turn.get("freeSteps") or 0)
    move_left = int(turn.get("moveLeft") or 0)
    will_spend = False
    if free_steps > 0:
        left = free_steps
    elif move_left > 0:
        left = move_left
    elif turns.actions_left(state) > 0:
        st = equipment.effective_stats(hid, h)
        mult = max([int(e.get("mult", 1)) for e in fx_.get(h, "moveDice") + fx_.get(h, "moveMult")] or [1])
        left = st["movement"] * mult
        if h.get("carrying"):
            left = max(1, left // 2)
        will_spend = True
    else:
        return None
    walls_off, veil = fx_.has(h, "passThroughRock"), fx_.has(h, "veilOfMist")
    rock = set((state.get("board") or {}).get("rock") or [])
    stops, monsters, known = _trap_stops(state), monster_squares(state), explored(state)

    def blocker(x: int, y: int) -> str | None:
        return public_blocker_at(state, x, y, through_rock=walls_off, through_monsters=veil)

    def passable(x: int, y: int, nx: int, ny: int, d: int) -> bool:
        if d > 0 and cell_key(x, y) in stops:
            return False
        if known is not None and not walls_off and cell_key(nx, ny) not in known:
            return False
        return hero_step_refusal(state, hid, (x, y), (nx, ny), blocker, through_rock=walls_off) is None

    dist, prev = _bfs(state, h["x"], h["y"], left, passable)
    ends = []
    for k, d in dist.items():
        if d == 0 or k in monsters or k in rock:
            continue
        x, y = (int(v) for v in k.split(","))
        if move_end_refusal(state, hid, x, y) is None:
            ends.append(k)
    return {"ends": ends, "prev": prev, "steps": left, "willSpendAction": will_spend, "freeSteps": free_steps > 0}


def ally_reach(state: GameState, aid: str) -> dict[str, Any] | None:
    """Where the escorted ally can go with what is left of his roll: like a hero, but he never steps onto a
    known trap and has no spells to help him (hqgm.rules.allies checks every step)."""
    a = (state.get("allies") or {}).get(aid)
    left = int((state.get("turn") or {}).get("allyLeft") or 0)
    if not a or left <= 0:
        return None
    stops, known = _trap_stops(state), explored(state)
    allies = {cell_key(o["x"], o["y"]) for o in living_allies(state)}

    def passable(x: int, y: int, nx: int, ny: int, d: int) -> bool:
        # The step every figure shares (hqgm.rules.allies.step checks the same with the full map), then his own:
        # never onto a known trap or another ally.
        k = cell_key(nx, ny)
        if step_refusal(state, (x, y), (nx, ny), lambda bx, by: public_blocker_at(state, bx, by)) is not None:
            return False
        return k not in stops and k not in allies and not (known is not None and k not in known)

    dist, prev = _bfs(state, a["x"], a["y"], left, passable)
    ends = []
    for k, d in dist.items():
        x, y = (int(v) for v in k.split(","))
        if d > 0 and not (hero_at(state, x, y) and not on_stairs(state, x, y)):
            ends.append(k)
    return {"id": aid, "ends": ends, "prev": prev}


# ----- traps -----

def jumps(state: GameState, hid: str) -> list[dict[str, Any]]:
    """Where the hero can land by jumping a known trap next to them: every jump
    :func:`hqgm.rules.traps.jump_refusal` allows from what the heroes know."""
    return jump_targets(state, hid, lambda x, y: public_blocker_at(state, x, y))


def disarmable(state: GameState, hid: str) -> list[dict[str, Any]]:
    """Found, unsprung traps the hero could disarm now: every one :func:`hqgm.rules.traps.disarm_refusal`
    allows (the Dwarf, or a Tool Kit, as their action)."""
    return [{"x": t["x"], "y": t["y"], "kind": t.get("kind")} for t in known_traps(state).values()
            if disarm_refusal(state, hid, (t["x"], t["y"])) is None]


# ----- attacks -----

def _weapon_card(name: str) -> dict[str, Any]:
    return cards.find(name, "armory") or cards.find(name, "artifacts") or {}


def _public_sight(state: GameState, a: tuple[int, int], b: tuple[int, int]) -> bool:
    """Line of sight from what the heroes know (GDD section 11.1: allies never block LoS; enemies block)."""
    blocked = {cell_key(o["x"], o["y"]) for o in (state.get("blocked") or {}).values()}
    return los(state.get("doors") or {}, blocked, a[0], a[1], b[0], b[1], monster_squares(state))


def attacks(state: GameState, hid: str, h: Hero, m: Monster) -> list[dict[str, Any]]:
    """Every way hero ``hid`` can attack monster ``m`` now with their equipped Main Hand weapon (or Fists)."""
    doors = state.get("doors") or {}
    beside = can_melee(doors, h["x"], h["y"], m["x"], m["y"])
    main = equipment.hero_slots(h).get("mainHand")
    thrown_away = list(h.get("thrownWeapons") or [])
    st = equipment.effective_stats(hid, h)
    out: list[dict[str, Any]] = []
    if main and main not in thrown_away and not fx_.immune(m, weapon=main):
        c = _weapon_card(main)
        diagonal = bool(c.get("diagonal"))
        base_opt = {"weapon": main, "accuracy": st["accuracy"], "power": st["power"], "dice": st["power"]}
        if c.get("ranged"):
            if _public_sight(state, (h["x"], h["y"]), (m["x"], m["y"])):
                out.append(base_opt | {"how": "shoot"})
        elif beside or (diagonal and can_melee_diagonal(doors, h["x"], h["y"], m["x"], m["y"])):
            out.append(base_opt | {"how": "melee"})
        elif c.get("thrown") and _public_sight(state, (h["x"], h["y"]), (m["x"], m["y"])):
            out.append(base_opt | {"how": "throw"})
    if beside and not any(o["how"] == "melee" for o in out) and not fx_.immune(m, weapon=FISTS):
        base = roster.hero_base_stats(hid)
        out.append({"weapon": FISTS, "how": "fists", "accuracy": base["accuracy"], "power": base["power"], "dice": base["power"]})
    return out


# ----- the cards each hero holds -----

def spellbook(state: GameState, hid: str) -> list[dict[str, Any]]:
    """The hero's known elemental spells (from ``hero.spellSchools``) with cooldown tracking."""
    h = (state.get("heroes") or {}).get(hid) or {}
    cds = h.get("cooldowns") or {}
    schools = list(h.get("spellSchools") or roster.spell_schools(hid))
    out: list[dict[str, Any]] = []
    for school in schools:
        for c in cards.all_cards().get("spells", []):
            if c.get("school") == school and cards.in_play(c):
                cd_left = int(cds.get(c["name"]) or 0)
                out.append({
                    "name": c["name"],
                    "school": c["school"],
                    "target": c.get("target"),
                    "text": c.get("text", ""),
                    "cooldown": int(c.get("cooldown") or 1),
                    "cooldownLeft": cd_left,
                    "ready": cd_left == 0,
                    "used": cd_left > 0,
                })
    return out


def ability_options(state: GameState, hid: str) -> list[dict[str, Any]]:
    """The hero's 2 starter abilities with cooldown & passive/triggered metadata (GDD section 13)."""
    h = (state.get("heroes") or {}).get(hid) or {}
    cds = h.get("cooldowns") or {}
    out: list[dict[str, Any]] = []
    for c in cards.abilities_for(hid):
        cd_left = int(cds.get(c["name"]) or 0)
        out.append({
            "name": c["name"],
            "cooldown": int(c.get("cooldown") or 0),
            "cooldownLeft": cd_left,
            "ready": cd_left == 0,
            "passive": bool(c.get("passive")),
            "trigger": c.get("trigger"),
            "target": c.get("target"),
            "actionCost": int(c.get("actionCost") or 0),
            "text": c.get("text", ""),
        })
    return out


def item_options(state: GameState, hid: str) -> list[dict[str, Any]]:
    """Backpack items for hero ``hid``: whether each can be consumed (``use``) or equipped into an active slot."""
    out = []
    robbed = equipment.taken(state["heroes"][hid]) if hid in state["heroes"] else False
    robbed = robbed or bool((state["heroes"].get(hid) or {}).get("escaped"))
    for it in (state.get("items") or {}).get(hid, []):
        handler = ITEMS.get(cards.norm(it))
        card = cards.find(it) or {}
        slot = card.get("slot")
        is_gear = slot in WORN_SLOTS
        quest_thing = it in (state.get("questItems") or [])
        can_equip = equipment.equip_refusal(state, hid, it) is None
        out.append({
            "name": it,
            "slot": slot,
            "actionCost": int(card.get("actionCost", 1 if is_gear else 1)),
            "timing": card.get("timing"),
            "use": (bool(handler) or quest_thing) and not is_gear and not robbed,
            "target": handler.target if handler else None,
            "equip": can_equip and not robbed,
            "wear": can_equip and not robbed,
            "worn": False,
        })
    return out


# ----- the moment of death -----

def death_saves(state: GameState) -> list[dict[str, Any]]:
    """For each hero at 0 HP (effects.dying), offer immediate Potion of Healing survival (GDD section 3.3)."""
    out = []
    heroes = state["heroes"]
    for hid in fx_.dying(state):
        choices: list[dict[str, Any]] = []
        robbed = equipment.taken(heroes[hid])
        for it in [] if robbed else (state.get("items") or {}).get(hid, []):
            handler = ITEMS.get(cards.norm(it))
            if handler and handler.fallen and not handler.target:
                choices.append({"label": f"Drink {it} (+4 HP)", "action": "use_item", "args": {"hero": hid, "item": it}})
        if choices:
            out.append({"hero": hid, "choices": choices})
    return out


# ----- everything together -----

def turn_options(state: GameState) -> dict[str, Any] | None:
    """The active hero's 2-action legal options, or None when it is not a hero's turn."""
    hid = state.get("active")
    turn = state.get("turn")
    if state.get("phase") != "heroes" or not hid or not turn or hid not in state["heroes"] or state.get("pending"):
        return None
    h = state["heroes"][hid]
    escort = next((a["id"] for a in living_allies(state) if a.get("escort") == hid), None)
    actions_left = turns.actions_left(state)
    free_attacks = int(turn.get("freeAttacks") or 0)
    free_steps = int(turn.get("freeSteps") or 0)
    out: dict[str, Any] = {
        "hero": hid,
        "escort": escort,
        "actionsLeft": actions_left,
        "freeAttacks": free_attacks,
        "freeSteps": free_steps,
        "movedThisTurn": bool(turn.get("movedThisTurn")),
        "talismanMode": h.get("talismanMode", "accuracy"),
    }
    if escort and turn.get("allyRoll") is not None:
        out["ally"] = ally_reach(state, escort)
        return out
    doors = state.get("doors") or {}
    out["move"] = hero_reach(state, hid)
    out["doors"] = [k for k in doors if door_refusal(state, hid, k) is None]
    out["jumps"] = jumps(state, hid)
    out["disarm"] = disarmable(state, hid)
    if (actions_left > 0 or free_attacks > 0) and not h.get("mineGold"):
        out["attacks"] = {mid: opts for mid, m in (state.get("monsters") or {}).items()
                          if (opts := attacks(state, hid, h, m))}
    else:
        out["attacks"] = {}
    out["near"] = list(out["attacks"])
    out["canCast"] = actions_left > 0 and bool(h.get("spellSchools") or roster.spell_schools(hid)) and not equipment.taken(h)
    out["abilities"] = [a for a in ability_options(state, hid) if not a["passive"] and not a["trigger"]]
    out["searchWhy"] = {
        k: ("You have no Actions left this turn." if actions_left <= 0
            else search_refusal(state, hid, k, lambda a, b: _public_sight(state, a, b)))
        for k in ("treasure", "secret", "traps", "traps_and_secrets")
    }
    out["searchTreasure"] = out["searchWhy"]["treasure"] is None
    out["freeVines"] = [vid for vid, v in state["heroes"].items() if actions_left > 0 and v.get("alive")
                        and fx_.has(v, "restrained") and (vid == hid or abs(v["x"] - h["x"]) + abs(v["y"] - h["y"]) == 1)]
    out["pickUp"] = [fid for fid, f in (state.get("furniture") or {}).items()
                     if f.get("carry") and not h.get("carrying") and can_melee(doors, h["x"], h["y"], f["x"], f["y"])]
    out["throughDoor"] = through_door_refusal(state, hid)[0]
    mine = state.get("mine")
    out["takeGold"] = bool(mine and reg(h["x"], h["y"]) == mine.get("room") and not h.get("mineGold"))
    out["dropGold"] = bool(h.get("mineGold"))
    out["giveTo"] = [vid for vid, v in state["heroes"].items() if vid != hid and v.get("alive") and not v.get("escaped")]
    return out


def hero_options(state: GameState) -> dict[str, Any]:
    """Everything the board offers: each hero's spells, abilities, backpack items, and active turn options."""
    return {
        "heroes": {
            hid: {
                "spells": spellbook(state, hid),
                "abilities": ability_options(state, hid),
                "items": item_options(state, hid),
                "taken": equipment.taken(state["heroes"][hid]),
            }
            for hid in state.get("order") or list(state.get("heroes") or {})
            if hid in (state.get("heroes") or {})
        },
        "turn": turn_options(state),
        "dying": death_saves(state),
        "ending": ending.view(state),
        "defendDice": {
            p["id"]: defend_dice(state, state["heroes"][p["hero"]])
            for p in state.get("pending") or []
            if not p.get("ally") and p.get("hero") in (state.get("heroes") or {})
        },
    }
