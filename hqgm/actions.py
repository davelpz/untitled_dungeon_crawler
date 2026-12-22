"""The players' actions: what a browser (or Claude, for a few) may send, and how each one is parsed.

The WebSocket ``act`` op (server.py) and some MCP tools (mcp_tools.py) call :func:`act`, so the board and
Claude go through the same code. Since M4 it is the only way a browser changes the game.

What it owns:
* :data:`REGISTRY`: every action, with its argument help and the handler that parses the arguments and
  calls the rules. Adding an action is one handler plus one ``REGISTRY`` line;
* :func:`apply_action`: one action plus the after-change checks on a plain state, without a store (golden-game
  replays call it directly);
* the actions that are more than a change to game/state: ``new_game`` (the board's restart) and the armory's
  ``buy``, ``equip`` and ``rename_hero`` (issue #98).

What it does not own: loading, stamping and storing (hqgm.changes, the one write path; fx ids are
``s<rev>``, game/state.by is "server"), the rules themselves (hqgm.rules), and who may call what (server.py,
mcp_tools.py).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, cast

from . import sets
from .changes import Draft, campaign_of, change, quest_number, start_quest
from .mind import MODELS
from .rules import (
    Illegal,
    abilities,
    allies,
    combat,
    ending,
    events,
    fx_rev,
    intents,
    items,
    search,
    spells,
    teleport,
    traps,
    zones,
)
from .rules import campaign as camp
from .rules import effects as fx_
from .rules.after_change import after_change
from .rules.figures import The, the
from .rules.reveal import log
from .rules.schema import Campaign, GameState, Quest
from .store import Doc, DocStore

# ----- argument parsing shared by the handlers -----

def _xy(args: dict[str, Any], field: str, action: str, what: str = "") -> list[int]:
    """``args[field]`` as an [x, y] pair, or Illegal with a message that shows the right shape."""
    v = args.get(field)
    if not (isinstance(v, (list, tuple)) and len(v) == 2):
        raise Illegal(f'{action} needs "{field}": [x, y]{what}.')
    # A pair of the wrong kind (["a", 1]) is the caller's mistake too: say so instead of crashing (issue #72).
    try:
        return [int(v[0]), int(v[1])]
    except (TypeError, ValueError):
        raise Illegal(f'{action} needs "{field}": [x, y] with whole numbers{what}, not {v!r}.') from None


def _hero_turn(state: GameState, args: dict[str, Any], check_defense: bool = False) -> str:
    """The active hero's id (``args.hero``, when given, must be them). ``check_defense``: also refuse while a
    defense roll or the Potion of Battle choice is waiting."""
    hid, _ = intents.active_hero(state, args.get("hero"))
    if check_defense:
        intents.no_open_defense(state)
    return hid


@dataclass(frozen=True)
class Ctx:
    """Everything a handler may need for one action. ``state`` is mutated in place."""
    state: GameState
    quest: Quest
    args: dict[str, Any]
    fx: dict[str, Any]
    from_board: bool
    deck: dict[str, Any] | None = None            # zargon/deck, for a treasure search's draw
    set_ids: list[str] | None = None              # the campaign's game sets, for the spells cast (issue #155)
    out: dict[str, Any] = field(default_factory=dict)   # what a handler hands back to act(): "deck" (a patch)

    @property
    def hero(self) -> Any:
        return self.args.get("hero")


# ----- one handler per action: parse the arguments, call the rules -----

def _roll_move(c: Ctx) -> None:
    intents.roll_move(c.state, c.hero)


def _start_move(c: Ctx) -> None:
    intents.start_move(c.state, c.hero)


def _step(c: Ctx) -> None:
    intents.step(c.state, c.quest, _xy(c.args, "to", "step"), c.hero, last=bool(c.args.get("last")), fx=c.fx)


def _undo_move(c: Ctx) -> None:
    intents.undo_move(c.state, c.hero)


def _open_door(c: Ctx) -> None:
    key = c.args.get("key")
    if not isinstance(key, str):
        raise Illegal('open_door needs "key", for example "H:3:18".')
    intents.open_door(c.state, c.quest, key, c.hero, check_turn=c.from_board)


def _attack(c: Ctx) -> None:
    hid = _hero_turn(c.state, c.args, check_defense=True)
    combat.attack(c.state, hid, str(c.args.get("monster")), c.fx, c.args.get("weapon"), c.quest)


def _request(c: Ctx) -> None:
    """A search resolves on the spot (no "go" in Claude); a spell request or a question (``text``) stays open."""
    kind = str(c.args.get("kind"))
    intents.request(c.state, kind, c.hero, quest=c.quest, text=c.args.get("text"))
    if kind in search.AUTO_KINDS:
        _, patch = search.resolve_now(c.state, c.quest, c.deck, fx_rev(c.fx), int(c.fx["ts"]), c.fx)
        if patch:
            c.out["deck"] = patch


def _end_turn(c: Ctx) -> None:
    intents.hero_end_turn(c.state, c.hero)


def _adjust_body(c: Ctx) -> None:
    try:
        delta = int(c.args.get("delta"))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise Illegal('adjust_body needs "delta": +1 or -1.') from None
    intents.adjust_body(c.state, str(c.hero), delta)


def _cast_spell(c: Ctx) -> None:
    if c.args.get("at_death"):
        # The moment of death (the board's "save them" choice): not the caster's turn, and only while the
        # target is still dying (effects.fall), so a hero who fell earlier is not saved on a later turn.
        target = c.args.get("target")
        if target not in fx_.dying(c.state):
            raise Illegal(f"The moment of {the(str(target), c.state)}'s death has passed.")
        hid = str(c.hero)
    else:
        hid = _hero_turn(c.state, c.args)
    res = spells.cast_hero_spell(c.state, c.quest, hid, str(c.args.get("spell")), c.args.get("target"), c.fx,
                                 door=c.args.get("door"), at_death=bool(c.args.get("at_death")), set_ids=c.set_ids)
    if res.get("needs_ruling"):
        raise Illegal(res["needs_ruling"])


def _let_fall(c: Ctx) -> None:
    hid = str(c.hero)
    if hid not in fx_.dying(c.state):
        raise Illegal(f"{The(hid, c.state)} is not at the moment of death.")
    c.state["dying"] = [h for h in c.state.get("dying") or [] if h != hid]
    log(c.state, f"No one can save {the(hid, c.state)}. They stay where they fell.")


def _use_item(c: Ctx) -> None:
    who = str(c.hero or c.state.get("active"))
    fallen = who in c.state["heroes"] and not c.state["heroes"][who].get("alive")
    if c.from_board and fallen and who not in fx_.dying(c.state):
        raise Illegal(f"The moment of {the(who, c.state)}'s death has passed.")
    res = items.use_item(c.state, c.quest, str(c.hero or c.state.get("active")), str(c.args.get("item")),
                         c.args.get("target"), fx_rev(c.fx), c.fx["ts"])
    if res.get("needs_ruling"):
        raise Illegal("Ask Malakor: " + res["needs_ruling"])


def _use_ability(c: Ctx) -> None:
    hid = _hero_turn(c.state, c.args, check_defense=True)
    abilities.use_ability(
        c.state, c.quest, hid, str(c.args.get("ability")), c.args.get("target"), c.fx, weapon=c.args.get("weapon"),
    )


def _equip_gear(c: Ctx) -> None:
    hid = _hero_turn(c.state, c.args, check_defense=True)
    intents.equip_gear(c.state, str(c.args.get("item")), hid)


def _unequip_gear(c: Ctx) -> None:
    hid = _hero_turn(c.state, c.args, check_defense=True)
    intents.unequip_gear(c.state, str(c.args.get("slot")), hid)


def _set_talisman_mode(c: Ctx) -> None:
    intents.set_talisman_mode(c.state, str(c.args.get("mode")), c.hero)


def _wear_armor(c: Ctx) -> None:
    hid = _hero_turn(c.state, c.args, check_defense=True)
    intents.equip_gear(c.state, str(c.args.get("item")), hid)


def _give_item(c: Ctx) -> None:
    hid = _hero_turn(c.state, c.args)
    items.give_item(c.state, hid, str(c.args.get("to")), str(c.args.get("item")))


def _jump(c: Ctx) -> None:
    hid = _hero_turn(c.state, c.args, check_defense=True)
    trap = _xy(c.args, "trap", "jump")
    to = _xy(c.args, "to", "jump", ", the landing square")
    traps.jump(c.state, c.quest, trap, to, hid, c.fx)


def _disarm(c: Ctx) -> None:
    hid = _hero_turn(c.state, c.args, check_defense=True)
    res = traps.disarm(c.state, c.quest, _xy(c.args, "trap", "disarm"), hid, c.fx)
    if res.get("springs"):
        # A failed disarm of a trap with its own effects (Quest 11's chest wakes the gargoyle): run them here,
        # where the quest events are in reach (hqgm.rules.traps sits below them).
        letter = res["springs"]
        trap_def = ((c.quest.get("notes") or {}).get(letter) or {}).get("trap") or {}
        events.apply(c.state, c.quest, letter, trap_def.get("do") or [], hid, c.fx, fx_rev(c.fx), int(c.fx["ts"]))


def _ally_roll(c: Ctx) -> None:
    allies.roll(c.state, str(c.args.get("ally")), c.hero)


def _ally_step(c: Ctx) -> None:
    aid = str(c.args.get("ally"))
    allies.step(c.state, c.quest, aid, _xy(c.args, "to", "ally_step"), c.hero, last=bool(c.args.get("last")), fx=c.fx)


def _pick_up(c: Ctx) -> None:
    intents.pick_up(c.state, c.quest, str(c.args.get("furniture")), c.hero)


def _through_door(c: Ctx) -> None:
    teleport.through_door(c.state, c.quest, str(c.hero))


def _take_gold(c: Ctx) -> None:
    intents.take_gold(c.state, c.hero)


def _drop_gold(c: Ctx) -> None:
    intents.drop_gold(c.state, c.hero)


def _free_hero(c: Ctx) -> None:
    intents.free_hero(c.state, str(c.args.get("target")), c.hero)


def _change_zone(c: Ctx) -> None:
    tid = c.args.get("transition")
    if not isinstance(tid, str) or not tid:
        raise Illegal('change_zone needs "transition": the transition id.')
    zones.change_zone(c.state, c.quest, tid, c.hero)


def _end_quest(c: Ctx) -> None:
    """The players end a quest that is won or lost. The server closes it a moment later (hqgm.auto_zargon), with
    Mentor's epilogue and Zargon's parting line when Claude speaks for him."""
    ending.ask_to_end(c.state, c.args.get("give"))


def _auto_zargon(c: Ctx) -> None:
    """The setting "Zargon plays by himself" (issue #105). Not a move: anyone may change it at any time. Turned on
    while Zargon's turn is waiting, the turn starts (hqgm.auto_zargon hears of the change)."""
    on = c.args.get("on")
    if not isinstance(on, bool):
        raise Illegal('auto_zargon needs "on": true or false.')
    c.state["autoZargon"] = on


def _zargon_voice(c: Ctx) -> None:
    """Who speaks for Zargon when he plays by himself: one of hqgm.mind.MODELS, or nobody. A setting like the one above.
    Whether Claude can be reached is not checked here: the Settings screen says so, and a silent Zargon still plays."""
    model = c.args.get("model")
    if not isinstance(model, str) or (model and model not in MODELS):
        raise Illegal(f'zargon_voice needs "model": one of {", ".join(MODELS)}, or "" for a silent Malakor.')
    c.state["zargonVoice"] = model


@dataclass(frozen=True)
class Action:
    """One action: what to send (shown to Claude and in errors) and the handler. ``run`` is None for the
    actions :func:`act` handles itself because they do more than change game/state (new_game builds a new
    state and deck; buy and equip change the campaign)."""
    help: str
    run: Callable[[Ctx], None] | None


# Every action a browser may send with {"op": "act", "action": ...} (and Claude through the MCP tools).
REGISTRY: dict[str, Action] = {
    "new_game": Action("", None),
    "roll_move": Action("", _roll_move),
    "start_move": Action("", _start_move),
    "step": Action('"to": [x, y], optional "last": true on the final square of a move', _step),
    "undo_move": Action("", _undo_move),
    "open_door": Action('"key", for example "H:3:18"', _open_door),
    "attack": Action('"monster": a monster id; optional "weapon": equipped weapon or "fists"', _attack),
    "request": Action('"kind": treasure, secret, traps, traps_and_secrets, spell or other', _request),
    "end_turn": Action("", _end_turn),
    "adjust_body": Action('"hero" and "delta": +1 or -1', _adjust_body),
    "adjust_hp": Action('"hero" and "delta": +1 or -1', _adjust_body),
    "cast_spell": Action('"spell", "target" (hero or monster id)', _cast_spell),
    "use_ability": Action('"ability", optional "target" (monster id)', _use_ability),
    "equip_gear": Action('"item": gear in Backpack to equip into its active slot (1 Action)', _equip_gear),
    "unequip_gear": Action('"slot": mainHand/offHand/body/accessory to unequip to Backpack (1 Action)', _unequip_gear),
    "set_talisman_mode": Action('"mode": "accuracy" or "power", optional "hero"', _set_talisman_mode),
    "let_fall": Action('"hero": a hero at 0 HP (game/state.dying) who is not saved', _let_fall),
    "use_item": Action('"item", optional "target"', _use_item),
    "wear_armor": Action('"item": equip gear from Backpack (1 Action)', _wear_armor),
    "give_item": Action('"item" and "to" (another hero), on the giver\'s turn', _give_item),
    "free_hero": Action('"target": the hero held by vines (yourself or a hero next to you)', _free_hero),
    "pick_up": Action('"furniture": the id of a piece the quest lets heroes carry (Quest 4\'s chests)', _pick_up),
    "through_door": Action('nothing more: the active hero goes through the open door next to them and teleports '
                           '(Quest 10; a step of movement left, one door per turn)', _through_door),
    "change_zone": Action('"transition": transition id on the active hero\'s square; moves the whole party to the target zone',
                          _change_zone),
    "take_gold": Action("nothing more: take the gold in the mine room (Quest 10); no action used", _take_gold),
    "drop_gold": Action("nothing more: put the mine's gold down; it vanishes (Quest 10)", _drop_gold),
    "jump": Action('"trap": [x, y] of a known trap next to the hero, "to": [x, y] the landing square beyond it', _jump),
    "disarm": Action('"trap": [x, y] of a found, unsprung trap next to the hero (the Dwarf, or a Toolkit)', _disarm),
    "ally_roll": Action('"ally": ally id (Sir Ragnar: "ragnar"); escort activates his fixed movement after their own turn',
                        _ally_roll),
    "ally_step": Action('"ally" and "to": [x, y], one square; optional "last": true on the final square', _ally_step),
    "end_quest": Action('"give": for each fallen hero, the survivor who carries their things home, or null for nobody',
                        _end_quest),
    "auto_zargon": Action('"on": true for the server to play Malakor\'s turns by itself, false to wait for "go"',
                          _auto_zargon),
    "zargon_voice": Action('"model": who speaks for Malakor when he plays by itself ("opus", "sonnet", "haiku"), "" for nobody',
                           _zargon_voice),
    "buy": Action('"hero" and "item" (an armory card), between quests', None),
    "start_quest": Action('"quest": the next quest of the book, or one the party lost, between quests', None),
    "equip": Action('"hero" and "item" (gear in Backpack), between quests', None),
    "rename_hero": Action('"hero" and "name" (up to 20 letters; empty for none), between quests', None),
    "set_spell_schools": Action('"hero" and "schools": list of elemental schools (Wizard 3, Elf 1), between quests', None),
}


def run_action(state: GameState, quest: Quest, action: str, args: dict[str, Any],
               fx: dict[str, Any], from_board: bool = True, deck: dict[str, Any] | None = None,
               set_ids: list[str] | None = None) -> dict[str, Any]:
    """Run one action's handler on ``state`` (mutated in place), without the after-change checks.
    ``new_game``, ``buy``, ``equip`` and ``start_quest`` are not here (see :class:`Action`).

    ``fx`` = {"id", "ts"} for any combat animation the action writes. ``deck`` is zargon/deck's data (a
    treasure search draws from it). Returns what the action hands back besides game/state: ``{"deck": patch}``
    when a card was drawn, else ``{}``.
    """
    entry = REGISTRY.get(action)
    if entry is None or entry.run is None:
        raise Illegal(f"Unknown action {action!r}.")
    zquest = quest if action == "change_zone" else zones.active_zone_quest(quest, state.get("zone"))
    ctx = Ctx(state, zquest, args, fx, from_board, deck, set_ids=set_ids)
    entry.run(ctx)
    return ctx.out


def apply_action(state: GameState, quest: Quest, action: str, args: dict[str, Any],
                 fx: dict[str, Any], from_board: bool = True, deck: dict[str, Any] | None = None) -> dict[str, Any]:
    """:func:`run_action` plus the after-change checks (quest events, the next round, won or lost): what
    :func:`act` does to the state, for a replay without a store. Pure apart from dice."""
    out = run_action(state, quest, action, args, fx, from_board, deck)
    after_change(state, quest, fx)
    return out


async def act(store: DocStore, action: str, args: dict[str, Any], *, from_board: bool = True,
              clock: int | None = None) -> Doc:
    """Apply one action and store the new game/state. Raises Illegal when the rules say no.

    ``from_board`` keeps the player-turn checks on. Claude's tools pass False where the action is a GM
    power rather than a player move (opening a door with a Genie spell). ``clock`` fixes the fx time
    (tests); by default it is the server time.
    """
    if action not in REGISTRY:
        raise Illegal(f"Unknown action {action!r}. Known: {', '.join(REGISTRY)}.")
    if action == "new_game":
        # The board's restart: the same start as Claude's load_quest, keeping the quest in play unless the
        # call names another. Before any campaign the heroes play the starter kit and no campaign is stored.
        current = store.get("game/state")
        n = quest_number(current.data if current else None, args.get("quest"))
        doc, _, _, _ = await start_quest(store, n, "server", create_campaign=False, clock=clock)
        return doc
    if action == "start_quest":
        # The quest book between quests (issue #69): the next quest or a replay of a lost one, as Claude's
        # load_quest would start it (the campaign's heroes and kit, a new deck).
        current, campaign = store.get("game/state"), campaign_of(store.get("campaign"))
        book = (campaign or {}).get("questBook") or sets.BASE
        want = args.get("quest")
        why = camp.quest_start_refusal(campaign, current.data.get("phase") if current else "over", want,
                                       sets.quest_book_size(book), sets.quests_ready(book))
        if why:
            raise Illegal(why)
        doc, _, _, _ = await start_quest(store, cast(int, want), "server", force=False, clock=clock)
        return doc
    if action in ("buy", "equip", "rename_hero", "set_spell_schools") or (
        action == "set_talisman_mode"
        and (cur := store.get("game/state")) is not None
        and cur.data.get("phase") == "armory"
    ):
        new, _, _ = await change(store, "server", lambda d: _armory(d, action, args), clock=clock)
    else:
        def run(d: Draft) -> None:
            deck = d.read("zargon/deck")
            out = run_action(d.state, d.quest, action, args, d.fx, from_board, deck, sets.enabled(d.read("campaign")))
            if out.get("deck") and deck is not None:
                # A treasure search drew a card: zargon/deck is stored with game/state, and the board hears
                # about the deck first, so it never sees a state that has not drawn the card.
                d.write("zargon/deck", out["deck"])
        new, _, _ = await change(store, "server", run, clock=clock)
    assert new is not None                         # change() stores nothing only when asked to stop on a ruling
    return new


def _armory(d: Draft, action: str, args: dict[str, Any]) -> None:
    """Buying, equipping and renaming between quests: change the campaign, then show it in game/state."""
    if d.state.get("phase") != "armory":
        raise Illegal("The armory is open between quests only.")
    hero = str(args.get("hero"))
    if hero not in d.state["heroes"]:
        raise Illegal(f"No hero {hero!r}.")
    campaign = cast(Campaign, d.read("campaign")) or camp.new_campaign()
    if action == "rename_hero":
        line = camp.rename(campaign, hero, args.get("name"))
    elif action == "set_spell_schools":
        schools = args.get("schools")
        if not isinstance(schools, list):
            raise Illegal('set_spell_schools needs "schools": ["Fire", ...].')
        line = camp.set_spell_schools(campaign, hero, [str(s) for s in schools])
    elif action == "set_talisman_mode":
        line = camp.set_talisman_mode(campaign, hero, str(args.get("mode") or ""))
    else:
        item = str(args.get("item"))
        line = camp.buy(campaign, hero, item) if action == "buy" else camp.equip(campaign, hero, item)
    camp.apply_to_state(d.state, d.quest, campaign)
    log(d.state, line)
    d.write("campaign", campaign, "set")
