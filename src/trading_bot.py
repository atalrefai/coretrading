"""
trading_bot.py — بوت تداول متكامل مع MTF والذاكرة والإشعارات
"""

import threading
import time
from datetime import datetime
from typing import Any, Optional

import numpy as np
from loguru import logger


class TradingBot:
    """بوت تداول يعمل في thread منفصل مع كل ميزات الترقية."""

    def __init__(self) -> None:
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._health_monitor = None
        self.state: dict[str, Any] = {
            "running": False,
            "mode": None,
            "cycles": 0,
            "last_signal": None,
            "last_error": None,
            "started_at": None,
            "last_cycle_at": None,
            "session": None,
            "mtf_confluence": None,
            "last_trade_result": None,
        }

    def get_status(self) -> dict:
        return dict(self.state)

    def is_running(self) -> bool:
        return bool(self.state["running"])

    def start(self, config: dict, dry_run: bool = True, model=None) -> tuple[bool, str]:
        if self.state["running"]:
            return False, "البوت يعمل بالفعل"

        self._stop.clear()
        mode = "demo" if dry_run else "live"
        self.state.update({
            "running": True, "mode": mode, "cycles": 0,
            "last_error": None, "started_at": datetime.now().isoformat(),
            "last_cycle_at": None,
        })

        self._thread = threading.Thread(
            target=self._loop, args=(config, dry_run, model),
            daemon=True, name="TradingBot",
        )
        self._thread.start()
        label = "تجريبي (Demo)" if dry_run else "حقيقي (Live)"
        return True, f"تم تشغيل التداول {label}"

    def stop(self) -> tuple[bool, str]:
        if not self.state["running"]:
            return False, "البوت متوقف بالفعل"
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=5)
        if self._health_monitor:
            self._health_monitor.stop()
        self.state["running"] = False
        self.state["mode"] = None
        return True, "تم إيقاف التداول"

    def _build_services(self, config: dict):
        from src.economic_calendar import EconomicCalendar
        from src.trade_memory import TradeMemoryEngine
        from src.notifier import TradingNotifier
        from src.mtf_analyzer import MTFAnalyzer
        from src.ensemble_engine import EnsembleEngine
        from src.credentials import get_mt5_password

        trading = config.get("trading", {})
        upgrades = config.get("upgrades", {})
        mt5_cfg = config.get("mt5", {})
        risk_cfg = config.get("risk", {})

        calendar = EconomicCalendar()
        memory = TradeMemoryEngine()
        notifier = TradingNotifier(config.get("notifications", {}))
        mtf = MTFAnalyzer(trading.get("symbol", "XAUUSD"))

        from src.risk_manager import RiskConfig, RiskManager
        risk_mgr = RiskManager(RiskConfig(
            max_risk_per_trade=risk_cfg.get("max_risk_per_trade", 2.0),
            max_daily_loss=risk_cfg.get("max_daily_loss", 5.0),
            max_total_drawdown=risk_cfg.get("max_total_drawdown", 20.0),
            max_concurrent_trades=risk_cfg.get("max_concurrent_trades", 3),
            min_model_confidence=risk_cfg.get("min_model_confidence", 7),
            atr_sl_multiplier=risk_cfg.get("atr_sl_multiplier", 1.5),
            atr_tp_multiplier=risk_cfg.get("atr_tp_multiplier", 3.0),
            max_spread_pips=risk_cfg.get("max_spread_pips", 3.0),
            session_filter_enabled=upgrades.get("session_filter", True),
            news_filter_enabled=upgrades.get("news_filter", True),
            trailing_stop_enabled=upgrades.get("trailing_stop", True),
            breakeven_enabled=upgrades.get("breakeven", True),
            partial_close_enabled=upgrades.get("partial_close", True),
            mtf_filter_enabled=upgrades.get("mtf_enabled", True),
            mtf_min_confluence=float(upgrades.get("mtf_min_confluence", 50)),
            allowed_sessions=upgrades.get("allowed_sessions"),
        ), news_fetcher=calendar)

        password = get_mt5_password(
            mt5_cfg.get("password", ""),
            use_keyring=config.get("security", {}).get("use_keyring", True),
        )

        return {
            "calendar": calendar,
            "memory": memory,
            "notifier": notifier,
            "mtf": mtf,
            "risk_mgr": risk_mgr,
            "password": password,
            "upgrades": upgrades,
            "use_ensemble": upgrades.get("ensemble", False),
        }

    def _loop(self, config: dict, dry_run: bool, shared_model=None) -> None:
        from src.data_fetcher import fetch_historical_data, initialize_mt5, shutdown_mt5
        from src.executor import MT5TradeExecutor
        from src.indicators import add_technical_indicators, enrich_advanced_indicators, get_market_session, get_market_condition
        from src.prompt_builder import convert_to_text_prompt
        from src.trading_llm import TradingLLM
        from src.ensemble_engine import EnsembleEngine
        from src.health_monitor import SystemHealthMonitor
        from src.backup_manager import start_scheduled_backup
        from src.daily_scheduler import start_daily_reports

        trading = config.get("trading", {})
        mt5_cfg = config.get("mt5", {})
        symbol = trading.get("symbol", "XAUUSD")
        tf = trading.get("timeframe", "H1")
        interval = trading.get("check_interval", 3600)
        risk_pct = trading.get("risk_percent", 0.5)

        svc = self._build_services(config)

        try:
            if not initialize_mt5(
                login=mt5_cfg.get("login", 0),
                password=svc["password"],
                server=mt5_cfg.get("server", ""),
            ):
                raise RuntimeError("فشل الاتصال بـ MT5")

            if config.get("backup", {}).get("enabled", True):
                start_scheduled_backup(
                    hour=config.get("backup", {}).get("hour", 0),
                    config_path=config.get("_config_path", "config.yaml"),
                )
            start_daily_reports(config)

            model_cfg = config.get("model", {})
            # إعادة استخدام نموذج اللوحة المُحمَّل لتفادي تحميل نسخة ثانية (سبب نفاد الذاكرة)
            if shared_model is not None:
                model = shared_model
                logger.info("♻️ البوت يعيد استخدام النموذج المُحمَّل في اللوحة")
            else:
                model = TradingLLM(
                    model_path=model_cfg.get("path", "./models/model.gguf"),
                    n_gpu_layers=model_cfg.get("n_gpu_layers", 0),
                    n_ctx=model_cfg.get("n_ctx", 4096),
                    n_threads=model_cfg.get("n_threads", 8),
                    n_batch=model_cfg.get("n_batch", 512),
                    temperature=model_cfg.get("temperature", 0.1),
                    max_tokens=model_cfg.get("max_tokens", 500),
                    analysis_max_tokens=model_cfg.get("analysis_max_tokens"),
                    explain_max_tokens=model_cfg.get("explain_max_tokens", 100),
                    analysis_temperature=model_cfg.get("analysis_temperature"),
                    use_few_shot=model_cfg.get("use_few_shot", False),
                )

            engine = EnsembleEngine(model) if svc["use_ensemble"] else None
            perf_stats = svc["memory"].get_performance_stats()

            executor = MT5TradeExecutor(
                symbol=symbol,
                magic_number=mt5_cfg.get("magic_number", 98765),
                risk_manager=svc["risk_mgr"],
                dry_run=dry_run,
                trade_memory=svc["memory"],
                notifier=svc["notifier"],
                performance_stats=perf_stats,
            )

            self._health_monitor = SystemHealthMonitor(
                notifier=svc["notifier"],
                check_interval_sec=config.get("health", {}).get("interval_sec", 300),
            )
            self._health_monitor.set_bot_alive(True)
            self._health_monitor.start()

            try:
                from src.inference_reload import reload_all_inference_engines
                reload_all_inference_engines(config)
            except Exception as reload_err:  # noqa: BLE001
                logger.debug(f"inference reload at bot start: {reload_err}")

            while not self._stop.is_set():
                try:
                    session = get_market_session()
                    self.state["session"] = session

                    from src.parallel_utils import run_parallel, is_threading_enabled
                    from src.learning_bridge import build_unified_prompt_context

                    from src.mtf_analyzer import is_mtf_globally_enabled
                    mtf_enabled = is_mtf_globally_enabled(config)

                    def _load_primary_df():
                        _df = fetch_historical_data(symbol, tf, bars=500)
                        _df = add_technical_indicators(_df)
                        return enrich_advanced_indicators(_df)

                    if mtf_enabled:
                        if is_threading_enabled(config):
                            parallel = run_parallel({
                                "mtf": svc["mtf"].analyze_all_timeframes,
                                "df": _load_primary_df,
                            }, config=config, prefix="BotCycle")
                            mtf_data = parallel["mtf"]
                            df = parallel["df"]
                        else:
                            mtf_data = svc["mtf"].analyze_all_timeframes()
                            df = _load_primary_df()
                    else:
                        mtf_data = {}
                        df = _load_primary_df()

                    self.state["mtf_confluence"] = mtf_data.get("confluence_score")
                    row = df.iloc[-2]
                    atr_avg = float(df["ATR"].rolling(50).mean().iloc[-1])
                    condition = get_market_condition(df)

                    from src.atie_runner import ATIERunner
                    from src.indicators import (
                        find_support_resistance, detect_candle_patterns,
                        detect_rsi_divergence, calculate_fibonacci_levels,
                    )

                    daily_high = float(df["high"].tail(24).max())
                    daily_low = float(df["low"].tail(24).min())

                    if is_threading_enabled(config):
                        pre_parts = run_parallel({
                            "levels": lambda: find_support_resistance(df),
                            "patterns": lambda: detect_candle_patterns(df),
                            "rsi_div": lambda: detect_rsi_divergence(df["close"], df["RSI"]),
                        }, config=config, prefix="BotPrecompute")
                        precomputed = {
                            **pre_parts,
                            "daily_high": daily_high,
                            "daily_low": daily_low,
                            "fib": calculate_fibonacci_levels(daily_high, daily_low),
                        }
                    else:
                        precomputed = {
                            "levels": find_support_resistance(df),
                            "patterns": detect_candle_patterns(df),
                            "rsi_div": detect_rsi_divergence(df["close"], df["RSI"]),
                            "daily_high": daily_high,
                            "daily_low": daily_low,
                            "fib": calculate_fibonacci_levels(daily_high, daily_low),
                        }

                    atie_runner = ATIERunner.get(config)
                    atie_report = atie_runner.analyze_sync(
                        df=df, row=row, symbol=symbol, timeframe=tf,
                        condition=condition, mtf_data=mtf_data, precomputed=precomputed,
                    )
                    self.state["atie_report"] = atie_report
                    atie_runner.schedule_knowledge_update(atie_report)

                    unified_ctx = build_unified_prompt_context(row, condition, svc["memory"], config)

                    prompt = convert_to_text_prompt(
                        row, df, symbol=symbol,
                        mtf_data=mtf_data,
                        trade_memory_context=unified_ctx or svc["memory"].format_for_prompt(),
                        calendar_context=svc["calendar"].format_for_prompt(),
                        use_few_shot=model_cfg.get("use_few_shot", False),
                    )

                    if engine:
                        signal = engine.get_consensus_signal(prompt)
                    else:
                        signal = model.analyze_market(prompt, entry_price=float(row["close"]))

                    llm_signal = dict(signal)

                    from src.analysis_pipeline import build_fused_market_decision
                    from src.decision_engine import should_allow_auto_trade

                    signal, decision_meta, aux_bundle = build_fused_market_decision(
                        config=config,
                        df=df,
                        row=row,
                        symbol=symbol,
                        timeframe=tf,
                        condition=condition,
                        session=session,
                        mtf_data=mtf_data,
                        llm_signal=llm_signal,
                        atie_report=atie_report,
                        llm_model=model,
                    )
                    vision_signal = aux_bundle.get("vision_signal")
                    ml_signal = aux_bundle.get("ml_signal")
                    self.state["vision_signal"] = vision_signal
                    self.state["ml_signal"] = ml_signal
                    self.state["rl_signal"] = aux_bundle.get("rl_signal")
                    self.state["anomaly_report"] = aux_bundle.get("anomaly_report")
                    self.state["decision_meta"] = decision_meta

                    self.state["last_signal"] = signal
                    self.state["cycles"] += 1
                    self.state["last_cycle_at"] = datetime.now().isoformat()

                    # مزامنة الصفقات التي أغلقها MT5 تلقائياً (إصلاح P4)
                    try:
                        executor.reconcile_closed_positions()
                    except Exception as rec_err:  # noqa: BLE001
                        logger.debug(f"reconcile فشل: {rec_err}")
                    executor.manage_open_positions(float(row["ATR"]))

                    # ── Observability: سجل قرار الدورة بشكل منظَّم (Phase 8) ──
                    decision_id = f"{symbol}-{tf}-{self.state['cycles']}-{int(time.time())}"
                    self.state["last_decision_id"] = decision_id
                    _dec_score = int(signal.get("decision_score") or 0)
                    _exec_mode = signal.get("execution_mode", "—")
                    logger.info(
                        "🧭 [DECISION {did}] signal={sig} conf={conf} score={score} "
                        "mode={mode} session={sess} mtf={mtf} vision={vis} ml={ml}",
                        did=decision_id, sig=signal.get("signal"),
                        conf=signal.get("confidence"), score=_dec_score, mode=_exec_mode,
                        sess=session, mtf=self.state.get("mtf_confluence"),
                        vis=(vision_signal or {}).get("signal") if vision_signal else None,
                        ml=(ml_signal or {}).get("signal") if ml_signal else None,
                    )

                    if signal["signal"] != "HOLD":
                        auto_trade_enabled = config.get("intelligence_engine", {}).get("auto_trade", False)
                        if not auto_trade_enabled:
                            logger.info(
                                "💤 [SKIP {did}] auto_trade معطّل في الإعدادات — لا تنفيذ",
                                did=decision_id,
                            )
                            self.state["last_trade_result"] = {
                                "success": False,
                                "reason": "auto_trade معطّل في intelligence_engine",
                                "signal": signal,
                                "decision_id": decision_id,
                                "stage": "auto_trade_config",
                            }
                            continue

                        allowed, block_reason = should_allow_auto_trade(
                            signal, self.state.get("decision_meta"), config,
                        )
                        if not allowed:
                            logger.warning(
                                "⛔ [REJECT {did}] gate=auto_trade_gate reason={reason} "
                                "(signal={sig} score={score} mode={mode})",
                                did=decision_id, reason=block_reason,
                                sig=signal.get("signal"), score=_dec_score, mode=_exec_mode,
                            )
                            self.state["last_trade_result"] = {
                                "success": False, "reason": block_reason, "signal": signal,
                                "decision_id": decision_id, "stage": "auto_trade_gate",
                            }
                            continue
                        snap = {c: float(row[c]) for c in row.index if isinstance(row[c], (int, float))}
                        logger.info(
                            "🚀 [EXECUTE {did}] إرسال {sig} (dry_run={dry})",
                            did=decision_id, sig=signal.get("signal"), dry=dry_run,
                        )
                        trade_result = executor.execute_signal(
                            signal, risk_percent=risk_pct,
                            atr=float(row["ATR"]), atr_avg=atr_avg,
                            session=session,
                            market_context={"mtf": mtf_data, "session": session, "condition": condition},
                            indicators_snapshot=snap,
                            market_condition=condition,
                            mtf_data=mtf_data,
                        )
                        trade_result["decision_id"] = decision_id
                        self.state["last_trade_result"] = trade_result
                        if trade_result.get("success"):
                            logger.info(
                                "✅ [RESULT {did}] success ticket={tk} dry_run={dry}",
                                did=decision_id, tk=trade_result.get("ticket"),
                                dry=trade_result.get("dry_run", False),
                            )
                            if self._health_monitor:
                                self._health_monitor.record_trade()
                        else:
                            logger.warning(
                                "⛔ [REJECT {did}] gate=executor reason={reason}",
                                did=decision_id, reason=trade_result.get("reason"),
                            )
                    else:
                        logger.info(
                            "💤 [HOLD {did}] لا تنفيذ — score={score} mode={mode}",
                            did=decision_id, score=_dec_score, mode=_exec_mode,
                        )
                        self.state["last_trade_result"] = None

                except Exception as e:
                    self.state["last_error"] = str(e)
                    logger.error(f"خطأ في دورة التداول: {e}")

                if self._stop.wait(timeout=interval):
                    break

        except Exception as e:
            self.state["last_error"] = str(e)
            logger.error(f"فشل تشغيل البوت: {e}")
        finally:
            if self._health_monitor:
                self._health_monitor.set_bot_alive(False)
                self._health_monitor.stop()
            shutdown_mt5()
            self.state["running"] = False
            self.state["mode"] = None


class BacktestJob:
    """تشغيل LLM Backtest في خيط خلفي (متوازي مع ML/ATIE)."""

    def __init__(self) -> None:
        self._thread: Optional[threading.Thread] = None
        self.state: dict[str, Any] = {
            "running": False, "progress": 0, "message": "",
            "result": None, "error": None,
            "started_at": None, "finished_at": None,
            "job_type": "llm_backtest", "engine": "llm",
        }

    def get_status(self) -> dict:
        return dict(self.state)

    def is_running(self) -> bool:
        return bool(self.state["running"])

    def start(
        self,
        config: dict,
        bars: Optional[int] = None,
        capital: Optional[float] = None,
        walk_forward: bool = False,
        fast: bool = False,
        config_path: str = "config.yaml",
    ) -> tuple[bool, str]:
        if self.state["running"]:
            return False, "Backtest LLM قيد التشغيل"

        self._thread = threading.Thread(
            target=self._run,
            args=(config, bars, capital, walk_forward, fast),
            daemon=True,
            name="BacktestJob",
        )
        self._thread.start()
        label = "سريع" if fast else "كامل"
        return True, f"بدأ الاختبار الخلفي LLM ({label})"

    def _run(
        self,
        config: dict,
        bars: Optional[int],
        capital: Optional[float],
        walk_forward: bool,
        fast: bool = False,
    ) -> None:
        from src.thread_job import DictJobState
        from src.worker_runner import run_llm_backtest

        store = DictJobState(self.state)
        self.state.update({
            "running": True,
            "progress": 0,
            "message": "جاري التحضير...",
            "result": None,
            "error": None,
            "started_at": datetime.now().isoformat(),
            "finished_at": None,
        })
        try:
            run_llm_backtest(config, store, {
                "bars": bars,
                "capital": capital,
                "walk_forward": walk_forward,
                "fast": fast,
            })
        except Exception as exc:  # noqa: BLE001
            if self.state.get("running"):
                store.finish(error=str(exc), message=f"فشل: {exc}")


