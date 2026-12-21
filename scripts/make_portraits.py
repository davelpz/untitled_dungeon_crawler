"""Photograph every figure's portrait from its 3D model into web/portraits/<id>.webp (issue #106).

The phone page (web/phone.html) shows the heroes and monsters as portraits, like the board's 3D HUD, but it loads
no 3D at all: no three.js, no models (a phone on the home network should open in a second). So the portraits are
made once, here, by the board itself: this opens the board of a running server in a headless browser, asks the 3D
view's portrait maker (``b3d.portrait``, web/js/board3d/portraits.js: the same camera and lights as the HUD) for
each figure in web/models/models.json, and saves the pictures as WebP files.

Run it after adding or changing a figure model (CLAUDE.md, "Adding a 3D model"), with the server running:

    .venv\\Scripts\\python -m hqgm                       # in another terminal (any save will do)
    .venv\\Scripts\\python scripts\\make_portraits.py      # all figures
    .venv\\Scripts\\python scripts\\make_portraits.py orc dwarf --url http://127.0.0.1:8766/

It needs Playwright (the dev dependencies) and a browser it can drive (its own Chromium, Edge or Chrome). The
board is opened on the title screen and changes nothing in the game.
"""

from __future__ import annotations

import argparse
import base64
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MODELS = ROOT / "web" / "models" / "models.json"
OUT = ROOT / "web" / "portraits"
WIDTH, HEIGHT = 320, 384          # big enough for the phone's largest portrait (the attacker) on a sharp screen
QUALITY = 0.86

# In the page: the board's PNG portrait, re-encoded as WebP (a fifth of the size) through a canvas.
SHOOT = """async ([id, w, h, q]) => {
  const url = await window.b3d.portrait(id, w, h);
  if (!url) return null;
  const img = new Image();
  img.src = url;
  await img.decode();
  const c = document.createElement("canvas");
  c.width = w; c.height = h;
  c.getContext("2d").drawImage(img, 0, 0);
  return c.toDataURL("image/webp", q);
}"""


def figure_ids() -> list[str]:
    return list(json.loads(MODELS.read_text(encoding="utf-8"))["figures"])


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("ids", nargs="*", help="figure ids (default: every figure in models.json)")
    ap.add_argument("--url", default="http://127.0.0.1:8765/", help="the running board (default %(default)s)")
    args = ap.parse_args()
    ids = args.ids or figure_ids()
    unknown = sorted(set(ids) - set(figure_ids()))
    if unknown:
        print(f"no model in models.json for: {', '.join(unknown)}", file=sys.stderr)
        return 2
    from playwright.sync_api import sync_playwright

    OUT.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = None
        for kw in ({}, {"channel": "msedge"}, {"channel": "chrome"}):
            try:
                # SwiftShader gives a headless browser WebGL, which the portrait maker draws with.
                browser = p.chromium.launch(args=["--enable-unsafe-swiftshader", "--use-angle=swiftshader"], **kw)
                break
            except Exception:
                continue
        if browser is None:
            print("Playwright found no Chromium, Edge or Chrome (try: playwright install chromium)", file=sys.stderr)
            return 1
        page = browser.new_context(viewport={"width": 1280, "height": 800}).new_page()
        # The 3D view loads the models; the title screen stays up, so nothing in the game is touched.
        page.add_init_script("localStorage.setItem('bs.boardView', '3d')")
        page.goto(args.url)
        page.wait_for_function("() => window.b3d && window.b3d.portrait", timeout=120_000)
        failed = []
        for fid in ids:
            url = page.evaluate(SHOOT, [fid, WIDTH, HEIGHT, QUALITY])
            if not url or not url.startswith("data:image/webp"):
                failed.append(fid)
                print(f"{fid}: no portrait (the model did not load, or this browser cannot write WebP)")
                continue
            data = base64.b64decode(url.split(",", 1)[1])
            (OUT / f"{fid}.webp").write_bytes(data)
            print(f"{fid}: {len(data) // 1024} KB")
        browser.close()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
