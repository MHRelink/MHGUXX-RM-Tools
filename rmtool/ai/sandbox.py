"""Offline combat sandbox to inspect & stress-test a trained Monster AI .rmnet brain."""
from __future__ import annotations

import math
import random
from pathlib import Path
from typing import Any

from ..ml.rmnet_infer import RmNet
from .spec import encode_state

DEFAULT_SCENARIOS: list[tuple[str, dict[str, Any]]] = [
    ("贴身正面 (Close Front)", {"distance": 180, "angle_deg": 10, "hp_ratio": 0.85}),
    ("近身侧后 (Close Flank/Rear)", {"distance": 240, "angle_deg": 125, "hp_ratio": 0.80}),
    ("中距发怒 (Mid Enraged)", {"distance": 650, "angle_deg": 15, "hp_ratio": 0.60, "enraged": True, "time_since_big": 25}),
    ("远距追击 (Far Pursuit)", {"distance": 1100, "angle_deg": 12, "hp_ratio": 0.70}),
    ("猎人喝药窗口 (Punish Heal)", {"distance": 720, "angle_deg": 8, "hp_ratio": 0.65, "hunter_healing": True}),
    ("低血发怒 (Low HP Enraged)", {"distance": 420, "angle_deg": 20, "hp_ratio": 0.18, "enraged": True, "time_since_big": 30}),
    ("疲劳状态 (Fatigued)", {"distance": 300, "angle_deg": 40, "hp_ratio": 0.45, "fatigued": True}),
]


def _apply_mask_and_sample(
    probs: list[float],
    prev_idx: int,
    repeat_penalty: float,
    cooldowns: list[float],
    rng: random.Random,
) -> int:
    weights: list[float] = []
    for i, p in enumerate(probs):
        w = p
        if cooldowns[i] > 0.0:
            w *= 0.05
        if i == prev_idx:
            w *= max(0.05, 1.0 - repeat_penalty)
        weights.append(w)
    tot = sum(weights)
    if tot <= 1e-12:
        return max(range(len(probs)), key=lambda i: probs[i])
    r = rng.random() * tot
    acc = 0.0
    for i, w in enumerate(weights):
        acc += w
        if r <= acc:
            return i
    return len(weights) - 1


def simulate_brain(brain_path: str | Path, steps: int = 400, seed: int = 42) -> dict[str, Any]:
    """Run canonical scenario probes + a multi-step combat loop to check balance & anti-spam."""
    net = RmNet.load(brain_path)
    if net.task != "monster_ai":
        raise ValueError(f"Expected task='monster_ai', got {net.task!r}")
    extra = net.meta.get("extra", {})
    moves = extra["moves"]
    n = len(moves)
    rep_pen = float(extra.get("repeat_penalty", 0.55))

    scenario_reports: list[dict[str, Any]] = []
    for label, ctx in DEFAULT_SCENARIOS:
        probs = net.predict(encode_state(ctx, n))
        top3 = sorted(enumerate(probs), key=lambda kv: kv[1], reverse=True)[:3]
        scenario_reports.append({
            "scenario": label,
            "top_moves": [
                {"id": moves[i]["id"], "action_id": moves[i]["action_id"], "name": moves[i]["name"], "prob": round(p, 4)}
                for i, p in top3
            ],
        })

    # Multi-step simulated combat loop
    rng = random.Random(seed)
    counts = [0] * n
    cooldowns = [0.0] * n
    prev_idx = -1
    repeats = 0
    tsb = 20.0
    timeline: list[dict[str, Any]] = []
    for step in range(steps):
        hp = max(0.05, 1.0 - step / float(max(steps, 1)))
        dist = rng.uniform(80.0, 1250.0)
        ang = rng.uniform(-160.0, 160.0)
        enraged = (step % 50) >= 22
        fatigued = (step % 90) >= 75 and not enraged
        healing = rng.random() < 0.14
        ctx = {
            "distance": dist,
            "angle_deg": ang,
            "hp_ratio": hp,
            "enraged": enraged,
            "fatigued": fatigued,
            "hunter_healing": healing,
            "time_since_big": tsb,
            "prev_move_idx": prev_idx,
        }
        probs = net.predict(encode_state(ctx, n))
        chosen = _apply_mask_and_sample(probs, prev_idx, rep_pen, cooldowns, rng)
        counts[chosen] += 1
        if chosen == prev_idx:
            repeats += 1
        if step < 80:
            timeline.append({
                "turn": step + 1,
                "distance": round(dist, 1),
                "angle_deg": round(ang, 1),
                "hp_ratio": round(hp, 3),
                "enraged": enraged,
                "fatigued": fatigued,
                "hunter_healing": healing,
                "move_id": moves[chosen]["id"],
                "move_name": moves[chosen]["name"],
                "action_id": moves[chosen]["action_id"],
                "big_move": bool(moves[chosen].get("big_move", False)),
                "prob": round(probs[chosen], 4),
            })
        prev_idx = chosen
        for j in range(n):
            cooldowns[j] = max(0.0, cooldowns[j] - 2.5)
        cooldowns[chosen] = float(moves[chosen].get("cooldown_sec", 0.0))
        tsb = 0.0 if moves[chosen].get("big_move") else min(35.0, tsb + 2.5)

    # Normalized Shannon entropy (1.0 = perfectly balanced, 0.0 = single-move spam)
    ent = 0.0
    for c in counts:
        if c > 0:
            p = c / float(steps)
            ent -= p * math.log(p)
    norm_ent = ent / math.log(max(n, 2))
    return {
        "model": net.name,
        "params": net.param_count,
        "steps": steps,
        "diversity_score": round(norm_ent, 4),
        "repeat_rate": round(repeats / float(max(steps - 1, 1)), 4),
        "move_usage": [
            {"id": moves[i]["id"], "action_id": moves[i]["action_id"], "count": counts[i], "share": round(counts[i] / float(steps), 4)}
            for i in range(n)
        ],
        "scenarios": scenario_reports,
        "timeline": timeline,
    }
