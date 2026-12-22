"""Playwright browser tests for the Visual Quest Editor at /editor (Phase 4 of issue #24)."""

from __future__ import annotations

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
