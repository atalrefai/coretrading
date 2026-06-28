"""
ml_evaluator.py — Monte Carlo، Purged CV، Deploy Gate، Champion/Challenger.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Optional

import numpy as np
from loguru import logger
from sklearn.metrics import accuracy_score
from sklearn.model_selection import TimeSeriesSplit
from sklearn.preprocessing import StandardScaler

ROOT = Path(__file__).parent.parent


def purged_kfold_scores(
    X: np.ndarray,
    y: np.ndarray,
    n_splits: int = 5,
    embargo: int = 10,
    model_factory=None,
) -> dict:
    """Purged TimeSeriesSplit مع scaler per-fold."""
    if model_factory is None:
        from sklearn.ensemble import RandomForestClassifier
        model_factory = lambda: RandomForestClassifier(
            n_estimators=100, max_depth=10, class_weight="balanced",
            random_state=42, n_jobs=-1,
        )

    tscv = TimeSeriesSplit(n_splits=n_splits)
    scores = []
    for train_idx, test_idx in tscv.split(X):
        if embargo > 0 and len(train_idx) > embargo:
            train_idx = train_idx[:-embargo]
        scaler = StandardScaler()
        X_tr = scaler.fit_transform(X[train_idx])
        X_te = scaler.transform(X[test_idx])
        model = model_factory()
        model.fit(X_tr, y[train_idx])
        preds = model.predict(X_te)
        scores.append(float(accuracy_score(y[test_idx], preds)))

    return {
        "n_splits": n_splits,
        "embargo": embargo,
        "mean_accuracy": round(float(np.mean(scores)), 4) if scores else 0,
        "std_accuracy": round(float(np.std(scores)), 4) if scores else 0,
        "fold_scores": [round(s, 4) for s in scores],
    }


def monte_carlo_bootstrap(
    pnls: list[float],
    n_simulations: int = 1000,
    initial_capital: float = 1000.0,
    config: Optional[dict] = None,
) -> dict:
    """Bootstrap على PnL مع خصم slippage عشوائي."""
    if not pnls:
        return {"enabled": False, "simulations": 0}

    from src.ml_costs import get_cost_config
    cost_cfg = get_cost_config(config)
    slip = cost_cfg.get("slippage_pct", 0.0001)

    rng = np.random.default_rng(42)
    pnls_arr = np.array(pnls, dtype=float)
    final_returns = []
    max_drawdowns = []

    for _ in range(n_simulations):
        noise = rng.uniform(0, slip * initial_capital, size=len(pnls_arr))
        sample = rng.choice(pnls_arr, size=len(pnls_arr), replace=True) - noise
        equity = initial_capital + np.cumsum(sample)
        curve = np.concatenate([[initial_capital], initial_capital + np.cumsum(sample)])
        peak = np.maximum.accumulate(curve)
        dd = (peak - curve) / np.maximum(peak, 1e-9) * 100
        max_drawdowns.append(float(dd.max()))
        final_returns.append(float((curve[-1] - initial_capital) / initial_capital * 100))

    return {
        "enabled": True,
        "simulations": n_simulations,
        "return_mean_pct": round(float(np.mean(final_returns)), 2),
        "return_p5_pct": round(float(np.percentile(final_returns, 5)), 2),
        "return_p95_pct": round(float(np.percentile(final_returns, 95)), 2),
        "max_dd_mean_pct": round(float(np.mean(max_drawdowns)), 2),
        "max_dd_p95_pct": round(float(np.percentile(max_drawdowns, 95)), 2),
        "prob_profit_pct": round(float(np.mean(np.array(final_returns) > 0) * 100), 1),
    }


def evaluate_trading_metrics(trades: list[dict], initial_capital: float = 1000.0) -> dict:
    """Sharpe, PF, Win Rate, Max DD من قائمة صفقات."""
    if not trades:
        return {"total_trades": 0, "sharpe_ratio": 0, "profit_factor": 0, "win_rate": 0, "max_drawdown": 0}

    pnls = [float(t.get("pnl", 0)) for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    gross_profit = sum(wins) if wins else 0
    gross_loss = abs(sum(losses)) if losses else 0
    pf = gross_profit / gross_loss if gross_loss > 0 else float("inf")

    equity = [initial_capital]
    for p in pnls:
        equity.append(equity[-1] + p)
    returns = []
    for i in range(1, len(equity)):
        if equity[i - 1] > 0:
            returns.append((equity[i] - equity[i - 1]) / equity[i - 1])

    sharpe = 0.0
    if len(returns) > 1 and np.std(returns) > 0:
        sharpe = float(np.mean(returns) / np.std(returns) * np.sqrt(252))

    peak = equity[0]
    max_dd = 0.0
    for e in equity:
        peak = max(peak, e)
        dd = (peak - e) / peak * 100 if peak > 0 else 0
        max_dd = max(max_dd, dd)

    return {
        "total_trades": len(trades),
        "win_rate": round(len(wins) / len(pnls) * 100, 1) if pnls else 0,
        "profit_factor": round(pf, 3) if pf != float("inf") else 999.0,
        "sharpe_ratio": round(sharpe, 3),
        "max_drawdown": round(max_dd, 2),
        "net_profit": round(equity[-1] - initial_capital, 2),
        "expectancy": round(sum(pnls) / len(pnls), 2) if pnls else 0,
    }


def check_deploy_gate(metrics: dict, config: Optional[dict] = None) -> dict:
    """هل يسمح بنشر النموذج الجديد؟"""
    cfg = (config or {}).get("ml_engine", {}).get("deploy_gate", {})
    min_sharpe = float(cfg.get("min_sharpe", 0.5))
    min_pf = float(cfg.get("min_profit_factor", 1.1))
    min_trades = int(cfg.get("min_trades", 10))
    min_win_rate = float(cfg.get("min_win_rate", 40))

    sharpe = float(metrics.get("sharpe_ratio", 0))
    pf = float(metrics.get("profit_factor", 0))
    trades = int(metrics.get("total_trades", 0))
    wr = float(metrics.get("win_rate", 0))

    checks = {
        "sharpe_ok": sharpe >= min_sharpe,
        "pf_ok": pf >= min_pf,
        "trades_ok": trades >= min_trades,
        "win_rate_ok": wr >= min_win_rate,
    }
    passed = all(checks.values())
    return {
        "passed": passed,
        "checks": checks,
        "thresholds": {
            "min_sharpe": min_sharpe,
            "min_profit_factor": min_pf,
            "min_trades": min_trades,
            "min_win_rate": min_win_rate,
        },
        "metrics": metrics,
        "message": "✅ اجتاز gate النشر" if passed else "❌ لم يجتز gate النشر — النموذج في وضع challenger",
    }


def champion_challenger_compare(
    model_dir: Path,
    new_metrics: dict,
    gate_result: dict,
) -> dict:
    """مقارنة challenger vs champion وحفظ الأفضل."""
    model_dir = Path(model_dir)
    champion_path = model_dir / "champion_meta.json"
    challenger_path = model_dir / "challenger_meta.json"

    challenger = {
        "saved_at": datetime.now().isoformat(),
        "metrics": new_metrics,
        "gate": gate_result,
    }
    challenger_path.write_text(json.dumps(challenger, indent=2, ensure_ascii=False), encoding="utf-8")

    champion = None
    if champion_path.exists():
        try:
            champion = json.loads(champion_path.read_text(encoding="utf-8"))
        except Exception:
            champion = None

    promoted = False
    reason = "أول نموذج — champion"
    if gate_result.get("passed"):
        if champion is None:
            promoted = True
        else:
            ch_sharpe = float(champion.get("metrics", {}).get("sharpe_ratio", 0))
            new_sharpe = float(new_metrics.get("sharpe_ratio", 0))
            if new_sharpe >= ch_sharpe:
                promoted = True
                reason = f"challenger أفضل Sharpe ({new_sharpe:.2f} >= {ch_sharpe:.2f})"
            else:
                reason = f"champion أ retained Sharpe ({ch_sharpe:.2f} > {new_sharpe:.2f})"
    else:
        reason = "challenger لم يجتز deploy gate"

    if promoted and gate_result.get("passed"):
        champion_meta = {**challenger, "role": "champion", "promoted_at": datetime.now().isoformat()}
        champion_path.write_text(json.dumps(champion_meta, indent=2, ensure_ascii=False), encoding="utf-8")
        backup = model_dir / "champion_backup"
        backup.mkdir(exist_ok=True)
        for pattern in ("*.joblib", "*.pt"):
            for f in model_dir.glob(pattern):
                if f.name != "scaler.joblib":
                    try:
                        shutil.copy2(f, backup / f.name)
                    except Exception:
                        pass

    return {
        "promoted": promoted,
        "reason": reason,
        "champion_sharpe": champion.get("metrics", {}).get("sharpe_ratio") if champion else None,
        "challenger_sharpe": new_metrics.get("sharpe_ratio"),
        "gate_passed": gate_result.get("passed", False),
    }
