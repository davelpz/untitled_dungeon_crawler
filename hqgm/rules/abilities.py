"""Starter Hero Abilities & shared cooldown tracking (docs/GDD.md section 13).

Each hero has 2 abilities (defined in ``data/cards.json`` ``abilities`` deck):
* One **0-turn (At-Will / Passive / Triggered)** ability handled automatically in the rules:
  - Barbarian **Cleave** (combat.py): free melee attack on melee kill once/turn.
  - Dwarf **Dungeon Delver** (traps.py): disarm revealed traps on 2-6 without a Toolkit.
  - Elf **Nimble Step** (combat.py): move up to 2 free squares after attacking once/turn.
  - Wizard **Arcane Focus** (spells.py): +1 Accuracy on offensive spells if not moved this turn.
* One **active (1-Action, 3-4 turn cooldown)** ability registered in :data:`ABILITIES` via ``@ability``
  and invoked through :func:`use_ability`:
  - Barbarian **Reckless Strike** (3T): melee attack with +2 Accuracy, +1d6 Power; -2 Evasion until next turn.
  - Dwarf **Shield Bash** (3T): melee attack (no Off-Hand shield required); on hit, target loses 1 Action next turn.
  - Elf **Piercing Shot** (3T): single weapon attack that ignores Armor completely.
  - Wizard **Arcane Surge** (4T): immediately reduces active cooldown on all other spells by 2 turns.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from .. import cards, roster
from . import Illegal, combat, equipment, turns
from . import effects as fx_
from .figures import The, label, the
from .reveal import log
from .schema import GameState, Hero, Quest


@dataclass
class AbilityUse:
    """Context for one active Hero Ability invocation passed to its ``@ability`` handler."""
    state: GameState
    quest: Quest
    hid: str
    ability: str
    target: str | None
    fx: dict[str, Any]
    weapon: str | None
    cooldown: int

    @property
    def hero(self) -> Hero:
        return self.state["heroes"][self.hid]

    def require_target(self) -> str:
        if not self.target:
            raise Illegal(f"{self.ability} needs a monster target.")
        return self.target


AbilityHandler = Callable[[AbilityUse], dict[str, Any]]
# Card name (cards.norm) -> handler. Adding an active hero ability is one handler here plus its card in cards.json.
ABILITIES: dict[str, AbilityHandler] = {}


def ability(*names: str) -> Callable[[AbilityHandler], AbilityHandler]:
    """Register the decorated function as the handler for the active ability card(s) ``names``."""
    def deco(fn: AbilityHandler) -> AbilityHandler:
        for n in names:
            ABILITIES[cards.norm(n)] = fn
        return fn
    return deco


def use_ability(
    state: GameState,
    quest: Quest,
    hid: str,
    ability: str,
    target: str | None,
    fx: dict[str, Any],
    *,
    weapon: str | None = None,
) -> dict[str, Any]:
    """Activate an active Hero Ability for ``hid`` (costs 1 Action, sets its cooldown)."""
    h = state["heroes"].get(hid)
    if h is None:
        raise Illegal(f"No hero {hid!r}.")
    if not h.get("alive"):
        raise Illegal(f"{The(hid, state)} has fallen.")
    if state.get("phase") != "heroes" or state.get("active") != hid:
        raise Illegal(f"Abilities are used on {the(hid, state)}'s own turn.")
    if fx_.disabled(h):
        raise Illegal(f"{The(hid, state)} {fx_.disabled(h)}.")

    card = cards.find(ability, "abilities")
    if card is None:
        raise Illegal(f"{ability!r} is not a hero ability.")
    canonical = str(card["name"])
    if not roster.has_ability(hid, canonical):
        raise Illegal(f"{The(hid, state)} does not have the {canonical} ability.")
    if card.get("passive") or card.get("trigger"):
        raise Illegal(f"{canonical} is a 0-turn passive/triggered ability and activates automatically.")

    cd_left = int((h.get("cooldowns") or {}).get(canonical) or 0)
    if cd_left > 0:
        raise Illegal(f"{canonical} is on cooldown ({cd_left} turn{'' if cd_left == 1 else 's'} remaining).")
    turns.require_action(state)

    handler = ABILITIES.get(cards.norm(canonical))
    if handler is None:
        raise Illegal(f"Ability {canonical!r} is not implemented yet.")

    cooldown = int(card.get("cooldown") or 0)
    ctx = AbilityUse(state, quest, hid, canonical, target, fx, weapon, cooldown)
    res = handler(ctx)
    h.setdefault("cooldowns", {})[canonical] = cooldown
    return {"ability": canonical, "cooldown": cooldown, **res}


@ability("Reckless Strike")
def _reckless_strike(c: AbilityUse) -> dict[str, Any]:
    res = combat.attack(
        c.state, c.hid, c.require_target(), c.fx, weapon=c.weapon, quest=c.quest,
        accuracy_bonus=2, power_bonus=1, melee_only=True, source_label="Reckless Strike",
        use_free_attacks=False,
    )
    fx_.add(c.hero, "evasionPenalty", "Reckless Strike", n=2)
    equipment.sync_stats(c.hid, c.hero)
    log(c.state, f"{label(c.hid, c.state)}'s Evasion drops by 2 until their next turn (Reckless Strike).", True)
    return res


@ability("Shield Bash")
def _shield_bash(c: AbilityUse) -> dict[str, Any]:
    return combat.attack(
        c.state, c.hid, c.require_target(), c.fx, weapon=c.weapon, quest=c.quest,
        melee_only=True, on_hit_stagger=True, source_label="Shield Bash",
        use_free_attacks=False,
    )


@ability("Piercing Shot")
def _piercing_shot(c: AbilityUse) -> dict[str, Any]:
    return combat.attack(
        c.state, c.hid, c.require_target(), c.fx, weapon=c.weapon, quest=c.quest,
        ignores_armor=True, source_label="Piercing Shot",
        use_free_attacks=False,
    )


@ability("Arcane Surge")
def _arcane_surge(c: AbilityUse) -> dict[str, Any]:
    turns.spend_action(c.state)
    spell_names = set(cards.names("spells"))
    cds = dict(c.hero.get("cooldowns") or {})
    reduced: dict[str, int] = {}
    for name, left in list(cds.items()):
        if name in spell_names and int(left) > 0:
            nxt = max(0, int(left) - 2)
            reduced[name] = nxt
            if nxt == 0:
                del cds[name]
            else:
                cds[name] = nxt
    c.hero["cooldowns"] = cds
    log(c.state, f"{label(c.hid, c.state)} activates Arcane Surge! All active spell cooldowns reduced by 2 turns.")
    return {"reduced": reduced}
