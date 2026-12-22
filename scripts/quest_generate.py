"""CLI helper for generating, validating, and saving procedural Blade & Sorcery quests (Phase 3 of #24).

Usage:
    python scripts/quest_generate.py --seed 42 --style classic --theme dungeon --floors 2 --out quest.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from hqgm import quests
from hqgm.generator import DIFFICULTIES, STYLES, THEMES, WIN_MODES, GenConfig, generate_quest, is_solvable


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="Generate a seeded procedural Blade & Sorcery quest JSON.")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--width", type=int, default=18)
    p.add_argument("--height", type=int, default=14)
    p.add_argument("--rooms", type=int, default=6)
    p.add_argument("--style", choices=STYLES, default="classic")
    p.add_argument("--theme", choices=THEMES, default="dungeon")
    p.add_argument("--difficulty", choices=DIFFICULTIES, default="normal")
    p.add_argument("--floors", type=int, default=1)
    p.add_argument("--win-mode", choices=WIN_MODES, default="boss")
    p.add_argument("--quest-id", type=int, default=100)
    p.add_argument("--name", type=str, default=None)
    p.add_argument("--out", type=Path, default=None, help="Write JSON to this file (default: print summary).")
    args = p.parse_args(argv)

    cfg = GenConfig(
        seed=args.seed,
        width=args.width,
        height=args.height,
        room_count=args.rooms,
        style=args.style,
        theme=args.theme,
        difficulty=args.difficulty,
        floors=args.floors,
        win_mode=args.win_mode,
        quest_id=args.quest_id,
        name=args.name,
    )
    q = generate_quest(cfg)
    errs = quests.validate(q)
    if errs:
        print("Validation errors:", file=sys.stderr)
        for e in errs:
            print(f"  - {e}", file=sys.stderr)
        return 1
    if not is_solvable(q):
        print("Generated quest failed reachability check.", file=sys.stderr)
        return 1

    text = json.dumps(q, indent=2)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
        print(f"Wrote {args.out} ({q['name']}, floors={args.floors}, seed={args.seed})")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
