"""CLI handlers for `rmtool ai {init, train, sim, export}`."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .exporter import export_c, export_lua
from .sandbox import simulate_brain
from .spec import default_ai_spec
from .trainer import train_monster_ai


def cmd_ai_init(args: argparse.Namespace) -> int:
    spec = default_ai_spec(monster_id=args.monster_id, name=args.name or args.monster_id)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if getattr(args, "json", False):
        print(json.dumps({"written": str(out), "monster_id": spec["monster_id"], "moves": len(spec["moves"])}, ensure_ascii=False))
    else:
        print(f"Wrote monster AI template ({len(spec['moves'])} moves) -> {out}")
    return 0


def cmd_ai_train(args: argparse.Namespace) -> int:
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    if args.hidden:
        spec["hidden_dims"] = [int(x) for x in args.hidden.split(",") if x.strip()]
    res = train_monster_ai(
        spec,
        args.out,
        samples=args.samples,
        epochs=args.epochs,
        lr=args.lr,
        trace_path=args.traces,
        trace_weight=args.trace_weight,
        resume_path=args.resume,
        seed=args.seed,
    )
    if getattr(args, "json", False):
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(
            f"Trained {res['monster_id']} ({res['backend']}) -> {res['output']} "
            f"[{res['params']} params, {res['bytes']} B INT8, val_top1={res['val_top1']*100:.1f}%, "
            f"i8_top1={res['i8_top1']*100:.1f}%, {res['elapsed_sec']}s]"
        )
    return 0


def cmd_ai_sim(args: argparse.Namespace) -> int:
    res = simulate_brain(args.brain, steps=args.steps, seed=args.seed)
    if getattr(args, "json", False):
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    print(
        f"[{res['model']}] params={res['params']} steps={res['steps']} "
        f"diversity={res['diversity_score']:.3f} repeat_rate={res['repeat_rate']*100:.1f}%"
    )
    print("  Combat Scenarios:")
    for sc in res["scenarios"]:
        top_str = ", ".join(f"{m['id']}(#{m['action_id']}): {m['prob']*100:.0f}%" for m in sc["top_moves"])
        print(f"    - {sc['scenario']}: {top_str}")
    return 0


def cmd_ai_export(args: argparse.Namespace) -> int:
    if args.target == "lua":
        code = export_lua(args.brain, args.out)
    else:
        code = export_c(args.brain, args.out)
    if getattr(args, "json", False):
        print(json.dumps({"target": args.target, "out": args.out, "bytes": len(code.encode("utf-8"))}, ensure_ascii=False))
    else:
        print(f"Exported {args.target} Monster AI ({len(code.encode('utf-8'))} B) -> {args.out}")
    return 0
