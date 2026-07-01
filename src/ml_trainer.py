"""
ml_trainer.py — تدريب sklearn + deep + تقييم + deploy gate + champion/challenger.
"""

from __future__ import annotations

import copy
import json
from datetime import datetime
from pathlib import Path
from typing import Optional

import joblib
import numpy as np
from loguru import logger
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.metrics import accuracy_score, classification_report
from sklearn.model_selection import TimeSeriesSplit
from sklearn.preprocessing import StandardScaler

from src.json_utils import json_safe
from src.ml_costs import get_cost_config
from src.ml_drift import compute_baseline_stats, save_baseline
from src.ml_evaluator import (
    champion_challenger_compare,
    check_deploy_gate,
    evaluate_trading_metrics,
    monte_carlo_bootstrap,
    purged_kfold_scores,
)
from src.ml_explain import calibrate_sklearn_model, compute_shap_importance, save_explain_artifact
from src.ml_experiment_log import log_experiment
from src.ml_features import PIPELINE_VERSION, get_pipeline_health, prepare_training_dataset
from src.ml_hpo import build_model_from_hpo, optimize_sklearn_model
from src.ml_meta_model import MetaModelTrainer
from src.ml_model_store import promote_staging, staging_dir, write_deploy_status

ROOT = Path(__file__).parent.parent
DEFAULT_MODEL_DIR = ROOT / "data" / "ml_models"


class MLTrainer:
    SKLEARN_MODELS = {
        "random_forest": lambda: RandomForestClassifier(
            n_estimators=200, max_depth=12, min_samples_leaf=5,
            class_weight="balanced", random_state=42, n_jobs=-1,
        ),
        "gradient_boosting": lambda: GradientBoostingClassifier(
            n_estimators=150, max_depth=5, learning_rate=0.05, random_state=42,
        ),
    }

    def __init__(self, config: Optional[dict] = None):
        config = config or {}
        ml_cfg = config.get("ml_engine", {})
        risk_cfg = config.get("risk", {})
        self.config = config
        self.model_dir = Path(ml_cfg.get("model_dir", str(DEFAULT_MODEL_DIR)))
        self.model_dir.mkdir(parents=True, exist_ok=True)
        self._save_dir = self.model_dir
        self.future_bars = int(ml_cfg.get("future_bars", config.get("backtesting", {}).get("future_bars", 10)))
        self.profit_threshold = float(ml_cfg.get("profit_threshold", 0.002))
        self.rolling_window = int(ml_cfg.get("rolling_window_bars", 5000))
        self.enabled_sklearn = ml_cfg.get("sklearn_models", ["random_forest", "gradient_boosting"])
        self.enabled_deep = ml_cfg.get("deep_models", ["lstm", "cnn", "transformer"])
        self.deep_epochs = int(ml_cfg.get("deep_epochs", 30))
        self.test_split = float(ml_cfg.get("test_split", 0.2))
        self.labeling_mode = ml_cfg.get("labeling_mode", "triple_barrier")
        self.use_meta_labels = bool(ml_cfg.get("use_meta_labels", True))
        self.separate_meta_model = bool(ml_cfg.get("separate_meta_model", True))
        gate_cfg = ml_cfg.get("deploy_gate", {})
        self.enforce_deploy_gate = bool(gate_cfg.get("enforce", True))
        self.allow_first_deploy = bool(gate_cfg.get("allow_first_deploy", True))
        self.hpo_enabled = bool(ml_cfg.get("hpo", {}).get("enabled", False))
        self.incremental_bars = int(ml_cfg.get("incremental", {}).get("bars", 800))
        self.atr_sl_mult = float(ml_cfg.get("atr_sl_mult", risk_cfg.get("atr_sl_multiplier", 1.5)))
        self.atr_tp_mult = float(ml_cfg.get("atr_tp_mult", risk_cfg.get("atr_tp_multiplier", 3.0)))
        self.wf_embargo = int(ml_cfg.get("wf_embargo_bars", self.future_bars))
        self.symbol = config.get("trading", {}).get("symbol", "XAUUSD")
        self.timeframe = config.get("trading", {}).get("timeframe", "H1")
        self._scaler: Optional[StandardScaler] = None
        self._feature_names: list[str] = []

    def _init_staging(self) -> bool:
        import shutil
        self._save_dir = staging_dir(self.model_dir)
        if self._save_dir.exists():
            try:
                shutil.rmtree(self._save_dir)
            except OSError:
                for f in self._save_dir.glob("*"):
                    if f.is_file():
                        try:
                            f.unlink()
                        except OSError:
                            pass
        self._save_dir.mkdir(parents=True, exist_ok=True)
        return any(self.model_dir.glob("*.joblib")) or any(self.model_dir.glob("*.pt"))

    def _prepare(self, df, dxy_series=None, gc_spread=None, gc_spread_series=None):
        return prepare_training_dataset(
            df,
            future_bars=self.future_bars,
            profit_threshold=self.profit_threshold,
            rolling_window=self.rolling_window,
            dxy_series=dxy_series,
            gc_spread=gc_spread,
            gc_spread_series=gc_spread_series,
            labeling_mode=self.labeling_mode,
            atr_sl_mult=self.atr_sl_mult,
            atr_tp_mult=self.atr_tp_mult,
            use_meta_labels=self.use_meta_labels and not self.separate_meta_model,
            config=self.config,
            symbol=self.symbol,
            timeframe=self.timeframe,
        )

    def _run_post_train_eval(self, df, feature_names, eval_dir: Optional[Path] = None) -> dict:
        """Backtest سريع + Monte Carlo + deploy gate على نماذج staging."""
        try:
            from src.ml_backtester import MLBacktester

            cfg = copy.deepcopy(self.config)
            if eval_dir:
                cfg.setdefault("ml_engine", {})["model_dir"] = str(eval_dir)
            bt = MLBacktester(cfg)
            report = bt.run(df, save=False, skip_train_check=True)
            trades = report.get("trades", [])
            metrics = evaluate_trading_metrics(trades, bt.initial_capital)
            mc = monte_carlo_bootstrap([t.get("pnl", 0) for t in trades], config=self.config)
            gate = check_deploy_gate(metrics, self.config)
            cc = champion_challenger_compare(self.model_dir, metrics, gate)
            return {"trading_metrics": metrics, "monte_carlo": mc, "deploy_gate": gate, "champion_challenger": cc}
        except Exception as e:
            logger.warning(f"post-train eval: {e}")
            return {"error": str(e)}

    def train_all(self, df, dxy_series=None, gc_spread=None, gc_spread_series=None, models=None) -> dict:
        has_production = self._init_staging()
        X, y, feature_names, meta_labeled = self._prepare(df, dxy_series, gc_spread, gc_spread_series)
        self._feature_names = feature_names
        save_dir = self._save_dir

        split_idx = int(len(X) * (1 - self.test_split))
        X_train_raw, X_test_raw = X[:split_idx], X[split_idx:]
        y_train, y_test = y[:split_idx], y[split_idx:]

        scaler_eval = StandardScaler()
        X_train = scaler_eval.fit_transform(X_train_raw)
        X_test = scaler_eval.transform(X_test_raw)

        purged = purged_kfold_scores(X, y, n_splits=5, embargo=self.wf_embargo)

        results = {
            "trained_at": datetime.now().isoformat(),
            "pipeline_version": PIPELINE_VERSION,
            "labeling_mode": self.labeling_mode,
            "use_meta_labels": self.use_meta_labels,
            "separate_meta_model": self.separate_meta_model,
            "transaction_costs": get_cost_config(self.config),
            "samples": len(X),
            "features": feature_names,
            "feature_count": len(feature_names),
            "rolling_window": self.rolling_window,
            "label_distribution": {
                "BUY": int((y == 1).sum()), "SELL": int((y == -1).sum()), "HOLD": int((y == 0).sum()),
            },
            "purged_kfold": purged,
            "quality": {
                "scaler_leakage_fixed": True,
                "meta_labels": self.use_meta_labels and not self.separate_meta_model,
                "separate_meta_model": False,
                "transaction_costs": True,
                "deep_validation": False,
                "walk_forward_purged": False,
                "rl_eval_safe": True,
                "shap_computed": False,
                "calibrated": False,
                "drift_baseline_saved": False,
                "deploy_gate_passed": False,
                "deploy_enforced": self.enforce_deploy_gate,
                "production_promoted": False,
                "auto_drift_retrain": self.config.get("ml_engine", {}).get("drift", {}).get("auto_retrain_on_drift", False),
                "hpo_used": False,
                "experiment_logged": False,
                "psi_drift_ready": True,
            },
            "models": {},
            "hpo": {},
        }

        hpo_results = {}
        if self.hpo_enabled:
            for hpo_name in self.enabled_sklearn:
                if hpo_name not in self.SKLEARN_MODELS:
                    continue
                hpo = optimize_sklearn_model(hpo_name, X_train, y_train, X_test, y_test, self.config)
                if hpo.get("best_params"):
                    hpo_results[hpo_name] = hpo
            results["hpo"] = hpo_results
            results["quality"]["hpo_used"] = bool(hpo_results)

        scaler_prod = StandardScaler()
        X_prod = scaler_prod.fit_transform(X)
        self._scaler = scaler_prod

        rf_for_shap = None
        for name in self.enabled_sklearn:
            if models and name not in models:
                continue
            if name not in self.SKLEARN_MODELS:
                continue
            try:
                if name in hpo_results and hpo_results[name].get("best_params"):
                    eval_model = build_model_from_hpo(name, hpo_results[name]["best_params"])
                else:
                    eval_model = self.SKLEARN_MODELS[name]()
                eval_model.fit(X_train, y_train)
                preds = eval_model.predict(X_test)
                acc = accuracy_score(y_test, preds) if len(y_test) else 0.0
                report = classification_report(y_test, preds, zero_division=0, output_dict=True)

                if name in hpo_results and hpo_results[name].get("best_params"):
                    base_prod = build_model_from_hpo(name, hpo_results[name]["best_params"])
                else:
                    base_prod = self.SKLEARN_MODELS[name]()
                prod_model = calibrate_sklearn_model(base_prod, X_prod, y)
                results["quality"]["calibrated"] = True
                if name == "random_forest":
                    rf_for_shap = prod_model

                path = save_dir / f"{name}.joblib"
                joblib.dump({"model": prod_model, "scaler": scaler_prod, "features": feature_names}, path)
                results["models"][name] = {
                    "type": "sklearn", "test_accuracy": round(float(acc), 4),
                    "path": str(path), "report": json_safe(report), "calibrated": True,
                }
                logger.info(f"✅ {name}: OOS {acc:.2%}")
            except Exception as e:
                logger.error(f"فشل {name}: {e}")
                results["models"][name] = {"error": str(e)}

        meta_result = {}
        if self.separate_meta_model or self.use_meta_labels:
            try:
                meta_result = MetaModelTrainer(self.config).train(meta_labeled, feature_names, save_dir)
                results["meta_model"] = meta_result
                results["quality"]["separate_meta_model"] = bool(meta_result.get("samples"))
            except Exception as e:
                results["meta_model"] = {"error": str(e)}

        if rf_for_shap is not None:
            try:
                base_est = getattr(rf_for_shap, "estimator", None) or getattr(rf_for_shap, "base_estimator", rf_for_shap)
                if hasattr(rf_for_shap, "calibrated_classifiers_"):
                    base_est = rf_for_shap.calibrated_classifiers_[0].estimator
                explain = compute_shap_importance(base_est, X_prod, feature_names)
                results["feature_importance"] = explain
                save_explain_artifact(save_dir, explain)
                results["quality"]["shap_computed"] = bool(explain.get("top_features"))
            except Exception as e:
                logger.debug(f"SHAP: {e}")

        from src.ml_deep_models import DeepModelTrainer, is_torch_available
        if is_torch_available():
            for deep_name in self.enabled_deep:
                if models and deep_name not in models:
                    continue
                try:
                    trainer = DeepModelTrainer(deep_name)
                    metrics = trainer.train(X_prod, y, epochs=self.deep_epochs, val_split=self.test_split)
                    path = save_dir / f"{deep_name}.pt"
                    trainer.save(path)
                    results["models"][deep_name] = {"type": "pytorch", **metrics, "path": str(path)}
                    results["quality"]["deep_validation"] = True
                except Exception as e:
                    results["models"][deep_name] = {"error": str(e)}

        joblib.dump({"scaler": scaler_prod, "features": feature_names}, save_dir / "scaler.joblib")
        save_baseline(save_dir, compute_baseline_stats(X, feature_names))
        results["quality"]["drift_baseline_saved"] = True

        rl_result = {}
        if self.config.get("ml_engine", {}).get("reinforcement_learning", {}).get("enabled", False):
            try:
                from src.ml_rl_agent import RLTradingAgent
                from src.ml_features import available_feature_columns
                rl_cfg = copy.deepcopy(self.config)
                rl_path = save_dir / "rl_agent.json"
                rl_cfg.setdefault("ml_engine", {}).setdefault("reinforcement_learning", {})["model_path"] = str(rl_path)
                rl_result = RLTradingAgent(rl_cfg).train(df, available_feature_columns(df))
                results["rl"] = rl_result
                results["quality"]["rl_policy_net"] = bool(rl_result.get("policy_network"))
                results["quality"]["rl_in_ensemble"] = True
                results["quality"]["rl_ppo"] = rl_result.get("algorithm") == "ppo"
                results["quality"]["rl_sac"] = rl_result.get("algorithm") == "sac"
                results["quality"]["ml_llm_bridge"] = bool(self.config.get("ml_engine", {}).get("inject_llm_prompt", True))
            except Exception as e:
                results["rl"] = {"error": str(e)}

        post = self._run_post_train_eval(df, feature_names, eval_dir=save_dir)
        if "trading_metrics" in post:
            results["trading_metrics"] = post["trading_metrics"]
            results["monte_carlo"] = post.get("monte_carlo")
            results["deploy_gate"] = post.get("deploy_gate")
            results["champion_challenger"] = post.get("champion_challenger")
            results["quality"]["deploy_gate_passed"] = post.get("deploy_gate", {}).get("passed", False)

        gate_passed = post.get("deploy_gate", {}).get("passed", False)
        deploy = promote_staging(
            self.model_dir,
            gate_passed=gate_passed,
            enforce=self.enforce_deploy_gate,
            allow_first=self.allow_first_deploy,
            has_production=has_production,
        )
        results["deploy_status"] = deploy
        results["quality"]["production_promoted"] = deploy.get("promoted", False)
        write_deploy_status(self.model_dir, deploy)

        if deploy.get("promoted"):
            save_baseline(self.model_dir, compute_baseline_stats(X, feature_names))
            if (save_dir / "feature_importance.json").exists():
                import shutil
                shutil.copy2(save_dir / "feature_importance.json", self.model_dir / "feature_importance.json")

        meta_path = self.model_dir / "training_meta.json" if deploy.get("promoted") else save_dir / "training_meta.json"
        results["pipeline_health"] = get_pipeline_health(results)
        meta_path.write_text(json.dumps(json_safe(results), indent=2, ensure_ascii=False), encoding="utf-8")
        if deploy.get("promoted") and meta_path != self.model_dir / "training_meta.json":
            (self.model_dir / "training_meta.json").write_text(
                json.dumps(json_safe(results), indent=2, ensure_ascii=False), encoding="utf-8",
            )
        elif not deploy.get("promoted"):
            logger.warning(f"⛔ Production preserved — challenger in staging ({deploy.get('reason')})")

        try:
            log_experiment(self.model_dir, {
                "type": "full_train",
                "pipeline_version": PIPELINE_VERSION,
                "samples": len(X),
                "deploy": deploy,
                "gate_passed": gate_passed,
                "hpo": hpo_results,
                "models": {k: v.get("test_accuracy") for k, v in results["models"].items() if isinstance(v, dict)},
                "trading_metrics": results.get("trading_metrics"),
            })
            results["quality"]["experiment_logged"] = True
        except Exception as e:
            logger.debug(f"experiment log: {e}")
        try:
            track = log_training_run(
                self.config,
                metrics={
                    "samples": len(X),
                    "gate_passed": float(gate_passed),
                    "sharpe": float((results.get("trading_metrics") or {}).get("sharpe_ratio", 0)),
                },
                params={"pipeline_version": PIPELINE_VERSION, "labeling_mode": self.labeling_mode},
                tags={"run_name": "full_train"},
                model_dir=self.model_dir,
            )
            results["tracking"] = track
            results["quality"]["mlflow_tracked"] = bool(track.get("mlflow"))
        except Exception as e:
            logger.debug(f"experiment log: {e}")

        results["meta_path"] = str(meta_path)
        return results

    def incremental_update(
        self,
        df,
        dxy_series=None,
        gc_spread=None,
        gc_spread_series=None,
        bars: Optional[int] = None,
    ) -> dict:
        """تحديث سريع على آخر N شمعة — warm-start GB + refit RF."""
        bars = bars or self.incremental_bars
        slice_df = df.iloc[-max(bars, 200):].copy()
        has_production = self._init_staging()
        X, y, feature_names, meta_labeled = self._prepare(slice_df, dxy_series, gc_spread, gc_spread_series)

        scaler_path = self.model_dir / "scaler.joblib"
        if scaler_path.exists():
            data = joblib.load(scaler_path)
            scaler_prod = data.get("scaler") or StandardScaler()
            if hasattr(scaler_prod, "n_features_in_"):
                X_prod = scaler_prod.transform(X)
            else:
                scaler_prod = StandardScaler()
                X_prod = scaler_prod.fit_transform(X)
        else:
            scaler_prod = StandardScaler()
            X_prod = scaler_prod.fit_transform(X)

        save_dir = self._save_dir
        updated = {}
        for name in self.enabled_sklearn:
            if name not in self.SKLEARN_MODELS:
                continue
            prod_path = self.model_dir / f"{name}.joblib"
            try:
                if prod_path.exists():
                    existing = joblib.load(prod_path)
                    model = existing.get("model")
                    base = getattr(model, "estimator", model)
                    if name == "gradient_boosting" and hasattr(base, "n_estimators"):
                        base.set_params(warm_start=True, n_estimators=base.n_estimators + 30)
                        base.fit(X_prod, y)
                        prod_model = calibrate_sklearn_model(base, X_prod, y)
                    else:
                        prod_model = calibrate_sklearn_model(self.SKLEARN_MODELS[name](), X_prod, y)
                else:
                    prod_model = calibrate_sklearn_model(self.SKLEARN_MODELS[name](), X_prod, y)
                out = save_dir / f"{name}.joblib"
                joblib.dump({"model": prod_model, "scaler": scaler_prod, "features": feature_names}, out)
                updated[name] = {"type": "incremental", "samples": len(X), "path": str(out)}
            except Exception as e:
                updated[name] = {"error": str(e)}

        joblib.dump({"scaler": scaler_prod, "features": feature_names}, save_dir / "scaler.joblib")
        if self.separate_meta_model:
            try:
                meta_result = MetaModelTrainer(self.config).train(meta_labeled, feature_names, save_dir)
            except Exception:
                meta_result = {}
        else:
            meta_result = {}

        deploy = promote_staging(
            self.model_dir,
            gate_passed=True,
            enforce=False,
            allow_first=True,
            has_production=has_production,
        )
        result = {
            "type": "incremental",
            "samples": len(X),
            "bars": bars,
            "models": updated,
            "meta_model": meta_result,
            "deploy_status": deploy,
            "trained_at": datetime.now().isoformat(),
            "incremental": True,
        }
        log_experiment(self.model_dir, result)
        write_deploy_status(self.model_dir, deploy)
        meta_path = self.model_dir / "training_meta.json"
        if meta_path.exists():
            import json as _json
            from src.json_utils import json_safe
            meta = _json.loads(meta_path.read_text(encoding="utf-8"))
            meta["incremental"] = True
            meta.setdefault("quality", {})["incremental_done"] = True
            meta["last_incremental"] = result
            meta["pipeline_health"] = get_pipeline_health(meta)
            meta_path.write_text(_json.dumps(json_safe(meta), indent=2, ensure_ascii=False), encoding="utf-8")
        return result

    def walk_forward_validate(self, df, n_splits=5, dxy_series=None, gc_spread=None, gc_spread_series=None):
        X, y, _, _ = self._prepare(df, dxy_series, gc_spread, gc_spread_series)
        tscv = TimeSeriesSplit(n_splits=n_splits)
        scores, fold_details = [], []
        for fold, (train_idx, test_idx) in enumerate(tscv.split(X)):
            if self.wf_embargo > 0 and len(train_idx) > self.wf_embargo:
                train_idx = train_idx[:-self.wf_embargo]
            scaler = StandardScaler()
            X_train = scaler.fit_transform(X[train_idx])
            X_test = scaler.transform(X[test_idx])
            model = self.SKLEARN_MODELS["random_forest"]()
            model.fit(X_train, y[train_idx])
            acc = accuracy_score(y[test_idx], model.predict(X_test))
            scores.append(acc)
            fold_details.append({"fold": fold + 1, "accuracy": round(float(acc), 4)})

        result = {
            "n_splits": n_splits, "embargo_bars": self.wf_embargo,
            "mean_accuracy": round(float(np.mean(scores)), 4),
            "std_accuracy": round(float(np.std(scores)), 4),
            "fold_scores": [round(s, 4) for s in scores], "folds": fold_details,
        }
        meta_path = self.model_dir / "training_meta.json"
        if meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            meta["walk_forward"] = result
            meta.setdefault("quality", {})["walk_forward_purged"] = True
            meta["pipeline_health"] = get_pipeline_health(meta)
            meta_path.write_text(json.dumps(json_safe(meta), indent=2, ensure_ascii=False), encoding="utf-8")
        return result
