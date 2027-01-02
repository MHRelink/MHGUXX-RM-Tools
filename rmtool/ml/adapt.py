"""On-device continual learning for `rmtool ml` (feedback -> adapt -> reset).

Keeps bundled factory .rmnet weights read-only and stores per-user feedback and
personalized adapted weights under RMTOOL_ML_HOME (default ~/.config/rmtool/ml).
Uses factory-weight anchor regularization `lambda * (W - W_factory)` so user
feedback adapts predictions without catastrophic forgetting.
"""
from __future__ import annotations

import json
import math
import os
import struct
import time
from pathlib import Path
from typing import Any

from .features import (
    LOG_CLASSES,
    extract_log_features,
    extract_motion_features,
)
from .rmnet_infer import MAGIC, RmNet

FACTORY_MODELS_DIR = Path(__file__).resolve().parent / "models"
VALID_LOG_LABELS = [c["id"] for c in LOG_CLASSES]


def user_ml_dir() -> Path:
    env = os.environ.get("RMTOOL_ML_HOME")
    if env:
        return Path(env)
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", str(Path.home())))
        return base / "rmtool" / "ml"
    return Path.home() / ".config" / "rmtool" / "ml"


def feedback_path() -> Path:
    return user_ml_dir() / "feedback.jsonl"


def resolve_model_path(filename: str) -> tuple[Path, str]:
    """Return (path, 'personal' | 'factory') preferring user-adapted weights."""
    personal = user_ml_dir() / filename
    if personal.is_file():
        return personal, "personal"
    return FACTORY_MODELS_DIR / filename, "factory"


def record_log_feedback(log_text: str, label: str, note: str = "") -> dict[str, Any]:
    if label not in VALID_LOG_LABELS:
        raise ValueError(f"Unknown log label {label!r}. Valid: {', '.join(VALID_LOG_LABELS)}")
    vec = extract_log_features(log_text)
    entry = {
        "kind": "log",
        "label": label,
        "label_idx": VALID_LOG_LABELS.index(label),
        "vec": [round(v, 5) for v in vec],
        "note": note,
        "ts": int(time.time()),
    }
    p = feedback_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {"recorded": "log", "label": label, "feedback_file": str(p)}


def record_motion_feedback(rec: dict[str, Any], is_normal: bool = True, note: str = "") -> dict[str, Any]:
    vec = extract_motion_features(rec)
    entry = {
        "kind": "motion",
        "normal": bool(is_normal),
        "vec": [round(v, 5) for v in vec],
        "note": note,
        "ts": int(time.time()),
    }
    p = feedback_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {"recorded": "motion", "normal": bool(is_normal), "feedback_file": str(p)}


def _save_rmnet_i8(path: Path, meta: dict[str, Any], layers: list[tuple[dict[str, Any], list[list[float]], list[float]]]) -> int:
    specs: list[dict[str, Any]] = []
    blobs: list[bytes] = []
    total_params = 0
    for spec, W, b in layers:
        out_d = len(W)
        in_d = len(W[0]) if out_d else 0
        total_params += out_d * in_d + out_d
        flat = [v for row in W for v in row]
        max_abs = max((abs(v) for v in flat), default=1.0)
        scale = max(max_abs / 127.0, 1e-8)
        q = [max(-127, min(127, int(round(v / scale)))) for v in flat]
        entry = {"name": spec["name"], "in": in_d, "out": out_d, "act": spec["act"], "scale": scale}
        specs.append(entry)
        blobs.append(struct.pack(f"<{len(q)}b", *q) + struct.pack(f"<{len(b)}f", *b))
    full_meta = dict(meta)
    full_meta["version"] = 1
    full_meta["quant"] = "i8"
    full_meta["param_count"] = total_params
    full_meta["layers"] = specs
    meta_bytes = json.dumps(full_meta, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("wb") as f:
        f.write(MAGIC)
        f.write(struct.pack("<I", len(meta_bytes)))
        f.write(meta_bytes)
        for blob in blobs:
            f.write(blob)
    return total_params


def _adapt_sequential_model(
    factory_path: Path,
    out_path: Path,
    xs: list[list[float]],
    ys: list[int] | None,
    *,
    is_autoencoder: bool,
    steps: int = 30,
    lr: float = 1.2e-3,
    anchor_lambda: float = 2e-2,
) -> dict[str, Any]:
    net = RmNet.load(factory_path)
    n_layers = len(net.layers)
    try:
        import numpy as np

        Ws = [np.asarray(ly.weights, dtype=np.float32) for ly in net.layers]
        bs = [np.asarray(ly.bias, dtype=np.float32) for ly in net.layers]
        W0 = [w.copy() for w in Ws]
        b0 = [b.copy() for b in bs]
        X = np.asarray(xs, dtype=np.float32)
        Y = np.asarray(ys, dtype=np.int64) if ys is not None else None
        mW = [np.zeros_like(w) for w in Ws]
        sW = [np.zeros_like(w) for w in Ws]
        mb = [np.zeros_like(b) for b in bs]
        sb = [np.zeros_like(b) for b in bs]

        for step in range(1, steps + 1):
            acts = [X]
            zs = []
            h = X
            for li in range(n_layers):
                z = h @ Ws[li].T + bs[li]
                zs.append(z)
                h = np.maximum(z, 0.0) if net.layers[li].act == "relu" else z
                acts.append(h)
            if is_autoencoder:
                dz = (2.0 / X.size) * (acts[-1] - X)
            else:
                assert Y is not None
                z_out = acts[-1] - acts[-1].max(axis=1, keepdims=True)
                probs = np.exp(z_out)
                probs /= probs.sum(axis=1, keepdims=True) + 1e-12
                dz = probs
                dz[np.arange(len(Y)), Y] -= 1.0
                dz /= len(Y)
            bc1 = 1.0 - 0.9 ** step
            bc2 = 1.0 - 0.999 ** step
            for li in range(n_layers - 1, -1, -1):
                gW = np.clip(dz.T @ acts[li], -3.0, 3.0) + anchor_lambda * (Ws[li] - W0[li])
                gb = np.clip(dz.sum(axis=0), -3.0, 3.0) + anchor_lambda * (bs[li] - b0[li])
                if li > 0:
                    dz = dz @ Ws[li]
                    if net.layers[li - 1].act == "relu":
                        dz = dz * (zs[li - 1] > 0.0)
                mW[li] = 0.9 * mW[li] + 0.1 * gW
                sW[li] = 0.999 * sW[li] + 0.001 * (gW * gW)
                Ws[li] -= lr * (mW[li] / bc1) / (np.sqrt(sW[li] / bc2) + 1e-8)
                mb[li] = 0.9 * mb[li] + 0.1 * gb
                sb[li] = 0.999 * sb[li] + 0.001 * (gb * gb)
                bs[li] -= lr * (mb[li] / bc1) / (np.sqrt(sb[li] / bc2) + 1e-8)

        exported = [
            ({"name": net.layers[li].name, "act": net.layers[li].act}, Ws[li].tolist(), bs[li].tolist())
            for li in range(n_layers)
        ]
    except ImportError:
        # Pure-Python fallback: adapt last 2 layers with anchor regularization (fast & zero-dep)
        Ws_p = [[list(r) for r in ly.weights] for ly in net.layers]
        bs_p = [list(ly.bias) for ly in net.layers]
        W0_p = [[list(r) for r in w] for w in Ws_p]
        b0_p = [list(b) for b in bs_p]
        eff_steps = min(steps, 18)
        for _ in range(eff_steps):
            for idx_s, x in enumerate(xs):
                acts_p = [x]
                h = x
                for li in range(n_layers):
                    w_l, b_l = Ws_p[li], bs_p[li]
                    out = [b_l[o] + sum(w_l[o][k] * h[k] for k in range(len(h))) for o in range(len(b_l))]
                    if net.layers[li].act == "relu":
                        out = [v if v > 0.0 else 0.0 for v in out]
                    acts_p.append(out)
                    h = out
                if is_autoencoder:
                    dz_p = [(2.0 / len(x)) * (h[o] - x[o]) for o in range(len(x))]
                else:
                    assert ys is not None
                    mx = max(h)
                    exps = [math.exp(v - mx) for v in h]
                    s = sum(exps) + 1e-12
                    dz_p = [exps[o] / s - (1.0 if o == ys[idx_s] else 0.0) for o in range(len(h))]
                # Update top layer directly (fast & stable in pure Python)
                li = n_layers - 1
                a_in = acts_p[li]
                step_lr = lr * 4.0 / max(len(xs), 1)
                for o in range(len(bs_p[li])):
                    dzo = dz_p[o]
                    bs_p[li][o] -= step_lr * (dzo + anchor_lambda * (bs_p[li][o] - b0_p[li][o]))
                    row = Ws_p[li][o]
                    row0 = W0_p[li][o]
                    for k in range(len(a_in)):
                        row[k] -= step_lr * (dzo * a_in[k] + anchor_lambda * (row[k] - row0[k]))
        exported = [
            ({"name": net.layers[li].name, "act": net.layers[li].act}, Ws_p[li], bs_p[li])
            for li in range(n_layers)
        ]

    meta = dict(net.meta)
    extra = dict(meta.get("extra", {}))
    extra["stage"] = f"{extra.get('stage', 'v4')}+personal({len(xs)})"
    meta["extra"] = extra
    n_params = _save_rmnet_i8(out_path, meta, exported)
    return {"model": out_path.name, "samples": len(xs), "params": n_params, "path": str(out_path)}


def adapt_personal_models(steps: int = 35, lr: float = 1.5e-3) -> dict[str, Any]:
    """Fine-tune personal copies of log/motion models from accumulated feedback.jsonl."""
    p = feedback_path()
    if not p.is_file():
        return {"updated": [], "message": "No feedback recorded yet. Run `rmtool ml feedback` first."}

    log_xs: list[list[float]] = []
    log_ys: list[int] = []
    mot_xs: list[list[float]] = []
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        if row.get("kind") == "log" and isinstance(row.get("vec"), list):
            log_xs.append(row["vec"])
            log_ys.append(int(row["label_idx"]))
        elif row.get("kind") == "motion" and row.get("normal") and isinstance(row.get("vec"), list):
            mot_xs.append(row["vec"])

    updated: list[dict[str, Any]] = []
    if log_xs:
        updated.append(
            _adapt_sequential_model(
                FACTORY_MODELS_DIR / "relink-log-diagnoser.rmnet",
                user_ml_dir() / "relink-log-diagnoser.rmnet",
                log_xs,
                log_ys,
                is_autoencoder=False,
                steps=steps,
                lr=lr,
            )
        )
    if mot_xs:
        updated.append(
            _adapt_sequential_model(
                FACTORY_MODELS_DIR / "relink-motion-anomaly.rmnet",
                user_ml_dir() / "relink-motion-anomaly.rmnet",
                mot_xs,
                None,
                is_autoencoder=True,
                steps=steps,
                lr=lr,
            )
        )
    return {
        "updated": updated,
        "log_feedback_count": len(log_xs),
        "motion_feedback_count": len(mot_xs),
        "user_dir": str(user_ml_dir()),
    }


def reset_personal_models(clear_feedback: bool = False) -> dict[str, Any]:
    """Remove personalized .rmnet overrides (and optionally feedback.jsonl)."""
    d = user_ml_dir()
    removed: list[str] = []
    if d.is_dir():
        for p in sorted(d.glob("*.rmnet")):
            p.unlink(missing_ok=True)
            removed.append(p.name)
        if clear_feedback and feedback_path().is_file():
            feedback_path().unlink(missing_ok=True)
            removed.append("feedback.jsonl")
    return {"removed": removed, "user_dir": str(d)}
