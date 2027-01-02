"""High-level API and CLI handlers for `rmtool ml` micro-models."""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Any

from .features import (
    LOG_CLASSES,
    MOTION_FEATURE_NAMES,
    extract_func_features,
    extract_log_features,
    extract_motion_features,
)
from .rmnet_infer import RmNet, cosine_sim
from .wiki_data import enrich_log_entities

MODELS_DIR = Path(__file__).resolve().parent / "models"
_FUNC_SPLIT_RE = re.compile(r"(?=^static\s+void\s+f_[0-9a-fA-F]+\s*\(|^void\s+f_[0-9a-fA-F]+\s*\()", re.MULTILINE)


def list_models() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for p in sorted(MODELS_DIR.glob("*.rmnet")):
        net = RmNet.load(p)
        rows.append({
            "file": p.name,
            "name": net.name,
            "task": net.task,
            "params": net.param_count,
            "bytes": p.stat().st_size,
            "quant": net.meta.get("quant", "f32"),
            "stage": net.meta.get("extra", {}).get("stage", "v1"),
        })
    return rows


def diagnose_log(text: str, use_trinity: bool = False, top_k: int = 3) -> dict[str, Any]:
    model_file = MODELS_DIR / ("relink-trinity-3in1.rmnet" if use_trinity else "relink-log-diagnoser.rmnet")
    net = RmNet.load(model_file)
    t0 = time.perf_counter()
    vec = extract_log_features(text)
    probs = net.predict(vec, "log_diagnose" if use_trinity else None)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    ranked = sorted(enumerate(probs), key=lambda kv: kv[1], reverse=True)[:top_k]
    predictions = []
    for idx, prob in ranked:
        c = LOG_CLASSES[idx]
        predictions.append({
            "id": c["id"],
            "label_zh": c["zh"],
            "confidence": round(float(prob), 4),
            "hint": c["hint"],
        })
    return {
        "model": net.name,
        "params": net.param_count,
        "latency_ms": round(dt_ms, 2),
        "predictions": predictions,
        "entities": enrich_log_entities(text),
    }


def _parse_c_functions(c_text: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for chunk in _FUNC_SPLIT_RE.split(c_text):
        m = re.match(r"(?:static\s+)?void\s+(f_[0-9a-fA-F]+)\s*\(", chunk)
        if m:
            out.append((m.group(1), chunk[:7000]))
    return out


def match_function_code(
    query_c: str,
    candidates: list[tuple[str, str]],
    use_trinity: bool = False,
    top_k: int = 5,
) -> dict[str, Any]:
    model_file = MODELS_DIR / ("relink-trinity-3in1.rmnet" if use_trinity else "relink-addr-matcher.rmnet")
    net = RmNet.load(model_file)
    t0 = time.perf_counter()
    task_name = "addr_match" if use_trinity else None
    q_emb = net.predict(extract_func_features(query_c), task_name)
    scored: list[tuple[float, str]] = []
    for name, body in candidates:
        c_emb = net.predict(extract_func_features(body), task_name)
        scored.append((cosine_sim(q_emb, c_emb), name))
    scored.sort(reverse=True)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    return {
        "model": net.name,
        "params": net.param_count,
        "candidates": len(candidates),
        "latency_ms": round(dt_ms, 2),
        "matches": [{"name": n, "similarity": round(float(s), 4)} for s, n in scored[:top_k]],
    }


def check_motion(rec: dict[str, Any], use_trinity: bool = False, top_k: int = 3) -> dict[str, Any]:
    model_file = MODELS_DIR / ("relink-trinity-3in1.rmnet" if use_trinity else "relink-motion-anomaly.rmnet")
    net = RmNet.load(model_file)
    t0 = time.perf_counter()
    vec = extract_motion_features(rec)
    recon = net.predict(vec, "motion_anomaly" if use_trinity else None)
    dt_ms = (time.perf_counter() - t0) * 1000.0
    errs = [(a - b) ** 2 for a, b in zip(recon, vec)]
    mse = sum(errs) / len(errs)
    max_err = max(errs)
    extra = net.meta.get("extra", {})
    thresh_mse = float(extra.get("threshold_mse", 0.02))
    thresh_max = float(extra.get("threshold_max_field_err", 0.25))
    anomaly = bool(mse > thresh_mse or max_err > thresh_max)
    top_fields = sorted(enumerate(errs), key=lambda kv: kv[1], reverse=True)[:top_k]
    return {
        "model": net.name,
        "params": net.param_count,
        "latency_ms": round(dt_ms, 2),
        "anomaly": anomaly,
        "mse": round(mse, 5),
        "threshold_mse": round(thresh_mse, 5),
        "max_field_err": round(max_err, 5),
        "threshold_max_field_err": round(thresh_max, 5),
        "top_fields": [{"field": MOTION_FEATURE_NAMES[i], "sq_err": round(float(e), 5)} for i, e in top_fields],
    }


# ---- CLI entrypoints

def cmd_ml_info(args: argparse.Namespace) -> int:
    rows = list_models()
    if getattr(args, "json", False):
        print(json.dumps({"models": rows}, ensure_ascii=False, indent=2))
        return 0
    for r in rows:
        print(f"{r['file']:30s} task={r['task']:15s} params={r['params']:6d} size={r['bytes']:6d} B ({r['quant']}, {r['stage']})")
    return 0


def cmd_ml_diagnose(args: argparse.Namespace) -> int:
    text = Path(args.log_file).read_text(encoding="utf-8", errors="ignore")
    res = diagnose_log(text, use_trinity=bool(args.trinity), top_k=args.top)
    if getattr(args, "json", False):
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    print(f"[{res['model']}] {args.log_file} ({res['latency_ms']} ms)")
    for p in res["predictions"]:
        print(f"  {p['confidence']*100:5.1f}%  {p['id']:26s} ({p['label_zh']}) -> {p['hint']}")
    if res["entities"]:
        print("  百科实体识别:")
        for ent in res["entities"]:
            print(f"    - {ent}")
    return 0


def cmd_ml_match_addr(args: argparse.Namespace) -> int:
    query_c = Path(args.query_c).read_text(encoding="utf-8", errors="ignore")
    target_path = Path(args.target)
    cands: list[tuple[str, str]] = []
    if target_path.is_dir():
        for fp in sorted(target_path.glob("*.c")):
            cands.extend(_parse_c_functions(fp.read_text(encoding="utf-8", errors="ignore")))
    else:
        cands.extend(_parse_c_functions(target_path.read_text(encoding="utf-8", errors="ignore")))
    if not cands:
        print("No recompiled f_<hex>() functions found in target.")
        return 1
    res = match_function_code(query_c, cands, use_trinity=bool(args.trinity), top_k=args.top)
    if getattr(args, "json", False):
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    print(f"[{res['model']}] matched against {res['candidates']} functions ({res['latency_ms']} ms)")
    for m in res["matches"]:
        print(f"  {m['similarity']:.4f}  {m['name']}")
    return 0


def cmd_ml_check_motion(args: argparse.Namespace) -> int:
    rec = json.loads(Path(args.motion_json).read_text(encoding="utf-8"))
    res = check_motion(rec, use_trinity=bool(args.trinity), top_k=args.top)
    if getattr(args, "json", False):
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 1 if res["anomaly"] else 0
    status = "ANOMALY" if res["anomaly"] else "NORMAL"
    print(f"[{res['model']}] status={status} mse={res['mse']} (<= {res['threshold_mse']}) max_err={res['max_field_err']} (<= {res['threshold_max_field_err']}) [{res['latency_ms']} ms]")
    for f in res["top_fields"]:
        print(f"  {f['field']:24s} sq_err={f['sq_err']}")
    return 1 if res["anomaly"] else 0
