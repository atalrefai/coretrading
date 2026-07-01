"""
atie_backtester.py — اختبار خلفي Walk-Forward لمحرك ATIE (بدون LLM).
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any, Optional

import pandas as pd
from loguru import logger
from tqdm import tqdm

from src.atie_runner import ATIERunner
from src.backtester import LLMBacktester
from src.risk_manager import build_risk_manager_from_config


def _bars_per_day(timeframe: str) -> int:
    mapping = {
        "M1": 1440, "M5": 288, "M15": 96, "M30": 48,
        "H1": 24, "H4": 6, "D1": 1, "W1": 1,
    }
    return mapping.get(timeframe.upper(), 24)


class ATIEBacktester:
    """محاكاة تداول بناءً على تقارير ATIE التاريخية."""

    def __init__(self, config: dict):
        self.config = config
        bt_cfg = config.get("backtesting", {})
        atie_bt = config.get("intelligence_engine", {}).get("backtest", {})
        trading = config.get("trading", {})
        ie = config.get("intelligence_engine", {})

        self.initial_capital = float(atie_bt.get("initial_capital", bt_cfg.get("initial_capital", 1000)))
        self.risk_per_trade = float(atie_bt.get("risk_per_trade", trading.get("risk_percent", 0.5)))
        self.start_idx = int(atie_bt.get("start_idx", bt_cfg.get("start_idx", 200)))
        self.future_bars = int(atie_bt.get("future_bars", bt_cfg.get("future_bars", 12)))
        self.step = int(atie_bt.get("step", bt_cfg.get("step", 10)))
        self.min_confidence = float(atie_bt.get("min_confidence", 0.35))
        self.use_composite_confidence = bool(atie_bt.get("use_composite_confidence", True))
        self.skip_session_gate = bool(atie_bt.get("skip_session_gate", True))
        self.max_analysis_samples = int(atie_bt.get("max_analysis_samples", 150))
        self.lookback_bars = int(atie_bt.get("lookback_bars", 280))
        self.window_days = int(atie_bt.get("window_days", bt_cfg.get("window_days", 30)))
        self.test_days = int(atie_bt.get("test_days", bt_cfg.get("test_days", 7)))
        self.output_dir = atie_bt.get("output_dir", bt_cfg.get("output_dir", "./data/backtest_results"))
        self.symbol = trading.get("symbol", "XAUUSD")
        self.timeframe = trading.get("timeframe", "H1")

        self.risk_manager = build_risk_manager_from_config(config)
        self._metrics = LLMBacktester.__new__(LLMBacktester)
        self._metrics.initial_capital = self.initial_capital
        self._runner = ATIERunner.get(config)

    def min_bars_after_indicators(self) -> int:
        """أقل عدد شمعات صالحة بعد المؤشرات لبدء المحاكاة."""
        return self.start_idx + self.future_bars + self.step + 5

    def _pseudo_mtf(self, row: pd.Series) -> dict:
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
        action = "HOLD"
        if confluence >= 50:
            if h4 == "BULLISH" and m15 == "BULLISH":
                action = "BUY"
            elif h4 == "BEARISH" and m15 == "BEARISH":
                action = "SELL"
        return {"confluence_score": round(confluence, 1), "recommended_action": action}

    def _condition_from_row(self, row: pd.Series) -> str:
        adx = float(row.get("ADX", 0) or 0)
        if adx >= 25:
            return "trending"
        if adx >= 15:
            return "mixed"
        return "ranging"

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
                    return {"pnl": -risk_amount, "result": "loss", "bars": j - entry_idx, "profit": -risk_amount}
                if bar["high"] >= tp:
                    pnl = risk_amount * rr_ratio
                    return {"pnl": pnl, "result": "win", "bars": j - entry_idx, "profit": pnl}
            elif signal == "SELL":
                if bar["high"] >= sl:
                    return {"pnl": -risk_amount, "result": "loss", "bars": j - entry_idx, "profit": -risk_amount}
                if bar["low"] <= tp:
                    pnl = risk_amount * rr_ratio
                    return {"pnl": pnl, "result": "win", "bars": j - entry_idx, "profit": pnl}

        exit_price = float(df.iloc[end_idx]["close"])
        pnl_pct = (exit_price - entry_price) / entry_price if signal == "BUY" else (entry_price - exit_price) / entry_price
        pnl = capital * pnl_pct
        return {"pnl": pnl, "result": "win" if pnl > 0 else "loss", "bars": end_idx - entry_idx, "profit": pnl}

    def _analyze_bar(self, df: pd.DataFrame, i: int) -> Optional[dict]:
        slice_df = df.iloc[max(0, i - self.lookback_bars): i + 1]
        row = df.iloc[i]
        if pd.isna(row.get("ATR")) or float(row.get("ATR") or 0) <= 0:
            return None
        mtf = self._pseudo_mtf(row)
        condition = self._condition_from_row(row)
        report = self._runner.analyze_sync(
            df=slice_df,
            row=row,
            symbol=self.symbol,
            timeframe=self.timeframe,
            condition=condition,
            mtf_data=mtf,
            precomputed={},
        )
        if not report.get("enabled"):
            return None
        return report

    def _effective_confidence(self, report: dict) -> float:
        block = report.get("10_confidence_score", {}) or {}
        overall = float(block.get("overall", 0) or 0)
        composite = float(block.get("composite_score", 0) or 0)
        if self.use_composite_confidence and composite > 0:
            return max(overall, composite)
        return overall

    def run(
        self,
        df: pd.DataFrame,
        save: bool = True,
        on_progress: Optional[Any] = None,
    ) -> dict:
        capital = self.initial_capital
        peak = capital
        max_dd = 0.0
        trades: list[dict] = []
        analysis_samples: list[dict] = []
        equity_curve = [capital]
        end_idx = len(df) - self.future_bars - 1
        indices = list(range(self.start_idx, end_idx, self.step))
        total = len(indices)
        if not indices:
            logger.warning(
                f"ATIE Backtest: لا نقاط للتحليل — {len(df)} شمعة بعد المؤشرات، "
                f"start_idx={self.start_idx}, future_bars={self.future_bars}"
            )
        diag = {
            "bars_analyzed": 0,
            "signals_buy": 0,
            "signals_sell": 0,
            "signals_hold": 0,
            "skipped_session": 0,
            "skipped_confidence": 0,
            "skipped_hold": 0,
            "skipped_zcte": 0,
            "min_confidence": self.min_confidence,
        }

        logger.info(f"ATIE Backtest على {total} نقطة...")
        from src.backtest_html_report import build_trade_context
        from datetime import datetime as _dt
        run_started = _dt.now()

        for idx, i in enumerate(tqdm(indices, desc="ATIE Backtesting")):
            report = self._analyze_bar(df, i)
            if not report:
                continue

            diag["bars_analyzed"] += 1
            decision = report.get("12_trading_decision", {})
            signal = decision.get("action", "HOLD")
            conf = self._effective_confidence(report)
            session = report.get("23_session", {})
            skip_reason = None

            if signal == "BUY":
                diag["signals_buy"] += 1
            elif signal == "SELL":
                diag["signals_sell"] += 1
            else:
                diag["signals_hold"] += 1

            if (
                not self.skip_session_gate
                and session.get("recommendation") == "avoid"
                and signal in ("BUY", "SELL")
            ):
                diag["skipped_session"] += 1
                skip_reason = "جلسة: تجنب التداول"
            elif signal not in ("BUY", "SELL"):
                diag["skipped_hold"] += 1
                skip_reason = "إشارة HOLD"
            elif conf < self.min_confidence:
                diag["skipped_confidence"] += 1
                skip_reason = f"ثقة منخفضة ({conf:.2f} < {self.min_confidence})"

            if not skip_reason and self.config.get("zcte", {}).get("enabled"):
                try:
                    from src.indicators import get_market_condition
                    from src.decision.zcte_backtest import gate_backtest_bar
                    slice_df = df.iloc[max(0, i - self.lookback_bars): i + 1]
                    row_z = df.iloc[i]
                    cond = get_market_condition(slice_df)
                    llm_stub = {"signal": signal, "confidence": round(conf * 10, 1)}
                    zcte_sig, zcte_skip = gate_backtest_bar(
                        llm_stub,
                        atie_report=report,
                        row=row_z,
                        df=slice_df,
                        condition=cond,
                        config=self.config,
                    )
                    if zcte_skip:
                        diag["skipped_zcte"] += 1
                        skip_reason = zcte_skip
                    else:
                        signal = zcte_sig.get("signal", signal)
                        zc = float(zcte_sig.get("confidence", conf * 10) or 0)
                        conf = zc / 10.0 if zc > 1 else zc
                except Exception as zcte_err:  # noqa: BLE001
                    logger.debug(f"ATIE ZCTE backtest: {zcte_err}")

            if len(analysis_samples) < self.max_analysis_samples:
                analysis_samples.append({
                    "time": str(df.index[i]),
                    "signal": signal,
                    "confidence": round(conf, 3),
                    "skipped": skip_reason,
                    "session": session.get("recommendation"),
                    "context": build_trade_context(df, i, "atie", atie_report=report),
                })

            if skip_reason:
                if on_progress and (idx % 10 == 0 or idx == total - 1):
                    pct = 40 + int(55 * (idx + 1) / max(total, 1))
                    on_progress(pct, f"ATIE {idx + 1}/{total}")
                continue

            row = df.iloc[i]
            entry = float(row["close"])
            atr = float(row["ATR"])
            atr_avg = float(df["ATR"].iloc[max(0, i - 50): i + 1].mean())
            mgmt = report.get("14_trade_management_plan", {})
            sl_hint = mgmt.get("stop_loss")
            tp_hint = mgmt.get("take_profit_1") or mgmt.get("take_profit")
            sl, tp = self.risk_manager.calculate_sl_tp(
                signal, entry, atr,
                stop_loss=float(sl_hint) if sl_hint else None,
                take_profit=float(tp_hint) if tp_hint else None,
                atr_avg=atr_avg,
            )

            trade_result = self._simulate_trade(df, i, signal, entry, sl, tp, capital)
            if trade_result["result"] == "skip":
                continue

            capital += trade_result["pnl"]
            peak = max(peak, capital)
            dd = (peak - capital) / peak * 100 if peak > 0 else 0
            max_dd = max(max_dd, dd)
            equity_curve.append(capital)

            ev = report.get("20_expected_value", {})
            trades.append({
                "time": str(df.index[i]),
                "signal": signal,
                "confidence": round(conf, 3),
                "entry": entry,
                "sl": sl,
                "tp": tp,
                "pnl": trade_result["pnl"],
                "profit": trade_result.get("profit", trade_result["pnl"]),
                "result": trade_result["result"],
                "bars": trade_result.get("bars", 0),
                "ev_r": ev.get("expected_value_r"),
                "session_score": session.get("session_score"),
                "context": build_trade_context(df, i, "atie", atie_report=report),
            })

            if on_progress and (idx % 10 == 0 or idx == total - 1):
                pct = 40 + int(55 * (idx + 1) / max(total, 1))
                on_progress(pct, f"ATIE {idx + 1}/{total} · {len(trades)} صفقة")

        diag["trades_taken"] = len(trades)
        if not trades:
            if diag["bars_analyzed"] == 0:
                diag["warning"] = (
                    f"لم يُحلَّل أي شمعة — {len(df)} شمعة بعد المؤشرات "
                    f"(مطلوب ≥{self.min_bars_after_indicators()}). "
                    "زِد bars_history في intelligence_engine.backtest أو خفّض start_idx."
                )
            else:
                diag["zero_trades_reason"] = (
                    f"HOLD={diag['skipped_hold']}, "
                    f"ثقة<{self.min_confidence}={diag['skipped_confidence']}, "
                    f"جلسة={diag['skipped_session']}"
                )
        metrics = self._metrics.calculate_advanced_metrics(trades, equity_curve)
        final_capital = equity_curve[-1] if equity_curve else self.initial_capital
        report = self._format_report(metrics, trades, equity_curve, max_dd, final_capital)
        report["diagnostics"] = diag
        report["analysis_samples"] = analysis_samples
        diag["sample_points"] = total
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
            engine="atie",
        )
        report = enrich_report_with_meta(report, run_meta)
        if save:
            from src.backtest_html_report import write_backtest_html
            html_path = write_backtest_html(
                self.output_dir, "atie_report", "atie", "ATIE Backtest — تقرير موسّع",
                metrics, trades, equity_curve,
                report_extra={"run_meta": run_meta, "diagnostics": diag, "analysis_samples": analysis_samples},
            )
            report["html_report"] = html_path
            self._save_report(report, trades)
        report["trades"] = trades
        report["equity_curve"] = equity_curve
        return report

    def run_with_walk_forward(self, df: pd.DataFrame) -> dict:
        bars_per_day = _bars_per_day(self.timeframe)
        window_bars = self.window_days * bars_per_day
        test_bars = self.test_days * bars_per_day
        segments: list[dict] = []
        all_trades: list[dict] = []
        equity_curve = [self.initial_capital]
        capital = self.initial_capital

        start = self.start_idx
        last_diag: dict = {}
        while start + window_bars + test_bars < len(df):
            train_end = start + window_bars
            test_end = min(train_end + test_bars, len(df) - self.future_bars - 1)
            segment_df = df.iloc[:test_end]
            seg_report = self.run(segment_df, save=False)
            last_diag = seg_report.get("diagnostics") or {}
            seg_trades = seg_report.get("trades", [])
            for t in seg_trades:
                capital += t.get("pnl", 0)
                equity_curve.append(capital)
            all_trades.extend(seg_trades)
            segments.append({
                "train_from": str(df.index[start]),
                "test_from": str(df.index[train_end]),
                "test_to": str(df.index[test_end - 1]),
                "trades_count": len(seg_trades),
                "metrics": seg_report.get("advanced_metrics", {}),
            })
            start += test_bars

        aggregate = self._metrics.calculate_advanced_metrics(all_trades, equity_curve)
        report = self._format_report(aggregate, all_trades, equity_curve, aggregate.get("max_drawdown", 0), capital)
        report["walk_forward"] = True
        report["segments"] = segments
        report["segment_count"] = len(segments)
        from src.backtest_html_report import write_backtest_html
        html_path = write_backtest_html(
            self.output_dir, "atie_report", "atie", "ATIE Walk-Forward — تقرير موسّع",
            aggregate, all_trades, equity_curve,
            report_extra={
                "segments": segments,
                "walk_forward": True,
                "diagnostics": last_diag,
            },
        )
        report["html_report"] = html_path
        self._save_report(report, all_trades, prefix="atie_wf_backtest")
        report["trades"] = all_trades
        report["equity_curve"] = equity_curve
        return report

    def _format_report(
        self, metrics: dict, trades: list, equity_curve: list,
        max_drawdown: float, capital: float,
    ) -> dict:
        return {
            "backtest_type": "atie",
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

    def _save_report(self, report: dict, trades: list, prefix: str = "atie_backtest") -> None:
        os.makedirs(self.output_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self.output_dir, f"{prefix}_{ts}.json")
        save_data = {k: v for k, v in report.items() if k not in ("trades", "equity_curve", "analysis_samples")}
        save_data["trade_count"] = len(trades)
        if hr := save_data.get("html_report"):
            save_data["html_report"] = os.path.basename(str(hr).replace("\\", "/"))
        with open(path, "w", encoding="utf-8") as f:
            json.dump(save_data, f, ensure_ascii=False, indent=2, default=str)
        trades_path = os.path.join(self.output_dir, f"{prefix.replace('backtest', 'trades')}_{ts}.json")
        if prefix == "atie_wf_backtest":
            trades_path = os.path.join(self.output_dir, f"atie_wf_trades_{ts}.json")
        with open(trades_path, "w", encoding="utf-8") as f:
            json.dump(trades, f, ensure_ascii=False, indent=2, default=str)
        logger.info(f"ATIE Backtest محفوظ: {path}")

    def _generate_html(self, metrics: dict, trades: list, equity_curve: list, title: str = "ATIE Backtest") -> str:
        os.makedirs(self.output_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        path = os.path.join(self.output_dir, f"atie_report_{ts}.html")
        trades_rows = "".join(
            f"<tr><td>{t.get('time','')}</td><td>{t.get('signal','')}</td>"
            f"<td>{t.get('confidence','')}</td><td>{t.get('ev_r','')}</td>"
            f"<td>{t.get('pnl',0):.2f}</td><td>{t.get('result','')}</td></tr>"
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
<table border="1" cellpadding="6"><tr><th>الوقت</th><th>إشارة</th><th>ثقة</th><th>EV(R)</th><th>PNL</th><th>نتيجة</th></tr>
{trades_rows}</table>
<script>
Plotly.newPlot('equity-chart', [{{x: Array.from({{length:{len(equity_curve)}}}, (_,i)=>i), y:{eq_json}, type:'scatter', fill:'tozeroy'}}],
{{paper_bgcolor:'#0f172a', plot_bgcolor:'#1e293b', font:{{color:'#e2e8f0'}}}});
</script></body></html>"""
        with open(path, "w", encoding="utf-8") as f:
            f.write(html)
        return os.path.basename(path)
