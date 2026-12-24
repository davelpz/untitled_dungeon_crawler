"""Playwright browser tests for the Visual Quest Editor at /editor (Phase 4 of issue #24)."""

from __future__ import annotations

import re

import pytest

sync_api = pytest.importorskip("playwright.sync_api")


def test_editor_loads_generates_multi_floor_and_playtests(page, live_server):
    expect = sync_api.expect
    page.goto(f"{live_server.url}editor", wait_until="domcontentloaded")
    expect(page.locator("h1")).to_have_text("Quest Editor")
    expect(page.locator("#valSummary")).to_contain_text("Valid")

    # Generate a 2-floor procedural base map inside the editor.
    page.locator("#genSeed").fill("23")
    page.locator("#genFloors").fill("2")
    page.locator("#genW").fill("14")
    page.locator("#genH").fill("10")
    page.locator("#genRooms").fill("4")
    page.locator("#btnGenerate").click()

    expect(page.locator("#edMsg")).to_contain_text("Generated")
    expect(page.locator("#valSummary")).to_contain_text("Valid & Solvable")
    # Zone selector should now list both floor_1 and floor_2.
    assert page.locator("#zoneSelect option").count() == 2

    # Switch to floor_2 and verify SVG canvas redraws cleanly.
    page.locator("#zoneSelect").select_option("floor_2")
    expect(page.locator("#edCanvas")).to_have_attribute("viewBox", "0 0 504 360")

    # Click Playtest -> navigates to / and loads the generated quest on the live board!
    page.locator("#btnPlaytest").click()
    page.wait_for_url(live_server.url)
    page.wait_for_function("window.S && window.S.board && window.S.board.zone === 'floor_1'")
    expect(page.locator("#board")).to_have_attribute("viewBox", "0 0 560 400")


def test_editor_select_tool_edits_monster_boss_name_in_place(page, live_server):
    expect = sync_api.expect
    page.goto(f"{live_server.url}editor", wait_until="domcontentloaded")
    # Default blank quest has goblin m1 at (8, 2) on a 14x10 board (CS=36).
    page.locator("#toolPalette button[data-tool='select']").click()
    box = page.locator("#edCanvas").bounding_box()
    assert box is not None
    page.mouse.click(box["x"] + (8.5 / 14) * box["width"], box["y"] + (2.5 / 10) * box["height"])

    expect(page.locator("#inspectorCard")).to_be_visible()
    expect(page.locator("#inspectorTitle")).to_contain_text("Monster: m1 (8,2)")
    page.locator("#inspMonType").select_option("orc")
    page.locator("#inspMonName").fill("Grimtooth")
    page.locator("#btnValidate").click()
    expect(page.locator("#valSummary")).to_contain_text("Valid")

    # Place a chest at (7, 2), select it, click Add / Edit Chest Loot, add Potion of Healing, and validate.
    page.locator("#toolPalette button[data-tool='furniture']").click()
    page.mouse.click(box["x"] + (7.5 / 14) * box["width"], box["y"] + (2.5 / 10) * box["height"])
    page.locator("#toolPalette button[data-tool='select']").click()
    page.mouse.click(box["x"] + (7.5 / 14) * box["width"], box["y"] + (2.5 / 10) * box["height"])
    page.locator("#inspFurnLoot").click()
    expect(page.locator("#inspectorTitle")).to_contain_text("Note A (7,2)")
    page.locator("#inspNoteItemSel").select_option("Potion of Healing")
    page.locator("#inspNoteItemAdd").click()
    expect(page.locator("#inspNoteItems")).to_contain_text("Potion of Healing")
    expect(page.locator("#notesList")).to_contain_text("Potion of Healing")
    page.locator("#btnValidate").click()
    expect(page.locator("#valSummary")).to_contain_text("Valid")

    # Place 4 custom hero start squares S1-S4 in R1 and validate.
    page.locator("#toolPalette button[data-tool='start']").click()
    for sx, sy in ((2, 2), (3, 2), (2, 3), (3, 3)):
        page.mouse.click(box["x"] + ((sx + 0.5) / 14) * box["width"], box["y"] + ((sy + 0.5) / 10) * box["height"])
    expect(page.locator("#edCanvas")).to_contain_text("S4")
    page.locator("#btnValidate").click()
    expect(page.locator("#valSummary")).to_contain_text("Valid")


def test_editor_loads_quest6_and_edits_advanced_mechanics(page, live_server):
    expect = sync_api.expect
    page.goto(f"{live_server.url}editor", wait_until="domcontentloaded")
    # Load Quest 6 (Legacy of the Orc Warlord): escape + equipmentTaken + custom start + notes.
    page.locator("#loadSelect").select_option("base/quest6.json")
    expect(page.locator("#qName")).to_have_value("Legacy of the Orc Warlord")
    expect(page.locator("#spEscape")).to_be_checked()
    expect(page.locator("#spEquipTaken")).to_be_checked()
    expect(page.locator("#valSummary")).to_contain_text("Valid")

    # Click a note row in #notesList to open it in the Inspector.
    page.locator("#notesList .ed-note-row").first.click()
    expect(page.locator("#inspectorCard")).to_be_visible()
    expect(page.locator("#inspectorTitle")).to_contain_text("Note ")

    # Add a monster bounty and verify Raw JSON modal opens and applies cleanly.
    page.locator("#bAdd").click()
    expect(page.locator("#bList")).to_contain_text("20g")
    page.locator("#btnJson").click()
    expect(page.locator("#jsonModal")).to_be_visible()
    expect(page.locator("#jsonText")).to_have_value(re.compile("Legacy of the Orc Warlord"))
    page.locator("#btnJsonApply").click()
    expect(page.locator("#jsonModal")).to_be_hidden()
    expect(page.locator("#valSummary")).to_contain_text("Valid")
