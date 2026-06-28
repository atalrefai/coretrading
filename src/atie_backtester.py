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
        self.min_confidence = float(atie_bt.get("min_confidence", ie.get("min_confidence", 0.55)))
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

    def _pseudo_mtf(self, row: pd.Series) -> dict:
        if row.get("EMA_9", 0) > row.get("EMA_21", 0) > row.get("EMA_50", 0):
            h4 = h1 = m15 = "BULLISH"
        elif row.get("EMA_9", 0) < row.get("EMA_21", 0) < row.get("EMA_50", 0):
            h4 = h1 = m15 = "BEARISH"
        else:
            h4 = "BULLISH" if row.get("Trend", 0) > 0 else "BEARISH" if row.get("Trend", 0) < 0 else "NEUTRAL"
            h1 = h4
            m15 = "BULLISH" if row.get("MACD_Hist", 0) > 0 else "BEARISH"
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

    def run(self, df: pd.DataFrame, save: bool = True) -> dict:
        capital = self.initial_capital
        peak = capital
        max_dd = 0.0
        trades: list[dict] = []
        equity_curve = [capital]
        end_idx = len(df) - self.future_bars - 1
        indices = range(self.start_idx, end_idx, self.step)

        logger.info(f"ATIE Backtest على {len(list(indices))} نقطة...")

        for i in tqdm(indices, desc="ATIE Backtesting"):
            report = self._analyze_bar(df, i)
            if not report:
                continue

            decision = report.get("12_trading_decision", {})
            signal = decision.get("action", "HOLD")
            conf = float(report.get("10_confidence_score", {}).get("overall", 0) or 0)
            session = report.get("23_session", {})
            if session.get("recommendation") == "avoid" and signal in ("BUY", "SELL"):
                continue

            if signal not in ("BUY", "SELL") or conf < self.min_confidence:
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
            })

        metrics = self._metrics.calculate_advanced_metrics(trades, equity_curve)
        final_capital = equity_curve[-1] if equity_curve else self.initial_capital
        report = self._format_report(metrics, trades, equity_curve, max_dd, final_capital)
        if save:
            html_path = self._generate_html(metrics, trades, equity_curve)
            report["html_report"] = os.path.basename(html_path)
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
        while start + window_bars + test_bars < len(df):
            train_end = start + window_bars
            test_end = min(train_end + test_bars, len(df) - self.future_bars - 1)
            segment_df = df.iloc[:test_end]
            seg_report = self.run(segment_df, save=False)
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
        html_path = self._generate_html(aggregate, all_trades, equity_curve, title="ATIE Walk-Forward")
        report["html_report"] = os.path.basename(html_path)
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
        save_data = {k: v for k, v in report.items() if k not in ("trades", "equity_curve")}
        save_data["trade_count"] = len(trades)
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
        return path
