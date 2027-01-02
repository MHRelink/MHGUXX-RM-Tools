"""Monster AI micro-policy trainer, offline combat sandbox, and Lua/C exporter."""
from .exporter import export_c, export_lua
from .sandbox import simulate_brain
from .spec import STATE_DIM, STATE_NAMES, default_ai_spec, encode_state
from .trainer import train_monster_ai

__all__ = [
    "STATE_DIM",
    "STATE_NAMES",
    "default_ai_spec",
    "encode_state",
    "train_monster_ai",
    "simulate_brain",
    "export_lua",
    "export_c",
]
