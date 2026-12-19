"""Generate crisp 250x350 SVG card faces in web/cards/ directly from data/cards.json.

Preserves existing vector icons from web/cards/ where cards already have art, supplies bespoke vector icons
for all new Untitled Dungeon Crawler cards (5 new spells, 8 hero abilities, 9 new armory items), and writes
up-to-date GDD v1.4 rules text and footer stats onto every card.

Run:
    .\\.venv\\Scripts\\python scripts/make_cards.py
"""

from __future__ import annotations

import html
import json
import re
import textwrap
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CARDS_JSON = ROOT / "data" / "cards.json"
OUT_DIR = ROOT / "web" / "cards"

DECK_STYLE: dict[str, tuple[str, str, str]] = {
    "armory": ("#4b5560", "#e1e4e6", "ARMORY"),
    "artifacts": ("#7a4a12", "#f0dcc0", "ARTIFACT"),
    "treasure": ("#9a7212", "#f3e6bf", "TREASURE"),
    "dreadSpells": ("#4a1f4f", "#e6d6e3", "DREAD SPELL"),
}
SCHOOL_STYLE: dict[str, tuple[str, str, str]] = {
    "Fire": ("#b23a1e", "#f6d9c4", "FIRE SPELL"),
    "Water": ("#1f5f8b", "#d4e6f1", "WATER SPELL"),
    "Earth": ("#5e6b2d", "#e4e6cc", "EARTH SPELL"),
    "Air": ("#5b7f8f", "#e3eef0", "AIR SPELL"),
}
HERO_ABILITY_STYLE: dict[str, tuple[str, str, str]] = {
    "barbarian": ("#8f2424", "#f2d6d3", "BARBARIAN ABILITY"),
    "dwarf": ("#8c5818", "#f1e1c6", "DWARF ABILITY"),
    "elf": ("#28663a", "#d5eadb", "ELF ABILITY"),
    "wizard": ("#3b3f8c", "#dadaf2", "WIZARD ABILITY"),
}

# Bespoke 100x100 vector icons (rendered inside <g transform="translate(95 78) scale(0.6)">) for all new cards:
CUSTOM_ICONS: dict[str, str] = {
    # ----- 5 New Elemental Spells -----
    "spells/firebolt": (
        '<path d="M14 86 C26 68 38 56 54 42 C46 58 46 66 36 78 C28 84 20 86 14 86 Z"'
        ' fill="#f39c2b" opacity="0.85"/>'
        '<path d="M22 78 C36 58 56 36 86 14 C78 40 62 62 42 74 C34 78 26 80 22 78 Z"'
        ' fill="#d9451e" stroke="#2b2118" stroke-width="2" stroke-linejoin="round"/>'
        '<path d="M40 62 C52 48 66 34 80 20 C72 38 60 52 46 62 Z" fill="#ffd666"/>'
        '<circle cx="24" cy="64" r="3.5" fill="#f39c2b"/>'
        '<circle cx="38" cy="84" r="3" fill="#d9451e"/>'
        '<circle cx="64" cy="66" r="2.5" fill="#f39c2b"/>'
    ),
    "spells/fireball": (
        '<path d="M50 6 L58 22 L76 14 L70 32 L90 36 L76 50 L92 64 L72 68 L78 86 L58 78'
        ' L50 94 L42 78 L22 86 L28 68 L8 64 L24 50 L10 36 L30 32 L24 14 L42 22 Z"'
        ' fill="#d9451e" stroke="#2b2118" stroke-width="1.8" stroke-linejoin="round"/>'
        '<circle cx="50" cy="50" r="24" fill="#f58d22"/>'
        '<circle cx="50" cy="50" r="14" fill="#ffe074"/>'
        '<circle cx="46" cy="45" r="5" fill="#fff8d6" opacity="0.85"/>'
    ),
    "spells/frost-dart": (
        '<path d="M88 12 L62 52 L54 44 L88 12 Z"'
        ' fill="#a8e2ff" stroke="#184768" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M88 12 L48 38 L54 44 L88 12 Z"'
        ' fill="#5bb5e8" stroke="#184768" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M54 44 L20 80 L38 68 L44 74 L58 54 Z"'
        ' fill="#2c7fb8" stroke="#184768" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M36 44 L28 36 M46 32 L42 22 M64 62 L74 68 M54 72 L58 82"'
        ' stroke="#1f5f8b" stroke-width="3" stroke-linecap="round"/>'
        '<circle cx="26" cy="56" r="3" fill="#8fd4ff"/>'
        '<circle cx="72" cy="46" r="3" fill="#8fd4ff"/>'
    ),
    "spells/stone-fist": (
        '<path d="M22 44 L22 24 C22 18 32 18 32 24 L32 40 L34 18 C34 12 45 12 45 18'
        ' L45 38 L47 16 C47 10 58 10 58 16 L58 38 L61 22 C61 16 72 16 72 22 L72 44'
        ' L79 38 C85 38 86 48 80 54 L70 72 L66 88 L30 88 L26 72 L18 54 C16 48 18 44 22 44 Z"'
        ' fill="#8c9178" stroke="#2b2118" stroke-width="2.2" stroke-linejoin="round"/>'
        '<path d="M30 50 L44 56 L54 48 L66 56"'
        ' fill="none" stroke="#2b2118" stroke-width="2.2" stroke-linejoin="round"/>'
        '<path d="M38 64 L48 74 L58 68 M48 74 L46 84"'
        ' fill="none" stroke="#474d35" stroke-width="2.2" stroke-linecap="round"/>'
        '<path d="M26 26 L26 38 M39 18 L39 36 M52 16 L52 36 M66 22 L66 38"'
        ' stroke="#b9bfa4" stroke-width="2" stroke-linecap="round"/>'
    ),
    "spells/wind-blast": (
        '<path d="M12 28 C30 22 50 22 68 32 C76 36 80 28 74 20 C68 13 56 16 56 24"'
        ' fill="none" stroke="#3f6a7d" stroke-width="6" stroke-linecap="round"/>'
        '<path d="M10 50 C34 46 58 46 82 50"'
        ' fill="none" stroke="#5b7f8f" stroke-width="7" stroke-linecap="round"/>'
        '<path d="M72 38 L88 50 L72 62"'
        ' fill="none" stroke="#2b2118" stroke-width="4.5" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M14 72 C34 78 54 78 70 68 C78 63 82 72 75 80 C68 87 56 83 58 75"'
        ' fill="none" stroke="#3f6a7d" stroke-width="6" stroke-linecap="round"/>'
    ),

    # ----- 8 New Hero Abilities -----
    "abilities/cleave": (
        '<path d="M14 76 C18 30 54 10 88 22 C66 26 42 42 32 78 Z"'
        ' fill="#c93b2b" opacity="0.35"/>'
        '<path d="M16 74 C22 36 52 16 86 24 C66 30 48 48 38 74 Z"'
        ' fill="#d9dee3" stroke="#2b2118" stroke-width="2" stroke-linejoin="round"/>'
        '<path d="M18 76 L72 24" stroke="#8f2424" stroke-width="3.5" stroke-linecap="round"/>'
        '<path d="M68 58 L76 46 L82 60 L92 54 L80 68 L88 78 L74 72 L66 84 L66 70 L54 68 Z"'
        ' fill="#f3b63a" stroke="#2b2118" stroke-width="1.5"/>'
    ),
    "abilities/reckless-strike": (
        '<path d="M50 8 L62 28 L82 22 L72 42 L90 54 L70 62 L76 82 L50 70'
        ' L24 82 L30 62 L10 54 L28 42 L18 22 L38 28 Z" fill="#c93b2b" opacity="0.28"/>'
        '<path d="M24 14 C36 22 44 34 50 48 C56 34 64 22 76 14 L80 42'
        ' C68 48 60 54 50 62 C40 54 32 48 20 42 Z"'
        ' fill="#c9d0d6" stroke="#2b2118" stroke-width="2" stroke-linejoin="round"/>'
        '<rect x="46" y="18" width="8" height="74" rx="2.5"'
        ' fill="#6b3f1f" stroke="#2b2118" stroke-width="1.8"/>'
        '<path d="M24 22 L36 36 M76 22 L64 36" stroke="#fff" stroke-width="2" opacity="0.7"/>'
        '<path d="M36 88 L50 76 L64 88" fill="none" stroke="#8f2424" stroke-width="4" stroke-linecap="round"/>'
    ),
    "abilities/dungeon-delver": (
        '<circle cx="50" cy="52" r="24" fill="#a8762c" stroke="#2b2118" stroke-width="2"/>'
        '<circle cx="50" cy="52" r="11" fill="#f1e1c6" stroke="#2b2118" stroke-width="2"/>'
        '<g fill="#a8762c" stroke="#2b2118" stroke-width="1.8">'
        '<rect x="45" y="18" width="10" height="12" rx="2"/>'
        '<rect x="45" y="74" width="10" height="12" rx="2"/>'
        '<rect x="16" y="47" width="12" height="10" rx="2"/>'
        '<rect x="72" y="47" width="12" height="10" rx="2"/>'
        '</g>'
        '<path d="M18 82 L76 24 L84 30 L76 38"'
        ' fill="none" stroke="#4b5560" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>'
        '<path d="M20 22 L80 82" stroke="#d4a72c" stroke-width="4.5" stroke-linecap="round"/>'
        '<circle cx="20" cy="22" r="6" fill="#d4a72c" stroke="#2b2118" stroke-width="1.8"/>'
    ),
    "abilities/shield-bash": (
        '<path d="M22 18 L66 18 L66 52 C66 72 44 86 44 86 C44 86 22 72 22 52 Z"'
        ' fill="#8c5818" stroke="#2b2118" stroke-width="2.2" stroke-linejoin="round"/>'
        '<path d="M28 24 L60 24 L60 51 C60 66 44 77 44 77 C44 77 28 66 28 51 Z"'
        ' fill="#c99b49" stroke="#2b2118" stroke-width="1.5"/>'
        '<circle cx="44" cy="48" r="8" fill="#d9dee3" stroke="#2b2118" stroke-width="1.8"/>'
        '<path d="M74 30 L88 24 M76 48 L92 48 M74 66 L88 72"'
        ' stroke="#8c5818" stroke-width="4.5" stroke-linecap="round"/>'
    ),
    "abilities/nimble-step": (
        '<path d="M10 68 Q24 62 36 68 M8 78 Q22 74 34 80"'
        ' fill="none" stroke="#28663a" stroke-width="3.5" stroke-linecap="round"/>'
        '<path d="M40 24 L58 24 L58 58 L82 64 C88 66 88 78 80 80 L38 80 C34 80 32 76 32 72 L36 30 Z"'
        ' fill="#4f7c46" stroke="#2b2118" stroke-width="2" stroke-linejoin="round"/>'
        '<path d="M36 30 L60 30 L60 38 L35 38 Z" fill="#d4a72c" stroke="#2b2118" stroke-width="1.5"/>'
        '<path d="M34 46 C18 42 14 28 24 18 C28 26 34 32 42 36 C32 36 24 38 22 44 Z"'
        ' fill="#f7f1d5" stroke="#2b2118" stroke-width="1.8" stroke-linejoin="round"/>'
    ),
    "abilities/piercing-shot": (
        '<path d="M56 16 L76 26 L74 74 L54 84 L48 64 L54 50 L48 36 Z"'
        ' fill="#8b96a0" stroke="#2b2118" stroke-width="2" stroke-linejoin="round"/>'
        '<path d="M62 28 L56 44 L66 56 L58 72" fill="none" stroke="#2b2118" stroke-width="2"/>'
        '<path d="M10 50 L86 50" stroke="#28663a" stroke-width="5" stroke-linecap="round"/>'
        '<path d="M76 40 L94 50 L76 60 L81 50 Z"'
        ' fill="#d9dee3" stroke="#2b2118" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M10 50 L22 40 L26 40 L18 50 L26 60 L22 60 Z"'
        ' fill="#f3b63a" stroke="#2b2118" stroke-width="1.5"/>'
    ),
    "abilities/arcane-focus": (
        '<circle cx="50" cy="50" r="34" fill="none" stroke="#3b3f8c" stroke-width="3" stroke-dasharray="10 6"/>'
        '<circle cx="50" cy="50" r="24" fill="none" stroke="#6c72cc" stroke-width="2"/>'
        '<path d="M50 8 L50 22 M50 78 L50 92 M8 50 L22 50 M78 50 L92 50"'
        ' stroke="#3b3f8c" stroke-width="3.5" stroke-linecap="round"/>'
        '<polygon points="50,24 66,50 50,76 34,50"'
        ' fill="#7c8cff" stroke="#2b2118" stroke-width="2" stroke-linejoin="round"/>'
        '<polygon points="50,24 66,50 50,50" fill="#c5ceff"/>'
        '<circle cx="50" cy="50" r="5" fill="#fff"/>'
    ),
    "abilities/arcane-surge": (
        '<path d="M50 8 L58 34 L86 24 L68 48 L92 64 L62 64 L66 92 L50 70'
        ' L34 92 L38 64 L8 64 L32 48 L14 24 L42 34 Z"'
        ' fill="#5b63c9" stroke="#2b2118" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M54 22 L38 52 L52 52 L44 78 L64 46 L50 46 Z"'
        ' fill="#ffe270" stroke="#2b2118" stroke-width="1.8" stroke-linejoin="round"/>'
    ),

    # ----- 9 New Armory Items -----
    "armory/spear": (
        '<path d="M16 86 L68 34" stroke="#7a4c24" stroke-width="6.5" stroke-linecap="round"/>'
        '<path d="M16 86 L68 34" stroke="#a66c38" stroke-width="2" stroke-linecap="round"/>'
        '<rect x="61" y="30" width="11" height="6" rx="1.5" transform="rotate(-45 66 33)"'
        ' fill="#d4a72c" stroke="#2b2118" stroke-width="1.5"/>'
        '<path d="M88 12 C78 14 68 20 62 28 L72 38 C80 32 86 22 88 12 Z"'
        ' fill="#c9d0d6" stroke="#2b2118" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M88 12 L67 33" stroke="#6f7880" stroke-width="1.8"/>'
        '<path d="M85 15 L71 29" stroke="#fff" stroke-width="1.2" opacity="0.75"/>'
    ),
    "armory/shortbow": (
        '<path d="M30 14 C72 22 72 78 30 86" fill="none" stroke="#7a4c24" stroke-width="6.5" stroke-linecap="round"/>'
        '<path d="M30 14 C70 22 70 78 30 86" fill="none" stroke="#a66c38" stroke-width="2" stroke-linecap="round"/>'
        '<line x1="30" y1="15" x2="30" y2="85" stroke="#dfd5be" stroke-width="2"/>'
        '<line x1="18" y1="50" x2="82" y2="50" stroke="#6b3f1f" stroke-width="3.5" stroke-linecap="round"/>'
        '<polygon points="88,50 74,43 77,50 74,57" fill="#c9d0d6" stroke="#2b2118" stroke-width="1.5"/>'
        '<path d="M16 50 L24 44 L29 44 L22 50 L29 56 L24 56 Z" fill="#c94b3b" stroke="#2b2118" stroke-width="1.2"/>'
    ),
    "armory/greataxe": (
        '<rect x="46" y="10" width="8" height="82" rx="3" fill="#6b3f1f" stroke="#2b2118" stroke-width="1.8"/>'
        '<path d="M46 22 C30 12 16 14 10 26 C18 36 18 48 10 58 C18 68 32 68 46 54 Z"'
        ' fill="#c9d0d6" stroke="#2b2118" stroke-width="2" stroke-linejoin="round"/>'
        '<path d="M54 22 C70 12 84 14 90 26 C82 36 82 48 90 58 C82 68 68 68 54 54 Z"'
        ' fill="#c9d0d6" stroke="#2b2118" stroke-width="2" stroke-linejoin="round"/>'
        '<path d="M16 26 C22 36 22 46 16 56 M84 26 C78 36 78 46 84 56"'
        ' fill="none" stroke="#fff" stroke-width="2" opacity="0.7"/>'
        '<rect x="43" y="28" width="14" height="20" rx="2" fill="#4b5560" stroke="#2b2118" stroke-width="1.6"/>'
        '<circle cx="50" cy="38" r="3" fill="#d4a72c"/>'
        '<path d="M46 68 L54 71 M46 74 L54 77 M46 80 L54 83" stroke="#3e2410" stroke-width="1.6"/>'
    ),
    "armory/padded-robes": (
        '<path d="M36 16 L50 24 L64 16 L84 32 L76 48 L66 42 L72 88 L28 88 L34 42 L24 48 L16 32 Z"'
        ' fill="#3e5678" stroke="#2b2118" stroke-width="2" stroke-linejoin="round"/>'
        '<path d="M38 16 Q50 32 62 16" fill="#293b54" stroke="#2b2118" stroke-width="1.6"/>'
        '<path d="M50 24 L50 88" stroke="#d4a72c" stroke-width="3"/>'
        '<rect x="33" y="50" width="34" height="7" rx="2" fill="#d4a72c" stroke="#2b2118" stroke-width="1.5"/>'
        '<path d="M36 34 L46 42 M64 34 L54 42 M34 64 L46 72 M66 64 L54 72" stroke="#617da6" stroke-width="1.6"/>'
    ),
    "armory/buckler": (
        '<circle cx="50" cy="50" r="34" fill="#8b96a0" stroke="#2b2118" stroke-width="2.2"/>'
        '<circle cx="50" cy="50" r="27" fill="#6b4423" stroke="#2b2118" stroke-width="1.8"/>'
        '<circle cx="50" cy="50" r="12" fill="#c9d0d6" stroke="#2b2118" stroke-width="1.8"/>'
        '<circle cx="47" cy="47" r="3.5" fill="#fff" opacity="0.7"/>'
        '<g fill="#d4a72c" stroke="#2b2118" stroke-width="1">'
        '<circle cx="50" cy="20" r="2.6"/><circle cx="50" cy="80" r="2.6"/>'
        '<circle cx="20" cy="50" r="2.6"/><circle cx="80" cy="50" r="2.6"/>'
        '</g>'
    ),
    "armory/leather-armor": (
        '<path d="M32 16 L42 22 L58 22 L68 16 L84 26 L78 44 L70 42 L72 82 L50 88 L28 82 L30 42 L22 44 L16 26 Z"'
        ' fill="#7c4b27" stroke="#2b2118" stroke-width="2" stroke-linejoin="round"/>'
        '<path d="M36 28 L64 28 L62 54 L38 54 Z" fill="#945c32" stroke="#2b2118" stroke-width="1.6"/>'
        '<rect x="30" y="56" width="40" height="8" rx="2" fill="#4a2c14" stroke="#2b2118" stroke-width="1.6"/>'
        '<rect x="45" y="55" width="10" height="10" rx="1.5" fill="#d4a72c" stroke="#2b2118" stroke-width="1.4"/>'
        '<g fill="#d4a72c"><circle cx="38" cy="34" r="2"/><circle cx="62" cy="34" r="2"/>'
        '<circle cx="38" cy="46" r="2"/><circle cx="62" cy="46" r="2"/></g>'
    ),
    "armory/tower-shield": (
        '<path d="M22 12 L78 12 L78 66 C78 80 64 88 50 92 C36 88 22 80 22 66 Z"'
        ' fill="#4b5560" stroke="#2b2118" stroke-width="2.2" stroke-linejoin="round"/>'
        '<path d="M28 18 L72 18 L72 64 C72 75 61 82 50 85 C39 82 28 75 28 64 Z"'
        ' fill="#8b96a0" stroke="#2b2118" stroke-width="1.6"/>'
        '<path d="M50 18 L50 85 M28 46 L72 46" stroke="#4b5560" stroke-width="6"/>'
        '<path d="M50 18 L50 85 M28 46 L72 46" stroke="#d4a72c" stroke-width="2"/>'
        '<circle cx="50" cy="46" r="7" fill="#d4a72c" stroke="#2b2118" stroke-width="1.6"/>'
    ),
    "armory/ring-of-protection": (
        '<circle cx="50" cy="56" r="28" fill="none" stroke="#d4a72c" stroke-width="9"/>'
        '<circle cx="50" cy="56" r="28" fill="none" stroke="#2b2118" stroke-width="1.6"/>'
        '<circle cx="50" cy="56" r="23.5" fill="none" stroke="#2b2118" stroke-width="1.4"/>'
        '<polygon points="50,12 64,26 50,38 36,26"'
        ' fill="#2c7be5" stroke="#2b2118" stroke-width="1.8" stroke-linejoin="round"/>'
        '<polygon points="50,12 64,26 50,26" fill="#8ec5ff"/>'
        '<path d="M24 24 L28 28 M76 24 L72 28 M50 4 L50 8" stroke="#2c7be5" stroke-width="2.5" stroke-linecap="round"/>'
    ),
    "armory/arcane-talisman": (
        '<path d="M26 12 Q50 32 74 12" fill="none" stroke="#d4a72c" stroke-width="3" stroke-dasharray="4 3"/>'
        '<circle cx="50" cy="56" r="26" fill="#d4a72c" stroke="#2b2118" stroke-width="2"/>'
        '<circle cx="50" cy="56" r="20" fill="#4f3b8c" stroke="#2b2118" stroke-width="1.5"/>'
        '<polygon points="50,36 56,50 70,56 56,62 50,76 44,62 30,56 44,50"'
        ' fill="#c79eff" stroke="#2b2118" stroke-width="1.4"/>'
        '<circle cx="50" cy="56" r="5" fill="#fff3c4"/>'
    ),
}

ICON_FALLBACK: dict[str, str] = {
    "armory/chainmail": "armory/chain-mail",
    "armory/toolkit": "armory/tool-kit",
    "armory/potion-of-healing": "treasure/potion-of-healing",
    "armory/potion-of-strength": "treasure/potion-of-strength",
    "armory/potion-of-defense": "treasure/potion-of-defense",
    "armory/heroic-brew": "treasure/heroic-brew",
    "treasure/gold-coins": "treasure/gold",
    "treasure/gold-coins#2": "treasure/gold",
}


def card_slug(name: str) -> str:
    s = re.sub(r"\(.*?\)", "", name.lower())
    s = re.sub(r"[\u2019'!]", "", s)
    return re.sub(r"[^a-z0-9]+", "-", s).strip("-")


def load_existing_icons() -> dict[str, str]:
    """Read inner SVG vector icon markup from every existing file in web/cards/."""
    icons: dict[str, str] = {}
    pat = re.compile(r'<g transform="translate\(95 78\) scale\(0\.6\)"[^>]*>(.*?)</g>\s*\n<g font-family', re.S)
    for f in sorted(OUT_DIR.glob("*/*.svg")):
        m = re.match(r"^(.*)-(\d{4})(?:-(\d+))?$", f.stem)
        if not m:
            continue
        key = f"{f.parent.name}/{m.group(1)}" + (f"#{m.group(3)}" if m.group(3) else "")
        hit = pat.search(f.read_text(encoding="utf-8"))
        if hit and key not in icons:
            icons[key] = hit.group(1)
    return icons


def resolve_icon(key: str, existing: dict[str, str]) -> str:
    if key in CUSTOM_ICONS:
        return CUSTOM_ICONS[key]
    if key in existing:
        return existing[key]
    fb = ICON_FALLBACK.get(key)
    if fb and fb in existing:
        return existing[fb]
    base = key.split("#")[0]
    if base in existing:
        return existing[base]
    raise KeyError(f"No vector icon found for {key!r}")


def _spell_footer(card: dict[str, Any]) -> str:
    cd = f"CD {card.get('cooldown', 1)}T"
    school = card.get("school", "")
    if card.get("offensive"):
        dmg = f"{card.get('power', 1)}d6"
        extra = " AoE (Ignores Armor)" if card.get("aoe") else (" (Ignores Armor)" if card.get("ignoresArmor") else "")
        return f"{school} · {cd} · {dmg}{extra}"
    if card.get("heal"):
        return f"{school} · {cd} · Heal {card['heal']} HP"
    if card.get("actionsPenalty"):
        return f"{school} · {cd} · -1 Action"
    if card.get("armorBonus"):
        return f"{school} · {cd} · +{card['armorBonus']} Armor"
    return f"{school} · {cd} · Target: {card.get('target', 'hero')}"


def _ability_footer(card: dict[str, Any]) -> str:
    hero = str(card.get("hero", "")).title()
    if card.get("passive"):
        return f"{hero} · Passive · 0T CD"
    if card.get("trigger"):
        return f"{hero} · Trigger · 0T CD"
    return f"{hero} · 1 Action · CD {card.get('cooldown', 0)}T"


def _consumable_summary(card: dict[str, Any]) -> str:
    if card.get("heal"):
        return f"Heal {card['heal']} HP · 1A"
    if card.get("extraAttack"):
        return "Free · +1 Attack"
    if card.get("powerBonus"):
        return f"Free · +{card['powerBonus']}d6 Pwr"
    if card.get("evasionBonus"):
        return f"Free · +{card['evasionBonus']} Eva +{card.get('armorBonus', 0)} Arm"
    return "Consumable"


def _armory_footer(card: dict[str, Any]) -> str:
    parts: list[str] = []
    cat = card.get("category")
    if cat == "weapon":
        parts.extend([f"+{card.get('accuracy', 0)} Acc", f"+{card.get('power', 0)}d6 Pwr"])
        for flag, label in (("twoHanded", "2H"), ("ranged", "Ranged"), ("diagonal", "Diagonal"), ("thrown", "Thrown")):
            if card.get(flag):
                parts.append(label)
    elif cat in ("armor", "shield", "accessory"):
        if card.get("spellBonusToggle"):
            parts.append("Toggle +1 Acc / +1d6 Pwr")
        else:
            for k, lbl in (("evasion", "Eva"), ("armor", "Arm"), ("movement", "Mv")):
                if card.get(k):
                    parts.append(f"{card[k]:+d} {lbl}")
    elif cat == "gear":
        parts.append("Disarm 4–6")
    elif cat == "consumable":
        parts.append(_consumable_summary(card))
    if card.get("cost") is not None:
        parts.append(f"{card['cost']}g")
    return " · ".join(parts)


def _treasure_footer(card: dict[str, Any]) -> str:
    t = card.get("type")
    if t == "gold":
        return f"{card.get('gold', 0)} Gold · Keep"
    if t == "potion":
        return f"{_consumable_summary(card)} · Keep"
    if t == "wandering_monster":
        return "Immediate Attack · Reshuffle"
    if t == "hazard":
        return "1 Dmg (Ignores Armor) · Reshuffle"
    return "Treasure"


def _dread_footer(card: dict[str, Any]) -> str:
    tgt = str(card.get("target", "hero")).title()
    if card.get("power"):
        return f"Target: {tgt} · {card['power']}d6 (Ignores Armor)"
    if card.get("actionsPenalty"):
        return f"Target: {tgt} · -1 Action"
    return f"Target: {tgt}"


def _artifact_footer(card: dict[str, Any]) -> str:
    parts: list[str] = []
    if card.get("accuracy") or card.get("power"):
        parts.append(f"+{card.get('accuracy', 0)} Acc · +{card.get('power', 0)}d6 Pwr")
        if card.get("powerVs"):
            vs, val = next(iter(card["powerVs"].items()))
            parts.append(f"+{val}d6 vs {vs.title()}")
        if card.get("twiceVs"):
            parts.append(f"+1 Atk vs {card['twiceVs'].title()}")
    elif card.get("armor") or card.get("evasion"):
        if card.get("evasion"):
            parts.append(f"+{card['evasion']} Eva")
        if card.get("armor"):
            parts.append(f"+{card['armor']} Arm")
        if card.get("spellAccuracyBonus"):
            parts.append(f"+{card['spellAccuracyBonus']} Spell Acc")
    elif card.get("hpBonus"):
        parts.append(f"+{card['hpBonus']} Max HP")
    else:
        parts.append("Artifact Relic")
    return " · ".join(parts)


FOOTERS = {
    "spells": _spell_footer,
    "abilities": _ability_footer,
    "armory": _armory_footer,
    "treasure": _treasure_footer,
    "dreadSpells": _dread_footer,
    "artifacts": _artifact_footer,
}


def render_svg(
    title: str,
    banner: str,
    hdr: str,
    box: str,
    icon_markup: str,
    body_text: str,
    footer: str,
    grad_id: str,
    year: int = 2021,
) -> str:
    title_size = 17 if len(title) <= 17 else (15.5 if len(title) <= 21 else 14)

    width, font_size, line_step = 36, 11.0, 13.75
    lines = textwrap.wrap(body_text.strip(), width=width)
    if len(lines) > 9:
        width, font_size, line_step = 40, 10.0, 12.5
        lines = textwrap.wrap(body_text.strip(), width=width)
    if len(lines) > 10:
        width, font_size, line_step = 43, 9.4, 11.8
        lines = textwrap.wrap(body_text.strip(), width=width)

    y0 = 171.0
    text_lines = "\n".join(
        f'<text x="27" y="{y0 + i * line_step:.1f}" font-size="{font_size:.1f}">{html.escape(line)}</text>'
        for i, line in enumerate(lines)
    )
    foot_size = 10.0 if len(footer) <= 31 else (9.0 if len(footer) <= 37 else 8.2)
    t_esc, b_esc, f_esc = html.escape(title), html.escape(banner), html.escape(footer)

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 250 350" width="250" height="350">\n'
        f"<title>{t_esc}</title>\n"
        "<defs>\n"
        f' <radialGradient id="{grad_id}" cx="50%" cy="40%" r="75%">\n'
        '  <stop offset="0" stop-color="#fbf3dc"/>'
        '<stop offset="0.7" stop-color="#f0e1b8"/>'
        '<stop offset="1" stop-color="#d9c08a"/>\n'
        " </radialGradient>\n"
        "</defs>\n"
        '<rect x="1" y="1" width="248" height="348" rx="14" fill="#2b2118"/>\n'
        f'<rect x="10" y="10" width="230" height="330" rx="8" fill="url(#{grad_id})"/>\n'
        f'<rect x="10" y="10" width="230" height="22" rx="8" fill="{hdr}"/>\n'
        f'<rect x="10" y="22" width="230" height="10" fill="{hdr}"/>\n'
        '<text x="125.0" y="25.5" font-size="9" fill="#fff" text-anchor="middle"'
        f' letter-spacing="2" font-family="Georgia, serif">{b_esc}</text>\n\n'
        f'<text x="125.0" y="58" font-size="{title_size}" text-anchor="middle" font-weight="bold"'
        f' fill="#2b2118" font-family="Georgia, serif">{t_esc}</text>\n'
        f'<rect x="27" y="68" width="196" height="80" rx="6" fill="{box}" stroke="{hdr}" stroke-width="1.5"/>\n'
        f'<g transform="translate(95 78) scale(0.6)" fill="{hdr}" color="{hdr}">{icon_markup}</g>\n'
        '<g font-family="Georgia, serif" fill="#2b2118">\n'
        f"{text_lines}\n"
        "</g>\n"
        f'<line x1="27" y1="304" x2="223" y2="304" stroke="{hdr}" stroke-width="1"/>\n'
        f'<text x="125.0" y="319" font-size="{foot_size}" text-anchor="middle" fill="{hdr}"'
        f' font-weight="bold" font-family="Georgia, serif">{f_esc}</text>\n'
        '<text x="125.0" y="333" font-size="7.5" text-anchor="middle" fill="#6b5a40"'
        f' font-family="Georgia, serif">{year}</text>\n'
        "</svg>\n"
    )


def main() -> None:
    data = json.loads(CARDS_JSON.read_text(encoding="utf-8"))
    existing = load_existing_icons()
    written: list[str] = []

    def write_card(
        deck: str, filename: str, title: str, hdr: str, box: str, banner: str,
        icon_key: str, text: str, footer: str, grad_id: str, year: int = 2021,
    ) -> None:
        dest = OUT_DIR / deck / filename
        dest.parent.mkdir(parents=True, exist_ok=True)
        svg = render_svg(title, banner, hdr, box, resolve_icon(icon_key, existing), text, footer, grad_id, year)
        dest.write_text(svg, encoding="utf-8")
        written.append(f"{deck}/{filename}")

    for c in data["spells"]:
        slug, year = card_slug(c["name"]), int(c.get("year") or 2021)
        hdr, box, banner = SCHOOL_STYLE[c["school"]]
        write_card("spells", f"{slug}-{year}.svg", c["name"], hdr, box, banner, f"spells/{slug}",
                   c["text"], FOOTERS["spells"](c), f"p{c['school']}", year)

    for c in data["abilities"]:
        slug, year = card_slug(c["name"]), int(c.get("year") or 2021)
        hdr, box, banner = HERO_ABILITY_STYLE[c["hero"]]
        write_card("abilities", f"{slug}-{year}.svg", c["name"], hdr, box, banner, f"abilities/{slug}",
                   c["text"], FOOTERS["abilities"](c), f"pAb{c['hero']}", year)

    hdr, box, banner = DECK_STYLE["armory"]
    for c in data["armory"]:
        slug, year = card_slug(c["name"]), int(c.get("year") or 2021)
        foot = FOOTERS["armory"](c)
        write_card("armory", f"{slug}-{year}.svg", c["name"], hdr, box, banner, f"armory/{slug}",
                   c["text"], foot, "parmory", year)
        if slug == "chainmail":
            write_card("armory", f"chain-mail-{year}.svg", c["name"], hdr, box, banner, "armory/chainmail",
                       c["text"], foot, "parmory", year)
        elif slug == "toolkit":
            write_card("armory", f"tool-kit-{year}.svg", c["name"], hdr, box, banner, "armory/toolkit",
                       c["text"], foot, "parmory", year)

    hdr, box, banner = DECK_STYLE["treasure"]
    for c in data["treasure"]:
        slug, variant, year = card_slug(c["name"]), c.get("variant"), int(c.get("year") or 2021)
        foot = FOOTERS["treasure"](c)
        if slug == "gold-coins" and variant == "15":
            for fname in (f"gold-coins-{year}.svg", f"gold-{year}.svg"):
                write_card("treasure", fname, "Gold Coins (15)", hdr, box, banner, "treasure/gold-coins",
                           c["text"], foot, "ptreasure", year)
        elif slug == "gold-coins" and variant == "25":
            write_card("treasure", f"gold-coins-{year}-2.svg", "Gold Coins (25)", hdr, box, banner,
                       "treasure/gold-coins#2", c["text"], foot, "ptreasure", year)
        elif slug == "hazard" and variant == "pit":
            write_card("treasure", f"hazard-{year}.svg", "Hazard! (Pit)", hdr, box, banner, "treasure/hazard",
                       c["text"], foot, "ptreasure", year)
        elif slug == "hazard" and variant == "arrow":
            write_card("treasure", f"hazard-{year}-2.svg", "Hazard! (Arrow)", hdr, box, banner, "treasure/hazard#2",
                       c["text"], foot, "ptreasure", year)
        else:
            write_card("treasure", f"{slug}-{year}.svg", c["name"], hdr, box, banner, f"treasure/{slug}",
                       c["text"], foot, "ptreasure", year)

    for deck in ("dreadSpells", "artifacts"):
        hdr, box, banner = DECK_STYLE[deck]
        for c in data[deck]:
            slug, year = card_slug(c["name"]), int(c.get("year") or 2021)
            write_card(deck, f"{slug}-{year}.svg", c["name"], hdr, box, banner, f"{deck}/{slug}",
                       c["text"], FOOTERS[deck](c), f"p{deck}", year)

    print(f"Generated {len(written)} card SVGs in {OUT_DIR}")


if __name__ == "__main__":
    main()
