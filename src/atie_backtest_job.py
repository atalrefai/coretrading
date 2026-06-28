"""
atie_backtest_job.py — تشغيل ATIE Backtest في خيط خلفي.
"""

from __future__ import annotations

import threading
from datetime import datetime
from typing import Optional


class ATIEBacktestJob:
    """إدارة مهمة ATIE Backtest."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self.state: dict = {
            "running": False,
            "progress": 0,
            "message": "",
            "result": None,
            "error": None,
            "started_at": None,
            "finished_at": None,
            "job_type": "atie_backtest",
            "walk_forward": False,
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
    ) -> tuple[bool, str]:
        if self.state["running"]:
            return False, "ATIE Backtest قيد التشغيل"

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
        self._thread = threading.Thread(
            target=self._run,
            args=(config, bars, walk_forward),
            daemon=True,
            name="ATIEBacktestJob",
        )
        self._thread.start()
        return True, "بدأ ATIE Backtest"

    def _run(self, config: dict, bars: Optional[int], walk_forward: bool) -> None:
        from src.data_fetcher import (
            fetch_historical_data,
            initialize_mt5,
            shutdown_mt5,
            validate_data_quality,
        )
        from src.indicators import add_technical_indicators, enrich_advanced_indicators
        from src.credentials import get_mt5_password

        trading = config.get("trading", {})
        bt_cfg = config.get("backtesting", {})
        atie_bt = config.get("intelligence_engine", {}).get("backtest", {})
        mt5_cfg = config.get("mt5", {})
        symbol = trading.get("symbol", "XAUUSD")
        tf = trading.get("timeframe", "H1")
        bars = bars or atie_bt.get("bars_history", bt_cfg.get("bars_history", 3000))

        try:
            password = get_mt5_password(
                mt5_cfg.get("password", ""),
                use_keyring=config.get("security", {}).get("use_keyring", False),
            )
            if not initialize_mt5(
                login=mt5_cfg.get("login", 0),
                password=password,
                server=mt5_cfg.get("server", ""),
            ):
                raise RuntimeError("فشل الاتصال بـ MT5")

            self.state["message"] = "جلب البيانات..."
            self.state["progress"] = 15
            df = fetch_historical_data(symbol, tf, bars=bars)
            if not validate_data_quality(df, min_bars=300):
                raise RuntimeError("جودة البيانات غير كافية")

            df = add_technical_indicators(df)
            df = enrich_advanced_indicators(df)

            from src.atie_backtester import ATIEBacktester

            backtester = ATIEBacktester(config)
            self.state["message"] = "ATIE Walk-Forward..." if walk_forward else "ATIE Backtest..."
            self.state["progress"] = 40

            if walk_forward:
                report = backtester.run_with_walk_forward(df)
            else:
                report = backtester.run(df)

            self.state["progress"] = 100
            self.state["message"] = "اكتمل"
            self.state["result"] = report
        except Exception as exc:  # noqa: BLE001
            self.state["error"] = str(exc)
            self.state["message"] = f"فشل: {exc}"
        finally:
            self.state["running"] = False
            self.state["finished_at"] = datetime.now().isoformat()
            try:
                shutdown_mt5()
            except Exception:  # noqa: BLE001
                pass
