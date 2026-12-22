"""The shape of game/state, the campaign and the quest map, as TypedDicts (issues #10, #74).

These are type hints only: at run time every record is still the plain dict that goes to JSON, the saves and
the board, with the field names from the reference doc. The point is that mypy (and an editor) knows the
keys, so ``state["zargonDnoe"]`` or ``hero["maxbody"]`` is an error before it is a bug. DESIGN.md section 4.1
describes the same documents in prose.

``total=False``: most keys are optional (added by later milestones, or only present in some phases), which
matches how the code reads them (``state.get("traps") or {}``). A field added to a document goes here too,
with a migration step if old saves need it (hqgm/migrations.py).

The quest map (zargon/questN, :class:`Quest`) is read-only data from data/quests/questN.json: the types say
what the rules may read from it; hqgm.quests checks a quest file against the same fields, with readable
messages, and DESIGN.md section 4.2 describes them. A new quest field goes in both places.

What it does not own: the deck, and the fields of each quest event effect (hqgm.rules.events).
"""

from __future__ import annotations

from typing import Any, TypedDict

# A lasting effect on a figure (hqgm.rules.effects): {"kind", "src", ...}. Each kind adds its own fields
# (``n`` extra dice, ``mult``, ``breakNoLos``, the round it began), so it stays an open dict.
Effect = dict[str, Any]


class EquipmentSlots(TypedDict, total=False):
    """The 4 active equipment slots (GDD section 5). 2-Hand mainHand occupies offHand."""
    mainHand: str | None
    offHand: str | None
    body: str | None
    accessory: str | None


class Hero(TypedDict, total=False):
    x: int
    y: int
    # GDD v1.4 core attributes & state:
    hp: int
    maxHp: int
    movement: int
    accuracy: int
    power: int
    evasion: int
    armor: int
    slots: EquipmentSlots
    backpack: list[str]
    cooldowns: dict[str, int]        # spell or ability name -> turns remaining
    spellSchools: list[str]          # chosen elemental schools for this quest
    abilities: list[str]             # hero ability names
    talismanMode: str                # "accuracy" | "power" when Arcane Talisman is equipped
    thrownWeapons: list[str]         # thrown weapons awaiting out-of-LoS auto-recovery
    # Legacy HeroQuest fields (retained temporarily during Phases 1-4 migration):
    body: int
    maxBody: int
    mind: int
    maxMind: int              # retained for recorded golden states / legacy saves
    attack: int
    defend: int
    gold: int
    alive: bool
    name: str | None          # the players' name for the hero (issue #98), from the campaign; absent: the type
    weapon: str | None        # the weapon in use
    weapons: list[str]        # every weapon carried
    diagonal: bool            # a long weapon attacks diagonally
    effects: list[Effect]
    poisonDamage: int         # Body lost to poison
    carrying: str             # a chest carried off (Quest 4)
    mineGold: int             # Quest 10's gold from the mine: no attacking or defending while carried; worth nothing
    titles: list[str]         # from the campaign, for display (Quest 14: "Champion")
    escaped: bool             # left by the stairs in an escape quest (hqgm.rules.ending): not alive, but survives
    taken: dict[str, Any]     # equipment taken until found (Quest 6, hqgm.rules.equipment): the kit, put back on collecting


class Monster(TypedDict, total=False):
    id: str
    t: str                    # monster type (data/monsters.json)
    x: int
    y: int
    name: str | None          # a named monster (Verag)
    # GDD v1.4 core attributes & state:
    hp: int
    maxHp: int
    movement: int
    accuracy: int
    power: int
    evasion: int
    armor: int
    actionsPenalty: int       # reduced actions next GM turn (Tempest, Shield Bash)
    movePenalty: int          # reduced movement next GM turn (Frost Dart)
    # Legacy HeroQuest fields (retained temporarily during Phases 1-4 migration):
    body: int
    maxBody: int
    attack: int
    defend: int
    move: int
    mind: int
    effects: list[Effect]
    skipRound: int | None     # misses its turn in this round (Tempest, Rod of Telekinesis)
    castRound: int | None     # cast a Dread spell this round, so it may not attack
    # Quest monster fields (hqgm/rules/events.py and the quest file, issue #6):
    statue: str               # "asleep": cannot act or be harmed; "awake": cannot be harmed until it acts
    immune: list[str]         # spell schools ("Fire"), or "spells" / "weapons"
    harmedOnlyBy: str         # the one weapon that can harm it ("Spirit Blade"); every spell is blocked
    spells: dict[str, int]    # the Dread spells it knows, and how often each may be cast this quest
    titled: bool              # its name is a title, said with "the" (the Witch Lord, but Balur)


class Ally(TypedDict, total=False):
    """A figure on the heroes' side that is not a hero (Quest 2's Sir Ragnar, hqgm.rules.allies)."""
    id: str
    name: str
    x: int
    y: int
    hp: int
    maxHp: int
    movement: int
    evasion: int
    armor: int
    body: int
    maxBody: int
    defend: int
    moveDice: int
    escort: str | None        # the hero who moves him after their own turn
    alive: bool
    safe: bool                # reached the stairway
    color: str                # the board token, from the quest file (issue #6)
    init: str
    effects: list[Effect]


class Turn(TypedDict, total=False):
    """The active hero's turn (hqgm.rules.turns.fresh_turn)."""
    hero: str
    # GDD v1.4 2-action economy:
    actionsLeft: int          # starts at 2 each turn
    freeAttacks: int          # bonus free attacks (Heroic Brew, Cleave)
    freeSteps: int            # free movement squares remaining (Nimble Step)
    movedThisTurn: bool       # False until hero moves (used by Wizard Arcane Focus)
    usedTriggered: list[str]  # 0-turn triggered abilities already used this turn ("Cleave", "Nimble Step")
    # Shared & legacy turn fields:
    moveRoll: int | None
    moveLeft: int
    moved: bool
    actionDone: bool
    teleported: bool          # went through a teleporting door this turn (Quest 10: one per turn)
    doorStep: bool            # old saves only (before 12 Dec 2026): acted first, the move stopped beside an open door
    sx: int                   # where the move started, for undo
    sy: int
    noUndo: bool
    moveActionSpent: bool     # True when start_move spent 1 Action (refunded on undo_move)
    moveEffects: list[Effect] # movement buffs consumed on start_move / step(last=True), restored on undo_move
    freeStepsRoll: int        # Nimble Step freeSteps count at start of free-step move, for undo_move
    hadMovedBefore: bool      # movedThisTurn prior to this move, restored on undo_move
    twiceUsed: bool           # the second attack a weapon gives has been made this turn
    spellsCast: list[str]
    leaveBlock: str           # "x,y" of the fallen rubble the hero stands on: must step off
    allyRoll: int | None      # the escort rolled for their ally
    allyLeft: int
    allyLeaveBlock: str       # the same for the escorted ally
    watched: list[str]        # self-dropping blocks this move stepped onto, for undo (Quest 12); server only


class Trap(TypedDict, total=False):
    """A trap the heroes know about (game/state.traps["x,y"], hqgm.rules.traps)."""
    x: int
    y: int
    kind: str                 # pit, spear, block, chest
    sprung: bool
    furniture: str


class BoardLayoutDict(TypedDict, total=False):
    """Data-driven board geometry (hqgm.board.BoardLayout). Omitted on classic 26x19 quests."""
    width: int
    height: int
    theme: str                # "dungeon" (default), "cavern", "crypt", "outdoor", ...
    rooms: dict[str, list[list[int]]]   # room id -> list of inclusive [x1, y1, x2, y2] rects
    walls: list[str]          # explicit internal wall edge keys ("V:x:y" / "H:x:y")
    openEdges: list[str]      # doorless archway edge keys ("V:x:y" / "H:x:y")
    void: list[str]           # non-playable "x,y" squares outside the map silhouette
    partial: bool             # true on browser projections with fog-of-war secrecy


class ZoneTransition(TypedDict, total=False):
    """A link from a square in one zone to landing squares in another zone (stairs, portal, gate)."""
    id: str
    x: int
    y: int
    toZone: str
    to: list[list[int]]       # landing [[x, y], ...] in party order in the target zone
    label: str                # button/tooltip text (e.g. "Descend to the Crypt")
    kind: str                 # "stairs" | "portal" | "gate"


class QuestZone(TypedDict, total=False):
    """One floor/zone of a multi-zone quest (hqgm.rules.zones)."""
    name: str
    layout: BoardLayoutDict
    stairs: dict[str, int]
    start: list[list[int]]
    rock: list[str]
    letters: dict[str, list[int]]
    doors: list[Door]
    secretDoors: list[Door]
    blocked: list[Blocked]
    furniture: list[QuestFurniture]
    monsters: list[QuestMonster]
    traps: list[QuestTrap]
    notes: dict[str, Note]
    escapeTo: list[int]
    teleport: dict[str, list[int]]
    transitions: list[ZoneTransition]


class PublicBoard(TypedDict, total=False):
    """The public part of the quest map (hqgm.rules.intents.public_board)."""
    quest: int
    name: str
    goal: str
    parchment: str
    stairs: dict[str, int]
    stairsHidden: bool        # Quests 6 and 9: not seen yet, so not sent to the browser (hqgm.rules.reveal)
    teleport: bool            # Quest 10: every door teleports (hqgm.rules.teleport); the squares stay private
    rock: list[str]
    layout: BoardLayoutDict   # custom board layout when not using the classic 26x19 preset
    zone: str                 # active zone id in a multi-zone quest
    zoneName: str             # display name of the active zone
    transitions: list[ZoneTransition]   # visible transitions in the active zone


# Any figure: effects (hqgm.rules.effects) work on all three.
Figure = Hero | Monster | Ally


class GameState(TypedDict, total=False):
    """The game/state document."""
    schemaVersion: int
    quest: int
    zone: str                 # active zone id in a multi-zone quest (absent on single-zone quests)
    zones: dict[str, dict[str, Any]]   # server-only snapshots of inactive zones (stripped by browser_view)
    board: PublicBoard
    mine: dict[str, Any]      # Quest 10: {"room", "gold"} once a hero has entered the mine room (events "mine")
    round: int
    phase: str                # heroes, zargon, armory, over
    order: list[str]          # hero ids in turn order
    active: str | None
    turn: Turn                # null outside the heroes phase; read only on a hero's turn
    heroes: dict[str, Hero]
    monsters: dict[str, Monster]
    allies: dict[str, Ally]
    doors: dict[str, str]     # door key -> "open" | "closed"
    secretFound: list[str]    # door keys of the secret doors found (also in doors): drawn as stone doors
    furniture: dict[str, dict[str, Any]]
    furnitureGone: list[str]
    furnitureMoved: dict[str, dict[str, int]]   # furniture id -> {x, y}: a quest event slid it (Quest 5's throne)
    blocked: dict[str, dict[str, Any]]
    rooms: dict[str, bool]
    seenCells: list[str]
    seenM: list[str]
    dead: list[str]
    ending: dict[str, Any]     # {"give": {fallen hero: survivor or None}}: the players ended the quest (rules.ending)
    questOver: dict[str, str]  # {"outcome": "won" | "failed", "why"} while the quest can be ended (rules.ending)
    dying: list[str]          # heroes at the moment of death (effects.fall): saved, or let fall (let_fall)
    killedBy: dict[str, str]  # monster id -> the hero who destroyed it (a prize for the killer)
    killedType: dict[str, str]  # monster id -> its type, for those in killedBy (a bounty by type, Quest 11)
    pending: list[dict[str, Any]]    # defenses waiting to be rolled
    # Requests for Zargon. A question (kind "other", rules.ask) has its words in "text", and "unanswered" once Claude
    # could not be reached.
    requests: list[dict[str, Any]]
    searched: dict[str, list[str]]   # room letter -> heroes who have searched it for treasure (p.15: once each)
    items: dict[str, list[str]]      # hero id -> items carried
    itemsUsed: dict[str, list[str]]
    lostItems: dict[str, list[str]]  # destroyed for good (Rust, thrown)
    spellsUsed: dict[str, list[str]]
    dreadUsed: dict[str, list[str]]
    traps: dict[str, Trap]
    trapsGone: list[str]
    looseCeiling: list[str]          # "x,y" of loose-ceiling squares a hero has stepped onto (Quest 13): the board
                                     # marks them; they still roll on every step and never block
    trapWatch: dict[str, list[str]]  # "x,y" of a self-dropping block -> heroes who have passed it (Quest 12);
                                     # server only: hqgm.server.browser_view strips it, it would show the trap
    trapsDisarmed: list[str]
    notesTaken: list[str]
    reveal: dict[str, Any] | None    # the card being shown
    note: dict[str, Any] | None      # the parchment scroll being shown
    speech: dict[str, Any] | None    # Zargon's last spoken line {id, text, ts}; boards with voice on say it once
    fx: dict[str, Any] | None        # combat animation events
    dice: dict[str, Any] | None
    log: list[dict[str, Any]]
    rev: int
    by: str
    zargonDone: bool
    autoZargon: bool          # Settings: "The table" plays Zargon: the server plays the monsters (hqgm.auto_zargon);
                              # carried from quest to quest (hqgm.changes.start_quest). Absent: off
    zargonVoice: str          # who speaks for him then: a key of hqgm.mind.MODELS ("opus"), or "" for nobody; carried too
    won: bool
    questItems: list[str]     # names of quest items handed out (Quest 7's flask); what they do stays in the quest
    equipmentRoom: str        # the room where the taken equipment was found (Quest 6, hqgm.rules.equipment)


class ZargonMemory(TypedDict, total=False):
    """``zargon/memory``: what Zargon remembers, for the whole campaign (hqgm.rules.brief). Never sent to a browser."""
    notes: list[str]          # oldest first; he adds and drops them himself
    lines: list[str]          # the last things he said, so he does not repeat himself
    grudge: str | None        # the hero he wanted hurt most last turn
    calls: int                # answers from Claude so far, and what they cost in dollars
    cost: float


class CampaignHero(TypedDict, total=False):
    name: str | None          # the players' name for the hero (issue #98; rules.campaign.name_refusal), or None
    gold: int
    # GDD v1.4 inventory & loadouts:
    slots: EquipmentSlots
    backpack: list[str]
    talismanMode: str         # "accuracy" | "power"
    spellSchools: list[str]
    # Legacy HeroQuest fields (retained temporarily during Phases 1-2 migration):
    items: list[str]
    weapons: list[str]
    weapon: str | None
    armor: list[str]
    titles: list[str]         # earned in a quest (Quest 14: "Champion"); a new character starts without


class Campaign(TypedDict, total=False):
    """The campaign document (hqgm.rules.campaign)."""
    schemaVersion: int
    questBook: str            # the set whose quest book is played (hqgm.sets; issue #66)
    heroSets: list[str]       # the sets the party may come from
    party: list[str]
    heroes: dict[str, CampaignHero]
    completed: list[int]
    lostArtifacts: list[str]
    history: list[dict[str, Any]]


# ----- the quest map (zargon/questN; issue #74) -----

# One effect in a quest note's (or quest item's) ``do`` list: {"do": "scroll", "title", "text"},
# {"do": "addAlly", "ally": {...}}, ... Each effect has its own fields (hqgm.rules.events.EFFECTS), so it
# stays an open dict, like Effect above.
QuestEffect = dict[str, Any]


class Door(TypedDict, total=False):
    """A door or secret door on the quest map: the edge ``key`` "d:x:y" (hqgm.board.edge_key)."""
    key: str
    d: str                    # "V" or "H"
    x: int
    y: int
    false: bool               # a false door: it never opens (Quest 12)
    search: bool              # a secret door: False when no search finds it, only a note's revealSecretDoor


class QuestFurniture(TypedDict, total=False):
    id: str
    t: str                    # chest, table, bookcase, ... (hqgm.quests.FURNITURE)
    x: int
    y: int
    w: int                    # default 1
    h: int                    # default 1
    note: str                 # the letter of the note about this piece


class Blocked(TypedDict, total=False):
    """A blocked square (a rubble tile)."""
    id: str
    x: int
    y: int


class QuestMonster(TypedDict, total=False):
    """A monster as the quest places it: inherits data/monsters.json defaults unless overridden here."""
    id: str
    t: str                    # monster type (data/monsters.json)
    x: int
    y: int
    name: str                 # a named character (Verag, Sir Ragnar's jailer)
    # Optional GDD v1.4 stat overrides (absent = inherit from data/monsters.json):
    hp: int
    maxHp: int
    movement: int
    accuracy: int
    power: int
    evasion: int
    armor: int
    # Legacy HeroQuest stat overrides (if present on old saves):
    body: int
    maxBody: int              # only for a wounded monster that cast Escape: its full Body (body is what is left)
    attack: int
    defend: int
    move: int
    mind: int
    spells: dict[str, int]    # Dread spells it knows and how often
    statue: str               # "asleep" or "awake" (Quests 5, 11)
    immune: list[str]         # spell schools, or "spells" / "weapons"
    harmedOnlyBy: str         # the one weapon that harms it
    titled: bool              # its name is a title, said with "the" (the Witch Lord, but Balur)


class QuestTrap(TypedDict, total=False):
    """A hidden trap: pit, spear or block on a square, or a chest trap on a note's furniture."""
    x: int
    y: int
    kind: str
    note: str
    auto: bool                # a falling block that drops by itself once every hero has passed it (Quest 12)


class NoteTrap(TypedDict, total=False):
    """A trapped chest (a treasure note's ``trap``)."""
    damage: int
    poison: bool
    text: str
    do: list[QuestEffect]     # effects instead of damage (Quest 11)
    disarmText: str           # told to the hero who disarms it: what it would have done (Quest 11)


class Condition(TypedDict, total=False):
    """When a note plays (``when``) or what it waits for (``requires``): one fact game/state records."""
    door: str                 # a door key, opened
    revealed: str             # a room letter, revealed
    enter: str                # a room letter, a living hero stands in it
    killed: list[str]         # monster ids, all dead


class Note(TypedDict, total=False):
    """A quest note, keyed by its letter on the map (DESIGN.md section 4.2). Never sent to a browser."""
    kind: str                 # treasure, event, rule, carry, search, monster, trap, secret
    text: str
    gold: int
    items: list[str]
    item: str                 # a carry note's item (Quest 4's chests)
    hero: str
    once: bool
    monster: str
    noTreasure: bool
    noTreasureText: str
    waitingText: str
    requires: Condition
    when: Condition
    do: list[QuestEffect]
    trap: NoteTrap
    # Older notes, read as the same effects (hqgm.rules.events): saves keep their quest maps.
    revealAll: bool
    openAllDoors: bool
    ally: dict[str, Any]
    title: str
    scroll: str


class Reward(TypedDict, total=False):
    """Gold (and a title) end_quest pays the surviving heroes (hqgm.rules.campaign)."""
    gold: int
    split: bool               # divide the gold between them, rounded down
    title: str
    when: str | Condition     # "won", or {"killed": [ids]}
    condition: str            # the Quest Book's wording, for Claude


class Carrying(TypedDict, total=False):
    item: str
    count: int


class WinCondition(TypedDict, total=False):
    """One way to win a quest (hqgm.rules.ending); a quest's ``win`` is one or a list (any one)."""
    killed: list[str] | str   # monster ids, or "all"
    carried: str              # an item a hero holds
    carrying: Carrying
    allyHome: str             # an ally id, on the stairway
    home: bool                # default true: every hero on the board is on the stairway
    escaped: bool             # every surviving hero has left by the stairs (escape quests that start on them)


class QuestItem(TypedDict, total=False):
    """An item that is not a card. With ``do``: what using it does (Quest 7's flask). Without: only carried, and
    handed in when the quest ends instead of going home with the hero (Quest 12's Star of the West)."""
    do: list[QuestEffect]


class Quest(TypedDict, total=False):
    """The quest map, zargon/questN (data/quests/questN.json). Read-only during a quest."""
    _comment: str
    id: int
    name: str
    goal: str
    parchment: str
    layout: BoardLayoutDict   # optional custom map layout; omitted = classic 26x19 HeroQuest board
    startZone: str            # initial zone id for multi-zone quests (defaults to first key in zones)
    zones: dict[str, QuestZone]   # multi-floor / multi-zone definitions (absent on single-zone quests)
    transitions: list[ZoneTransition]   # present on active-zone projections
    zoneId: str               # runtime active-zone id (set by zones.active_zone_quest)
    zoneName: str             # runtime active-zone display name (set by zones.active_zone_quest)
    stairs: dict[str, int]    # {"x", "y"}: the top-left square of the 2 x 2 stairway
    start: list[list[int]]    # [[x, y], ...] in party order, instead of the stairway (Quests 6, 9)
    rock: list[str]           # "x,y" squares of solid rock
    letters: dict[str, list[int]]   # note letter -> [x, y] on the map
    doors: list[Door]
    secretDoors: list[Door]
    blocked: list[Blocked]
    furniture: list[QuestFurniture]
    monsters: list[QuestMonster]
    traps: list[QuestTrap]
    notes: dict[str, Note]
    wandering: str | None     # the wandering monster's type; None with wanderingText (Quest 10)
    wanderingText: str
    escapeTo: list[int]       # [x, y] for the Dread spell Escape
    teleport: dict[str, list[int]]  # Quest 10: dice total "2".."12" -> [x, y]; every door teleports
    escape: bool              # heroes leave the board on the stairway (Quests 6, 9, 10)
    reward: Reward | list[Reward]
    win: WinCondition | list[WinCondition]
    equipmentTaken: bool | dict[str, int]  # heroes start stripped of gear (Quest 6)
    questItems: dict[str, QuestItem]
    bounty: dict[str, int]    # monster type -> gold to the hero who destroyed it (Quest 11)
    fallingBlocks: str        # "hurt": falling-block squares cost Body on a red die and never block (Quest 13)
