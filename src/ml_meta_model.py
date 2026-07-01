"""
ml_meta_model.py — نموذج Meta منفصل: هل نتداول الاتجاه المقترح؟
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import joblib
import numpy as np
import pandas as pd
from loguru import logger
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score, roc_auc_score
from sklearn.preprocessing import StandardScaler

from src.ml_meta_labels import create_meta_labels


class MetaModelTrainer:
    """Classifier ثنائي: 1=profitable trade, 0=skip."""

    def __init__(self, config: Optional[dict] = None):
        config = config or {}
        ml_cfg = config.get("ml_engine", {})
        meta_cfg = ml_cfg.get("meta_model", {})
        self.enabled = meta_cfg.get("enabled", ml_cfg.get("separate_meta_model", True))
        self.min_prob = float(meta_cfg.get("min_probability", 0.55))
        self.model_dir = Path(ml_cfg.get("model_dir", "./data/ml_models"))
        self.future_bars = int(ml_cfg.get("future_bars", 10))
        risk = config.get("risk", {})
        self.atr_sl = float(ml_cfg.get("atr_sl_mult", risk.get("atr_sl_multiplier", 1.5)))
        self.atr_tp = float(ml_cfg.get("atr_tp_mult", risk.get("atr_tp_multiplier", 3.0)))

    def build_dataset(self, labeled_df, feature_names: list[str]):
        """عينات حيث Label != 0 فقط."""
        if "Label" not in labeled_df.columns:
            raise ValueError("Label column missing")
        df = labeled_df.loc[:, ~labeled_df.columns.duplicated()].copy()
        meta_y = create_meta_labels(
            df, df["Label"],
            self.future_bars, self.atr_sl, self.atr_tp,
        )
        mask = df["Label"] != 0
        sub = df.loc[mask]
        if sub.empty:
            return None, None, None
        cols = [c for c in feature_names if c in sub.columns]
        if not cols:
            return None, None, None
        rows_x: list[list[float]] = []
        rows_y: list[int] = []
        for idx in sub.index:
            row = sub.loc[idx]
            try:
                vec = [
                    float(row[c]) if c in row.index and not pd.isna(row[c]) else 0.0
                    for c in cols
                ]
            except (TypeError, ValueError):
                continue
            rows_x.append(vec)
            rows_y.append(int(meta_y.loc[idx]))
        if len(rows_x) < 50:
            return None, None, None
        X = np.asarray(rows_x, dtype=np.float32)
        y = np.asarray(rows_y, dtype=np.int64)
        return X, y, cols

    def train(self, labeled_df, feature_names: list[str], staging_dir: Optional[Path] = None) -> dict:
        if not self.enabled:
            return {"enabled": False}

        built = self.build_dataset(labeled_df, feature_names)
        if built[0] is None:
            return {"enabled": True, "error": "لا عينات meta كافية"}

        X, y, cols = built
        if len(X) < 50:
            return {"enabled": True, "error": f"عينات meta غير كافية (n={len(X)})"}

        out_dir = Path(staging_dir or self.model_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "meta_model.joblib"

        if len(np.unique(y)) < 2:
            pos_rate = float(y.mean()) if len(y) else 0.5
            default_prob = max(self.min_prob, min(0.95, pos_rate if pos_rate > 0 else 0.6))
            joblib.dump({
                "model": None,
                "scaler": None,
                "features": cols,
                "passthrough": True,
                "default_probability": default_prob,
            }, path)
            logger.warning(f"Meta-model: فئة واحدة فقط — حفظ passthrough (p={default_prob:.2f})")
            return {
                "enabled": True,
                "samples": len(X),
                "passthrough": True,
                "default_probability": default_prob,
                "path": str(path),
            }

        split = int(len(X) * 0.8)
        scaler = StandardScaler()
        Xs = scaler.fit_transform(X)
        X_tr, X_te = Xs[:split], Xs[split:]
        y_tr, y_te = y[:split], y[split:]

        model = RandomForestClassifier(
            n_estimators=120, max_depth=8, class_weight="balanced",
            random_state=42, n_jobs=-1,
        )
        model.fit(X_tr, y_tr)
        preds = model.predict(X_te)
        acc = float(accuracy_score(y_te, preds)) if len(y_te) else 0.0
        auc = 0.0
        try:
            if hasattr(model, "predict_proba") and len(np.unique(y_te)) > 1:
                auc = float(roc_auc_score(y_te, model.predict_proba(X_te)[:, 1]))
        except Exception:
            pass

        out_dir = Path(staging_dir or self.model_dir)
        out_dir.mkdir(parents=True, exist_ok=True)
        path = out_dir / "meta_model.joblib"
        joblib.dump({"model": model, "scaler": scaler, "features": cols}, path)

        pos_rate = float(y.mean())
        logger.info(f"Meta-model: {len(X)} samples, acc={acc:.2%}, auc={auc:.2f}, profitable={pos_rate:.1%}")
        return {
            "enabled": True,
            "samples": len(X),
            "test_accuracy": round(acc, 4),
            "auc": round(auc, 4),
            "profitable_rate": round(pos_rate, 4),
            "min_probability": self.min_prob,
            "path": str(path),
        }

    @staticmethod
    def load(model_dir: Path) -> Optional[dict]:
        path = Path(model_dir) / "meta_model.joblib"
        if not path.exists():
            return None
        try:
            return joblib.load(path)
        except Exception:
            return None

    def predict(self, row, data: dict, config: Optional[dict] = None) -> dict:
        if not data:
            return {"enabled": False, "take_trade": True, "probability": 1.0}
        model = data.get("model")
        scaler = data.get("scaler")
        features = data.get("features", [])
        if model is None:
            if data.get("passthrough"):
                prob = float(data.get("default_probability", 0.6))
                return {
                    "enabled": True,
                    "take_trade": prob >= self.min_prob,
                    "probability": round(prob, 3),
                    "min_probability": self.min_prob,
                    "passthrough": True,
                }
            return {"enabled": False, "take_trade": True, "probability": 1.0}

        from src.ml_features import build_live_feature_vector
        import pandas as pd
        if not isinstance(row, pd.Series):
            row = pd.Series(row)
        vec = build_live_feature_vector(row, features)
        if scaler is not None:
            vec = scaler.transform(vec)
        proba = 0.5
        if hasattr(model, "predict_proba"):
            probs = model.predict_proba(vec)[0]
            classes = list(model.classes_)
            idx = classes.index(1) if 1 in classes else 0
            proba = float(probs[idx])
        take = proba >= self.min_prob
        return {
            "enabled": True,
            "take_trade": take,
            "probability": round(proba, 3),
            "min_probability": self.min_prob,
        }
