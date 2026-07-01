"""
vision_cnn_experiment_log.py — سجل تجارب تدريب Vision CNN (JSONL).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from loguru import logger


def experiment_path(model_dir: Path) -> Path:
    return Path(model_dir) / "cnn_experiments.jsonl"


def log_cnn_experiment(model_dir: Path, record: dict) -> str:
    path = experiment_path(model_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"logged_at": datetime.now().isoformat(), **record}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    logger.info(f"Vision CNN experiment logged → {path.name}")
    return str(path)


def list_cnn_experiments(model_dir: Path, limit: int = 20) -> list[dict]:
    path = experiment_path(model_dir)
    meta_path = Path(model_dir) / "chart_cnn.json"
    if not path.exists() and meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            log_cnn_experiment(model_dir, {
                "type": "bootstrap_from_meta",
                "trained_at": meta.get("trained_at"),
                "val_accuracy": meta.get("val_accuracy"),
                "train_accuracy": meta.get("train_accuracy"),
                "samples": meta.get("samples"),
                "epochs": meta.get("epochs"),
            })
        except Exception:  # noqa: BLE001
            pass
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8").strip().splitlines()
    out = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return list(reversed(out))


def latest_cnn_experiment(model_dir: Path) -> Optional[dict]:
    exps = list_cnn_experiments(model_dir, limit=1)
    return exps[0] if exps else None
