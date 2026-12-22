"""Game rules as pure functions over plain dicts (game/state and the quest map). No I/O in here.

What this package owns: every rule of the game, from one hero step to the end of a campaign. What it does not
own: storing documents, parsing what the board or Claude sends, and MCP (``hqgm.actions``, ``hqgm.changes``,
``hqgm.gm_tools``). Each module's own docstring says what it owns.

The bottom layer, imported by everything above it and importing none of it:

* ``geometry``: walls, doors, melee reach and line of sight.
* ``reveal``: what the heroes discover when they enter a room, look down a corridor or open a door.
* ``figures``: who stands where, what blocks a square, one-square step checks, ``label()``.
* ``schema``: the TypedDicts for game/state, the campaign and the quest map (type hints only).

The rules themselves:

* ``effects``: what spells, potions and Dread spells leave on a figure (just above the bottom layer).
* ``intents``: the hero actions the board (and Claude) can ask for: new game, steps, doors, attacks,
  requests. They validate against the full private quest map and raise :class:`Illegal`.
* ``turns``: turn order, ending a turn, starting a round.
* ``combat``: hero attacks and defense.
* ``movement``: where a monster can go and whom it can attack from there.
* ``ask``: a hero's question to Zargon, and the answer as a scroll.
* ``search``: resolving a hero's request (treasure, secret doors, traps, questions).
* ``traps``: springing, jumping and disarming traps, and fighting from a pit.
* ``spell_fx``: shared spell animation events, card reveals, set-in-play checks, and log ordering.
* ``dread_spells``: Malakor's Dread spells, cast by spellcasting monsters.
* ``spells``: hero elemental spells and public spell facade.
* ``abilities``: hero active, passive, and triggered abilities and cooldowns.
* ``items``: potions and usable artifacts, and handing items over.
* ``equipment``: equipment taken away until it is found (Quest 6).
* ``teleport``: doors that teleport the hero who goes through them (Quest 10).
* ``allies``: figures on the heroes' side that are not heroes (Sir Ragnar).
* ``events``: quest notes that happen by themselves.
* ``ending``: escaping by the stairs; noticing a quest is won or lost.
* ``after_change``: what runs after every change, whoever made it.
* ``zargon_views``: read-only GM views (``situation``, ``monster_options``, ``next_step``).
* ``gm_adjust``: GM rulings, ``narrate``, ``trigger_event``, and ``place_monster``.
* ``zargon``: Malakor's turn execution (``zargon_turn``, ``TurnInPlay``) and GM facade.
* ``tactics``: the built-in Zargon: how the monsters play a turn without Claude.
* ``brief``: what Claude is told when he speaks as Zargon, and what his answer may do.
* ``campaign``: what carries from one quest to the next, and the armory.
* ``options``: what the players may do right now, for the board to draw.
* ``zones``: multi-floor / multi-zone quest projections, state snapshots, and whole-party transitions.

The functions mutate the ``state`` dict they are given. Callers pass a deep copy and store the result
(``hqgm.changes`` does that).
"""


# The schemaVersion new documents are born with. Bump one together with a new step in hqgm/migrations.py
# (tests/test_migrations.py checks they match).
STATE_SCHEMA = 5       # game/state
CAMPAIGN_SCHEMA = 2    # campaign


def fx_rev(fx: dict) -> int:
    """The game/state rev a write will get, from its fx id: ``s12`` (an intent, hqgm.actions) or ``z12`` (a
    Zargon tool, hqgm.gm_tools). Card reveals and scrolls use it for their own ids (``r12``)."""
    return int(str(fx["id"]).lstrip("sz") or 0)


class Illegal(Exception):
    """An action the rules do not allow. The message is shown to the player or to Claude as is."""
