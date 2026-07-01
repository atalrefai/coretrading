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
from src.indicators import add_technical_indicators, enrich_advanced_indicators
from src.trading_llm import TradingLLM
from src.backtester import LLMBacktester
from src.web_app import run_dashboard
from src.credentials import get_mt5_password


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
        cfg = yaml.safe_load(f) or {}
    try:
        from src.decision.zcte_bootstrap import bootstrap_zcte
        cfg = bootstrap_zcte(cfg)
    except Exception:  # noqa: BLE001
        pass
    return cfg


def setup_logging(config: dict) -> None:
    """تهيئة نظام السجلات."""
    from src.io_encoding import configure_loguru

    log_cfg = config.get("logging", {})
    configure_loguru(
        level=log_cfg.get("level", "INFO"),
        trading_log=log_cfg.get("trading_log", "./logs/trading.log"),
        errors_log=log_cfg.get("errors_log", "./logs/errors.log"),
    )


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
        analysis_temperature = model_cfg.get("analysis_temperature"),
        use_few_shot        = model_cfg.get("use_few_shot", False),
    )


def run_analyze(config: dict, symbol: str, model_path: str, gpu_layers: int) -> None:
    """تحليل مرة واحدة بدون تنفيذ — نفس مسار لوحة التحكم."""
    trading = config.get("trading", {})
    symbol = symbol or trading.get("symbol", "XAUUSD")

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
        from src.analyze_runner import run_sync_market_analysis

        def _get_model():
            return build_model(config, model_path, gpu_layers), None

        result = run_sync_market_analysis(config, _get_model, symbol=symbol)
        signal = result["signal"]
        atie_report = result.get("atie_report") or {}
        exec_sum = atie_report.get("1_executive_summary", {}) if atie_report.get("enabled") else {}
        mqs = result.get("market_quality") or {}
        regime = result.get("market_regime") or {}

        click.echo("\n═══ نتيجة التحليل ═══")
        click.echo(f"الرمز:        {symbol}")
        click.echo(f"حالة السوق:   {result.get('market_condition')}")
        if regime.get("ar"):
            click.echo(f"النظام:       {regime.get('ar')}")
        if mqs.get("enabled"):
            click.echo(f"جودة السوق:  MQS {mqs.get('score')} ({mqs.get('grade')})")
        if exec_sum:
            click.echo(f"ATIE:         {exec_sum.get('headline', '—')}")
        click.echo(f"الإشارة:      {signal['signal']}")
        click.echo(f"الثقة:        {signal.get('adjusted_confidence', signal.get('confidence'))}/10")
        if signal.get("calibration"):
            cal = signal["calibration"]
            click.echo(f"معايرة:       ×{cal.get('multiplier')} (WR {cal.get('win_rate')}%)")
        click.echo(f"وقف الخسارة: {signal.get('stop_loss', '—')}")
        click.echo(f"جني الأرباح: {signal.get('take_profit', '—')}")
        click.echo(f"السبب:        {signal.get('reason', '—')}")
        click.echo(f"وقت المعالجة: {result.get('total_duration_ms', 0)}ms")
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
        backtester.config = config
        if config.get("zcte", {}).get("enabled"):
            logger.info("ZCTE مفعّل — بوابات القرار تُطبَّق على الاختبار الخلفي")
        backtester.run(df)

    finally:
        shutdown_mt5()


def run_train_ml(config: dict, symbol: str, bars: int = None) -> None:
    """تدريب نماذج ML + RL على بيانات MT5 (Rolling Window)."""
    from src.data_fetcher import fetch_historical_data, initialize_mt5, shutdown_mt5, validate_data_quality
    from src.indicators import add_technical_indicators, enrich_advanced_indicators
    from src.ml_trainer import MLTrainer
    from src.ml_rl_agent import RLTradingAgent
    from src.ml_features import available_feature_columns
    from src.external_data import ExternalDataFetcher
    from src.ml_predictor import MLPredictorEngine

    trading = config.get("trading", {})
    tf = trading.get("timeframe", "H1")
    bars = bars or config.get("ml_engine", {}).get("rolling_window_bars", 5000)
    mt5_cfg = config.get("mt5", {})

    if not initialize_mt5(
        login=mt5_cfg.get("login", 0),
        password=get_mt5_password(
            mt5_cfg.get("password", ""),
            use_keyring=config.get("security", {}).get("use_keyring", False),
        ),
        server=mt5_cfg.get("server", ""),
    ):
        raise SystemExit(1)

    try:
        df = fetch_historical_data(symbol, tf, bars=bars)
        if not validate_data_quality(df, min_bars=500):
            raise SystemExit(1)
        df = add_technical_indicators(df)
        df = enrich_advanced_indicators(df)

        from src.ml_features import apply_ml_feature_pipeline

        ext = ExternalDataFetcher(config)
        dxy = ext.fetch_dxy_series(len(df))
        spot = float(df["close"].iloc[-1]) if len(df) else 0.0
        gc_spread = ext.fetch_gc_spot_spread(spot) if spot > 0 else None
        gc_series = ext.fetch_gc_spread_series(len(df), df["close"])
        df = apply_ml_feature_pipeline(
            df, config=config, dxy_series=dxy, gc_spread=gc_spread,
            gc_spread_series=gc_series, symbol=symbol, timeframe=tf,
        )

        trainer = MLTrainer(config)
        result = trainer.train_all(df, dxy_series=dxy, gc_spread=gc_spread, gc_spread_series=gc_series)
        logger.info(f"✅ تدريب ML: {len(result.get('models', {}))} نموذج")

        rl_cfg = config.get("ml_engine", {}).get("reinforcement_learning", {})
        rl_result = None
        if rl_cfg.get("enabled", True):
            rl = RLTradingAgent(config)
            rl_result = rl.train(df, available_feature_columns(df))
            result["rl"] = rl_result
            if rl_result.get("policy_network"):
                result.setdefault("quality", {})["rl_policy_net"] = True
            logger.info(f"✅ تدريب RL: {rl_result}")

        wf = trainer.walk_forward_validate(df, dxy_series=dxy, gc_spread=gc_spread, gc_spread_series=gc_series)
        result["walk_forward"] = wf
        logger.info(f"Walk-Forward: دقة {wf['mean_accuracy']:.2%} ± {wf['std_accuracy']:.2%}")

        meta_path = Path(result.get("meta_path", ""))
        if meta_path.exists():
            import json as _json
            from src.json_utils import json_safe
            meta = _json.loads(meta_path.read_text(encoding="utf-8"))
            meta["walk_forward"] = wf
            if rl_result is not None:
                meta["rl"] = rl_result
            from src.ml_features import get_pipeline_health
            meta["pipeline_health"] = get_pipeline_health(meta)
            meta_path.write_text(
                _json.dumps(json_safe(meta), indent=2, ensure_ascii=False),
                encoding="utf-8",
            )

        MLPredictorEngine.get(config).load_models(force=True)
        logger.info("📦 النماذج جاهزة للاستدلال")
    finally:
        shutdown_mt5()


def run_train_vision_cnn(config: dict, symbol: str) -> None:
    """تدريب CNN لصور الشارت من بيانات MT5."""
    from src.data_fetcher import initialize_mt5, shutdown_mt5
    from src.vision_cnn_trainer import VisionCNNTrainer

    mt5_cfg = config.get("mt5", {})
    if not initialize_mt5(
        login=mt5_cfg.get("login", 0),
        password=get_mt5_password(
            mt5_cfg.get("password", ""),
            use_keyring=config.get("security", {}).get("use_keyring", False),
        ),
        server=mt5_cfg.get("server", ""),
    ):
        raise SystemExit(1)
    try:
        result = VisionCNNTrainer(config).train()
        if result.get("enabled"):
            logger.info(
                f"✅ Vision CNN: val_acc={result.get('val_accuracy', 0):.1%} "
                f"samples={result.get('samples', 0)}"
            )
        else:
            logger.error(f"❌ Vision CNN: {result.get('error', 'unknown')}")
            raise SystemExit(1)
    finally:
        shutdown_mt5()


def run_trading(
    config: dict, symbol: str, model_path: str,
    gpu_layers: int, risk: float, dry_run: bool,
) -> None:
    """تشغيل حلقة تداول (demo أو live) — نفس مسار TradingBot في اللوحة."""
    from src.trading_bot import TradingBot

    cfg = dict(config)
    cfg.setdefault("trading", {})
    cfg["_config_path"] = "config.yaml"
    if symbol:
        cfg["trading"]["symbol"] = symbol
    if risk is not None:
        cfg["trading"]["risk_percent"] = risk

    trading = cfg.get("trading", {})
    interval = trading.get("check_interval", 3600)
    sym = trading.get("symbol", "XAUUSD")

    model = build_model(cfg, model_path, gpu_layers)
    bot = TradingBot()
    ok, msg = bot.start(cfg, dry_run=dry_run, model=model)
    if not ok:
        raise SystemExit(msg)

    mode_label = "DRY RUN" if dry_run else "LIVE"
    logger.info(f"🚀 بدء التداول [{mode_label}] — {sym} | فاصل: {interval}s")
    logger.info(msg)

    try:
        while bot.is_running():
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("⏹️ إيقاف التداول بواسطة المستخدم")
        bot.stop()


@click.command()
@click.option(
    "--mode", "-m",
    type=click.Choice([
        "backtest", "demo", "live", "analyze", "dashboard", "train-ml", "train-vision-cnn",
        "worker-backtest-llm", "worker-backtest-ml", "worker-backtest-atie",
        "worker-ml-train", "worker-atie-engine", "worker-vision-engine", "worker-ml-engine",
    ]),
    default="analyze",
    help="Run mode",
)
@click.option("--config", "-c", default="config.yaml", help="Config file path")
@click.option("--job-file", default=None, help="Worker job params JSON (for worker-* modes)")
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
    bars, capital, gpu_layers, port, host, job_file,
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

    elif mode == "train-ml":
        run_train_ml(cfg, symbol, bars=bars)

    elif mode == "train-vision-cnn":
        run_train_vision_cnn(cfg, symbol)

    elif mode.startswith("worker-"):
        if not job_file:
            logger.error("worker modes require --job-file")
            raise SystemExit(1)
        from src.worker_runner import run_from_job_file
        run_from_job_file(Path(job_file), config)


if __name__ == "__main__":
    main()
