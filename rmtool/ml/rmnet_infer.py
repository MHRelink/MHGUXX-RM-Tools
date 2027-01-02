"""Zero-dependency pure-Python inference runtime for .rmnet v1 micro-models.

Binary format (little-endian):
  - 4 bytes magic: b"RMN1"
  - uint32 meta_len
  - meta_len bytes UTF-8 JSON metadata:
      {
        "name": str,
        "task": "log_diagnose" | "addr_match" | "motion_anomaly" | "trinity_3in1",
        "version": 1,
        "param_count": int,
        "quant": "f32" | "i8",
        "layers": [
          {"name": str, "in": int, "out": int, "act": "relu"|"none"|"l2norm"|"softmax", "scale": float}
        ],
        "extra": {...}
      }
  - For each layer in `layers`:
      weights: out * in values (float32 if quant=="f32", int8 if quant=="i8", scaled by `scale`)
      bias:    out float32 values
"""
from __future__ import annotations

import json
import math
import struct
from pathlib import Path
from typing import Any

MAGIC = b"RMN1"


def _relu(xs: list[float]) -> list[float]:
    return [x if x > 0.0 else 0.0 for x in xs]


def _l2norm(xs: list[float]) -> list[float]:
    s = math.sqrt(sum(x * x for x in xs)) + 1e-12
    return [x / s for x in xs]


def _softmax(xs: list[float]) -> list[float]:
    m = max(xs)
    exps = [math.exp(x - m) for x in xs]
    s = sum(exps) + 1e-12
    return [e / s for e in exps]


def cosine_sim(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) + 1e-12
    nb = math.sqrt(sum(y * y for y in b)) + 1e-12
    return dot / (na * nb)


class DenseLayer:
    __slots__ = ("name", "in_dim", "out_dim", "act", "weights", "bias")

    def __init__(self, name: str, in_dim: int, out_dim: int, act: str,
                 weights: list[list[float]], bias: list[float]) -> None:
        self.name = name
        self.in_dim = in_dim
        self.out_dim = out_dim
        self.act = act
        self.weights = weights
        self.bias = bias

    def forward(self, x: list[float]) -> list[float]:
        out = [0.0] * self.out_dim
        w = self.weights
        b = self.bias
        for i in range(self.out_dim):
            row = w[i]
            acc = b[i]
            for j in range(self.in_dim):
                acc += row[j] * x[j]
            out[i] = acc
        if self.act == "relu":
            return _relu(out)
        if self.act == "l2norm":
            return _l2norm(out)
        if self.act == "softmax":
            return _softmax(out)
        return out


class RmNet:
    def __init__(self, meta: dict[str, Any], layers: list[DenseLayer]) -> None:
        self.meta = meta
        self.layers = layers
        self.by_name = {ly.name: ly for ly in layers}

    @property
    def name(self) -> str:
        return str(self.meta.get("name", "unknown"))

    @property
    def task(self) -> str:
        return str(self.meta.get("task", "unknown"))

    @property
    def param_count(self) -> int:
        return int(self.meta.get("param_count", 0))

    @classmethod
    def load(cls, path: str | Path) -> "RmNet":
        data = Path(path).read_bytes()
        if data[:4] != MAGIC:
            raise ValueError(f"Invalid .rmnet magic in {path}")
        meta_len = struct.unpack_from("<I", data, 4)[0]
        off = 8
        meta = json.loads(data[off:off + meta_len].decode("utf-8"))
        off += meta_len
        quant = meta.get("quant", "f32")
        layers: list[DenseLayer] = []
        for spec in meta["layers"]:
            in_d = int(spec["in"])
            out_d = int(spec["out"])
            n_w = out_d * in_d
            if quant == "i8":
                scale = float(spec.get("scale", 1.0))
                raw_w = struct.unpack_from(f"<{n_w}b", data, off)
                off += n_w
                w_flat = [v * scale for v in raw_w]
            else:
                w_flat = list(struct.unpack_from(f"<{n_w}f", data, off))
                off += 4 * n_w
            bias = list(struct.unpack_from(f"<{out_d}f", data, off))
            off += 4 * out_d
            weights = [w_flat[i * in_d:(i + 1) * in_d] for i in range(out_d)]
            layers.append(DenseLayer(spec["name"], in_d, out_d, spec.get("act", "none"), weights, bias))
        return cls(meta, layers)

    def forward_sequential(self, x: list[float]) -> list[float]:
        h = x
        for ly in self.layers:
            h = ly.forward(h)
        return h

    def forward_trinity(self, task_name: str, x: list[float]) -> list[float]:
        if task_name == "log_diagnose":
            h = self.by_name["adapter_log"].forward(x)
            onehot = [1.0, 0.0, 0.0]
            head = "head_log"
        elif task_name == "addr_match":
            h = self.by_name["adapter_addr"].forward(x)
            onehot = [0.0, 1.0, 0.0]
            head = "head_addr"
        elif task_name == "motion_anomaly":
            h = self.by_name["adapter_motion"].forward(x)
            onehot = [0.0, 0.0, 1.0]
            head = "head_motion"
        else:
            raise ValueError(f"Unknown trinity task: {task_name}")
        h = h + onehot
        for ly in self.layers:
            if ly.name.startswith("trunk_"):
                h = ly.forward(h)
        return self.by_name[head].forward(h)

    def predict(self, x: list[float], task_name: str | None = None) -> list[float]:
        if self.task == "trinity_3in1":
            if not task_name:
                raise ValueError("trinity_3in1 requires task_name")
            return self.forward_trinity(task_name, x)
        return self.forward_sequential(x)


def save_rmnet(path: str | Path, meta: dict[str, Any],
               layer_arrays: list[tuple[dict[str, Any], Any, Any]], quant: str = "i8") -> int:
    """Save model weights (numpy arrays) to compact .rmnet binary format."""
    import numpy as np

    specs: list[dict[str, Any]] = []
    blobs: list[bytes] = []
    total_params = 0
    for spec, W, b in layer_arrays:
        W = np.asarray(W, dtype=np.float32)
        b = np.asarray(b, dtype=np.float32)
        out_d, in_d = W.shape
        total_params += out_d * in_d + out_d
        entry = {"name": spec["name"], "in": in_d, "out": out_d, "act": spec.get("act", "none")}
        if quant == "i8":
            max_abs = float(np.max(np.abs(W))) if W.size else 1.0
            scale = max(max_abs / 127.0, 1e-8)
            q = np.clip(np.round(W / scale), -127, 127).astype(np.int8)
            entry["scale"] = scale
            blobs.append(q.tobytes() + b.tobytes())
        else:
            blobs.append(W.tobytes() + b.tobytes())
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
