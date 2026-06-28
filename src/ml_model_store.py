"""
ml_model_store.py — Staging / Production / Rollback لنماذج ML.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

from loguru import logger

MODEL_GLOBS = ("*.joblib", "*.pt", "*.json")
SKIP_NAMES = {"training_meta.json", "champion_meta.json", "challenger_meta.json"}


def staging_dir(model_dir: Path) -> Path:
    d = Path(model_dir) / "staging"
    d.mkdir(parents=True, exist_ok=True)
    return d


def backup_dir(model_dir: Path) -> Path:
    d = Path(model_dir) / "production_backup"
    d.mkdir(parents=True, exist_ok=True)
    return d


def clear_dir(path: Path) -> None:
    path = Path(path)
    if not path.exists():
        return
    for f in path.iterdir():
        if f.is_file():
            f.unlink(missing_ok=True)


def copy_models(src: Path, dst: Path, include_meta: bool = False) -> list[str]:
    copied = []
    src, dst = Path(src), Path(dst)
    dst.mkdir(parents=True, exist_ok=True)
    for pattern in MODEL_GLOBS:
        for f in src.glob(pattern):
            if f.name == "scaler.joblib" or f.name == "meta_model.joblib":
                shutil.copy2(f, dst / f.name)
                copied.append(f.name)
            elif f.name.endswith(".joblib") and f.name != "scaler.joblib":
                if f.name not in SKIP_NAMES or include_meta:
                    shutil.copy2(f, dst / f.name)
                    copied.append(f.name)
            elif f.name.endswith(".pt"):
                shutil.copy2(f, dst / f.name)
                copied.append(f.name)
                meta = f.with_suffix(".json")
                if meta.exists():
                    shutil.copy2(meta, dst / meta.name)
                    copied.append(meta.name)
    scaler = src / "scaler.joblib"
    if scaler.exists():
        shutil.copy2(scaler, dst / "scaler.joblib")
        if "scaler.joblib" not in copied:
            copied.append("scaler.joblib")
    meta_m = src / "meta_model.joblib"
    if meta_m.exists():
        shutil.copy2(meta_m, dst / "meta_model.joblib")
        if "meta_model.joblib" not in copied:
            copied.append("meta_model.joblib")
    return copied


def backup_production(model_dir: Path) -> list[str]:
    prod = Path(model_dir)
    bak = backup_dir(prod)
    clear_dir(bak)
    return copy_models(prod, bak)


def restore_production_backup(model_dir: Path) -> list[str]:
    prod = Path(model_dir)
    bak = backup_dir(prod)
    if not any(bak.glob("*.joblib")):
        return []
    clear_dir(prod)
    for pattern in MODEL_GLOBS:
        for f in bak.glob(pattern):
            if f.name not in SKIP_NAMES:
                shutil.copy2(f, prod / f.name)
    return list(prod.glob("*.joblib"))


def promote_staging(
    model_dir: Path,
    gate_passed: bool,
    enforce: bool = True,
    allow_first: bool = True,
    has_production: bool = False,
) -> dict:
    """
    نشر staging → production إذا gate يسمح، وإلا rollback.
    """
    prod = Path(model_dir)
    stg = staging_dir(prod)
    if not any(stg.glob("*.joblib")) and not any(stg.glob("*.pt")):
        return {"promoted": False, "reason": "لا ملفات في staging"}

    should_promote = gate_passed or (allow_first and not has_production)
    if enforce and not should_promote:
        backup_production(prod)
        logger.warning("⛔ Deploy gate — لم يُنشر challenger، production محفوظ")
        return {
            "promoted": False,
            "reason": "deploy_gate_failed",
            "gate_passed": gate_passed,
            "production_preserved": True,
        }

    if has_production:
        backup_production(prod)

    copied = []
    for pattern in MODEL_GLOBS:
        for f in stg.glob(pattern):
            if f.name in SKIP_NAMES:
                continue
            shutil.copy2(f, prod / f.name)
            copied.append(f.name)

    logger.info(f"✅ Promoted {len(copied)} ملف من staging إلى production")
    return {
        "promoted": True,
        "reason": "gate_passed" if gate_passed else "first_deploy",
        "files": copied,
        "promoted_at": datetime.now().isoformat(),
    }


def force_promote_staging(model_dir: Path) -> dict:
    """نشر يدوي من staging → production (تجاوز gate)."""
    prod = Path(model_dir)
    stg = staging_dir(prod)
    if not any(stg.glob("*.joblib")) and not any(stg.glob("*.pt")):
        return {"promoted": False, "reason": "no_staging_artifacts"}
    backup_production(prod)
    copied = copy_models(stg, prod, include_meta=True)
    logger.info(f"🔓 Force promoted {len(copied)} ملف إلى production")
    return {
        "promoted": True,
        "reason": "manual_force",
        "files": copied,
        "promoted_at": datetime.now().isoformat(),
    }


def write_deploy_status(model_dir: Path, status: dict) -> None:
    path = Path(model_dir) / "deploy_status.json"
    path.write_text(json.dumps(status, indent=2, ensure_ascii=False), encoding="utf-8")


def load_deploy_status(model_dir: Path) -> dict:
    path = Path(model_dir) / "deploy_status.json"
    if not path.exists():
        return {}
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
