"""
model_catalog.py — كتالوج نماذج GGUF وتحميلها
"""

import os
import threading
from pathlib import Path
from typing import Any, Optional

import requests
from loguru import logger

ROOT = Path(__file__).parent.parent
MODELS_DIR = ROOT / "models"

# نماذج مالية/تحليل مناسبة للتداول (Hugging Face)
CATALOG: list[dict[str, Any]] = [
    {
        "id": "phi3-mini-q4",
        "name": "Phi-3 Mini Instruct",
        "quant": "Q4_K_M",
        "filename": "Phi-3-mini-4k-instruct-Q4_K_M.gguf",
        "repo": "bartowski/Phi-3-mini-4k-instruct-GGUF",
        "size_gb": 2.4,
        "min_ram_gb": 4,
        "tier": "low",
        "desc": "خفيف وسريع — مناسب للأجهزة محدودة الذاكرة",
    },
    {
        "id": "qwen2-7b-q4",
        "name": "Qwen2 7B Instruct",
        "quant": "Q4_K_M",
        "filename": "qwen2-7b-instruct-q4_k_m.gguf",
        "repo": "Qwen/Qwen2-7B-Instruct-GGUF",
        "size_gb": 4.7,
        "min_ram_gb": 8,
        "tier": "medium",
        "desc": "توازن جيد بين الدقة والسرعة",
    },
    {
        "id": "mistral-7b-q4",
        "name": "Mistral 7B Instruct v0.2",
        "quant": "Q4_K_M",
        "filename": "mistral-7b-instruct-v0.2.Q4_K_M.gguf",
        "repo": "TheBloke/Mistral-7B-Instruct-v0.2-GGUF",
        "size_gb": 4.4,
        "min_ram_gb": 8,
        "tier": "medium",
        "desc": "النموذج الافتراضي الموصى به للتحليل",
    },
    {
        "id": "llama3-8b-q4",
        "name": "Llama 3 8B Instruct",
        "quant": "Q4_K_M",
        "filename": "Meta-Llama-3-8B-Instruct-Q4_K_M.gguf",
        "repo": "QuantFactory/Meta-Llama-3-8B-Instruct-GGUF",
        "size_gb": 4.9,
        "min_ram_gb": 10,
        "tier": "medium",
        "desc": "أداء قوي في الفهم والتعليمات",
    },
    {
        "id": "mistral-7b-q5",
        "name": "Mistral 7B Instruct v0.2",
        "quant": "Q5_K_M",
        "filename": "mistral-7b-instruct-v0.2.Q5_K_M.gguf",
        "repo": "TheBloke/Mistral-7B-Instruct-v0.2-GGUF",
        "size_gb": 5.1,
        "min_ram_gb": 10,
        "tier": "high",
        "desc": "دقة أعلى — يحتاج ذاكرة أكبر",
    },
    {
        "id": "mixtral-8x7b-q4",
        "name": "Mixtral 8x7B Instruct",
        "quant": "Q4_K_M",
        "filename": "mixtral-8x7b-instruct-v0.1.Q4_K_M.gguf",
        "repo": "TheBloke/Mixtral-8x7B-Instruct-v0.1-GGUF",
        "size_gb": 26.4,
        "min_ram_gb": 32,
        "tier": "ultra",
        "desc": "أقوى الأداء — للأجهزة القوية فقط",
    },
]

_download_state: dict[str, Any] = {
    "active": False,
    "model_id": None,
    "filename": None,
    "progress": 0,
    "downloaded_mb": 0,
    "total_mb": 0,
    "message": "",
    "error": None,
}


def get_device_profile() -> dict[str, Any]:
    """ملف قدرات الجهاز."""
    ram_gb = 8.0
    try:
        import psutil
        ram_gb = round(psutil.virtual_memory().total / (1024 ** 3), 1)
    except ImportError:
        pass

    cpu_count = os.cpu_count() or 4
    gpu_name = None
    vram_gb = 0.0

    try:
        import subprocess
        result = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5,
        )
        if result.returncode == 0 and result.stdout.strip():
            line = result.stdout.strip().split("\n")[0]
            parts = line.rsplit(",", 1)
            gpu_name = parts[0].strip()
            vram_gb = round(float(parts[1].strip()) / 1024, 1) if len(parts) > 1 else 0
    except (FileNotFoundError, subprocess.TimeoutExpired, ValueError, OSError):
        pass

    if ram_gb < 6:
        tier = "low"
    elif ram_gb < 12:
        tier = "medium"
    elif ram_gb < 24:
        tier = "high"
    else:
        tier = "ultra"

    return {
        "ram_gb": ram_gb,
        "cpu_cores": cpu_count,
        "gpu_name": gpu_name,
        "vram_gb": vram_gb,
        "tier": tier,
        "has_gpu": gpu_name is not None,
    }


def _model_installed(filename: str) -> bool:
    return (MODELS_DIR / filename).exists()


def get_catalog() -> list[dict]:
    """قائمة النماذج مع توافق الجهاز."""
    device = get_device_profile()
    ram = device["ram_gb"]
    items = []

    for m in CATALOG:
        compatible = ram >= m["min_ram_gb"] * 0.85
        recommended = compatible and m["tier"] == device["tier"]
        if compatible and m["tier"] in ("low", "medium") and device["tier"] in ("high", "ultra"):
            recommended = m["id"] == "mistral-7b-q4"

        path = MODELS_DIR / m["filename"]
        items.append({
            **m,
            "installed": path.exists(),
            "file_size_mb": round(path.stat().st_size / (1024 * 1024), 1) if path.exists() else None,
            "compatible": compatible,
            "recommended": recommended,
            "download_url": f"https://huggingface.co/{m['repo']}/resolve/main/{m['filename']}",
        })

    items.sort(key=lambda x: (not x["recommended"], not x["compatible"], x["size_gb"]))
    return items


def get_download_status() -> dict:
    return dict(_download_state)


def _download_worker(model_id: str) -> None:
    model = next((m for m in CATALOG if m["id"] == model_id), None)
    if not model:
        _download_state.update({"active": False, "error": "نموذج غير معروف"})
        return

    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    dest = MODELS_DIR / model["filename"]
    url = f"https://huggingface.co/{model['repo']}/resolve/main/{model['filename']}"

    _download_state.update({
        "active": True,
        "model_id": model_id,
        "filename": model["filename"],
        "progress": 0,
        "downloaded_mb": 0,
        "total_mb": 0,
        "message": "جاري الاتصال...",
        "error": None,
    })

    try:
        with requests.get(url, stream=True, timeout=30) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            _download_state["total_mb"] = round(total / (1024 * 1024), 1)
            _download_state["message"] = "جاري التحميل..."

            downloaded = 0
            with open(dest, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 1024):
                    if not chunk:
                        continue
                    f.write(chunk)
                    downloaded += len(chunk)
                    if total > 0:
                        pct = int(downloaded / total * 100)
                        _download_state["progress"] = pct
                        _download_state["downloaded_mb"] = round(downloaded / (1024 * 1024), 1)

        _download_state.update({
            "active": False,
            "progress": 100,
            "message": f"اكتمل التحميل: {model['filename']}",
        })
        logger.info(f"✅ تم تحميل النموذج: {dest}")
    except Exception as e:
        if dest.exists():
            try:
                dest.unlink()
            except OSError:
                pass
        _download_state.update({
            "active": False,
            "error": str(e),
            "message": f"فشل التحميل: {e}",
        })
        logger.error(f"فشل تحميل النموذج: {e}")


def start_download(model_id: str) -> tuple[bool, str]:
    if _download_state.get("active"):
        return False, "تحميل قيد التقدم بالفعل"

    model = next((m for m in CATALOG if m["id"] == model_id), None)
    if not model:
        return False, "نموذج غير موجود في الكتالوج"

    if _model_installed(model["filename"]):
        return False, "النموذج مثبت بالفعل"

    thread = threading.Thread(target=_download_worker, args=(model_id,), daemon=True)
    thread.start()
    return True, f"بدأ تحميل {model['name']}"


def set_active_model(filename: str, config: dict, save_fn) -> tuple[bool, str]:
    """تعيين النموذج النشط في الإعدادات."""
    path = MODELS_DIR / filename
    if not path.exists():
        return False, "الملف غير موجود"

    config.setdefault("model", {})["path"] = f"./models/{filename}"
    ok, err = save_fn()
    return (True, "تم تعيين النموذج النشط") if ok else (False, err)


def list_installed() -> list[dict]:
    MODELS_DIR.mkdir(parents=True, exist_ok=True)
    files = []
    for f in MODELS_DIR.glob("*.gguf"):
        files.append({
            "filename": f.name,
            "size_mb": round(f.stat().st_size / (1024 * 1024), 1),
        })
    return files
