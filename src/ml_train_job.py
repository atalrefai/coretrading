"""
ml_train_job.py — تشغيل `python main.py --mode train-ml` في الخلفية.
"""

from __future__ import annotations

import json
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from loguru import logger

from src.json_utils import json_safe

ROOT = Path(__file__).parent.parent
DEFAULT_META = ROOT / "data" / "ml_models" / "training_meta.json"


class MLTrainJob:
    """تشغيل تدريب ML عبر سطر الأوامر دون حجب واجهة الويب."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None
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
        }

    def get_status(self) -> dict:
        return dict(self.state)

    def is_running(self) -> bool:
        return bool(self.state["running"])

    def start(self, config_path: str = "config.yaml", bars: Optional[int] = None) -> tuple[bool, str]:
        if self.state["running"]:
            return False, "التدريب قيد التشغيل"

        cmd = [sys.executable, str(ROOT / "main.py"), "--mode", "train-ml", "--config", config_path]
        if bars:
            cmd.extend(["--bars", str(bars)])

        self.state.update({
            "running": True,
            "progress": 5,
            "message": "جاري بدء التدريب...",
            "command": " ".join(cmd),
            "output": [],
            "error": None,
            "result": None,
            "started_at": datetime.now().isoformat(),
            "finished_at": None,
        })
        self._thread = threading.Thread(
            target=self._run,
            args=(cmd,),
            daemon=True,
            name="MLTrainJob",
        )
        self._thread.start()
        return True, "بدأ تدريب ML"

    def _run(self, cmd: list[str]) -> None:
        lines: list[str] = []
        try:
            self.state["message"] = "جاري التدريب..."
            self._proc = subprocess.Popen(
                cmd,
                cwd=str(ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            assert self._proc.stdout is not None
            for line in self._proc.stdout:
                text = line.rstrip()
                if text:
                    lines.append(text)
                    self.state["output"] = lines[-80:]
                    if any(k in text for k in ("✅", "اكتمل", "جاهزة", "Walk-Forward")):
                        self.state["progress"] = min(95, self.state["progress"] + 8)
                    else:
                        self.state["progress"] = min(90, self.state["progress"] + 1)

            code = self._proc.wait()
            self.state["output"] = lines

            if code == 0:
                self.state["progress"] = 100
                self.state["message"] = "اكتمل التدريب"
                self.state["result"] = self._load_training_meta()
                logger.info("✅ اكتمل تدريب ML من لوحة التحكم")
            else:
                tail = "\n".join(lines[-6:]) if lines else ""
                self.state["error"] = f"فشل التدريب (رمز الخروج {code})"
                self.state["message"] = self.state["error"]
                if tail:
                    self.state["error"] += f"\n{tail}"
                logger.error(self.state["error"])
        except Exception as e:  # noqa: BLE001
            self.state["error"] = str(e)
            self.state["message"] = f"فشل: {e}"
            logger.error(f"فشل تشغيل تدريب ML: {e}")
        finally:
            self.state["running"] = False
            self.state["finished_at"] = datetime.now().isoformat()
            self._proc = None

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
