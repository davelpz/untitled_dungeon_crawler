"""Spells: the 12 hero spells and the 16 Dread spells in data/cards.json, applied as their cards say.

Hero spells (:func:`cast_hero_spell`), cast by a hero whose character card lists the spell's school
(data/heroes.json: the Wizard has Fire, Water and Air, the Elf has Earth), the default split from the reference
doc section 6:
* once per quest each (``spellsUsed``); the Spell Ring stores one spell for a second casting
  (``heroes.<id>.spellRing``), the Wand of Magic allows two different spells as one action;
* cast on the caster's turn as their action, with line of sight to the target (centre to centre; walls,
  closed doors and other figures block). Exceptions: the caster themself, and Genie opening a door;
* at the moment of a hero's death (``at_death``, for the cards marked ``atDeath`` in cards.json): the fallen
  hero may cast their own healing spell, and the Wizard may spend 1 Mind to cast Water of Healing on any
  fallen ally, even on Zargon's turn (Dave's card).

Dread spells (:func:`cast_dread_spell`), cast by a monster on Zargon's turn, once per spell per caster
(``dreadUsed``). A monster that casts may still move in zargon_turn but not attack (``castRound``).

Each card is one handler, registered with ``@hero_spell("Name")`` in :data:`HERO_SPELLS` or
``@dread_spell("Name")`` in :data:`DREAD_SPELLS`. The cast functions do the checks every spell shares, run the
handler, then write the card ``reveal``, a log line and ``spellsUsed`` / ``dreadUsed``. Adding a spell card is
one handler plus its card in cards.json; a card with no handler returns ``needs_ruling``. Damage, healing and
lasting effects go through hqgm.rules.effects.

Dave's rulings (23 Nov 2026):
* Rust destroys a metal sword (the armory cards marked ``rusts``: Broadsword, Shortsword, Longsword) or a
  Helmet for good; artifacts are immune. Without a weapon the hero attacks with 1 die; without the helmet,
  defend goes down by 1.
* Escape needs the quest's ``escapeTo`` [x, y] (marked on the quest map). The caster leaves the board and goes
  back into the private quest map at that square, so it is revealed again when the heroes see it there.
  Without the field it returns ``{"needs_ruling": ...}`` (nothing is changed). A room is revealed only once,
  so when the square is in a room the heroes have already revealed (Quest 8: "do not put him onto that square
  until the heroes open the door", and they have), the caster appears there at once, on the nearest free square
  if a figure stands on it.
* Summon Specters returns needs_ruling until the Specter stat card is in the game data.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from itertools import takewhile
from typing import Any

from .. import cards, dice
from ..board import H, W, cell_key, in_bounds, reg
from ..roster import (
    The_monster,
    has_ability,
    monster_name,
    new_monster,
    spell_schools,
    the_monster,
)
from . import Illegal, combat, equipment, fx_rev, turns
from . import effects as fx_
from .figures import ORTHOGONAL, The, blocked_squares, can_see, free_squares_around, label, mref, occupied, the
from .geometry import edge_blocks, step_edge_blocks
from .reveal import QUEST_MONSTER_FIELDS, explored, log, visible_corridor
from .schema import GameState, Hero, Monster, Quest
from .turns import end_turn

DIRECTIONS = {"N": (0, -1), "S": (0, 1), "E": (1, 0), "W": (-1, 0), "NE": (1, -1), "NW": (-1, -1), "SE": (1, 1), "SW": (-1, 1)}


def in_play_check(spell: str, deck: str, set_ids: Iterable[str] | None) -> None:
    """Refuse a spell whose card is not in the game sets being played (issue #155): ``set_ids`` is the campaign's
    (hqgm.sets.enabled). Every caller with a store passes it (Claude's tools, the board's actions, Zargon's turn by
    Claude or by the table). None checks nothing: the rules tests cast the expansion spells that way, to keep their
    effects tested for when an expansion brings them. The expansion printings already in cards.json (Dreadlights
    2023, Creeping Grasp and Channel Dread 2024) belong to no set yet, so a campaign refuses them for now; the deck
    and the board's card pictures leave them out the same way. A name that is no card is left to the caller."""
    card = cards.find(spell, deck)
    if set_ids is None or card is None:
        return
    ids = list(set_ids)
    if cards.in_play(card, ids):
        return
    have = [c["name"] for c in cards.all_cards().get(deck, []) if cards.in_play(c, ids)]
    kind = "Dread spells" if deck == "dreadSpells" else "Spells"
    raise Illegal(f"{card['name']} (a {card.get('year')} card) is not in the game sets this campaign plays. "
                  f"{kind} in play: {', '.join(dict.fromkeys(have))}.")


def school_of(spell: str) -> str | None:
    c = cards.find(spell, "spells")
    return c.get("school") if c else None


def _reveal(state: GameState, rev: int, now: int, card: str, deck: str, hero: str | None, caption: str) -> None:
    state["reveal"] = {"id": f"r{rev}", "card": card, "deck": deck, "hero": hero, "caption": caption, "ts": now}


# ---------- The board's animation of a spell (issue #135 step 4) ----------
# A spell whose card has an ``fx`` (cards.json: "fireball", "heal", "tempest", "sleep", ...) also sends the board an
# fx event, like an attack: {"type": "spell", "spell", "fx", "a": caster, "d": target as it stood, "dmg" or "healed", "kill"
# (a monster) or "fell" (a hero), "left", "resist", "took" (a spell that can be shaken off at once: did it hold?),
# "line": the "casts" line in the log, after which the board hides the result until the spell lands}. The board plays it
# after the card is closed: the fire flies, the resist dice are thrown, and only then does the target show its wound,
# fall, healing or lasting effect (Dave, 14 Dec 2026: the card used to hide the monster falling). The resist roll in
# ``state.dice`` is marked ``fx`` so the board leaves throwing it to the animation.
# A spell at everybody in its way (Firestorm, Lightning Bolt; issue #146) has no "d" but "hits": one entry for each
# figure struck, in the order the rules struck them: {"d", "dmg", "kill" or "fell", "left", "resist"}; a bolt also has
# its "path".
# A summoning has "placed" instead (who appeared, where) and its "roll"; the board keeps them out of sight until their
# smoke rises. Escape has neither: only "a", the caster on the square it left. Where it went is Zargon's secret.

def _figure_ref(state: GameState, fig_id: str | None) -> dict[str, Any] | None:
    """A hero or monster as the board's fx events name it, with its HP and life now; None if not on the board."""
    h = (state.get("heroes") or {}).get(fig_id or "")
    if h is not None and h.get("x") is not None:
        hp = int(h["hp"]) if "hp" in h else int(h.get("body") or 0)
        return {"k": "h", "id": fig_id, "x": h["x"], "y": h["y"], "hp": hp, "body": hp, "alive": bool(h.get("alive"))}
    m = (state.get("monsters") or {}).get(fig_id or "")
    if m is not None:
        hp = int(m["hp"]) if "hp" in m else int(m.get("body") or 0)
        return {**mref(m), "hp": hp, "body": hp, "alive": True}
    return None


def _spell_event(state: GameState, spell: str, fx_name: str, src: dict[str, Any], tgt: dict[str, Any],
                 result: dict[str, Any], line: str) -> dict[str, Any]:
    """The fx event for a cast spell, from the caster and target as they stood before it (``src``, ``tgt``),
    the handler's ``result`` and the "casts" log line."""
    keep = ("k", "id", "t", "name", "x", "y")
    ev: dict[str, Any] = {"type": "spell", "spell": spell, "fx": fx_name, "line": line,
                          "a": {k: src[k] for k in keep if k in src}, "d": {k: tgt[k] for k in keep if k in tgt}}
    for k in ("damage", "healed", "resist", "d20", "accuracy", "hitTotal", "evasion", "crit", "hit", "d6", "rawDamage", "armor"):
        if k in result:
            ev["dmg" if k == "damage" else k] = result[k]
    if "asleep" in result or "brokenAtOnce" in result:
        ev["took"] = bool(result.get("asleep", not result.get("brokenAtOnce")))
    if "held" in result:                             # Creeping Grasp: did the vines catch the hero
        ev["took"] = bool(result["held"])
    if "destroyed" in result:                        # Rust: the sword or helmet it ate, which game/state shows anyway
        ev["item"] = result["destroyed"]
    if all(isinstance(v, int) for v in result.get("roll") or ["no"]):
        ev["roll"] = result["roll"]                  # Channel Dread's red die (Creeping Grasp's combat die is not one)
    ev |= _left_standing(state, tgt)
    shown = state.get("dice")
    if (ev.get("resist") or ev.get("roll")) and shown is not None:   # no roll: the tray keeps its old dice
        shown["fx"] = True
    return ev


def _left_standing(state: GameState, tgt: dict[str, Any]) -> dict[str, Any]:
    """What became of a figure (``tgt``: as it stood before the spell): "kill" for a monster or "fell" for a hero, and
    the Body it has "left"."""
    now = _figure_ref(state, tgt["id"])
    if tgt["k"] == "m":
        return {"kill": now is None, "left": now["body"] if now else 0}
    return {"fell": tgt["alive"] and not (now or {}).get("alive"), "left": (now or {}).get("body")}


def _area_event(state: GameState, spell: str, fx_name: str, src: dict[str, Any], stood: dict[str, dict[str, Any]],
                result: dict[str, Any], line: str) -> dict[str, Any]:
    """The fx event of a spell that strikes everybody in its way. ``stood``: every figure as it was before the spell;
    ``result["victims"]``: the handler's list. A bolt's path goes to the board only as far as the heroes have explored:
    where it ends beyond that would tell them of a wall they have not seen."""
    keep = ("k", "id", "t", "name", "x", "y")
    hits = []
    for v in result["victims"]:
        tgt = stood[v.get("hero") or v["monster"]]
        hit = {"d": {k: tgt[k] for k in keep if k in tgt}, "dmg": v.get("damage", 0)} | _left_standing(state, tgt)
        if "brokenAtOnce" in v:
            hit["took"] = not v["brokenAtOnce"]
        for k in ("resist", "d20", "accuracy", "hitTotal", "evasion", "crit", "hit", "d6", "rawDamage", "armor"):
            if k in v:
                hit[k] = v[k]
        hits.append(hit)
    ev: dict[str, Any] = {"type": "spell", "spell": spell, "fx": fx_name, "line": line,
                          "a": {k: src[k] for k in keep if k in src}, "hits": hits}
    if "at" in result:
        ev["at"] = result["at"]
    if "path" in result:
        known = explored(state)
        ev["path"] = list(takewhile(lambda sq: known is None or cell_key(*sq) in known, result["path"]))
    if "area" in result:                             # Cloud of Dread's room or corridor, as far as it is explored
        known = explored(state)
        ev["area"] = [sq for sq in result["area"] if known is None or cell_key(*sq) in known]
    return ev


def _smoke_event(state: GameState, spell: str, fx_name: str, src: dict[str, Any], result: dict[str, Any],
                 line: str) -> dict[str, Any]:
    """The fx event of a summoning or of Escape. Never copy ``result["to"]`` into it: that is where the caster of
    Escape went, and an fx event goes to every browser."""
    ev: dict[str, Any] = {"type": "spell", "spell": spell, "fx": fx_name, "line": line,
                          "a": {k: src[k] for k in ("k", "id", "t", "name", "x", "y") if k in src}}
    if "placed" in result:
        ev |= {"placed": [mref(state["monsters"][mid]) for mid in result["placed"]], "roll": result["roll"]}
        shown = state.get("dice")
        if shown is not None:
            shown["fx"] = True                       # the animation throws the die, after the card is closed
    return ev


def _dread_event(c: DreadCast, src: dict[str, Any] | None, tgt: dict[str, Any] | None,
                 stood: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    """The board's event for the Dread spell just cast, or None for one without an animation."""
    fx_name = cards.fx_of(c.spell, "dreadSpells")
    line = f"{c.caption}."
    if not fx_name or not src:
        return None
    if "victims" in c.result:
        return _area_event(c.state, c.spell, fx_name, src, stood, c.result, line)
    if "placed" in c.result or c.result.get("escaped"):
        return _smoke_event(c.state, c.spell, fx_name, src, c.result, line)
    return _spell_event(c.state, c.spell, fx_name, src, tgt, c.result, line) if tgt else None


def _reds_5_6(n: int) -> tuple[list[int], int]:
    roll = dice.roll_red(n)
    return roll, sum(1 for v in roll if v >= 5)


# ----- hero spells -----

@dataclass
class HeroCast:
    """One hero spell being cast, handed to its handler. The handler changes ``state``, may add to ``caption``
    and ``result``, and raises Illegal when the card says no (before changing anything)."""
    state: GameState
    quest: Quest
    caster: str
    spell: str
    target: str | None
    fx: dict[str, Any]
    door: str | None
    at_death: bool
    caption: str = ""
    result: dict[str, Any] = field(default_factory=dict)
    animated: bool = False                # the handler has put its own events in state["fx"] (Genie)

    @property
    def h(self) -> Hero:
        return self.state["heroes"][self.caster]

    @property
    def me(self) -> tuple[int, int]:
        return self.h["x"], self.h["y"]

    def hero_target(self) -> tuple[str, Hero]:
        """The target hero: living and in the caster's Line of Sight (allies don't block LoS)."""
        t = self.state["heroes"].get(self.target or "")
        if not t:
            raise Illegal(f"{self.spell} needs a hero as the target.")
        if not t.get("alive"):
            raise Illegal(f"{The(self.target, self.state)} has fallen.")
        if not can_see(self.state, self.quest, self.me, (t["x"], t["y"]), viewer_side="hero"):
            raise Illegal(f"{The(self.caster, self.state)} cannot see {the(self.target, self.state)}.")
        return str(self.target), t

    def monster_target(self) -> tuple[str, Monster]:
        """The target monster: on the board and in the caster's Line of Sight."""
        m = (self.state.get("monsters") or {}).get(self.target or "")
        if not m:
            raise Illegal(f"{self.spell} needs a monster on the board as the target.")
        if not can_see(self.state, self.quest, self.me, (m["x"], m["y"]), viewer_side="hero"):
            raise Illegal(f"{The(self.caster, self.state)} cannot see {the_monster(m)}.")
        blocked = fx_.immune(m, spell=self.spell)
        if blocked:
            raise Illegal(blocked)
        return str(self.target), m


HeroHandler = Callable[[HeroCast], "dict[str, Any] | None"]   # a dict return (needs_ruling) ends the cast
# Card name (cards.norm) -> handler. Adding a hero spell is one handler here plus its card in cards.json.
HERO_SPELLS: dict[str, HeroHandler] = {}


def hero_spell(*names: str) -> Callable[[HeroHandler], HeroHandler]:
    """Register the decorated function as the handler for the hero spell card(s) ``names``."""
    def deco(fn: HeroHandler) -> HeroHandler:
        for n in names:
            HERO_SPELLS[cards.norm(n)] = fn
        return fn
    return deco


def cast_hero_spell(state: GameState, quest: Quest, caster: str, spell: str, target: str | None,
                    fx: dict[str, Any], *, door: str | None = None, at_death: bool = False,
                    set_ids: Iterable[str] | None = None) -> dict[str, Any]:
    """Cast a cooldown-based hero spell (docs/GDD.md section 12). Costs 1 Action and sets the spell's
    cooldown timer (ticked down at turn start, reset to 0 when out of combat)."""
    h = state["heroes"].get(caster)
    if h is None:
        raise Illegal(f"No hero {caster!r}.")
    in_play_check(spell, "spells", set_ids)
    card = cards.find(spell, "spells")
    if card is None:
        raise Illegal(f"{spell!r} is not a hero spell. Hero spells: {', '.join(cards.names('spells'))}.")
    _may_know(state, h, caster, spell)
    _cooldown_ready(state, h, caster, spell)
    _own_turn_check(state, h, caster)

    handler = HERO_SPELLS.get(cards.norm(spell))
    if handler is None:
        return {"needs_ruling": f"{spell} is not handled by the server yet. Apply it with gm_adjust."}
    c = HeroCast(state, quest, caster, spell, target, fx, door, at_death,
                 caption=f"{The(caster, state)} casts {spell}", result={"spell": spell, "caster": caster})
    fx_name = cards.fx_of(spell, "spells")
    src, tgt = _figure_ref(state, caster), _figure_ref(state, target)
    stood = {i: ref for i in [*state["heroes"], *(state.get("monsters") or {})] if (ref := _figure_ref(state, i))}
    mark = _log_mark(state)
    early = handler(c)
    if early is not None:
        return early

    # Set spell cooldown (Spell Ring artifact reduces cooldown by 1, min 1):
    cd = int(card.get("cooldown") or 1)
    if equipment.hero_slots(h).get("accessory") == "Spell Ring":
        cd = max(1, cd - 1)
    h.setdefault("cooldowns", {})[spell] = cd
    c.result["cooldown"] = cd

    _reveal(state, fx_rev(fx), fx["ts"], spell, "spells", caster, c.caption)
    if fx_name and src and not c.animated:
        if "victims" in c.result:
            ev = _area_event(state, spell, fx_name, src, stood, c.result, f"{c.caption}.")
            state["fx"] = {"id": fx["id"], "ts": fx["ts"], "ev": [ev]}
        elif tgt:
            state["fx"] = {"id": fx["id"], "ts": fx["ts"],
                           "ev": [_spell_event(state, spell, fx_name, src, tgt, c.result, f"{c.caption}.")]}
    log_before(state, mark, f"{c.caption}.")

    turn = state["turn"]
    turn["spellsCast"] = (turn.get("spellsCast") or []) + [spell]
    turns.spend_action(state)
    return c.result


def _may_know(state: GameState, h: Hero, caster: str, spell: str) -> None:
    school = school_of(spell)
    if school is None:
        raise Illegal(f"{spell!r} is not a hero spell. Hero spells: {', '.join(cards.names('spells'))}.")
    known_schools = list(h.get("spellSchools") or spell_schools(caster))
    if school not in known_schools:
        raise Illegal(f"{The(caster, state)} does not know {school} spells.")
    if (why := equipment.spell_block(h, caster)):
        raise Illegal(why)


def _cooldown_ready(state: GameState, h: Hero, caster: str, spell: str) -> None:
    left = int((h.get("cooldowns") or {}).get(spell) or 0)
    if left > 0:
        raise Illegal(f"{spell} is on cooldown ({left} turn{'' if left == 1 else 's'} remaining).")


def _own_turn_check(state: GameState, h: Hero, caster: str) -> None:
    if not h.get("alive"):
        raise Illegal(f"{The(caster, state)} has fallen.")
    if state.get("phase") != "heroes" or state.get("active") != caster:
        raise Illegal(f"Spells are cast on the caster's own turn (it is not {the(caster, state)}'s turn).")
    if state.get("pending"):
        raise Illegal("Resolve the pending defense first.")
    if fx_.disabled(h):
        raise Illegal(f"{The(caster, state)} {fx_.disabled(h)}.")
    turns.require_action(state)


def _spell_accuracy_and_power(c: HeroCast, base_power: int, *, accuracy_bonus: int = 0) -> tuple[int, int]:
    """Offensive spell Accuracy & Power: hero base+gear Accuracy + Arcane Focus (+1 if not moved) + Arcane Talisman."""
    st = equipment.effective_stats(c.caster, c.h)
    acc = st["accuracy"] + accuracy_bonus
    pwr = base_power
    if has_ability(c.caster, "Arcane Focus") and not (c.state.get("turn") or {}).get("movedThisTurn"):
        acc += 1
    t_acc, t_pwr = equipment.talisman_bonus(c.h)
    return acc + t_acc, pwr + t_pwr


def _spell_strike_monster(
    c: HeroCast,
    mid: str,
    m: Monster,
    base_power: int,
    *,
    accuracy_bonus: int = 0,
    ignores_armor: bool = True,
) -> dict[str, Any]:
    """Resolve an offensive spell Hit Check + Damage Check against monster ``mid``."""
    acc, pwr = _spell_accuracy_and_power(c, base_power, accuracy_bonus=accuracy_bonus)
    eva = int(m["evasion"]) if m.get("evasion") is not None else 10
    arm = int(m["armor"]) if m.get("armor") is not None else 0
    res = combat.resolve_strike(acc, pwr, eva, arm, ignores_armor=ignores_armor)
    c.state["dice"] = {
        "label": f"{label(c.caster, c.state)} casts {c.spell}",
        "d20": res["d20"], "accuracy": res["accuracy"], "hitTotal": res["hitTotal"],
        "evasion": res["evasion"], "crit": res["crit"], "hit": res["hit"],
        "d6": res["d6"], "dmg": res["damage"],
    }
    if not res["hit"]:
        log(c.state, f"{c.spell} misses {the_monster(m)} (rolls {res['d20']}+{res['accuracy']}={res['hitTotal']} "
                     f"vs Evasion {res['evasion']}).", True)
        return {**res, "damage": 0}
    raw_txt = dice.format_roll(res["d6"])
    crit_txt = " CRIT!" if res["crit"] else ""
    t_arm = res.get("targetArmor", arm)
    armor_txt = f" (ignores {t_arm} Armor)" if res["ignoresArmor"] else f" - {res['armor']} Armor"
    dmg = fx_.damage_monster(
        c.state, mid, int(res["damage"]),
        f"{c.spell} ({res['d20']}+{res['accuracy']}={res['hitTotal']} vs Evasion {res['evasion']}{crit_txt}, "
        f"rolled {raw_txt}{armor_txt} = {res['damage']} dmg)",
        by=c.caster, spell=c.spell,
    )
    return {**res, "damage": dmg}


def _push_away(state: GameState, quest: Quest, caster_pos: tuple[int, int], m: Monster, squares: int) -> list[int]:
    """Push monster ``m`` up to ``squares`` directly away from ``caster_pos``, stopping on walls/obstacles/figures."""
    cx, cy = caster_pos
    dx, dy = m["x"] - cx, m["y"] - cy
    step_x = (1 if dx > 0 else -1) if abs(dx) >= abs(dy) and dx != 0 else 0
    step_y = (1 if dy > 0 else -1) if abs(dy) > abs(dx) and dy != 0 else 0
    if step_x == 0 and step_y == 0:
        return [m["x"], m["y"]]
    doors = state.get("doors") or {}
    blocked = blocked_squares(state, quest)
    for _ in range(squares):
        nx, ny = m["x"] + step_x, m["y"] + step_y
        k = cell_key(nx, ny)
        if not in_bounds(nx, ny) or k in blocked or step_edge_blocks(doors, m["x"], m["y"], nx, ny):
            break
        if k in (occupied(state) - {cell_key(m["x"], m["y"])}):
            break
        m["x"], m["y"] = nx, ny
    return [m["x"], m["y"]]


# ----- 12 Starter Elemental Spells (GDD section 12.2) -----

@hero_spell("Firebolt")
def _firebolt(c: HeroCast) -> None:
    mid, m = c.monster_target()
    res = _spell_strike_monster(c, mid, m, base_power=2, ignores_armor=True)
    c.caption += f" at {the_monster(m)}"
    c.result.update(target=mid, **res)


@hero_spell("Courage")
def _courage(c: HeroCast) -> None:
    tid, t = c.hero_target()
    fx_.add(t, "courage", c.spell, accuracy=1, power=1, breakNoLos=True)
    log(c.state, f"Courage empowers {the(tid, c.state)} (+1 Accuracy, +1d6 melee Power while monsters are in LoS).", True)
    c.caption += f" on {the(tid, c.state)}" if tid != c.caster else ""
    c.result["target"] = tid


@hero_spell("Fireball")
def _fireball(c: HeroCast) -> None:
    """Ranged 3d6 fire attack (ignores Armor) against target monster AND all orthogonally adjacent figures."""
    mid, m = c.monster_target()
    tx, ty = m["x"], m["y"]
    doors = c.state.get("doors") or {}
    blast_squares = {(tx, ty)}
    for dx, dy in ORTHOGONAL:
        nx, ny = tx + dx, ty + dy
        if in_bounds(nx, ny) and not step_edge_blocks(doors, tx, ty, nx, ny):
            blast_squares.add((nx, ny))

    victims: list[dict[str, Any]] = []
    # Strike primary target + adjacent monsters
    for oid, om in list((c.state.get("monsters") or {}).items()):
        if (om["x"], om["y"]) in blast_squares:
            if fx_.immune(om, spell=c.spell):
                log(c.state, f"{monster_name(om)} is immune to Fireball.", True)
                continue
            res = _spell_strike_monster(c, oid, om, base_power=3, ignores_armor=True)
            victims.append({"monster": oid, **res})
    # Strike any living heroes caught in the orthogonal blast
    acc, pwr = _spell_accuracy_and_power(c, base_power=3)
    for hid, th in (c.state.get("heroes") or {}).items():
        if th.get("alive") and (th["x"], th["y"]) in blast_squares:
            st = equipment.effective_stats(hid, th)
            res = combat.resolve_strike(acc, pwr, st["evasion"], st["armor"], ignores_armor=True)
            if res["hit"]:
                raw_txt = dice.format_roll(res["d6"])
                t_arm = res.get("targetArmor", st["armor"])
                why = (f"Fireball blast ({res['d20']}+{res['accuracy']}={res['hitTotal']} "
                       f"vs Evasion {res['evasion']}, rolled {raw_txt} (ignores {t_arm} Armor) = {res['damage']} dmg)")
                dmg = fx_.damage_hero(c.state, hid, int(res["damage"]), why)
            else:
                dmg = 0
                log(c.state, f"Fireball blast misses {the(hid, c.state)} "
                             f"(rolls {res['d20']}+{res['accuracy']}={res['hitTotal']} vs Evasion {res['evasion']}).", True)
            victims.append({"hero": hid, **res, "damage": dmg})
    c.caption += f" at {the_monster(m)}"
    c.result.update(target=mid, at=[tx, ty], victims=victims)


@hero_spell("Frost Dart")
def _frost_dart(c: HeroCast) -> None:
    mid, m = c.monster_target()
    res = _spell_strike_monster(c, mid, m, base_power=1, ignores_armor=True)
    if res["hit"] and mid in (c.state.get("monsters") or {}):
        m["movePenalty"] = int(m.get("movePenalty") or 0) + 2
        log(c.state, f"{The_monster(m)} is chilled (-2 Movement on its next turn).", True)
    c.caption += f" at {the_monster(m)}"
    c.result.update(target=mid, **res)


@hero_spell("Veil of Mist")
def _veil_of_mist(c: HeroCast) -> None:
    tid, t = c.hero_target()
    fx_.add(t, "veilOfMist", c.spell)
    log(c.state, f"Veil of Mist shrouds {the(tid, c.state)} (may move through enemies this turn).", True)
    c.caption += f" on {the(tid, c.state)}" if tid != c.caster else ""
    c.result["target"] = tid


@hero_spell("Water of Healing")
def _water_of_healing(c: HeroCast) -> None:
    tid, _ = c.hero_target()
    healed = fx_.heal_hero(c.state, tid, 4, c.spell)
    c.caption += f" on {the(tid, c.state)}" if tid != c.caster else ""
    c.result.update(target=tid, healed=healed)


@hero_spell("Stone Fist")
def _stone_fist(c: HeroCast) -> None:
    """Melee or short-range (2 squares) physical strike: 2d6 physical damage with +2 Accuracy (mitigated by Armor)."""
    mid, m = c.monster_target()
    dist = abs(m["x"] - c.h["x"]) + abs(m["y"] - c.h["y"])
    if dist > 2:
        raise Illegal(f"Stone Fist has a maximum range of 2 squares ({the_monster(m)} is {dist} squares away).")
    res = _spell_strike_monster(c, mid, m, base_power=2, accuracy_bonus=2, ignores_armor=False)
    c.caption += f" at {the_monster(m)}"
    c.result.update(target=mid, **res)


@hero_spell("Rock Skin")
def _rock_skin(c: HeroCast) -> None:
    tid, t = c.hero_target()
    fx_.add(t, "rockSkin", c.spell, n=2)
    equipment.sync_stats(tid, t)
    log(c.state, f"Rock Skin hardens {the(tid, c.state)} (+2 Armor until next damage taken).", True)
    c.caption += f" on {the(tid, c.state)}" if tid != c.caster else ""
    c.result["target"] = tid


@hero_spell("Pass Through Rock")
def _pass_through_rock(c: HeroCast) -> None:
    tid, t = c.hero_target()
    fx_.add(t, "passThroughRock", c.spell)
    log(c.state, f"Pass Through Rock lets {the(tid, c.state)} move through walls on their next Move action.", True)
    c.caption += f" on {the(tid, c.state)}" if tid != c.caster else ""
    c.result["target"] = tid


@hero_spell("Wind Blast")
def _wind_blast(c: HeroCast) -> None:
    mid, m = c.monster_target()
    res = _spell_strike_monster(c, mid, m, base_power=1, ignores_armor=True)
    if res["hit"] and mid in (c.state.get("monsters") or {}):
        before = [m["x"], m["y"]]
        after = _push_away(c.state, c.quest, c.me, m, 2)
        res["pushedTo"] = after
        if after != before:
            log(c.state, f"Wind Blast hurls {the_monster(m)} back to ({after[0]}, {after[1]})!", True)
    c.caption += f" at {the_monster(m)}"
    c.result.update(target=mid, **res)


@hero_spell("Swift Wind")
def _swift_wind(c: HeroCast) -> None:
    tid, t = c.hero_target()
    fx_.add(t, "moveMult", c.spell, mult=2)
    log(c.state, f"Swift Wind doubles {the(tid, c.state)}'s Movement for their next Move action.", True)
    c.caption += f" on {the(tid, c.state)}" if tid != c.caster else ""
    c.result["target"] = tid


@hero_spell("Tempest")
def _tempest(c: HeroCast) -> None:
    mid, m = c.monster_target()
    m["actionsPenalty"] = int(m.get("actionsPenalty") or 0) + 1
    log(c.state, f"Tempest batters {the_monster(m)}: it loses 1 Action on its next turn.", True)
    c.caption += f" on {the_monster(m)}"
    c.result["target"] = mid


# ----- Dread spells -----

@dataclass
class DreadCast:
    """One Dread spell being cast by a monster, handed to its handler (like :class:`HeroCast`)."""
    state: GameState
    quest: Quest
    caster: str
    m: Monster
    spell: str
    card: dict[str, Any]
    target: str | None
    direction: str | None
    adjacent_casters: int
    item: str | None
    caption: str = ""
    result: dict[str, Any] = field(default_factory=dict)

    @property
    def me(self) -> tuple[int, int]:
        return self.m["x"], self.m["y"]

    def hero_target(self) -> tuple[str, Hero]:
        """The target hero: living, and in sight when the card needs line of sight."""
        t = self.state["heroes"].get(self.target or "")
        if not t or not t.get("alive"):
            raise Illegal(f"{self.spell} needs a living hero as the target.")
        if self.card.get("lineOfSight") and not can_see(self.state, self.quest, self.me, (t["x"], t["y"]),
                                                        viewer_side="monster"):
            raise Illegal(f"{The_monster(self.m)} cannot see {the(self.target, self.state)}.")
        return str(self.target), t


DreadHandler = Callable[[DreadCast], "dict[str, Any] | None"]   # a dict return (needs_ruling) ends the cast
# Card name (cards.norm) -> handler. Adding a Dread spell is one handler here plus its card in cards.json.
DREAD_SPELLS: dict[str, DreadHandler] = {}


def dread_spell(*names: str) -> Callable[[DreadHandler], DreadHandler]:
    """Register the decorated function as the handler for the Dread spell card(s) ``names``."""
    def deco(fn: DreadHandler) -> DreadHandler:
        for n in names:
            DREAD_SPELLS[cards.norm(n)] = fn
        return fn
    return deco


def cast_dread_spell(state: GameState, quest: Quest, caster: str, spell: str, target: str | None,
                     fx: dict[str, Any], *, direction: str | None = None, adjacent_casters: int = 0,
                     item: str | None = None, in_turn: bool = False,
                     set_ids: Iterable[str] | None = None) -> dict[str, Any]:
    """Cast a Dread spell by monster ``caster``. ``target`` is a hero id for targeted spells.

    ``item`` picks what Rust destroys ("sword" or "helmet"; by default the sword if the hero has one).
    ``in_turn`` is set by zargon_turn (move, then cast): the turn checks there are already done.
    Escape changes the quest map too: the result then holds ``questMonsters`` for the caller to store.
    ``set_ids``: the campaign's game sets; a spell from another set is refused (issue #155, :func:`in_play_check`),
    a quest monster's own spell list included.
    """
    m = (state.get("monsters") or {}).get(caster)
    if not m:
        raise Illegal(f"No monster {caster!r} on the board casts spells here.")
    card = cards.find(spell, "dreadSpells")
    if not card:
        listed = [c["name"] for c in cards.all_cards()["dreadSpells"] if set_ids is None or cards.in_play(c, set_ids)]
        raise Illegal(f"{spell!r} is not a Dread spell. Dread spells: {', '.join(dict.fromkeys(listed))}.")
    in_play_check(spell, "dreadSpells", set_ids)
    if not in_turn and (state.get("phase") != "zargon" or state.get("zargonDone")):
        raise Illegal("Dread spells are cast on Malakor's turn, before zargon_turn ends it.")
    if fx_.has(m, "sleep") or m.get("skipRound") == state.get("round"):
        raise Illegal(f"{The_monster(m)} cannot act this turn.")
    if m.get("castRound") == state.get("round"):
        raise Illegal(f"{The_monster(m)} already cast a spell this turn.")
    used = (state.get("dreadUsed") or {}).get(caster, []).count(spell)
    known = m.get("spells")
    if known is not None:
        # A quest monster with its own spell list (Grak, Balur, the Witch Lord): only those, each as often as
        # the quest says (the Witch Lord casts Fear twice in Quest 14).
        allowed = next((n for s_, n in known.items() if cards.norm(s_) == cards.norm(spell)), 0)
        if not allowed:
            raise Illegal(f"{The_monster(m)} does not know {spell}. It knows: {', '.join(known)}.")
        if used >= allowed:
            times = "once" if allowed == 1 else f"{allowed} times"
            raise Illegal(f"{The_monster(m)} has already cast {spell} {times} this quest.")
    elif used:
        raise Illegal(f"{The_monster(m)} has already cast {spell} this quest.")

    if target and (why := fx_.stone_block(state, target)):
        raise Illegal(f"{why} Cast {spell} on someone else.")
    handler = DREAD_SPELLS.get(cards.norm(spell))
    if handler is None:
        return {"needs_ruling": f"{spell} is not handled by the server yet. Apply it with gm_adjust."}
    c = DreadCast(state, quest, caster, m, spell, card, target, direction, adjacent_casters, item,
                  caption=f"{monster_name(m)} casts {spell}", result={"spell": spell, "caster": caster})
    src, tgt = _figure_ref(state, caster), _figure_ref(state, target)
    stood = {i: ref for i in [*state["heroes"], *(state.get("monsters") or {})] if (ref := _figure_ref(state, i))}
    mark = _log_mark(state)
    early = handler(c)
    if early is not None:
        return early

    state.setdefault("dreadUsed", {}).setdefault(caster, []).append(spell)
    if caster in (state.get("monsters") or {}):
        state["monsters"][caster]["castRound"] = state.get("round")
    _reveal(state, fx_rev(fx), fx["ts"], spell, "dreadSpells", None, c.caption)
    ev = _dread_event(c, src, tgt, stood)
    if ev:
        if in_turn:
            c.result["fxEvent"] = ev         # zargon_turn puts it among the turn's events, in order
        else:
            state["fx"] = {"id": fx["id"], "ts": fx["ts"], "ev": [ev]}
    log_before(state, mark, f"{c.caption}.", True)
    # A hero who fell during the hero phase (not possible for Dread spells today, kept for safety).
    if state.get("phase") == "heroes" and state.get("active") and not state["heroes"][state["active"] or ""].get("alive"):
        end_turn(state)
    return c.result


def _log_mark(state: GameState) -> dict[str, Any] | None:
    """The last log entry before a spell's handler runs (see :func:`log_before`)."""
    entries = state.get("log") or []
    return entries[-1] if entries else None


def log_before(state: GameState, mark: dict[str, Any] | None, msg: str, quiet: bool = False) -> None:
    """Log ``msg`` (the "casts" line) just after ``mark``, so it comes before the lines the spell's handler
    logged as it ran (the damage, the resist roll). Dave, 3 Dec 2026: the result of a Ball of Flame was above
    "The Wizard casts Ball of Flame" in the log, so the cast looked as if it had done nothing. The caption is
    only known once the handler has run (it adds the target), hence logging it afterwards and moving it up."""
    log(state, msg, quiet)
    entries = state["log"]
    at = next((i for i in range(len(entries) - 2, -1, -1) if entries[i] is mark), None) if mark is not None else -1
    if at is None:                         # the mark was trimmed off the front (a very long log): leave it last
        return
    entries.insert(at + 1, entries.pop())


def _dread_effect(kind: str, break_at_once: bool = False) -> DreadHandler:
    """A Dread spell that puts one lasting effect on a hero. ``break_at_once``: the card says the hero may try
    to break it at once (Sleep, Command, Dreadlights)."""
    def run(c: DreadCast) -> None:
        tid, t = c.hero_target()
        fx_.add(t, kind, c.spell)
        log(c.state, f"{c.spell} grips {the(tid, c.state)}.", True)
        if break_at_once:
            c.result["brokenAtOnce"] = fx_.try_break(c.state, tid, kind)
        c.caption += f" on {the(tid, c.state)}"
        c.result["target"] = tid
    return run


dread_spell("Fear")(_dread_effect("fear"))
dread_spell("Tempest")(_dread_effect("actionsPenalty"))
dread_spell("Sleep")(_dread_effect("sleep", break_at_once=True))
dread_spell("Command")(_dread_effect("commanded", break_at_once=True))
dread_spell("Dreadlights")(_dread_effect("dreadlights", break_at_once=True))


@dread_spell("Rust")
def _rust(c: DreadCast) -> None:
    state = c.state
    tid, t = c.hero_target()
    main = equipment.hero_slots(t).get("mainHand")
    sword = main if (main and cards.flag(main, "rusts", "armory")) else None
    if not sword:
        raise Illegal(f"{The(tid, state)} has no metal sword to rust (artifacts are immune).")
    slots = equipment.hero_slots(t)
    slots["mainHand"] = None
    t["slots"] = slots
    equipment.sync_stats(tid, t)
    state.setdefault("lostItems", {}).setdefault(tid, []).append(sword)
    log(state, f"{The(tid, state)}'s {sword} rusts away!", True)
    c.result.update(target=tid, destroyed=sword)
    c.caption += f" on {the(tid, state)}"


@dread_spell("Escape")
def _escape(c: DreadCast) -> dict[str, Any] | None:
    if not c.quest.get("escapeTo"):
        return {"needs_ruling": "Escape sends the caster to a secret place marked on the quest map, and this quest's "
                "data has no escapeTo. Decide where it goes (add \"escapeTo\": [x, y] to the quest file), or "
                "gm_adjust it (__delete__ until it returns)."}
    state, m, caster = c.state, c.m, c.caster
    x, y = c.quest["escapeTo"]
    # Back into the private quest map at the escape square: hidden again until the heroes see it there. It
    # comes back as it left: its wounds (body, out of maxBody) and its quest fields, so Balur (Quest 8) is still
    # immune to Fire spells and still knows only his own spells, each once.
    keep = ("id", "t", "hp", "maxHp", "movement", "accuracy", "power", "evasion", "armor", *QUEST_MONSTER_FIELDS)
    entry: dict[str, Any] = {k: v for k, v in m.items() if k in keep and v is not None}
    entry.update(x=int(x), y=int(y))
    if m.get("name"):
        entry["name"] = m["name"]
    room = reg(int(x), int(y))
    if room and (state.get("rooms") or {}).get(room):
        # The room is open already and will not be revealed again: the caster appears in it now.
        if cell_key(int(x), int(y)) in occupied(state):
            near = free_squares_around(state, c.quest, int(x), int(y), 1)
            if not near:
                return {"needs_ruling": f"The escape square ({x}, {y}) and every square near it are taken. Decide "
                        "where the caster goes and gm_adjust it there."}
            x, y = near[0]
        entry.update(x=int(x), y=int(y))
        m["x"], m["y"] = int(x), int(y)
        log(state, f"{The_monster(m)} vanishes, and appears again across the dungeon!", True)
    else:
        del state["monsters"][caster]
        state["seenM"] = [s_ for s_ in (state.get("seenM") or []) if s_ != caster]
        log(state, f"{The_monster(m)} vanishes!", True)
    qmons = [q for q in c.quest.get("monsters", []) if q["id"] != caster] + [entry]
    c.result.update(questMonsters=qmons, escaped=True, to=[int(x), int(y)])
    return None


@dread_spell("Summon Specters")
def _summon_specters(c: DreadCast) -> dict[str, Any]:
    return {"needs_ruling": "There is no Specter stat card in the game data. Ask Dave for the card, then place them "
            "with place_monster."}


@dread_spell("Ball of Flame")
def _dread_ball_of_flame(c: DreadCast) -> None:
    tid, t = c.hero_target()
    st = equipment.effective_stats(tid, t)
    m_acc = int(c.m["accuracy"]) if c.m.get("accuracy") is not None else 3
    res = combat.resolve_strike(m_acc, 2, st["evasion"], st["armor"], ignores_armor=True)
    c.state["dice"] = {
        "label": f"{monster_name(c.m)} casts Ball of Flame",
        "d20": res["d20"], "accuracy": res["accuracy"], "hitTotal": res["hitTotal"],
        "evasion": res["evasion"], "crit": res["crit"], "hit": res["hit"],
        "d6": res["d6"], "dmg": res["damage"],
    }
    if res["hit"]:
        raw_txt = dice.format_roll(res["d6"])
        t_arm = res.get("targetArmor", st["armor"])
        why = (f"Ball of Flame ({res['d20']}+{res['accuracy']}={res['hitTotal']} "
               f"vs Evasion {res['evasion']}, rolled {raw_txt} (ignores {t_arm} Armor) = {res['damage']} dmg)")
        dmg = fx_.damage_hero(c.state, tid, int(res["damage"]), why)
    else:
        dmg = 0
        log(c.state, f"Ball of Flame misses {the(tid, c.state)} "
                     f"(rolls {res['d20']}+{res['accuracy']}={res['hitTotal']} vs Evasion {res['evasion']}).", True)
    c.result.update({**res, "target": tid, "damage": dmg})
    c.caption += f" at {the(tid, c.state)}"


@dread_spell("Channel Dread")
def _channel_dread(c: DreadCast) -> None:
    tid, _ = c.hero_target()
    roll = dice.roll_red(1)
    total = roll[0] + max(0, int(c.adjacent_casters))
    dmg = 0 if total <= 3 else 1 if total <= 5 else 2
    c.state["dice"] = {"label": "Channel Dread", "red": roll}
    c.result.update(target=tid, roll=roll, total=total,
                    damage=fx_.damage_hero(c.state, tid, dmg, f"Channel Dread (rolls {roll[0]}, total {total})") if dmg else 0)
    if not dmg:
        log(c.state, f"{The(tid, c.state)} resists Channel Dread (total {total}).", True)
    c.caption += f" on {the(tid, c.state)}"


@dread_spell("Creeping Grasp")
def _creeping_grasp(c: DreadCast) -> None:
    tid, t = c.hero_target()
    grasp = dice.roll_combat(1)
    if grasp[0] == "skull":
        c.result["damage"] = fx_.damage_hero(c.state, tid, 1, "Creeping Grasp")
        if t.get("alive"):
            fx_.add(t, "restrained", c.spell)
    else:
        log(c.state, f"The vines miss {the(tid, c.state)}.", True)
    c.result.update(target=tid, roll=grasp, held=grasp[0] == "skull")
    c.result.setdefault("damage", 0)
    c.caption += f" on {the(tid, c.state)}"


@dread_spell("Firestorm")
def _firestorm(c: DreadCast) -> None:
    state = c.state
    room = reg(*c.me)
    if not room:
        raise Illegal("Firestorm is not used in corridors.")
    hit = []
    for hid, t in state["heroes"].items():
        if t.get("alive") and reg(t["x"], t["y"]) == room:
            d6 = dice.roll_d6(3)
            raw = sum(d6)
            why = f"Firestorm (rolled {dice.format_roll(d6)}, ignores Armor = {raw} dmg)"
            hit.append({"hero": hid, "d6": d6, "damage": fx_.damage_hero(state, hid, raw, why)})
    for mid, o in list((state.get("monsters") or {}).items()):
        if mid != c.caster and reg(o["x"], o["y"]) == room:
            d6 = dice.roll_d6(3)
            raw = sum(d6)
            why = f"Firestorm (rolled {dice.format_roll(d6)}, ignores Armor = {raw} dmg)"
            dmg = fx_.damage_monster(state, mid, raw, why, spell=c.spell)
            hit.append({"monster": mid, "d6": d6, "damage": dmg})
    c.result["victims"] = hit


@dread_spell("Cloud of Dread")
def _cloud_of_dread(c: DreadCast) -> None:
    state = c.state
    room = reg(*c.me)
    area = None if room else visible_corridor(state, c.quest, *c.me)
    # Where the fog rolls (issue #146): the whole room, or the corridor squares the caster can see.
    c.result["area"] = ([[x, y] for y in range(H) for x in range(W) if reg(x, y) == room] if room
                        else sorted([int(n) for n in k.split(",")] for k in area or ()))
    caught = []
    for hid, t in state["heroes"].items():
        if not t.get("alive"):
            continue
        if room:
            inside = reg(t["x"], t["y"]) == room
        else:
            inside = not reg(t["x"], t["y"]) and cell_key(t["x"], t["y"]) in (area or set())
        if inside:
            fx_.add(t, "paralyzed", c.spell)
            caught.append({"hero": hid, "brokenAtOnce": fx_.try_break(state, hid, "paralyzed")})
    c.result["victims"] = caught


def _summon_around(state: GameState, quest: Quest, m: Monster, kinds: list[str]) -> list[str]:
    squares = free_squares_around(state, quest, m["x"], m["y"], len(kinds))
    used = set(state.get("monsters") or {}) | set(state.get("dead") or []) | {q["id"] for q in quest.get("monsters", [])}
    ids = []
    for kind, (x, y) in zip(kinds, squares, strict=False):   # fewer free squares than summons: the rest are lost
        n = 1
        while f"sm{n}" in used:
            n += 1
        mid = f"sm{n}"
        used.add(mid)
        state["monsters"][mid] = new_monster(kind, mid, x, y)
        state.setdefault("seenM", []).append(mid)
        ids.append(mid)
    return ids


def _summon(kinds_for_roll: Callable[[int], list[str]]) -> DreadHandler:
    """A summoning: 1 red die picks the monsters (``kinds_for_roll``), placed on the free squares nearest
    the caster."""
    def run(c: DreadCast) -> None:
        roll = dice.roll_red(1)
        kinds = kinds_for_roll(roll[0])
        ids = _summon_around(c.state, c.quest, c.m, kinds)
        c.state["dice"] = {"label": c.spell, "red": roll}
        log(c.state, f"{c.spell} (rolls {roll[0]}): {len(ids)} monster(s) appear around {the_monster(c.m)}.", True)
        c.result.update(roll=roll, placed=ids, short=len(kinds) - len(ids))
    return run


dread_spell("Summon Undead")(_summon(lambda r: (["skeleton"] * 4) if r <= 2
                                     else (["skeleton"] * 3 + ["zombie"] * 2) if r <= 4
                                     else (["zombie"] * 2 + ["mummy"] * 2)))
dread_spell("Summon Orcs")(_summon(lambda r: ["orc"] * (4 if r <= 3 else 5 if r <= 5 else 6)))


@dread_spell("Lightning Bolt")
def _lightning_bolt(c: DreadCast) -> None:
    state = c.state
    if c.direction not in DIRECTIONS:
        raise Illegal(f"Lightning Bolt needs a direction: {', '.join(DIRECTIONS)}.")
    dx, dy = DIRECTIONS[c.direction]
    doors = state.get("doors") or {}
    x, y = c.me
    path, struck = [], []
    while True:
        nx, ny = x + dx, y + dy
        if not in_bounds(nx, ny):
            break
        if dx == 0 or dy == 0:
            blocked = edge_blocks(doors, "V", max(x, nx), y) if dx else edge_blocks(doors, "H", x, max(y, ny))
        else:
            # Through a corner: open if at least one of the two ways around is open (as line of sight).
            way_a = edge_blocks(doors, "V", max(x, nx), y) or edge_blocks(doors, "H", nx, max(y, ny))
            way_b = edge_blocks(doors, "H", x, max(y, ny)) or edge_blocks(doors, "V", max(x, nx), ny)
            blocked = way_a and way_b
        if blocked:
            break
        x, y = nx, ny
        path.append([x, y])
        for hid, t in state["heroes"].items():
            if t.get("alive") and (t["x"], t["y"]) == (x, y):
                d6 = dice.roll_d6(2)
                raw = sum(d6)
                why = f"Lightning Bolt (rolled {dice.format_roll(d6)}, ignores Armor = {raw} dmg)"
                struck.append({"hero": hid, "d6": d6, "damage": fx_.damage_hero(state, hid, raw, why)})
        for mid, o in list((state.get("monsters") or {}).items()):
            if (o["x"], o["y"]) == (x, y):
                d6 = dice.roll_d6(2)
                raw = sum(d6)
                why = f"Lightning Bolt (rolled {dice.format_roll(d6)}, ignores Armor = {raw} dmg)"
                struck.append({"monster": mid, "d6": d6, "damage": fx_.damage_monster(state, mid, raw, why, spell=c.spell)})
    c.result.update(path=path, victims=struck)
    c.caption += f" to the {c.direction}"
