"""cnn_adapter — خبير CNN مستقل في إجماع ZCTE.

يجمع شبكتي CNN في صوت واحد قابل للوزن والتتبّع داخل محرك القرار:
  • ML Deep CNN (Conv1d): يُستخرَج صوته من ml_signal["votes"] (model == "cnn").
  • Chart-Vision CNN (Conv2d): يُستخرَج من vision_signal["cnn"] عند تفعيل use_cnn.

قبل هذا الخبير كان صوت الـ CNN يذوب داخل majority_vote ويُدمَج تحت اسم "ml"
بلا وزن ولا تتبّع منفصل. الآن أصبح للـ CNN وزن أساس وموثوقية ديناميكية خاصة.
"""

from __future__ import annotations

import time

from src.decision.calibration_store import calibrate_with_store
from src.decision.contracts import DecisionContext, ExpertEvidence
from src.decision.evidence_normalizer import action_to_probabilities


def _extract_ml_cnn(ml_signal: dict | None) -> tuple[str, float] | None:
    if not ml_signal or not ml_signal.get("enabled"):
        return None
    for v in ml_signal.get("votes", []) or []:
        if v.get("model") == "cnn" and v.get("signal") in ("BUY", "SELL", "HOLD"):
            return v["signal"], float(v.get("confidence", 0) or 0)
    return None


def _extract_vision_cnn(vision_signal: dict | None) -> tuple[str, float] | None:
    if not vision_signal:
        return None
    cnn = vision_signal.get("cnn")
    if not cnn or cnn.get("signal") not in ("BUY", "SELL", "HOLD"):
        return None
    return cnn["signal"], float(cnn.get("confidence", 0) or 0)


def cnn_expert(ctx: DecisionContext) -> ExpertEvidence:
    t0 = time.time()
    ml_cnn = _extract_ml_cnn(ctx.ml_signal)
    vis_cnn = _extract_vision_cnn(ctx.vision_signal)

    sources: list[dict] = []
    if ml_cnn:
        sources.append({"name": "ml_cnn", "signal": ml_cnn[0], "confidence": ml_cnn[1]})
    if vis_cnn:
        sources.append({"name": "vision_cnn", "signal": vis_cnn[0], "confidence": vis_cnn[1]})

    if not sources:
        return ExpertEvidence(engine_id="cnn", enabled=False, quality=0.0)

    # دمج: ترجيح بالثقة لكل اتجاه؛ عند الاتفاق تُعزَّز الثقة قليلاً
    scores = {"BUY": 0.0, "SELL": 0.0, "HOLD": 0.0}
    for s in sources:
        scores[s["signal"]] += max(0.0, s["confidence"])
    action = max(scores, key=scores.get)
    total = sum(scores.values()) or 1.0
    raw = scores[action] / total
    if len(sources) >= 2 and len({s["signal"] for s in sources}) == 1 and action != "HOLD":
        raw = min(1.0, raw * 1.12)

    calibrated = calibrate_with_store("cnn", raw, ctx.config)
    probs = action_to_probabilities(action, calibrated)

    return ExpertEvidence(
        engine_id="cnn",
        action=action,
        raw_confidence=round(raw, 4),
        calibrated_confidence=calibrated,
        probabilities=probs,
        reasons=[{
            "source": "CNN",
            "reason": " + ".join(f"{s['name']}:{s['signal']}({s['confidence']:.0%})" for s in sources),
            "weight": calibrated,
        }],
        features={"sources": sources},
        quality=0.8 if len(sources) >= 2 else 0.65,
        latency_ms=int((time.time() - t0) * 1000),
        enabled=True,
    )
