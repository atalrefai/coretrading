"""
io_encoding.py — ضبط UTF-8 لـ stdout/stderr والسجلات على Windows
"""

import io
import os
import sys
from typing import Optional


def ensure_utf8_stdio() -> None:
    """ضبط stdout/stderr على UTF-8 — ضروري على Windows مع العربية والرموز."""
    if os.name == "nt":
        os.environ.setdefault("PYTHONIOENCODING", "utf-8")

    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            if hasattr(stream, "reconfigure"):
                stream.reconfigure(encoding="utf-8", errors="replace")
            elif hasattr(stream, "buffer"):
                wrapped = io.TextIOWrapper(
                    stream.buffer,
                    encoding="utf-8",
                    errors="replace",
                    line_buffering=True,
                )
                if stream is sys.stdout:
                    sys.stdout = wrapped
                else:
                    sys.stderr = wrapped
        except (AttributeError, OSError, ValueError):
            pass


def utf8_stderr_sink(message) -> None:
    """مخرج loguru آمن — يكتب UTF-8 مباشرة دون الاعتماد على ترميز الطرفية."""
    try:
        text = message if isinstance(message, str) else str(message)
        sys.stderr.buffer.write(text.encode("utf-8", errors="replace"))
        sys.stderr.buffer.write(b"\n")
        sys.stderr.buffer.flush()
    except Exception:
        pass


def configure_loguru(level: str = "INFO", trading_log: Optional[str] = None, errors_log: Optional[str] = None) -> None:
    """تهيئة loguru مع دعم كامل لـ UTF-8."""
    from loguru import logger

    logger.remove()
    logger.add(utf8_stderr_sink, level=level, format="{time:YYYY-MM-DD HH:mm:ss.SSS} | {level:<8} | {name}:{function}:{line} - {message}")

    if trading_log:
        os.makedirs(os.path.dirname(trading_log) or ".", exist_ok=True)
        logger.add(trading_log, rotation="10 MB", level="INFO", encoding="utf-8")

    if errors_log:
        os.makedirs(os.path.dirname(errors_log) or ".", exist_ok=True)
        logger.add(errors_log, rotation="10 MB", level="ERROR", encoding="utf-8")
