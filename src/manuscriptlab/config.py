"""Configuration loading. Defaults live in config/defaults.json (data, not code)."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULTS = PROJECT_ROOT / "config" / "defaults.json"
RULES_DIR = PROJECT_ROOT / "rules"


def canonical_json(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_obj(obj) -> str:
    return sha256_text(canonical_json(obj))


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if k not in out:
            raise ValueError(f"Unknown configuration key: {k}")
        if isinstance(v, dict) and isinstance(out[k], dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(override_path: Path | None = None) -> dict:
    cfg = json.loads(DEFAULTS.read_text(encoding="utf-8"))
    if override_path:
        cfg = _merge(cfg, json.loads(Path(override_path).read_text(encoding="utf-8")))
    return cfg
