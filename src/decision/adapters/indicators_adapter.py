"""indicators_adapter — تجميع أصوات المؤشرات الفنية."""

from __future__ import annotations

import time

from src.decision.contracts import DecisionContext, ExpertEvidence
from src.decision.calibration_store import calibrate_with_store
from src.decision.evidence_normalizer import action_to_probabilities
from src.indicators import row_scalar


def indicators_expert(ctx: DecisionContext) -> ExpertEvidence:
    t0 = time.time()
    row = ctx.row
    if row is None:
        return ExpertEvidence(engine_id="indicators", enabled=False, quality=0.0)

    from src.market_intelligence import build_indicator_panel

    df = ctx.df
    if df is None:
        return ExpertEvidence(engine_id="indicators", enabled=False, quality=0.0)

    panel = build_indicator_panel(row, df)
    buy = sell = neutral = 0
    for item in panel:
        sig = item.get("signal", "NEUTRAL")
        if sig == "BUY":
            buy += 1
        elif sig == "SELL":
            sell += 1
        else:
            neutral += 1

    total = buy + sell + neutral or 1
    buy_pct = buy / total
    sell_pct = sell / total

    adx = row_scalar(row, "ADX")
    if adx < 18 and buy > 0 and sell > 0:
        return ExpertEvidence(
            engine_id="indicators",
            action="HOLD",
            raw_confidence=0.35,
            calibrated_confidence=0.35,
            probabilities={"BUY": 0.33, "SELL": 0.33, "HOLD": 0.34},
            reasons=[{"source": "Indicators", "reason": "ADX ضعيف — مؤشرات غير موثوقة", "weight": 0}],
            features={"buy_pct": buy_pct, "sell_pct": sell_pct, "adx": adx},
            quality=0.4,
            enabled=True,
        )

    if buy_pct > sell_pct + 0.08:
        action = "BUY"
        conf = min(0.85, 0.45 + buy_pct * 0.5)
    elif sell_pct > buy_pct + 0.08:
        action = "SELL"
        conf = min(0.85, 0.45 + sell_pct * 0.5)
    else:
        action = "HOLD"
        conf = 0.45

    calibrated = calibrate_with_store("indicators", conf, ctx.config)
    probs = action_to_probabilities(action, calibrated)

    return ExpertEvidence(
        engine_id="indicators",
        action=action,
        raw_confidence=round(conf, 4),
        calibrated_confidence=calibrated,
        probabilities=probs,
        reasons=[{
            "source": "Indicators",
            "reason": f"{buy} صاعد / {sell} هابط / {neutral} محايد من {total} مؤشر",
            "weight": calibrated,
        }],
        features={
            "buy_count": buy,
            "sell_count": sell,
            "neutral_count": neutral,
            "buy_pct": round(buy_pct, 3),
            "sell_pct": round(sell_pct, 3),
        },
        quality=0.75 if adx >= 20 else 0.55,
        latency_ms=int((time.time() - t0) * 1000),
        enabled=True,
    )
