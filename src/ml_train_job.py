"""
ml_train_job.py — تشغيل تدريب ML في خيط خلفي (متوازي).
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from loguru import logger

from src.json_utils import json_safe

ROOT = Path(__file__).parent.parent
DEFAULT_META = ROOT / "data" / "ml_models" / "training_meta.json"


class MLTrainJob:
    """تدريب ML في خيط — لا يحجب لوحة التحكم."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self.state: dict[str, Any] = {
            "running": False,
            "progress": 0,
            "message": "",
            "command": "",
            "output": [],
            "error": None,
            "result": None,
            "started_at": None,
            "finished_at": None,
            "job_type": "ml_train",
            "engine": "ml",
        }

    def get_status(self) -> dict:
        return dict(self.state)

    def is_running(self) -> bool:
        return bool(self.state["running"])

    def stop(self) -> tuple[bool, str]:
        if not self.state["running"]:
            return False, "التدريب متوقف"
        self.state["_stop_requested"] = True
        self.state["running"] = False
        self.state["message"] = "تم إيقاف التدريب"
        return True, "تم إيقاف التدريب"

    def start(self, config_path: str = "config.yaml", bars: Optional[int] = None) -> tuple[bool, str]:
        if self.state["running"]:
            return False, "التدريب قيد التشغيل"

        self.state.update({
            "_stop_requested": False,
            "running": True,
            "progress": 5,
            "message": "جاري بدء التدريب...",
            "command": f"train-ml bars={bars or 'default'}",
            "output": [],
            "error": None,
            "result": None,
            "started_at": datetime.now().isoformat(),
            "finished_at": None,
        })
        self._thread = threading.Thread(
            target=self._run,
            args=(config_path, bars),
            daemon=True,
            name="MLTrainJob",
        )
        self._thread.start()
        return True, "بدأ تدريب ML"

    def _run(self, config_path: str, bars: Optional[int]) -> None:
        import importlib
        import yaml

        try:
            self.state["message"] = "جاري التدريب..."
            self.state["progress"] = 15
            cfg = yaml.safe_load((ROOT / config_path).read_text(encoding="utf-8")) or {}
            symbol = cfg.get("trading", {}).get("symbol", "XAUUSD")
            main_mod = importlib.import_module("main")
            self.state["progress"] = 30
            main_mod.run_train_ml(cfg, symbol, bars=bars)
            self.state["progress"] = 100
            self.state["message"] = "اكتمل التدريب"
            self.state["result"] = self._load_training_meta()
            try:
                from src.inference_reload import reload_all_inference_engines
                self.state["inference_reload"] = reload_all_inference_engines(cfg)
            except Exception as reload_exc:  # noqa: BLE001
                self.state["inference_reload"] = {"error": str(reload_exc)}
            logger.info("✅ اكتمل تدريب ML")
        except SystemExit as exc:
            self.state["error"] = str(exc) or "فشل التدريب"
            self.state["message"] = self.state["error"]
        except Exception as exc:  # noqa: BLE001
            self.state["error"] = str(exc)
            self.state["message"] = f"فشل: {exc}"
            logger.error(f"فشل تدريب ML: {exc}")
        finally:
            self.state["running"] = False
            self.state["finished_at"] = datetime.now().isoformat()

    @staticmethod
    def _load_training_meta() -> Optional[dict]:
        if not DEFAULT_META.exists():
            return None
        try:
            data = json.loads(DEFAULT_META.read_text(encoding="utf-8"))
            return json_safe(data)
        except Exception:  # noqa: BLE001
            return None

    @staticmethod
    def load_training_details() -> dict:
        """تفاصيل آخر تدريب للعرض في لوحة الشفافية."""
        meta = MLTrainJob._load_training_meta() or {}
        models = meta.get("models") or {}
        summary_rows = []
        for name, info in models.items():
            if not isinstance(info, dict):
                continue
            row = {
                "name": name,
                "type": info.get("type", "—"),
                "test_accuracy": info.get("test_accuracy"),
                "train_accuracy": info.get("train_accuracy"),
                "val_accuracy": info.get("val_accuracy"),
                "best_val_accuracy": info.get("best_val_accuracy"),
                "early_stopped": info.get("early_stopped"),
                "error": info.get("error"),
            }
            report = info.get("report")
            if isinstance(report, dict):
                weighted = report.get("weighted avg") or report.get("macro avg") or {}
                row["precision"] = weighted.get("precision")
                row["recall"] = weighted.get("recall")
                row["f1"] = weighted.get("f1-score")
            summary_rows.append(row)

        return {
            "trained_at": meta.get("trained_at"),
            "pipeline_version": meta.get("pipeline_version"),
            "labeling_mode": meta.get("labeling_mode"),
            "label_distribution": meta.get("label_distribution"),
            "samples": meta.get("samples"),
            "features_count": len(meta.get("features") or []),
            "features": meta.get("features") or [],
            "rolling_window": meta.get("rolling_window"),
            "walk_forward": meta.get("walk_forward"),
            "purged_kfold": meta.get("purged_kfold"),
            "trading_metrics": meta.get("trading_metrics"),
            "monte_carlo": meta.get("monte_carlo"),
            "deploy_gate": meta.get("deploy_gate"),
            "champion_challenger": meta.get("champion_challenger"),
            "quality": meta.get("quality"),
            "pipeline_health": meta.get("pipeline_health"),
            "rl": meta.get("rl"),
            "pytorch_note": meta.get("pytorch_note"),
            "models": summary_rows,
            "meta_path": str(DEFAULT_META) if DEFAULT_META.exists() else None,
        }
