"""
ml_backtester.py — اختبار خلفي لنماذج ML (sklearn / عميق) بدون LLM.
يدعم Walk-Forward مع إعادة تدريب Rolling Window لكل قطعة.
"""

from __future__ import annotations

import json
import os
import threading
from datetime import datetime
from typing import Any, Optional

import numpy as np
import pandas as pd
from loguru import logger
from tqdm import tqdm

from src.backtester import LLMBacktester
from src.ml_predictor import MLPredictorEngine
from src.ml_trainer import MLTrainer
from src.risk_manager import build_risk_manager_from_config


def _bars_per_day(timeframe: str) -> int:
    mapping = {
        "M1": 1440, "M5": 288, "M15": 96, "M30": 48,
        "H1": 24, "H4": 6, "D1": 1, "W1": 1,
    }
    return mapping.get(timeframe.upper(), 24)


class MLBacktester:
    """محاكاة تداول بناءً على تنبؤات ML فقط."""

    def __init__(self, config: dict):
        self.config = config
        bt_cfg = config.get("backtesting", {})
        ml_bt = config.get("ml_engine", {}).get("backtest", {})
        trading = config.get("trading", {})

        self.initial_capital = float(ml_bt.get("initial_capital", bt_cfg.get("initial_capital", 1000)))
        self.risk_per_trade = float(ml_bt.get("risk_per_trade", trading.get("risk_percent", 0.5)))
        self.start_idx = int(ml_bt.get("start_idx", bt_cfg.get("start_idx", 50)))
        self.future_bars = int(ml_bt.get("future_bars", bt_cfg.get("future_bars", 10)))
        self.step = int(ml_bt.get("step", bt_cfg.get("step", 5)))
        self.min_confidence = float(
            ml_bt.get("min_confidence", config.get("ml_engine", {}).get("min_confidence", 0.55))
        )
        self.window_days = int(ml_bt.get("window_days", bt_cfg.get("window_days", 30)))
        self.test_days = int(ml_bt.get("test_days", bt_cfg.get("test_days", 7)))
        self.retrain_if_missing = ml_bt.get("retrain_if_missing", True)
        self.train_split = float(ml_bt.get("train_split", 0.7))
        self.output_dir = ml_bt.get("output_dir", bt_cfg.get("output_dir", "./data/backtest_results"))
        self.symbol = trading.get("symbol", "XAUUSD")
        self.timeframe = trading.get("timeframe", "H1")

        self.risk_manager = build_risk_manager_from_config(config)
        self.predictor = MLPredictorEngine.get(config)
        self._metrics = LLMBacktester.__new__(LLMBacktester)
        self._metrics.initial_capital = self.initial_capital
        self.fast_mode = False
        self.max_samples: Optional[int] = None
        self.batch_ml = True
        self.lightweight_context = False

    def apply_run_profile(self, profile: dict) -> None:
        self.step = int(profile.get("step", self.step))
        self.start_idx = int(profile.get("start_idx", self.start_idx))
        self.future_bars = int(profile.get("future_bars", self.future_bars))
        self.max_samples = profile.get("max_samples")
        self.fast_mode = bool(profile.get("fast_mode", self.fast_mode))
        self.batch_ml = bool(profile.get("batch_ml", self.batch_ml))
        self.lightweight_context = bool(profile.get("lightweight_context", self.lightweight_context))

    def min_bars_after_indicators(self) -> int:
        return self.start_idx + self.future_bars + self.step + 5

    def _simulate_trade(
        self, df: pd.DataFrame, entry_idx: int, signal: str,
        entry_price: float, sl: float, tp: float, capital: float,
    ) -> dict:
        risk_amount = capital * (self.risk_per_trade / 100)
        sl_dist = abs(entry_price - sl)
        if sl_dist <= 0:
            return {"pnl": 0, "result": "skip", "bars": 0, "profit": 0}

        rr_ratio = abs(tp - entry_price) / sl_dist if sl_dist else 2.0
        end_idx = min(entry_idx + self.future_bars, len(df) - 1)

        for j in range(entry_idx + 1, end_idx + 1):
            bar = df.iloc[j]
            if signal == "BUY":
                if bar["low"] <= sl:
                    pnl = -risk_amount
                    break
                if bar["high"] >= tp:
                    pnl = risk_amount * rr_ratio
                    break
            elif signal == "SELL":
                if bar["high"] >= sl:
                    pnl = -risk_amount
                    break
                if bar["low"] <= tp:
                    pnl = risk_amount * rr_ratio
                    break
        else:
            exit_price = float(df.iloc[end_idx]["close"])
            if signal == "BUY":
                pnl_pct = (exit_price - entry_price) / entry_price
            else:
                pnl_pct = (entry_price - exit_price) / entry_price
            pnl = capital * pnl_pct
            result = "win" if pnl > 0 else "loss"
            from src.ml_costs import apply_trade_costs
            pnl = apply_trade_costs(pnl, entry_price, capital, self.config)
            return {"pnl": pnl, "result": result, "bars": end_idx - entry_idx, "profit": pnl}

        from src.ml_costs import apply_trade_costs
        pnl = apply_trade_costs(pnl, entry_price, capital, self.config)
        result = "win" if pnl > 0 else "loss"
        return {"pnl": pnl, "result": result, "bars": j - entry_idx, "profit": pnl}

    def _ensure_models(self, df: pd.DataFrame) -> None:
        if self.predictor.load_models():
            return
        if not self.retrain_if_missing:
            raise RuntimeError("لا نماذج ML مدربة — شغّل التدريب أولاً")
        split = max(200, int(len(df) * self.train_split))
        logger.info(f"تدريب تلقائي على أول {split} شمعة قبل Backtest...")
        trainer = MLTrainer(self.config)
        trainer.train_all(df.iloc[:split])
        self.predictor.load_models(force=True)
        if not self.predictor._sklearn_models and not self.predictor._deep_models:
            raise RuntimeError("فشل تدريب النماذج للـ backtest")

    def run(
        self,
        df: pd.DataFrame,
        save: bool = True,
        skip_train_check: bool = False,
        on_progress: Optional[Any] = None,
    ) -> dict:
        from src.backtest_fast import build_sample_indices, live_preview

        if not skip_train_check:
            self._ensure_models(df)

        capital = self.initial_capital
        peak = capital
        max_dd = 0.0
        trades: list[dict] = []
        equity_curve = [capital]
        end_idx = len(df) - self.future_bars - 1
        indices = build_sample_indices(self.start_idx, end_idx, self.step, self.max_samples)
        total = len(indices)
        diag = {
            "bars_total": len(df),
            "sample_points": total,
            "skipped_hold": 0,
            "skipped_confidence": 0,
            "skipped_zcte": 0,
            "fast_mode": self.fast_mode,
            "batch_ml": self.batch_ml,
        }
        mode_label = "سريع" if self.fast_mode else "كامل"
        logger.info(f"ML Backtest {mode_label} على {total} نقطة...")
        from src.backtest_html_report import build_trade_context
        from datetime import datetime as _dt
        run_started = _dt.now()

        batch_preds: dict[int, dict] = {}
        if self.batch_ml and self.predictor._sklearn_models:
            batch_preds = self.predictor.predict_batch(df, indices)

        for n, i in enumerate(tqdm(indices, desc="ML Backtesting")):
            row = df.iloc[i]
            if pd.isna(row.get("ATR")) or float(row.get("ATR") or 0) <= 0:
                continue

            if i in batch_preds:
                pred = batch_preds[i]
            else:
                slice_df = df.iloc[max(0, i - 250): i + 1]
                pred = self.predictor.predict(row, slice_df)

            signal = pred.get("signal", "HOLD")
            conf = float(pred.get("confidence", 0))

            if signal == "HOLD":
                diag["skipped_hold"] += 1
                continue
            if conf < self.min_confidence:
                diag["skipped_confidence"] += 1
                continue

            if self.config.get("zcte", {}).get("enabled"):
                try:
                    from src.indicators import get_market_condition
                    from src.decision.zcte_backtest import gate_backtest_bar
                    slice_df = df.iloc[max(0, i - 250): i + 1]
                    cond = get_market_condition(slice_df)
                    llm_stub = {"signal": signal, "confidence": round(conf * 10, 1) if conf <= 1 else conf}
                    zcte_sig, zcte_skip = gate_backtest_bar(
                        llm_stub,
                        atie_report=None,
                        row=row,
                        df=slice_df,
                        condition=cond,
                        config=self.config,
                        ml_signal=pred,
                    )
                    if zcte_skip:
                        diag["skipped_zcte"] += 1
                        continue
                    signal = zcte_sig.get("signal", signal)
                    zc = float(zcte_sig.get("confidence", conf) or 0)
                    conf = zc / 10.0 if zc > 1 else zc
                except Exception as zcte_err:  # noqa: BLE001
                    logger.debug(f"ML ZCTE backtest: {zcte_err}")

            entry = float(row["close"])
            atr = float(row["ATR"])
            atr_avg = float(df["ATR"].iloc[max(0, i - 50): i + 1].mean())
            sl, tp = self.risk_manager.calculate_sl_tp(
                signal, entry, atr, atr_avg=atr_avg,
            )

            trade_result = self._simulate_trade(df, i, signal, entry, sl, tp, capital)
            if trade_result["result"] == "skip":
                continue

            capital += trade_result["pnl"]
            peak = max(peak, capital)
            dd = (peak - capital) / peak * 100 if peak > 0 else 0
            max_dd = max(max_dd, dd)
            equity_curve.append(capital)

            ctx = None
            if not self.lightweight_context:
                ctx = build_trade_context(df, i, "ml", ml_pred=pred)

            trades.append({
                "time": str(df.index[i]),
                "signal": signal,
                "confidence": round(conf, 3),
                "model_votes": pred.get("votes", []),
                "entry": entry,
                "sl": sl,
                "tp": tp,
                "pnl": trade_result["pnl"],
                "profit": trade_result.get("profit", trade_result["pnl"]),
                "result": trade_result["result"],
                "bars": trade_result.get("bars", 0),
                "context": ctx,
            })

            if on_progress and (n % 5 == 0 or n == total - 1):
                pct = 40 + int(55 * (n + 1) / max(total, 1))
                preview = live_preview(trades, equity_curve, n + 1, total, fast_mode=self.fast_mode)
                on_progress(
                    pct,
                    f"ML {n + 1}/{total} · {len(trades)} trades · WR {preview['win_rate']:.0f}%",
                    preview,
                )

        diag["trades_taken"] = len(trades)
        metrics = self._metrics.calculate_advanced_metrics(trades, equity_curve)
        final_capital = equity_curve[-1] if equity_curve else self.initial_capital
        report = self._format_report(metrics, trades, equity_curve, max_dd, final_capital)
        report["run_mode"] = "fast" if self.fast_mode else "full"
        report["diagnostics"] = diag
        from src.backtest_meta import build_run_meta, enrich_report_with_meta
        run_meta = build_run_meta(
            run_started=run_started,
            run_finished=_dt.now(),
            df=df,
            indices=indices,
            diagnostics=diag,
            symbol=self.symbol,
            timeframe=self.timeframe,
            step=self.step,
            engine="ml",
        )
        report = enrich_report_with_meta(report, run_meta)
        if save:
            from src.backtest_html_report import write_backtest_html
            html_path = write_backtest_html(
                self.output_dir, "ml_report", "ml", "ML Backtest — تقرير موسّع",
                metrics, trades, equity_curve,
                report_extra={"run_meta": run_meta, "diagnostics": diag},
            )
            report["html_report"] = html_path
            self._save_report(report, trades)
        report["trades"] = trades
        report["equity_curve"] = equity_curve
        return report

    def run_with_walk_forward(self, df: pd.DataFrame) -> dict:
        """Walk-Forward: تدريب على نافذة → اختبار → تقديم النافذة."""
        bars_per_day = _bars_per_day(self.timeframe)
        window_bars = self.window_days * bars_per_day
        test_bars = self.test_days * bars_per_day
        segments: list[dict] = []
        all_trades: list[dict] = []
        equity_curve = [self.initial_capital]
        capital = self.initial_capital

        start = self.start_idx
        while start + window_bars + test_bars < len(df):
            train_end = start + window_bars
            test_end = min(train_end + test_bars, len(df) - self.future_bars)
            train_df = df.iloc[start:train_end]
            test_df = df.iloc[train_end:test_end]

            if len(train_df) < 200 or len(test_df) < 30:
                break

            logger.info(
                f"ML Walk-Forward: تدريب {df.index[start]} → {df.index[train_end - 1]} | "
                f"اختبار {df.index[train_end]} → {df.index[test_end - 1]}"
            )

            trainer = MLTrainer(self.config)
            trainer.train_all(train_df)
            self.predictor.load_models(force=True)

            old_capital = capital
            self.initial_capital = capital
            self._metrics.initial_capital = capital

            seg_report = self.run(test_df, save=False, skip_train_check=True)
            net = seg_report.get("advanced_metrics", {}).get("net_profit", 0)
            capital = old_capital + net

            seg_trades = seg_report.get("trades", [])
            all_trades.extend(seg_trades)
            for t in seg_trades:
                equity_curve.append(equity_curve[-1] + t.get("pnl", 0))

            segments.append({
                "train_from": str(df.index[start]),
                "train_to": str(df.index[train_end - 1]),
                "test_from": str(df.index[train_end]),
                "test_to": str(df.index[test_end - 1]),
                "metrics": seg_report.get("advanced_metrics", {}),
                "trades_count": len(seg_trades),
            })

            self.initial_capital = self.config.get("backtesting", {}).get("initial_capital", 1000)
            self._metrics.initial_capital = self.initial_capital
            start += test_bars

        self.initial_capital = float(
            self.config.get("ml_engine", {}).get("backtest", {}).get(
                "initial_capital",
                self.config.get("backtesting", {}).get("initial_capital", 1000),
            )
        )
        self._metrics.initial_capital = self.initial_capital

        aggregate = self._metrics.calculate_advanced_metrics(all_trades, equity_curve)
        report = self._format_report(aggregate, all_trades, equity_curve, aggregate.get("max_drawdown", 0), capital)
        report["walk_forward"] = True
        report["segments"] = segments
        report["segment_count"] = len(segments)
        from src.backtest_html_report import write_backtest_html
        html_path = write_backtest_html(
            self.output_dir, "ml_report", "ml", "ML Walk-Forward — تقرير موسّع",
            aggregate, all_trades, equity_curve,
            report_extra={"segments": segments, "walk_forward": True},
        )
        report["html_report"] = html_path
        self._save_report(report, all_trades, prefix="ml_wf_backtest")
        report["trades"] = all_trades
        report["equity_curve"] = equity_curve
        return report

    def _format_report(
        self, metrics: dict, trades: list, equity_curve: list,
        max_drawdown: float, capital: float,
    ) -> dict:
        return {
            "backtest_type": "ml",
            "إجمالي الصفقات": metrics.get("total_trades", 0),
            "صفقات رابحة": metrics.get("wins_count", 0),
            "صفقات خاسرة": metrics.get("losses_count", 0),
            "نسبة الربح %": f"{metrics.get('win_rate', 0):.1f}%",
            "رأس المال الابتدائي": f"${self.initial_capital:,.2f}",
            "رأس المال النهائي": f"${capital:,.2f}",
            "العائد الكلي %": f"{metrics.get('total_return', 0):.1f}%",
            "أقصى تراجع %": f"{max_drawdown:.1f}%",
            "Profit Factor": f"{metrics.get('profit_factor', 0):.2f}",
            "Sharpe Ratio": f"{metrics.get('sharpe_ratio', 0):.2f}",
            "Sortino Ratio": f"{metrics.get('sortino_ratio', 0):.2f}",
            "Calmar Ratio": f"{metrics.get('calmar_ratio', 0):.2f}",
            "Expectancy": f"${metrics.get('expectancy', 0):.2f}",
            "advanced_metrics": metrics,
            "equity_curve": equity_curve,
        }

    def _save_report(self, report: dict, trades: list, prefix: str = "ml_backtest") -> None:
        os.makedirs(self.output_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self.output_dir, f"{prefix}_{ts}.json")
        save_data = {k: v for k, v in report.items() if k not in ("trades", "equity_curve")}
        save_data["trade_count"] = len(trades)
        if hr := save_data.get("html_report"):
            save_data["html_report"] = os.path.basename(str(hr).replace("\\", "/"))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(save_data, f, ensure_ascii=False, indent=2, default=str)
        trades_path = os.path.join(self.output_dir, f"{prefix.replace('backtest', 'trades')}_{ts}.json")
        if prefix == "ml_wf_backtest":
            trades_path = os.path.join(self.output_dir, f"ml_wf_trades_{ts}.json")
        with open(trades_path, "w", encoding="utf-8") as f:
            json.dump(trades, f, ensure_ascii=False, indent=2, default=str)
        logger.info(f"📊 ML Backtest محفوظ: {path}")

    def _generate_html(self, metrics: dict, trades: list, equity_curve: list, title: str = "ML Backtest") -> str:
        os.makedirs(self.output_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self.output_dir, f"ml_report_{ts}.html")
        trades_rows = "".join(
            f"<tr><td>{t.get('time','')}</td><td>{t.get('signal','')}</td>"
            f"<td>{t.get('confidence','')}</td><td>{t.get('pnl',0):.2f}</td>"
            f"<td>{t.get('result','')}</td></tr>"
            for t in trades[:200]
        )
        eq_json = json.dumps(equity_curve)
        html = f"""<!DOCTYPE html><html lang="ar" dir="rtl"><head><meta charset="UTF-8">
<title>{title}</title>
<script src="https://cdn.plot.ly/plotly-2.27.0.min.js"></script>
<style>body{{font-family:sans-serif;background:#0f172a;color:#e2e8f0;padding:2rem}}
.metric{{display:inline-block;margin:1rem;padding:1rem;background:#1e293b;border-radius:8px}}</style>
</head><body>
<h1>{title}</h1>
<div class="metric">Win Rate: {metrics.get('win_rate', 0):.1f}%</div>
<div class="metric">Sharpe: {metrics.get('sharpe_ratio', 0):.2f}</div>
<div class="metric">Max DD: {metrics.get('max_drawdown', 0):.1f}%</div>
<div class="metric">Profit Factor: {metrics.get('profit_factor', 0):.2f}</div>
<div id="equity-chart" style="height:400px"></div>
<h2>الصفقات ({len(trades)})</h2>
<table border="1" cellpadding="6"><tr><th>الوقت</th><th>إشارة</th><th>ثقة</th><th>PNL</th><th>نتيجة</th></tr>
{trades_rows}</table>
<script>
Plotly.newPlot('equity-chart', [{{x: Array.from({{length:{len(equity_curve)}}}, (_,i)=>i), y:{eq_json}, type:'scatter', fill:'tozeroy'}}],
{{paper_bgcolor:'#0f172a', plot_bgcolor:'#1e293b', font:{{color:'#e2e8f0'}}}});
</script></body></html>"""
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        return os.path.basename(path)


class MLBacktestJob:
    """تشغيل ML Backtest في خيط خلفي (متوازي)."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self.state: dict[str, Any] = {
            "running": False,
            "progress": 0,
            "message": "",
            "result": None,
            "error": None,
            "started_at": None,
            "finished_at": None,
            "job_type": "ml_backtest",
            "engine": "ml",
        }

    def get_status(self) -> dict:
        return dict(self.state)

    def is_running(self) -> bool:
        return bool(self.state["running"])

    def start(
        self,
        config: dict,
        bars: Optional[int] = None,
        walk_forward: bool = False,
        fast: bool = False,
        config_path: str = "config.yaml",
    ) -> tuple[bool, str]:
        if self.state["running"]:
            return False, "ML Backtest قيد التشغيل"

        self._thread = threading.Thread(
            target=self._run,
            args=(config, bars, walk_forward, fast),
            daemon=True,
            name="MLBacktestJob",
        )
        self._thread.start()
        label = "سريع" if fast else "كامل"
        return True, f"بدأ ML Backtest ({label})"

    def _run(self, config: dict, bars: Optional[int], walk_forward: bool, fast: bool = False) -> None:
        from src.thread_job import DictJobState
        from src.worker_runner import run_ml_backtest

        store = DictJobState(self.state)
        self.state.update({
            "running": True,
            "progress": 0,
            "message": "جاري التحضير...",
            "result": None,
            "error": None,
            "started_at": datetime.now().isoformat(),
            "finished_at": None,
            "walk_forward": walk_forward,
        })
        try:
            run_ml_backtest(config, store, {"bars": bars, "walk_forward": walk_forward, "fast": fast})
        except Exception as exc:  # noqa: BLE001
            if self.state.get("running"):
                store.finish(error=str(exc), message=f"فشل: {exc}")


