"""
projection_tracker.py — تتبع توقعات السعر المستقبلي، المقارنة بالواقع، والتعلم التكراري.
"""

from __future__ import annotations

import copy
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

import pandas as pd
from loguru import logger

from src.json_utils import json_safe

ROOT = Path(__file__).parent.parent
PROJECTION_STORE = ROOT / "data" / "projection_history.json"

DEFAULT_SETTINGS = {
    "ohlc_tolerance_pct": 0.003,
    "match_win_threshold": 0.65,
    "max_records": 500,
    "max_improvements": 200,
}


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _clamp(v: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, v))


def _candle_direction(c: dict) -> str:
    o, cl = float(c["open"]), float(c["close"])
    body = abs(cl - o)
    if body < 1e-12:
        return "neutral"
    return "bullish" if cl > o else "bearish"


def _candle_shape(c: dict) -> dict:
    o, h, l, cl = float(c["open"]), float(c["high"]), float(c["low"]), float(c["close"])
    rng = max(h - l, 1e-12)
    body = abs(cl - o)
    upper = h - max(o, cl)
    lower = min(o, cl) - l
    return {
        "body_ratio": body / rng,
        "upper_wick_ratio": upper / rng,
        "lower_wick_ratio": lower / rng,
    }


def compare_candles(
    predicted: dict,
    actual: dict,
    atr: float = 0.0,
    tolerance_pct: float = 0.003,
) -> dict:
    """مقارنة شمعة متوقعة مع شمعة فعلية (اتجاه + شكل + OHLC)."""
    ref = float(actual.get("close") or actual.get("open") or 1.0)
    tol = max(ref * tolerance_pct, float(atr or 0) * 0.35, ref * 0.0005)

    pred_dir = _candle_direction(predicted)
    act_dir = _candle_direction(actual)
    dir_match = pred_dir == act_dir

    ohlc_errors = {
        k: abs(float(predicted[k]) - float(actual[k]))
        for k in ("open", "high", "low", "close")
    }
    ohlc_match = all(v <= tol for v in ohlc_errors.values())
    ohlc_score = sum(max(0.0, 1.0 - v / tol) for v in ohlc_errors.values()) / 4.0

    pred_shape = _candle_shape(predicted)
    act_shape = _candle_shape(actual)
    shape_diff = sum(abs(pred_shape[k] - act_shape[k]) for k in pred_shape) / 3.0
    shape_score = max(0.0, 1.0 - shape_diff)

    match_score = (
        (0.35 if dir_match else 0.0)
        + 0.35 * ohlc_score
        + 0.30 * shape_score
    )
    win_threshold = DEFAULT_SETTINGS["match_win_threshold"]
    won = match_score >= win_threshold and dir_match

    return {
        "match_score": round(match_score, 4),
        "won": won,
        "direction_match": dir_match,
        "ohlc_match": ohlc_match,
        "shape_score": round(shape_score, 4),
        "ohlc_score": round(ohlc_score, 4),
        "ohlc_errors": {k: round(v, 6) for k, v in ohlc_errors.items()},
        "tolerance": round(tol, 6),
        "predicted_direction": pred_dir,
        "actual_direction": act_dir,
        "predicted_shape": pred_shape,
        "actual_shape": act_shape,
    }


class ProjectionTracker:
    """حفظ التوقعات، مقارنتها بالواقع، وتعديل معاملات النموذج تكرارياً."""

    def __init__(self, path: Path = PROJECTION_STORE, config: Optional[dict] = None) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        cfg = (config or {}).get("projection_tracker", {})
        self.settings = {**DEFAULT_SETTINGS, **cfg.get("settings", {})}
        self._lock = threading.RLock()
        self._data = self._load()

    def _load(self) -> dict:
        if self.path.exists():
            try:
                import json
                with open(self.path, "r", encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                pass
        return {
            "version": 1,
            "model_state": {
                "direction_bias": 0.0,
                "volatility_scale": 1.0,
                "noise_scale": 1.0,
                "atr_move_scale": 1.0,
                "wins": 0,
                "losses": 0,
                "partial": 0,
                "total_comparisons": 0,
                "rolling_accuracy": 0.5,
            },
            "improvements": [],
            "performance_timeline": [],
            "predictions": [],
            "active": {},
        }

    def _save(self) -> None:
        import json
        with self._lock:
            with open(self.path, "w", encoding="utf-8") as f:
                json.dump(json_safe(self._data), f, ensure_ascii=False, indent=2)

    def get_model_params(self) -> dict:
        with self._lock:
            return copy.deepcopy(self._data.get("model_state", {}))

    def get_historical_accuracy(self) -> Optional[float]:
        with self._lock:
            ms = self._data.get("model_state", {})
            total = int(ms.get("wins", 0)) + int(ms.get("losses", 0))
            if total < 3:
                return None
            return round(ms.get("wins", 0) / max(total, 1), 4)

    def get_status(self) -> dict:
        with self._lock:
            ms = self._data.get("model_state", {})
            preds = self._data.get("predictions", [])
            pending = sum(1 for p in preds if p.get("status") == "pending")
            evaluated = sum(1 for p in preds if p.get("status") == "evaluated")
            return {
                "total_predictions": len(preds),
                "pending": pending,
                "evaluated": evaluated,
                "model_state": copy.deepcopy(ms),
                "historical_accuracy": self.get_historical_accuracy(),
                "improvements_count": len(self._data.get("improvements", [])),
                "active_keys": list(self._data.get("active", {}).keys()),
            }

    def _active_key(self, symbol: str, timeframe: str) -> str:
        return f"{symbol}|{timeframe}"

    def record_prediction(
        self,
        symbol: str,
        timeframe: str,
        projection: dict,
        *,
        prediction_type: str = "analysis",
        source_version: Optional[int] = None,
    ) -> dict:
        """حفظ توقع جديد مع البيانات التاريخية وإصدارات سابقة."""
        if not projection or not projection.get("enabled"):
            return {"skipped": True, "reason": "projection_disabled"}

        chart = projection.get("chart_data") or {}
        historical = chart.get("historical") or []
        projected_rows = chart.get("projected") or []
        candles = projection.get("candles") or []

        key = self._active_key(symbol, timeframe)
        with self._lock:
            prev_active = self._data.get("active", {}).get(key)
            version = 1
            if prev_active:
                version = int(prev_active.get("version", 1)) + 1
                for p in self._data["predictions"]:
                    if p.get("id") == prev_active.get("id"):
                        p["superseded_by_version"] = version
                        p["superseded_at"] = _now_iso()
                        break

            pred_id = str(uuid.uuid4())[:12]
            record = {
                "id": pred_id,
                "version": version,
                "parent_version": source_version or (prev_active.get("version") if prev_active else None),
                "symbol": symbol,
                "timeframe": timeframe,
                "prediction_type": prediction_type,
                "created_at": _now_iso(),
                "base_timestamp": chart.get("separator_label") or (historical[-1]["datetime"] if historical else ""),
                "current_price": projection.get("current_price"),
                "confidence_score": projection.get("confidence_score"),
                "historical_candles": copy.deepcopy(historical),
                "predicted_candles": copy.deepcopy(projected_rows or candles),
                "candles_meta": copy.deepcopy(candles),
                "chart_data": {
                    "timeframe": timeframe,
                    "historical_count": len(historical),
                    "projected_count": len(projected_rows or candles),
                },
                "factors_used": projection.get("factors_used") or [],
                "prediction_explanation": projection.get("prediction_explanation", ""),
                "model_params": self.get_model_params(),
                "status": "pending",
                "comparisons": [],
                "overall_result": "pending",
                "match_score": None,
                "corrections": [],
                "model_improvements": [],
            }

            for i, pc in enumerate(record["predicted_candles"]):
                record["comparisons"].append({
                    "candle_index": i + 1,
                    "target_datetime": pc.get("datetime"),
                    "predicted": {
                        "open": pc.get("open"),
                        "high": pc.get("high"),
                        "low": pc.get("low"),
                        "close": pc.get("close"),
                    },
                    "actual": None,
                    "evaluated": False,
                    "won": None,
                    "match_score": None,
                    "details": None,
                })

            self._data["predictions"].append(record)
            self._data["active"][key] = {"id": pred_id, "version": version, "created_at": record["created_at"]}

            max_rec = int(self.settings.get("max_records", 500))
            if len(self._data["predictions"]) > max_rec:
                self._data["predictions"] = self._data["predictions"][-max_rec:]

            self._save()
            return {"id": pred_id, "version": version, "symbol": symbol, "timeframe": timeframe}

    def evaluate_pending(self, symbol: str, timeframe: str, df: pd.DataFrame) -> list[dict]:
        """مقارنة التوقعات المعلّقة مع الشموع الفعلية الجديدة."""
        if df is None or len(df) < 1:
            return []

        key = self._active_key(symbol, timeframe)
        results = []
        with self._lock:
            active = self._data.get("active", {}).get(key)
            if not active:
                return []

            pred = next((p for p in self._data["predictions"] if p.get("id") == active["id"]), None)
            if not pred or pred.get("status") == "evaluated":
                return []

            atr = 0.0
            if "ATR" in df.columns:
                try:
                    atr = float(df["ATR"].iloc[-1])
                except (TypeError, ValueError, IndexError):
                    atr = float(df["close"].iloc[-1]) * 0.002
            else:
                atr = float(df["close"].iloc[-1]) * 0.002

            actual_by_ts = {}
            for ts, row in df.iterrows():
                key = str(ts)
                bar = {
                    "datetime": key,
                    "open": round(float(row["open"]), 5),
                    "high": round(float(row["high"]), 5),
                    "low": round(float(row["low"]), 5),
                    "close": round(float(row["close"]), 5),
                }
                actual_by_ts[key] = bar
                try:
                    norm = pd.to_datetime(ts).strftime("%Y-%m-%d %H:%M:%S")
                    actual_by_ts[norm] = bar
                except (TypeError, ValueError):
                    pass

            tolerance = float(self.settings.get("ohlc_tolerance_pct", 0.003))
            newly_evaluated = []

            for comp in pred.get("comparisons", []):
                if comp.get("evaluated"):
                    continue
                target = comp.get("target_datetime")
                actual = actual_by_ts.get(str(target))
                if not actual:
                    for ts_key, bar in actual_by_ts.items():
                        if str(target)[:16] in ts_key or ts_key[:16] in str(target):
                            actual = bar
                            break
                if not actual:
                    continue

                details = compare_candles(
                    comp["predicted"], actual, atr=atr, tolerance_pct=tolerance,
                )
                comp["actual"] = actual
                comp["evaluated"] = True
                comp["won"] = details["won"]
                comp["match_score"] = details["match_score"]
                comp["details"] = details
                comp["evaluated_at"] = _now_iso()
                newly_evaluated.append(comp)

                if details["won"]:
                    self._reinforce_win(details)
                else:
                    corrections = self._apply_correction(details, pred)
                    pred["corrections"].extend(corrections)
                    comp["corrections"] = corrections

            if newly_evaluated:
                evaluated = [c for c in pred["comparisons"] if c.get("evaluated")]
                pending_left = [c for c in pred["comparisons"] if not c.get("evaluated")]
                if evaluated:
                    avg_score = sum(c["match_score"] or 0 for c in evaluated) / len(evaluated)
                    pred["match_score"] = round(avg_score, 4)
                wins = sum(1 for c in evaluated if c.get("won"))
                losses = sum(1 for c in evaluated if c.get("evaluated") and not c.get("won"))

                if not pending_left and evaluated:
                    pred["status"] = "evaluated"
                    if wins == len(evaluated):
                        pred["overall_result"] = "win"
                    elif losses == len(evaluated):
                        pred["overall_result"] = "loss"
                    else:
                        pred["overall_result"] = "partial"
                    self._update_performance_timeline(pred)
                elif evaluated:
                    pred["status"] = "partial"
                    pred["overall_result"] = "partial"

                results.extend(newly_evaluated)
                self._save()

        return results

    def _reinforce_win(self, details: dict) -> None:
        ms = self._data["model_state"]
        ms["wins"] = int(ms.get("wins", 0)) + 1
        ms["total_comparisons"] = int(ms.get("total_comparisons", 0)) + 1
        act_dir = details.get("actual_direction")
        bias = float(ms.get("direction_bias", 0))
        if act_dir == "bullish":
            bias += 0.02
        elif act_dir == "bearish":
            bias -= 0.02
        ms["direction_bias"] = round(_clamp(bias, -0.35, 0.35), 4)
        total = ms["wins"] + ms.get("losses", 0)
        ms["rolling_accuracy"] = round(ms["wins"] / max(total, 1), 4)

        imp = {
            "at": _now_iso(),
            "type": "positive_training",
            "category": "data_weights",
            "description": f"تعزيز اتجاه {act_dir} بعد توقع رابح (درجة {details['match_score']:.0%})",
            "changes": {"direction_bias": ms["direction_bias"]},
        }
        self._data["improvements"].append(imp)
        self._trim_improvements()

    def _apply_correction(self, details: dict, pred: dict) -> list[dict]:
        ms = self._data["model_state"]
        ms["losses"] = int(ms.get("losses", 0)) + 1
        ms["total_comparisons"] = int(ms.get("total_comparisons", 0)) + 1
        corrections = []
        act_dir = details.get("actual_direction")
        pred_dir = details.get("predicted_direction")

        if not details.get("direction_match"):
            bias = float(ms.get("direction_bias", 0))
            if act_dir == "bullish":
                bias += 0.04
            elif act_dir == "bearish":
                bias -= 0.04
            ms["direction_bias"] = round(_clamp(bias, -0.35, 0.35), 4)
            corrections.append({
                "type": "algorithm",
                "field": "direction_bias",
                "reason": f"تصحيح اتجاه: متوقع {pred_dir} / فعلي {act_dir}",
                "new_value": ms["direction_bias"],
            })

        if details.get("shape_score", 1) < 0.5:
            noise = float(ms.get("noise_scale", 1.0)) * 1.05
            ms["noise_scale"] = round(_clamp(noise, 0.5, 2.0), 4)
            corrections.append({
                "type": "algorithm",
                "field": "noise_scale",
                "reason": "تصحيح شكل الشمعة — زيادة هامش الذيل",
                "new_value": ms["noise_scale"],
            })

        if details.get("ohlc_score", 1) < 0.45:
            move = float(ms.get("atr_move_scale", 1.0)) * 0.95
            ms["atr_move_scale"] = round(_clamp(move, 0.5, 1.5), 4)
            corrections.append({
                "type": "entry_criteria",
                "field": "atr_move_scale",
                "reason": "تصحيح حجم الحركة المتوقعة",
                "new_value": ms["atr_move_scale"],
            })

        if details.get("ohlc_errors", {}).get("close", 0) > details.get("tolerance", 0):
            vol = float(ms.get("volatility_scale", 1.0))
            if act_dir == pred_dir:
                vol *= 1.03
            else:
                vol *= 0.97
            ms["volatility_scale"] = round(_clamp(vol, 0.6, 1.8), 4)
            corrections.append({
                "type": "data_weights",
                "field": "volatility_scale",
                "reason": "معايرة عامل التذبذب بعد خطأ إغلاق",
                "new_value": ms["volatility_scale"],
            })

        total = ms["wins"] + ms["losses"]
        ms["rolling_accuracy"] = round(ms["wins"] / max(total, 1), 4)

        for c in corrections:
            imp = {
                "at": _now_iso(),
                "type": "correction",
                "category": c["type"],
                "prediction_id": pred.get("id"),
                "description": c["reason"],
                "changes": {c["field"]: c["new_value"]},
            }
            self._data["improvements"].append(imp)
            pred["model_improvements"].append(imp)

        self._trim_improvements()
        return corrections

    def _trim_improvements(self) -> None:
        max_imp = int(self.settings.get("max_improvements", 200))
        if len(self._data["improvements"]) > max_imp:
            self._data["improvements"] = self._data["improvements"][-max_imp:]

    def _update_performance_timeline(self, pred: dict) -> None:
        ms = self._data["model_state"]
        entry = {
            "at": _now_iso(),
            "prediction_id": pred.get("id"),
            "symbol": pred.get("symbol"),
            "timeframe": pred.get("timeframe"),
            "result": pred.get("overall_result"),
            "match_score": pred.get("match_score"),
            "accuracy": ms.get("rolling_accuracy"),
            "wins": ms.get("wins"),
            "losses": ms.get("losses"),
        }
        self._data["performance_timeline"].append(entry)
        if len(self._data["performance_timeline"]) > 300:
            self._data["performance_timeline"] = self._data["performance_timeline"][-300:]

    def get_history(
        self,
        *,
        symbol: Optional[str] = None,
        timeframe: Optional[str] = None,
        date_from: Optional[str] = None,
        date_to: Optional[str] = None,
        result: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> dict:
        with self._lock:
            preds = list(self._data.get("predictions", []))
            improvements = list(self._data.get("improvements", []))
            timeline = list(self._data.get("performance_timeline", []))
            model_state = copy.deepcopy(self._data.get("model_state", {}))

        if symbol:
            preds = [p for p in preds if p.get("symbol") == symbol]
        if timeframe:
            preds = [p for p in preds if p.get("timeframe") == timeframe]
        if result:
            preds = [p for p in preds if p.get("overall_result") == result]
        if status:
            preds = [p for p in preds if p.get("status") == status]
        if date_from:
            preds = [p for p in preds if (p.get("created_at") or "") >= date_from]
        if date_to:
            preds = [p for p in preds if (p.get("created_at") or "") <= date_to]

        preds.sort(key=lambda p: p.get("created_at", ""), reverse=True)
        total_count = len(preds)
        limit = max(1, int(limit))
        offset = max(0, int(offset))
        page_preds = preds[offset:offset + limit]
        total_pages = max(1, (total_count + limit - 1) // limit) if total_count else 1

        return {
            "predictions": page_preds,
            "improvements": improvements[-50:],
            "performance_timeline": timeline,
            "model_state": model_state,
            "summary": self._build_summary(preds, model_state),
            "pagination": {
                "total": total_count,
                "offset": offset,
                "limit": limit,
                "page": (offset // limit) + 1 if total_count else 1,
                "total_pages": total_pages,
            },
        }

    def _build_summary(self, preds: list, model_state: dict) -> dict:
        evaluated = [p for p in preds if p.get("status") in ("evaluated", "partial")]
        wins = sum(1 for p in evaluated if p.get("overall_result") == "win")
        losses = sum(1 for p in evaluated if p.get("overall_result") == "loss")
        partial = sum(1 for p in evaluated if p.get("overall_result") == "partial")
        scores = [p["match_score"] for p in evaluated if p.get("match_score") is not None]
        return {
            "total_shown": len(preds),
            "evaluated": len(evaluated),
            "wins": wins,
            "losses": losses,
            "partial": partial,
            "avg_match_score": round(sum(scores) / len(scores), 4) if scores else None,
            "rolling_accuracy": model_state.get("rolling_accuracy"),
            "model_wins": model_state.get("wins"),
            "model_losses": model_state.get("losses"),
        }

    def delete_predictions(self, ids: list[str]) -> dict:
        """حذف توقعات محددة بالمعرّف."""
        if not ids:
            return {"deleted": 0, "ids": []}
        id_set = {i for i in ids if i}
        with self._lock:
            before = len(self._data.get("predictions", []))
            self._data["predictions"] = [
                p for p in self._data.get("predictions", []) if p.get("id") not in id_set
            ]
            deleted = before - len(self._data["predictions"])

            active = self._data.get("active", {})
            for key, val in list(active.items()):
                if val.get("id") in id_set:
                    del active[key]

            self._data["performance_timeline"] = [
                e for e in self._data.get("performance_timeline", [])
                if e.get("prediction_id") not in id_set
            ]
            self._data["improvements"] = [
                e for e in self._data.get("improvements", [])
                if e.get("prediction_id") not in id_set
            ]
            self._save()
        return {"deleted": deleted, "ids": list(id_set)}

    def delete_all_predictions(self) -> dict:
        """حذف جميع التوقعات."""
        with self._lock:
            count = len(self._data.get("predictions", []))
            self._data["predictions"] = []
            self._data["active"] = {}
            self._data["performance_timeline"] = []
            self._data["improvements"] = [
                e for e in self._data.get("improvements", [])
                if not e.get("prediction_id")
            ]
            self._save()
        return {"deleted": count, "all": True}

    def get_performance_chart(self, days: int = 30) -> dict:
        with self._lock:
            timeline = list(self._data.get("performance_timeline", []))

        cutoff = datetime.now() - timedelta(days=days)
        points = []
        for entry in timeline:
            try:
                ts = datetime.fromisoformat(entry["at"])
            except (TypeError, ValueError):
                continue
            if ts < cutoff:
                continue
            points.append({
                "date": entry["at"][:10],
                "datetime": entry["at"],
                "accuracy": entry.get("accuracy"),
                "match_score": entry.get("match_score"),
                "result": entry.get("result"),
                "symbol": entry.get("symbol"),
                "timeframe": entry.get("timeframe"),
            })

        by_date: dict[str, list] = {}
        for pt in points:
            by_date.setdefault(pt["date"], []).append(pt)

        series = []
        for date_key in sorted(by_date.keys()):
            items = by_date[date_key]
            accs = [i["accuracy"] for i in items if i.get("accuracy") is not None]
            scores = [i["match_score"] for i in items if i.get("match_score") is not None]
            series.append({
                "date": date_key,
                "accuracy": round(sum(accs) / len(accs), 4) if accs else None,
                "avg_match_score": round(sum(scores) / len(scores), 4) if scores else None,
                "count": len(items),
            })

        return {"series": series, "points": points}


_tracker: Optional[ProjectionTracker] = None
_tracker_lock = threading.Lock()


def get_projection_tracker(config: Optional[dict] = None) -> ProjectionTracker:
    global _tracker
    with _tracker_lock:
        if _tracker is None:
            _tracker = ProjectionTracker(config=config)
        return _tracker
