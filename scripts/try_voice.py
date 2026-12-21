"""Hear a line in the board's voices, to pick voices and tune data/voices.json without playing a game.

    .venv\\Scripts\\python scripts\\try_voice.py zargon "You will never leave my dungeon."
    .venv\\Scripts\\python scripts\\try_voice.py callout "The Orc hits the Elf for 5 damage!" --voice bm_fable
    .venv\\Scripts\\python scripts\\try_voice.py story --voice bm_george bm_daniel bm_fable   (a parchment line)
    .venv\\Scripts\\python scripts\\try_voice.py --list

The first argument is a role from data/voices.json (its speed, pitch and echo are used); --voice tries other
Kokoro voices with those settings. Each clip is written to data/tts/try/ and played with the Windows player.
Needs the voice extra and the model files (scripts/get_voice.py).
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from hqgm import tts  # noqa: E402  (after the path fix above)

SAMPLE = {
    "story": "Prince Magnus has ordered that the renegade Orc Warlord, Ulag, be found and destroyed.",
    "callout": "The Orc hits the Barbarian for 5 damage! The Barbarian has 9 HP left.",
    "zargon": "Foolish heroes. You will never leave my dungeon alive.",
}


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("role", nargs="?", default="story")
    ap.add_argument("text", nargs="?")
    ap.add_argument("--voice", nargs="+", help="Kokoro voice ids to try instead of the role's own")
    ap.add_argument("--list", action="store_true", help="list the English Kokoro voices")
    ap.add_argument("--no-play", action="store_true")
    a = ap.parse_args()
    sp = tts.Speaker(cache_dir=tts.MODEL_DIR / "try" / "cache")
    if sp.unavailable_reason():
        sys.exit(sp.unavailable_reason())
    if a.list:
        voices = sp._load().get_voices()   # type: ignore[attr-defined]
        print(" ".join(v for v in sorted(voices) if v[:1] in "ab"))
        return
    if a.role not in sp.config["voices"]:
        sys.exit(f"no role {a.role!r}; roles: {', '.join(sp.roles())}")
    text = a.text or SAMPLE.get(a.role, SAMPLE["story"])
    out = tts.MODEL_DIR / "try"
    out.mkdir(parents=True, exist_ok=True)
    for v in a.voice or [sp.config["voices"][a.role]["voice"]]:
        sp.config["voices"][a.role] = {**sp.config["voices"][a.role], "voice": v}
        path = out / f"{a.role}-{v}.wav"
        path.write_bytes(sp.clip(a.role, text))
        print(path)
        if not a.no_play and hasattr(os, "startfile"):
            os.startfile(path)   # noqa: S606  (Windows: open in the default player)
            if len(a.voice or []) > 1:
                input("Enter for the next voice ")


if __name__ == "__main__":
    main()
