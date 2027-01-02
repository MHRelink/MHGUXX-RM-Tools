"""Compact structured MHGU/MHXX numeric encyclopedia & entity dictionary.

Used in two zero-hallucination ways:
  1. Training prior for Motion/Hitbox Anomaly AutoEncoder (Models 3 & 4):
     canonical 14-weapon motion value / frame / hitstop / sharpness distributions
     + monster archetype attack & physiology parameter distributions.
  2. Post-inference entity enrichment for Log Diagnoser (Models 1 & 4):
     translates raw emXXX monster IDs, weapon IDs (0..13), style IDs (0..5),
     and well-known Relink hook addresses into human-readable Chinese/English names.
"""
from __future__ import annotations

import re
from typing import Any

# Canonical MHGU/MHXX weapon order (matches runtime/touch_icons.c k_weapon_abbrev)
WEAPONS: dict[int, dict[str, Any]] = {
    0: {"abbr": "gs", "en": "Great Sword", "zh": "大剑", "mv": (36, 115), "frames": (32, 85), "hitstop": (4, 12), "sharp": (1, 2), "radius": (90, 190), "elem": (1.0, 2.0), "stun": (0, 22)},
    1: {"abbr": "sns", "en": "Sword & Shield", "zh": "片手剑", "mv": (12, 34), "frames": (14, 42), "hitstop": (1, 5), "sharp": (1, 1), "radius": (45, 95), "elem": (0.7, 1.2), "stun": (0, 25)},
    2: {"abbr": "hammer", "en": "Hammer", "zh": "大锤", "mv": (20, 90), "frames": (24, 72), "hitstop": (3, 10), "sharp": (1, 2), "radius": (70, 145), "elem": (1.0, 1.0), "stun": (15, 55)},
    3: {"abbr": "lance", "en": "Lance", "zh": "长枪", "mv": (18, 52), "frames": (18, 50), "hitstop": (2, 6), "sharp": (1, 1), "radius": (65, 135), "elem": (0.7, 1.0), "stun": (0, 20)},
    4: {"abbr": "hbg", "en": "Heavy Bowgun", "zh": "重弩", "mv": (8, 50), "frames": (16, 58), "hitstop": (0, 2), "sharp": (0, 0), "radius": (25, 110), "elem": (0.0, 45.0), "stun": (0, 25)},
    5: {"abbr": "lbg", "en": "Light Bowgun", "zh": "轻弩", "mv": (6, 36), "frames": (14, 48), "hitstop": (0, 2), "sharp": (0, 0), "radius": (20, 95), "elem": (0.0, 40.0), "stun": (0, 20)},
    6: {"abbr": "ls", "en": "Long Sword", "zh": "太刀", "mv": (16, 62), "frames": (20, 60), "hitstop": (2, 7), "sharp": (1, 1), "radius": (85, 175), "elem": (1.0, 1.2), "stun": (0, 0)},
    7: {"abbr": "sa", "en": "Switch Axe", "zh": "斩斧", "mv": (18, 80), "frames": (22, 68), "hitstop": (2, 8), "sharp": (1, 2), "radius": (80, 165), "elem": (1.0, 1.3), "stun": (0, 18)},
    8: {"abbr": "gl", "en": "Gunlance", "zh": "铳枪", "mv": (18, 60), "frames": (22, 68), "hitstop": (2, 8), "sharp": (1, 4), "radius": (70, 155), "elem": (1.0, 1.0), "stun": (0, 0)},
    9: {"abbr": "bow", "en": "Bow", "zh": "弓", "mv": (8, 38), "frames": (16, 54), "hitstop": (0, 2), "sharp": (0, 0), "radius": (20, 90), "elem": (0.5, 1.5), "stun": (0, 15)},
    10: {"abbr": "db", "en": "Dual Blades", "zh": "双刀", "mv": (7, 28), "frames": (12, 46), "hitstop": (1, 4), "sharp": (1, 2), "radius": (40, 88), "elem": (0.5, 0.8), "stun": (0, 0)},
    11: {"abbr": "horn", "en": "Hunting Horn", "zh": "狩猎笛", "mv": (18, 52), "frames": (24, 72), "hitstop": (3, 7), "sharp": (1, 1), "radius": (75, 155), "elem": (1.0, 1.0), "stun": (15, 35)},
    12: {"abbr": "ig", "en": "Insect Glaive", "zh": "操虫棍", "mv": (14, 48), "frames": (16, 54), "hitstop": (1, 6), "sharp": (1, 1), "radius": (65, 145), "elem": (0.7, 1.0), "stun": (0, 15)},
    13: {"abbr": "cb", "en": "Charge Blade", "zh": "盾斧", "mv": (14, 95), "frames": (18, 78), "hitstop": (2, 10), "sharp": (1, 3), "radius": (65, 170), "elem": (1.0, 1.5), "stun": (0, 45)},
}

STYLES: dict[int, tuple[str, str]] = {
    0: ("Guild", "公会风格"),
    1: ("Striker", "强袭风格"),
    2: ("Aerial", "空战风格"),
    3: ("Adept", "武士道风格"),
    4: ("Alchemy", "炼金风格"),
    5: ("Valor", "勇气风格"),
}

# Canonical monster attack archetypes (MHGU/MHXX + Frontier/Iceborne ports)
MONSTER_ARCHETYPES: list[dict[str, Any]] = [
    {"name": "wyvern_bite", "frames": (28, 55), "mv": (28, 55), "radius": (75, 145), "speed": (4, 14), "enrage": (1.10, 1.25), "knockback": (1, 2)},
    {"name": "wyvern_tailspin", "frames": (36, 70), "mv": (35, 68), "radius": (110, 220), "speed": (2, 9), "enrage": (1.10, 1.25), "knockback": (2, 3)},
    {"name": "brute_charge", "frames": (42, 95), "mv": (45, 85), "radius": (115, 210), "speed": (14, 28), "enrage": (1.12, 1.30), "knockback": (3, 4)},
    {"name": "elder_beam", "frames": (55, 120), "mv": (60, 115), "radius": (90, 240), "speed": (0, 5), "enrage": (1.08, 1.22), "knockback": (3, 4)},
    {"name": "aerial_dive", "frames": (44, 88), "mv": (50, 95), "radius": (105, 195), "speed": (16, 30), "enrage": (1.12, 1.28), "knockback": (3, 4)},
    {"name": "roar_tremor", "frames": (38, 76), "mv": (0, 12), "radius": (180, 340), "speed": (0, 3), "enrage": (1.05, 1.20), "knockback": (1, 3)},
    {"name": "quick_claw", "frames": (20, 42), "mv": (20, 42), "radius": (65, 125), "speed": (6, 16), "enrage": (1.12, 1.28), "knockback": (1, 2)},
    {"name": "zenith_nova", "frames": (65, 140), "mv": (75, 130), "radius": (160, 320), "speed": (0, 8), "enrage": (1.10, 1.25), "knockback": (4, 4)},
]

# Well-known MHGU/MHXX & Relink port monster IDs (emXXX)
MONSTER_IDS: dict[str, str] = {
    "em001": "雌火龙 (Rathian)", "em002": "雄火龙 (Rathalos)", "em003": "奇怪龙 (Khezu)",
    "em004": "铠龙 (Gravios)", "em007": "角龙 (Diablos)", "em011": "老山龙 (Lao-Shan Lung)",
    "em018": "桃毛兽王 (Congalala)", "em020": "麒麟 (Kirin)", "em024": "钢龙 (Kushala Daora)",
    "em025": "霞龙 (Chameleos)", "em027": "炎王龙 (Teostra)", "em032": "轰龙 (Tigrex)",
    "em036": "霸龙 (Akantor)", "em037": "迅龙 (Nargacuga)", "em044": "崩龙 (Ukanlos)",
    "em046": "海龙 (Lagiacrus)", "em050": "恐暴龙 (Deviljho)", "em057": "雷狼龙 (Zinogre)",
    "em058": "岚龙 (Amatsu)", "em063": "碎龙 (Brachydios)", "em071": "黑蚀龙 (Gore Magala)",
    "em072": "天廻龙 (Shagaru Magala)", "em076": "千刃龙 (Seregios)",
    "em078": "冰狐龙/移植槽 (MHFZ em078)", "em080": "电龙 (Astalos)", "em081": "巨兽 (Gammoth)",
    "em082": "泡狐龙/移植槽 (Mizutsune / em082)", "em083": "斩龙 (Glavenus)",
    "em085": "骸龙 (Nakarkos)", "em086": "天彗龙 (Valstrax)", "em087": "阁螳螂 (Ahtal-Ka)",
    "em140": "MHFZ em140 (移植怪物)", "em150": "MHFZ em150 (移植怪物)",
}

# Well-known MHGU 1.4.0 hook addresses in Relink
KNOWN_HOOKS: dict[str, str] = {
    "0x008c02a4": "FN_TOWN_DEPART (集会所任务出发 / counter-support 挂接点)",
    "0x0041e204": "FN_SEND_CHAT (局内/集会所聊天发包)",
    "0x0041e580": "FN_RECEIVE_CHAT (聊天窗口消息接收)",
    "0x00980808": "FN_BOARD_JOIN (任务板加入轮询 / V18 握手门禁)",
    "0x008439ec": "FN_GUIDE_SHOW (右下角按键提示渲染)",
    "0x00476278": "FN_MY_PLAYER (获取本地猎人指针)",
}


def enrich_log_entities(text: str) -> list[str]:
    """Extract & translate known MHGU/MHXX entities from a log snippet (zero hallucination)."""
    notes: list[str] = []
    seen: set[str] = set()
    for m in re.finditer(r"\b(em\d{3})\b", text, re.I):
        code = m.group(1).lower()
        if code in MONSTER_IDS and code not in seen:
            seen.add(code)
            notes.append(f"怪物 {code} -> {MONSTER_IDS[code]}")
    for m in re.finditer(r"\bweapon[=:\s]+(\d{1,2})\b", text, re.I):
        wid = int(m.group(1))
        if wid in WEAPONS and f"w{wid}" not in seen:
            seen.add(f"w{wid}")
            w = WEAPONS[wid]
            notes.append(f"武器 {wid} -> {w['zh']} ({w['en']})")
    for m in re.finditer(r"\bstyle[=:\s]+(\d)\b", text, re.I):
        sid = int(m.group(1))
        if sid in STYLES and f"s{sid}" not in seen:
            seen.add(f"s{sid}")
            en, zh = STYLES[sid]
            notes.append(f"风格 {sid} -> {zh} ({en})")
    for m in re.finditer(r"0x([0-9a-fA-F]{6,8})", text):
        addr = f"0x{int(m.group(1), 16):08x}"
        if addr in KNOWN_HOOKS and addr not in seen:
            seen.add(addr)
            notes.append(f"地址 {addr} -> {KNOWN_HOOKS[addr]}")
    return notes[:8]
