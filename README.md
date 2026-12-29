# Blade & Sorcery (`untitled_dungeon_crawler`)

A local dungeon-crawler tabletop server (v0.5.0, forked from `hq_gamemaster`) where **Malakor** acts as
Game Master and **Vaelen** narrates quests. One Python process (`hqgm`) serves the 3D/2D board, phone
controllers, a visual Quest Editor, a persistent game store, server-enforced rules, and MCP tools for Claude.

![The 3D board: Barbarian's turn in Quest 1 with numbered Orcs, hero cards, and monster cards](docs/images/board-3d.jpg)

## Highlights

- **Blade & Sorcery v1.4 ruleset** (`docs/GDD.md`): 2 Actions per turn, fixed Movement, d20 + d6 combat
  against passive Evasion and Armor, 4 Active Equipment Slots + Backpack, cooldown elemental spells, and
  unique Hero Abilities.
- **All 14 base quests** are transcribed and playable (`data/quests/base/quest1.json` through `quest14.json`),
  with full campaign persistence (gold, items, equipment, armory, and fallen-hero inheritance between quests).
- **Server-enforced rules & fog of war:** Every move, attack, search, trap, door, spell, and zone transition
  is validated and rolled on the server. Browsers never see hidden quest notes, unexplored custom map
  geometry, inactive zones, or remaining deck cards.
- **3D, 2D, and Phone views:** Play in the default Three.js 3D dungeon, switch to the flat 2D SVG map with
  one click, or join from phones at `/phone` (QR join, mini-map, touch actions, gear, spells, and abilities).
- **Flexible maps & multi-zone quests:** Supports custom board dimensions, multi-rectangle rooms, explicit
  walls, doorless archways (`openEdges`), `void` silhouettes, visual themes (`dungeon`, `cavern`, `crypt`,
  `outdoor`), and multi-floor / multi-zone dungeons with whole-party stair/portal transitions.
- **Procedural dungeon generator:** Deterministic seeded generator (`hqgm/generator.py` and
  `scripts/quest_generate.py`) producing validated, solvable single-floor or multi-floor quests across 3
  styles (`classic`, `open`, `cavern`), 4 themes, and 3 difficulties.
- **Visual Quest Editor (`/editor`):** Author complete quests in the browser: paint rooms, corridors, void,
  rock, walls, open edges, doors, and secret doors; place stairs, custom hero starts (`S1`-`S4`), monsters,
  furniture, traps, transitions, escape/teleport markers, and notes; inspect and edit all Quest 1-14
  mechanics (stats, Dread spells, chest loot, traps, scripted `when`/`do` events, win conditions, rewards,
  bounties); generate base maps, validate live, save/export JSON, and one-click playtest.
- **1,067+ unit/integration tests** plus Playwright browser tests (2D, 3D, phone, and editor), with `ruff`,
  `mypy`, ESLint, and TypeScript checks clean.

## Quick start (Windows, PowerShell)

```powershell
cd C:\Users\davel\Dev\untitled_dungeon_crawler
py -3.12 -m venv .venv            # any Python 3.11+ works: py -3.11 if 3.12 is not installed
.\.venv\Scripts\pip install -r requirements-dev.lock     # the exact versions CI tests
.\.venv\Scripts\pip install -e . --no-deps
.\scripts\run.ps1                 # or double-click scripts\run.cmd (a .ps1 opens in Notepad)
```

Key URLs once the server is running:
- **Table board (3D / 2D):** http://127.0.0.1:8765/
- **Phone controller:** http://127.0.0.1:8765/phone
- **Visual Quest Editor:** http://127.0.0.1:8765/editor
- **MCP endpoint:** http://127.0.0.1:8765/mcp

`run.ps1` also listens on the home network so other devices and phones can join via the "Network:" address
the server prints (allow Python through the Windows firewall if prompted). There is no password and `/mcp`
can read quest secrets, so only expose it on a trusted network; `python -m hqgm --open` without `--host`
stays local to this computer.

To smoke-test the MCP endpoint with the server running:

```powershell
.\.venv\Scripts\python scripts\smoke_mcp.py
```

### Local voice (optional)

The board can read quest narration aloud, call out combat, and speak Malakor's lines. For a local neural
voice (Kokoro, ~350 MB, offline once downloaded):

```powershell
.\.venv\Scripts\pip install -e ".[voice]"
.\.venv\Scripts\python scripts\get_voice.py
```

Restart the server (it logs "server voice ready") and enable voice with the speaker button on the board.
Without it, the board falls back to the browser's built-in speech synthesis. Voice profiles live in
`data/voices.json` and can be previewed with `scripts/try_voice.py zargon "You will never leave."`.

## Connect Claude (Optional AI Game Master)

**Claude Desktop:** Open Settings > Developer > Edit Config to open `claude_desktop_config.json` (on the
Microsoft Store build this lives under `%LOCALAPPDATA%\Packages\Claude_...\LocalCache\Roaming\Claude\`).
1. Add a top-level `mcpServers` entry copied from `config/claude_desktop_config.relay.example.json` (update
   the venv path if the repo lives elsewhere).
2. Start the game server, then fully quit Claude Desktop (tray > Quit) and reopen it so the relay connects.
3. Paste `docs/MALAKOR_PROJECT_INSTRUCTIONS.md` into your Claude project instructions.

**Claude Code:**

```powershell
claude mcp add --transport http blade-and-sorcery http://127.0.0.1:8765/mcp
```

## Playing

Heroes take turns using 2 Actions (Move, Attack, Cast Spell, Use Ability, Search, or Equip/Unequip Gear).
Click a hero card on the left to inspect stats, active equipment slots, backpack items, and spells; monster
cards appear on the right as enemies are revealed, with numbered badges for duplicate creature types.

![A hero card: the Wizard's v1.4 attributes and 4 Active Equipment Slots](docs/images/hero-card.jpg)

### Phone Controller (`/phone`)

Players at the table can join from their phones to pick a hero, view their mini-map, move, attack, cast
spells, use abilities, and manage gear.

<img src="docs/images/phone-controller.jpg" alt="Phone controller hero selection screen" width="320">

### Auto-Malakor & AI Voice

- **Manual Claude GM:** Type **go** in Claude chat whenever it is Malakor's turn, a player asks a question,
  or a quest is ready to end. Treasure, trap, and secret-door searches resolve immediately on the server.
- **Built-in AI GM:** Enable **Malakor plays by himself** in Menu > Settings so the server runs monster
  turns and quest endings automatically (no API key required).
- **AI Narration (optional):** Choose a Claude model under **His words from** in Settings to give Malakor a
  voiced personality, grudges, answers to **Ask Malakor**, and quest epilogues. Authenticate once with
  `ant auth login` or set `HQGM_ANTHROPIC_API_KEY` in your user environment:
  ```powershell
  [Environment]::SetEnvironmentVariable('HQGM_ANTHROPIC_API_KEY', (Read-Host 'Key'), 'User')
  ```
  Character and ruling prompts live in `data/zargon_character.md` and `data/zargon_rules.md`.

Prefer a flat map? Switch to **2D** in Menu > Settings (remembered per browser).

![The 2D SVG board with fog of war, hero cards, and monster stat cards](docs/images/board-2d.jpg)

### Saves and backups

State saves after every change under `saves/campaigns/<name>/` (managed from the title screen: **Continue**,
**Quest book**, **New campaign**, **Load campaign**, **Settings**, **Credits**). Round backups are kept in
each campaign's `history/` folder (newest 50):

```powershell
.\.venv\Scripts\python -m hqgm --list-backups
.\scripts\run.ps1 --restore session-20261123-201500-123456-r4.json
```

## Creating & Generating Quests

- **Visual Quest Editor:** Open http://127.0.0.1:8765/editor to build single-floor or multi-floor quests,
  load and edit any base quest, generate a procedural base map, validate live, save to
  `data/quests/custom/`, or click **Playtest** to launch straight onto the board.

![The Visual Quest Editor showing a generated 2-floor crypt quest](docs/images/quest-editor.jpg)
- **Procedural Generator CLI:**
  ```powershell
  .\.venv\Scripts\python scripts\quest_generate.py --seed 42 --style open --theme crypt --floors 2 --out data\quests\custom\crypt.json
  ```
- **Quest Validation & SVG Overlay:**
  ```powershell
  .\.venv\Scripts\python scripts\quest_check.py 1
  .\.venv\Scripts\python scripts\quest_overlay.py 1
  ```
- **Data-driven content:** Heroes (`data/heroes.json`), monsters (`data/monsters.json`), cards
  (`data/cards.json`), and game sets (`data/sets.json`).
- **3D models:** See "3D models" in `AGENTS.md` / `CLAUDE.md` (`scripts/shrink_model.py` and
  `scripts/make_portraits.py`).

## Development & Verification

```powershell
.\.venv\Scripts\python -m pytest --ignore=tests/ui -q   # fast unit & integration suite (~1,067 tests)
.\.venv\Scripts\python -m pytest tests\ui\test_gameplay.py  # Playwright UI suite (run UI files sequentially)
.\.venv\Scripts\ruff check hqgm tests scripts           # Python lint
.\.venv\Scripts\mypy hqgm                               # Python type check
npm ci; .\.venv\Scripts\python scripts\check_js.py      # ESLint + TypeScript check on web/js
```

## Layout

| Path | What |
|---|---|
| `hqgm/` | FastAPI server, store, MCP tools, dice, deck, backups, `board.py` (`BoardLayout`), `generator.py`, `editor_api.py`, `quests.py`, stdio relay |
| `hqgm/rules/` | Pure game rules over plain dicts (geometry, reveal, figures, movement, combat, spells, abilities, items, traps, events, zones, campaign, options) |
| `web/` | Plain HTML/CSS/ES modules: `web/js/board/` (2D), `web/js/board3d/` (3D), `web/js/phone/` (phone controller), `web/js/editor/` (Quest Editor), card art, 3D models |
| `data/` | Heroes, monsters, cards, voices, GM prompts, and quests (`quests/base/quest1.json`..`quest14.json`, `quests/custom/`) |
| `docs/` | `GDD.md` (v1.4 rules), `REQUIREMENTS.md`, `DESIGN.md`, `MILESTONES.md`, `MALAKOR_PROJECT_INSTRUCTIONS.md`, Quest Book reference |
| `scripts/` | Run scripts, MCP smoke test, `check_js.py`, `quest_generate.py`, `quest_check.py`, `quest_overlay.py`, model shrinking, portrait generation |
| `tests/` | Pytest unit/integration suite plus Playwright browser tests in `tests/ui/` |
| `AGENTS.md` / `CLAUDE.md` | Project conventions and guidelines for AI coding agents |
