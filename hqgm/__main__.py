"""Start the Blade & Sorcery table:  python -m hqgm  [--port 8765] [--open] [--save FILE]

Saves: without ``--save`` the campaigns are kept side by side in saves/campaigns/ (hqgm.slots, issue #66) and the
one played last opens. The first start moves an old saves/session.json and saves/history/ into a slot.
``--save FILE`` plays that one file instead, with its backups beside it in history/ (no slots).

Also the maintenance entry points for saves (on the campaign played last, or on ``--save FILE``):
    python -m hqgm --list-backups            show its round backups
    python -m hqgm --restore <file> [--open] make a backup the current save, then start as usual
    python -m hqgm --campaign <slug> ...     the same on another campaign slot (it then opens)

A save that cannot be read stops the start with a message that names its newest backup and the command that
restores it, never a traceback, and the file is not touched (issue #114). So does a save written by a newer
version of the game: older code never plays it (issue #125).

This module only parses arguments and starts uvicorn. The app lives in hqgm.server, backups in
hqgm.backups, the slots in hqgm.slots.
"""

from __future__ import annotations

import argparse
import logging
import socket
import sys
import threading
import webbrowser
from pathlib import Path

import uvicorn

from . import backups
from .migrations import SaveTooNew, check_save
from .server import LOCAL_HOSTS, SAVES, create_app
from .slots import Slots
from .store import SaveUnreadable
from .version import build_label


def _network_address() -> str:
    """This computer's address on the home network. Connecting a UDP socket only picks the outgoing interface;
    no packet is sent. Falls back to the host name's address (or 127.0.0.1) without a network."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("192.0.2.1", 9))      # TEST-NET-1: never routed anywhere, nothing goes out
            return str(s.getsockname()[0])
    except OSError:
        try:
            return socket.gethostbyname(socket.gethostname())
        except OSError:
            return "127.0.0.1"


def _allowed_hosts(host: str, extra: list[str]) -> list[str]:
    """The names a browser may use to reach this server (issue #116): this computer's own (LOCAL_HOSTS), the bind
    address, and when listening on every interface the computer's home-network address and name (as typed in a
    phone or another computer's browser), plus any ``--allow-host``. Every other Host header is refused, which
    is what stops a web page from reaching the server through a name of its own (DNS rebinding)."""
    names = set(LOCAL_HOSTS) | set(extra)
    if host in ("0.0.0.0", "::"):
        names.add(_network_address())
        name = socket.gethostname()
        names |= {name, name.lower(), f"{name.lower()}.local"}
        try:
            names |= set(socket.gethostbyname_ex(name)[2])
        except OSError:
            pass
    else:
        names.add(host)
    return sorted(names)


def main() -> None:
    ap = argparse.ArgumentParser(prog="hqgm", description="Blade & Sorcery table: board + game store + MCP server")
    ap.add_argument("--host", default="127.0.0.1", help="bind address: 0.0.0.0 lets other computers at home in (no password)")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--save", type=Path, default=None,
                    help="play this one save file (default: the campaign save slots in saves/campaigns/)")
    ap.add_argument("--open", action="store_true", help="open the board in the default browser")
    ap.add_argument("--restore", metavar="FILE", default=None,
                    help="restore a round backup (path, or a file name from the save's history/ folder) before starting")
    ap.add_argument("--list-backups", action="store_true", help="list round backups for this save and exit")
    ap.add_argument("--allow-host", metavar="NAME", action="append", default=[],
                    help="also answer to this host name (another name for this computer); may be given again")
    ap.add_argument("--campaign", metavar="SLUG", default=None,
                    help="open this campaign slot (a folder name in saves/campaigns/) instead of the one played last")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    # The save to list or restore: --save, or the campaign that will open (the first start moves the old
    # saves/session.json into a slot here, before anything reads it).
    slots = None if args.save else Slots(SAVES)
    if slots and args.campaign:
        if not slots.find(args.campaign):
            sys.exit(f"No campaign slot {args.campaign!r}. The slots are: "
                     + ", ".join(s["slug"] for s in slots.slots()))
        slots.played(args.campaign)         # so it is the one that opens
    slug = slots.to_open() if slots else None
    save = args.save or (slots.save_file(slug) if slots and slug else SAVES / "session.json")

    if args.list_backups:
        files = backups.list_backups(save)
        if not files:
            print(f"No backups yet in {backups.history_dir(save)}")
        for f in files:
            print(f.name)
        return

    if args.restore:
        try:
            src = backups.resolve_backup(args.restore, save)
            safety = backups.restore(src, save)
        except (FileNotFoundError, ValueError) as e:
            sys.exit(f"restore failed: {e}")
        print(f"Restored {src.name} into {save}")
        if safety:
            print(f"The previous save was kept as {safety.name}")

    try:
        check_save(save)                    # the server would refuse it too, but with a traceback
    except SaveUnreadable as e:
        sys.exit(f"{e}\n{backups.unreadable_advice(save, slug)}")
    except SaveTooNew as e:                 # issue #125
        sys.exit(str(e))

    # Listening on every interface (--host 0.0.0.0, what scripts/run.ps1 does so another computer at home can
    # open the board): 0.0.0.0 is not an address a browser can open, so show and open this computer's own
    # address, and print the home-network one for the other computers.
    everywhere = args.host in ("0.0.0.0", "::")
    url = f"http://{'127.0.0.1' if everywhere else args.host}:{args.port}/"
    print(f"Version:    {build_label()}")
    print(f"Save:       {save}" + (f"   (campaign slot {slug}; others in {SAVES / 'campaigns'})" if slug else ""))
    print(f"Board:      {url}   (owner view: {url}#zargon)")
    print(f"MCP:        {url}mcp")
    join_url = f"http://{_network_address()}:{args.port}/phone" if everywhere else None
    if everywhere:
        print(f"Network:    http://{_network_address()}:{args.port}/   (other computers at home; no password, so"
              " only on a network you trust)")
        print(f"Phones:     {join_url}   (or scan the QR code: Phones on the board)")
    if args.open:
        threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    uvicorn.run(create_app(args.save, allowed_hosts=_allowed_hosts(args.host, args.allow_host), join_url=join_url),
                host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
