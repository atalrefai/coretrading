"""
process_launcher.py — تشغيل عمليات في نافذة Terminal منفصلة (Windows/Linux).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Optional, Sequence

from loguru import logger

ROOT = Path(__file__).parent.parent


def spawn_in_terminal(title: str, command: Sequence[str], cwd: Optional[Path] = None) -> Optional[int]:
    """
    تشغيل أمر في terminal جديد.
    Windows: نافذة cmd مرئية تبقى مفتوحة بعد الانتهاء (/k).
    """
    cwd = cwd or ROOT
    cmd = [str(c) for c in command]
    work = str(cwd)

    try:
        if sys.platform == "win32":
            quoted = " ".join(f'"{p}"' if " " in p else p for p in cmd)
            # start "Title" cmd /k ... — نافذة منفصلة مرئية
            shell_cmd = f'start "{title}" cmd /k "cd /d {work} && {quoted}"'
            proc = subprocess.Popen(shell_cmd, shell=True, cwd=work)
            return proc.pid

        if sys.platform == "darwin":
            script = f'cd "{work}" && {" ".join(cmd)}; echo; read -p "Enter للإغلاق..."'
            proc = subprocess.Popen(["osascript", "-e", f'tell app "Terminal" to do script "{script}"'])
            return proc.pid

        # Linux — محاولة x-terminal-emulator
        for term in ("x-terminal-emulator", "gnome-terminal", "konsole", "xterm"):
            try:
                proc = subprocess.Popen(
                    [term, "-e", "bash", "-lc", f'cd "{work}" && {" ".join(cmd)}; echo; read -p "Enter..."'],
                    cwd=work,
                )
                return proc.pid
            except FileNotFoundError:
                continue

        proc = subprocess.Popen(cmd, cwd=work)
        return proc.pid
    except Exception as exc:  # noqa: BLE001
        logger.error(f"فشل فتح terminal ({title}): {exc}")
        return None
