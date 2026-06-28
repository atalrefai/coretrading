"""
ml_experiment_log.py — سجل تجارب التدريب (MLflow-lite JSONL).
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Optional

from loguru import logger


def experiment_path(model_dir: Path) -> Path:
    return Path(model_dir) / "experiments.jsonl"


def log_experiment(model_dir: Path, record: dict) -> str:
    path = experiment_path(model_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"logged_at": datetime.now().isoformat(), **record}
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    logger.debug(f"Experiment logged → {path.name}")
    return str(path)


def list_experiments(model_dir: Path, limit: int = 20) -> list[dict]:
    path = experiment_path(model_dir)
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


def latest_experiment(model_dir: Path) -> Optional[dict]:
    exps = list_experiments(model_dir, limit=1)
    return exps[0] if exps else None
