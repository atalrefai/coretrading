"""
backup_manager.py — نسخ احتياطي يومي للبيانات والإعدادات
"""

import shutil
import threading
from datetime import datetime
from pathlib import Path

from loguru import logger

ROOT = Path(__file__).parent.parent
BACKUP_DIR = ROOT / "backups"


def run_backup(config_path: str = "config.yaml") -> list[str]:
    """تنفيذ نسخة احتياطية فورية."""
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    saved = []

    db = ROOT / "data" / "trade_memory.db"
    if db.exists():
        dest = BACKUP_DIR / f"memory_{ts}.db"
        shutil.copy(db, dest)
        saved.append(str(dest))

    cfg = ROOT / config_path
    if cfg.exists():
        dest = BACKUP_DIR / f"config_{ts}.yaml"
        shutil.copy(cfg, dest)
        saved.append(str(dest))

    kb = ROOT / "data" / "knowledge_base.json"
    if kb.exists():
        dest = BACKUP_DIR / f"knowledge_{ts}.json"
        shutil.copy(kb, dest)
        saved.append(str(dest))

    if saved:
        logger.info(f"💾 نسخ احتياطي: {len(saved)} ملف")
    return saved


def start_scheduled_backup(hour: int = 0, minute: int = 0, config_path: str = "config.yaml") -> None:
    """جدولة نسخ احتياطي يومي في thread خلفي."""
    try:
        import schedule
    except ImportError:
        logger.warning("schedule غير مثبت — النسخ الاحتياطي اليدوي فقط")
        return

    schedule.every().day.at(f"{hour:02d}:{minute:02d}").do(run_backup, config_path)

    def _loop():
        while True:
            schedule.run_pending()
            import time
            time.sleep(60)

    t = threading.Thread(target=_loop, daemon=True, name="BackupScheduler")
    t.start()
    logger.info(f"📅 جدولة نسخ احتياطي يومي عند {hour:02d}:{minute:02d}")
