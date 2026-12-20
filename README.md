# HeroQuest Game Master (hq_gamemaster)

A local HeroQuest table for Dave's group, with Claude as Zargon. One Python process serves the board to a
browser, keeps the game, checks every move against the rules, and gives Claude MCP tools to run the
monsters, answer questions and narrate the quest.

![The 3D board: the heroes on the stairway in Quest 1](docs/images/board-3d.jpg)

## Status (7 Dec 2026)

- **All 14 quests** of the 2021 base game are transcribed and playable. Quests 1 to 11 have been played
  through; Quests 12 to 14 are next (`docs/MILESTONES.md`, M7).
- **A whole campaign:** gold, treasure and equipment carry from quest to quest. Between quests the armory opens,
  and a fallen hero's things can go to a friend.
- **The server applies the rules.** Hero moves, attacks, defense, searches, traps, doors, spells and items
  are checked and rolled on the server. The board computes no rules and never sees what the heroes have not
  found yet.
- **Quest rules from the Quest Book are data** in each quest file. For example, Quest 6 starts with the
  heroes' equipment taken, and Quest 7 has a secret potion that turns the drinker to stone. The game notices
  by itself when a quest is won or lost.
- **Two views of the board:** a 3D dungeon (the default) and a flat 2D map, one click apart.
- About 680 tests (`pytest`), with `ruff` and `mypy` clean.

## Quick start (Windows, PowerShell)

```powershell
cd C:\Users\davel\Dev\hq_gamemaster
py -3.12 -m venv .venv            # any Python 3.11+ works: py -3.11 if 3.12 is not installed
.\.venv\Scripts\pip install -r requirements-dev.lock     # the exact versions CI tests
.\.venv\Scripts\pip install -e . --no-deps
.\scripts\run.ps1                 # or double-click scripts\run.cmd (a .ps1 opens in Notepad)
```

The board opens at http://127.0.0.1:8765/ and the MCP endpoint is http://127.0.0.1:8765/mcp. `run.ps1` also
listens on the home network, so another computer at home can open the board at the "Network:" address the
server prints (allow Python through the Windows firewall if it asks). Nothing asks for a password and `/mcp`
can read the quest's secrets, so only do this on a network you trust; `python -m hqgm --open` without
`--host` stays on this computer. To check the
MCP side, with the server running:

```powershell
.\.venv\Scripts\python scripts\smoke_mcp.py
```

A red "Zargon stirs (smoke test)." line should appear in the board's log.

### The voice (optional)

The board can read the quest story aloud, call out the fights and speak Zargon's narration. For a natural
voice made on this machine (Kokoro, about 350 MB, no internet needed once downloaded):

```powershell
.\.venv\Scripts\pip install -e ".[voice]"
.\.venv\Scripts\python scripts\get_voice.py
```

Restart the server (it logs "server voice ready") and turn the voice on with the speaker button on the board.
Without these steps the board uses the browser's own voice. To try other voices or tune Zargon's, edit
`dataoices.json` and listen with `scripts	ry_voice.py zargon "You will never leave."`.

## Connect Claude

**Claude Desktop:** in Claude Desktop open Settings > Developer > Edit Config. That opens the right
`claude_desktop_config.json` (the Microsoft Store build keeps it under
`%LOCALAPPDATA%\Packages\Claude_...\LocalCache\Roaming\Claude\`, not `%APPDATA%\Claude\`).
1. Add a top-level `mcpServers` entry (next to `preferences`, not inside it), copied from
   `config/claude_desktop_config.relay.example.json`. It runs `python -m hqgm.relay` from the venv; fix the
   path if the repo lives elsewhere.
2. Start the game server, then fully quit Claude Desktop (tray > Quit) and reopen it. If Desktop starts while
   the game server is down, the relay reports no tools until Desktop is restarted. The tools show under the
   **+** menu in a chat, not in Settings.
3. Paste `docs/MALAKOR_PROJECT_INSTRUCTIONS.md` into the Claude project's instructions. Paste it again
   whenever that file changes.

`config/claude_desktop_config.example.json` (`npx mcp-remote`) is the alternative for Macs or other PCs
with a working Node. On Dave's Windows PC it does not work: Nodist's `npx.exe` shim exits at once,
with no output, when the Microsoft Store build of Desktop launches it.

**Claude Code:** `claude mcp add --transport http heroquest http://127.0.0.1:8765/mcp`

## Playing

The players take their turns on the board: roll to move, click the squares to walk, and use the buttons to
attack, open a door, search or cast a spell. The board offers only the moves the rules allow.
Click a hero in the side panel to see their card, equipment and items.

![A hero card: the Wizard's equipment, worn artifacts and items](docs/images/hero-card.jpg)

Whenever Claude has something to do, type **go** in the Claude chat. Claude asks the server what is
needed and does it: Zargon's turn, a question or spell request waiting on the board, or ending the quest
once it is won or lost. Searches for treasure, traps and secret doors need no "go": the server answers them
the moment the button is clicked, with the quest's notes and the Treasure deck. If there is nothing to do, it says whose turn it is. The older commands (`ZT`, `resolve`)
still work. All dice and Treasure cards come from the server.

Tired of typing go for every monster turn? Turn on **Zargon plays by himself** in Menu, Settings. The monsters then
move as soon as the last hero ends their turn: each attacks the weakest hero it can reach or comes closer, and the
quest's spellcasters cast their spells. A quest that is won or lost ends by itself too. The choice is kept with
the campaign.

By itself that uses no AI and Zargon says nothing. To give him a voice, choose a Claude model under **His words from**,
below that setting. He then speaks on his turn, holds grudges, answers **Ask Zargon** on a scroll,
has a parting line when a quest ends (after Mentor's epilogue on the scroll) and remembers the campaign. Each answer is a small charge
on a Claude API account (separate from a claude.ai plan), and Settings shows what the campaign has spent. The server
finds the account in one of two ways:

- Sign in once with Anthropic's `ant` tool: `ant auth login`.
- Or make an API key in the Claude Console, run this in PowerShell and paste the key when it asks (it is stored for your
  Windows user, not in the project): `[Environment]::SetEnvironmentVariable('HQGM_ANTHROPIC_API_KEY', (Read-Host 'Key'), 'User')`

Then open a new terminal and start the server again. Set a monthly spending limit in the Console to be safe. To hear the
models side by side first: `python scripts/compare_voices.py` (18 small paid requests). His character is in
`data/zargon_character.md` and the rules he answers from in `data/zargon_rules.md`; change them as you like.

With or without any of this, **End the quest** appears on the board when a quest is won or lost.

Prefer a flat map? The **2D** button switches the view; the choice is remembered.

![The 2D board (Quest 1 with every room shown, for the picture)](docs/images/board-2d.jpg)

### Between quests

When the log says the quest is won or lost, type **go**. Claude ends the quest with `end_quest`: gold and
treasure carry over, and the board opens the armory, where heroes buy weapons and armor. Then ask Claude for
the next quest (for example "load quest 4"), which calls `load_quest`.

### Saves and backups

The game saves after every change and resumes when the server restarts. Campaigns are kept side by side in
`saves/campaigns/<name>/` (`saves/campaigns.json` lists them and remembers the one played last, which opens on
start); the first start after this moved the old `saves/session.json` into `saves/campaigns/my-campaign/`.
The board opens on a title screen: **Continue**, **Quest book**, **New campaign** (quest book, party, name),
**Load campaign** (delete one there too; it goes to `saves/deleted/`, not the bin), **Settings** and **Credits**;
**Menu** on the board brings it back. Between quests the quest book opens by itself: start the next quest there.
`--save FILE` plays one save file instead. Delete a campaign's
file (with the server stopped) for a fresh start, or use **Restart quest** on the board.

At the start of every round (and when a quest starts) a backup goes to the campaign's `history/` folder; the newest 50
are kept. To go back, stop the server and run:

```powershell
.\.venv\Scripts\python -m hqgm --list-backups
.\scripts\run.ps1 --restore session-20261123-201500-123456-r4.json    # starts the server afterwards
```

The save you replaced is kept in the campaign's `history/` as `...-prerestore.json`, so a restore can be undone.
`--list-backups` and `--restore` work on the campaign played last; add `--campaign <folder name>` for another one.

A save that cannot be read (a cut-off file, say) is never opened or written over. Loading it shows a message with
the newest backup and the exact `--restore` command to run.

## Adding content

- **A quest:** the text of all 14 quests is in `docs/reference/questbook.md`, with the PDF page of each map.
  A quest is transcribed into `data/quests/base/questN.json`. Check it with `python scripts/quest_check.py N`,
  and draw it with `python scripts/quest_overlay.py N` to compare with the printed map. The quest file
  fields are described in `docs/DESIGN.md`.
- **A 3D model:** see "Adding a 3D model" in `CLAUDE.md`. `scripts/shrink_model.py` shrinks a model and
  lists it in `web/models/models.json`. `scripts/showcase.py N` puts a copy of a save at the start of quest N
  with every room on show, for looking at the board.
- **Heroes, monsters and cards** are data: `data/heroes.json`, `data/monsters.json` and `data/cards.json`.

## Development

```powershell
.\.venv\Scripts\python -m pytest                 # the tests (about 2.5 minutes; the board tests need Edge or Chrome)
.\.venv\Scripts\ruff check hqgm tests scripts    # lint
.\.venv\Scripts\mypy                             # type check
```

Work goes on a feature branch with a pull request to `main`; `CLAUDE.md` has the conventions.

## Layout

| Path | What |
|---|---|
| `hqgm/` | the server: store, MCP tools, dice, Treasure deck, backups, stdio relay |
| `hqgm/rules/` | the rules, as pure functions over the game state (moves, combat, spells, items, searches, quest events, campaign) |
| `web/` | the board: plain ES modules in `web/js/board/` (2D) and `web/js/board3d/` (3D), the card art, the 3D models |
| `data/` | heroes, monsters, cards, and the quests (`quests/base/quest1.json` to `quest14.json`) |
| `docs/` | requirements, design, milestones, Zargon's instructions, the Quest Book text, the screenshots |
| `scripts/` | start the server, smoke test, quest check and overlay, model shrinking, showcase |
| `tests/` | pytest suite: rules, MCP over real HTTP, the stdio relay, and the board in a real browser (2D and 3D) |
| `CLAUDE.md` | instructions for Claude Code |
