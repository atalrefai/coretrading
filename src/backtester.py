"""
backtester.py — اختبار خلفي محسّن مع مقاييس احترافية و Walk-Forward
"""

import json
import os
from datetime import datetime, timedelta
from typing import Any, Optional

import numpy as np
import pandas as pd
from loguru import logger
from tqdm import tqdm

from src.prompt_builder import convert_to_text_prompt
from src.risk_manager import RiskManager, RiskConfig
from src.trading_llm import TradingLLM


class LLMBacktester:
    """محاكاة تداول النموذج مع مقاييس متقدمة."""

    def __init__(
        self,
        model: TradingLLM,
        initial_capital: float = 1000.0,
        risk_per_trade: float = 1.0,
        min_confidence: int = 7,
        start_idx: int = 50,
        future_bars: int = 10,
        step: int = 5,
        symbol: str = "XAUUSD",
        timeframe: str = "H1",
        use_few_shot: bool = False,
        output_dir: str = "./data/backtest_results",
        mtf_analyzer=None,
        trade_memory=None,
        calendar=None,
    ):
        self.model = model
        self.initial_capital = initial_capital
        self.risk_per_trade = risk_per_trade
        self.start_idx = start_idx
        self.future_bars = future_bars
        self.step = step
        self.symbol = symbol
        self.timeframe = timeframe
        self.use_few_shot = use_few_shot
        self.output_dir = output_dir
        self.mtf_analyzer = mtf_analyzer
        self.trade_memory = trade_memory
        self.calendar = calendar
        self.risk_manager = RiskManager(RiskConfig(min_model_confidence=min_confidence))
        self.mtf_filter = True
        self.mtf_min_confluence = 50.0
        self.compact_prompt = True
        self.skip_memory = False
        self.skip_calendar = False
        self.technical_prefilter = False
        self.lightweight_context = False
        self.max_samples: Optional[int] = None
        self.fast_mode = False
        self._backtest_max_tokens: Optional[int] = None
        self.config: dict = {}

    @staticmethod
    def _pseudo_mtf(row, df_slice: pd.DataFrame) -> dict:
        from src.indicators import row_scalar

        ema9, ema21, ema50 = row_scalar(row, "EMA_9"), row_scalar(row, "EMA_21"), row_scalar(row, "EMA_50")
        if ema9 > ema21 > ema50:
            h4 = h1 = m15 = "BULLISH"
        elif ema9 < ema21 < ema50:
            h4 = h1 = m15 = "BEARISH"
        else:
            trend = row_scalar(row, "Trend")
            h4 = "BULLISH" if trend > 0 else "BEARISH" if trend < 0 else "NEUTRAL"
            h1 = h4
            m15 = "BULLISH" if row_scalar(row, "MACD_Hist") > 0 else "BEARISH"
        trends = [t for t in (h4, h1, m15) if t != "NEUTRAL"]
        bullish, bearish = trends.count("BULLISH"), trends.count("BEARISH")
        confluence = (max(bullish, bearish) / 3) * 100 if trends else 0
        action = "HOLD — No Confluence"
        if confluence >= 50:
            if h4 == "BULLISH" and m15 == "BULLISH":
                action = "BUY"
            elif h4 == "BEARISH" and m15 == "BEARISH":
                action = "SELL"
        return {"confluence_score": round(confluence, 1), "recommended_action": action}

    def _simulate_trade(self, df, entry_idx, signal, entry_price, sl, tp, capital) -> dict:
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
                    return {"pnl": -risk_amount, "result": "loss", "bars": j - entry_idx, "profit": -risk_amount}
                if bar["high"] >= tp:
                    return {"pnl": risk_amount * rr_ratio, "result": "win", "bars": j - entry_idx, "profit": risk_amount * rr_ratio}
            elif signal == "SELL":
                if bar["high"] >= sl:
                    return {"pnl": -risk_amount, "result": "loss", "bars": j - entry_idx, "profit": -risk_amount}
                if bar["low"] <= tp:
                    return {"pnl": risk_amount * rr_ratio, "result": "win", "bars": j - entry_idx, "profit": risk_amount * rr_ratio}

        exit_price = df.iloc[end_idx]["close"]
        pnl_pct = (exit_price - entry_price) / entry_price if signal == "BUY" else (entry_price - exit_price) / entry_price
        pnl = capital * pnl_pct
        return {"pnl": pnl, "result": "win" if pnl > 0 else "loss", "bars": end_idx - entry_idx, "profit": pnl}

    def apply_run_profile(self, profile: dict) -> None:
        """تطبيق ملف fast/full على إعدادات التشغيل."""
        self.step = int(profile.get("step", self.step))
        self.start_idx = int(profile.get("start_idx", self.start_idx))
        self.future_bars = int(profile.get("future_bars", self.future_bars))
        self.max_samples = profile.get("max_samples")
        self.compact_prompt = bool(profile.get("compact_prompt", self.compact_prompt))
        self.skip_memory = bool(profile.get("skip_memory", self.skip_memory))
        self.skip_calendar = bool(profile.get("skip_calendar", self.skip_calendar))
        self.technical_prefilter = bool(profile.get("technical_prefilter", self.technical_prefilter))
        self.lightweight_context = bool(profile.get("lightweight_context", self.lightweight_context))
        self.fast_mode = bool(profile.get("fast_mode", self.fast_mode))
        self._backtest_max_tokens = profile.get("llm_max_tokens")

    def run(
        self,
        df: pd.DataFrame,
        mtf_data: Optional[dict] = None,
        on_progress: Optional[Any] = None,
    ) -> dict:
        from src.backtest_fast import build_sample_indices, live_preview, technical_prefilter_pass

        capital = self.initial_capital
        peak_capital = capital
        max_drawdown = 0.0
        trades = []
        confidences = []
        equity_curve = [capital]
        end_idx = len(df) - self.future_bars - 1
        indices = build_sample_indices(self.start_idx, end_idx, self.step, self.max_samples)
        total = len(indices)
        diag = {
            "bars_total": len(df),
            "sample_points": total,
            "llm_calls": 0,
            "skipped_mtf": 0,
            "skipped_prefilter": 0,
            "skipped_signal": 0,
            "fast_mode": self.fast_mode,
        }

        mode_label = "سريع" if self.fast_mode else "كامل"
        logger.info(f"Backtest {mode_label} على {total} نقطة...")

        from src.backtest_html_report import build_trade_context

        run_started = datetime.now()
        memory_ctx = ""
        cal_ctx = ""
        if not self.skip_memory and self.trade_memory:
            memory_ctx = self.trade_memory.format_for_prompt()
        if not self.skip_calendar and self.calendar:
            cal_ctx = self.calendar.format_for_prompt()

        orig_max_tokens = getattr(self.model, "analysis_max_tokens", None)
        if self._backtest_max_tokens and orig_max_tokens:
            self.model.analysis_max_tokens = min(orig_max_tokens, self._backtest_max_tokens)

        ml_batch_preds: dict[int, dict] = {}
        bt_cfg = self.config.get("backtesting", {})
        if (
            self.config.get("zcte", {}).get("enabled")
            and bt_cfg.get("full_pipeline", True)
            and bt_cfg.get("use_ml_in_backtest", True)
            and self.config.get("ml_engine", {}).get("enabled", True)
        ):
            fast_prof = bt_cfg.get("fast", {})
            use_batch = fast_prof.get("batch_ml", True) if self.fast_mode else bt_cfg.get("batch_ml", True)
            if use_batch:
                try:
                    from src.ml_predictor import MLPredictorEngine
                    predictor = MLPredictorEngine.get(self.config)
                    predictor.load_models()
                    ml_batch_preds = predictor.predict_batch(df, list(indices))
                    diag["ml_batch_preds"] = len(ml_batch_preds)
                except Exception as ml_err:  # noqa: BLE001
                    logger.debug(f"Backtest ML batch: {ml_err}")

        try:
            for n, i in enumerate(tqdm(indices, desc="Backtesting")):
                row = df.iloc[i]
                slice_df = df.iloc[max(0, i - 120): i + 1] if self.compact_prompt else df.iloc[: i + 1]
                bar_mtf = mtf_data or self._pseudo_mtf(row, slice_df)

                if self.mtf_filter:
                    score = float(bar_mtf.get("confluence_score", 0))
                    if score < self.mtf_min_confluence:
                        diag["skipped_mtf"] += 1
                        continue

                if self.technical_prefilter and not technical_prefilter_pass(row):
                    diag["skipped_prefilter"] += 1
                    continue

                prompt = convert_to_text_prompt(
                    row, slice_df, symbol=self.symbol,
                    use_few_shot=self.use_few_shot and not self.fast_mode,
                    mtf_data=bar_mtf,
                    trade_memory_context=memory_ctx,
                    calendar_context=cal_ctx,
                    compact=self.compact_prompt,
                )
                signal_data = self.model.analyze_market(prompt, entry_price=float(row["close"]))
                diag["llm_calls"] += 1

                if self.config.get("zcte", {}).get("enabled"):
                    try:
                        from src.indicators import get_market_condition
                        from src.decision.zcte_backtest import gate_backtest_bar
                        cond = get_market_condition(slice_df)
                        ml_pred = ml_batch_preds.get(i)
                        signal_data, skip_reason = gate_backtest_bar(
                            signal_data,
                            atie_report=None,
                            row=row,
                            df=slice_df,
                            condition=cond,
                            config=self.config,
                            ml_signal=ml_pred,
                            mtf_data=bar_mtf,
                        )
                        if skip_reason:
                            diag["skipped_signal"] += 1
                            continue
                    except Exception as zcte_err:  # noqa: BLE001
                        logger.debug(f"ZCTE backtest skip: {zcte_err}")

                confidences.append(signal_data.get("confidence", 0))

                if on_progress and (n % 2 == 0 or n == total - 1):
                    pct = 40 + int(55 * (n + 1) / max(total, 1))
                    preview = live_preview(trades, equity_curve, n + 1, total, fast_mode=self.fast_mode)
                    on_progress(
                        pct,
                        f"LLM {n + 1}/{total} · {len(trades)} trades · WR {preview['win_rate']:.0f}%",
                        preview,
                    )

                ok, _ = self.risk_manager.validate_signal(signal_data)
                if not ok:
                    diag["skipped_signal"] += 1
                    continue

                if self.mtf_filter and signal_data["signal"] != "HOLD":
                    action = bar_mtf.get("recommended_action", "")
                    if action == "BUY" and signal_data["signal"] != "BUY":
                        diag["skipped_signal"] += 1
                        continue
                    if action == "SELL" and signal_data["signal"] != "SELL":
                        diag["skipped_signal"] += 1
                        continue

                entry_price = row["close"]
                atr = row["ATR"]
                sl, tp = self.risk_manager.calculate_sl_tp(
                    signal_data["signal"], entry_price, atr,
                    signal_data.get("stop_loss"), signal_data.get("take_profit"),
                )
                trade_result = self._simulate_trade(df, i, signal_data["signal"], entry_price, sl, tp, capital)
                capital += trade_result["pnl"]
                peak_capital = max(peak_capital, capital)
                dd = (peak_capital - capital) / peak_capital * 100 if peak_capital > 0 else 0
                max_drawdown = max(max_drawdown, dd)
                equity_curve.append(capital)

                ctx = None
                if not self.lightweight_context:
                    ctx = build_trade_context(
                        df, i, "llm", signal_data=signal_data, mtf_data=bar_mtf,
                    )

                trades.append({
                    "time": str(df.index[i]),
                    "signal": signal_data["signal"],
                    "confidence": signal_data["confidence"],
                    "entry": entry_price, "sl": sl, "tp": tp,
                    "pnl": trade_result["pnl"],
                    "profit": trade_result.get("profit", trade_result["pnl"]),
                    "result": trade_result["result"],
                    "reason": signal_data.get("reason", ""),
                    "bars": trade_result.get("bars", 0),
                    "context": ctx,
                })
        finally:
            if self._backtest_max_tokens and orig_max_tokens is not None:
                self.model.analysis_max_tokens = orig_max_tokens

        diag["trades_taken"] = len(trades)
        diag["sample_points"] = total

        metrics = self.calculate_advanced_metrics(trades, equity_curve)
        run_finished = datetime.now()
        from src.backtest_meta import build_run_meta, enrich_report_with_meta
        run_meta = build_run_meta(
            run_started=run_started,
            run_finished=run_finished,
            df=df,
            indices=indices,
            diagnostics=diag,
            symbol=self.symbol,
            timeframe=self.timeframe,
            step=self.step,
            engine="llm",
        )
        report = {
            "backtest_type": "llm",
            "run_mode": "fast" if self.fast_mode else "full",
            "diagnostics": diag,
            "إجمالي الصفقات": metrics["total_trades"],
            "صفقات رابحة": metrics.get("wins_count", 0),
            "صفقات خاسرة": metrics.get("losses_count", 0),
            "نسبة الربح %": f"{metrics['win_rate']:.1f}%",
            "رأس المال الابتدائي": f"${self.initial_capital:,.2f}",
            "رأس المال النهائي": f"${capital:,.2f}",
            "العائد الكلي %": f"{metrics['total_return']:.1f}%",
            "أقصى تراجع %": f"{max_drawdown:.1f}%",
            "Profit Factor": f"{metrics['profit_factor']:.2f}",
            "Sharpe Ratio": f"{metrics.get('sharpe_ratio', 0):.2f}",
            "Sortino Ratio": f"{metrics.get('sortino_ratio', 0):.2f}",
            "Calmar Ratio": f"{metrics.get('calmar_ratio', 0):.2f}",
            "Expectancy": f"${metrics.get('expectancy', 0):.2f}",
            "معدل الثقة": f"{sum(confidences)/len(confidences):.1f}/10" if confidences else "0",
            "advanced_metrics": metrics,
            "equity_curve": equity_curve,
            "trades": trades,
        }
        report = enrich_report_with_meta(report, run_meta)
        self._print_report(report)
        from src.backtest_html_report import write_backtest_html
        html_path = write_backtest_html(
            self.output_dir, "report", "llm", "LLM Backtest — تقرير موسّع",
            metrics, trades, equity_curve,
            report_extra={"run_meta": run_meta, "diagnostics": diag},
        )
        report["html_report"] = html_path
        self._save_report(report)
        return report

    def run_with_walk_forward(
        self,
        df: pd.DataFrame,
        window_days: int = 30,
        test_days: int = 7,
        bars_per_day: int = 24,
    ) -> dict:
        """Walk-Forward: تدريب على نافذة ثم اختبار على التالية."""
        window_bars = window_days * bars_per_day
        test_bars = test_days * bars_per_day
        results = []
        start = self.start_idx

        while start + window_bars + test_bars < len(df):
            train_end = start + window_bars
            test_end = min(train_end + test_bars, len(df) - self.future_bars)
            test_df = df.iloc[train_end:test_end].copy()
            if len(test_df) < 50:
                break

            logger.info(f"Walk-Forward: اختبار {df.index[train_end]} → {df.index[test_end-1]}")
            old_start = self.start_idx
            self.start_idx = max(10, min(50, len(test_df) // 4))
            segment_report = self.run(test_df)
            self.start_idx = old_start
            results.append({
                "train_from": str(df.index[start]),
                "test_from": str(df.index[train_end]),
                "test_to": str(df.index[test_end - 1]),
                "metrics": segment_report.get("advanced_metrics", {}),
            })
            start += test_bars

        return {"segments": results, "segment_count": len(results)}

    def calculate_advanced_metrics(self, trades: list, equity_curve: list) -> dict:
        if not trades:
            return {"total_trades": 0, "win_rate": 0, "profit_factor": 0, "total_return": 0}

        wins = [t for t in trades if t["result"] == "win"]
        losses = [t for t in trades if t["result"] == "loss"]
        total = len(trades)
        win_rate = len(wins) / total * 100

        gross_profit = sum(t["pnl"] for t in wins) if wins else 0
        gross_loss = abs(sum(t["pnl"] for t in losses)) if losses else 0
        profit_factor = gross_profit / gross_loss if gross_loss > 0 else float("inf")

        final_capital = equity_curve[-1] if equity_curve else self.initial_capital
        total_return = (final_capital - self.initial_capital) / self.initial_capital * 100

        returns = []
        for i in range(1, len(equity_curve)):
            if equity_curve[i - 1] > 0:
                returns.append((equity_curve[i] - equity_curve[i - 1]) / equity_curve[i - 1])

        sharpe = self._sharpe_ratio(returns)
        sortino = self._sortino_ratio(returns)
        max_dd = self._max_drawdown(equity_curve)
        calmar = total_return / max_dd if max_dd > 0 else 0
        expectancy = sum(t["pnl"] for t in trades) / total
        time_metrics = self._time_analytics(trades)

        return {
            "total_trades": total,
            "wins_count": len(wins),
            "losses_count": len(losses),
            "win_rate": win_rate,
            "profit_factor": profit_factor,
            "net_profit": final_capital - self.initial_capital,
            "total_return": total_return,
            "sharpe_ratio": sharpe,
            "sortino_ratio": sortino,
            "max_drawdown": max_dd,
            "calmar_ratio": calmar,
            "expectancy": expectancy,
            "recovery_factor": (final_capital - self.initial_capital) / max_dd if max_dd else 0,
            "consecutive_losses": self._max_consecutive(trades, "loss"),
            "consecutive_wins": self._max_consecutive(trades, "win"),
            "avg_trade_duration": np.mean([t.get("bars", 0) for t in trades]) if trades else 0,
            "best_hour": time_metrics.get("best_hour"),
            "worst_hour": time_metrics.get("worst_hour"),
            "best_day_of_week": time_metrics.get("best_day_of_week"),
            "monthly_breakdown": time_metrics.get("monthly_breakdown", {}),
            "profit_histogram": time_metrics.get("profit_histogram", []),
        }

    def _time_analytics(self, trades: list) -> dict:
        from datetime import datetime
        hour_stats: dict[int, dict] = {}
        day_stats: dict[str, dict] = {}
        monthly: dict[str, dict] = {}
        profits = [t.get("pnl", 0) for t in trades]

        for t in trades:
            win = t.get("result") == "win"
            pnl = t.get("pnl", 0)
            try:
                dt = datetime.fromisoformat(str(t.get("time", "")).replace("Z", ""))
            except (ValueError, TypeError):
                continue
            hour = dt.hour
            dow = dt.strftime("%A")
            month = dt.strftime("%Y-%m")
            for bucket, key in ((hour_stats, hour), (day_stats, dow), (monthly, month)):
                bucket.setdefault(key, {"wins": 0, "total": 0, "profit": 0})
                bucket[key]["total"] += 1
                bucket[key]["profit"] += pnl
                if win:
                    bucket[key]["wins"] += 1

        def _best_worst_h(stats):
            if not stats:
                return None, None
            ranked = sorted(stats, key=lambda h: stats[h]["wins"] / stats[h]["total"] if stats[h]["total"] else 0, reverse=True)
            return ranked[0], ranked[-1]

        best_h, worst_h = _best_worst_h(hour_stats)
        best_day = max(day_stats, key=lambda d: day_stats[d]["wins"] / day_stats[d]["total"]) if day_stats else None

        hist_bins = [-float("inf"), -50, -20, 0, 20, 50, float("inf")]
        hist_labels = ["< -50", "-50..-20", "-20..0", "0..20", "20..50", "> 50"]
        histogram = {hist_labels[i]: 0 for i in range(len(hist_labels))}
        for p in profits:
            for i in range(len(hist_bins) - 1):
                if hist_bins[i] <= p < hist_bins[i + 1]:
                    histogram[hist_labels[i]] += 1
                    break

        return {
            "best_hour": best_h,
            "worst_hour": worst_h,
            "best_day_of_week": best_day,
            "monthly_breakdown": {
                m: {"trades": v["total"], "win_rate": round(v["wins"] / v["total"] * 100, 1) if v["total"] else 0,
                    "profit": round(v["profit"], 2)}
                for m, v in sorted(monthly.items())
            },
            "profit_histogram": [{"bin": k, "count": v} for k, v in histogram.items()],
        }

    def _sharpe_ratio(self, returns: list, risk_free: float = 0.0) -> float:
        if len(returns) < 2:
            return 0.0
        arr = np.array(returns)
        std = arr.std()
        if std == 0:
            return 0.0
        return float((arr.mean() - risk_free) / std * np.sqrt(252))

    def _sortino_ratio(self, returns: list) -> float:
        if len(returns) < 2:
            return 0.0
        arr = np.array(returns)
        downside = arr[arr < 0]
        if len(downside) == 0:
            return float("inf")
        down_std = downside.std()
        if down_std == 0:
            return 0.0
        return float(arr.mean() / down_std * np.sqrt(252))

    def _max_drawdown(self, equity: list) -> float:
        if not equity:
            return 0.0
        peak = equity[0]
        max_dd = 0.0
        for v in equity:
            peak = max(peak, v)
            dd = (peak - v) / peak * 100 if peak > 0 else 0
            max_dd = max(max_dd, dd)
        return max_dd

    def _max_consecutive(self, trades: list, result_type: str) -> int:
        max_c = count = 0
        for t in trades:
            if t["result"] == result_type:
                count += 1
                max_c = max(max_c, count)
            else:
                count = 0
        return max_c

    def generate_html_report(self, metrics: dict, trades: list, equity_curve: list) -> str:
        os.makedirs(self.output_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self.output_dir, f"report_{ts}.html")

        equity_json = json.dumps(equity_curve)
        trades_rows = "".join(
            f"<tr><td>{t.get('time','')}</td><td>{t.get('signal','')}</td>"
            f"<td>{t.get('pnl',0):.2f}</td><td>{t.get('result','')}</td></tr>"
            for t in trades[:100]
        )

        html = f"""<!DOCTYPE html>
<html lang="ar" dir="rtl"><head><meta charset="UTF-8">
<title>Backtest Report {ts}</title>
<script src="https://cdn.plot.ly/plotly-2.27.0.min.js"></script>
<style>body{{font-family:sans-serif;margin:2rem;background:#0f172a;color:#e2e8f0}}
table{{border-collapse:collapse;width:100%}}td,th{{border:1px solid #334155;padding:8px}}
.metric{{display:inline-block;margin:1rem;padding:1rem;background:#1e293b;border-radius:8px}}</style>
</head><body>
<h1>تقرير الاختبار الخلفي</h1>
<div class="metric">Win Rate: {metrics.get('win_rate',0):.1f}%</div>
<div class="metric">Sharpe: {metrics.get('sharpe_ratio',0):.2f}</div>
<div class="metric">Max DD: {metrics.get('max_drawdown',0):.1f}%</div>
<div class="metric">Profit Factor: {metrics.get('profit_factor',0):.2f}</div>
<div id="equity-chart" style="height:400px"></div>
<h2>الصفقات</h2><table><tr><th>الوقت</th><th>إشارة</th><th>PNL</th><th>نتيجة</th></tr>{trades_rows}</table>
<script>
Plotly.newPlot('equity-chart', [{{x: Array.from({{length:{len(equity_curve)}}}, (_,i)=>i), y:{equity_json}, type:'scatter', fill:'tozeroy'}}],
{{paper_bgcolor:'#0f172a', plot_bgcolor:'#1e293b', font:{{color:'#e2e8f0'}}}});
</script></body></html>"""

        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        logger.info(f"📊 تقرير HTML: {path}")
        return os.path.basename(path)

    def generate_walk_forward_html(self, report: dict, title: str = "LLM Walk-Forward") -> str:
        """تقرير HTML لنتائج Walk-Forward."""
        from src.backtest_html_report import write_backtest_html
        segments = report.get("segments") or []
        pseudo_metrics = {
            "win_rate": float(str(report.get("نسبة الربح %", "0")).replace("%", "") or 0),
            "sharpe_ratio": float(str(report.get("Sharpe Ratio", "0")) or 0),
            "total_trades": sum(s.get("metrics", {}).get("total_trades", 0) for s in segments),
            "segment_count": report.get("segment_count", len(segments)),
        }
        return write_backtest_html(
            self.output_dir, "report", "llm", title,
            pseudo_metrics, [], [self.initial_capital],
            report_extra=report,
        )

    def _print_report(self, report: dict) -> None:
        logger.info("📊 تقرير الأداء")
        for key in ["إجمالي الصفقات", "نسبة الربح %", "رأس المال النهائي", "Sharpe Ratio", "Profit Factor"]:
            if key in report:
                logger.info(f"{key}: {report[key]}")

    def _save_report(self, report: dict) -> None:
        os.makedirs(self.output_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self.output_dir, f"backtest_{ts}.json")
        save_data = {k: v for k, v in report.items() if k not in ("trades", "equity_curve")}
        save_data["trade_count"] = len(report.get("trades", []))
        if hr := save_data.get("html_report"):
            save_data["html_report"] = os.path.basename(str(hr).replace("\\", "/"))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(save_data, f, ensure_ascii=False, indent=2)
        trades_path = os.path.join(self.output_dir, f"trades_{ts}.json")
        with open(trades_path, "w", encoding="utf-8") as f:
            json.dump(report.get("trades", []), f, ensure_ascii=False, indent=2)
