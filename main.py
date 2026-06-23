"""
main.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
نقطة الدخول الرئيسية لمنظومة التداول الذكي
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

import os
import sys
import time
from pathlib import Path

import click
import yaml
from loguru import logger

# إضافة جذر المشروع لمسار الاستيراد
ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT))

from src.data_fetcher import (
    fetch_historical_data,
    initialize_mt5,
    shutdown_mt5,
    validate_data_quality,
)
from src.indicators import add_technical_indicators, get_market_condition, enrich_advanced_indicators, get_market_session
from src.trading_llm import TradingLLM
from src.prompt_builder import convert_to_text_prompt
from src.risk_manager import RiskManager, RiskConfig
from src.executor import MT5TradeExecutor
from src.backtester import LLMBacktester
from src.web_app import run_dashboard
from src.credentials import get_mt5_password
from src.mtf_analyzer import MTFAnalyzer
from src.trade_memory import TradeMemoryEngine
from src.economic_calendar import EconomicCalendar


def configure_stdio_utf8() -> None:
    """ضبط stdout/stderr على UTF-8 — ضروري على Windows مع العربية والرموز."""
    from src.io_encoding import ensure_utf8_stdio
    ensure_utf8_stdio()


def load_config(config_path: str = "config.yaml") -> dict:
    """تحميل ملف الإعدادات."""
    path = ROOT / config_path
    if not path.exists():
        logger.warning(f"ملف الإعدادات غير موجود: {path} — استخدام الافتراضيات")
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def setup_logging(config: dict) -> None:
    """تهيئة نظام السجلات."""
    from src.io_encoding import configure_loguru

    log_cfg = config.get("logging", {})
    configure_loguru(
        level=log_cfg.get("level", "INFO"),
        trading_log=log_cfg.get("trading_log", "./logs/trading.log"),
        errors_log=log_cfg.get("errors_log", "./logs/errors.log"),
    )


def build_risk_manager(config: dict) -> RiskManager:
    """بناء RiskManager من الإعدادات."""
    from src.risk_manager import build_risk_manager_from_config
    return build_risk_manager_from_config(config)


def build_model(config: dict, model_path: str = None, gpu_layers: int = None) -> TradingLLM:
    """بناء نموذج LLM من الإعدادات."""
    model_cfg = config.get("model", {})
    path = model_path or model_cfg.get("path", "./models/model.gguf")

    return TradingLLM(
        model_path          = path,
        n_gpu_layers        = gpu_layers if gpu_layers is not None else model_cfg.get("n_gpu_layers", 0),
        n_ctx               = model_cfg.get("n_ctx", 4096),
        n_threads           = model_cfg.get("n_threads", 8),
        n_batch             = model_cfg.get("n_batch", 512),
        temperature         = model_cfg.get("temperature", 0.1),
        max_tokens          = model_cfg.get("max_tokens", 300),
        analysis_max_tokens = model_cfg.get("analysis_max_tokens"),
        explain_max_tokens  = model_cfg.get("explain_max_tokens", 100),
        use_few_shot        = model_cfg.get("use_few_shot", False),
    )


def run_analyze(config: dict, symbol: str, model_path: str, gpu_layers: int) -> None:
    """تحليل مرة واحدة بدون تنفيذ — مع محرك ATIE."""
    trading = config.get("trading", {})
    tf      = trading.get("timeframe", "H1")

    mt5_cfg = config.get("mt5", {})
    password = get_mt5_password(
        mt5_cfg.get("password", ""),
        use_keyring=config.get("security", {}).get("use_keyring", True),
    )
    if not initialize_mt5(
        login=mt5_cfg.get("login", 0),
        password=password,
        server=mt5_cfg.get("server", ""),
    ):
        raise SystemExit(1)

    try:
        from src.indicators import (
            find_support_resistance, detect_candle_patterns,
            detect_rsi_divergence, calculate_fibonacci_levels,
        )
        from src.atie_runner import ATIERunner

        df = fetch_historical_data(symbol, tf, bars=500)
        if not validate_data_quality(df, min_bars=200):
            raise SystemExit(1)

        df = add_technical_indicators(df)
        df = enrich_advanced_indicators(df)
        row = df.iloc[-2]

        mtf = MTFAnalyzer(symbol).analyze_all_timeframes()
        memory = TradeMemoryEngine()
        calendar = EconomicCalendar()
        from src.learning_bridge import build_unified_prompt_context
        condition = get_market_condition(df)

        precomputed = {
            "levels": find_support_resistance(df),
            "patterns": detect_candle_patterns(df),
            "rsi_div": detect_rsi_divergence(df["close"], df["RSI"]),
            "daily_high": float(df["high"].tail(24).max()),
            "daily_low": float(df["low"].tail(24).min()),
            "fib": calculate_fibonacci_levels(
                float(df["high"].tail(24).max()), float(df["low"].tail(24).min())
            ),
        }

        atie_runner = ATIERunner.get(config)
        atie_report = atie_runner.analyze_sync(
            df=df, row=row, symbol=symbol, timeframe=tf,
            condition=condition, mtf_data=mtf, precomputed=precomputed,
        )
        atie_runner.schedule_knowledge_update(atie_report)

        model = build_model(config, model_path, gpu_layers)
        prompt = convert_to_text_prompt(
            row, df, symbol=symbol,
            mtf_data=mtf,
            trade_memory_context=build_unified_prompt_context(row, condition, memory, config) or memory.format_for_prompt(),
            calendar_context=calendar.format_for_prompt(),
            use_few_shot=config.get("model", {}).get("use_few_shot", False),
        )

        signal = model.analyze_market(prompt, entry_price=float(row["close"]))
        if atie_report.get("enabled"):
            signal = atie_runner.fuse_signal(atie_report, signal)

        exec_sum = atie_report.get("1_executive_summary", {}) if atie_report.get("enabled") else {}

        click.echo("\n═══ نتيجة التحليل ═══")
        click.echo(f"الرمز:        {symbol}")
        click.echo(f"حالة السوق:   {condition}")
        if exec_sum:
            click.echo(f"ATIE:         {exec_sum.get('headline', '—')}")
        click.echo(f"الإشارة:      {signal['signal']}")
        click.echo(f"الثقة:        {signal['confidence']}/10")
        click.echo(f"وقف الخسارة: {signal.get('stop_loss', '—')}")
        click.echo(f"جني الأرباح: {signal.get('take_profit', '—')}")
        click.echo(f"السبب:        {signal.get('reason', '—')}")
        click.echo(f"وقت المعالجة: {signal.get('inference_ms', 0)}ms")
        click.echo("")
        click.echo("💡 نفس التحليل متاح في لوحة التحكم:")
        web = config.get("web", {})
        click.echo(f"   python main.py --mode dashboard  →  http://{web.get('host', '127.0.0.1')}:{web.get('port', 8080)}")
        click.echo("   تبويب «تحليل السوق» أو «نظرة عامة» → تحليل فوري")

    finally:
        shutdown_mt5()


def run_backtest(
    config: dict, symbol: str, model_path: str,
    gpu_layers: int, bars: int, capital: float,
) -> None:
    """تشغيل الاختبار الخلفي."""
    trading   = config.get("trading", {})
    bt_cfg    = config.get("backtesting", {})
    tf        = trading.get("timeframe", "H1")
    bars      = bars or bt_cfg.get("bars_history", 5000)
    capital   = capital or bt_cfg.get("initial_capital", 1000.0)

    mt5_cfg = config.get("mt5", {})
    password = get_mt5_password(
        mt5_cfg.get("password", ""),
        use_keyring=config.get("security", {}).get("use_keyring", True),
    )
    if not initialize_mt5(
        login=mt5_cfg.get("login", 0),
        password=password,
        server=mt5_cfg.get("server", ""),
    ):
        raise SystemExit(1)

    try:
        df = fetch_historical_data(symbol, tf, bars=bars)
        if not validate_data_quality(df):
            raise SystemExit(1)

        df    = add_technical_indicators(df)
        model = build_model(config, model_path, gpu_layers)

        backtester = LLMBacktester(
            model           = model,
            initial_capital = capital,
            risk_per_trade  = trading.get("risk_percent", 1.0),
            min_confidence  = trading.get("min_confidence", 7),
            start_idx       = bt_cfg.get("start_idx", 50),
            future_bars     = bt_cfg.get("future_bars", 10),
            step            = bt_cfg.get("step", 5),
            symbol          = symbol,
            use_few_shot    = config.get("model", {}).get("use_few_shot", False),
        )
        backtester.run(df)

    finally:
        shutdown_mt5()


def run_trading(
    config: dict, symbol: str, model_path: str,
    gpu_layers: int, risk: float, dry_run: bool,
) -> None:
    """تشغيل حلقة تداول (demo أو live)."""
    trading  = config.get("trading", {})
    tf       = trading.get("timeframe", "H1")
    interval = trading.get("check_interval", 3600)
    risk_pct = risk or trading.get("risk_percent", 0.5)
    mt5_cfg  = config.get("mt5", {})

    if not initialize_mt5(
        login=mt5_cfg.get("login", 0),
        password=get_mt5_password(mt5_cfg.get("password", ""), use_keyring=config.get("security", {}).get("use_keyring", True)),
        server=mt5_cfg.get("server", ""),
    ):
        raise SystemExit(1)

    model = build_model(config, model_path, gpu_layers)
    risk_mgr = build_risk_manager(config)
    memory = TradeMemoryEngine()
    notifier_cfg = config.get("notifications", {})
    from src.notifier import TradingNotifier
    notifier = TradingNotifier(notifier_cfg)

    executor = MT5TradeExecutor(
        symbol=symbol,
        magic_number=mt5_cfg.get("magic_number", 98765),
        risk_manager=risk_mgr,
        dry_run=dry_run,
        trade_memory=memory,
        notifier=notifier,
        performance_stats=memory.get_performance_stats(),
    )

    mode_label = "DRY RUN" if dry_run else "LIVE"
    logger.info(f"🚀 بدء التداول [{mode_label}] — {symbol} | فاصل: {interval}s")

    calendar = EconomicCalendar()

    try:
        while True:
            from src.mtf_analyzer import MTFAnalyzer
            from src.parallel_utils import run_parallel, is_threading_enabled

            session = get_market_session()

            def _load_primary_df():
                _df = fetch_historical_data(symbol, tf, bars=500)
                _df = add_technical_indicators(_df)
                return enrich_advanced_indicators(_df)

            if is_threading_enabled(config):
                parallel = run_parallel({
                    "mtf": lambda: MTFAnalyzer(symbol).analyze_all_timeframes(),
                    "df": _load_primary_df,
                }, config=config, prefix="TradingLoop")
                mtf = parallel["mtf"]
                df = parallel["df"]
            else:
                mtf = MTFAnalyzer(symbol).analyze_all_timeframes()
                df = _load_primary_df()

            row = df.iloc[-2]
            atr_avg = float(df["ATR"].rolling(50).mean().iloc[-1])
            condition = get_market_condition(df)

            from src.learning_bridge import build_unified_prompt_context
            unified = build_unified_prompt_context(row, condition, memory)

            prompt = convert_to_text_prompt(
                row, df, symbol=symbol,
                mtf_data=mtf,
                trade_memory_context=unified or memory.format_for_prompt(),
                calendar_context=calendar.format_for_prompt(),
                use_few_shot=config.get("model", {}).get("use_few_shot", False),
            )
            signal = model.analyze_market(prompt, entry_price=float(row["close"]))

            executor.manage_open_positions(float(row["ATR"]))

            if signal["signal"] != "HOLD":
                snap = {c: float(row[c]) for c in row.index if isinstance(row[c], (int, float))}
                executor.execute_signal(
                    signal,
                    risk_percent=risk_pct,
                    atr=row["ATR"],
                    atr_avg=atr_avg,
                    session=session,
                    market_context={"mtf": mtf, "session": session, "condition": condition},
                    indicators_snapshot=snap,
                    market_condition=condition,
                    mtf_data=mtf,
                )

            logger.info(f"⏳ انتظار {interval} ثانية...")
            time.sleep(interval)

    except KeyboardInterrupt:
        logger.info("⏹️ إيقاف التداول بواسطة المستخدم")
    finally:
        shutdown_mt5()


@click.command()
@click.option(
    "--mode", "-m",
    type=click.Choice(["backtest", "demo", "live", "analyze", "dashboard"]),
    default="analyze",
    help="Run mode",
)
@click.option("--config", "-c", default="config.yaml", help="Config file path")
@click.option("--symbol", "-s", default=None, help="Trading symbol")
@click.option("--model", default=None, help="GGUF model path")
@click.option("--risk", type=float, default=None, help="Risk percent per trade")
@click.option("--bars", type=int, default=None, help="Bars for backtest")
@click.option("--capital", type=float, default=None, help="Initial capital for backtest")
@click.option("--gpu-layers", type=int, default=None, help="GPU layers for LLM")
@click.option("--port", type=int, default=None, help="Dashboard port")
@click.option("--host", default=None, help="Dashboard host")
def main(
    mode, config, symbol, model, risk,
    bars, capital, gpu_layers, port, host,
):
    """LLM Trading System — MetaTrader 5 + GGUF"""
    configure_stdio_utf8()
    cfg = load_config(config)
    setup_logging(cfg)

    symbol = symbol or cfg.get("trading", {}).get("symbol", "XAUUSD")
    model_path = model or cfg.get("model", {}).get("path")
    gpu = gpu_layers if gpu_layers is not None else cfg.get("model", {}).get("n_gpu_layers", 0)

    logger.info(f"وضع التشغيل: {mode} | الرمز: {symbol}")

    if mode == "analyze":
        run_analyze(cfg, symbol, model_path, gpu)

    elif mode == "backtest":
        run_backtest(cfg, symbol, model_path, gpu, bars, capital)

    elif mode == "demo":
        run_trading(cfg, symbol, model_path, gpu, risk, dry_run=True)

    elif mode == "live":
        click.confirm(
            "You are about to trade LIVE. Continue?",
            abort=True,
        )
        run_trading(cfg, symbol, model_path, gpu, risk, dry_run=False)

    elif mode == "dashboard":
        run_dashboard(cfg, host=host or "127.0.0.1", port=port or 8080, config_path=config)


if __name__ == "__main__":
    main()
