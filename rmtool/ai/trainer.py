"""Monster AI policy trainer exporting compact INT8 .rmnet brains.

Uses NumPy automatically when installed (sub-second training) and falls back
to a 100% pure-Python stdlib Adam trainer so `rmtool ai train` works with
zero third-party dependencies.
"""
from __future__ import annotations

import json
import math
import random
import struct
import time
from pathlib import Path
from typing import Any

from ..ml.rmnet_infer import MAGIC, RmNet
from .spec import STATE_DIM, STATE_NAMES, sample_training_data


def _save_rmnet_pure(
    path: str | Path,
    meta: dict[str, Any],
    layers: list[tuple[str, str, list[list[float]], list[float]]],
    quant: str = "i8",
) -> int:
    """Zero-dependency .rmnet v1 writer (no NumPy required)."""
    specs: list[dict[str, Any]] = []
    blobs: list[bytes] = []
    total_params = 0
    for name, act, W, b in layers:
        out_d = len(W)
        in_d = len(W[0]) if out_d else 0
        total_params += out_d * in_d + out_d
        entry: dict[str, Any] = {"name": name, "in": in_d, "out": out_d, "act": act}
        flat_w = [v for row in W for v in row]
        if quant == "i8":
            max_abs = max((abs(v) for v in flat_w), default=1.0)
            scale = max(max_abs / 127.0, 1e-8)
            entry["scale"] = scale
            q = [max(-127, min(127, int(round(v / scale)))) for v in flat_w]
            w_bytes = struct.pack(f"<{len(q)}b", *q)
        else:
            w_bytes = struct.pack(f"<{len(flat_w)}f", *flat_w)
        b_bytes = struct.pack(f"<{len(b)}f", *b)
        blobs.append(w_bytes + b_bytes)
        specs.append(entry)

    full_meta = dict(meta)
    full_meta["version"] = 1
    full_meta["quant"] = quant
    full_meta["param_count"] = total_params
    full_meta["layers"] = specs
    meta_bytes = json.dumps(full_meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("wb") as f:
        f.write(MAGIC)
        f.write(struct.pack("<I", len(meta_bytes)))
        f.write(meta_bytes)
        for blob in blobs:
            f.write(blob)
    return total_params


def _train_numpy(
    xs: list[list[float]],
    ys: list[list[float]],
    hidden_dims: list[int],
    epochs: int,
    lr: float,
    seed: int,
    init_weights: list[tuple[list[list[float]], list[float]]] | None = None,
) -> tuple[list[tuple[str, str, list[list[float]], list[float]]], float]:
    import numpy as np

    rng = np.random.default_rng(seed)
    X = np.asarray(xs, dtype=np.float32)
    Y = np.asarray(ys, dtype=np.float32)
    dims = [X.shape[1]] + list(hidden_dims) + [Y.shape[1]]
    n_layers = len(dims) - 1
    if init_weights is not None:
        Ws = [np.asarray(w, dtype=np.float32) for w, _ in init_weights]
        bs = [np.asarray(b, dtype=np.float32) for _, b in init_weights]
    else:
        Ws = [
            rng.normal(0.0, math.sqrt(2.0 / dims[i]) if i < n_layers - 1 else math.sqrt(1.0 / dims[i]),
                       size=(dims[i + 1], dims[i])).astype(np.float32)
            for i in range(n_layers)
        ]
        bs = [np.zeros((dims[i + 1],), dtype=np.float32) for i in range(n_layers)]
    mW = [np.zeros_like(w) for w in Ws]
    sW = [np.zeros_like(w) for w in Ws]
    mb = [np.zeros_like(b) for b in bs]
    sb = [np.zeros_like(b) for b in bs]

    n = len(X)
    n_tr = int(n * 0.88)
    Xtr, Ytr, Xva, Yva = X[:n_tr], Y[:n_tr], X[n_tr:], Y[n_tr:]
    step = 0
    batch = 64
    for ep in range(epochs):
        perm = rng.permutation(n_tr)
        lr_now = lr * max(0.5 * (1.0 + math.cos(math.pi * ep / epochs)), 0.08)
        for i in range(0, n_tr, batch):
            idx = perm[i:i + batch]
            xb, yb = Xtr[idx], Ytr[idx]
            acts = [xb]
            zs = []
            h = xb
            for li in range(n_layers):
                z = h @ Ws[li].T + bs[li]
                zs.append(z)
                h = np.maximum(z, 0.0) if li < n_layers - 1 else z
                acts.append(h)
            z_out = acts[-1] - acts[-1].max(axis=1, keepdims=True)
            probs = np.exp(z_out)
            probs /= probs.sum(axis=1, keepdims=True) + 1e-12
            dz = (probs - yb) / len(idx)

            step += 1
            bc1 = 1.0 - 0.9 ** step
            bc2 = 1.0 - 0.999 ** step
            for li in range(n_layers - 1, -1, -1):
                gW = np.clip(dz.T @ acts[li], -5.0, 5.0) + 1e-4 * Ws[li]
                gb = np.clip(dz.sum(axis=0), -5.0, 5.0)
                if li > 0:
                    dz = (dz @ Ws[li]) * (zs[li - 1] > 0.0)
                mW[li] = 0.9 * mW[li] + 0.1 * gW
                sW[li] = 0.999 * sW[li] + 0.001 * (gW * gW)
                Ws[li] -= lr_now * (mW[li] / bc1) / (np.sqrt(sW[li] / bc2) + 1e-8)
                mb[li] = 0.9 * mb[li] + 0.1 * gb
                sb[li] = 0.999 * sb[li] + 0.001 * (gb * gb)
                bs[li] -= lr_now * (mb[li] / bc1) / (np.sqrt(sb[li] / bc2) + 1e-8)

    # Validation top-1 agreement with teacher argmax
    h = Xva
    for li in range(n_layers):
        h = h @ Ws[li].T + bs[li]
        if li < n_layers - 1:
            h = np.maximum(h, 0.0)
    top1 = float(np.mean(h.argmax(axis=1) == Yva.argmax(axis=1))) if len(Xva) else 1.0
    exported = [
        (f"fc{li + 1}", "relu" if li < n_layers - 1 else "softmax", Ws[li].tolist(), bs[li].tolist())
        for li in range(n_layers)
    ]
    return exported, top1


def _train_pure_python(
    xs: list[list[float]],
    ys: list[list[float]],
    hidden_dims: list[int],
    epochs: int,
    lr: float,
    seed: int,
    init_weights: list[tuple[list[list[float]], list[float]]] | None = None,
) -> tuple[list[tuple[str, str, list[list[float]], list[float]]], float]:
    """Zero-dependency pure-Python SGD+momentum fallback when NumPy is absent."""
    rng = random.Random(seed)
    dims = [len(xs[0])] + list(hidden_dims) + [len(ys[0])]
    n_layers = len(dims) - 1
    if init_weights is not None:
        Ws = [[list(row) for row in w] for w, _ in init_weights]
        bs = [list(b) for _, b in init_weights]
    else:
        Ws = [
            [[rng.gauss(0.0, math.sqrt(2.0 / dims[i]) if i < n_layers - 1 else math.sqrt(1.0 / dims[i]))
              for _ in range(dims[i])] for _ in range(dims[i + 1])]
            for i in range(n_layers)
        ]
        bs = [[0.0] * dims[i + 1] for i in range(n_layers)]
    vW = [[[0.0] * dims[i] for _ in range(dims[i + 1])] for i in range(n_layers)]
    vb = [[0.0] * dims[i + 1] for i in range(n_layers)]

    n_tr = max(1, int(len(xs) * 0.88))
    Xtr, Ytr = xs[:n_tr], ys[:n_tr]
    Xva, Yva = xs[n_tr:], ys[n_tr:]
    eff_epochs = min(epochs, 14)
    for ep in range(eff_epochs):
        order = list(range(n_tr))
        rng.shuffle(order)
        lr_now = lr * 2.5 * max(0.5 * (1.0 + math.cos(math.pi * ep / eff_epochs)), 0.15)
        for i in range(0, n_tr, 32):
            batch = order[i:i + 32]
            inv_b = 1.0 / len(batch)
            gW = [[[0.0] * dims[l] for _ in range(dims[l + 1])] for l in range(n_layers)]
            gb = [[0.0] * dims[l + 1] for l in range(n_layers)]
            for idx in batch:
                acts = [Xtr[idx]]
                h = Xtr[idx]
                for l in range(n_layers):
                    w_l, b_l = Ws[l], bs[l]
                    out = [b_l[o] + sum(w_l[o][k] * h[k] for k in range(dims[l])) for o in range(dims[l + 1])]
                    if l < n_layers - 1:
                        out = [v if v > 0.0 else 0.0 for v in out]
                    acts.append(out)
                    h = out
                m = max(h)
                exps = [math.exp(v - m) for v in h]
                s = sum(exps) + 1e-12
                dz = [(exps[o] / s - Ytr[idx][o]) * inv_b for o in range(dims[-1])]
                for l in range(n_layers - 1, -1, -1):
                    a_in = acts[l]
                    for o in range(dims[l + 1]):
                        dzo = dz[o]
                        gb[l][o] += dzo
                        row_g = gW[l][o]
                        for k in range(dims[l]):
                            row_g[k] += dzo * a_in[k]
                    if l > 0:
                        a_prev = acts[l]
                        w_l = Ws[l]
                        dz = [
                            sum(w_l[o][k] * dz[o] for o in range(dims[l + 1])) if a_prev[k] > 0.0 else 0.0
                            for k in range(dims[l])
                        ]
            for l in range(n_layers):
                for o in range(dims[l + 1]):
                    vb[l][o] = 0.85 * vb[l][o] + gb[l][o]
                    bs[l][o] -= lr_now * vb[l][o]
                    for k in range(dims[l]):
                        vW[l][o][k] = 0.85 * vW[l][o][k] + gW[l][o][k] + 1e-4 * Ws[l][o][k]
                        Ws[l][o][k] -= lr_now * vW[l][o][k]

    ok = 0
    for x, y in zip(Xva, Yva):
        h = x
        for l in range(n_layers):
            h = [bs[l][o] + sum(Ws[l][o][k] * h[k] for k in range(dims[l])) for o in range(dims[l + 1])]
            if l < n_layers - 1:
                h = [v if v > 0.0 else 0.0 for v in h]
        if max(range(len(h)), key=lambda j: h[j]) == max(range(len(y)), key=lambda j: y[j]):
            ok += 1
    top1 = ok / len(Xva) if Xva else 1.0
    exported = [
        (f"fc{l + 1}", "relu" if l < n_layers - 1 else "softmax", Ws[l], bs[l])
        for l in range(n_layers)
    ]
    return exported, top1


def train_monster_ai(
    spec: dict[str, Any],
    out_path: str | Path,
    *,
    samples: int = 2400,
    epochs: int = 40,
    lr: float | None = None,
    trace_path: str | Path | None = None,
    trace_weight: int = 4,
    resume_path: str | Path | None = None,
    seed: int = 42,
) -> dict[str, Any]:
    """Train or incrementally fine-tune a Monster AI policy network and save as INT8 .rmnet."""
    t0 = time.perf_counter()
    moves = spec.get("moves", [])
    if len(moves) < 2:
        raise ValueError("Monster AI spec must define at least 2 moves")

    init_weights: list[tuple[list[list[float]], list[float]]] | None = None
    if resume_path is not None:
        base_net = RmNet.load(resume_path)
        if base_net.task != "monster_ai":
            raise ValueError(f"--resume model has task={base_net.task!r}, expected 'monster_ai'")
        if base_net.layers[0].in_dim != STATE_DIM or base_net.layers[-1].out_dim != len(moves):
            raise ValueError(
                f"--resume shape mismatch: model is {base_net.layers[0].in_dim}->{base_net.layers[-1].out_dim}, "
                f"spec expects {STATE_DIM}->{len(moves)}"
            )
        hidden_dims = [ly.out_dim for ly in base_net.layers[:-1]]
        init_weights = [(ly.weights, ly.bias) for ly in base_net.layers]
        eff_lr = float(lr) if lr is not None else 1.5e-3
    else:
        hidden_dims = [int(h) for h in spec.get("hidden_dims", [64, 32])]
        eff_lr = float(lr) if lr is not None else 3.5e-3

    xs, ys = sample_training_data(spec, n_samples=samples, trace_path=trace_path, trace_weight=trace_weight, seed=seed)

    backend = "numpy"
    try:
        layers, val_top1 = _train_numpy(xs, ys, hidden_dims, epochs=epochs, lr=eff_lr, seed=seed, init_weights=init_weights)
    except ImportError:
        backend = "pure_python"
        layers, val_top1 = _train_pure_python(xs, ys, hidden_dims, epochs=epochs, lr=eff_lr, seed=seed, init_weights=init_weights)

    meta = {
        "name": f"monster-ai-{spec.get('monster_id', 'custom')}",
        "task": "monster_ai",
        "extra": {
            "monster_id": spec.get("monster_id", "custom"),
            "monster_name": spec.get("name", "Custom Monster"),
            "species_slot": int(spec.get("species_slot", 0)),
            "state_dim": STATE_DIM,
            "state_names": STATE_NAMES,
            "temperature": float(spec.get("temperature", 0.9)),
            "repeat_penalty": float(spec.get("repeat_penalty", 0.55)),
            "resumed_from": str(resume_path) if resume_path else None,
            "moves": [
                {
                    "id": m["id"],
                    "action_id": int(m["action_id"]),
                    "name": m.get("name", m["id"]),
                    "cooldown_sec": float(m.get("cooldown_sec", 0.0)),
                    "big_move": bool(m.get("big_move", False)),
                }
                for m in moves
            ],
        },
    }
    n_params = _save_rmnet_pure(out_path, meta, layers, quant="i8")
    net = RmNet.load(out_path)
    n_chk = min(120, len(xs))
    i8_ok = sum(
        1 for x, y in zip(xs[-n_chk:], ys[-n_chk:])
        if max(range(len(moves)), key=lambda j: net.predict(x)[j]) == max(range(len(moves)), key=lambda j: y[j])
    ) / n_chk
    return {
        "output": str(out_path),
        "monster_id": spec.get("monster_id", "custom"),
        "backend": backend,
        "resumed": resume_path is not None,
        "samples": len(xs),
        "params": n_params,
        "bytes": Path(out_path).stat().st_size,
        "val_top1": round(val_top1, 4),
        "i8_top1": round(i8_ok, 4),
        "elapsed_sec": round(time.perf_counter() - t0, 2),
    }
