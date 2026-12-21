"""Browser tests of the screens around the game: the title screen and campaigns, the armory, the quest
book, quest endings, Ask Zargon, hero names and titles, the version, and the Settings screen.

Split out of tests/test_ui_smoke.py (issue #160); the fixtures are in conftest.py, the helpers in ui_helpers.py.
"""

from __future__ import annotations

import re

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from ui_helpers import (  # noqa: E402
    LOAD_3D,
    close_ending,
    end_turn_and_expect,
    expect_picked,
    go_3d,
    mcp_call,
    mcp_merge,
    open_armory,
    pick,
    post_json,
)


def test_who_speaks_for_zargon_is_chosen_in_settings(page, live_server):
    """Issue #105 step 2, as issue #157 shows it: the models to choose from come from the server, and so does why he
    cannot speak (a test never has a Claude account). They show under the voice card only; choosing that card turns on
    "the table plays him" with a model, and the choice is kept in the save."""
    expect = sync_api.expect
    page.locator("#menuBtn").click()
    page.locator("#tsSettingsBtn").click()
    expect(page.locator("#stWords")).to_have_count(0)
    pick(page, "stWho", "voice")
    page.wait_for_function("S.autoZargon === true && S.zargonVoice === 'opus'")
    expect(page.locator("#stWords input")).to_have_count(3)
    expect(page.locator("#stZargonNote")).to_contain_text("HQGM_ANTHROPIC_API_KEY")
    pick(page, "stWords", "sonnet")
    page.wait_for_function("S.zargonVoice === 'sonnet'")
    expect_picked(page, "stWords", "sonnet")
    pick(page, "stWho", "table")                                      # in silence: the table still plays him
    page.wait_for_function("S.autoZargon === true && S.zargonVoice === ''")
    pick(page, "stWho", "voice")                                      # the voice last chosen comes back
    page.wait_for_function("S.zargonVoice === 'sonnet'")


def test_the_version_shows_in_the_2d_footer_and_on_the_title_screen(page, live_server):
    """Dave, 10 Dec 2026: a way to see the version on the board (hqgm/version.py, /api/version). In 3D the
    footer is hidden; the title screen (Menu) shows it in either view."""
    from hqgm import __version__
    expect = sync_api.expect
    expect(page.locator("#appVersion2d")).to_contain_text("v" + __version__)
    go_3d(page)
    expect(page.locator("#appVersion2d")).to_be_hidden()
    page.locator("#menuBtn").click()
    expect(page.locator("#appVersionTitle")).to_contain_text("v" + __version__)


def test_armory_between_quests(page, live_server):
    """M7: after end_quest the board opens the armory; buying Leather Armor raises the Barbarian's Evasion and Armor."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    assert mcp_call(live_server.mcp_url, "gm_adjust", {"patch": {"heroes": {"barbarian": {"gold": 300}}},
                                                       "reason": "The heroes found a chest."})["ok"]
    assert mcp_call(live_server.mcp_url, "end_quest", {"outcome": "won"})["ok"]
    close_ending(page)
    armory = open_armory(page)
    armory.locator('button[data-buy="Leather Armor"]').click()
    page.wait_for_function("S.heroes.barbarian.armor === 1 && S.heroes.barbarian.evasion === 11")
    expect(armory.locator('.ar-hero[data-ahero="barbarian"]')).to_contain_text("150g")   # the party's cards
    expect(armory.locator('button[data-buy="Plate Mail"]')).to_be_disabled()
    page.locator("#tsArmoryPanel [data-back]").click()                # Done: back to the between-quests menu
    expect(page.locator("#tsMenu")).to_be_visible()
    page.keyboard.press("Escape")
    expect(page.locator("#title")).to_be_visible()                    # between quests the title stays up
    campaign = mcp_call(live_server.mcp_url, "get_campaign", {})
    assert campaign["heroes"]["barbarian"]["slots"]["body"] == "Leather Armor" and campaign["completed"] == [1]


def test_the_quest_book_starts_the_next_quest_between_quests(page, live_server):
    """Issue #69: when a quest ends, the quest book opens once its scroll is read: Quest 1 done, Quest 2 next with
    Start, later quests locked, the party's gold at a glance. Start sets up Quest 2 with the campaign's heroes.
    Picked on the title screen it is a panel there, like Load and Settings (Dave, 11 Dec 2026), with Back to the
    menu; starting a quest from it goes straight into the game."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    page.locator("#menuBtn").click()                                  # mid-quest it can be read, not started from
    page.locator("#tsBook").click()
    expect(page.locator("#tsBookPanel")).to_be_visible()
    expect(page.locator("#tsQbSub")).to_have_text("Quest 1 is in progress.")
    expect(page.locator("#tsQbBody [data-start]")).to_have_count(0)
    page.locator("#tsBookPanel [data-back]").click()
    expect(page.locator("#tsMenu")).to_be_visible()
    page.locator("#tsContinue").click()
    expect(page.locator("#title")).to_be_hidden()
    # No hero left on the board (Dave, 10 Dec 2026: all escaped in Quest 9): phase "over", but the quest is not
    # ended until Claude ends it, so the book stays shut and the board waits for the ending scroll.
    page.evaluate("S.phase = 'over'; window.render()")                 # as the server sends it then
    page.wait_for_timeout(600)
    expect(page.locator("#title")).to_be_hidden()
    assert mcp_call(live_server.mcp_url, "end_quest", {"outcome": "won"})["ok"]
    expect(page.locator("#qnote.ending")).to_be_visible()
    page.locator("#qnote").click()
    book = page.locator("#tsBookPanel")                                # the title screen comes up at the book
    expect(book).to_be_visible()
    rows = book.locator(".qb-q")
    expect(rows).to_have_count(14)
    expect(rows.nth(0)).to_contain_text("Completed")
    expect(rows.nth(1)).to_contain_text("The Rescue of Sir Ragnar")
    expect(rows.nth(1)).to_contain_text("Next quest")
    expect(rows.nth(2)).to_contain_text("Locked")
    expect(book.locator("[data-start]")).to_have_count(1)
    expect(book.locator(".qb-hero")).to_have_count(4)
    expect(book.locator(".qb-hero").first).to_contain_text("gold")
    book.locator("[data-back]").click()                               # the between-quests menu leads with the book
    expect(page.locator("#tsContinue")).to_be_hidden()
    expect(page.locator("#tsBook")).to_have_class(re.compile(r"\bprimary\b"))
    expect(page.locator("#tsBook")).to_be_focused()
    page.reload()                                                      # a page opened between quests: the title
    expect(page.locator("#title")).to_be_visible()
    expect(page.locator("#tsArmoryBtn")).to_be_visible()
    page.locator("#tsBook").click()
    expect(book).to_be_visible()
    book.locator("[data-start='2']").click()
    expect(page.locator("#title")).to_be_hidden()
    expect(page.locator("#qnTitle")).to_have_text("Quest 2: The Rescue of Sir Ragnar")   # its parchment
    page.wait_for_function("S.quest === 2 && S.phase === 'heroes'")


def test_the_armory_filters_by_use_and_what_the_hero_can_buy(page, live_server):
    """Filter the shop by Weapons, Armor & Shields, Accessories, Potions & Gear, and hide what the hero cannot buy."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    assert mcp_call(live_server.mcp_url, "gm_adjust", {"patch": {"heroes": {"wizard": {"gold": 200}}},
                                                       "reason": "The heroes found a chest."})["ok"]
    assert mcp_call(live_server.mcp_url, "end_quest", {"outcome": "won"})["ok"]
    close_ending(page)
    open_armory(page)
    shop = page.locator("#armoryBody button[data-buy]")
    page.locator('#armoryBody [data-ahero="wizard"]').click()
    page.locator('#armoryBody [data-akind="potion"]').click()
    expect(page.locator('#armoryBody button[data-buy="Potion of Healing"]')).to_be_visible()
    expect(page.locator('#armoryBody button[data-buy="Chainmail"]')).to_have_count(0)
    names = shop.evaluate_all("bs => bs.map(b => b.dataset.buy)")
    assert set(names) == {"Potion of Healing", "Potion of Strength", "Potion of Defense", "Heroic Brew", "Toolkit"}
    page.locator('#armoryBody [data-akind="weapon"]').click()
    assert "Crossbow" in shop.evaluate_all("bs => bs.map(b => b.dataset.buy)")
    page.locator("#armoryBody [data-abuyable]").check()
    # 200 gold: no Crossbow/Greataxe (not for the Wizard); Dagger (25g) and Staff (50g) fit.
    names = shop.evaluate_all("bs => bs.map(b => b.dataset.buy)")
    assert names and "Crossbow" not in names and "Greataxe" not in names and "Dagger" in names and "Staff" in names
    assert shop.evaluate_all("bs => bs.every(b => !b.disabled)")
    expect(page.locator("#armoryBody .sec", has_text="For sale")).to_contain_text("showing")
    # The filters stay set for the next hero.
    page.locator('#armoryBody [data-ahero="barbarian"]').click()
    expect(page.locator('#armoryBody [data-akind="weapon"]')).to_have_class("chip school on")
    expect(page.locator("#armoryBody [data-abuyable]")).to_be_checked()


def test_the_ending_scroll_shows_when_claude_ends_the_quest(page, live_server):
    """Dave, 3 Dec 2026: Quest 1 ended with only a log line. end_quest now puts up a scroll on every board: the
    outcome, Claude's closing words (epilogue), and the rewards and the fallen. It stays until clicked."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    mcp_merge(live_server.mcp_url, {"heroes": {"elf": {"alive": False, "hp": 0, "body": 0}}})
    page.wait_for_function("S.heroes.elf.alive === false")
    res = mcp_call(live_server.mcp_url, "end_quest", {"outcome": "won", "give": {"elf": "dwarf"},
                                                      "epilogue": "Verag is dust. The catacombs fall quiet."})
    assert res["ok"], res
    expect(page.locator("#qnote")).to_be_visible()
    expect(page.locator("#qnEye")).to_have_text("Victory!")
    expect(page.locator("#qnTitle")).to_have_text("Quest 1: The Trial")
    expect(page.locator("#qnText")).to_have_text("Verag is dust. The catacombs fall quiet.")
    expect(page.locator("#qnLines li")).to_have_text(["The Elf fell. The Dwarf carries their things home."])
    page.wait_for_timeout(1500)
    expect(page.locator("#qnote")).to_be_visible()                    # no auto-close
    page.locator("#qnote").click()
    expect(page.locator("#qnote")).to_be_hidden()
    page.locator("#tsBookPanel [data-back]").click()                  # the title opened at the quest book (#69)
    expect(page.locator("#tsArmoryBtn")).to_be_visible()              # and stays up between quests


def test_the_board_says_when_the_quest_can_be_ended(page, live_server):
    """Issue #38: with Verag destroyed and every hero on the stairway, the banner says the quest is complete
    and offers to end it; an escaped hero is stamped ESCAPED, not FALLEN, and leaves no token behind."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    mcp_merge(live_server.mcp_url, {"heroes": {"elf": {"escaped": True, "alive": False}}})
    page.wait_for_function("S.heroes.elf.escaped === true")
    expect(page.locator('#heroes [data-hero="elf"]')).to_have_class(re.compile(r"(^|\s)escaped(\s|$)"))
    expect(page.locator('#heroes [data-hero="elf"]')).not_to_have_class(re.compile(r"(^|\s)dead(\s|$)"))
    # Verag is destroyed; the next Zargon tool call (any action) checks the quest. Everyone left on the board
    # is still on the stairway, where they started.
    mcp_merge(live_server.mcp_url, {"dead": ["ga1"]})
    assert mcp_call(live_server.mcp_url, "gm_adjust", {"patch": {"heroes": {"barbarian": {"x": 1}}},
                                                       "reason": "back on the stairs"})["ok"]
    expect(page.locator("#banner")).to_contain_text("Quest complete!")
    expect(page.locator("#banner")).to_contain_text("End the quest when you are ready")
    expect(page.locator("#actions button", has_text="End the quest")).to_be_enabled()


def test_the_players_end_the_quest_and_say_who_carries_the_fallen_heros_things(page, live_server):
    """Issue #105 step 3: "End the quest" on the board, no Claude. The Dwarf fell, so the board asks first."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    mcp_merge(live_server.mcp_url, {"heroes": {"dwarf": {"hp": 0, "body": 0, "alive": False}}, "dead": ["ga1"]})
    assert mcp_call(live_server.mcp_url, "gm_adjust", {"patch": {"heroes": {"barbarian": {"x": 1}}},
                                                       "reason": "back on the stairs"})["ok"]
    page.locator("#actions button", has_text="End the quest").click()
    expect(page.locator("#endGo")).to_be_disabled()
    page.locator('#endModal [data-fallen="dwarf"]').select_option("elf")
    page.locator("#endGo").click()
    page.wait_for_function("S.phase === 'armory'")
    expect(page.locator("#qnote")).to_be_visible()
    expect(page.locator("#qnLines")).to_contain_text("The Elf carries their things home")


def test_a_question_is_typed_on_the_board_and_answered_on_a_scroll(page, live_server):
    """Issue #105 step 3: Z opens the box, Enter asks. A test has no Claude account, so the answer comes the old way,
    through the Claude app, and lands on the same scroll."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    page.keyboard.press("z")
    expect(page.locator("#askText")).to_be_focused()
    expect(page.locator("#askText")).to_have_value("")
    expect(page.locator("#askSend")).to_be_disabled()
    page.keyboard.type("Can a <b>staff</b> hit diagonally?")
    page.keyboard.press("Enter")
    expect(page.locator("#askModal")).to_be_hidden()
    expect(page.locator("#requests")).to_contain_text("asks: Can a <b>staff</b> hit diagonally?")
    expect(page.locator("#requests")).to_contain_text("Type go in Claude")
    assert mcp_call(live_server.mcp_url, "resolve_request", {"ruling": "It can, sadly for my orcs."})["ok"]
    expect(page.locator("#qnote")).to_be_visible()
    expect(page.locator("#qnTitle")).to_have_text("Can a <b>staff</b> hit diagonally?")
    expect(page.locator("#qnText")).to_have_text("It can, sadly for my orcs.")


def test_the_hero_panel_shows_a_title_the_hero_earned(page, live_server):
    """Issue #39: Quest 14 names the surviving heroes Champion; the campaign keeps it and the hero popup shows it."""
    expect = sync_api.expect
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    mcp_merge(live_server.mcp_url, {"heroes": {"elf": {"titles": ["Champion"]}}})
    page.wait_for_function("(S.heroes.elf.titles || []).length === 1")
    page.locator('#heroes [data-hero="elf"]').click()
    expect(page.locator("#heroModal .sub .htitle")).to_have_text("Champion")
    page.keyboard.press("Escape")
    page.locator('#heroes [data-hero="dwarf"]').click()
    expect(page.locator("#heroModal .sub .htitle")).to_have_count(0)


@pytest.mark.slots
def test_an_open_board_follows_a_switch_of_campaign_and_back(page, live_server):
    """Issues #66 and #67: opening another campaign reloads every open board with the new game (so nothing of the
    old game replays, and the new campaign's parchment opens), and switching back to the first works though its
    game/state has a lower version than the one the board last saw. A board in the game stays past the title."""
    expect = sync_api.expect
    page.wait_for_function("S && S.order.length === 4")
    for hero in ("Dwarf", "Elf", "Wizard"):             # push the first game's version well past a new game's
        end_turn_and_expect(page, hero)
    assert post_json(live_server.url, "/api/campaigns", {"name": "Pair", "party": ["elf", "wizard"]})["ok"]
    expect(page.locator("#qnote.parchment.open")).to_be_visible()        # the new campaign's parchment, after the reload
    expect(page.locator("#title")).to_be_hidden()
    page.wait_for_function("S && S.order.join() === 'elf,wizard'")
    page.locator("#qnote").click()
    assert post_json(live_server.url, "/api/campaigns/my-campaign/open")["ok"]
    expect(page.locator("#banner")).to_contain_text("Wizard's turn")
    page.wait_for_function("S && S.order.length === 4 && S.active === 'wizard'")


@pytest.mark.slots
def test_the_title_screen_loads_starts_and_deletes_campaigns(page, live_server):
    """Issues #67 and #68: the menu button brings back the title screen; New campaign walks through the quest
    book, the party (picked from hero cards, in turn order) and a name, then goes into the new campaign; Load
    lists every campaign with its party and progress and switches to one; Delete asks first, refuses the open
    campaign and keeps a copy in saves/deleted/."""
    expect = sync_api.expect
    page.locator("#menuBtn").click()
    expect(page.locator("#title")).to_be_visible()
    expect(page.locator("#tsContinueSub")).to_have_text("My campaign · Quest 1: The Trial")
    page.locator("#tsNew").click()
    expect(page.locator(".nc-book[aria-pressed=true]")).to_contain_text("The Quest Book")
    expect(page.locator(".nc-book")).to_contain_text("quests ready")
    page.locator("#ncNext").click()
    heroes = page.locator(".nc-hero")
    expect(heroes).to_have_count(4)
    expect(page.locator(".nc-hero[aria-pressed=true]")).to_have_count(4)  # the four base heroes, to start with
    expect(page.locator(".nc-hero[data-hero=barbarian]")).to_contain_text("HP 14")
    for hid in ("barbarian", "dwarf"):                                     # leave two out
        page.locator(f".nc-hero[data-hero={hid}]").click()
    expect(page.locator(".nc-order li")).to_have_count(2)
    page.locator(".nc-order [data-down='0']").click()                     # the Wizard goes first
    expect(page.locator(".nc-order li").first).to_contain_text("Wizard")
    page.locator(".nc-hero[data-hero=elf]").click()
    page.locator(".nc-hero[data-hero=wizard]").click()
    expect(page.locator("#ncNext")).to_be_disabled()                      # nobody chosen
    page.locator(".nc-hero[data-hero=wizard]").click()
    page.locator(".nc-hero[data-hero=elf]").click()
    page.locator("#ncNext").click()
    expect(page.locator(".nc-sum")).to_contain_text("Wizard, Elf")
    page.locator("#ncName").fill("Second run")
    page.locator("#ncNext").click()
    expect(page.locator("#qnote.parchment.open")).to_be_visible()        # in the new campaign, past the title
    expect(page.locator("#title")).to_be_hidden()
    page.wait_for_function("S && S.order.join() === 'wizard,elf' && S.active === 'wizard'")
    page.locator("#qnote").click()

    page.locator("#menuBtn").click()
    expect(page.locator("#tsContinueSub")).to_contain_text("Second run")
    page.locator("#tsLoadBtn").click()
    slots = page.locator("#tsSlots .ts-slot")
    expect(slots).to_have_count(2)
    expect(slots.first).to_contain_text("Second run")
    expect(slots.first).to_contain_text("Open now")
    expect(slots.first.locator(".ts-del")).to_have_count(0)               # the open campaign cannot be deleted
    expect(slots.first.locator(".ts-pt")).to_have_count(2)
    expect(slots.nth(1)).to_contain_text("The Quest Book · 0 quests completed · Quest 1: The Trial")
    expect(slots.nth(1).locator(".ts-pt")).to_have_count(4)

    # Delete asks first, then moves the folder aside.
    page.keyboard.press("Escape")
    expect(page.locator("#tsMenu")).to_be_visible()
    page.locator("#tsLoadBtn").click()
    page.locator("#tsSlots [data-load=my-campaign]").click()              # Load switches back
    expect(page.locator("#title")).to_be_hidden()
    expect(page.locator("#banner")).to_contain_text("Barbarian's turn")
    if page.locator("#qnote.open").is_visible():                       # its parchment, while under 45 s old
        page.locator("#qnote").click()
    page.locator("#menuBtn").click()
    page.locator("#tsLoadBtn").click()
    delete = page.locator("[data-del=second-run]")
    delete.click()
    expect(delete).to_have_text("Click again to delete")
    assert (live_server.save.parent.parent / "second-run").exists()       # not yet
    delete.click()
    expect(page.locator("#tsSlots .ts-slot")).to_have_count(1)
    expect(page.locator("#tsMsg")).to_contain_text("saves/deleted")
    kept = list((live_server.save.parent.parent.parent / "deleted").glob("second-run-*"))
    assert len(kept) == 1 and (kept[0] / "session.json").exists()
    page.keyboard.press("Escape")
    page.locator("#tsContinue").click()
    expect(page.locator("#title")).to_be_hidden()


def test_the_settings_screen_applies_each_setting_and_remembers_it(page, live_server):
    """Issue #70: Settings on the title screen (Menu > Settings, the only place since Dave, 10 Dec 2026) sets the
    view, the voice, the sound effects and the 3D options. Each applies at once, shows on the in-game controls,
    and is still set after a reload (stored where it always was)."""
    expect = sync_api.expect
    page.locator("#menuBtn").click()
    page.locator("#tsSettingsBtn").click()
    expect(page.locator("#tsSettings")).to_be_visible()
    pick(page, "stSfx", "0")
    expect(page.locator("#sfxBtn")).to_have_attribute("data-level", "off")
    page.locator("#stVoice").check()
    expect(page.locator("#voiceBtn")).to_have_attribute("aria-pressed", "true")
    pick(page, "stWalls", "low")
    page.locator("#stTorch").uncheck()
    pick(page, "stView", "3d")
    page.wait_for_function("document.body.classList.contains('is3d')")
    page.wait_for_function("window.b3d && b3d.stats().dungeon > 0", timeout=LOAD_3D)
    assert page.evaluate("[b3d.opt.walls, b3d.opt.torches]") == ["low", False]

    page.reload()                                                         # the title was up: it shows again
    expect(page.locator("#title")).to_be_visible()
    page.locator("#tsSettingsBtn").click()
    expect_picked(page, "stView", "3d")
    expect_picked(page, "stSfx", "0")
    expect(page.locator("#stVoice")).to_be_checked()
    expect_picked(page, "stWalls", "low")
    expect(page.locator("#stTorch")).not_to_be_checked()
    page.keyboard.press("Escape")
    page.locator("#tsContinue").click()
    expect(page.locator("#title")).to_be_hidden()
    expect(page.locator("#view2dBtn, #view3dBtn, #set3dBtn, #set3d")).to_have_count(0)   # the game screen keeps Menu
    expect(page.locator("#menuBtn")).to_be_visible()


def test_the_title_screen_shows_the_hall_and_settings_switch_it_to_zargons_gaze(page, live_server):
    """Dave, 11 Dec 2026: the title screen's look. The Hall by default (the heroes in a torchlit hall, a 3D scene
    behind the menu, freed when the title closes); Settings switches it to Zargon's Gaze or the plain screen at
    once, behind the Settings panel, and the choice is still there after a reload."""
    expect = sync_api.expect
    page.locator("#menuBtn").click()
    expect(page.locator("#title")).to_have_class(re.compile(r"\bts-hall\b"))
    page.wait_for_function("document.querySelector('#title .ts-stage').classList.contains('on')", timeout=LOAD_3D)
    page.locator("#tsSettingsBtn").click()
    expect_picked(page, "stTitle", "hall")
    pick(page, "stTitle", "gaze")
    expect(page.locator("#title")).to_have_class(re.compile(r"\bts-gaze\b"))
    page.wait_for_function("document.querySelector('#title .ts-stage').classList.contains('on')", timeout=LOAD_3D)
    page.reload()
    expect(page.locator("#title")).to_have_class(re.compile(r"\bts-gaze\b"))
    page.locator("#tsSettingsBtn").click()
    pick(page, "stTitle", "plain")
    expect(page.locator("#title")).to_have_class(re.compile(r"\bts-plain\b"))
    expect(page.locator("#title .ts-stage")).not_to_have_class(re.compile(r"\bon\b"))   # no 3D scene for plain
    page.keyboard.press("Escape")
    page.locator("#tsContinue").click()
    expect(page.locator("#title")).to_be_hidden()


@pytest.mark.slots
def test_a_hero_named_on_the_new_campaign_screen_is_called_by_name_and_renamed_in_the_armory(page, live_server):
    """Issue #98: the party step takes an optional name per hero; the board then calls the hero by it (the type
    shown small beside it), and the armory renames them. A name the server refuses is explained."""
    expect = sync_api.expect
    page.locator("#menuBtn").click()
    page.locator("#tsNew").click()
    page.locator("#ncNext").click()
    page.locator('.nc-hname[data-hname="dwarf"]').fill("Elf")              # a hero type: refused at Start
    page.locator('.nc-hero[data-hero="elf"]').click()                      # a redraw keeps what was typed
    expect(page.locator('.nc-hname[data-hname="dwarf"]')).to_have_value("Elf")
    page.locator("#ncNext").click()
    page.locator("#ncNext").click()
    expect(page.locator("#tsMsg")).to_contain_text("is a hero type")
    page.locator("#ncBack").click()
    page.locator('.nc-hname[data-hname="dwarf"]').fill("Borin")
    page.locator("#ncNext").click()
    expect(page.locator(".nc-sum")).to_contain_text("Barbarian, Borin (Dwarf), Wizard")
    page.locator("#ncName").fill("Named")
    page.locator("#ncNext").click()
    expect(page.locator("#title")).to_be_hidden()
    page.wait_for_function("S && S.heroes.dwarf.name === 'Borin'")
    if page.locator("#qnote.open").is_visible():
        page.locator("#qnote").click()
    card = page.locator('#heroes [data-hero="dwarf"]')
    expect(card).to_contain_text("Borin")
    expect(card.locator(".htype").first).to_have_text("Dwarf")
    page.locator("#actions button", has_text="End turn").click()           # the Barbarian's turn ends
    expect(page.locator("#banner")).to_contain_text("Borin's turn")

    assert mcp_call(live_server.mcp_url, "end_quest", {"outcome": "won"})["ok"]
    close_ending(page)
    armory = open_armory(page)
    armory.locator('[data-ahero="dwarf"]').click()
    expect(page.locator("#armoryName")).to_have_value("Borin")
    page.locator("#armoryName").fill("Gimrik")
    armory.locator(".arename button").click()
    page.wait_for_function("S.heroes.dwarf.name === 'Gimrik'")
    expect(armory.locator('[data-ahero="dwarf"]')).to_contain_text("Gimrik")
    assert mcp_call(live_server.mcp_url, "get_campaign", {})["heroes"]["dwarf"]["name"] == "Gimrik"
