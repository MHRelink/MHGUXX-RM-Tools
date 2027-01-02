"""Declarative Monster AI specification, 16-dim combat state encoder, and soft-target teacher."""
from __future__ import annotations

import csv
import json
import math
import random
from pathlib import Path
from typing import Any

STATE_DIM = 16
STATE_NAMES: list[str] = [
    "dist_norm",       # 0: clamp(distance / 1500, 0..1)
    "angle_sin",       # 1: sin(rel_yaw_rad)
    "angle_cos",       # 2: cos(rel_yaw_rad)
    "abs_angle",       # 3: |rel_yaw_rad| / pi
    "hp_ratio",        # 4: hp / max_hp (0..1)
    "enraged",         # 5: 0 or 1
    "fatigued",        # 6: 0 or 1
    "airborne",        # 7: 0 or 1
    "part_broken",     # 8: broken_parts / 4
    "hunter_healing",  # 9: 0 or 1 (heal / sharpen / opening)
    "hunter_down",     # 10: 0 or 1 (pinned / stunned / down)
    "combo_depth",     # 11: min(combo / 4, 1)
    "time_since_big",  # 12: min(sec / 30, 1)
    "prev_move_norm",  # 13: (prev_idx + 1) / (N + 1)
    "prev_move_hit",   # 14: 0 or 1
    "phase_tier",      # 15: 0.0 (>=60% HP), 0.5 (30..60%), 1.0 (<30%)
]


def default_ai_spec(monster_id: str = "custom-wyvern", name: str = "Custom Wyvern") -> dict[str, Any]:
    """Return a ready-to-edit declarative Monster AI spec (JSON)."""
    return {
        "schema": 1,
        "monster_id": monster_id,
        "name": name,
        "species_slot": 0,
        "hidden_dims": [64, 32],
        "temperature": 0.9,
        "repeat_penalty": 0.55,
        "moves": [
            {
                "id": "bite", "action_id": 10, "name": "前咬 (Bite)",
                "min_dist": 0, "max_dist": 380, "max_angle_deg": 45,
                "enrage_weight": 1.1, "fatigue_weight": 1.3, "low_hp_weight": 1.0,
                "cooldown_sec": 2.0, "combo_from": ["claw", "step_turn"], "priority": 1.1,
            },
            {
                "id": "claw", "action_id": 14, "name": "横扫爪击 (Claw Swipe)",
                "min_dist": 0, "max_dist": 420, "max_angle_deg": 75,
                "enrage_weight": 1.2, "fatigue_weight": 1.0, "low_hp_weight": 1.1,
                "cooldown_sec": 2.5, "combo_from": ["bite"], "priority": 1.0,
            },
            {
                "id": "tail_spin", "action_id": 22, "name": "回旋甩尾 (Tail Spin)",
                "min_dist": 0, "max_dist": 520, "min_angle_deg": 55, "max_angle_deg": 180,
                "enrage_weight": 1.1, "fatigue_weight": 0.9, "low_hp_weight": 1.1,
                "cooldown_sec": 4.0, "combo_from": [], "priority": 1.3,
            },
            {
                "id": "charge", "action_id": 31, "name": "猛冲 (Charge)",
                "min_dist": 420, "max_dist": 1350, "max_angle_deg": 35,
                "enrage_weight": 1.5, "fatigue_weight": 0.7, "low_hp_weight": 1.2,
                "punish_heal": 1.6, "cooldown_sec": 5.0, "combo_from": ["roar"], "priority": 1.2,
            },
            {
                "id": "fireball", "action_id": 40, "name": "火球吐息 (Fireball)",
                "min_dist": 480, "max_dist": 1500, "max_angle_deg": 40,
                "enrage_weight": 1.3, "fatigue_weight": 0.4, "low_hp_weight": 1.3,
                "punish_heal": 1.8, "cooldown_sec": 6.0, "combo_from": ["backstep"], "priority": 1.1,
            },
            {
                "id": "step_turn", "action_id": 5, "name": "垫步转身 (Reposition Turn)",
                "min_dist": 0, "max_dist": 1500, "min_angle_deg": 60, "max_angle_deg": 180,
                "enrage_weight": 0.9, "fatigue_weight": 1.4, "low_hp_weight": 0.9,
                "cooldown_sec": 1.5, "combo_from": [], "priority": 0.85,
            },
            {
                "id": "roar", "action_id": 50, "name": "咆哮 (Roar)",
                "min_dist": 0, "max_dist": 700, "max_angle_deg": 180,
                "enrage_weight": 1.8, "fatigue_weight": 0.2, "low_hp_weight": 1.3,
                "big_move": True, "cooldown_sec": 18.0, "combo_from": [], "priority": 0.95,
            },
            {
                "id": "nova", "action_id": 68, "name": "终结大招 (Ultimate Nova)",
                "min_dist": 180, "max_dist": 950, "max_angle_deg": 90,
                "enrage_weight": 2.0, "fatigue_weight": 0.1, "low_hp_weight": 2.2,
                "big_move": True, "cooldown_sec": 24.0, "combo_from": ["roar"], "priority": 1.25,
            },
        ],
    }


def encode_state(ctx: dict[str, Any], num_moves: int = 8) -> list[float]:
    """Encode a human-readable combat state dict into the canonical 16-dim float vector."""
    dist = float(ctx.get("distance", 300.0))
    angle_deg = float(ctx.get("angle_deg", 0.0))
    rad = math.radians(angle_deg)
    hp = max(0.0, min(1.0, float(ctx.get("hp_ratio", 0.8))))
    enraged = 1.0 if ctx.get("enraged", False) else 0.0
    fatigued = 1.0 if ctx.get("fatigued", False) else 0.0
    airborne = 1.0 if ctx.get("airborne", False) else 0.0
    parts = max(0.0, min(1.0, float(ctx.get("broken_parts", 0)) / 4.0))
    heal = 1.0 if ctx.get("hunter_healing", False) else 0.0
    down = 1.0 if ctx.get("hunter_down", False) else 0.0
    combo = max(0.0, min(1.0, float(ctx.get("combo_depth", 0)) / 4.0))
    tsb = max(0.0, min(1.0, float(ctx.get("time_since_big", 15.0)) / 30.0))
    prev_idx = int(ctx.get("prev_move_idx", -1))
    prev_norm = (prev_idx + 1.0) / float(max(num_moves, 1) + 1.0)
    prev_hit = 1.0 if ctx.get("prev_move_hit", False) else 0.0
    phase = 0.0 if hp >= 0.6 else (0.5 if hp >= 0.3 else 1.0)
    return [
        max(0.0, min(1.0, dist / 1500.0)),
        math.sin(rad),
        math.cos(rad),
        min(abs(rad) / math.pi, 1.0),
        hp,
        enraged,
        fatigued,
        airborne,
        parts,
        heal,
        down,
        combo,
        tsb,
        prev_norm,
        prev_hit,
        phase,
    ]


def teacher_move_probs(spec: dict[str, Any], ctx: dict[str, Any]) -> list[float]:
    """Compute smooth soft-target action probabilities from a declarative AI spec."""
    moves = spec["moves"]
    n = len(moves)
    dist = float(ctx.get("distance", 300.0))
    abs_ang = abs(float(ctx.get("angle_deg", 0.0)))
    hp = float(ctx.get("hp_ratio", 0.8))
    enraged = bool(ctx.get("enraged", False))
    fatigued = bool(ctx.get("fatigued", False))
    airborne = bool(ctx.get("airborne", False))
    heal = bool(ctx.get("hunter_healing", False))
    tsb = float(ctx.get("time_since_big", 15.0))
    prev_idx = int(ctx.get("prev_move_idx", -1))
    prev_id = moves[prev_idx]["id"] if 0 <= prev_idx < n else None
    rep_pen = float(spec.get("repeat_penalty", 0.55))

    logits: list[float] = []
    for idx, mv in enumerate(moves):
        score = math.log(max(float(mv.get("priority", 1.0)), 0.05))
        min_d = float(mv.get("min_dist", 0.0))
        max_d = float(mv.get("max_dist", 1500.0))
        # Smooth Gaussian-like distance affinity
        if dist < min_d:
            score -= ((min_d - dist) / 180.0) ** 2 * 2.2
        elif dist > max_d:
            score -= ((dist - max_d) / 220.0) ** 2 * 2.2
        else:
            mid = 0.5 * (min_d + max_d)
            span = max(0.5 * (max_d - min_d), 150.0)
            score += 0.6 * math.exp(-0.5 * ((dist - mid) / span) ** 2)

        min_a = float(mv.get("min_angle_deg", 0.0))
        max_a = float(mv.get("max_angle_deg", 180.0))
        if abs_ang < min_a:
            score -= ((min_a - abs_ang) / 35.0) ** 2 * 1.8
        elif abs_ang > max_a:
            score -= ((abs_ang - max_a) / 35.0) ** 2 * 2.4
        else:
            score += 0.35

        if enraged:
            score += math.log(max(float(mv.get("enrage_weight", 1.0)), 0.05))
        if fatigued:
            score += math.log(max(float(mv.get("fatigue_weight", 1.0)), 0.05))
        if hp < 0.35:
            score += math.log(max(float(mv.get("low_hp_weight", 1.0)), 0.05))
        if heal and "punish_heal" in mv:
            score += math.log(max(float(mv["punish_heal"]), 0.1))
        if mv.get("airborne_only") and not airborne:
            score -= 6.0
        if mv.get("big_move") and tsb < float(mv.get("cooldown_sec", 15.0)) * 0.7:
            score -= 3.5
        if prev_id and prev_id in mv.get("combo_from", []):
            score += 0.75
        if idx == prev_idx:
            score -= rep_pen * 2.8
        logits.append(score)

    temp = max(float(spec.get("temperature", 0.9)), 0.2)
    m = max(logits)
    exps = [math.exp((x - m) / temp) for x in logits]
    s = sum(exps) + 1e-12
    return [e / s for e in exps]


def _parse_bool(val: Any) -> bool:
    if isinstance(val, bool):
        return val
    if isinstance(val, (int, float)):
        return val != 0
    return str(val).strip().lower() in ("1", "true", "yes", "y", "on")


def _load_trace_rows(trace_path: str | Path) -> list[dict[str, Any]]:
    p = Path(trace_path)
    text = p.read_text(encoding="utf-8", errors="ignore")
    suffix = p.suffix.lower()
    rows: list[dict[str, Any]] = []
    if suffix == ".csv":
        bool_cols = {"enraged", "fatigued", "airborne", "hunter_healing", "hunter_down", "prev_move_hit"}
        reader = csv.DictReader(text.splitlines())
        for raw in reader:
            row: dict[str, Any] = {}
            for k, v in raw.items():
                if not k or v is None or v == "":
                    continue
                kk = k.strip()
                vv = v.strip()
                if kk in bool_cols:
                    row[kk] = _parse_bool(vv)
                elif kk == "move_id":
                    row[kk] = vv
                else:
                    try:
                        row[kk] = int(vv) if vv.lstrip("-").isdigit() else float(vv)
                    except ValueError:
                        row[kk] = vv
            if row:
                rows.append(row)
        return rows
    stripped = text.strip()
    if stripped.startswith("["):
        arr = json.loads(stripped)
        if isinstance(arr, list):
            return [r for r in arr if isinstance(r, dict)]
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        if isinstance(row, dict):
            rows.append(row)
    return rows


def sample_training_data(
    spec: dict[str, Any],
    n_samples: int = 2400,
    trace_path: str | Path | None = None,
    trace_weight: int = 4,
    seed: int = 42,
) -> tuple[list[list[float]], list[list[float]]]:
    """Generate (state_16d, soft_target_probs) pairs from spec + optional CSV/JSONL/JSON imitation traces."""
    rng = random.Random(seed)
    moves = spec["moves"]
    n_moves = len(moves)
    xs: list[list[float]] = []
    ys: list[list[float]] = []

    for _ in range(max(0, n_samples)):
        ctx = {
            "distance": rng.uniform(0.0, 1500.0),
            "angle_deg": rng.uniform(-180.0, 180.0),
            "hp_ratio": rng.uniform(0.05, 1.0),
            "enraged": rng.random() < 0.38,
            "fatigued": rng.random() < 0.20,
            "airborne": rng.random() < 0.12,
            "broken_parts": rng.randint(0, 4),
            "hunter_healing": rng.random() < 0.15,
            "hunter_down": rng.random() < 0.10,
            "combo_depth": rng.randint(0, 3),
            "time_since_big": rng.uniform(0.0, 35.0),
            "prev_move_idx": rng.randint(-1, n_moves - 1),
            "prev_move_hit": rng.random() < 0.5,
        }
        if ctx["enraged"] and ctx["fatigued"]:
            ctx["fatigued"] = False
        xs.append(encode_state(ctx, n_moves))
        ys.append(teacher_move_probs(spec, ctx))

    # Optional Imitation Learning (Behavior Cloning) from CSV / JSONL / JSON combat traces
    if trace_path:
        id_to_idx = {m["id"]: i for i, m in enumerate(moves)}
        act_to_idx = {int(m["action_id"]): i for i, m in enumerate(moves)}
        reps = max(1, int(trace_weight))
        for row in _load_trace_rows(trace_path):
            chosen = row.get("move_id")
            idx = id_to_idx.get(chosen) if isinstance(chosen, str) else act_to_idx.get(int(row.get("action_id", -1)))
            if idx is None:
                continue
            onehot = [0.02 / n_moves] * n_moves
            onehot[idx] += 0.98
            state_vec = encode_state(row.get("state", row), n_moves)
            for _r in range(reps):
                xs.append(state_vec)
                ys.append(onehot)

    if not xs:
        raise ValueError("No training samples available (set --samples > 0 or provide valid --traces)")
    return xs, ys
