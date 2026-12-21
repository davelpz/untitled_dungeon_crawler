"""Smoke test for a running server:  python scripts/smoke_mcp.py [http://127.0.0.1:8765/mcp]

Connects as an MCP client, lists the tools, reads game/state, rolls dice and writes one log line.
Watch the board: a red Malakor line should appear in the log.
"""

import asyncio
import json
import sys

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8765/mcp"


def payload(result):
    if getattr(result, "structuredContent", None):
        return result.structuredContent
    return json.loads(result.content[0].text)


async def main() -> None:
    async with streamable_http_client(URL) as streams:
        async with ClientSession(streams[0], streams[1]) as s:
            await s.initialize()
            print("tools:", ", ".join(t.name for t in (await s.list_tools()).tools))
            state = payload(await s.call_tool("get_doc", {"path": "game/state"}))
            if not state["exists"]:
                print("game/state does not exist yet: open the board in a browser first.")
                return
            print("round", state["data"]["round"], "phase", state["data"]["phase"], "version", state["version"])
            print("dice:", payload(await s.call_tool("roll_dice", {"d20": 1, "d6": 2})))
            log = state["data"].get("log", []) + [{"r": state["data"]["round"], "m": "Malakor stirs (smoke test).", "z": True}]
            print("write:", payload(await s.call_tool("write_doc", {"path": "game/state", "data": {"log": log},
                                                                    "if_version": state["version"]})))


asyncio.run(main())
