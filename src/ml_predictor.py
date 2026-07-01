"""
ml_predictor.py — استدلال موحّد لنماذج sklearn والعميقة مع تصويت ensemble.
"""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path
from typing import Optional

import joblib
import numpy as np
import pandas as pd
from loguru import logger

from src.ml_features import build_live_feature_vector, label_to_signal, get_pipeline_health

ROOT = Path(__file__).parent.parent
DEFAULT_MODEL_DIR = ROOT / "data" / "ml_models"


class MLPredictorEngine:
    """محرك تنبؤ يحمّل النماذج المدربة ويُنتج إشارة موحّدة."""

    _instance: Optional["MLPredictorEngine"] = None

    def __init__(self, config: Optional[dict] = None):
        config = config or {}
        ml_cfg = config.get("ml_engine", {})
        self.enabled = ml_cfg.get("enabled", True)
        self.model_dir = Path(ml_cfg.get("model_dir", str(DEFAULT_MODEL_DIR)))
        self.min_confidence = float(ml_cfg.get("min_confidence", 0.55))
        self.ensemble_mode = ml_cfg.get("ensemble_mode", "majority_vote")
        self.primary_model = ml_cfg.get("primary_model", "random_forest")
        self.config = config or {}
        self._sklearn_models: dict = {}
        self._deep_models: dict = {}
        self._meta_model_data = None
        self._rl_agent = None
        self._scaler = None
        self._feature_names: list[str] = []
        self._seq_len = 20
        self._loaded = False

    @classmethod
    def get(cls, config: Optional[dict] = None) -> "MLPredictorEngine":
        if cls._instance is None:
            cls._instance = cls(config)
        elif config:
            cls._instance.__init__(config)
        return cls._instance

    def load_models(self, force: bool = False) -> bool:
        if self._loaded and not force:
            return bool(self._sklearn_models or self._deep_models)

        self._sklearn_models.clear()
        self._deep_models.clear()

        scaler_path = self.model_dir / "scaler.joblib"
        if scaler_path.exists():
            data = joblib.load(scaler_path)
            self._scaler = data.get("scaler")
            self._feature_names = data.get("features", [])

        for path in self.model_dir.glob("*.joblib"):
            if path.name in ("scaler.joblib", "meta_model.joblib"):
                continue
            try:
                data = joblib.load(path)
                name = path.stem
                self._sklearn_models[name] = data
                if not self._feature_names:
                    self._feature_names = data.get("features", [])
            except Exception as e:
                    logger.debug(f"تخطي {path.name}: {e}")

        from src.ml_meta_model import MetaModelTrainer
        self._meta_model_data = MetaModelTrainer.load(self.model_dir)

        try:
            from src.ml_rl_agent import RLTradingAgent
            self._rl_agent = RLTradingAgent(self.config)
        except Exception as e:
            logger.debug(f"RL load: {e}")

        from src.ml_deep_models import DeepModelTrainer, is_torch_available, SEQ_LEN

        self._seq_len = SEQ_LEN
        if is_torch_available():
            for path in self.model_dir.glob("*.pt"):
                try:
                    trainer = DeepModelTrainer(path.stem)
                    trainer.load(path)
                    self._deep_models[path.stem] = trainer
                except Exception as e:
                    logger.debug(f"تخطي {path.name}: {e}")

        self._loaded = True
        count = len(self._sklearn_models) + len(self._deep_models)
        logger.info(f"ML Predictor: {count} نموذج محمّل")
        return count > 0

    def predict(self, row: pd.Series, df: Optional[pd.DataFrame] = None) -> dict:
        """
        إنتاج إشارة ML مع ثقة وتفاصيل التصويت.

        Returns:
            {signal, confidence, ml_models, enabled, method}
        """
        if not self.enabled:
            return {"signal": "HOLD", "confidence": 0, "enabled": False}

        if not self._loaded:
            self.load_models()
        if not self._sklearn_models and not self._deep_models:
            return {"signal": "HOLD", "confidence": 0, "enabled": False, "error": "لا نماذج مدربة"}

        votes: list[tuple[str, float, str]] = []

        # sklearn
        feat_vec = build_live_feature_vector(row, self._feature_names)
        if self._scaler is not None:
            feat_scaled = self._scaler.transform(feat_vec)
        else:
            feat_scaled = feat_vec

        for name, data in self._sklearn_models.items():
            model = data.get("model")
            if model is None:
                continue
            try:
                pred = int(model.predict(feat_scaled)[0])
                proba = 0.6
                if hasattr(model, "predict_proba"):
                    probs = model.predict_proba(feat_scaled)[0]
                    classes = list(model.classes_)
                    idx = classes.index(pred) if pred in classes else 0
                    proba = float(probs[idx])
                sig = label_to_signal(pred)
                votes.append((sig, proba, name))
            except Exception as e:
                logger.debug(f"sklearn {name}: {e}")

        # deep — يحتاج buffer تسلسلي
        if df is not None and len(df) >= self._seq_len and self._deep_models:
            try:
                from src.ml_features import available_feature_columns
                cols = [c for c in self._feature_names if c in df.columns]
                seq_df = df[cols].tail(self._seq_len).dropna()
                if len(seq_df) >= self._seq_len:
                    seq = seq_df.values.astype(np.float32)
                    if self._scaler is not None:
                        seq = self._scaler.transform(seq)
                    seq_input = seq.reshape(1, self._seq_len, -1)
                    for name, trainer in self._deep_models.items():
                        sig, conf = trainer.predict(seq_input)
                        votes.append((sig, conf, name))
            except Exception as e:
                logger.debug(f"deep predict: {e}")

        if self._rl_agent is not None:
            try:
                state = feat_vec.flatten().astype(np.float32)
                rl_out = self._rl_agent.predict(state)
                if rl_out.get("enabled") and rl_out.get("signal") != "HOLD":
                    votes.append((rl_out["signal"], float(rl_out.get("confidence", 0.5)), "rl_agent"))
            except Exception as e:
                logger.debug(f"RL predict: {e}")

        if not votes:
            return {"signal": "HOLD", "confidence": 0, "enabled": True}

        final_signal, final_conf = self._aggregate_votes(votes)

        meta_info = {}
        if final_signal != "HOLD" and self._meta_model_data:
            from src.ml_meta_model import MetaModelTrainer
            meta_info = MetaModelTrainer(self.config).predict(row, self._meta_model_data, self.config)
            if meta_info.get("enabled") and not meta_info.get("take_trade", True):
                final_signal = "HOLD"
                final_conf = float(meta_info.get("probability", 0))

        return {
            "signal": final_signal,
            "confidence": round(final_conf, 3),
            "enabled": True,
            "method": self.ensemble_mode,
            "votes": [{"model": m, "signal": s, "confidence": round(c, 3)} for s, c, m in votes],
            "models_count": len(votes),
            "meta_filter": meta_info,
        }

    def _aggregate_votes(self, votes: list[tuple[str, float, str]]) -> tuple[str, float]:
        if self.ensemble_mode == "weighted":
            scores = {"BUY": 0.0, "SELL": 0.0, "HOLD": 0.0}
            for sig, conf, _ in votes:
                scores[sig] += conf
            best = max(scores, key=scores.get)
            total = sum(scores.values()) or 1
            return best, scores[best] / total

        # majority vote مع متوسط ثقة الفائز
        signals = [v[0] for v in votes]
        counter = Counter(signals)
        best, count = counter.most_common(1)[0]
        confs = [v[1] for v in votes if v[0] == best]
        conf = sum(confs) / len(confs) if confs else 0.5
        # تعزيز عند إجماع
        if count == len(votes) and best != "HOLD":
            conf = min(1.0, conf * 1.15)
        return best, conf

    def predict_batch(self, df: pd.DataFrame, indices: list[int]) -> dict[int, dict]:
        """تنبؤات sklearn دفعية لاختبار خلفي سريع."""
        if not self._loaded:
            self.load_models()
        if not self._sklearn_models or not self._feature_names:
            return {}

        valid: list[int] = []
        rows: list[np.ndarray] = []
        for i in indices:
            row = df.iloc[i]
            if pd.isna(row.get("ATR")) or float(row.get("ATR") or 0) <= 0:
                continue
            try:
                vec = build_live_feature_vector(row, self._feature_names).flatten()
                rows.append(vec)
                valid.append(i)
            except Exception:
                continue

        if not rows:
            return {}

        X = np.vstack(rows)
        if self._scaler is not None:
            X = self._scaler.transform(X)

        votes_by_idx: dict[int, list[tuple[str, float, str]]] = {i: [] for i in valid}
        for name, data in self._sklearn_models.items():
            model = data.get("model")
            if model is None:
                continue
            try:
                preds = model.predict(X)
                probas = model.predict_proba(X) if hasattr(model, "predict_proba") else None
                classes = list(getattr(model, "classes_", []))
                for j, idx in enumerate(valid):
                    pred = int(preds[j])
                    proba = 0.6
                    if probas is not None and classes:
                        pos = classes.index(pred) if pred in classes else 0
                        proba = float(probas[j][pos])
                    votes_by_idx[idx].append((label_to_signal(pred), proba, name))
            except Exception as e:
                logger.debug(f"batch sklearn {name}: {e}")

        out: dict[int, dict] = {}
        for idx, votes in votes_by_idx.items():
            if not votes:
                out[idx] = {"signal": "HOLD", "confidence": 0, "enabled": True, "votes": []}
                continue
            sig, conf = self._aggregate_votes(votes)
            out[idx] = {
                "signal": sig,
                "confidence": round(conf, 3),
                "enabled": True,
                "method": self.ensemble_mode,
                "votes": [{"model": m, "signal": s, "confidence": round(c, 3)} for s, c, m in votes],
                "models_count": len(votes),
            }
        return out

    def get_status(self) -> dict:
        meta_path = self.model_dir / "training_meta.json"
        meta = {}
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))

        champion = {}
        ch_path = self.model_dir / "champion_meta.json"
        if ch_path.exists():
            champion = json.loads(ch_path.read_text(encoding="utf-8"))

        from src.ml_explain import load_explain_artifact
        from src.ml_drift import load_baseline

        health = meta.get("pipeline_health") or get_pipeline_health(meta)
        return {
            "enabled": self.enabled,
            "loaded": self._loaded,
            "sklearn_models": list(self._sklearn_models.keys()),
            "deep_models": list(self._deep_models.keys()),
            "features_count": len(self._feature_names),
            "features": meta.get("features", self._feature_names),
            "last_training": meta.get("trained_at"),
            "training_summary": meta.get("models", {}),
            "pipeline_version": meta.get("pipeline_version"),
            "labeling_mode": meta.get("labeling_mode"),
            "use_meta_labels": meta.get("use_meta_labels"),
            "separate_meta_model": meta.get("separate_meta_model"),
            "meta_model": meta.get("meta_model"),
            "deploy_status": meta.get("deploy_status"),
            "transaction_costs": meta.get("transaction_costs"),
            "label_distribution": meta.get("label_distribution"),
            "walk_forward": meta.get("walk_forward"),
            "purged_kfold": meta.get("purged_kfold"),
            "trading_metrics": meta.get("trading_metrics"),
            "monte_carlo": meta.get("monte_carlo"),
            "deploy_gate": meta.get("deploy_gate"),
            "champion_challenger": meta.get("champion_challenger"),
            "champion": champion,
            "quality": meta.get("quality"),
            "pipeline_health": health,
            "feature_importance": meta.get("feature_importance") or load_explain_artifact(self.model_dir),
            "drift_baseline": bool(load_baseline(self.model_dir)),
            "rl": meta.get("rl"),
            "meta_model_loaded": self._meta_model_data is not None,
        }
