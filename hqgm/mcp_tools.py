"""MCP server: the tools Claude (Zargon) uses to run the game.

The checked tools (get_situation, zargon_turn, narrate, gm_adjust, cast_spell, end_quest, ...) are thin wrappers
over hqgm.gm_tools and hqgm.actions: the server enforces the rules and rolls every die. get_doc / write_doc /
list_docs stay for the rare repair no checked tool covers; a game/state merge still goes the one write path
(hqgm.changes). The artifact-era deck tools draw_treasure and reset_deck are gone (issue #124): a search draws and
applies its card in one change (resolve_request), and load_quest shuffles the deck a quest starts with.
See docs/DESIGN.md section 6 for the tools, and docs/ZARGON_PROJECT_INSTRUCTIONS.md for how Claude is told to use
them.

The tools are served over Streamable HTTP at http://127.0.0.1:8765/mcp by hqgm.server.
Claude Desktop reaches them through a stdio relay (hqgm.relay; see config/claude_desktop_config.example.json).
This module owns the tool definitions and INSTRUCTIONS; it holds no rules of its own.

Python MCP SDK note: this targets mcp 2.x, where FastMCP was renamed MCPServer
(``from mcp.server.mcpserver import MCPServer``).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Literal

from mcp.server.mcpserver import MCPServer

from . import __version__, actions, dice, roster
from . import gm_tools as zg
from .changes import Draft, change, commit
from .rules import Illegal
from .store import DocStore, VersionConflict, deep_merge

# What every MCP client is told when it connects (the relay passes the same text on). Kept to a few lines on
# purpose: the procedures live in one place, docs/ZARGON_PROJECT_INSTRUCTIONS.md (pasted into the claude.ai
# Project), and each tool's own description says how to call it. tests/test_mcp.py checks that the project
# instructions name every tool and no tool that is gone (issue #78).
INSTRUCTIONS = """You are Zargon, the game master for a tabletop dungeon crawler (Untitled Dungeon Crawler v1.4)
running on this local server. The players play on a web board served by the same process: the server checks their
moves and rolls their dice (1d20 + Accuracy vs. Evasion, Xd6 - Armor). These tools let you run everything else.

- "go" (ZT and resolve mean the same): call get_situation, then do what its "next" says: resolve, zargon_turn,
  end_quest (with next.outcome and your epilogue), or wait (say why in one line).
- Prefer the checked tools (zargon_turn, narrate, gm_adjust, cast_spell and the rest) over raw get_doc /
  write_doc: the server enforces the rules. Never roll dice yourself: use roll_dice.
- Never reveal unrevealed parts of the quest map, the quest notes or the treasure deck.

The full procedures (turns, requests, spells, the campaign, quest events, traps) are in the claude.ai Project
instructions (docs/ZARGON_PROJECT_INSTRUCTIONS.md in the repo). Each tool's description says how to call it.
"""


# place_monster's description. The types come from data/monsters.json when the server is built, so a new monster
# type (an expansion's) is listed without touching this text (issue #122: the hand list had missed dread_sorcerer).
PLACE_MONSTER = """Put a monster on the board (wandering monster, summons) with its card stats. ``type`` is one of
{types}. ``at`` = [x, y], a free square. The id is wm1, wm2, ... unless you give one. It attacks on Zargon's turn
like any other monster. Wandering monsters from a treasure search come from resolve_request, which also makes them
attack at once.
``expect_rev``: optional, the ``rev`` from your last get_situation. The call is refused, with nothing applied, if
the game changed since: use it to call again after an error that says the call MAY have been applied, so it never
happens twice."""


def _now_ms() -> int:
    return int(time.time() * 1000)


def _fill_now(value: Any, now: int) -> Any:
    """Replace every "$now" string in a JSON value with ``now`` (epoch ms)."""
    if value == "$now":
        return now
    if isinstance(value, dict):
        return {k: _fill_now(v, now) for k, v in value.items()}
    if isinstance(value, list):
        return [_fill_now(v, now) for v in value]
    return value


def _raw_merge(data: dict[str, Any]) -> Any:
    """The change a raw write_doc merge makes to game/state. It goes the one write path like every other change
    (hqgm.changes): rev and by are stamped, and the after-change checks run, so the next round starts once
    zargonDone is set and no defense waits, a quest note whose moment came plays, and a won or lost quest is
    noticed (issue #73)."""
    def run(d: Draft) -> None:
        deep_merge(d.state, data)                              # type: ignore[arg-type]
    return run


def build_mcp(store: DocStore, cards_path: Path) -> MCPServer:
    """Create the MCP server bound to ``store``."""
    mcp = MCPServer(name="heroquest", title="HeroQuest Table", instructions=INSTRUCTIONS, version=__version__)
    cards = json.loads(cards_path.read_text(encoding="utf-8"))

    @mcp.tool()
    def get_doc(path: str) -> dict[str, Any]:
        """Read one document, for example "game/state", "zargon/quest1" or "zargon/deck".

        Returns {exists, version, data}. Pass the version to write_doc as if_version.
        """
        doc = store.get(path)
        if not doc:
            return {"path": path, "exists": False, "version": 0, "data": None}
        return doc.to_wire(path)

    @mcp.tool()
    async def write_doc(path: str, data: dict[str, Any], op: Literal["merge", "set"] = "merge",
                        if_version: int | None = None) -> dict[str, Any]:
        """Write one document. op="merge" deep-merges (arrays replace, {"__delete__": true} deletes a key);
        op="set" replaces the whole document.

        Pass if_version from your last get_doc. On a conflict you get ok=false with the current version:
        read again and resend. For game/state the server bumps rev and sets by="zargon" itself.
        String values "$now" become the server time in epoch ms.
        """
        data = _fill_now(data, _now_ms())
        try:
            current = store.get(path)
            if path == "game/state" and op == "merge" and current is not None:
                new, _, _ = await change(store, "zargon", _raw_merge(data), if_version=if_version)
                assert new is not None
                doc = new
            elif path == "game/state":
                # Replacing the whole state (or writing the first one) is a repair or a restore, not a move in
                # the game, and the document may not be a whole game yet: stored stamped, without the
                # after-change checks, which run on the next change.
                if if_version is not None and if_version != (current.version if current else 0):
                    raise VersionConflict(path, if_version, current.version if current else 0)
                base = current
                if op == "merge":
                    data = {**(current.data if current else {}), **data}   # no state yet: nothing to merge into
                doc = await commit(store, base, data, "zargon")           # type: ignore[arg-type]
            elif op == "set":
                doc = await store.set(path, data, if_version)
            else:
                doc = await store.merge(path, data, if_version)
        except VersionConflict as e:
            return {"ok": False, "error": "version_conflict", "message": str(e), "version": e.actual}
        except Illegal as e:
            return {"ok": False, "error": "illegal", "message": str(e)}
        out = {"ok": True, "path": path, "version": doc.version}
        if path == "game/state":
            out["rev"] = doc.data.get("rev")
        return out

    @mcp.tool()
    def list_docs() -> dict[str, Any]:
        """List every stored document path with its version."""
        return {"docs": [{"path": p, "version": v} for p, v in store.versions().items()]}

    @mcp.tool()
    def roll_dice(d20: int = 0, d6: int = 0, combat: int = 0, red: int = 0) -> dict[str, Any]:
        """Roll dice on the server. d20 = number of 20-sided hit dice, d6 = number of 6-sided damage/check dice.
        Legacy combat/red parameters are also accepted for backward compatibility.
        """
        d20s = [dice.roll_d20() for _ in range(max(0, d20))]
        d6s = dice.roll_d6(max(0, d6))
        faces = dice.roll_combat(combat) if combat else []
        reds = dice.roll_red(red) if red else []
        out: dict[str, Any] = {"d20": d20s, "d6": d6s, "d6Total": sum(d6s)}
        if combat or red or (not d20 and not d6):
            out.update({"combat": faces, **dice.tally(faces), "red": reds, "redTotal": sum(reds)})
        return out

    @mcp.tool()
    async def open_door(key: str) -> dict[str, Any]:
        """Open a door as Zargon (Genie spell, a ruling) and reveal what lies beyond, exactly like a hero
        opening it on the board: both rooms show their furniture and monsters, and the active hero looks
        through. ``key`` is the door's edge key from zargon/questN.doors, for example "H:3:18".

        Do not open doors by writing game/state.doors yourself: that skips the reveal.
        Returns the new game/state version and the monsters revealed.
        """
        current = store.get("game/state")
        before = set((current.data.get("seenM") or []) if current else [])
        try:
            doc = await actions.act(store, "open_door", {"key": key}, from_board=False)
        except Illegal as e:
            return {"ok": False, "error": "illegal", "message": str(e)}
        revealed = [m for m in doc.data.get("monsters", {}).values() if m["id"] not in before]
        return {"ok": True, "version": doc.version, "rev": doc.data.get("rev"),
                "revealed": [{"id": m["id"], "t": m["t"], "x": m["x"], "y": m["y"]} for m in revealed]}

    # ----- Zargon tools v2 (M5): checked actions instead of raw document writes -----

    @mcp.tool()
    async def get_situation() -> dict[str, Any]:
        """Start every "go" (and ZT, resolve) here. ``next`` says what to do now: {"do": "resolve" (an open
        request), "zargon_turn" (Zargon's phase, monsters not moved yet), "end_quest" (won or lost, with
        "outcome": the quest file's goal is done and every hero is home, or every hero fell) or "wait", "why": a
        few words for the players}. Also a compact picture of the game: round, phase, each hero
        (position, HP, Evasion, Armor, buffs, items), each monster on the board (stats, stagger/chill status,
        and which heroes it can attack this turn, from which square, in how many steps), open requests (with the
        quest note in the searcher's room, private to you). ``summary`` is the same as plain text.
        """
        return await zg.get_situation(store)

    @mcp.tool()
    async def monster_options(monster: str) -> dict[str, Any]:
        """Every square one monster can reach this turn ([x, y, steps]), the heroes it can attack and from
        where, and doorways it could hold. Use it when get_situation's canAttack is not enough to decide.
        """
        return await zg.monster_options(store, monster)

    @mcp.tool()
    async def zargon_turn(actions: list[dict[str, Any]], narration: str = "",
                          expect_rev: int | None = None) -> dict[str, Any]:
        """Play Zargon's whole turn in one call. Each monster has 2 Actions (max 1 Attack per turn; staggered
        monsters have 1 Action): Move+Attack ({"monster": "or2", "to": [8, 9], "attack": "elf"}), Attack+Move
        ({"monster": "or2", "attack": "elf", "afterTo": [6, 9]}), double-Move ({"monster": "go1", "to": [x, y]}
        up to 2x Movement), or Move+Cast ({"monster": "dw1", "to": [5, 5], "cast": {"spell": "Fear", "target": "elf"}}).
        Monsters you leave out do nothing. Later monsters move around the new positions of earlier ones.

        The server checks every move and attack, resolves 1d20 + Accuracy vs. Evasion and Xd6 - Armor immediately
        (defense is passive), writes your ``narration`` and the results to the log, and advances the round. If any
        action is illegal nothing is applied and the message says which one and why.
        ``expect_rev``: optional, the ``rev`` from your last get_situation.
        """
        return await zg.zargon_turn(store, actions, narration, expect_rev)

    @mcp.tool()
    async def narrate(text: str = "", note: dict[str, Any] | None = None,
                      card: dict[str, Any] | None = None, expect_rev: int | None = None) -> dict[str, Any]:
        """Tell the table something. ``text`` goes in the log in Zargon's voice. ``note`` shows a parchment
        scroll: {"title", "text", "gold"?, "hero"?}. ``card`` flips a card up big: {"card": exact name,
        "deck"?, "hero"?, "caption"?} (use for spells cast, potions drunk, items gained). Ids and times are
        filled in for you.
        ``expect_rev``: optional, the ``rev`` from your last get_situation. The call is refused, with nothing
        applied, if the game changed since: use it to call again after an error that says the call MAY have
        been applied, so it never happens twice.
        """
        return await zg.narrate(store, cards, text, note, card, expect_rev)

    @mcp.tool()
    async def gm_adjust(patch: dict[str, Any], reason: str, expect_rev: int | None = None) -> dict[str, Any]:
        """Apply a ruling the other tools do not cover, with a reason the players see in the log.
        patch keys: "heroes" {id: {x, y, hp, maxHp, movement, accuracy, power, evasion, armor, gold, alive,
        slots, talismanMode, spellSchools}}, "monsters" {id: {x, y, hp, maxHp, movement, accuracy, power,
        evasion, armor, name, skipRound, actionsPenalty, movePenalty} or {"__delete__": true}}, and top-level
        won, items, itemsUsed, notesTaken, requests, doors. HP 0 fells a hero (above 0 revives); a monster at
        0 HP is removed. Use null to clear an optional field.
        ``expect_rev``: optional, the ``rev`` from your last get_situation.
        """
        return await zg.gm_adjust(store, patch, reason, expect_rev)

    @mcp.tool(description=PLACE_MONSTER.format(types=", ".join(roster.monster_types())))
    async def place_monster(type: str, at: list[int], name: str | None = None,
                            monster_id: str | None = None, expect_rev: int | None = None) -> dict[str, Any]:
        # The description is PLACE_MONSTER, with the monster types of data/monsters.json (issue #122).
        return await zg.place_monster(store, type, at, name, monster_id, expect_rev)

    # ----- M6: searches, spells, items -----

    @mcp.tool()
    async def resolve_request(index: int | None = None, ruling: str | None = None,
                              expect_rev: int | None = None) -> dict[str, Any]:
        """Resolve an open request from get_situation (the first one, or ``index``). Treasure: applies the
        quest note in that room, or draws from the Treasure deck and applies the card (gold, potion to items,
        Hazard! costs 1 Body and ends the turn, Wandering Monster appears next to the searcher and attacks at
        once). Secret doors: checks the quest data and shows the result. Traps: every trap in the room or in
        sight is shown on the board (found, not sprung); the players then jump or disarm it on the board. A
        question ("other"): clears
        it and logs ``ruling``. ``ruling`` also replaces the scroll text, in your own words. Returns what
        happened so you can narrate.
        ``expect_rev``: optional, the ``rev`` from your last get_situation. The call is refused, with nothing
        applied, if the game changed since: use it to call again after an error that says the call MAY have
        been applied, so it never happens twice.
        """
        return await zg.resolve_request(store, index, ruling, expect_rev)

    @mcp.tool()
    async def cast_spell(caster: str, spell: str, target: str | None = None, door: str | None = None,
                         at_death: bool = False, direction: str | None = None,
                         adjacent_casters: int = 0, item: str | None = None,
                         expect_rev: int | None = None) -> dict[str, Any]:
        """Cast a spell with its card's effect, checked and rolled by the server.
        Hero spell: caster = "wizard" or "elf" on their turn; target = a hero or monster id; Genie opens a
        door with ``door`` = its key instead. ``at_death``: a healing spell at the moment a hero falls
        (their own, or the Wizard's Water of Healing for 1 Mind), even on Zargon's turn.
        Dread spell: caster = a monster id, on Zargon's turn before zargon_turn (that monster may still move
        but not attack). ``direction`` for Lightning Bolt (N, S, E, W, NE, NW, SE, SW); ``adjacent_casters``
        for Channel Dread; ``item`` = "sword" or "helmet" for Rust. To move first and then cast, put
        "cast": {"spell", "target", ...} in that monster's zargon_turn action instead of "attack".
        Escape needs the quest's escapeTo square; Summon Specters needs a ruling (no stat card yet).
        Players usually cast hero spells themselves from the board's spell picker.
        ``expect_rev``: optional, the ``rev`` from your last get_situation. The call is refused, with nothing
        applied, if the game changed since: use it to call again after an error that says the call MAY have
        been applied, so it never happens twice.
        """
        return await zg.cast_spell(store, caster, spell, target, door, at_death, direction, adjacent_casters, item,
                                   expect_rev)

    @mcp.tool()
    async def use_item(hero: str, item: str, target: str | None = None,
                       expect_rev: int | None = None) -> dict[str, Any]:
        """Use a potion or artifact a hero carries (the board has Use buttons too). target: a monster for Holy
        Water or the Rod of Telekinesis, a fallen hero for Elixir of Life. A Potion of Healing works at the
        moment of death. Potion of Battle: only right after the hero's attack roll (the board offers it).
        Venom Antidote heals poison damage only: record it in the hero's poisonDamage with gm_adjust.
        ``expect_rev``: optional, the ``rev`` from your last get_situation. The call is refused, with nothing
        applied, if the game changed since: use it to call again after an error that says the call MAY have
        been applied, so it never happens twice.
        """
        return await zg.use_item(store, hero, item, target, expect_rev)

    @mcp.tool()
    async def trigger_event(letter: str, escort: str | None = None, expect_rev: int | None = None) -> dict[str, Any]:
        """Play a quest note's effects now (a note of kind "event", or any note with a "do" list; get_doc
        zargon/questN shows them). Notes with a "when" play by themselves after the action that makes them true
        (a door opened, a room revealed or entered, monsters killed): use this for notes without one, or to play
        a moment the server could not see. Quest 2's X now plays by itself when Sir Ragnar's cell is revealed:
        every room, monster and door appears, all doors open, and Sir Ragnar goes on the board moved by
        ``escort`` (default: the hero whose turn it is). Returns each effect's result (revealed, ally, ...).
        ``expect_rev``: optional, the ``rev`` from your last get_situation. The call is refused, with nothing
        applied, if the game changed since: use it to call again after an error that says the call MAY have
        been applied, so it never happens twice.
        """
        return await zg.trigger_event(store, letter, escort, expect_rev)

    # ----- M7: campaign -----

    @mcp.tool()
    async def end_quest(outcome: str, reward_each: int = 0, give: dict[str, str | None] | None = None,
                        epilogue: str = "", expect_rev: int | None = None) -> dict[str, Any]:
        """End the current quest and open the armory. ``outcome``: "won" (goal done and all living heroes back
        on the stairway), "abandoned" (they went back early) or "failed" (all heroes died). The quest file's
        reward and bounty are paid by themselves to the surviving heroes (see ``rewards`` in the result, also
        logged on the board): a reward "when won" needs outcome "won". ``reward_each``: extra gold per surviving
        hero on top of that, only for a ruling of your own (normally 0). ``give``: for each dead hero, the living hero in
        the same room who picks up their weapons, armor, gold and treasure, e.g. {"elf": "dwarf"}; a dead hero
        left out is robbed by the monsters (stolen artifacts come back as treasure early in the next quest:
        see lostArtifacts). Gold, items and kit are saved to the campaign; Body, Mind and spells are restored.
        ``epilogue``: two to four sentences closing the story, as Mentor (he opens every quest; the Quest Book has no
        ending text), read in the storyteller's voice and shown on the ending scroll with the rewards and the fallen;
        please write one.
        ``expect_rev``: optional, the ``rev`` from your last get_situation. The call is refused, with nothing
        applied, if the game changed since: use it to call again after an error that says the call MAY have
        been applied, so it never happens twice.
        """
        return await zg.end_quest(store, outcome, reward_each, give, epilogue, expect_rev)

    @mcp.tool()
    async def load_quest(quest: int, force: bool = False) -> dict[str, Any]:
        """Start quest N (data/quests/questN.json) with the campaign heroes, after end_quest. A new Treasure deck
        is shuffled without the potions the heroes carry. ``force`` throws away a quest in progress.
        """
        return await zg.load_quest(store, quest, force)

    @mcp.tool()
    async def get_campaign() -> dict[str, Any]:
        """The campaign: each hero's gold, weapons, armor and items, completed quests, stolen artifacts to
        bring back, and the quest history."""
        return await zg.get_campaign(store)

    @mcp.tool()
    def lookup_card(name: str) -> dict[str, Any]:
        """Find card text by name in every deck (treasure, spells, abilities, dreadSpells, armory, artifacts).
        Matching ignores case. Returns every match with its deck.
        """
        key = name.lower().strip()
        hits = [dict(card, deck=deck) for deck, items in cards.items() if isinstance(items, list)
                for card in items if card.get("name", "").lower() == key]
        return {"matches": hits}

    return mcp
