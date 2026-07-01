"""
system_monitor.py — مراقبة حية للنموذج والنظام
"""

import os
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

ROOT = Path(__file__).parent.parent

_active_requests = 0
_request_lock = threading.Lock()
_token_stats = {"total": 0, "last_request": 0}
_latency_samples: list[float] = []
_system_logs: list[str] = []
_MAX_LOGS = 100
_gpu_cache: dict = {"ts": 0.0, "data": {"available": False, "name": "—", "utilization_pct": 0, "memory_pct": 0}}
_GPU_CACHE_SEC = 30.0


def record_request(tokens: int = 0, latency_ms: float = 0) -> None:
    global _active_requests
    with _request_lock:
        _active_requests = max(0, _active_requests)
        _token_stats["total"] += tokens
        _token_stats["last_request"] = tokens
        if latency_ms > 0:
            _latency_samples.append(latency_ms)
            if len(_latency_samples) > 50:
                _latency_samples.pop(0)
        _add_log(f"طلب LLM: {tokens} توكن | {latency_ms:.0f}ms")


def request_start() -> None:
    global _active_requests
    with _request_lock:
        _active_requests += 1


def request_end() -> None:
    global _active_requests
    with _request_lock:
        _active_requests = max(0, _active_requests - 1)


def _add_log(msg: str) -> None:
    ts = datetime.now().strftime("%H:%M:%S")
    _system_logs.append(f"[{ts}] {msg}")
    if len(_system_logs) > _MAX_LOGS:
        _system_logs.pop(0)


def get_gpu_stats() -> dict:
    """محاولة قراءة استخدام GPU عبر nvidia-smi (مع كاش قصير)."""
    now = time.monotonic()
    if now - _gpu_cache["ts"] < _GPU_CACHE_SEC:
        return dict(_gpu_cache["data"])
    try:
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,name",
             "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=2,
        )
        if result.returncode == 0 and result.stdout.strip():
            parts = result.stdout.strip().split(",")
            util = float(parts[0].strip())
            mem_used = float(parts[1].strip())
            mem_total = float(parts[2].strip())
            name = parts[3].strip() if len(parts) > 3 else "NVIDIA GPU"
            data = {
                "available": True,
                "name": name,
                "utilization_pct": util,
                "memory_used_mb": mem_used,
                "memory_total_mb": mem_total,
                "memory_pct": round(mem_used / mem_total * 100, 1) if mem_total else 0,
            }
            _gpu_cache["ts"] = now
            _gpu_cache["data"] = data
            return dict(data)
    except (FileNotFoundError, subprocess.TimeoutExpired, ValueError):
        pass
    data = {"available": False, "name": "—", "utilization_pct": 0, "memory_pct": 0}
    _gpu_cache["ts"] = now
    _gpu_cache["data"] = data
    return dict(data)


def get_system_metrics(
    model_loaded: bool = False,
    model_path: str = "",
    model_stats: Optional[dict] = None,
    kb_status: Optional[dict] = None,
) -> dict:
    """جمع مقاييس النظام للوحة المراقبة."""
    cpu_pct = 0.0
    ram_pct = 0.0
    ram_used_gb = 0.0
    ram_total_gb = 0.0

    try:
        import psutil
        cpu_pct = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory()
        ram_pct = mem.percent
        ram_used_gb = round(mem.used / (1024**3), 2)
        ram_total_gb = round(mem.total / (1024**3), 2)
    except ImportError:
        pass

    gpu = get_gpu_stats()
    model_size_mb = 0
    if model_path and os.path.exists(model_path):
        model_size_mb = round(os.path.getsize(model_path) / (1024**2), 1)

    avg_latency = round(sum(_latency_samples) / len(_latency_samples)) if _latency_samples else 0

    kpis = {
        "avg_inference_ms": model_stats.get("avg_ms", 0) if model_stats else avg_latency,
        "total_inferences": model_stats.get("total_calls", 0) if model_stats else 0,
        "success_rate_pct": 95.0,
    }

    return {
        "timestamp": datetime.now().isoformat(),
        "model": {
            "status": "loaded" if model_loaded else "idle",
            "status_label": "محمّل" if model_loaded else "في الانتظار",
            "path": os.path.basename(model_path) if model_path else "—",
            "size_mb": model_size_mb,
        },
        "resources": {
            "cpu_pct": round(cpu_pct, 1),
            "ram_pct": round(ram_pct, 1),
            "ram_used_gb": ram_used_gb,
            "ram_total_gb": ram_total_gb,
            "gpu": gpu,
        },
        "requests": {
            "active": _active_requests,
            "avg_latency_ms": avg_latency,
            "last_latency_ms": round(_latency_samples[-1]) if _latency_samples else 0,
        },
        "tokens": dict(_token_stats),
        "memory": {
            "model_size_mb": model_size_mb,
            "knowledge_base_kb": kb_status.get("memory_size_kb", 0) if kb_status else 0,
            "patterns_count": kb_status.get("total_patterns", 0) if kb_status else 0,
        },
        "knowledge": kb_status or {},
        "learning_status": (kb_status or {}).get("learning_status", "idle"),
        "kpis": kpis,
        "logs": list(_system_logs[-20:]),
    }
