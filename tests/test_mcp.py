"""MCP tools over real Streamable HTTP with the SDK client, and the same tools through the stdio relay.

These are the pytest version of scripts/smoke_mcp.py. They need no browser: the server seeds
game/state on first run.
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
from pathlib import Path

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamable_http_client

from hqgm.mcp_tools import INSTRUCTIONS, build_mcp
from hqgm.relay import DOWN_MESSAGE
from hqgm.store import DocStore

pytestmark = pytest.mark.anyio

TOOLS = {"get_doc", "write_doc", "list_docs", "roll_dice", "lookup_card", "open_door",
         "get_situation", "monster_options", "zargon_turn", "narrate", "gm_adjust", "place_monster",
         "resolve_request", "cast_spell", "use_item"}

ROOT = Path(__file__).parent.parent


def _tool_names() -> set[str]:
    mcp = build_mcp(DocStore(), ROOT / "data/cards.json")
    return {t.name for t in asyncio.run(mcp.list_tools())}


def test_the_project_instructions_name_every_tool_and_no_other():
    """docs/MALAKOR_PROJECT_INSTRUCTIONS.md is the one place Claude learns the procedures (issue #78). Every MCP
    tool is in it as `name(`, and every `name(` in it is a tool, so a removed or renamed tool cannot linger
    there. When this fails, fix the doc and remind Dave to paste it into the claude.ai Project again."""
    tools = _tool_names()
    doc = (ROOT / "docs/MALAKOR_PROJECT_INSTRUCTIONS.md").read_text(encoding="utf-8")
    named = set(re.findall(r"`([a-z_]+)\(", doc))
    assert tools - named == set(), "tools missing from the project instructions"
    assert named - tools == set(), "the project instructions name tools that do not exist"


def test_the_mcp_instructions_stay_short_and_name_only_real_tools():
    """INSTRUCTIONS (every MCP client) is a pointer to the project instructions, not a second copy of them."""
    assert len(INSTRUCTIONS.splitlines()) <= 16
    assert "MALAKOR_PROJECT_INSTRUCTIONS.md" in INSTRUCTIONS and "get_situation" in INSTRUCTIONS
    snake = set(re.findall(r"\b[a-z]+(?:_[a-z]+)+\b", INSTRUCTIONS))
    assert snake <= _tool_names()


def payload(result):
    if getattr(result, "structured_content", None):
        return result.structured_content
    return json.loads(result.content[0].text)


async def exercise(s: ClientSession) -> None:
    """The checks shared by the direct and the relayed client."""
    assert TOOLS <= {t.name for t in (await s.list_tools()).tools}

    seeded = payload(await s.call_tool("get_doc", {"path": "game/state"}))
    assert seeded["exists"] and seeded["data"]["board"]["name"] == "The Trial"   # the server seeds a game (M3)
    # A whole-state replace (a repair): a real game, since every later change runs the after-change checks on it.
    created = payload(await s.call_tool("write_doc", {"path": "game/state", "op": "set",
                                                      "data": {**seeded["data"], "round": 1, "log": []}}))
    assert created["ok"] and created["rev"] == seeded["data"]["rev"] + 1

    state = payload(await s.call_tool("get_doc", {"path": "game/state"}))
    assert state["data"]["by"] == "zargon"

    ok = payload(await s.call_tool("write_doc", {"path": "game/state", "data": {"note": {"ts": "$now"}},
                                                 "if_version": state["version"]}))
    assert ok["ok"] and ok["rev"] == created["rev"] + 1

    stale = payload(await s.call_tool("write_doc", {"path": "game/state", "data": {"round": 9},
                                                    "if_version": state["version"]}))
    assert stale["ok"] is False and stale["error"] == "version_conflict" and stale["version"] == ok["version"]

    roll = payload(await s.call_tool("roll_dice", {"d20": 2, "d6": 3}))
    assert len(roll["d20"]) == 2 and all(1 <= v <= 20 for v in roll["d20"])
    assert len(roll["d6"]) == 3 and all(1 <= v <= 6 for v in roll["d6"]) and roll["d6Total"] == sum(roll["d6"])

    legacy_roll = payload(await s.call_tool("roll_dice", {"combat": 3, "red": 2}))
    assert len(legacy_roll["combat"]) == 3 and len(legacy_roll["red"]) == 2 and legacy_roll["redTotal"] == sum(legacy_roll["red"])

    names = {t.name for t in (await s.list_tools()).tools}
    assert not names & {"draw_treasure", "reset_deck"}          # gone: they wrote the deck outside change() (#124)


async def test_mcp_tools_over_http(live_server):
    async with streamable_http_client(live_server.mcp_url) as streams:
        async with ClientSession(streams[0], streams[1]) as s:
            await s.initialize()
            await exercise(s)


async def test_mcp_tools_through_stdio_relay(live_server):
    params = StdioServerParameters(command=sys.executable, args=["-m", "hqgm.relay", live_server.mcp_url])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            await exercise(s)


async def test_relay_explains_when_game_server_is_down():
    from rigs import free_port
    url = f"http://127.0.0.1:{free_port()}/mcp"   # nothing listens here
    params = StdioServerParameters(command=sys.executable, args=["-m", "hqgm.relay", url])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as s:
            await s.initialize()
            assert (await s.list_tools()).tools == []
            result = await s.call_tool("get_doc", {"path": "game/state"})
            assert result.is_error and DOWN_MESSAGE.split(" at ")[0] in result.content[0].text


async def test_zargon_finishing_without_attacks_starts_the_next_round(live_server):
    """M4: the server, not the board, starts the round after Claude writes zargonDone with nothing to defend."""
    async with streamable_http_client(live_server.mcp_url) as streams:
        async with ClientSession(streams[0], streams[1]) as s:
            await s.initialize()
            state = payload(await s.call_tool("get_doc", {"path": "game/state"}))
            await s.call_tool("write_doc", {"path": "game/state", "if_version": state["version"],
                                            "data": {"phase": "zargon", "active": None, "turn": None}})
            state = payload(await s.call_tool("get_doc", {"path": "game/state"}))
            res = payload(await s.call_tool("write_doc", {"path": "game/state", "if_version": state["version"],
                                                          "data": {"zargonDone": True, "pending": []}}))
            assert res["ok"]
            after = payload(await s.call_tool("get_doc", {"path": "game/state"}))["data"]
            assert after["round"] == 2 and after["phase"] == "heroes" and after["active"] == "barbarian"


async def test_a_zt_takes_two_tool_calls(live_server):
    """M5 target: get_situation + zargon_turn, under 3 seconds of server time."""
    async with streamable_http_client(live_server.mcp_url) as streams:
        async with ClientSession(streams[0], streams[1]) as s:
            await s.initialize()
            # Set the scene the way a game would reach it: an orc in the stairway room, Zargon's turn.
            await s.call_tool("place_monster", {"type": "orc", "at": [4, 17]})
            st = payload(await s.call_tool("get_doc", {"path": "game/state"}))
            await s.call_tool("write_doc", {"path": "game/state", "if_version": st["version"],
                                            "data": {"phase": "zargon", "active": None, "turn": None}})

            sit = payload(await s.call_tool("get_situation", {}))                       # call 1
            orc = sit["monsters"][0]
            best = orc["canAttack"][0]
            res = payload(await s.call_tool("zargon_turn", {                              # call 2
                "actions": [{"monster": orc["id"], "to": best["from"], "attack": best["hero"]}],
                "narration": "An orc lunges out of the shadows."}))
            assert res["ok"], res
            assert res["serverMs"] < 3000
            after = payload(await s.call_tool("get_doc", {"path": "game/state"}))["data"]
            assert after["zargonDone"] or after["round"] == 2
            assert any(e["m"] == "An orc lunges out of the shadows." for e in after["log"])


async def test_resolve_a_search_cast_a_dread_spell_and_get_a_ruling(live_server):
    """M6 tools over MCP: a quest-note treasure search, a Dread spell, and needs_ruling leaving the game alone."""
    async with streamable_http_client(live_server.mcp_url) as streams:
        async with ClientSession(streams[0], streams[1]) as s:
            await s.initialize()
            # The Elf stands in room E (quest note D: 84 gold) and asks for a treasure search.
            st = payload(await s.call_tool("get_doc", {"path": "game/state"}))
            await s.call_tool("write_doc", {"path": "game/state", "if_version": st["version"], "data": {
                "heroes": {"elf": {"x": 10, "y": 3}},
                "requests": [{"hero": "elf", "kind": "treasure", "round": 1, "x": 10, "y": 3}]}})
            sit = payload(await s.call_tool("get_situation", {}))
            assert sit["requests"][0]["questNote"]["letter"] == "D"
            res = payload(await s.call_tool("resolve_request", {}))
            assert res["ok"] and res["gold"] == 84, res

            # Zargon's turn: an orc in the stairway room casts Fear on the Wizard (in plain sight).
            await s.call_tool("place_monster", {"type": "orc", "at": [4, 17], "monster_id": "or9"})
            st = payload(await s.call_tool("get_doc", {"path": "game/state"}))
            await s.call_tool("write_doc", {"path": "game/state", "if_version": st["version"],
                                            "data": {"phase": "zargon", "active": None, "turn": None}})
            res = payload(await s.call_tool("cast_spell", {"caster": "or9", "spell": "Fear", "target": "wizard"}))
            assert res["ok"], res
            before = payload(await s.call_tool("get_doc", {"path": "game/state"}))
            assert before["data"]["heroes"]["wizard"]["effects"][0]["kind"] == "fear"

            # A second caster (or9 already cast this turn). Summon Specters is a 2023 card, in no set this campaign
            # plays (issue #155): refused, naming the spells in play, and nothing changes. (Cast without a campaign's
            # sets it needs a ruling: tests/test_dread_spells.py.)
            await s.call_tool("place_monster", {"type": "orc", "at": [3, 17], "monster_id": "or8"})
            before = payload(await s.call_tool("get_doc", {"path": "game/state"}))
            refused = payload(await s.call_tool("cast_spell", {"caster": "or8", "spell": "Summon Specters"}))
            assert refused["ok"] is False and "not a Dread spell" in refused["message"], refused
            assert "Summon Orcs" in refused["message"]
            after = payload(await s.call_tool("get_doc", {"path": "game/state"}))
            assert after["version"] == before["version"]


# ----- the relay says when a failed call may have been applied (issue #118) -----

class _FakeSession:
    def __init__(self, error: Exception):
        self.error = error

    async def call_tool(self, name, arguments):
        raise self.error                # the server got the call and the reply was lost


def _fake_upstream(error: Exception | None = None, connect_error: Exception | None = None):
    import contextlib

    @contextlib.asynccontextmanager
    async def connect(url):
        if connect_error is not None:
            raise connect_error
        yield _FakeSession(error)
    return connect


async def test_the_relay_says_a_call_may_have_been_applied_when_the_reply_is_lost():
    import httpx

    from hqgm.relay import relay_call
    lost = await relay_call("http://x/mcp", "use_item", {}, _fake_upstream(httpx.ReadTimeout("slow")))
    assert lost.is_error and "MAY have been applied" in lost.content[0].text and "expect_rev" in lost.content[0].text
    down = await relay_call("http://x/mcp", "use_item", {},
                            _fake_upstream(connect_error=httpx.ConnectError("refused")))
    assert down.is_error and "not reachable" in down.content[0].text
    # A refused connection on the call itself (the server stopped after initialize) never reached it either.
    gone = await relay_call("http://x/mcp", "use_item", {}, _fake_upstream(httpx.ConnectError("refused")))
    assert "not reachable" in gone.content[0].text


async def test_place_monster_lists_every_monster_type_from_the_roster():
    """Issue #122: the type list was typed by hand and had missed dread_sorcerer."""
    from hqgm import roster
    tools = {t.name: t for t in await build_mcp(DocStore(None), ROOT / "data" / "cards.json").list_tools()}
    desc = tools["place_monster"].description
    assert all(t in desc for t in roster.monster_types()) and "dread_sorcerer" in desc
