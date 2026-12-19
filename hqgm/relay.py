"""Stdio MCP relay for Claude Desktop setups without Node.js:  python -m hqgm.relay [URL]

Claude Desktop starts MCP servers as child processes that talk over stdin/stdout. The game server
speaks Streamable HTTP at http://127.0.0.1:8765/mcp. ``npx mcp-remote`` bridges the two and is the
recommended setup (see config/claude_desktop_config.example.json). This module is the same bridge in
Python, for machines without Node (config/claude_desktop_config.relay.example.json).

What it does: forwards ``tools/list`` and ``tools/call`` to the HTTP endpoint and passes the results
back unchanged. What it does not do: resources, prompts, sampling, or anything stateful. The tools
live only in the game server (hqgm.mcp_tools); this process holds no game state.

Each request opens a fresh HTTP session. That costs a few milliseconds on localhost and means the
relay survives the game server being restarted mid-chat: the next call simply reconnects. When the
server is down, a tool call comes back as an MCP error result telling Claude to ask Dave to start it.

A failure once the call has gone out is another matter (issue #118): the tool may have run and only the reply been
lost (a timeout, a reset while it streamed back), and several tools are not safe to repeat (a second potion, a
second monster). Then Claude is told the call MAY have been applied, to check with get_situation, and to call
again only with ``expect_rev``, which the server refuses if the game moved on.

Nothing may be printed to stdout here except MCP messages; logs go to stderr.
"""

from __future__ import annotations

import contextlib
import logging
import sys
from collections.abc import AsyncIterator, Callable
from typing import Any, cast

import anyio
import httpx
from mcp import ClientSession, types
from mcp.client.streamable_http import streamable_http_client
from mcp.server.lowlevel import Server
from mcp.server.stdio import stdio_server

from .mcp_tools import INSTRUCTIONS

DEFAULT_URL = "http://127.0.0.1:8765/mcp"
DOWN_MESSAGE = ("The Blade & Sorcery game server is not reachable at {url}. Ask Dave to start it with "
                "'python -m hqgm --open' (or scripts\\run.ps1), then call the tool again.")

MAYBE_MESSAGE = ("The game server did not answer this {tool} call, and the call MAY have been applied. Do not "
                 "simply call it again: call get_situation and check. If it was not applied, call {tool} again "
                 "with expect_rev set to the rev get_situation gives, so it can never be applied twice.")

log = logging.getLogger("hqgm.relay")


def _never_reached(e: BaseException) -> bool:
    """True when ``e`` (or every error in a group of them) is a failure to connect, so the request never reached
    the server. anyio hands errors from the client's task group over as an ExceptionGroup."""
    if isinstance(e, BaseExceptionGroup):
        return all(_never_reached(x) for x in e.exceptions)
    return isinstance(e, (httpx.ConnectError, httpx.ConnectTimeout, ConnectionRefusedError))


@contextlib.asynccontextmanager
async def upstream(url: str) -> AsyncIterator[ClientSession]:
    """One short-lived, initialized client session against the game server."""
    async with streamable_http_client(url) as streams:
        async with ClientSession(streams[0], streams[1]) as session:
            await session.initialize()
            yield session


async def relay_call(url: str, name: str, arguments: dict[str, Any],
                     connect: Callable[[str], contextlib.AbstractAsyncContextManager[Any]] = upstream) -> types.CallToolResult:
    """Call one tool on the game server and pass its result back; on a failure, an error result whose message
    says whether calling again is safe (issue #118). ``connect`` opens the session (tests give a fake one)."""
    sent = False                                # set once the tool call itself goes out (after initialize)
    try:
        async with connect(url) as s:
            sent = True
            return cast(types.CallToolResult, await s.call_tool(name, arguments))
    except Exception as e:
        log.warning("call_tool %s failed: %s", name, e)
        # Not reached: nothing ran, so calling again is safe. Otherwise it may have run.
        safe = not sent or _never_reached(e)
        text = DOWN_MESSAGE.format(url=url) if safe else MAYBE_MESSAGE.format(tool=name)
        return types.CallToolResult(is_error=True, content=[
            types.TextContent(type="text", text=text + f" ({type(e).__name__}: {e})")])


def build_relay(url: str = DEFAULT_URL) -> Server[Any]:
    """The stdio-facing server. Kept separate from main() so tests can run it over in-memory streams."""

    async def list_tools(ctx: Any, params: types.PaginatedRequestParams | None) -> types.ListToolsResult:
        try:
            async with upstream(url) as s:
                return await s.list_tools()
        except Exception as e:  # server down: no tools rather than a crash, Desktop shows the server as empty
            log.warning("list_tools failed: %s", e)
            return types.ListToolsResult(tools=[])

    async def call_tool(ctx: Any, params: types.CallToolRequestParams) -> types.CallToolResult:
        return await relay_call(url, params.name, params.arguments or {})

    return Server("heroquest", title="Blade & Sorcery Table (relay)", instructions=INSTRUCTIONS,
                  on_list_tools=list_tools, on_call_tool=call_tool)


async def _serve(url: str) -> None:
    server = build_relay(url)
    async with stdio_server() as (read, write):
        await server.run(read, write, server.create_initialization_options())


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    url = sys.argv[1] if len(sys.argv) > 1 else DEFAULT_URL
    anyio.run(_serve, url)


if __name__ == "__main__":
    main()
