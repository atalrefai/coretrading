"""
web_app.py
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
واجهة ويب HTML — لوحة تحكم منظومة التداول الذكي
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
"""

from src.io_encoding import ensure_utf8_stdio

ensure_utf8_stdio()

import json
import os
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import yaml
from flask import Flask, jsonify, redirect, render_template, request, session, url_for
from flask.json.provider import DefaultJSONProvider
from loguru import logger

from src.json_utils import json_safe
from src.ml_train_job import MLTrainJob
from src.trading_bot import TradingBot
from src.backtest_job_hub import BacktestJobHub
from src.analysis_pipeline import AnalysisJob
from src.historical_analyzer import HistoricalAnalysisJob
from src.live_feed import get_live_feed
from src.news_analyzer import get_news_analysis_job

ROOT = Path(__file__).parent.parent

# ─── حالة التطبيق ─────────────────────────────────────────
_state = {
    "mt5_connected": False,
    "model_loaded":  False,
    "model":         None,
    "config":        {},
    "config_path":   "config.yaml",
}

_trading_bot = TradingBot()
_backtest_hub = BacktestJobHub()
_ml_train_job = MLTrainJob()
_analysis_job = AnalysisJob()
_historical_job = HistoricalAnalysisJob()
_news_job = get_news_analysis_job()
_chart_overlays: list = []


def _analysis_chart_overlays() -> list:
    """overlays التحليل/الرؤية من آخر تحليل — للدمج مع مخطط السوق."""
    try:
        return list(_analysis_job.get_status().get("chart_overlays") or [])
    except Exception:
        return []


def _merge_market_chart_overlays(df, analysis_overlays: list | None = None) -> tuple[list, list, list]:
    """دمج مستويات سوق + تحليل + رؤية مع إشارات التحليل."""
    from src.chart_sr_styles import build_sr_overlays
    from src.chart_vision_cv import detect_support_resistance_for_source

    saved = list(analysis_overlays or [])

    market_levels = build_sr_overlays(detect_support_resistance_for_source(df, "market"), "market")
    analysis_levels = build_sr_overlays(detect_support_resistance_for_source(df, "analysis"), "analysis")
    vision_levels = build_sr_overlays(detect_support_resistance_for_source(df, "vision"), "vision")

    saved_analysis_sr = [
        o for o in saved
        if o.get("source") == "analysis" and o.get("type") in ("support", "resistance")
    ]
    saved_vision_sr = [
        o for o in saved
        if o.get("source") == "vision" and o.get("type") in ("support", "resistance")
    ]
    if saved_analysis_sr:
        analysis_levels = saved_analysis_sr
    if saved_vision_sr:
        vision_levels = saved_vision_sr

    non_sr = [o for o in saved if o.get("type") not in ("support", "resistance")]
    all_overlays = market_levels + analysis_levels + vision_levels + non_sr
    return all_overlays, market_levels, analysis_levels + vision_levels + non_sr
_model_load_lock = threading.Lock()
_request_semaphore = threading.Semaphore(48)


def _should_auto_execute_analysis() -> bool:
    """تنفيذ الصفقة بعد التحليل عند تفعيل intelligence_engine.auto_trade."""
    return bool(_state.get("config", {}).get("intelligence_engine", {}).get("auto_trade", False))


def _analysis_dry_run() -> bool:
    """وضع التنفيذ: تجريبي إلا إذا كان البوت يعمل بوضع live."""
    if not _trading_bot.is_running():
        return True
    return _trading_bot.get_status().get("mode") != "live"


def _start_analysis_job(mode: str = "full") -> tuple[bool, str]:
    if mode == "full":
        mode = "parallel"
    return _analysis_job.start(
        _state["config"],
        _ensure_mt5,
        _get_model,
        should_auto_execute=_should_auto_execute_analysis,
        is_dry_run=_analysis_dry_run,
        mode=mode,
    )


def _on_reanalysis_trigger(ctx: dict) -> None:
    """إطلاق إعادة تحليل عند تغيّر البيانات."""
    if _analysis_job.is_running():
        return
    reason = ctx.get("reason", "بيانات جديدة")
    try:
        from src.ops_log import get_ops_log
        get_ops_log().log(f"إعادة تحليل: {reason}", category="analysis", source="reanalysis_watcher")
    except Exception:
        pass
    _start_analysis_job(mode="parallel")


def _load_config(path: str) -> dict:
    cfg_path = ROOT / path
    if not cfg_path.exists():
        return {}
    with open(cfg_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _save_config() -> tuple[bool, str]:
    """حفظ الإعدادات الحالية إلى ملف config.yaml."""
    from src.credentials import sanitize_config_for_save

    cfg_path = ROOT / _state["config_path"]
    try:
        safe_cfg = sanitize_config_for_save(_state["config"])
        with open(cfg_path, "w", encoding="utf-8") as f:
            yaml.dump(
                safe_cfg,
                f,
                allow_unicode=True,
                default_flow_style=False,
                sort_keys=False,
            )
        return True, ""
    except OSError as e:
        logger.error(f"فشل حفظ الإعدادات: {e}")
        return False, str(e)


def _disconnect_mt5() -> None:
    """قطع الاتصال بـ MT5 وتحديث الحالة."""
    get_live_feed().stop()
    if _state["mt5_connected"]:
        from src.data_fetcher import shutdown_mt5
        shutdown_mt5(force=True)
        _state["mt5_connected"] = False


def _shutdown_all_services() -> None:
    """إيقاف كل العمليات الخلفية عند تسجيل الخروج."""
    logger.info("🛑 إيقاف جميع العمليات قبل تسجيل الخروج...")

    try:
        if _trading_bot.is_running():
            _trading_bot.stop()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"stop trading bot: {e}")

    try:
        if _analysis_job.is_running():
            _analysis_job.stop()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"stop analysis: {e}")

    try:
        if _historical_job.is_running():
            _historical_job.stop()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"stop historical: {e}")

    try:
        if _ml_train_job.is_running():
            _ml_train_job.stop()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"stop ml train: {e}")

    try:
        _backtest_hub.stop_all(_state["config"])
    except Exception as e:  # noqa: BLE001
        logger.debug(f"stop backtests: {e}")

    try:
        _news_job.stop_scheduler()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"stop news scheduler: {e}")

    try:
        from src.self_learning import get_self_learning_engine
        get_self_learning_engine(_state["config"]).stop()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"stop self learning: {e}")

    try:
        from src.ml_scheduler import get_ml_scheduler
        sched = get_ml_scheduler()
        if sched:
            sched.stop()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"stop ml scheduler: {e}")

    try:
        from src.vision_scheduler import get_vision_scheduler
        sched = get_vision_scheduler()
        if sched:
            sched.stop()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"stop vision scheduler: {e}")

    try:
        from src.ml_drift_monitor import get_drift_monitor
        mon = get_drift_monitor()
        if mon:
            mon.stop()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"stop drift monitor: {e}")

    try:
        from src.continuous_reanalysis import get_reanalysis_watcher
        get_reanalysis_watcher().stop()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"stop reanalysis: {e}")

    try:
        _disconnect_mt5()
    except Exception as e:  # noqa: BLE001
        logger.debug(f"disconnect mt5: {e}")

    logger.info("✅ تم إيقاف العمليات الخلفية")


def _sync_live_feed() -> None:
    """مزامنة خيوط التحديث الحي مع إعدادات التداول وحالة الاتصال."""
    cfg = _state["config"].get("trading", {})
    web_cfg = _state["config"].get("web", {})
    feed = get_live_feed()
    chart_tf = web_cfg.get("chart_default_timeframe") or cfg.get("timeframe", "H1")
    feed.configure(
        symbol=cfg.get("symbol", "XAUUSD"),
        timeframe=chart_tf,
        is_connected=lambda: _state["mt5_connected"],
        account_interval=web_cfg.get("live_account_interval_sec", 1.0),
        chart_interval=web_cfg.get("live_chart_interval_sec", 1.0),
        ensure_connected=lambda: _ensure_mt5()[0],
        reconnect_interval=web_cfg.get("live_reconnect_interval_sec", 5.0),
    )
    if _state["mt5_connected"]:
        feed.start()
    else:
        feed.stop()


def _normalize_symbol(symbol: str) -> str:
    """تنظيف رمز التداول."""
    return str(symbol or "").strip().upper().replace(" ", "")


def _validate_mt5_symbol(symbol: str) -> tuple[bool, str]:
    """التحقق من توفر الرمز في MT5."""
    import MetaTrader5 as mt5

    sym = _normalize_symbol(symbol)
    if not sym:
        return False, "رمز التداول مطلوب"
    if len(sym) < 3 or len(sym) > 20:
        return False, "صيغة الرمز غير صالحة"

    if not mt5.symbol_select(sym, True):
        return False, f"الرمز '{sym}' غير متاح على المنصة — تحقق من الاسم في MT5"
    return True, sym


def _connect_mt5_with_credentials(
    login: int, password: str, server: str,
) -> tuple[bool, str, Optional[dict]]:
    """محاولة الاتصال بـ MT5 ببيانات محددة."""
    import MetaTrader5 as mt5

    _disconnect_mt5()

    from src.data_fetcher import get_account_info, initialize_mt5

    if not initialize_mt5(login=login, password=password or _get_mt5_password(), server=server):
        err = mt5.last_error()
        msg = f"فشل الاتصال — كود: {err[0]}, {err[1]}" if err else "فشل الاتصال بـ MetaTrader 5"
        return False, msg, None

    try:
        account = get_account_info()
        _state["mt5_connected"] = True
        _sync_live_feed()
        return True, "تم الاتصال بنجاح", account
    except Exception as e:
        _disconnect_mt5()
        return False, str(e), None


def _get_mt5_password() -> str:
    """استرجاع كلمة مرور MT5 من config أو keyring."""
    from src.credentials import get_mt5_password
    cfg = _state["config"].get("mt5", {})
    use_keyring = _state["config"].get("security", {}).get("use_keyring", True)
    return get_mt5_password(cfg.get("password", ""), use_keyring=use_keyring)


def _has_mt5_password() -> bool:
    """هل كلمة مرور MT5 محفوظة مسبقاً؟"""
    from src.credentials import has_mt5_password
    cfg = _state["config"].get("mt5", {})
    use_keyring = _state["config"].get("security", {}).get("use_keyring", True)
    return has_mt5_password(cfg.get("password", ""), use_keyring=use_keyring)


def _auto_connect_mt5() -> None:
    """اتصال تلقائي بـ MT5 عند التشغيل إذا كان مفعّلاً في الإعدادات."""
    mt5_cfg = _state["config"].get("mt5", {})
    if not mt5_cfg.get("auto_connect", True):
        return
    if not _has_mt5_password():
        logger.info("تخطي الاتصال التلقائي — لا توجد كلمة مرور محفوظة")
        return
    ok, err = _ensure_mt5()
    if ok:
        logger.info("✅ اتصال MT5 تلقائي ناجح")
    else:
        logger.warning(f"⚠️ فشل الاتصال التلقائي بـ MT5: {err or 'غير معروف'}")


def _ensure_mt5() -> tuple[bool, str]:
    """الاتصال بـ MT5 إن لم يكن متصلاً."""
    if _state["mt5_connected"]:
        return True, ""

    from src.data_fetcher import initialize_mt5
    cfg = _state["config"].get("mt5", {})
    ok = initialize_mt5(
        login=cfg.get("login", 0),
        password=_get_mt5_password(),
        server=cfg.get("server", ""),
    )
    _state["mt5_connected"] = ok
    if ok:
        _sync_live_feed()
    return ok, "" if ok else "فشل الاتصال بـ MetaTrader 5"


def _get_gold_price() -> Optional[float]:
    """سعر الذهب الحالي من MT5 إن أمكن."""
    try:
        ok, _ = _ensure_mt5()
        if not ok:
            return None
        from src.data_fetcher import fetch_live_tick
        symbol = _state["config"].get("trading", {}).get("symbol", "XAUUSD")
        tick = fetch_live_tick(symbol)
        bid = tick.get("bid") if tick else None
        ask = tick.get("ask") if tick else None
        if bid and ask:
            return (float(bid) + float(ask)) / 2
        if bid:
            return float(bid)
    except Exception:
        pass
    return None


def _start_news_scheduler() -> None:
    """تشغيل مجدول تحليل الأخبار إذا كان مفعّلاً."""
    news_cfg = _state["config"].get("news_intelligence", {})
    if not news_cfg.get("enabled", True):
        return
    if not news_cfg.get("auto_start", True):
        return
    ok, msg = _news_job.start_scheduler(
        _state["config"], _get_model, _get_gold_price,
    )
    if ok:
        logger.info(f"📰 {msg}")
    else:
        logger.warning(f"📰 فشل تشغيل مجدول الأخبار: {msg}")


def _start_continuous_reanalysis() -> None:
    """بدء مراقب إعادة التحليل التلقائي عند الإقلاع إذا فُعِّل في الإعدادات.

    عند intelligence_engine.auto_continuous_analysis=true يبدأ المراقب الذي
    يُطلق دورة تحليل جديدة تلقائياً عند كل شمعة/تغيّر بيانات — بلا ضغط زر.
    """
    ie = _state["config"].get("intelligence_engine", {})
    if not ie.get("auto_continuous_analysis", False):
        return
    try:
        from src.continuous_reanalysis import get_reanalysis_watcher
        watcher = get_reanalysis_watcher()
        watcher.configure(
            _state["config"],
            _ensure_mt5,
            _on_reanalysis_trigger,
            interval_sec=float(ie.get("reanalysis_interval_sec", 30)),
        )
        watcher.start()
        logger.info("🔁 التحليل المستمر التلقائي مُفعَّل — مراقبة البيانات وإعادة التحليل")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"فشل بدء التحليل المستمر التلقائي: {e}")


def _start_self_learning_scheduler() -> None:
    """تشغيل مُجدوِل التعلّم الذاتي إذا كان محرّك الذكاء مفعّلاً."""
    ie = _state["config"].get("intelligence_engine", {})
    if not ie.get("enabled", True):
        return
    try:
        from src.self_learning import get_self_learning_engine
        engine = get_self_learning_engine(_state["config"])
        engine.start_scheduler(interval_minutes=int(ie.get("self_learning_interval_min", 30)))
    except Exception as e:  # noqa: BLE001
        logger.warning(f"🧠 فشل تشغيل التعلّم الذاتي: {e}")


def _start_ml_retrain_scheduler() -> None:
    """تشغيل جدولة إعادة تدريب ML الأسبوعية."""
    ml_cfg = _state["config"].get("ml_engine", {})
    if not ml_cfg.get("enabled", True) or not ml_cfg.get("auto_retrain", True):
        return
    try:
        from src.ml_scheduler import start_ml_retrain_scheduler
        start_ml_retrain_scheduler(_state["config"])
        logger.info("📅 مُجدوِل إعادة تدريب ML نشط")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"فشل مجدول ML: {e}")


def _start_vision_backtest_scheduler() -> None:
    """تشغيل جدولة Vision backtest الدورية."""
    vc = _state["config"].get("chart_vision_engine", {})
    sched_cfg = vc.get("backtest_schedule", {})
    if not sched_cfg.get("enabled", False):
        return
    try:
        from src.vision_scheduler import start_vision_backtest_scheduler
        start_vision_backtest_scheduler(_state["config"])
        logger.info("📅 مُجدوِل Vision backtest نشط")
    except Exception as e:  # noqa: BLE001
        logger.warning(f"فشل مجدول Vision: {e}")


def _get_model():
    """تحميل النموذج عند الطلب (lazy loading) — مثيل واحد فقط."""
    if _state["model_loaded"] and _state["model"]:
        return _state["model"], None

    with _model_load_lock:
        if _state["model_loaded"] and _state["model"]:
            return _state["model"], None

        from src.trading_llm import TradingLLM
        model_cfg = _state["config"].get("model", {})
        path = model_cfg.get("path", "./models/model.gguf")
        full_path = ROOT / path if not os.path.isabs(path) else Path(path)

        if not full_path.exists():
            return None, f"ملف النموذج غير موجود: {full_path}"

        try:
            _state["model"] = TradingLLM(
                model_path          = str(full_path),
                n_gpu_layers        = model_cfg.get("n_gpu_layers", 0),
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
            _state["model_loaded"] = True
            try:
                from src.decision.meta_ai_layer import register_meta_llm
                register_meta_llm(_state["model"].explain_signal)
            except Exception:  # noqa: BLE001
                pass
            return _state["model"], None
        except Exception as e:
            return None, str(e)


def _df_to_records(df: pd.DataFrame, limit: int = 100) -> list:
    """تحويل DataFrame لقائمة JSON."""
    subset = df.tail(limit).copy()
    subset.index = subset.index.astype(str)
    records = subset.reset_index().rename(columns={"index": "datetime"})
    return json.loads(records.to_json(orient="records", date_format="iso"))


def _read_log_tail(path: str, lines: int = 80) -> list:
    """قراءة آخر أسطر من ملف السجل."""
    log_path = ROOT / path
    if not log_path.exists():
        return []
    try:
        with open(log_path, "r", encoding="utf-8", errors="replace") as f:
            return f.readlines()[-lines:]
    except OSError:
        return []


def _normalize_backtest_result(data: dict, filename: str) -> dict:
    """توحيد حقول العرض ومسار HTML للنتائج."""
    data["filename"] = filename
    hr = data.get("html_report")
    if hr:
        data["html_report"] = Path(str(hr).replace("\\", "/")).name

    rm = data.get("run_meta") or {}
    data.setdefault("run_started_at", rm.get("run_started_at") or data.get("run_started_at"))
    data.setdefault("run_finished_at", rm.get("run_finished_at") or data.get("run_finished_at"))
    data.setdefault("period_start", rm.get("period_start") or data.get("period_start"))
    data.setdefault("period_end", rm.get("period_end") or data.get("period_end"))
    data.setdefault("sample_size", rm.get("sample_size") or data.get("sample_size"))
    if rm.get("run_started_display"):
        data.setdefault("run_started_display", rm["run_started_display"])
    if rm.get("run_finished_full"):
        data.setdefault("run_finished_display", rm["run_finished_full"])
    if rm.get("duration_display"):
        data.setdefault("duration_display", rm["duration_display"])

    am = data.get("advanced_metrics") or {}

    wr = data.get("نسبة الربح %")
    if wr is not None and "win_rate" not in data:
        try:
            data["win_rate"] = float(str(wr).replace("%", "").strip()) / 100.0
        except (ValueError, TypeError):
            pass
    if "win_rate" not in data and am.get("win_rate") is not None:
        wrn = float(am["win_rate"])
        data["win_rate"] = wrn / 100.0 if wrn > 1 else wrn

    if "profit_factor" not in data:
        pf = data.get("Profit Factor")
        if pf is not None:
            try:
                data["profit_factor"] = float(str(pf))
            except (ValueError, TypeError):
                pass
        elif am.get("profit_factor") is not None:
            data["profit_factor"] = float(am["profit_factor"])

    if "total_trades" not in data:
        data["total_trades"] = (
            data.get("إجمالي الصفقات")
            or data.get("trade_count")
            or am.get("total_trades")
            or data.get("segment_count")
        )

    if "timestamp" not in data:
        stem = filename.replace(".json", "")
        for p in ("atie_wf_backtest_", "atie_backtest_", "ml_wf_backtest_", "ml_backtest_", "backtest_"):
            if stem.startswith(p):
                data.setdefault("timestamp", stem[len(p):])
                break

    return data


def _backtest_timestamp_from_filename(filename: str) -> str:
    stem = Path(filename).stem
    for prefix in (
        "atie_wf_backtest_", "atie_backtest_", "ml_wf_backtest_", "ml_backtest_", "backtest_",
    ):
        if stem.startswith(prefix):
            return stem[len(prefix):]
    return ""


def _related_backtest_paths(filename: str, html_name: Optional[str] = None) -> list[Path]:
    """ملفات JSON/HTML/trades المرتبطة بنتيجة backtest."""
    results_dir = ROOT / "data" / "backtest_results"
    safe = Path(filename).name
    if not safe.endswith(".json") or ".." in safe or "/" in safe or "\\" in safe:
        return []

    paths: list[Path] = []
    main = results_dir / safe
    if main.exists():
        paths.append(main)

    ts = _backtest_timestamp_from_filename(safe)
    companions: list[str] = []
    if safe.startswith("atie_wf_backtest_"):
        companions = [f"atie_wf_trades_{ts}.json", f"atie_report_{ts}.html"]
    elif safe.startswith("atie_backtest_"):
        companions = [f"atie_trades_{ts}.json", f"atie_report_{ts}.html"]
    elif safe.startswith("ml_wf_backtest_"):
        companions = [f"ml_wf_trades_{ts}.json", f"ml_report_{ts}.html"]
    elif safe.startswith("ml_backtest_"):
        companions = [f"ml_trades_{ts}.json", f"ml_report_{ts}.html"]
    elif safe.startswith("backtest_"):
        companions = [f"trades_{ts}.json", f"report_{ts}.html"]

    for name in companions:
        p = results_dir / name
        if p.exists() and p not in paths:
            paths.append(p)

    if html_name:
        hp = results_dir / Path(str(html_name).replace("\\", "/")).name
        if hp.exists() and hp not in paths:
            paths.append(hp)

    return paths


def _delete_backtest_result(filename: str) -> tuple[bool, str]:
    safe = Path(filename).name
    results_dir = ROOT / "data" / "backtest_results"
    json_path = results_dir / safe
    html_name = None
    if json_path.exists():
        try:
            with open(json_path, encoding="utf-8") as fh:
                html_name = json.load(fh).get("html_report")
        except (json.JSONDecodeError, OSError):
            pass

    targets = _related_backtest_paths(safe, html_name)
    if not targets:
        return False, "النتيجة غير موجودة"

    removed = 0
    for p in targets:
        try:
            p.unlink(missing_ok=True)
            removed += 1
        except OSError:
            pass
    return True, f"تم حذف {removed} ملف/ملفات"


def _list_backtest_results() -> list:
    """قائمة نتائج الاختبار الخلفي (LLM + ML)."""
    results_dir = ROOT / "data" / "backtest_results"
    if not results_dir.exists():
        return []

    patterns = (
        "backtest_*.json", "ml_backtest_*.json", "ml_wf_backtest_*.json",
        "atie_backtest_*.json", "atie_wf_backtest_*.json",
    )
    files: list = []
    for pat in patterns:
        files.extend(results_dir.glob(pat))
    files = sorted(files, key=lambda p: p.stat().st_mtime, reverse=True)

    items = []
    for f in files[:50]:
        try:
            with open(f, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if f.name.startswith("atie_wf"):
                data.setdefault("backtest_type", "atie_walk_forward")
            elif f.name.startswith("atie_"):
                data.setdefault("backtest_type", "atie")
            elif f.name.startswith("ml_wf"):
                data.setdefault("backtest_type", "ml_walk_forward")
            elif f.name.startswith("ml_"):
                data.setdefault("backtest_type", "ml")
            else:
                data.setdefault("backtest_type", "llm")
            if "html_report" not in data:
                ts = f.stem.replace("atie_wf_backtest_", "").replace("atie_backtest_", "").replace("ml_wf_backtest_", "").replace("ml_backtest_", "").replace("backtest_", "")
                for html_name in (f"atie_report_{ts}.html", f"ml_report_{ts}.html", f"report_{ts}.html"):
                    html = results_dir / html_name
                    if html.exists():
                        data["html_report"] = html.name
                        break
            items.append(_normalize_backtest_result(data, f.name))
        except (json.JSONDecodeError, OSError):
            continue
    return items


def _get_system_health() -> dict:
    """حالة النظام والنواقص."""
    cfg = _state["config"]
    model_path = cfg.get("model", {}).get("path", "")
    full_model = ROOT / model_path if model_path and not os.path.isabs(model_path) else Path(model_path or "")
    results_dir = ROOT / "data" / "backtest_results"
    ml_models_dir = ROOT / "data" / "ml_models"
    logs_dir = ROOT / "logs"
    ops_log_path = ROOT / "data" / "ops_messages.json"
    memory_db = ROOT / "data" / "memory.db"
    projection_history = ROOT / "data" / "projection_history.json"

    ml_meta_path = ml_models_dir / "training_meta.json"
    ml_trained = False
    ml_detail = "لم يُدرَّب بعد"
    if ml_meta_path.exists():
        try:
            with open(ml_meta_path, "r", encoding="utf-8") as f:
                meta = json.load(f)
            n_models = len(meta.get("models", meta.get("trained_models", [])))
            if not n_models:
                n_models = len(list(ml_models_dir.glob("*.joblib"))) + len(list(ml_models_dir.glob("*.pt")))
            ml_trained = n_models > 0
            ml_detail = f"{n_models} نموذج — آخر تدريب: {meta.get('trained_at', '—')[:19]}"
        except (json.JSONDecodeError, OSError):
            ml_detail = "ملف تدريب تالف"

    vc = cfg.get("chart_vision_engine", {})
    vision_enabled = vc.get("enabled", True)
    vision_detail = "معطّل في الإعدادات"
    vision_status = "info"
    if vision_enabled:
        try:
            from src.chart_vision_engine import ChartVisionEngine
            v_engine = ChartVisionEngine.get(cfg)
            last = v_engine.get_last_result()
            if last and last.get("method") != "error":
                vision_status = "ok"
                vision_detail = (
                    f"{last.get('signal', 'HOLD')} — {last.get('timeframe', vc.get('timeframe', 'M5'))}"
                    f" | {last.get('analyzed_at', '')[:19]}"
                )
            elif last and last.get("method") == "error":
                vision_status = "warn"
                vision_detail = last.get("reason", "فشل آخر تحليل بصري")[:120]
            else:
                vision_status = "warn"
                vision_detail = "مفعّل — لم يُحدَّث بعد (اضغط تحديث من MT5)"
        except Exception as e:  # noqa: BLE001
            vision_status = "warn"
            vision_detail = str(e)[:120]

    proj_cfg = cfg.get("price_projection", {})
    proj_enabled = proj_cfg.get("enabled", True)
    proj_detail = "معطّل في الإعدادات"
    proj_status = "info"
    if proj_enabled:
        try:
            from src.projection_tracker import get_projection_tracker
            pt = get_projection_tracker(cfg).get_status()
            total = pt.get("total_predictions", 0)
            acc = pt.get("accuracy_pct")
            proj_status = "ok" if total > 0 else "warn"
            acc_txt = f"{acc}%" if acc is not None else "—"
            proj_detail = f"{total} توقع مسجّل | دقة: {acc_txt}"
        except Exception as e:  # noqa: BLE001
            proj_status = "warn"
            proj_detail = str(e)[:120]

    auth_detail = "معطّل"
    auth_status = "info"
    try:
        from src.dashboard_auth import is_dashboard_auth_enabled, _load_auth_store
        if is_dashboard_auth_enabled(cfg):
            store = _load_auth_store()
            auth_status = "ok" if store.get("password_hash") else "warn"
            auth_detail = (
                f"مستخدم: {store.get('username', 'admin')}"
                if store.get("password_hash")
                else "لم يُضبط مستخدم — سجّل الدخول لإنشاء حساب"
            )
        else:
            auth_detail = "المصادقة معطّلة"
    except Exception as e:  # noqa: BLE001
        auth_status = "warn"
        auth_detail = str(e)[:80]

    symbol = str(cfg.get("trading", {}).get("symbol", "XAUUSD")).strip().upper()
    sym_status = "info"
    sym_detail = symbol
    if _state["mt5_connected"]:
        sym_ok, sym_msg = _validate_mt5_symbol(symbol)
        sym_status = "ok" if sym_ok else "err"
        sym_detail = sym_msg if sym_ok else sym_msg

    pytorch_status = "info"
    pytorch_detail = "غير مثبت — CNN معطّل"
    try:
        import torch  # noqa: F401
        pytorch_status = "ok"
        pytorch_detail = f"PyTorch {torch.__version__}"  # type: ignore[name-defined]
        if not vc.get("use_cnn", False):
            pytorch_detail += " (use_cnn: false)"
    except ImportError:
        pass

    news_st = _news_job.get_status()
    news_active = news_st.get("scheduler_active") or news_st.get("running")
    analysis_st = _analysis_job.get_status()
    ml_train_st = _ml_train_job.get_status()

    ext_cache = {}
    ext_health_status = "warn"
    ext_health_detail = "لا كاش للمصادر الخارجية"
    try:
        from src.external_data import ExternalDataFetcher
        ext_cache = ExternalDataFetcher(cfg).get_cache_status()
        if ext_cache:
            ext_health_status = "ok" if any(not c.get("stale") for c in ext_cache.values()) else "warn"
            ext_health_detail = _external_data_health_detail(cfg)
    except Exception as e:  # noqa: BLE001
        ext_health_detail = str(e)[:80]

    checks = [
        {
            "id": "mt5",
            "title": "اتصال MT5",
            "status": "ok" if _state["mt5_connected"] else "warn",
            "detail": "متصل" if _state["mt5_connected"] else "غير متصل — افتح MT5 واضغط اتصال",
        },
        {
            "id": "symbol",
            "title": "رمز التداول",
            "status": sym_status,
            "detail": sym_detail,
        },
        {
            "id": "model",
            "title": "نموذج GGUF",
            "status": "ok" if full_model.exists() else "err",
            "detail": str(full_model.name) if full_model.exists() else f"الملف غير موجود: {full_model}",
        },
        {
            "id": "model_loaded",
            "title": "تحميل LLM",
            "status": "ok" if _state["model_loaded"] else ("warn" if full_model.exists() else "err"),
            "detail": "محمّل في الذاكرة" if _state["model_loaded"] else "يُحمّل عند أول تحليل",
        },
        {
            "id": "analysis",
            "title": "مسار التحليل",
            "status": "info" if analysis_st.get("running") else "ok",
            "detail": (
                f"قيد التشغيل — {analysis_st.get('current_stage_label', '')}"
                if analysis_st.get("running")
                else ("آخر إشارة: " + str((analysis_st.get("signal") or {}).get("signal", "—")))
            ),
        },
        {
            "id": "ml",
            "title": "محرك ML",
            "status": "ok" if ml_trained else "warn",
            "detail": ml_detail,
        },
        {
            "id": "ml_train",
            "title": "تدريب ML",
            "status": (
                "info" if ml_train_st.get("running")
                else ("err" if ml_train_st.get("error") else "ok")
            ),
            "detail": (
                "قيد التشغيل..."
                if ml_train_st.get("running")
                else (ml_train_st.get("error") or ml_train_st.get("message") or "جاهز")
            )[:120],
        },
        {
            "id": "vision",
            "title": "الرؤية الحاسوبية",
            "status": vision_status,
            "detail": vision_detail,
        },
        {
            "id": "projection",
            "title": "توقعات السعر",
            "status": proj_status,
            "detail": proj_detail,
        },
        {
            "id": "news",
            "title": "تحليل الأخبار",
            "status": "ok" if news_active else "warn",
            "detail": (
                f"مجدول نشط — كل {cfg.get('news_intelligence', {}).get('interval_minutes', 10)} د"
                if news_active
                else "المجدول متوقف"
            ),
        },
        {
            "id": "auth",
            "title": "مصادقة اللوحة",
            "status": auth_status,
            "detail": auth_detail,
        },
        {
            "id": "ops_log",
            "title": "سجل العمليات",
            "status": "ok" if ops_log_path.exists() else "warn",
            "detail": (
                f"{ops_log_path.stat().st_size // 1024} KB"
                if ops_log_path.exists()
                else "لم يُنشأ بعد"
            ),
        },
        {
            "id": "memory",
            "title": "ذاكرة الصفقات",
            "status": "ok" if memory_db.exists() else "warn",
            "detail": "قاعدة بيانات موجودة" if memory_db.exists() else "ستُنشأ عند أول صفقة",
        },
        {
            "id": "projection_store",
            "title": "أرشيف التوقعات",
            "status": "ok" if projection_history.exists() else "info",
            "detail": "سجل التوقعات محفوظ" if projection_history.exists() else "لا توقعات مسجّلة بعد",
        },
        {
            "id": "pytorch",
            "title": "PyTorch / CNN",
            "status": pytorch_status,
            "detail": pytorch_detail,
        },
        {
            "id": "backtest",
            "title": "نتائج Backtest",
            "status": "ok" if results_dir.exists() and (
                list(results_dir.glob("backtest_*.json")) or list(results_dir.glob("ml_backtest_*.json"))
            ) else "warn",
            "detail": (
                f"{len(list(results_dir.glob('backtest_*.json'))) if results_dir.exists() else 0} LLM + "
                f"{len(list(results_dir.glob('ml_backtest_*.json'))) if results_dir.exists() else 0} ML"
            ),
        },
        {
            "id": "logs",
            "title": "سجلات النظام",
            "status": "ok" if logs_dir.exists() else "warn",
            "detail": "مجلد logs موجود" if logs_dir.exists() else "مجلد logs غير موجود",
        },
        {
            "id": "external_data",
            "title": "البيانات الخارجية",
            "status": ext_health_status,
            "detail": ext_health_detail,
        },
        {
            "id": "trading_bot",
            "title": "بوت التداول",
            "status": "ok" if _trading_bot.is_running() else "info",
            "detail": f"يعمل ({_trading_bot.state.get('mode')})" if _trading_bot.is_running() else "متوقف",
        },
        {
            "id": "config",
            "title": "ملف الإعدادات",
            "status": "ok" if (ROOT / _state["config_path"]).exists() else "err",
            "detail": _state["config_path"],
        },
    ]

    missing = [c for c in checks if c["status"] in ("err", "warn")]
    counts = {s: sum(1 for c in checks if c["status"] == s) for s in ("ok", "warn", "err", "info")}
    return {
        "checks": checks,
        "ready": counts["err"] == 0,
        "missing_count": len(missing),
        "missing": missing,
        "summary": {
            "total": len(checks),
            **counts,
            "updated_at": datetime.now().isoformat(),
        },
    }


def _external_data_health_detail(cfg: dict) -> str:
    from src.external_data import ExternalDataFetcher
    from src.feed_cache import get_age_sec, load_entry

    parts = []
    cache = ExternalDataFetcher(cfg).get_cache_status()
    if cache.get("dxy"):
        d = cache["dxy"]
        parts.append(f"DXY {'قديم' if d.get('stale') else 'مخزّن'} ({d.get('age_sec')}s)")
    else:
        parts.append("DXY: لا كاش")
    cal = load_entry("calendar", "events")
    if cal:
        age = get_age_sec(cal)
        parts.append(f"تقويم: {round(age, 0) if age else '?'}s")
    else:
        parts.append("تقويم: لا كاش")
    return " · ".join(parts)


def _scheduler_thread_alive(sched) -> bool:
    return bool(sched and getattr(sched, "_thread", None) and sched._thread.is_alive())


def _get_runtime_services() -> dict:
    """حالة الخدمات الخلفية القابلة لإعادة التشغيل."""
    cfg = _state["config"]
    services: list[dict] = []

    def _add(
        sid: str,
        label: str,
        running: bool,
        expected: bool,
        detail: str,
        restartable: bool = True,
    ) -> None:
        services.append({
            "id": sid,
            "label": label,
            "running": running,
            "expected": expected,
            "restartable": restartable,
            "detail": detail,
        })

    mt5_cfg = cfg.get("mt5", {})
    mt5_expected = bool(mt5_cfg.get("auto_connect", True) and _has_mt5_password())
    _add(
        "mt5",
        "MT5",
        _state["mt5_connected"],
        mt5_expected,
        "متصل" if _state["mt5_connected"] else "غير متصل",
    )

    feed = get_live_feed()
    feed_running = feed.is_running()
    _add(
        "live_feed",
        "البث الحي",
        feed_running,
        _state["mt5_connected"],
        "نشط" if feed_running else "متوقف",
    )

    news_cfg = cfg.get("news_intelligence", {})
    news_expected = bool(news_cfg.get("enabled", True) and news_cfg.get("auto_start", True))
    news_st = _news_job.get_status()
    news_running = bool(news_st.get("scheduler_active"))
    _add(
        "news",
        "أخبار",
        news_running,
        news_expected,
        "مجدول نشط" if news_running else "المجدول متوقف",
    )

    ie = cfg.get("intelligence_engine", {})
    reanalysis_expected = bool(ie.get("auto_continuous_analysis", False))
    try:
        from src.continuous_reanalysis import get_reanalysis_watcher
        reanalysis_running = get_reanalysis_watcher().is_active()
    except Exception:  # noqa: BLE001
        reanalysis_running = False
    _add(
        "reanalysis",
        "تحليل مستمر",
        reanalysis_running,
        reanalysis_expected,
        "نشط" if reanalysis_running else "متوقف",
    )

    sl_expected = bool(ie.get("enabled", True))
    try:
        from src.self_learning import get_self_learning_engine
        sl_running = bool(get_self_learning_engine(cfg).get_status().get("running"))
    except Exception:  # noqa: BLE001
        sl_running = False
    _add(
        "self_learning",
        "تعلم ذاتي",
        sl_running,
        sl_expected,
        "نشط" if sl_running else "متوقف",
    )

    ml_cfg = cfg.get("ml_engine", {})
    ml_sched_expected = bool(ml_cfg.get("enabled", True) and ml_cfg.get("auto_retrain", True))
    try:
        from src.ml_scheduler import get_ml_scheduler
        ml_sched_running = _scheduler_thread_alive(get_ml_scheduler())
    except Exception:  # noqa: BLE001
        ml_sched_running = False
    _add(
        "ml_scheduler",
        "جدول ML",
        ml_sched_running,
        ml_sched_expected,
        "نشط" if ml_sched_running else "متوقف",
    )

    vc = cfg.get("chart_vision_engine", {})
    vision_sched_expected = bool(vc.get("backtest_schedule", {}).get("enabled", False))
    try:
        from src.vision_scheduler import get_vision_scheduler
        vision_sched_running = _scheduler_thread_alive(get_vision_scheduler())
    except Exception:  # noqa: BLE001
        vision_sched_running = False
    _add(
        "vision_scheduler",
        "جدول الرؤية",
        vision_sched_running,
        vision_sched_expected,
        "نشط" if vision_sched_running else "متوقف",
    )

    drift_expected = bool(ml_cfg.get("drift", {}).get("auto_retrain_on_drift", False))
    try:
        from src.ml_drift_monitor import get_drift_monitor
        drift_running = _scheduler_thread_alive(get_drift_monitor())
    except Exception:  # noqa: BLE001
        drift_running = False
    _add(
        "drift_monitor",
        "مراقب الانحراف",
        drift_running,
        drift_expected,
        "نشط" if drift_running else "متوقف",
    )

    stopped = [s for s in services if s["expected"] and not s["running"]]
    return {
        "services": services,
        "healthy": len(stopped) == 0,
        "stopped_count": len(stopped),
        "updated_at": datetime.now().isoformat(),
    }


def _restart_runtime_service(service_id: str) -> tuple[bool, str]:
    """إعادة تشغيل خدمة خلفية واحدة."""
    sid = (service_id or "").strip().lower()
    cfg = _state["config"]

    if sid == "mt5":
        ok, err = _ensure_mt5()
        if ok:
            _sync_live_feed()
        return ok, err or "تم الاتصال بـ MT5"

    if sid == "live_feed":
        if not _state["mt5_connected"]:
            ok, err = _ensure_mt5()
            if not ok:
                return False, err or "MT5 غير متصل"
        _sync_live_feed()
        running = get_live_feed().is_running()
        return running, "البث الحي نشط" if running else "فشل تشغيل البث الحي"

    if sid == "news":
        return _news_job.start_scheduler(cfg, _get_model, _get_gold_price)

    if sid == "reanalysis":
        ie = cfg.get("intelligence_engine", {})
        if not ie.get("auto_continuous_analysis", False):
            return False, "التحليل المستمر غير مفعّل في الإعدادات"
        from src.continuous_reanalysis import get_reanalysis_watcher
        watcher = get_reanalysis_watcher()
        watcher.configure(
            cfg,
            _ensure_mt5,
            _on_reanalysis_trigger,
            interval_sec=float(ie.get("reanalysis_interval_sec", 30)),
        )
        watcher.start()
        return watcher.is_active(), "تم تشغيل مراقب التحليل المستمر"

    if sid == "self_learning":
        _start_self_learning_scheduler()
        from src.self_learning import get_self_learning_engine
        running = bool(get_self_learning_engine(cfg).get_status().get("running"))
        return running, "التعلم الذاتي نشط" if running else "فشل تشغيل التعلم الذاتي"

    if sid == "ml_scheduler":
        _start_ml_retrain_scheduler()
        from src.ml_scheduler import get_ml_scheduler
        running = _scheduler_thread_alive(get_ml_scheduler())
        return running, "جدول ML نشط" if running else "فشل تشغيل جدول ML"

    if sid == "vision_scheduler":
        _start_vision_backtest_scheduler()
        from src.vision_scheduler import get_vision_scheduler
        running = _scheduler_thread_alive(get_vision_scheduler())
        return running, "جدول الرؤية نشط" if running else "فشل تشغيل جدول الرؤية"

    if sid == "drift_monitor":
        _start_ml_retrain_scheduler()
        from src.ml_drift_monitor import get_drift_monitor
        running = _scheduler_thread_alive(get_drift_monitor())
        return running, "مراقب الانحراف نشط" if running else "فشل تشغيل مراقب الانحراف"

    return False, f"خدمة غير معروفة: {service_id}"


def _warm_llm_on_startup() -> None:
    """تحميل LLM في الخلفية عند تشغيل اللوحة (اختياري من الإعدادات)."""
    if not _state["config"].get("model", {}).get("preload_on_start", True):
        return
    if _state["model_loaded"]:
        return

    def _run() -> None:
        model, err = _get_model()
        if model:
            logger.info("تم تحميل LLM عند تشغيل اللوحة")
        elif err:
            logger.debug(f"preload LLM: {err}")

    threading.Thread(target=_run, daemon=True, name="LLMPreload").start()


def _external_feeds_cached(cfg: dict) -> list[dict]:
    """عرض حالة المصادر من الكاش دون طلبات شبكة."""
    from src.external_data import ExternalDataFetcher
    from src.feed_cache import get_age_sec, load_entry

    feeds: list[dict] = []
    ext_cfg = cfg.get("external_data", {})
    fetcher = ExternalDataFetcher(cfg)
    cache = fetcher.get_cache_status()

    if ext_cfg.get("dxy_enabled", True):
        dxy = cache.get("dxy")
        if dxy:
            tag = "قديم" if dxy.get("stale") else "مخزّن"
            feeds.append({
                "id": "dxy",
                "title": "مؤشر DXY",
                "status": "ok" if not dxy.get("stale") else "warn",
                "detail": f"{tag} — {dxy.get('age_sec', '?')}s ({dxy.get('source', 'cache')})",
                "cache": dxy,
            })
        else:
            feeds.append({
                "id": "dxy",
                "title": "مؤشر DXY",
                "status": "info",
                "detail": "لا كاش — اضغط «فحص المصادر»",
            })
    else:
        feeds.append({"id": "dxy", "title": "مؤشر DXY", "status": "info", "detail": "معطّل في الإعدادات"})

    cal_entry = load_entry("calendar", "events")
    if cal_entry:
        age = get_age_sec(cal_entry)
        stale = age is None or age > 7200
        feeds.append({
            "id": "calendar",
            "title": "التقويم الاقتصادي",
            "status": "ok" if not stale else "warn",
            "detail": f"{'قديم' if stale else 'مخزّن'} — {round(age, 1) if age else '?'}s",
            "cache": {"age_sec": round(age, 1) if age else None, "stale": stale},
        })
    else:
        feeds.append({
            "id": "calendar",
            "title": "التقويم الاقتصادي",
            "status": "info",
            "detail": "لا كاش — اضغط «فحص المصادر»",
        })

    try:
        from src.news_fetcher import NewsFetcher
        sources = NewsFetcher().get_sources_status()
        ok_n = sum(1 for s in sources if s.get("connected"))
        feeds.append({
            "id": "news",
            "title": "مصادر RSS",
            "status": "ok" if ok_n == len(sources) else ("warn" if ok_n else "err"),
            "detail": f"{ok_n}/{len(sources)} متصل — اضغط فحص للتحقق الحي",
        })
    except Exception as e:  # noqa: BLE001
        feeds.append({"id": "news", "title": "مصادر RSS", "status": "warn", "detail": str(e)[:80]})

    gc = cache.get("gc")
    if gc:
        feeds.append({
            "id": "gc_spread",
            "title": "فرق GC الآجل/سبوت",
            "status": "ok" if not gc.get("stale") else "warn",
            "detail": f"{'قديم' if gc.get('stale') else 'مخزّن'} — {gc.get('age_sec', '?')}s",
            "cache": gc,
        })

    return feeds


def _get_monitoring_overview(probe: bool = False) -> dict:
    """لوحة المتابعة الشاملة — مصادر البيانات، ML، البوت، الإشعارات، السياق."""
    cfg = _state["config"]
    sections: dict[str, Any] = {}

    # ─── مصادر البيانات الخارجية ───
    feeds: list[dict] = []
    if probe:
        try:
            from src.external_data import ExternalDataFetcher
            fetcher = ExternalDataFetcher(cfg)
            dxy = fetcher.fetch_dxy_latest()
            cache = fetcher.get_cache_status().get("dxy")
            detail = f"{dxy:.3f}" if dxy is not None else "تعذّر الجلب (Yahoo/MT5)"
            if cache:
                stale_tag = "قديم" if cache.get("stale") else "مخزّن"
                detail += f" · {stale_tag} {cache.get('age_sec', '?')}s ({cache.get('source', 'cache')})"
            feeds.append({
                "id": "dxy",
                "title": "مؤشر DXY",
                "status": "ok" if dxy is not None else ("warn" if cache else "warn"),
                "detail": detail,
                "value": dxy,
                "cache": cache,
            })
        except Exception as e:  # noqa: BLE001
            feeds.append({"id": "dxy", "title": "مؤشر DXY", "status": "err", "detail": str(e)[:100]})

        try:
            from src.external_data import ExternalDataFetcher
            from src.data_fetcher import fetch_live_tick
            sym = cfg.get("trading", {}).get("symbol", "XAUUSD")
            tick = fetch_live_tick(sym)
            price = (tick.get("bid", 0) + tick.get("ask", 0)) / 2 if tick else 0
            spread = ExternalDataFetcher(cfg).fetch_gc_spot_spread(price)
            feeds.append({
                "id": "gc_spread",
                "title": "فرق GC الآجل/سبوت",
                "status": "ok" if spread is not None else "warn",
                "detail": f"{spread:.2f}" if spread is not None else "غير متاح",
                "value": spread,
            })
        except Exception as e:  # noqa: BLE001
            feeds.append({"id": "gc_spread", "title": "فرق GC", "status": "warn", "detail": str(e)[:80]})

        try:
            from src.economic_calendar import EconomicCalendar
            cal = EconomicCalendar()
            events = cal.get_todays_events()
            nxt = cal.next_event_countdown()
            feeds.append({
                "id": "calendar",
                "title": "التقويم الاقتصادي",
                "status": "ok" if events else "warn",
                "detail": (
                    f"{len(events)} حدث اليوم — التالي: {nxt.get('title', '—')[:40]}"
                    if events
                    else "لا أحداث أو فشل الجلب (429)"
                ),
                "next": nxt,
            })
        except Exception as e:  # noqa: BLE001
            feeds.append({"id": "calendar", "title": "التقويم الاقتصادي", "status": "err", "detail": str(e)[:100]})

        try:
            from src.news_fetcher import NewsFetcher
            sources = NewsFetcher().get_sources_status()
            for src in sources:
                feeds.append({
                    "id": src["id"],
                    "title": src["name"],
                    "status": "ok" if src.get("connected") else "err",
                    "detail": src.get("error") or src.get("domain", ""),
                    "category": src.get("category"),
                })
        except Exception as e:  # noqa: BLE001
            feeds.append({"id": "news_sources", "title": "مصادر الأخبار", "status": "err", "detail": str(e)[:100]})
    else:
        feeds = _external_feeds_cached(cfg)

    sections["external_feeds"] = {"feeds": feeds, "probed": probe}

    # ─── جودة ML و Backtest ───
    ml_info: dict[str, Any] = {"models": [], "backtests": {"llm": 0, "ml": 0, "latest": None}}
    try:
        from src.ml_predictor import MLPredictorEngine
        ml_info.update(MLPredictorEngine.get(cfg).get_status())
    except Exception as e:  # noqa: BLE001
        ml_info["error"] = str(e)

    results_dir = ROOT / "data" / "backtest_results"
    if results_dir.exists():
        llm_files = sorted(results_dir.glob("backtest_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        ml_files = sorted(results_dir.glob("ml_backtest_*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
        ml_info["backtests"]["llm"] = len(llm_files)
        ml_info["backtests"]["ml"] = len(ml_files)
        latest = (ml_files or llm_files)
        if latest:
            try:
                with open(latest[0], "r", encoding="utf-8") as f:
                    data = json.load(f)
                ml_info["backtests"]["latest"] = {
                    "file": latest[0].name,
                    "type": "ml" if latest[0].name.startswith("ml_") else "llm",
                    "win_rate": data.get("win_rate") or data.get("metrics", {}).get("win_rate"),
                    "total_trades": data.get("total_trades") or data.get("metrics", {}).get("total_trades"),
                    "profit_factor": data.get("profit_factor") or data.get("metrics", {}).get("profit_factor"),
                }
            except (json.JSONDecodeError, OSError):
                pass
    sections["ml_quality"] = ml_info

    # ─── البوت والإشعارات ───
    bot_st = _trading_bot.get_status()
    notif = cfg.get("notifications", {})
    tg_token = bool(str(notif.get("telegram_token", "")).strip())
    tg_chat = bool(str(notif.get("telegram_chat_id", "")).strip())
    sections["trading_bot"] = {
        "running": _trading_bot.is_running(),
        "mode": bot_st.get("mode"),
        "cycles": bot_st.get("cycles", 0),
        "last_signal": bot_st.get("last_signal"),
        "last_error": bot_st.get("last_error"),
        "dry_run": bot_st.get("dry_run", True),
    }
    sections["notifications"] = {
        "enabled": bool(notif.get("enabled")),
        "telegram_configured": tg_token and tg_chat,
        "telegram_ready": bool(notif.get("enabled")) and tg_token and tg_chat,
        "email_enabled": bool(notif.get("email_enabled")),
        "sound_enabled": bool(notif.get("sound_enabled", True)),
        "detail": (
            "Telegram جاهز"
            if tg_token and tg_chat and notif.get("enabled")
            else "فعّل الإشعارات وأدخل Token + Chat ID من تبويب المتابعة"
        ),
    }

    # ─── سجل العمليات ───
    try:
        from src.ops_log import get_ops_log
        ops = get_ops_log().get_stats()
        sections["ops_log"] = ops
    except Exception as e:  # noqa: BLE001
        sections["ops_log"] = {"error": str(e)}

    # ─── حزمة السياق (LLM + أخبار + تحليل) ───
    news_st = _news_job.get_status()
    analysis_st = _analysis_job.get_status()
    model_path = cfg.get("model", {}).get("path", "")
    full_model = ROOT / model_path if model_path and not os.path.isabs(model_path) else Path(model_path or "")
    sections["context"] = {
        "llm": {
            "file_exists": full_model.exists(),
            "loaded": _state["model_loaded"],
            "path": str(full_model.name) if full_model else "",
        },
        "news": {
            "scheduler_active": news_st.get("scheduler_active") or news_st.get("running"),
            "last_direction": _latest_news_direction(),
            "last_run": news_st.get("last_run_at") or news_st.get("last_analysis_at"),
        },
        "analysis": {
            "running": analysis_st.get("running"),
            "last_signal": (analysis_st.get("signal") or {}).get("signal"),
            "has_external": bool(analysis_st.get("external_data")),
            "has_mtf": bool(analysis_st.get("mtf_data")),
        },
        "model_context_limit": cfg.get("model", {}).get("n_ctx", 2048),
    }

    warn_count = sum(1 for f in feeds if f.get("status") in ("warn", "err"))
    return {
        "sections": sections,
        "updated_at": datetime.now().isoformat(),
        "probed": probe,
        "alerts": warn_count,
    }


def _factor_contributions(logic: list) -> list:
    """تحويل منطق القرار إلى نسب مساهمة لكل عامل (تطبيع الأوزان المطلقة)."""
    if not logic:
        return []
    items = []
    total = 0.0
    for rule in logic:
        w = rule.get("weight")
        try:
            w = abs(float(w)) if w is not None else 0.0
        except (TypeError, ValueError):
            w = 0.0
        if w > 0:
            items.append({"factor": rule.get("rule", ""), "weight": w,
                          "detail": str(rule.get("value", ""))[:120]})
            total += w
    if total <= 0:
        return [{"factor": r.get("rule", ""), "contribution_pct": round(100 / len(logic), 1),
                 "detail": str(r.get("value", ""))[:120]} for r in logic]
    for it in items:
        it["contribution_pct"] = round(it.pop("weight") / total * 100, 1)
    items.sort(key=lambda d: d["contribution_pct"], reverse=True)
    return items


def _latest_news_direction() -> Optional[dict]:
    """آخر اتجاه إخباري متوقّع من سجلّ تحليل الأخبار."""
    try:
        path = ROOT / "data" / "last_news_analysis.json"
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return {
            "direction": data.get("direction"),
            "label": data.get("direction_label"),
            "confidence": data.get("confidence"),
            "horizon_hours": data.get("horizon_hours"),
            "summary": str(data.get("summary", ""))[:160],
        }
    except Exception:  # noqa: BLE001
        return None


class _SafeJSONProvider(DefaultJSONProvider):
    """يمنع NaN/Inf في الاستجابات — JSON صالح لـ JavaScript."""

    def dumps(self, obj, **kwargs):
        kwargs.setdefault("allow_nan", False)
        return super().dumps(json_safe(obj), **kwargs)


def create_app(config_path: str = "config.yaml") -> Flask:
    """إنشاء تطبيق Flask."""
    _state["config_path"] = config_path
    _state["config"] = _load_config(config_path)

    try:
        from src.decision.zcte_bootstrap import bootstrap_zcte
        _state["config"] = bootstrap_zcte(_state["config"])
    except Exception as e:  # noqa: BLE001
        logger.debug(f"ZCTE bootstrap: {e}")

    from src.credentials import migrate_mt5_password_to_keyring
    from src.dashboard_auth import (
        auth_status,
        change_password,
        check_request_auth,
        ensure_dashboard_user,
        get_flask_secret_key,
        is_authenticated,
        login_user,
        logout_user,
        verify_login,
    )

    migrate_mt5_password_to_keyring(_state["config"], config_path)
    temp_pwd = ensure_dashboard_user(_state["config"])
    if temp_pwd:
        logger.warning(f"كلمة مرور لوحة التحكم المؤقتة: {temp_pwd}")

    _sync_live_feed()
    _auto_connect_mt5()
    _start_news_scheduler()
    _start_self_learning_scheduler()
    _start_continuous_reanalysis()
    _start_ml_retrain_scheduler()
    _start_vision_backtest_scheduler()
    _warm_llm_on_startup()

    try:
        from src.ops_log import get_ops_log
        stats = get_ops_log().get_stats()
        if stats.get("messages", 0) > 2500:
            removed = get_ops_log().trim(keep_messages=2000).get("removed", 0)
            if removed:
                logger.info(f"أُزيل {removed} رسالة قديمة من سجل العمليات عند التشغيل")
    except Exception as e:  # noqa: BLE001
        logger.debug(f"ops trim startup: {e}")

    app = Flask(
        __name__,
        template_folder=str(ROOT / "templates"),
        static_folder=str(ROOT / "static"),
    )
    app.json = _SafeJSONProvider(app)
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.secret_key = get_flask_secret_key(_state["config"])
    app.config["PERMANENT_SESSION_LIFETIME"] = 86400

    @app.before_request
    def _require_dashboard_auth():
        if request.path == "/api/auth/logout":
            request._tr_semaphore_acquired = False  # type: ignore[attr-defined]
        else:
            acquired = _request_semaphore.acquire(timeout=25)
            if not acquired:
                if request.path.startswith("/api/"):
                    return jsonify({"error": "الخادم مشغول — حاول بعد لحظات", "busy": True}), 503
                return (
                    "<h1>الخادم مشغول</h1><p>حاول تحديث الصفحة بعد لحظات.</p>",
                    503,
                    {"Content-Type": "text/html; charset=utf-8"},
                )
            request._tr_semaphore_acquired = True  # type: ignore[attr-defined]
        if not check_request_auth(request, _state["config"]):
            if request.path.startswith("/api/"):
                return jsonify({"error": "غير مصرح — سجّل الدخول", "auth_required": True}), 401
            return redirect(url_for("login_page", next=request.path))

    @app.after_request
    def _release_request_slot(response):
        if getattr(request, "_tr_semaphore_acquired", False):
            _request_semaphore.release()
            request._tr_semaphore_acquired = False  # type: ignore[attr-defined]
        return response

    @app.teardown_request
    def _release_request_slot_on_error(exc):
        if getattr(request, "_tr_semaphore_acquired", False):
            _request_semaphore.release()
            request._tr_semaphore_acquired = False  # type: ignore[attr-defined]

    @app.route("/login")
    def login_page():
        if request.args.get("logged_out"):
            return render_template("login.html")
        if session.get("authenticated") and is_authenticated(_state["config"]):
            return redirect(request.args.get("next") or "/")
        return render_template("login.html")

    @app.route("/api/auth/status")
    def api_auth_status():
        return jsonify(auth_status(_state["config"]))

    @app.route("/api/auth/login", methods=["POST"])
    def api_auth_login():
        body = request.get_json(silent=True) or {}
        username = str(body.get("username", "")).strip()
        password = str(body.get("password", ""))
        if not verify_login(username, password):
            return jsonify({"success": False, "error": "اسم المستخدم أو كلمة المرور غير صحيحة"}), 401
        login_user(username, _state["config"])
        return jsonify({"success": True, "username": username})

    @app.route("/api/auth/logout", methods=["POST"])
    def api_auth_logout():
        _shutdown_all_services()
        logout_user()
        return jsonify({"success": True})

    @app.route("/api/auth/change-password", methods=["POST"])
    def api_auth_change_password():
        if not check_request_auth(request, _state["config"]):
            return jsonify({"error": "غير مصرح"}), 401
        body = request.get_json(silent=True) or {}
        ok, msg = change_password(
            str(body.get("current_password", "")),
            str(body.get("new_password", "")),
        )
        if ok:
            return jsonify({"success": True, "message": msg})
        return jsonify({"success": False, "error": msg}), 400

    # ─── الصفحة الرئيسية ─────────────────────────────────
    @app.route("/")
    def index():
        return render_template("dashboard.html")

    # ─── API: حالة النظام ────────────────────────────────
    @app.route("/api/status")
    def api_status():
        cfg = _state["config"]
        model_path = cfg.get("model", {}).get("path", "")
        full_model = ROOT / model_path if model_path and not os.path.isabs(model_path) else Path(model_path or "")

        mt5_ok, mt5_err = _ensure_mt5() if request.args.get("connect") else (False, "")

        account = None
        if _state["mt5_connected"]:
            try:
                from src.data_fetcher import get_account_info
                account = get_account_info()
            except Exception as e:
                mt5_err = str(e)
                _state["mt5_connected"] = False

        bot = _trading_bot.get_status()
        bt_job = _backtest_hub.combined_status(cfg)

        from src.dashboard_auth import auth_status as dash_auth_status

        return jsonify({
            "mt5_connected":  _state["mt5_connected"],
            "mt5_error":      mt5_err,
            "model_loaded":   _state["model_loaded"],
            "model_exists":   full_model.exists() if str(full_model) else False,
            "model_path":     str(full_model),
            "symbol":         cfg.get("trading", {}).get("symbol", "XAUUSD"),
            "timeframe":      cfg.get("trading", {}).get("timeframe", "H1"),
            "version":        "1.0.0",
            "account":        account,
            "server_time":    datetime.now().isoformat(),
            "trading_bot":    bot,
            "backtest_job":   bt_job,
            "auth":           dash_auth_status(_state["config"]),
            "keyring_enabled": cfg.get("security", {}).get("use_keyring", True),
            "runtime_services": _get_runtime_services(),
        })

    # ─── API: تحديث حي (خيوط خلفية منفصلة) ───────────────
    @app.route("/api/live/account")
    def api_live_account():
        return jsonify(get_live_feed().get_account_snapshot())

    @app.route("/api/live/chart")
    def api_live_chart():
        tf = request.args.get("timeframe")
        return jsonify(get_live_feed().get_chart_snapshot(timeframe=tf))

    # ─── API: الإعدادات ──────────────────────────────────
    @app.route("/api/config")
    def api_config():
        from src.credentials import sanitize_config_for_save
        return jsonify(sanitize_config_for_save(_state["config"]))

    @app.route("/api/config", methods=["POST"])
    def api_config_save():
        body = request.get_json(silent=True)
        if not body or not isinstance(body, dict):
            return jsonify({"success": False, "message": "بيانات غير صالحة"}), 400
        _state["config"] = body
        ok, err = _save_config()
        if not ok:
            return jsonify({"success": False, "message": err}), 500
        _disconnect_mt5()
        return jsonify({"success": True, "message": "تم حفظ الإعدادات"})

    # ─── API: إعدادات MT5 ────────────────────────────────
    @app.route("/api/mt5/settings", methods=["GET"])
    def api_mt5_settings_get():
        mt5_cfg = _state["config"].get("mt5", {})
        trading = _state["config"].get("trading", {})
        return jsonify({
            "login":          mt5_cfg.get("login", 0) or "",
            "server":         mt5_cfg.get("server", ""),
            "password_saved": _has_mt5_password(),
            "symbol":         trading.get("symbol", "XAUUSD"),
            "timeframe":      trading.get("timeframe", "H1"),
        })

    @app.route("/api/mt5/settings", methods=["POST"])
    def api_mt5_settings_save():
        body = request.get_json(silent=True) or {}
        try:
            login = int(body.get("login") or 0)
        except (TypeError, ValueError):
            return jsonify({"success": False, "message": "رقم الحساب غير صالح"}), 400

        server = str(body.get("server", "")).strip()
        password = str(body.get("password", ""))
        cfg = _state["config"]
        trading_cfg = cfg.get("trading", {})
        symbol = _normalize_symbol(body.get("symbol", ""))
        timeframe = str(body.get("timeframe", trading_cfg.get("timeframe", "H1"))).strip().upper()

        from src.data_fetcher import TIMEFRAME_MAP
        if timeframe not in TIMEFRAME_MAP:
            return jsonify({
                "success": False,
                "message": f"إطار زمني غير مدعوم: {timeframe}. الخيارات: {', '.join(TIMEFRAME_MAP)}",
            }), 400

        if login and not server:
            return jsonify({"success": False, "message": "اسم السيرفر مطلوب"}), 400
        if not symbol:
            return jsonify({"success": False, "message": "رمز التداول مطلوب"}), 400

        cfg = _state["config"]
        mt5_cfg = cfg.setdefault("mt5", {})
        trading_cfg = cfg.setdefault("trading", {})
        mt5_cfg["login"] = login
        mt5_cfg["server"] = server
        trading_cfg["symbol"] = symbol
        trading_cfg["timeframe"] = timeframe
        if password:
            use_kr = _state["config"].get("security", {}).get("use_keyring", True)
            if use_kr:
                from src.credentials import set_mt5_password
                set_mt5_password(password)
                mt5_cfg["password"] = ""
            else:
                mt5_cfg["password"] = password
        elif not _has_mt5_password():
            return jsonify({"success": False, "message": "كلمة المرور مطلوبة"}), 400

        ok, err = _save_config()
        if not ok:
            return jsonify({"success": False, "message": f"فشل الحفظ: {err}"}), 500

        _disconnect_mt5()
        connect_msg = ""
        if mt5_cfg.get("auto_connect", True):
            connected, connect_err = _ensure_mt5()
            connect_msg = " — تم الاتصال تلقائياً" if connected else f" — فشل الاتصال: {connect_err or 'غير معروف'}"
        return jsonify({
            "success": True,
            "message": f"تم حفظ الإعدادات — الرمز: {symbol} | الإطار: {timeframe}{connect_msg}",
            "symbol": symbol,
            "timeframe": timeframe,
            "mt5_connected": _state["mt5_connected"],
        })

    @app.route("/api/mt5/test", methods=["POST"])
    def api_mt5_test():
        body = request.get_json(silent=True) or {}
        try:
            login = int(body.get("login") or 0)
        except (TypeError, ValueError):
            return jsonify({"success": False, "message": "رقم الحساب غير صالح"}), 400

        server = str(body.get("server", "")).strip()
        password = str(body.get("password", ""))

        if not login:
            return jsonify({"success": False, "message": "رقم الحساب مطلوب"}), 400
        if not server:
            return jsonify({"success": False, "message": "اسم السيرفر مطلوب"}), 400

        if not password:
            password = _get_mt5_password()
        if not password:
            return jsonify({"success": False, "message": "كلمة المرور مطلوبة"}), 400

        ok, msg, account = _connect_mt5_with_credentials(login, password, server)
        if not ok:
            return jsonify({"success": False, "message": msg}), 503

        symbol = _normalize_symbol(
            body.get("symbol") or _state["config"].get("trading", {}).get("symbol", "XAUUSD")
        )
        sym_ok, sym_msg = _validate_mt5_symbol(symbol)
        if sym_ok:
            trading_cfg = _state["config"].setdefault("trading", {})
            trading_cfg["symbol"] = sym_msg
            _save_config()
            sym_note = f" | الرمز: {sym_msg} ✓"
        else:
            sym_note = f" | تحذير الرمز: {sym_msg}"

        return jsonify({
            "success": True,
            "message": msg + sym_note,
            "account": account,
            "symbol": symbol,
            "symbol_valid": sym_ok,
            "symbol_message": sym_msg,
        })

    # ─── API: بيانات السوق ───────────────────────────────
    @app.route("/api/market")
    def api_market():
        global _chart_overlays
        ok, err = _ensure_mt5()
        if not ok:
            return jsonify({"error": err or "MT5 غير متصل"}), 503

        from src.data_fetcher import fetch_historical_data, fetch_live_tick, validate_data_quality, bars_for_days
        from src.indicators import add_technical_indicators, get_market_condition, get_market_session, enrich_advanced_indicators, row_scalar, dedupe_columns
        from src.market_intelligence import build_indicator_panel
        from src.economic_calendar import EconomicCalendar

        cfg     = _state["config"]
        trading = cfg.get("trading", {})
        symbol  = request.args.get("symbol", trading.get("symbol", "XAUUSD"))
        tf      = request.args.get("timeframe", trading.get("timeframe", "H1"))
        chart_bars = int(request.args.get("bars", bars_for_days(tf, 1)))
        fetch_bars = max(chart_bars, 200)

        try:
            df = fetch_historical_data(symbol, tf, bars=fetch_bars)
            quality_ok = validate_data_quality(df, min_bars=50)
            df = dedupe_columns(enrich_advanced_indicators(add_technical_indicators(df)))
            row = df.iloc[-1]
            tick = fetch_live_tick(symbol)

            indicator_cols = [
                "EMA_9", "EMA_21", "EMA_50", "SMA_200", "RSI",
                "MACD", "MACD_Signal", "MACD_Hist", "ATR",
                "BB_Upper", "BB_Lower", "BB_Pos", "BB_Width",
                "Stoch_K", "Stoch_D", "Volume_Ratio", "Trend",
                "Support", "Resistance", "ADX", "CCI", "MFI",
                "OBV", "Momentum", "Volatility", "Liquidity_Flow", "Trend_Strength",
            ]
            indicators = {col: round(row_scalar(row, col), 4) for col in indicator_cols if col in row.index}
            indicator_panel = build_indicator_panel(row, df)

            chart_cols = [
                "open", "high", "low", "close", "tick_volume",
                "EMA_9", "EMA_21", "EMA_50", "BB_Upper", "BB_Lower",
                "RSI", "MACD_Hist",
            ]
            chart_df = df[[c for c in chart_cols if c in df.columns]].tail(chart_bars)

            chart_overlays_all, market_levels, analysis_overlays = _merge_market_chart_overlays(
                df, _analysis_chart_overlays(),
            )
            _chart_overlays = analysis_overlays

            return jsonify({
                "symbol":           symbol,
                "timeframe":        tf,
                "session":          get_market_session(),
                "next_event":       EconomicCalendar().next_event_countdown(),
                "data_quality_ok":  quality_ok,
                "market_condition": get_market_condition(df),
                "candle_count":     len(df),
                "latest": {
                    "datetime": str(df.index[-1]),
                    "open":     float(row["open"]),
                    "high":     float(row["high"]),
                    "low":      float(row["low"]),
                    "close":    float(row["close"]),
                    "volume":   int(row["tick_volume"]),
                },
                "tick":     tick,
                "indicators": indicators,
                "indicator_panel": indicator_panel,
                "candles":  _df_to_records(chart_df, limit=chart_bars),
                "overlays": chart_overlays_all,
                "market_levels": market_levels,
                "analysis_overlays": analysis_overlays,
                "table":    _df_to_records(df[["open","high","low","close","tick_volume","RSI","ATR"]].tail(30), 30),
            })
        except Exception as e:
            logger.error(f"خطأ في جلب بيانات السوق: {e}")
            return jsonify({"error": str(e)}), 500

    # ─── API: تحليل LLM (مسار متقدم) ─────────────────────
    @app.route("/api/analyze/start", methods=["POST"])
    def api_analyze_start():
        global _chart_overlays
        body = request.get_json(silent=True) or {}
        mode = body.get("mode", "parallel")
        if mode == "full":
            mode = "parallel"
        if _analysis_job.is_running():
            return jsonify({"success": False, "message": "تحليل قيد التشغيل"}), 409
        ok, msg = _start_analysis_job(mode=mode)
        if ok:
            return jsonify({"success": True, "message": msg, "mode": mode})
        return jsonify({"success": False, "message": msg}), 400

    @app.route("/api/analyze/status")
    def api_analyze_status():
        global _chart_overlays
        st = _analysis_job.get_status()
        if st.get("chart_overlays"):
            _chart_overlays = st["chart_overlays"]
        return jsonify(st)

    @app.route("/api/analyze/stream")
    def api_analyze_stream():
        """بث حالة التحليل عبر Server-Sent Events — بديل أخف من WebSocket."""
        import json
        import time
        from flask import Response

        def generate():
            last_hash = ""
            idle_ticks = 0
            for _ in range(2400):  # ~6 دقائق عند 0.15s للتيك النشط
                st = _analysis_job.get_status()
                payload = json.dumps(st, ensure_ascii=False, default=str)
                # تجاهل heartbeat_ts في المقارنة — يمنع وميض الواجهة دون تغيير بيانات
                st_stable = {k: v for k, v in st.items() if k != "heartbeat_ts"}
                stable_payload = json.dumps(st_stable, ensure_ascii=False, default=str)
                if stable_payload != last_hash:
                    yield f"data: {payload}\n\n"
                    last_hash = stable_payload
                    idle_ticks = 0
                else:
                    idle_ticks += 1
                    busy = st.get("running") or st.get("explanation_loading")
                    if busy:
                        yield ": keepalive\n\n"

                busy = st.get("running") or st.get("explanation_loading")
                if not busy:
                    if idle_ticks >= 2:
                        break
                time.sleep(0.15 if busy else 0.45)

        return Response(
            generate(),
            mimetype="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
                "Connection": "keep-alive",
            },
        )

    @app.route("/api/intelligence/status")
    def api_intelligence_status():
        """حالة محرك ATIE وقاعدة المعرفة التكيفية."""
        try:
            from src.adaptive_knowledge import AdaptiveKnowledgeStore
            from src.atie_runner import check_atie_trading_allowed
            ie = _state["config"].get("intelligence_engine", {})
            ak = AdaptiveKnowledgeStore(config=ie.get("knowledge", {}))
            allowed, pause_reason = check_atie_trading_allowed(_state["config"])
            st = _analysis_job.get_status()
            return jsonify({
                "enabled": ie.get("enabled", True),
                "auto_trade": ie.get("auto_trade", False),
                "trading_allowed": allowed,
                "pause_reason": pause_reason if not allowed else "",
                "knowledge": ak.get_status(),
                "calibration": ak.get_calibration_status(),
                "last_atie_report": st.get("atie_report"),
                "last_trade_result": st.get("trade_result"),
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/intelligence/knowledge")
    def api_intelligence_knowledge():
        """قائمة الأنماط والقواعد من المعرفة التكيفية."""
        try:
            from src.adaptive_knowledge import AdaptiveKnowledgeStore
            ie = _state["config"].get("intelligence_engine", {})
            ak = AdaptiveKnowledgeStore(config=ie.get("knowledge", {}))
            return jsonify({
                "patterns": ak.get_all_patterns(limit=30),
                "rules": ak._data.get("learned_rules", [])[:20],
                "statistical_relations": ak._data.get("statistical_relations", [])[:15],
                "behavioral_relations": ak._data.get("behavioral_relations", [])[:15],
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/zcte/status")
    def api_zcte_status():
        """حالة ZCTE — Reliability + Shadow + Wait."""
        try:
            from src.decision.reliability_engine import get_reliability_report
            from src.decision.shadow_mode import get_shadow_stats
            from src.decision.zcte_wait import load_wait_state
            from src.decision.zcte_walk_forward import analyze_walk_forward_windows
            zcte = _state["config"].get("zcte", {})
            st = _analysis_job.get_status()
            recent_trades = []
            try:
                from src.trade_memory import TradeMemoryEngine
                recent_trades = TradeMemoryEngine().get_recent_trades(80)
            except Exception:  # noqa: BLE001
                pass
            return jsonify({
                "enabled": zcte.get("enabled", False),
                "auto_trade": _state["config"].get("intelligence_engine", {}).get("auto_trade", False),
                "shadow_mode": zcte.get("shadow_mode", False),
                "reliability": get_reliability_report(),
                "shadow": get_shadow_stats(),
                "wait_state": load_wait_state(),
                "walk_forward": analyze_walk_forward_windows(recent_trades),
                "base_weights": zcte.get("base_weights", {}),
                "last_brief": st.get("zcte_decision_brief") or (st.get("signal") or {}).get("zcte_decision_brief"),
                "last_signal": {
                    "signal": (st.get("signal") or {}).get("signal"),
                    "decision_score": (st.get("signal") or {}).get("decision_score"),
                    "execution_mode": (st.get("signal") or {}).get("execution_mode"),
                    "conflict_index": (st.get("signal") or {}).get("conflict_index"),
                },
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/zcte/reliability")
    def api_zcte_reliability():
        try:
            from src.decision.reliability_engine import get_reliability_report
            return jsonify(get_reliability_report())
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/zcte/experts")
    def api_zcte_experts():
        """قائمة خبراء ZCTE المسجّلين + plugins."""
        try:
            from src.decision.expert_registry import list_experts
            from src.decision.zcte_plugins import list_plugin_specs
            return jsonify({
                "experts": list_experts(),
                "plugins": list_plugin_specs(_state["config"]),
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/learning/status")
    def api_learning_status():
        """حالة محرّك التعلّم الذاتي ودقّته التاريخية."""
        try:
            from src.self_learning import get_self_learning_engine
            return jsonify(get_self_learning_engine(_state["config"]).get_status())
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": str(e)}), 500

    @app.route("/api/learning/review", methods=["POST"])
    def api_learning_review():
        """تشغيل دورة مراجعة/تعلّم ذاتي يدوياً."""
        try:
            from src.self_learning import get_self_learning_engine
            return jsonify(get_self_learning_engine(_state["config"]).review())
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": str(e)}), 500

    @app.route("/api/vision/status")
    def api_vision_status():
        """حالة محرك الرؤية الحاسوبية للشارت."""
        try:
            from src.chart_vision_engine import ChartVisionEngine
            from src.vision_backtester import VisionBacktester, compute_calibration_from_history
            from src.vision_cnn_trainer import VisionCNNTrainer
            from src.vision_feedback import compute_vision_feedback
            from src.vision_rl_bridge import compute_rl_vision_hint, get_vision_rl_metrics
            from src.vision_scheduler import get_vision_scheduler
            cfg = _state["config"]
            vc = cfg.get("chart_vision_engine", {})
            st = _analysis_job.get_status()
            engine = ChartVisionEngine.get(cfg)
            vision_raw = st.get("vision_signal") or engine.get_last_result()
            vision = engine.apply_confidence_decay(vision_raw) if vision_raw else None
            hist = engine.get_history(20)
            bt = VisionBacktester.get_last()
            sched = get_vision_scheduler()
            return jsonify({
                **engine.get_status(),
                "config": {
                    "timeframe": vc.get("timeframe", "M5"),
                    "mt5_direct_only": vc.get("mt5_direct_only", True),
                    "refresh_interval_sec": vc.get("refresh_interval_sec", 60),
                    "min_confidence": vc.get("min_confidence", 0.52),
                    "override_threshold": vc.get("override_threshold", 0.72),
                    "contrarian_min_score": vc.get("contrarian_min_score", 0.58),
                    "allow_contrarian_override": vc.get("allow_contrarian_override", True),
                    "block_override_on_anomaly": vc.get("block_override_on_anomaly", True),
                    "confidence_decay_tau_sec": vc.get("confidence_decay_tau_sec", 120),
                    "render_bars": vc.get("render_bars", 120),
                    "save_snapshots": vc.get("save_snapshots", False),
                    "use_rendered_image": vc.get("use_rendered_image", False),
                    "use_cnn": vc.get("use_cnn", False),
                    "mtf_enabled": vc.get("mtf_enabled", True),
                    "mtf_timeframes": vc.get("mtf_timeframes", ["M15", "H1", "H4", "D1", "W1"]),
                    "calibration_mode": vc.get("calibration_mode", "auto"),
                    "auto_apply_feedback": vc.get("auto_apply_feedback", False),
                },
                "last_analysis_vision": vision,
                "history": hist,
                "backtest": bt,
                "calibration": vision.get("calibration") if vision else compute_calibration_from_history(hist),
                "feedback": vision.get("feedback") if vision else compute_vision_feedback(bt, cfg),
                "rl_hint": compute_rl_vision_hint(bt, cfg),
                "rl_metrics": get_vision_rl_metrics(),
                "scheduler": sched.get_status() if sched else {"enabled": False},
                "cnn_train": VisionCNNTrainer.get_meta(cfg),
                "cnn_experiments": VisionCNNTrainer.list_experiments(cfg, limit=20),
                "fused_signal": st.get("signal"),
                "fusion": st.get("fusion"),
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/cnn/status")
    def api_cnn_status():
        """رؤية موحَّدة لكل شبكات CNN في النظام (Phase 4 — CNN Dashboard).

        يجمع شبكتين مستقلّتين:
          • Chart-Vision CNN: صورة شموع 2D → BUY/SELL/HOLD (داخل محرك الرؤية).
          • ML Deep CNN (Conv1d): تسلسل 20 شمعة × 76 ميزة → تصويت داخل ML ensemble.
        يعرض التنبؤ الحي، الاحتمالات، زمن الاستدلال، الوزن في القرار، والاتفاق/الاختلاف.
        """
        import time as _t
        cfg = _state["config"]
        out: dict = {"generated_at": datetime.now().isoformat()}

        # ── 1) Chart-Vision CNN ────────────────────────────────
        vision_cnn: dict = {"name": "Chart-Vision CNN", "kind": "image_conv2d"}
        try:
            from src.vision_cnn_trainer import VisionCNNTrainer
            from src.chart_vision_engine import ChartVisionEngine
            vc = cfg.get("chart_vision_engine", {})
            vision_cnn["enabled"] = bool(vc.get("use_cnn", False))
            vision_cnn["requires"] = "use_cnn=true + use_rendered_image"
            meta = VisionCNNTrainer.get_meta(cfg) or {}
            vision_cnn["model"] = {
                "trained_at": meta.get("trained_at"),
                "val_accuracy": meta.get("val_accuracy"),
                "train_accuracy": meta.get("train_accuracy"),
                "per_class_accuracy": meta.get("per_class_accuracy"),
                "confusion_matrix": meta.get("confusion_matrix"),
                "samples": meta.get("samples"),
                "epochs": meta.get("epochs"),
                "pytorch_available": meta.get("pytorch_available"),
            }
            engine = ChartVisionEngine.get(cfg)
            last = engine.get_last_result() or {}
            vision_cnn["last_prediction"] = last.get("cnn")  # None عند use_cnn=false
            vision_cnn["blended_vision_signal"] = {
                "signal": last.get("signal"),
                "confidence": last.get("confidence"),
                "decision_mode": last.get("decision_mode"),
                "method": last.get("method"),
            }
            vision_cnn["decision_weight"] = (
                cfg.get("decision_engine", {}).get("weights", {}).get("vision")
                or cfg.get("zcte", {}).get("base_weights", {}).get("vision")
            )
            if not vision_cnn["enabled"]:
                vision_cnn["note"] = (
                    "CNN صور الشارت معطّل (use_cnn=false): الاستدلال لا يُنفَّذ والأوزان "
                    "المدرَّبة لا تُحمَّل — إشارة الرؤية تأتي من إرشاديات CV فقط."
                )
        except Exception as e:  # noqa: BLE001
            vision_cnn["error"] = str(e)
        out["vision_cnn"] = vision_cnn

        # ── 2) ML Deep CNN (Conv1d) ────────────────────────────
        ml_cnn: dict = {"name": "ML Deep CNN", "kind": "sequence_conv1d"}
        try:
            ml_cfg = cfg.get("ml_engine", {})
            deep_models = ml_cfg.get("deep_models", [])
            ml_cnn["enabled"] = "cnn" in deep_models
            model_dir = Path(ml_cfg.get("model_dir", "./data/ml_models"))
            cnn_meta_path = model_dir / "cnn.json"
            if cnn_meta_path.exists():
                import json as _json
                ml_cnn["model"] = _json.loads(cnn_meta_path.read_text(encoding="utf-8"))
            train_meta_path = model_dir / "training_meta.json"
            if train_meta_path.exists():
                import json as _json
                tm = _json.loads(train_meta_path.read_text(encoding="utf-8"))
                ml_cnn["training_meta"] = {
                    "trained_at": tm.get("trained_at"),
                    "deep_metrics": (tm.get("deep_metrics") or {}).get("cnn"),
                }
            ml_cnn["ensemble_mode"] = ml_cfg.get("ensemble_mode", "majority_vote")
            ml_cnn["decision_weight"] = (
                cfg.get("decision_engine", {}).get("weights", {}).get("ml")
                or cfg.get("zcte", {}).get("base_weights", {}).get("ml")
            )

            # تنبؤ حي (إن كان MT5 متصلاً) لاستخراج تصويت الـ CNN الفعلي
            ok, _err = _ensure_mt5()
            if ok:
                from src.indicators import get_closed_candle_row, prepare_live_market_frame
                from src.ml_predictor import MLPredictorEngine
                from src.ml_features import apply_ml_feature_pipeline
                symbol = cfg.get("trading", {}).get("symbol", "XAUUSD")
                tf = cfg.get("trading", {}).get("timeframe", "H1")
                df = prepare_live_market_frame(symbol, tf)
                df = apply_ml_feature_pipeline(df, config=cfg, symbol=symbol, timeframe=tf)
                row = get_closed_candle_row(df)
                eng = MLPredictorEngine.get(cfg)
                eng.load_models()
                _t0 = _t.perf_counter()
                pred = eng.predict(row, df)
                inference_ms = round((_t.perf_counter() - _t0) * 1000, 1)
                votes = pred.get("votes", [])
                cnn_vote = next((v for v in votes if v.get("model") == "cnn"), None)
                ml_cnn["live_inference_ms"] = inference_ms
                ml_cnn["last_prediction"] = cnn_vote
                ml_cnn["ensemble_signal"] = {
                    "signal": pred.get("signal"),
                    "confidence": pred.get("confidence"),
                    "models_count": pred.get("models_count"),
                }
                ml_cnn["all_votes"] = votes
                if cnn_vote:
                    agree = cnn_vote.get("signal") == pred.get("signal")
                    ml_cnn["agreement"] = {
                        "with_ml_ensemble": agree,
                        "cnn_signal": cnn_vote.get("signal"),
                        "ensemble_signal": pred.get("signal"),
                        "outvoted": (not agree),
                    }
            else:
                ml_cnn["live_note"] = _err or "MT5 غير متصل — لا تنبؤ حي"
            if not ml_cnn["enabled"]:
                ml_cnn["note"] = "CNN غير مُدرَج في ml_engine.deep_models."
        except Exception as e:  # noqa: BLE001
            ml_cnn["error"] = str(e)
        out["ml_cnn"] = ml_cnn

        # ── 3) ملخّص التأثير على القرار ─────────────────────────
        zcte_cfg = cfg.get("zcte", {})
        cnn_expert_enabled = (
            zcte_cfg.get("enabled")
            and zcte_cfg.get("experts", {}).get("cnn", {}).get("enabled", True)
        )
        out["summary"] = {
            "vision_cnn_active": vision_cnn.get("enabled", False),
            "ml_cnn_active": ml_cnn.get("enabled", False),
            "decision_path": "ZCTE" if zcte_cfg.get("enabled") else "classic",
            "cnn_expert_enabled": bool(cnn_expert_enabled),
            "cnn_expert_weight": zcte_cfg.get("base_weights", {}).get("cnn"),
            "note": (
                "خبير CNN مستقل مُفعَّل في إجماع ZCTE بوزن أساس خاص وموثوقية ديناميكية — "
                "يجمع صوت ML Deep CNN (Conv1d) و Chart-Vision CNN (عند use_cnn=true). "
                "Chart-Vision CNN لا يزال يحتاج إعادة تدريب (النموذج منحاز BUY 93%)."
            ),
        }
        return jsonify(out)

    @app.route("/api/vision/refresh", methods=["POST"])
    def api_vision_refresh():
        """تحليل بصري مباشر من MT5 — بدون صور أو لقطات."""
        ok, err = _ensure_mt5()
        if not ok:
            return jsonify({"error": err or "MT5 غير متصل"}), 503
        trading = _state["config"].get("trading", {})
        symbol = _normalize_symbol(trading.get("symbol", "XAUUSD"))
        if not symbol:
            return jsonify({"error": "رمز التداول غير مضبوط في الإعدادات"}), 400
        sym_ok, sym_msg = _validate_mt5_symbol(symbol)
        if not sym_ok:
            return jsonify({"error": sym_msg}), 503
        try:
            from src.anomaly_detector import MarketAnomalyDetector
            from src.chart_vision_engine import ChartVisionEngine
            from src.spread_utils import resolve_spread_from_row
            cfg = _state["config"]
            st = _analysis_job.get_status()
            engine = ChartVisionEngine.get(cfg)
            df, row = engine.fetch_mt5_frame(sym_msg)
            spread_pts = resolve_spread_from_row(sym_msg, row)
            anomaly_report = MarketAnomalyDetector(cfg).detect(df, spread_pts, symbol=sym_msg)
            crowd_ctx = {
                "llm_signal": st.get("llm_signal"),
                "atie_report": st.get("atie_report"),
                "mtf_data": st.get("mtf_data"),
                "anomaly_report": anomaly_report,
            }
            result = engine.analyze(
                df, row, symbol=sym_msg, timeframe=engine.timeframe, crowd_context=crowd_ctx,
            )
            with _analysis_job._lock:
                _analysis_job.state["vision_signal"] = result
            if result.get("method") == "error":
                return jsonify(result), 503
            return jsonify(result)
        except Exception as e:
            logger.error(f"vision refresh: {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/vision/settings", methods=["POST"])
    def api_vision_settings():
        """حفظ إعدادات إطار الرؤية الحاسوبية."""
        body = request.get_json(silent=True) or {}
        timeframe = str(body.get("timeframe", "")).strip().upper()
        if not timeframe:
            return jsonify({"success": False, "message": "الإطار الزمني مطلوب"}), 400
        from src.data_fetcher import TIMEFRAME_MAP
        if timeframe not in TIMEFRAME_MAP:
            return jsonify({
                "success": False,
                "message": f"إطار غير مدعوم: {timeframe}",
            }), 400
        cfg = _state["config"]
        vc = cfg.setdefault("chart_vision_engine", {})
        vc["timeframe"] = timeframe
        if "refresh_interval_sec" in body:
            vc["refresh_interval_sec"] = max(15, int(body["refresh_interval_sec"]))
        ok, err = _save_config()
        if not ok:
            return jsonify({"success": False, "message": f"فشل الحفظ: {err}"}), 500
        from src.chart_vision_engine import ChartVisionEngine
        ChartVisionEngine.get(cfg)
        return jsonify({"success": True, "timeframe": timeframe, "config": vc})

    @app.route("/api/vision/snapshot")
    def api_vision_snapshot():
        """عرض لقطة شارت محفوظة (لللوحة فقط — من مجلد vision_snapshots)."""
        from flask import send_file
        name = request.args.get("file", "")
        if not name or ".." in name or "/" in name or "\\" in name:
            return jsonify({"error": "اسم ملف غير صالح"}), 400
        snap_dir = ROOT / "data" / "vision_snapshots"
        path = snap_dir / name
        if not path.is_file():
            return jsonify({"error": "الملف غير موجود"}), 404
        return send_file(path, mimetype="image/png")

    @app.route("/api/vision/backtest", methods=["GET", "POST"])
    def api_vision_backtest():
        """اختبار خلفي لإشارات Chart Vision."""
        from src.vision_backtester import VisionBacktester
        from src.chart_vision_engine import ChartVisionEngine
        cfg = _state["config"]
        if request.method == "GET":
            cached = VisionBacktester.get_last()
            if cached:
                return jsonify(cached)
            return jsonify({"enabled": False, "message": "لم يُشغَّل backtest بعد — POST لتشغيل"})
        ok, err = _ensure_mt5()
        if not ok:
            return jsonify({"error": err or "MT5 غير متصل"}), 503
        try:
            result = VisionBacktester(cfg).run()
            vc = cfg.get("chart_vision_engine", {})
            if result.get("enabled") and vc.get("auto_apply_feedback"):
                from src.vision_feedback import apply_feedback_thresholds
                applied = apply_feedback_thresholds(cfg, result)
                if applied.get("applied"):
                    _save_config()
                    ChartVisionEngine.get(cfg)
                    result["feedback_applied"] = applied
            return jsonify(result)
        except Exception as e:
            logger.error(f"vision backtest: {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/vision/train-cnn", methods=["GET", "POST"])
    def api_vision_train_cnn():
        """تدريب CNN لصور الشارت."""
        from src.vision_cnn_trainer import VisionCNNTrainer
        cfg = _state["config"]
        if request.method == "GET":
            meta = VisionCNNTrainer.get_meta(cfg)
            if meta:
                return jsonify(meta)
            return jsonify({"enabled": False, "message": "لم يُدرَّب CNN بعد — POST للتدريب"})
        ok, err = _ensure_mt5()
        if not ok:
            return jsonify({"error": err or "MT5 غير متصل"}), 503
        try:
            result = VisionCNNTrainer(cfg).train()
            if result.get("enabled"):
                from src.chart_vision_engine import ChartVisionEngine
                engine = ChartVisionEngine.get(cfg)
                engine.reload_cnn_weights()
            return jsonify(result)
        except Exception as e:
            logger.error(f"vision train-cnn: {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/cnn/experiments")
    def api_cnn_experiments():
        """سجل تجارب تدريب Vision CNN."""
        try:
            from src.vision_cnn_trainer import VisionCNNTrainer
            limit = min(int(request.args.get("limit", 20)), 100)
            return jsonify({
                "experiments": VisionCNNTrainer.list_experiments(_state["config"], limit=limit),
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/vision/feedback")
    def api_vision_feedback():
        """توصيات ضبط العتبات من Backtest."""
        from src.vision_backtester import VisionBacktester
        from src.vision_feedback import compute_vision_feedback
        bt = VisionBacktester.get_last()
        return jsonify(compute_vision_feedback(bt, _state["config"]))

    @app.route("/api/vision/feedback/apply", methods=["POST"])
    def api_vision_feedback_apply():
        """تطبيق توصيات min_confidence / override_threshold على config.yaml."""
        from src.vision_backtester import VisionBacktester
        from src.vision_feedback import apply_feedback_thresholds
        from src.chart_vision_engine import ChartVisionEngine

        body = request.get_json(silent=True) or {}
        force = bool(body.get("force", False))
        bt = VisionBacktester.get_last()
        cfg = _state["config"]
        applied = apply_feedback_thresholds(cfg, bt, force=force)
        if not applied.get("applied"):
            return jsonify({"success": False, **applied}), 400
        ok, err = _save_config()
        if not ok:
            return jsonify({"success": False, "message": f"فشل الحفظ: {err}"}), 500
        ChartVisionEngine.get(cfg)
        return jsonify({"success": True, **applied})

    @app.route("/api/vision/scheduler/run", methods=["POST"])
    def api_vision_scheduler_run():
        """تشغيل backtest مجدول فوراً."""
        from src.vision_scheduler import get_vision_scheduler
        sched = get_vision_scheduler()
        if not sched:
            return jsonify({"error": "المُجدوِل غير مفعّل — فعّل backtest_schedule.enabled في config"}), 400
        result = sched.run_now()
        return jsonify(result or {"enabled": False})

    @app.route("/api/ml/status")
    def api_ml_status():
        """حالة محرك ML والنماذج المحمّلة."""
        try:
            from src.ml_predictor import MLPredictorEngine
            from src.ml_scheduler import get_ml_scheduler
            predictor = MLPredictorEngine.get(_state["config"])
            predictor.load_models()
            sched = get_ml_scheduler()
            status = predictor.get_status()
            if sched:
                status["scheduler"] = sched.get_status()
            from src.ml_model_store import load_deploy_status
            from src.ml_experiment_log import list_experiments
            from src.ml_drift_monitor import get_drift_monitor
            from src.ml_hpo import is_optuna_available
            cfg = _state["config"]
            model_dir = Path(cfg.get("ml_engine", {}).get("model_dir", "./data/ml_models"))
            status["deploy_status"] = status.get("deploy_status") or load_deploy_status(model_dir)
            status["experiments"] = list_experiments(model_dir, limit=20)
            status["hpo_available"] = is_optuna_available()
            mon = get_drift_monitor()
            if mon:
                status["drift_monitor"] = mon.get_status()
            return jsonify(status)
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": str(e)}), 500

    @app.route("/api/ml/train", methods=["POST"])
    def api_ml_train():
        """تدريب فوري عبر `python main.py --mode train-ml` في الخلفية."""
        if _ml_train_job.is_running():
            return jsonify({"success": False, "message": "التدريب قيد التشغيل"}), 409
        bars = None
        if request.is_json and request.json:
            bars = request.json.get("bars")
        ok, msg = _ml_train_job.start(_state["config_path"], bars=bars)
        if ok:
            return jsonify({"success": True, "message": msg, "command": _ml_train_job.state.get("command")})
        return jsonify({"success": False, "message": msg}), 400

    @app.route("/api/ml/train/status")
    def api_ml_train_status():
        """حالة تدريب ML الجاري أو الأخير."""
        st = _ml_train_job.get_status()
        st["training_details"] = MLTrainJob.load_training_details()
        return jsonify(st)

    @app.route("/api/ml/predict")
    def api_ml_predict():
        """تنبؤ ML على آخر شمعة."""
        try:
            ok, err = _ensure_mt5()
            if not ok:
                return jsonify({
                    "enabled": False,
                    "signal": "HOLD",
                    "confidence": 0,
                    "error": err or "MT5 غير متصل — اضغط «اتصال MT5»",
                })

            from src.indicators import get_closed_candle_row, prepare_live_market_frame
            from src.ml_predictor import MLPredictorEngine
            from src.ml_features import apply_ml_feature_pipeline

            cfg = _state["config"]
            symbol = cfg.get("trading", {}).get("symbol", "XAUUSD")
            tf = cfg.get("trading", {}).get("timeframe", "H1")
            df = prepare_live_market_frame(symbol, tf)
            df = apply_ml_feature_pipeline(df, config=cfg, symbol=symbol, timeframe=tf)
            row = get_closed_candle_row(df)
            engine = MLPredictorEngine.get(cfg)
            engine.load_models()
            pred = engine.predict(row, df)
            return jsonify(pred)
        except Exception as e:  # noqa: BLE001
            logger.warning(f"ML predict: {e}")
            return jsonify({"enabled": False, "signal": "HOLD", "confidence": 0, "error": str(e)})

    @app.route("/api/ml/drift")
    def api_ml_drift():
        """كشف انحراف الميزات الحي vs baseline التدريب."""
        try:
            from src.ml_drift import detect_drift, load_baseline
            from src.indicators import prepare_live_market_frame
            from src.ml_features import apply_ml_feature_pipeline

            cfg = _state["config"]
            symbol = cfg.get("trading", {}).get("symbol", "XAUUSD")
            tf = cfg.get("trading", {}).get("timeframe", "H1")
            model_dir = Path(cfg.get("ml_engine", {}).get("model_dir", "./data/ml_models"))
            baseline = load_baseline(model_dir)
            if not baseline:
                return jsonify({"drift_detected": False, "message": "لا baseline — درّب النموذج أولاً"})

            ok, err = _ensure_mt5()
            if not ok:
                return jsonify({"error": err}), 503

            df = prepare_live_market_frame(symbol, tf)
            df = apply_ml_feature_pipeline(df, config=cfg, symbol=symbol, timeframe=tf)
            features = list(baseline.keys())
            drift_cfg = cfg.get("ml_engine", {}).get("drift", {})
            report = detect_drift(df, features, baseline, z_threshold=float(drift_cfg.get("z_threshold", 2.5)))
            return jsonify(report)
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": str(e)}), 500

    @app.route("/api/ml/explain")
    def api_ml_explain():
        """أهمية الميزات (SHAP)."""
        try:
            from src.ml_explain import load_explain_artifact
            cfg = _state["config"]
            model_dir = Path(cfg.get("ml_engine", {}).get("model_dir", "./data/ml_models"))
            data = load_explain_artifact(model_dir)
            if not data:
                return jsonify({"message": "لا بيانات SHAP — شغّل التدريب"})
            return jsonify(data)
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": str(e)}), 500

    @app.route("/api/ml/evaluation")
    def api_ml_evaluation():
        """Deploy gate + Monte Carlo + trading metrics."""
        try:
            from src.ml_predictor import MLPredictorEngine
            st = MLPredictorEngine.get(_state["config"]).get_status()
            return jsonify({
                "trading_metrics": st.get("trading_metrics"),
                "monte_carlo": st.get("monte_carlo"),
                "deploy_gate": st.get("deploy_gate"),
                "champion_challenger": st.get("champion_challenger"),
                "champion": st.get("champion"),
                "purged_kfold": st.get("purged_kfold"),
            })
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": str(e)}), 500

    @app.route("/api/ml/tracking")
    def api_ml_tracking():
        """حالة MLflow + experiment log."""
        try:
            from src.ml_experiment_log import list_experiments, latest_experiment
            from src.ml_tracking import is_mlflow_available
            cfg = _state["config"]
            model_dir = Path(cfg.get("ml_engine", {}).get("model_dir", "./data/ml_models"))
            tracking_cfg = cfg.get("ml_engine", {}).get("tracking", {})
            return jsonify({
                "mlflow_available": is_mlflow_available(),
                "tracking_enabled": tracking_cfg.get("enabled", True),
                "experiment_name": tracking_cfg.get("experiment_name", "tr_ml_engine"),
                "latest": latest_experiment(model_dir),
                "recent": list_experiments(model_dir, limit=10),
            })
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": str(e)}), 500

    @app.route("/api/ml/experiments")
    def api_ml_experiments():
        """سجل تجارب التدريب (JSONL)."""
        try:
            from src.ml_experiment_log import list_experiments
            cfg = _state["config"]
            model_dir = Path(cfg.get("ml_engine", {}).get("model_dir", "./data/ml_models"))
            limit = int(request.args.get("limit", 20))
            return jsonify({"experiments": list_experiments(model_dir, limit=limit)})
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": str(e)}), 500

    @app.route("/api/ml/deploy/promote", methods=["POST"])
    def api_ml_deploy_promote():
        """نشر يدوي من staging → production."""
        try:
            from src.ml_model_store import force_promote_staging, write_deploy_status
            cfg = _state["config"]
            model_dir = Path(cfg.get("ml_engine", {}).get("model_dir", "./data/ml_models"))
            result = force_promote_staging(model_dir)
            write_deploy_status(model_dir, result)
            if result.get("promoted"):
                from src.ml_predictor import MLPredictorEngine
                MLPredictorEngine.get(cfg).load_models(force=True)
            return jsonify({"success": result.get("promoted", False), **result})
        except Exception as e:  # noqa: BLE001
            return jsonify({"success": False, "error": str(e)}), 500

    @app.route("/api/ml/incremental", methods=["POST"])
    def api_ml_incremental():
        """تحديث incremental سريع على آخر N شمعة."""
        ok, err = _ensure_mt5()
        if not ok:
            return jsonify({"success": False, "error": err}), 503
        try:
            from src.data_fetcher import fetch_historical_data
            from src.indicators import add_technical_indicators, enrich_advanced_indicators, dedupe_columns
            from src.ml_features import apply_ml_feature_pipeline
            from src.ml_trainer import MLTrainer
            from src.external_data import ExternalDataFetcher
            from src.ml_predictor import MLPredictorEngine

            cfg = _state["config"]
            body = request.get_json(silent=True) or {}
            bars = int(body.get("bars") or cfg.get("ml_engine", {}).get("incremental", {}).get("bars", 800))
            symbol = cfg.get("trading", {}).get("symbol", "XAUUSD")
            tf = cfg.get("trading", {}).get("timeframe", "H1")
            df = fetch_historical_data(symbol, tf, bars=max(bars + 200, 1000))
            ext = ExternalDataFetcher(cfg)
            dxy = ext.fetch_dxy_series(len(df))
            gc_series = ext.fetch_gc_spread_series(len(df), df["close"])
            df = dedupe_columns(apply_ml_feature_pipeline(
                enrich_advanced_indicators(add_technical_indicators(df)),
                config=cfg, dxy_series=dxy, gc_spread_series=gc_series,
                symbol=symbol, timeframe=tf,
            ))
            result = MLTrainer(cfg).incremental_update(df, dxy_series=dxy, gc_spread_series=gc_series, bars=bars)
            MLPredictorEngine.get(cfg).load_models(force=True)
            return jsonify({"success": True, **result})
        except Exception as e:  # noqa: BLE001
            logger.error(f"ML incremental: {e}")
            return jsonify({"success": False, "error": str(e)}), 500

    @app.route("/api/anomaly/status")
    def api_anomaly_status():
        """آخر تقرير كشف شذوذ — أو فحص حي عند غياب تقرير محفوظ."""
        st = _analysis_job.get_status()
        report = st.get("anomaly_report")
        if report and report.get("enabled"):
            return jsonify(report)
        try:
            from src.anomaly_detector import MarketAnomalyDetector
            from src.data_fetcher import fetch_live_tick
            from src.indicators import get_closed_candle_row, prepare_live_market_frame
            from src.spread_utils import resolve_spread_from_row, resolve_spread_from_tick_dict

            cfg = _state["config"]
            symbol = cfg.get("trading", {}).get("symbol", "XAUUSD")
            tf = cfg.get("trading", {}).get("timeframe", "H1")
            df = prepare_live_market_frame(symbol, tf)
            row = get_closed_candle_row(df)
            spread_pts = resolve_spread_from_row(symbol, row)
            if spread_pts <= 0:
                try:
                    tick = fetch_live_tick(symbol)
                    spread_pts = resolve_spread_from_tick_dict(symbol, tick)
                except Exception:  # noqa: BLE001
                    spread_pts = 0.0
            report = MarketAnomalyDetector(cfg).detect(df, spread_pts, symbol=symbol)
            return jsonify(report)
        except Exception as e:  # noqa: BLE001
            return jsonify({
                "enabled": False,
                "severity": "none",
                "anomalies": [],
                "count": 0,
                "should_pause": False,
                "error": str(e),
            }), 500

    @app.route("/api/external-data")
    def api_external_data():
        """بيانات خارجية (DXY، GC spread)."""
        try:
            from src.external_data import ExternalDataFetcher
            from src.data_fetcher import fetch_live_tick
            cfg = _state["config"]
            symbol = cfg.get("trading", {}).get("symbol", "XAUUSD")
            tick = fetch_live_tick(symbol)
            price = (tick.get("bid", 0) + tick.get("ask", 0)) / 2 if tick else 0
            fetcher = ExternalDataFetcher(cfg)
            ctx = fetcher.build_context(price)
            ctx["cache"] = fetcher.get_cache_status()
            return jsonify(ctx)
        except Exception as e:  # noqa: BLE001
            return jsonify({"error": str(e)}), 500

    @app.route("/api/quant/analysis")
    def api_quant_analysis():
        """نتائج محرّك التحليل الكمّي المتقدّم من آخر تحليل."""
        st = _analysis_job.get_status()
        quant = st.get("quant_report")
        if not quant:
            sig = st.get("signal") or {}
            quant = sig.get("_quant")
        if not quant:
            return jsonify({"enabled": False, "reason": "لا يوجد تحليل كمّي بعد — شغّل التحليل"})
        return jsonify(quant)

    @app.route("/api/transparency")
    def api_transparency():
        """لوحة الشفافية: ماذا تعلّم النظام / ماذا فهم / لماذا اتُّخذ القرار."""
        try:
            from src.adaptive_knowledge import AdaptiveKnowledgeStore
            ie = _state["config"].get("intelligence_engine", {})
            ak = AdaptiveKnowledgeStore(config=ie.get("knowledge", {}))
            st = _analysis_job.get_status()
            signal = st.get("signal") or {}
            quant = st.get("quant_report") or signal.get("_quant") or {}
            atie = st.get("atie_report") or {}

            # ─── 1. ماذا تعلّم النظام ───
            ak_status = ak.get_status()
            recent_rules = ak._data.get("learned_rules", [])[-8:]
            recent_patterns = ak.get_all_patterns(limit=8)
            news_kb = {}
            try:
                from src.news_knowledge import NewsKnowledgeBase
                nk = NewsKnowledgeBase(config=_state["config"].get("news_intelligence", {}).get("knowledge", {}))
                news_kb = nk.get_status() if hasattr(nk, "get_status") else {}
            except Exception:  # noqa: BLE001
                news_kb = {}

            what_learned = {
                "knowledge_stats": ak_status,
                "recently_learned_rules": [r.get("rule", "") for r in recent_rules],
                "discovered_patterns": [
                    {"name": p.get("name"), "success_rate": p.get("success_rate"),
                     "occurrences": p.get("occurrences"), "confidence": p.get("confidence")}
                    for p in recent_patterns
                ],
                "news_knowledge": news_kb,
            }

            # ─── 2. ماذا فهم النظام ───
            candle_layer = (atie.get("1_candlestick_analysis") or {}) if isinstance(atie, dict) else {}
            what_understood = {
                "market_condition": st.get("market_condition"),
                "session": st.get("session"),
                "regime": quant.get("regime") if quant else None,
                "volatility": quant.get("volatility") if quant else None,
                "mtf": st.get("mtf_data", {}).get("consensus") if isinstance(st.get("mtf_data"), dict) else None,
                "candles": {
                    "bias": candle_layer.get("bias"),
                    "rejection": candle_layer.get("rejection_zone"),
                    "reading": candle_layer.get("reading") or candle_layer.get("summary"),
                } if candle_layer else None,
                "news_direction": _latest_news_direction(),
                "conditional_probabilities": quant.get("conditional_probability") if quant else None,
            }

            # ─── 3. لماذا اتُّخذ القرار ───
            logic = st.get("decision_logic", [])
            contributions = _factor_contributions(logic)
            why_decision = {
                "final_signal": signal.get("signal"),
                "confidence": signal.get("adjusted_confidence") or signal.get("confidence"),
                "quant_direction": quant.get("quant_direction") if quant else None,
                "quant_confirms": signal.get("quant_confirms"),
                "final_probability": quant.get("final_probability") if quant else None,
                "signal_quality": quant.get("signal_quality") if quant else None,
                "bayesian": quant.get("bayesian") if quant else None,
                "monte_carlo": quant.get("monte_carlo") if quant else None,
                "decision_logic": logic,
                "factor_contributions": contributions,
                "atie_reasons": atie.get("15_reasons_behind_decision", []) if isinstance(atie, dict) else [],
                "fusion_flags": {
                    "atie_boost": signal.get("atie_boost"),
                    "atie_override": signal.get("atie_override"),
                    "atie_conflict": signal.get("atie_conflict"),
                },
            }

            train_job = _ml_train_job.get_status()
            return jsonify({
                "what_learned": what_learned,
                "what_understood": what_understood,
                "why_decision": why_decision,
                "training": {
                    "job": {
                        "running": train_job.get("running"),
                        "progress": train_job.get("progress"),
                        "message": train_job.get("message"),
                        "command": train_job.get("command"),
                        "error": train_job.get("error"),
                        "started_at": train_job.get("started_at"),
                        "finished_at": train_job.get("finished_at"),
                        "output_tail": (train_job.get("output") or [])[-12:],
                    },
                    "details": MLTrainJob.load_training_details(),
                },
                "generated_at": st.get("finished_at") or st.get("started_at"),
            })
        except Exception as e:
            return jsonify({"error": str(e)}), 500

    @app.route("/api/analyze", methods=["POST"])
    def api_analyze():
        """تحليل فوري — يبدأ المسار المتقدم وينتظر الاكتمال. (مُهمَل: يُفضَّل /api/analyze/start)"""
        global _chart_overlays
        if _analysis_job.is_running():
            return jsonify({"error": "تحليل قيد التشغيل"}), 409
        ok, msg = _start_analysis_job()
        if not ok:
            return jsonify({"error": msg}), 400
        import time as _time
        for _ in range(120):
            st = _analysis_job.get_status()
            if not st["running"]:
                break
            _time.sleep(0.5)
        st = _analysis_job.get_status()
        if st.get("error"):
            return jsonify({"error": st["error"]}), 500
        if st.get("chart_overlays"):
            _chart_overlays = st["chart_overlays"]
        return jsonify({
            "signal": st.get("signal"),
            "market_condition": st.get("market_condition"),
            "prompt_preview": st.get("prompt_preview", ""),
            "prompt_length": st.get("prompt_length", 0),
            "workflow": {
                "stages": st.get("stages", []),
                "data_sources": st.get("data_sources", []),
                "extracted_info": st.get("extracted_info", {}),
                "model_understanding": st.get("model_understanding", {}),
                "reasoning_steps": st.get("reasoning_steps", []),
                "decision_logic": st.get("decision_logic", []),
            },
        })

    # ─── API: الصفقات المفتوحة ───────────────────────────
    @app.route("/api/positions")
    def api_positions():
        ok, err = _ensure_mt5()
        if not ok:
            return jsonify({"error": err, "positions": []}), 503

        from src.data_fetcher import get_open_positions
        symbol = request.args.get("symbol")
        df = get_open_positions(symbol)

        if df.empty:
            return jsonify({"positions": [], "count": 0, "total_profit": 0})

        df["time"] = df["time"].astype(str)
        positions = json.loads(df.to_json(orient="records"))
        total_profit = sum(p.get("profit", 0) for p in positions)
        return jsonify({
            "positions": positions,
            "count":     len(positions),
            "total_profit": round(total_profit, 2),
        })

    @app.route("/api/positions/close", methods=["POST"])
    def api_close_position():
        ok, err = _ensure_mt5()
        if not ok:
            return jsonify({"success": False, "message": err}), 503

        body = request.get_json(silent=True) or {}
        ticket = body.get("ticket")
        close_all = body.get("close_all", False)
        filter_type = str(body.get("filter", "all")).lower()

        from src.executor import MT5TradeExecutor
        from src.risk_manager import RiskConfig, RiskManager
        from src.trade_memory import TradeMemoryEngine
        from src.notifier import TradingNotifier

        cfg = _state["config"]
        mt5_cfg = cfg.get("mt5", {})
        risk_cfg = cfg.get("risk", {})
        executor = MT5TradeExecutor(
            symbol=cfg.get("trading", {}).get("symbol", "XAUUSD"),
            magic_number=mt5_cfg.get("magic_number", 98765),
            risk_manager=RiskManager(RiskConfig(
                max_risk_per_trade=risk_cfg.get("max_risk_per_trade", 2.0),
                max_daily_loss=risk_cfg.get("max_daily_loss", 5.0),
                max_total_drawdown=risk_cfg.get("max_total_drawdown", 20.0),
                max_concurrent_trades=risk_cfg.get("max_concurrent_trades", 3),
                min_model_confidence=risk_cfg.get("min_model_confidence", 7),
            )),
            dry_run=False,
            # حفظ الإغلاق في trade_memory.db وتفعيل التعلّم (إصلاح P1)
            trade_memory=TradeMemoryEngine(),
            notifier=TradingNotifier(cfg.get("notifications", {})),
        )

        if close_all or filter_type in ("all", "winners", "losers"):
            if filter_type not in ("all", "winners", "losers"):
                filter_type = "all"
            labels = {"all": "جميع", "winners": "الرابحة", "losers": "الخاسرة"}
            # only_magic=False ليطابق الإغلاق ما يعرضه الجدول (إصلاح P2)
            closed = executor.close_positions(filter_type, only_magic=False)
            return jsonify({
                "success": True,
                "message": f"تم إغلاق {closed} صفقة ({labels[filter_type]})",
                "closed": closed,
                "filter": filter_type,
            })

        if not ticket:
            return jsonify({"success": False, "message": "رقم التذكرة مطلوب"}), 400

        result = executor.close_position(int(ticket))
        if result.get("success"):
            return jsonify(result)
        return jsonify(result), 400

    def _build_dashboard_executor():
        """بناء Executor للواجهة مزوّد بالذاكرة والإشعارات (للتعديل/الفتح اليدوي)."""
        from src.executor import MT5TradeExecutor
        from src.risk_manager import RiskConfig, RiskManager
        from src.trade_memory import TradeMemoryEngine
        from src.notifier import TradingNotifier
        cfg = _state["config"]
        mt5_cfg = cfg.get("mt5", {})
        risk_cfg = cfg.get("risk", {})
        return MT5TradeExecutor(
            symbol=cfg.get("trading", {}).get("symbol", "XAUUSD"),
            magic_number=mt5_cfg.get("magic_number", 98765),
            risk_manager=RiskManager(RiskConfig(
                max_risk_per_trade=risk_cfg.get("max_risk_per_trade", 2.0),
                max_daily_loss=risk_cfg.get("max_daily_loss", 5.0),
                max_total_drawdown=risk_cfg.get("max_total_drawdown", 20.0),
                max_concurrent_trades=risk_cfg.get("max_concurrent_trades", 3),
                min_model_confidence=risk_cfg.get("min_model_confidence", 7),
            )),
            dry_run=False,
            trade_memory=TradeMemoryEngine(),
            notifier=TradingNotifier(cfg.get("notifications", {})),
        )

    @app.route("/api/positions/modify", methods=["POST"])
    def api_modify_position():
        ok, err = _ensure_mt5()
        if not ok:
            return jsonify({"success": False, "message": err}), 503
        body = request.get_json(silent=True) or {}
        ticket = body.get("ticket")
        if not ticket:
            return jsonify({"success": False, "message": "رقم التذكرة مطلوب"}), 400
        sl = body.get("sl")
        tp = body.get("tp")
        try:
            executor = _build_dashboard_executor()
            result = executor.modify_position(
                int(ticket),
                sl=float(sl) if sl not in (None, "") else None,
                tp=float(tp) if tp not in (None, "") else None,
            )
            return jsonify(result) if result.get("success") else (jsonify(result), 400)
        except Exception as e:  # noqa: BLE001
            return jsonify({"success": False, "message": str(e)}), 500

    @app.route("/api/positions/open", methods=["POST"])
    def api_open_position():
        ok, err = _ensure_mt5()
        if not ok:
            return jsonify({"success": False, "message": err}), 503
        body = request.get_json(silent=True) or {}
        side = str(body.get("side", "")).upper()
        if side not in ("BUY", "SELL"):
            return jsonify({"success": False, "message": "الاتجاه يجب أن يكون BUY أو SELL"}), 400
        vol = body.get("volume")
        sl = body.get("sl")
        tp = body.get("tp")
        try:
            executor = _build_dashboard_executor()
            result = executor.open_manual_trade(
                side,
                volume=float(vol) if vol not in (None, "") else None,
                sl=float(sl) if sl not in (None, "") else None,
                tp=float(tp) if tp not in (None, "") else None,
                risk_percent=_state["config"].get("trading", {}).get("risk_percent", 0.5),
            )
            return jsonify(result) if result.get("success") else (jsonify(result), 400)
        except Exception as e:  # noqa: BLE001
            return jsonify({"success": False, "message": str(e)}), 500

    # ─── API: نتائج Backtest ─────────────────────────────
    @app.route("/api/backtests")
    def api_backtests():
        return jsonify({"results": _list_backtest_results()})

    @app.route("/api/backtests/<filename>")
    def api_backtest_trades(filename: str):
        safe = Path(filename).name
        results_dir = ROOT / "data" / "backtest_results"
        trades_name = safe
        if safe.startswith("atie_wf_backtest_"):
            trades_name = safe.replace("atie_wf_backtest_", "atie_wf_trades_")
        elif safe.startswith("atie_backtest_"):
            trades_name = safe.replace("atie_backtest_", "atie_trades_")
        elif safe.startswith("ml_wf_backtest_"):
            trades_name = safe.replace("ml_wf_backtest_", "ml_wf_trades_")
        elif safe.startswith("ml_backtest_"):
            trades_name = safe.replace("ml_backtest_", "ml_trades_")
        elif safe.startswith("backtest_"):
            trades_name = safe.replace("backtest_", "trades_")
        trades_path = results_dir / trades_name
        if not trades_path.exists():
            return jsonify({"error": "ملف غير موجود"}), 404
        with open(trades_path, "r", encoding="utf-8") as f:
            return jsonify({"trades": json.load(f)})

    @app.route("/api/backtests/reports/<filename>")
    def api_backtest_report(filename: str):
        """عرض تقرير HTML للاختبار الخلفي."""
        safe = Path(str(filename).replace("\\", "/")).name
        report_path = ROOT / "data" / "backtest_results" / safe
        if not report_path.exists() or not safe.endswith(".html"):
            return jsonify({"error": "التقرير غير موجود"}), 404
        return open(report_path, "r", encoding="utf-8").read(), 200, {"Content-Type": "text/html; charset=utf-8"}

    @app.route("/api/backtests/<filename>", methods=["DELETE"])
    def api_backtest_delete(filename: str):
        ok, msg = _delete_backtest_result(filename)
        if ok:
            return jsonify({"success": True, "message": msg})
        return jsonify({"success": False, "message": msg}), 404

    @app.route("/api/backtests/delete-all", methods=["POST"])
    def api_backtest_delete_all():
        results_dir = ROOT / "data" / "backtest_results"
        if not results_dir.exists():
            return jsonify({"success": True, "message": "لا توجد نتائج", "deleted": 0})
        deleted = 0
        for pat in (
            "backtest_*.json", "ml_backtest_*.json", "ml_wf_backtest_*.json",
            "atie_backtest_*.json", "atie_wf_backtest_*.json",
            "*_trades_*.json", "*_report_*.html", "report_*.html",
        ):
            for f in results_dir.glob(pat):
                try:
                    f.unlink(missing_ok=True)
                    deleted += 1
                except OSError:
                    pass
        return jsonify({"success": True, "message": f"حُذفت {deleted} ملف", "deleted": deleted})

    @app.route("/api/backtests/run", methods=["POST"])
    def api_backtest_run():
        cfg = _state["config"]
        if _backtest_hub.is_running("llm", cfg):
            return jsonify({"success": False, "message": "Backtest LLM قيد التشغيل"}), 409
        body = request.get_json(silent=True) or {}
        bars = body.get("bars")
        capital = body.get("capital")
        fast = bool(body.get("fast", False))
        walk_forward = body.get(
            "walk_forward",
            cfg.get("backtesting", {}).get("walk_forward", False),
        )
        ok, msg = _backtest_hub.start(
            "llm", cfg, bars=bars, capital=capital, walk_forward=walk_forward,
            fast=fast, config_path=_state.get("config_path", "config.yaml"),
        )
        if ok:
            return jsonify({"success": True, "message": msg})
        return jsonify({"success": False, "message": msg}), 400

    @app.route("/api/backtests/status")
    def api_backtest_status():
        return jsonify(_backtest_hub.combined_status(_state["config"]))

    @app.route("/api/ml/backtest/run", methods=["POST"])
    def api_ml_backtest_run():
        cfg = _state["config"]
        if _backtest_hub.is_running("ml", cfg):
            return jsonify({"success": False, "message": "ML Backtest قيد التشغيل"}), 409
        body = request.get_json(silent=True) or {}
        bars = body.get("bars")
        fast = bool(body.get("fast", False))
        walk_forward = body.get(
            "walk_forward",
            cfg.get("ml_engine", {}).get("backtest", {}).get("walk_forward", False),
        )
        ok, msg = _backtest_hub.start(
            "ml", cfg, bars=bars, walk_forward=walk_forward, fast=fast,
            config_path=_state.get("config_path", "config.yaml"),
        )
        if ok:
            return jsonify({"success": True, "message": msg})
        return jsonify({"success": False, "message": msg}), 400

    @app.route("/api/ml/backtest/status")
    def api_ml_backtest_status():
        return jsonify(_backtest_hub.get_status("ml", _state["config"]))

    @app.route("/api/intelligence/backtest/run", methods=["POST"])
    def api_atie_backtest_run():
        cfg = _state["config"]
        if _backtest_hub.is_running("atie", cfg):
            return jsonify({"success": False, "message": "ATIE Backtest قيد التشغيل"}), 409
        body = request.get_json(silent=True) or {}
        bars = body.get("bars")
        walk_forward = body.get(
            "walk_forward",
            cfg.get("intelligence_engine", {}).get("backtest", {}).get("walk_forward", False),
        )
        ok, msg = _backtest_hub.start(
            "atie", cfg, bars=bars, walk_forward=walk_forward,
            config_path=_state.get("config_path", "config.yaml"),
        )
        if ok:
            return jsonify({"success": True, "message": msg})
        return jsonify({"success": False, "message": msg}), 400

    @app.route("/api/intelligence/backtest/status")
    def api_atie_backtest_status():
        return jsonify(_backtest_hub.get_status("atie", _state["config"]))

    @app.route("/api/trading/status")
    def api_trading_status():
        return jsonify(_trading_bot.get_status())

    @app.route("/api/trading/start", methods=["POST"])
    def api_trading_start():
        body = request.get_json(silent=True) or {}
        mode = body.get("mode", "demo")
        if _trading_bot.is_running():
            return jsonify({"success": False, "message": "البوت يعمل بالفعل"}), 409
        if mode == "live" and not body.get("confirm"):
            return jsonify({
                "success": False,
                "message": "التداول الحقيقي يتطلب confirm: true",
                "requires_confirm": True,
            }), 400
        # مشاركة نموذج اللوحة مع البوت لتفادي تحميل نسخة ثانية (سبب نفاد الذاكرة)
        shared_model, _merr = _get_model()
        bot_cfg = dict(_state["config"])
        bot_cfg["_config_path"] = _state.get("config_path", "config.yaml")
        ok, msg = _trading_bot.start(bot_cfg, dry_run=(mode != "live"), model=shared_model)
        if ok:
            return jsonify({"success": True, "message": msg, "mode": mode})
        return jsonify({"success": False, "message": msg}), 400

    @app.route("/api/trading/stop", methods=["POST"])
    def api_trading_stop():
        ok, msg = _trading_bot.stop()
        return jsonify({"success": ok, "message": msg})

    @app.route("/api/system/health")
    def api_system_health():
        return jsonify(_get_system_health())

    @app.route("/api/system/services")
    def api_system_services():
        return jsonify(_get_runtime_services())

    @app.route("/api/system/services/restart", methods=["POST"])
    def api_system_services_restart():
        body = request.get_json(silent=True) or {}
        service_id = body.get("service") or body.get("id") or ""
        ok, msg = _restart_runtime_service(service_id)
        status = _get_runtime_services()
        svc = next((s for s in status["services"] if s["id"] == service_id), None)
        return jsonify({
            "success": ok,
            "message": msg,
            "service": service_id,
            "running": bool(svc and svc["running"]),
            "services": status["services"],
        }), (200 if ok else 503)

    @app.route("/api/monitoring/overview")
    def api_monitoring_overview():
        probe = request.args.get("probe", "0") in ("1", "true", "yes")
        return jsonify(_get_monitoring_overview(probe=probe))

    # ─── API: مراقبة النموذج الحية ───────────────────────
    @app.route("/api/monitor")
    def api_monitor():
        from src.system_monitor import get_system_metrics
        from src.adaptive_knowledge import AdaptiveKnowledgeStore

        model_path = _state["config"].get("model", {}).get("path", "")
        full_model = ROOT / model_path if model_path and not os.path.isabs(model_path) else Path(model_path or "")
        model_stats = {}
        if _state["model_loaded"] and _state["model"]:
            model_stats = _state["model"].get_performance_stats()
        ie = _state["config"].get("intelligence_engine", {})
        ak = AdaptiveKnowledgeStore(config=ie.get("knowledge", {}))
        ak_st = ak.get_status()
        ak_stats = ak_st.get("stats", {})
        kb_status = {
            "memory_size_kb": round(ak.path.stat().st_size / 1024, 1) if ak.path.exists() else 0,
            "total_patterns": ak_st.get("total_patterns", 0),
            "validated_patterns": ak_st.get("validated_patterns", 0),
            "learning_status": "نشط" if ak_stats.get("total_analyses", 0) > 0 else "idle",
            "stats": ak_stats,
            "top_patterns": ak_st.get("top_patterns", []),
        }
        return jsonify(get_system_metrics(
            model_loaded=_state["model_loaded"],
            model_path=str(full_model),
            model_stats=model_stats,
            kb_status=kb_status,
        ))

    # ─── API: قاعدة المعرفة ──────────────────────────────
    @app.route("/api/knowledge")
    def api_knowledge():
        from src.knowledge_base import KnowledgeBase
        kb = KnowledgeBase()
        return jsonify({
            "status": kb.get_status(),
            "patterns": kb.get_all_patterns(),
        })

    @app.route("/api/knowledge/learn", methods=["POST"])
    def api_knowledge_learn():
        from src.knowledge_base import KnowledgeBase
        body = request.get_json(silent=True) or {}
        kb = KnowledgeBase()
        result = kb.learn_from_trade(body.get("trade", body), body.get("market_snapshot"))
        return jsonify({"success": True, "result": result})

    # ─── API: التحليل التاريخي ───────────────────────────
    @app.route("/api/historical/run", methods=["POST"])
    def api_historical_run():
        if _historical_job.is_running():
            return jsonify({"success": False, "message": "تحليل تاريخي قيد التشغيل"}), 409
        ok, msg = _historical_job.start(_state["config"], _ensure_mt5)
        if ok:
            return jsonify({"success": True, "message": msg})
        return jsonify({"success": False, "message": msg}), 400

    @app.route("/api/historical/status")
    def api_historical_status():
        return jsonify(_historical_job.get_status())

    @app.route("/api/historical/results")
    def api_historical_results():
        st = _historical_job.get_status()
        return jsonify({
            "periods": st.get("periods", {}),
            "patterns": st.get("patterns", []),
            "scenarios": st.get("scenarios", []),
            "relationships": st.get("relationships", []),
            "opportunities": st.get("opportunities", []),
            "learned": st.get("learned", []),
            "understood": st.get("understood", []),
            "report_text": st.get("report_text", ""),
            "chart_data": st.get("chart_data", {}),
        })

    # ─── API: نماذج GGUF ─────────────────────────────────
    @app.route("/api/models/device")
    def api_models_device():
        from src.model_catalog import get_device_profile
        return jsonify(get_device_profile())

    @app.route("/api/models/catalog")
    def api_models_catalog():
        from src.model_catalog import get_catalog, get_device_profile
        return jsonify({
            "device": get_device_profile(),
            "models": get_catalog(),
        })

    @app.route("/api/models/installed")
    def api_models_installed():
        from src.model_catalog import list_installed
        return jsonify({"files": list_installed()})

    @app.route("/api/models/download", methods=["POST"])
    def api_models_download():
        from src.model_catalog import start_download
        body = request.get_json(silent=True) or {}
        model_id = body.get("model_id")
        if not model_id:
            return jsonify({"success": False, "message": "model_id مطلوب"}), 400
        ok, msg = start_download(model_id)
        if ok:
            return jsonify({"success": True, "message": msg})
        return jsonify({"success": False, "message": msg}), 409

    @app.route("/api/models/download/status")
    def api_models_download_status():
        from src.model_catalog import get_download_status
        return jsonify(get_download_status())

    @app.route("/api/models/activate", methods=["POST"])
    def api_models_activate():
        from src.model_catalog import set_active_model
        body = request.get_json(silent=True) or {}
        filename = body.get("filename")
        if not filename:
            return jsonify({"success": False, "message": "filename مطلوب"}), 400
        ok, msg = set_active_model(filename, _state["config"], _save_config)
        if ok:
            _state["model_loaded"] = False
            _state["model"] = None
            return jsonify({"success": True, "message": msg})
        return jsonify({"success": False, "message": msg}), 400

    # ─── API: السجلات ────────────────────────────────────
    @app.route("/api/logs")
    def api_logs():
        cfg = _state["config"].get("logging", {})
        log_type = request.args.get("type", "trading")
        path = cfg.get("errors_log" if log_type == "errors" else "trading_log", "./logs/trading.log")
        return jsonify({
            "type":  log_type,
            "lines": _read_log_tail(path),
        })

    # ─── API: README ─────────────────────────────────────
    @app.route("/api/readme")
    def api_readme():
        readme_path = ROOT / "README.md"
        if not readme_path.exists():
            return jsonify({"content": "", "error": "README غير موجود"})
        with open(readme_path, "r", encoding="utf-8") as f:
            content = f.read()
        try:
            import markdown
            html = markdown.markdown(content, extensions=["tables", "fenced_code"])
        except ImportError:
            html = f"<pre>{content}</pre>"
        return jsonify({"content": content, "html": html})

    # ─── API: هيكل المشروع ───────────────────────────────
    @app.route("/api/project")
    def api_project():
        modules = [
            {"file": "data_fetcher.py",  "layer": "Data",       "desc": "استخراج بيانات MT5"},
            {"file": "indicators.py",    "layer": "Feature",    "desc": "المؤشرات الفنية"},
            {"file": "prompt_builder.py","layer": "Prompt",     "desc": "بناء نصوص LLM"},
            {"file": "trading_llm.py",   "layer": "LLM",        "desc": "محرك GGUF"},
            {"file": "risk_manager.py",  "layer": "Risk",       "desc": "إدارة المخاطر"},
            {"file": "executor.py",      "layer": "Execution",  "desc": "تنفيذ الصفقات"},
            {"file": "backtester.py",    "layer": "Backtest",   "desc": "الاختبار الخلفي"},
            {"file": "ml_trainer.py",    "layer": "ML",         "desc": "تدريب نماذج ML"},
            {"file": "ml_predictor.py",  "layer": "ML",         "desc": "تنبؤ ML حي"},
            {"file": "ml_backtester.py", "layer": "ML",         "desc": "Backtest لنماذج ML"},
            {"file": "ml_deep_models.py","layer": "ML",       "desc": "LSTM / CNN / Transformer"},
            {"file": "ml_rl_agent.py",  "layer": "ML",        "desc": "وكيل التعلّم المعزّز"},
            {"file": "chart_vision_engine.py", "layer": "Vision", "desc": "رؤية الشارت الحاسوبية"},
            {"file": "chart_vision_cv.py", "layer": "Vision",   "desc": "تحليل بصري OpenCV"},
            {"file": "price_projection.py", "layer": "Projection", "desc": "توقعات السعر"},
            {"file": "projection_tracker.py", "layer": "Projection", "desc": "تتبع دقة التوقعات"},
            {"file": "signal_fusion.py", "layer": "Fusion",    "desc": "دمج الإشارات"},
            {"file": "anomaly_detector.py", "layer": "Risk",   "desc": "كشف الشذوذ"},
            {"file": "external_data.py", "layer": "Data",      "desc": "DXY وبيانات خارجية"},
            {"file": "ops_log.py",       "layer": "Ops",       "desc": "سجل العمليات الدائم"},
            {"file": "dashboard_auth.py","layer": "Security",  "desc": "مصادقة اللوحة"},
            {"file": "mtf_analyzer.py",  "layer": "MTF",        "desc": "تحليل متعدد الإطارات"},
            {"file": "trade_memory.py",  "layer": "Memory",     "desc": "ذاكرة الصفقات"},
            {"file": "economic_calendar.py", "layer": "Calendar", "desc": "التقويم الاقتصادي"},
            {"file": "ensemble_engine.py", "layer": "Ensemble", "desc": "تصويت النماذج"},
            {"file": "news_analyzer.py", "layer": "News",       "desc": "تحليل الأخبار"},
            {"file": "notifier.py",      "layer": "Notify",     "desc": "إشعارات Telegram"},
            {"file": "health_monitor.py","layer": "Health",     "desc": "مراقبة الصحة"},
            {"file": "backup_manager.py","layer": "Backup",     "desc": "نسخ احتياطي"},
            {"file": "analysis_pipeline.py", "layer": "Analysis", "desc": "مسار التحليل المتقدم"},
            {"file": "knowledge_base.py", "layer": "Learning",  "desc": "التعلم المستمر"},
            {"file": "historical_analyzer.py", "layer": "History", "desc": "التحليل التاريخي"},
            {"file": "system_monitor.py", "layer": "Monitor",   "desc": "مراقبة النظام"},
            {"file": "market_intelligence.py", "layer": "Intel", "desc": "ذكاء السوق"},
            {"file": "web_app.py",       "layer": "Dashboard",  "desc": "واجهة الويب"},
        ]
        for m in modules:
            m["exists"] = (ROOT / "src" / m["file"]).exists()
        return jsonify({"modules": modules, "root": str(ROOT)})

    # ─── API: الاتصال بـ MT5 ─────────────────────────────
    @app.route("/api/connect", methods=["POST"])
    def api_connect():
        ok, err = _ensure_mt5()
        if ok:
            return jsonify({"success": True, "message": "تم الاتصال بـ MT5"})
        return jsonify({"success": False, "message": err or "فشل الاتصال"}), 503

    @app.route("/api/disconnect", methods=["POST"])
    def api_disconnect():
        _disconnect_mt5()
        return jsonify({"success": True})

    # ─── API: الترقيات الجديدة ───────────────────────────
    @app.route("/api/memory/stats")
    def api_memory_stats():
        from src.trade_memory import TradeMemoryEngine
        mem = TradeMemoryEngine()
        return jsonify(mem.get_performance_stats())

    @app.route("/api/memory/lessons")
    def api_memory_lessons():
        from src.trade_memory import TradeMemoryEngine
        mem = TradeMemoryEngine()
        return jsonify({
            "lessons": mem.generate_dynamic_lessons(),
            "stats": mem.get_performance_stats(),
        })

    @app.route("/api/memory/trades")
    def api_memory_trades():
        from src.trade_memory import TradeMemoryEngine
        limit = int(request.args.get("limit", 20))
        mem = TradeMemoryEngine()
        return jsonify({"trades": mem.get_recent_trades(limit)})

    @app.route("/api/memory/overview")
    def api_memory_overview():
        """دمج ذاكرة الصفقات + التعلم الذاتي (Adaptive Knowledge) للوحة الذاكرة."""
        from src.trade_memory import TradeMemoryEngine
        from src.adaptive_knowledge import AdaptiveKnowledgeStore
        limit = int(request.args.get("limit", 30))
        mem = TradeMemoryEngine()
        ie = _state["config"].get("intelligence_engine", {})
        ak = AdaptiveKnowledgeStore(config=ie.get("knowledge", {}))
        ak_status = ak.get_status()
        return jsonify({
            "trade_memory": {
                "lessons": mem.generate_dynamic_lessons(),
                "stats": mem.get_performance_stats(),
                "trades": mem.get_recent_trades(limit),
                "open_trades": mem.get_all_open_trades(),
            },
            "adaptive_knowledge": {
                "status": ak_status,
                "patterns": ak.get_all_patterns(20),
                "rules": ak._data.get("learned_rules", [])[:20],
                "behavioral_relations": ak._data.get("behavioral_relations", [])[:10],
            },
        })

    # ─── API: تحليل الأخبار والتأثير على الذهب ─────────
    @app.route("/api/news/status")
    def api_news_status():
        try:
            return jsonify(_news_job.get_status())
        except Exception as e:
            logger.error(f"news status: {e}")
            return jsonify({"error": str(e), "running": False, "scheduler_active": False}), 500

    @app.route("/api/news/sources")
    def api_news_sources():
        try:
            from src.news_fetcher import NewsFetcher
            fetcher = NewsFetcher()
            return jsonify({
                "sources": fetcher.get_sources_status(),
                "configured": fetcher.sources,
            })
        except Exception as e:
            return jsonify({"error": str(e), "sources": []}), 500

    @app.route("/api/news/items")
    def api_news_items():
        try:
            from src.news_fetcher import NewsFetcher
            fetcher = NewsFetcher()
            gold_only = request.args.get("gold_only", "false").lower() == "true"
            limit = int(request.args.get("limit", 30))
            items = fetcher.fetch_all(gold_only=gold_only, limit=limit)
            return jsonify({"items": items, "count": len(items)})
        except Exception as e:
            return jsonify({"error": str(e), "items": [], "count": 0}), 500

    @app.route("/api/news/analyze", methods=["POST"])
    def api_news_analyze():
        try:
            ok, msg = _news_job.start_now(
                _state["config"], _get_model, _get_gold_price,
            )
            if ok:
                return jsonify({"success": True, "message": msg})
            return jsonify({"success": False, "message": msg}), 409
        except Exception as e:
            logger.error(f"news analyze: {e}")
            return jsonify({"success": False, "message": str(e)}), 500

    @app.route("/api/news/scheduler/start", methods=["POST"])
    def api_news_scheduler_start():
        try:
            ok, msg = _news_job.start_scheduler(
                _state["config"], _get_model, _get_gold_price,
            )
            return jsonify({"success": ok, "message": msg})
        except Exception as e:
            logger.error(f"news scheduler start: {e}")
            return jsonify({"success": False, "message": str(e)}), 500

    @app.route("/api/news/scheduler/stop", methods=["POST"])
    def api_news_scheduler_stop():
        try:
            ok, msg = _news_job.stop_scheduler()
            return jsonify({"success": ok, "message": msg})
        except Exception as e:
            logger.error(f"news scheduler stop: {e}")
            return jsonify({"success": False, "message": str(e)}), 500

    @app.route("/api/news/knowledge")
    def api_news_knowledge():
        try:
            from src.news_knowledge import NewsKnowledgeBase, make_historical_price_provider
            news_cfg = _state["config"].get("news_intelligence", {})
            kb = NewsKnowledgeBase(config=news_cfg.get("knowledge", {}))
            if _state["mt5_connected"]:
                price = _get_gold_price()
                if price:
                    sym = _state["config"].get("trading", {}).get("symbol", "XAUUSD")
                    kb.validate_pending_predictions(price, price_at_time=make_historical_price_provider(sym))
            return jsonify({
                "status": kb.get_status(),
                "rules": kb.get_all_rules(25),
                "predictions": kb.get_predictions(20),
                "recent_analyses": kb.get_recent_analyses(10),
            })
        except Exception as e:
            logger.error(f"news knowledge: {e}")
            return jsonify({"error": str(e), "status": {}, "rules": [], "predictions": []}), 500

    @app.route("/api/calendar/today")
    def api_calendar_today():
        from src.economic_calendar import EconomicCalendar
        cal = EconomicCalendar()
        return jsonify({
            "events": cal.get_todays_events(),
            "upcoming": cal.get_upcoming_high_impact(30),
            "next": cal.next_event_countdown(),
            "prompt_text": cal.format_for_prompt(),
        })

    @app.route("/api/mtf/analysis")
    def api_mtf_analysis():
        ok, err = _ensure_mt5()
        if not ok:
            return jsonify({"error": err}), 503
        from src.mtf_analyzer import MTFAnalyzer
        symbol = request.args.get("symbol", _state["config"].get("trading", {}).get("symbol", "XAUUSD"))
        mtf = MTFAnalyzer(symbol)
        return jsonify(mtf.analyze_all_timeframes())

    @app.route("/api/config/telegram", methods=["GET", "POST"])
    def api_config_telegram():
        if request.method == "GET":
            n = _state["config"].get("notifications", {})
            return jsonify({
                "enabled": n.get("enabled", False),
                "telegram_token": "***" if n.get("telegram_token") else "",
                "telegram_chat_id": n.get("telegram_chat_id", ""),
            })
        body = request.get_json(silent=True) or {}
        _state["config"].setdefault("notifications", {})
        for key in ("enabled", "telegram_token", "telegram_chat_id"):
            if key in body:
                _state["config"]["notifications"][key] = body[key]
        ok, msg = _save_config()
        return jsonify({"success": ok, "message": msg or "تم الحفظ"})

    @app.route("/api/notifications/telegram/test", methods=["POST"])
    def api_notifications_telegram_test():
        """إرسال رسالة اختبار إلى Telegram."""
        from src.notifier import TradingNotifier
        notif_cfg = dict(_state["config"].get("notifications", {}))
        body = request.get_json(silent=True) or {}
        if body.get("telegram_token"):
            notif_cfg["telegram_token"] = body["telegram_token"]
        if body.get("telegram_chat_id"):
            notif_cfg["telegram_chat_id"] = body["telegram_chat_id"]
        result = TradingNotifier(notif_cfg).test_telegram()
        status = 200 if result.get("ok") else 400
        return jsonify(result), status

    @app.route("/api/performance/report")
    def api_performance_report():
        from src.trade_memory import TradeMemoryEngine
        from src.performance_analytics import build_performance_report

        days_arg = request.args.get("days")
        days = int(days_arg) if days_arg and days_arg != "all" else None
        limit = min(500, max(20, int(request.args.get("limit", 200))))

        mem = TradeMemoryEngine()
        trades = mem.get_recent_trades(limit)
        stats = mem.get_performance_stats(limit)
        open_trades = mem.get_all_open_trades()
        lessons = mem.generate_dynamic_lessons()

        account_balance = None
        if not trades:
            try:
                from src.data_fetcher import get_account_info
                account_balance = float(get_account_info().get("balance", 0) or 0) or None
            except Exception:
                pass

        projection = {}
        try:
            from src.projection_tracker import get_projection_tracker
            tracker = get_projection_tracker(_state["config"])
            pstatus = tracker.get_status()
            pchart = tracker.get_performance_chart(days=days or 60)
            projection = {
                "accuracy": pstatus.get("historical_accuracy"),
                "total_predictions": pstatus.get("total_predictions", 0),
                "evaluated": pstatus.get("evaluated", 0),
                "pending": pstatus.get("pending", 0),
                "chart_series": pchart.get("series", []),
            }
        except Exception:
            pass

        report = build_performance_report(
            trades,
            days=days,
            base_stats=stats,
            lessons=lessons,
            open_trades_count=len(open_trades),
            account_balance=account_balance,
            projection=projection,
        )
        return jsonify(report)

    @app.route("/api/health/detailed")
    def api_health_detailed():
        from src.health_monitor import SystemHealthMonitor
        from src.backup_manager import run_backup
        mon = SystemHealthMonitor(
            mt5_check=lambda: _state["mt5_connected"],
            model_check=lambda: _state["model_loaded"],
        )
        return jsonify({
            "health": mon.check_all(),
            "system": _get_system_health(),
        })

    @app.route("/api/backup/run", methods=["POST"])
    def api_backup_run():
        from src.backup_manager import run_backup
        files = run_backup(_state["config_path"])
        return jsonify({"success": True, "files": files})

    # ─── API: سجل الرسائل التشغيلية (Footer Console) ─────
    @app.route("/api/ops/messages")
    def api_ops_messages():
        from src.ops_log import get_ops_log
        since = request.args.get("since")
        category = request.args.get("category")
        search = request.args.get("search")
        limit = min(int(request.args.get("limit", 500)), 2000)
        return jsonify({
            "messages": get_ops_log().get_messages(since=since, category=category, search=search, limit=limit),
        })

    @app.route("/api/ops/timeline")
    def api_ops_timeline():
        from src.ops_log import get_ops_log
        limit = min(int(request.args.get("limit", 200)), 500)
        return jsonify({"timeline": get_ops_log().get_timeline(limit=limit)})

    @app.route("/api/ops/analyses")
    def api_ops_analyses():
        from src.ops_log import get_ops_log
        limit = min(int(request.args.get("limit", 100)), 500)
        return jsonify({"analyses": get_ops_log().get_analyses(limit=limit)})

    @app.route("/api/ops/signals")
    def api_ops_signals():
        from src.ops_log import get_ops_log
        limit = min(int(request.args.get("limit", 100)), 500)
        return jsonify({"signals": get_ops_log().get_signals(limit=limit)})

    @app.route("/api/ops/clear", methods=["POST"])
    def api_ops_clear():
        from src.ops_log import get_ops_log
        body = request.get_json(silent=True) or {}
        scope = body.get("scope", "messages")
        count = get_ops_log().clear(scope=scope)
        return jsonify({"success": True, "cleared": count})

    @app.route("/api/ops/trim", methods=["POST"])
    def api_ops_trim():
        from src.ops_log import get_ops_log
        body = request.get_json(silent=True) or {}
        keep = int(body.get("keep", 2000))
        result = get_ops_log().trim(keep_messages=keep)
        return jsonify({"success": True, **result})

    @app.route("/api/ops/stats")
    def api_ops_stats():
        from src.ops_log import get_ops_log
        return jsonify(get_ops_log().get_stats())

    @app.route("/api/ops/export")
    def api_ops_export():
        from src.ops_log import get_ops_log
        return jsonify(get_ops_log().export_all())

    @app.route("/api/ops/log", methods=["POST"])
    def api_ops_log_client():
        """تسجيل رسالة من الواجهة (مثل toast)."""
        from src.ops_log import get_ops_log
        body = request.get_json(silent=True) or {}
        msg = body.get("message", "")
        if not msg:
            return jsonify({"success": False, "message": "رسالة فارغة"}), 400
        try:
            entry = get_ops_log().log(
                msg,
                category=body.get("category", "information"),
                source=body.get("source", "dashboard"),
                detail=body.get("detail"),
            )
        except OSError as e:
            logger.warning(f"فشل حفظ رسالة ops: {e}")
            return jsonify({"success": False, "message": "تعذّر حفظ الرسالة مؤقتاً"}), 503
        return jsonify({"success": True, "entry": entry})

    @app.route("/api/reanalysis/status")
    def api_reanalysis_status():
        from src.continuous_reanalysis import get_reanalysis_watcher
        return jsonify(get_reanalysis_watcher().get_status())

    @app.route("/api/reanalysis/toggle", methods=["POST"])
    def api_reanalysis_toggle():
        from src.continuous_reanalysis import get_reanalysis_watcher
        body = request.get_json(silent=True) or {}
        watcher = get_reanalysis_watcher()
        if body.get("enabled", True):
            watcher.configure(
                _state["config"],
                _ensure_mt5,
                _on_reanalysis_trigger,
                interval_sec=float(body.get("interval_sec", 30)),
            )
            watcher.start()
            return jsonify({"success": True, "active": True})
        watcher.stop()
        return jsonify({"success": True, "active": False})

    @app.route("/projection-history")
    def projection_history_page():
        from flask import redirect
        return redirect("/?tab=projection-history")

    @app.route("/api/projection")
    def api_projection():
        st = _analysis_job.get_status()
        proj = st.get("price_projection")
        if not proj:
            saved = _load_last_analyze()
            proj = (saved or {}).get("price_projection")
        if not proj:
            return jsonify({"enabled": False, "reason": "لا توجد توقعات — شغّل التحليل أولاً"})
        return jsonify(proj)

    @app.route("/api/projection/status")
    def api_projection_status():
        from src.projection_tracker import get_projection_tracker
        tracker = get_projection_tracker(_state["config"])
        return jsonify(tracker.get_status())

    @app.route("/api/projection/refresh", methods=["POST", "GET"])
    def api_projection_refresh():
        """إعادة حساب التوقعات بأحدث البيانات مع الاحتفاظ بالإصدارات السابقة."""
        ok, err = _ensure_mt5()
        if not ok:
            return jsonify({"error": err or "MT5 غير متصل"}), 503

        from src.price_projection import build_price_projection
        from src.projection_tracker import get_projection_tracker
        from src.analysis_pipeline import _load_last_analyze
        from src.indicators import prepare_live_market_frame, get_closed_candle_row

        cfg = _state["config"]
        trading = cfg.get("trading", {})
        symbol = request.args.get("symbol", trading.get("symbol", "XAUUSD"))
        tf = request.args.get("timeframe", trading.get("timeframe", "H1"))
        record_new = request.args.get("record", "1").lower() not in ("0", "false", "no")

        try:
            df = prepare_live_market_frame(symbol, tf, bars=120)
            row = get_closed_candle_row(df)

            saved = _load_last_analyze()
            st = _analysis_job.get_status()
            signal = st.get("signal") or (saved or {}).get("signal")
            atie_report = st.get("atie_report") or (saved or {}).get("atie_report")
            llm_signal = st.get("llm_signal") or (saved or {}).get("llm_signal")
            quant_report = st.get("quant_report") or (saved or {}).get("quant_report")

            tracker = get_projection_tracker(cfg)
            evaluated = tracker.evaluate_pending(symbol, tf, df)
            model_params = tracker.get_model_params()
            hist_acc = tracker.get_historical_accuracy()

            price_projection = build_price_projection(
                df, row,
                signal=signal,
                atie_report=atie_report,
                llm_signal=llm_signal,
                quant_report=quant_report,
                news_context=None,
                historical_accuracy=hist_acc,
                timeframe=tf,
                model_params=model_params,
            )
            if not price_projection.get("enabled"):
                return jsonify(price_projection), 400

            rec = {"skipped": True, "reason": "chart_only"}
            if record_new:
                rec = tracker.record_prediction(
                    symbol, tf, price_projection, prediction_type="refresh",
                )
            price_projection["tracker"] = rec
            price_projection["evaluated_pending"] = len(evaluated)

            with _analysis_job._lock:
                _analysis_job.state["price_projection"] = price_projection

            return jsonify({
                "enabled": True,
                "projection": price_projection,
                "tracker": rec,
                "evaluated_pending": len(evaluated),
                "recorded": not rec.get("skipped"),
                "tracker_status": tracker.get_status(),
            })
        except Exception as e:
            logger.error(f"projection refresh: {e}")
            return jsonify({"error": str(e)}), 500

    @app.route("/api/projection/history", methods=["GET", "POST"])
    def api_projection_history():
        from src.projection_tracker import get_projection_tracker
        tracker = get_projection_tracker(_state["config"])

        if request.method == "POST":
            body = request.get_json(silent=True) or {}
            if body.get("action") != "delete":
                return jsonify({"error": "إجراء غير معروف — استخدم action: delete"}), 400
            if body.get("all"):
                result = tracker.delete_all_predictions()
            else:
                ids = body.get("ids") or []
                if not isinstance(ids, list) or not ids:
                    return jsonify({"error": "حدّد معرّفات للحذف أو استخدم all: true"}), 400
                result = tracker.delete_predictions([str(i) for i in ids])
            if result.get("deleted", 0) == 0 and not body.get("all"):
                return jsonify({"error": "لم يُعثر على التوقعات المحددة"}), 404
            return jsonify({"ok": True, **result})

        cfg = _state["config"]
        trading = cfg.get("trading", {})
        symbol = request.args.get("symbol") or None
        timeframe = request.args.get("timeframe") or None
        date_from = request.args.get("from") or None
        date_to = request.args.get("to") or None
        result = request.args.get("result") or None
        status = request.args.get("status") or None
        limit = min(200, max(1, int(request.args.get("limit", 50))))
        offset = max(0, int(request.args.get("offset", 0)))
        page = request.args.get("page")
        if page is not None:
            try:
                page_num = max(1, int(page))
                offset = (page_num - 1) * limit
            except (TypeError, ValueError):
                pass
        data = tracker.get_history(
            symbol=symbol,
            timeframe=timeframe,
            date_from=date_from,
            date_to=date_to,
            result=result,
            status=status,
            limit=limit,
            offset=offset,
        )
        data["filters"] = {
            "symbol": symbol or trading.get("symbol", "XAUUSD"),
            "timeframe": timeframe or trading.get("timeframe", "H1"),
        }
        return jsonify(data)

    @app.route("/api/projection/performance")
    def api_projection_performance():
        from src.projection_tracker import get_projection_tracker
        tracker = get_projection_tracker(_state["config"])
        days = min(365, max(7, int(request.args.get("days", 30))))
        chart = tracker.get_performance_chart(days=days)
        status = tracker.get_status()
        return jsonify({
            "chart": chart,
            "status": status,
            "days": days,
        })

    @app.route("/api/projection/chart")
    def api_projection_chart():
        """بيانات مخطط التوقع: آخر 20 شمعة خام + الشموع المتوقعة (بدون مؤشرات)."""
        ok, err = _ensure_mt5()
        if not ok:
            return jsonify({"error": err or "MT5 غير متصل"}), 503

        from src.data_fetcher import fetch_historical_data
        from src.price_projection import build_projection_chart_data
        from src.analysis_pipeline import _load_last_analyze

        cfg = _state["config"]
        trading = cfg.get("trading", {})
        symbol = request.args.get("symbol", trading.get("symbol", "XAUUSD"))
        tf = request.args.get("timeframe", trading.get("timeframe", "H1"))

        try:
            df = fetch_historical_data(symbol, tf, bars=50)
            st = _analysis_job.get_status()
            proj = st.get("price_projection")
            if not proj or not proj.get("enabled"):
                saved = _load_last_analyze()
                proj = (saved or {}).get("price_projection")

            from src.projection_tracker import get_projection_tracker
            tracker = get_projection_tracker(_state["config"])
            tracker.evaluate_pending(symbol, tf, df)

            projected = (proj or {}).get("candles") or []
            if not projected:
                return jsonify({"error": "لا توجد توقعات — شغّل التحليل أولاً"}), 400

            chart_data = build_projection_chart_data(df, projected, tf)
            if not chart_data.get("historical"):
                return jsonify({"error": "لا توجد شموع كافية من MT5"}), 400
            return jsonify({
                "enabled": True,
                "chart_data": chart_data,
                "candles": projected,
                "confidence_score": (proj or {}).get("confidence_score"),
                "current_price": (proj or {}).get("current_price"),
            })
        except Exception as e:
            logger.error(f"projection chart: {e}")
            return jsonify({"error": str(e)}), 500

    return app


def run_dashboard(config: dict, host: str = "127.0.0.1", port: int = 8080, config_path: str = "config.yaml"):
    """تشغيل خادم لوحة التحكم."""
    import socket

    web_cfg = config.get("web", {})
    host = web_cfg.get("host", host)
    port = int(web_cfg.get("port", port))

    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        probe.bind((host if host not in ("0.0.0.0", "") else "127.0.0.1", port))
    except OSError:
        logger.error(
            f"المنفذ {port} مستخدم بالفعل — أوقف نسخة لوحة التحكم السابقة "
            f"(taskkill /F /PID <pid>) ثم أعد التشغيل"
        )
        raise SystemExit(1)
    finally:
        probe.close()

    app = create_app(config_path)
    threaded = bool(web_cfg.get("threaded", True))
    logger.info(f"🌐 لوحة التحكم: http://{host}:{port}")
    app.run(host=host, port=port, debug=False, threaded=threaded)
