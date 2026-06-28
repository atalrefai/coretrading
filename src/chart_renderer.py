"""
chart_renderer.py — تحويل بيانات OHLCV إلى صورة بصرية للتحليل بالرؤية الحاسوبية.
"""

from __future__ import annotations

import io
from typing import Optional

import numpy as np
import pandas as pd

CV2_AVAILABLE = False
try:
    import cv2
    CV2_AVAILABLE = True
except ImportError:
    cv2 = None  # type: ignore

MPL_AVAILABLE = False
try:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.patches import Rectangle

    MPL_AVAILABLE = True
except ImportError:
    plt = None  # type: ignore


def render_candlestick_chart(
    df: pd.DataFrame,
    bars: int = 120,
    width: int = 640,
    height: int = 400,
    show_volume: bool = True,
    ema_periods: Optional[list[int]] = None,
) -> Optional[np.ndarray]:
    """
    رسم شارت شموع يابانية + حجم → مصفوفة RGB (H, W, 3) uint8.
    """
    if not MPL_AVAILABLE or df is None or len(df) < 10:
        return None

    ema_periods = ema_periods or [9, 21, 50]
    chunk = df.tail(bars).copy()
    if len(chunk) < 10:
        return None

    o = chunk["open"].astype(float).values
    h = chunk["high"].astype(float).values
    l = chunk["low"].astype(float).values
    c = chunk["close"].astype(float).values
    n = len(chunk)

    fig_h = height / 100.0
    fig_w = width / 100.0
    if show_volume:
        fig, (ax_price, ax_vol) = plt.subplots(
            2, 1, figsize=(fig_w, fig_h),
            gridspec_kw={"height_ratios": [3, 1]}, sharex=True,
        )
        fig.subplots_adjust(hspace=0.02)
    else:
        fig, ax_price = plt.subplots(figsize=(fig_w, fig_h))
        ax_vol = None

    fig.patch.set_facecolor("#0d1117")
    ax_price.set_facecolor("#0d1117")

    x = np.arange(n)
    body_w = 0.6
    for i in range(n):
        color = "#26a69a" if c[i] >= o[i] else "#ef5350"
        ax_price.plot([x[i], x[i]], [l[i], h[i]], color=color, linewidth=0.8)
        bottom = min(o[i], c[i])
        height_body = abs(c[i] - o[i]) or (h[i] - l[i]) * 0.01
        ax_price.add_patch(
            Rectangle((x[i] - body_w / 2, bottom), body_w, height_body,
                      facecolor=color, edgecolor=color, linewidth=0.5)
        )

    close_s = pd.Series(c)
    ema_colors = ["#f59e0b", "#3b82f6", "#a78bfa"]
    for j, period in enumerate(ema_periods):
        if len(close_s) >= period:
            ema = close_s.ewm(span=period, adjust=False).mean().values
            ax_price.plot(x, ema, color=ema_colors[j % len(ema_colors)],
                          linewidth=1.0, alpha=0.85, label=f"EMA{period}")

    if show_volume and ax_vol is not None:
        ax_vol.set_facecolor("#0d1117")
        vol = chunk["tick_volume"].astype(float).values if "tick_volume" in chunk.columns else np.ones(n)
        vol_colors = ["#26a69a" if c[i] >= o[i] else "#ef5350" for i in range(n)]
        ax_vol.bar(x, vol, width=body_w, color=vol_colors, alpha=0.7)
        ax_vol.set_ylabel("Vol", color="#8b949e", fontsize=7)
        ax_vol.tick_params(colors="#8b949e", labelsize=6)

    ax_price.tick_params(colors="#8b949e", labelsize=6)
    ax_price.set_xlim(-0.5, n - 0.5)
    for spine in ax_price.spines.values():
        spine.set_color("#30363d")
    if ax_vol:
        for spine in ax_vol.spines.values():
            spine.set_color("#30363d")

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=100, facecolor=fig.get_facecolor(),
                edgecolor="none", bbox_inches="tight", pad_inches=0.05)
    plt.close(fig)
    buf.seek(0)

    if CV2_AVAILABLE:
        arr = np.frombuffer(buf.getvalue(), dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is not None:
            return cv2.cvtColor(img, cv2.COLOR_BGR2RGB)

    try:
        from PIL import Image
        img = Image.open(buf).convert("RGB")
        return np.array(img)
    except ImportError:
        return None


def build_price_matrix(
    df: pd.DataFrame,
    bars: int = 120,
    price_bins: int = 64,
) -> Optional[np.ndarray]:
    """
    تمثيل بصري رقمي: مصفوفة (price_bins × time) — شموع كمناطق سوداء على خلفية.
    يُستخدم لاكتشاف الأنماط الهندسية بدون matplotlib.
    """
    chunk = df.tail(bars)
    if len(chunk) < 10:
        return None

    lo = float(chunk["low"].min())
    hi = float(chunk["high"].max())
    if hi <= lo:
        return None

    matrix = np.zeros((price_bins, len(chunk)), dtype=np.float32)
    for t, (_, row) in enumerate(chunk.iterrows()):
        o, h, l, c = float(row["open"]), float(row["high"]), float(row["low"]), float(row["close"])
        def _y(p):
            return int((p - lo) / (hi - lo) * (price_bins - 1))

        y_lo, y_hi = _y(l), _y(h)
        y_o, y_c = _y(o), _y(c)
        matrix[y_lo:y_hi + 1, t] = 0.35
        y_body_lo, y_body_hi = min(y_o, y_c), max(y_o, y_c)
        matrix[y_body_lo:y_body_hi + 1, t] = 1.0

    return matrix
