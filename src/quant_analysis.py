"""
quant_analysis.py — محرّك التحليل الكمّي المتقدّم (Advanced Quantitative Analysis Engine)
=========================================================================================

طبقة تحليل إحصائي/رياضي علمية تُضاف فوق محرّكي LLM و ATIE لرفع دقة الإشارات وتقدير
الاحتمالات بطريقة مُعايَرة بدل القيم الثابتة.

المكوّنات:

التحليل الإحصائي:
  - Probability Analysis            (تحليل الاحتمالات من توزيع العوائد)
  - Bayesian Inference              (تحديث بايزي للاحتمال البعدي للصعود)
  - Conditional Probability         (احتمالات شرطية من السلوك التاريخي)
  - Statistical Significance Testing(اختبار دلالة معدّل النجاح: ذو الحدّين + z)
  - Confidence Intervals            (فترات ثقة Wilson للنِّسَب)
  - Monte Carlo Simulation          (محاكاة مسارات لتقدير P(TP قبل SL))
  - Distribution Analysis           (الالتواء/التفرطح/الطبيعية/VaR/CVaR)
  - Outlier Detection               (z-score + IQR)

التحليل الرياضي:
  - Time Series Analysis            (ارتباط ذاتي + سكون + اتجاه انحداري)
  - Regression Models               (انحدار خطّي للاتجاه + R²)
  - Correlation Analysis            (ارتباط المؤشرات بالعائد المستقبلي + دلالة)
  - Volatility Modeling             (Realized / EWMA / Parkinson + تنبؤ)
  - Market Regime Detection         (Hurst + ADX + التذبذب)
  - Pattern Scoring Algorithms      (تقييم احتمالي للأنماط)
  - Signal Quality Scoring          (درجة جودة الإشارة 0-100)
  - Risk-Reward Optimization        (Kelly + مضاعفات SL/TP المُحسّنة)

الاستخدام:
    from src.quant_analysis import QuantAnalysisEngine
    report = QuantAnalysisEngine().analyze(df, signal=signal, atie_report=atie_report)
"""

from __future__ import annotations

import math
from typing import Optional

import numpy as np
import pandas as pd

try:  # scipy متاح في requirements لكن نبقى دفاعيين
    from scipy import stats as _sps
    _HAS_SCIPY = True
except Exception:  # noqa: BLE001
    _HAS_SCIPY = False


# ───────────────────────── أدوات إحصائية أساسية ─────────────────────────

def _safe_returns(close: np.ndarray) -> np.ndarray:
    """عوائد لوغاريتمية نظيفة."""
    close = np.asarray(close, dtype=float)
    close = close[np.isfinite(close) & (close > 0)]
    if close.size < 3:
        return np.array([])
    r = np.diff(np.log(close))
    return r[np.isfinite(r)]


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float, float]:
    """فترة ثقة Wilson لنِسبة (أدق من الطبيعية عند العيّنات الصغيرة).

    تُعيد (التقدير، الحد الأدنى، الحد الأعلى).
    """
    if n <= 0:
        return 0.5, 0.0, 1.0
    p = successes / n
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt((p * (1 - p) + z * z / (4 * n)) / n) / denom
    return p, max(0.0, center - margin), min(1.0, center + margin)


def binomial_significance(successes: int, n: int, p0: float = 0.5) -> dict:
    """اختبار دلالة معدّل النجاح مقابل فرضية الصدفة p0=0.5."""
    if n == 0:
        return {"p_value": 1.0, "significant": False, "z": 0.0}
    phat = successes / n
    se = math.sqrt(p0 * (1 - p0) / n)
    z = (phat - p0) / se if se > 0 else 0.0
    if _HAS_SCIPY:
        try:
            p_value = float(_sps.binomtest(successes, n, p0).pvalue)
        except Exception:  # noqa: BLE001
            p_value = 2 * (1 - _normal_cdf(abs(z)))
    else:
        p_value = 2 * (1 - _normal_cdf(abs(z)))
    return {"p_value": round(p_value, 4), "significant": p_value < 0.05, "z": round(z, 3)}


def _normal_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


def hurst_exponent(series: np.ndarray) -> float:
    """أُسّ Hurst عبر تحليل R/S.

    > 0.5 سلوك اتجاهي (persistent) · ≈ 0.5 عشوائي · < 0.5 ارتدادي (mean-reverting).
    """
    series = np.asarray(series, dtype=float)
    series = series[np.isfinite(series)]
    n = series.size
    if n < 20:
        return 0.5
    max_lag = min(20, n // 2)
    lags = range(2, max_lag)
    tau = []
    for lag in lags:
        diff = series[lag:] - series[:-lag]
        std = np.std(diff)
        tau.append(std if std > 0 else 1e-9)
    try:
        poly = np.polyfit(np.log(list(lags)), np.log(tau), 1)
        return float(np.clip(poly[0], 0.0, 1.0))
    except Exception:  # noqa: BLE001
        return 0.5


# ───────────────────────── المحرّك الرئيسي ─────────────────────────

class QuantAnalysisEngine:
    """محرّك التحليل الكمّي المتقدّم."""

    def __init__(self, mc_paths: int = 2000, horizon_bars: int = 12, seed: int = 42):
        self.mc_paths = mc_paths
        self.horizon_bars = horizon_bars
        self._rng = np.random.default_rng(seed)

    # ---------- نقطة الدخول ----------
    def analyze(
        self,
        df: pd.DataFrame,
        signal: Optional[dict] = None,
        atie_report: Optional[dict] = None,
        knowledge: Optional[dict] = None,
    ) -> dict:
        """تحليل كمّي شامل. يُعيد قاموساً مُنظّماً جاهزاً للدمج والعرض."""
        if df is None or len(df) < 30:
            return {"enabled": False, "reason": "بيانات غير كافية للتحليل الكمّي"}

        close = df["close"].to_numpy(dtype=float)
        returns = _safe_returns(close)
        if returns.size < 10:
            return {"enabled": False, "reason": "عوائد غير كافية"}

        distribution = self._distribution_analysis(returns)
        outliers = self._outlier_detection(returns)
        volatility = self._volatility_modeling(df, returns)
        regime = self._regime_detection(df, close, returns, volatility)
        time_series = self._time_series_analysis(close, returns)
        correlation = self._correlation_analysis(df)
        conditional = self._conditional_probabilities(df)
        bayesian = self._bayesian_inference(df, conditional, knowledge)
        monte_carlo = self._monte_carlo(close, returns, signal, atie_report, volatility)
        significance = self._significance_from_knowledge(knowledge)
        rr = self._risk_reward_optimization(monte_carlo, volatility, df)
        quality = self._signal_quality_score(
            signal, atie_report, bayesian, monte_carlo, regime,
            distribution, significance, correlation,
        )

        final_prob, direction = self._fuse_probability(bayesian, monte_carlo, quality)

        return {
            "enabled": True,
            "distribution": distribution,
            "outliers": outliers,
            "volatility": volatility,
            "regime": regime,
            "time_series": time_series,
            "correlation": correlation,
            "conditional_probability": conditional,
            "bayesian": bayesian,
            "monte_carlo": monte_carlo,
            "significance": significance,
            "risk_reward": rr,
            "signal_quality": quality,
            "final_probability": final_prob,
            "quant_direction": direction,
            "summary": self._summary_ar(
                direction, final_prob, quality, regime, monte_carlo, bayesian,
            ),
        }

    # ---------- 1. تحليل التوزيع ----------
    def _distribution_analysis(self, returns: np.ndarray) -> dict:
        mean = float(np.mean(returns))
        std = float(np.std(returns, ddof=1)) if returns.size > 1 else 0.0
        skew = float(_sps.skew(returns)) if _HAS_SCIPY else self._skew(returns)
        kurt = float(_sps.kurtosis(returns)) if _HAS_SCIPY else self._kurtosis(returns)

        normality_p = None
        is_normal = None
        if _HAS_SCIPY and returns.size >= 8:
            try:
                normality_p = float(_sps.jarque_bera(returns).pvalue)
                is_normal = normality_p > 0.05
            except Exception:  # noqa: BLE001
                pass

        var95 = float(np.percentile(returns, 5))
        cvar95 = float(returns[returns <= var95].mean()) if np.any(returns <= var95) else var95

        return {
            "mean_return": round(mean, 6),
            "std_return": round(std, 6),
            "skewness": round(skew, 3),
            "kurtosis_excess": round(kurt, 3),
            "normality_p_value": round(normality_p, 4) if normality_p is not None else None,
            "is_normal": is_normal,
            "var_95": round(var95, 6),
            "cvar_95": round(cvar95, 6),
            "tail_risk": "مرتفع" if kurt > 3 else ("متوسط" if kurt > 1 else "منخفض"),
            "bias": "موجب" if skew > 0.2 else ("سالب" if skew < -0.2 else "متماثل"),
        }

    @staticmethod
    def _skew(x: np.ndarray) -> float:
        m = np.mean(x); s = np.std(x)
        return float(np.mean(((x - m) / s) ** 3)) if s > 0 else 0.0

    @staticmethod
    def _kurtosis(x: np.ndarray) -> float:
        m = np.mean(x); s = np.std(x)
        return float(np.mean(((x - m) / s) ** 4) - 3) if s > 0 else 0.0

    # ---------- 2. كشف القيم الشاذّة ----------
    def _outlier_detection(self, returns: np.ndarray) -> dict:
        if returns.size < 5:
            return {"count": 0, "recent_outlier": False}
        mean = np.mean(returns); std = np.std(returns)
        z = (returns - mean) / std if std > 0 else np.zeros_like(returns)
        q1, q3 = np.percentile(returns, [25, 75])
        iqr = q3 - q1
        lo, hi = q1 - 1.5 * iqr, q3 + 1.5 * iqr
        z_out = np.abs(z) > 3
        iqr_out = (returns < lo) | (returns > hi)
        outliers = z_out | iqr_out
        return {
            "count": int(np.sum(outliers)),
            "pct": round(float(np.mean(outliers) * 100), 2),
            "recent_outlier": bool(outliers[-1]),
            "recent_z_score": round(float(z[-1]), 2),
        }

    # ---------- 3. نمذجة التذبذب ----------
    def _volatility_modeling(self, df: pd.DataFrame, returns: np.ndarray) -> dict:
        realized = float(np.std(returns, ddof=1)) if returns.size > 1 else 0.0
        # EWMA (RiskMetrics λ=0.94)
        lam = 0.94
        ewma_var = returns[0] ** 2 if returns.size else 0.0
        for r in returns[1:]:
            ewma_var = lam * ewma_var + (1 - lam) * r * r
        ewma_vol = math.sqrt(ewma_var)

        # Parkinson (يعتمد على المدى High-Low)
        parkinson = None
        if {"high", "low"}.issubset(df.columns):
            hl = np.log(df["high"].to_numpy() / df["low"].to_numpy())
            hl = hl[np.isfinite(hl)][-len(returns):]
            if hl.size:
                parkinson = float(math.sqrt(np.mean(hl ** 2) / (4 * math.log(2))))

        # نسبة التذبذب الحالي للمتوسط التاريخي
        recent = float(np.std(returns[-20:], ddof=1)) if returns.size >= 21 else realized
        vol_ratio = recent / realized if realized > 0 else 1.0
        regime = "مرتفع" if vol_ratio > 1.3 else ("منخفض" if vol_ratio < 0.7 else "طبيعي")

        # تنبؤ بسيط بالتذبّذب (متوسط بين الواقعي وEWMA)
        forecast = (realized + ewma_vol) / 2

        return {
            "realized_vol": round(realized, 6),
            "ewma_vol": round(ewma_vol, 6),
            "parkinson_vol": round(parkinson, 6) if parkinson else None,
            "vol_ratio_recent": round(vol_ratio, 2),
            "vol_regime": regime,
            "forecast_vol": round(forecast, 6),
        }

    # ---------- 4. كشف نظام السوق ----------
    def _regime_detection(self, df, close, returns, volatility) -> dict:
        h = hurst_exponent(close[-100:] if close.size > 100 else close)
        adx = float(df["ADX"].iloc[-2]) if "ADX" in df.columns and len(df) > 2 else None

        if h > 0.58 and (adx is None or adx > 22):
            regime = "اتجاهي (Trending)"
            tradability = "ملائم لإستراتيجيات الاتجاه"
        elif h < 0.45:
            regime = "ارتدادي (Mean-Reverting)"
            tradability = "ملائم لإستراتيجيات الارتداد/النطاق"
        else:
            regime = "عشوائي/نطاقي (Random/Range)"
            tradability = "حذر — لا اتجاه واضح"

        if volatility["vol_regime"] == "مرتفع":
            regime += " · تذبذب مرتفع"

        return {
            "hurst": round(h, 3),
            "adx": round(adx, 1) if adx is not None else None,
            "regime": regime,
            "tradability": tradability,
            "persistence": "اتجاهي" if h > 0.55 else ("ارتدادي" if h < 0.45 else "محايد"),
        }

    # ---------- 5. تحليل السلاسل الزمنية ----------
    def _time_series_analysis(self, close, returns) -> dict:
        # ارتباط ذاتي عند الإزاحة 1
        if returns.size > 2:
            ac1 = float(np.corrcoef(returns[:-1], returns[1:])[0, 1])
        else:
            ac1 = 0.0
        # اتجاه انحداري على آخر 50 شمعة + R²
        n = min(50, close.size)
        y = close[-n:]
        x = np.arange(n)
        slope, r2 = self._linreg(x, y)
        # نسبة التباين (مؤشر سكون مبسّط): Var(k-step)/(k·Var(1-step))
        vr = self._variance_ratio(returns, k=5)
        return {
            "autocorr_lag1": round(ac1, 3),
            "trend_slope": round(slope, 5),
            "trend_r2": round(r2, 3),
            "trend_strength": "قوي" if r2 > 0.6 else ("متوسط" if r2 > 0.3 else "ضعيف"),
            "variance_ratio_5": round(vr, 3),
            "stationarity": "غير ساكنة (اتجاه)" if vr > 1.2 else ("ساكنة/ارتدادية" if vr < 0.8 else "قريبة من العشوائية"),
        }

    @staticmethod
    def _linreg(x, y) -> tuple[float, float]:
        x = np.asarray(x, float); y = np.asarray(y, float)
        if x.size < 2:
            return 0.0, 0.0
        xm, ym = x.mean(), y.mean()
        sxx = np.sum((x - xm) ** 2)
        if sxx == 0:
            return 0.0, 0.0
        slope = np.sum((x - xm) * (y - ym)) / sxx
        yhat = ym + slope * (x - xm)
        ss_res = np.sum((y - yhat) ** 2)
        ss_tot = np.sum((y - ym) ** 2)
        r2 = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0
        return float(slope), float(max(0.0, r2))

    @staticmethod
    def _variance_ratio(returns, k=5) -> float:
        if returns.size < k + 2:
            return 1.0
        var1 = np.var(returns, ddof=1)
        agg = np.add.reduceat(returns, np.arange(0, returns.size - returns.size % k, k))
        vark = np.var(agg, ddof=1)
        return float(vark / (k * var1)) if var1 > 0 else 1.0

    # ---------- 6. تحليل الارتباط مع العائد المستقبلي ----------
    def _correlation_analysis(self, df: pd.DataFrame) -> dict:
        candidates = ["RSI", "MACD_Hist", "ADX", "Volume_Ratio", "BB_Pos",
                      "Momentum", "Trend_Strength", "MFI", "CCI"]
        cols = [c for c in candidates if c in df.columns]
        if not cols or len(df) < 30:
            return {"relations": [], "note": "بيانات غير كافية"}
        fwd = df["close"].shift(-5) / df["close"] - 1  # عائد 5 شموع مستقبلي
        relations = []
        m = len(cols)  # لتصحيح الاختبارات المتعددة (Bonferroni)
        for c in cols:
            s = df[c]
            mask = s.notna() & fwd.notna()
            if mask.sum() < 20:
                continue
            x = s[mask].to_numpy(); y = fwd[mask].to_numpy()
            if np.std(x) == 0:
                continue
            r = float(np.corrcoef(x, y)[0, 1])
            nobs = mask.sum()
            # دلالة الارتباط عبر تحويل t
            t = r * math.sqrt((nobs - 2) / max(1e-9, 1 - r * r))
            p = 2 * (1 - _normal_cdf(abs(t)))
            relations.append({
                "indicator": c,
                "corr": round(r, 3),
                "p_value": round(p, 4),
                "significant": p < (0.05 / m),  # Bonferroni
                "n": int(nobs),
            })
        relations.sort(key=lambda d: abs(d["corr"]), reverse=True)
        return {
            "relations": relations[:6],
            "method": "Pearson + تصحيح Bonferroni للاختبارات المتعددة",
        }

    # ---------- 7. الاحتمالات الشرطية ----------
    def _conditional_probabilities(self, df: pd.DataFrame) -> dict:
        """P(صعود في 5 شموع | شرط) محسوبة من التاريخ الفعلي."""
        if len(df) < 50:
            return {}
        fwd_up = (df["close"].shift(-5) > df["close"]).astype(float)
        out = {}

        def cond_prob(mask, label):
            mask = mask & fwd_up.notna()
            n = int(mask.sum())
            if n < 10:
                return
            wins = int(fwd_up[mask].sum())
            p, lo, hi = wilson_interval(wins, n)
            out[label] = {"p_up": round(p, 3), "ci": [round(lo, 3), round(hi, 3)], "n": n}

        if "RSI" in df.columns:
            cond_prob(df["RSI"] < 30, "RSI<30 (تشبّع بيعي)")
            cond_prob(df["RSI"] > 70, "RSI>70 (تشبّع شرائي)")
        if "MACD_Hist" in df.columns:
            cond_prob(df["MACD_Hist"] > 0, "MACD إيجابي")
        if "Trend" in df.columns:
            cond_prob(df["Trend"] > 0, "اتجاه صاعد (EMA)")
        if "BB_Pos" in df.columns:
            cond_prob(df["BB_Pos"] < 0.1, "قرب الباند السفلي")
            cond_prob(df["BB_Pos"] > 0.9, "قرب الباند العلوي")
        return out

    # ---------- 8. الاستدلال البايزي ----------
    def _bayesian_inference(self, df, conditional, knowledge) -> dict:
        """تحديث بايزي للاحتمال البعدي للصعود اعتماداً على الأدلة الحالية.

        نبدأ من المعدّل الأساسي P(up) ثم نُحدّثه بنسبة الأرجحية (likelihood ratio)
        لكل شرط نشِط حالياً، بافتراض استقلال تقريبي (Naive Bayes).
        """
        if len(df) < 50:
            return {"posterior_up": 0.5, "evidence": [], "note": "بيانات غير كافية"}

        fwd_up = (df["close"].shift(-5) > df["close"]).astype(float)
        base_rate = float(fwd_up.dropna().mean())
        base_rate = min(0.85, max(0.15, base_rate))

        # احتمالات لوغاريتمية لتجنّب underflow
        log_odds = math.log(base_rate / (1 - base_rate))
        evidence = []

        row = df.iloc[-2] if len(df) > 2 else df.iloc[-1]
        from src.indicators import row_scalar
        active = []
        if "RSI" in df.columns:
            rsi = row_scalar(row, "RSI", default=50.0)
            if rsi < 30:
                active.append(("RSI<30 (تشبّع بيعي)", df["RSI"] < 30))
            elif rsi > 70:
                active.append(("RSI>70 (تشبّع شرائي)", df["RSI"] > 70))
        if "MACD_Hist" in df.columns:
            macd_pos = row_scalar(row, "MACD_Hist") > 0
            active.append((
                "MACD إيجابي" if macd_pos else "MACD سلبي",
                (df["MACD_Hist"] > 0) if macd_pos else (df["MACD_Hist"] <= 0),
            ))
        if "Trend" in df.columns:
            trend = row_scalar(row, "Trend")
            if trend != 0:
                up = trend > 0
                active.append((
                    "اتجاه صاعد (EMA)" if up else "اتجاه هابط (EMA)",
                    (df["Trend"] > 0) if up else (df["Trend"] < 0),
                ))

        for label, mask in active:
            mask = mask & fwd_up.notna()
            n = int(mask.sum())
            if n < 10:
                continue
            p_cond = float(fwd_up[mask].mean())
            p_cond = min(0.92, max(0.08, p_cond))
            # نسبة الأرجحية مقابل المعدّل الأساسي
            lr = (p_cond / (1 - p_cond)) / (base_rate / (1 - base_rate))
            log_odds += math.log(lr)
            evidence.append({
                "condition": label, "p_up_given": round(p_cond, 3),
                "likelihood_ratio": round(lr, 3), "n": n,
            })

        posterior = 1 / (1 + math.exp(-log_odds))
        return {
            "prior_up": round(base_rate, 3),
            "posterior_up": round(posterior, 3),
            "posterior_down": round(1 - posterior, 3),
            "evidence": evidence,
            "method": "Naive Bayes على الاحتمالات الشرطية التاريخية",
        }

    # ---------- 9. محاكاة مونت كارلو ----------
    def _monte_carlo(self, close, returns, signal, atie_report, volatility) -> dict:
        """محاكاة مسارات سعرية لتقدير P(الوصول لـTP قبل SL) واحتمال الربح."""
        entry = float(close[-1])
        sl, tp = self._extract_sl_tp(signal, atie_report, entry, volatility)
        direction = self._signal_direction(signal, atie_report)

        mu = float(np.mean(returns))
        sigma = float(np.std(returns, ddof=1)) if returns.size > 1 else 0.0
        if sigma <= 0:
            return {"enabled": False, "reason": "تذبذب صفري"}

        H = self.horizon_bars
        # عيّنات عوائد: مزيج Bootstrap من التاريخ + توليد طبيعي (أكثر متانة ضد الذيول)
        boot = self._rng.choice(returns, size=(self.mc_paths, H), replace=True)
        gauss = self._rng.normal(mu, sigma, size=(self.mc_paths, H))
        shocks = np.where(self._rng.random((self.mc_paths, H)) < 0.5, boot, gauss)

        log_paths = np.cumsum(shocks, axis=1)
        price_paths = entry * np.exp(log_paths)

        hit_tp = np.zeros(self.mc_paths, dtype=bool)
        hit_sl = np.zeros(self.mc_paths, dtype=bool)
        for i in range(self.mc_paths):
            path = price_paths[i]
            if direction == "BUY":
                tp_idx = np.argmax(path >= tp) if np.any(path >= tp) else -1
                sl_idx = np.argmax(path <= sl) if np.any(path <= sl) else -1
            else:
                tp_idx = np.argmax(path <= tp) if np.any(path <= tp) else -1
                sl_idx = np.argmax(path >= sl) if np.any(path >= sl) else -1
            if tp_idx == -1 and sl_idx == -1:
                continue
            if sl_idx == -1 or (tp_idx != -1 and tp_idx <= sl_idx):
                hit_tp[i] = True
            else:
                hit_sl[i] = True

        p_tp = float(np.mean(hit_tp))
        p_sl = float(np.mean(hit_sl))
        terminal = price_paths[:, -1]
        if direction == "BUY":
            p_profit = float(np.mean(terminal > entry))
            exp_ret = float(np.mean(terminal / entry - 1))
        else:
            p_profit = float(np.mean(terminal < entry))
            exp_ret = float(np.mean(1 - terminal / entry))

        return {
            "enabled": True,
            "paths": self.mc_paths,
            "horizon_bars": H,
            "direction": direction,
            "entry": round(entry, 2),
            "sl": round(sl, 2),
            "tp": round(tp, 2),
            "p_tp_before_sl": round(p_tp, 3),
            "p_sl_before_tp": round(p_sl, 3),
            "p_profit_at_horizon": round(p_profit, 3),
            "expected_return": round(exp_ret, 5),
            "expected_value_R": self._expected_value_r(p_tp, p_sl, entry, sl, tp, direction),
        }

    @staticmethod
    def _expected_value_r(p_tp, p_sl, entry, sl, tp, direction) -> float:
        import math
        p_tp = 0.0 if p_tp is None or (isinstance(p_tp, float) and math.isnan(p_tp)) else float(p_tp)
        p_sl = 0.0 if p_sl is None or (isinstance(p_sl, float) and math.isnan(p_sl)) else float(p_sl)
        risk = abs(float(entry) - float(sl))
        reward = abs(float(tp) - float(entry))
        if risk <= 0 or not all(map(math.isfinite, (entry, sl, tp, p_tp, p_sl))):
            return 0.0
        rr = reward / risk
        ev = p_tp * rr - p_sl * 1.0
        if not math.isfinite(ev):
            return 0.0
        return round(ev, 3)

    def _extract_sl_tp(self, signal, atie_report, entry, volatility):
        sl = tp = None
        if signal:
            sl = signal.get("stop_loss")
            tp = signal.get("take_profit_1") or signal.get("take_profit")
        if (sl is None or tp is None) and atie_report:
            mgmt = atie_report.get("14_trade_management_plan") or {}
            sl = sl or mgmt.get("stop_loss")
            tp = tp or mgmt.get("take_profit_1")
        # بديل من ATR إن غابت المستويات
        atrv = entry * max(volatility["realized_vol"], 1e-4) * 3
        direction = self._signal_direction(signal, atie_report)
        if sl is None:
            sl = entry - 1.5 * atrv if direction == "BUY" else entry + 1.5 * atrv
        if tp is None:
            tp = entry + 3 * atrv if direction == "BUY" else entry - 3 * atrv
        return float(sl), float(tp)

    @staticmethod
    def _signal_direction(signal, atie_report) -> str:
        if signal and signal.get("signal") in ("BUY", "SELL"):
            return signal["signal"]
        if atie_report and atie_report.get("enabled"):
            action = atie_report.get("12_trading_decision", {}).get("action")
            if action in ("BUY", "SELL"):
                return action
            conf = atie_report.get("10_confidence_score", {})
            comp = conf.get("composite_score", 0.5) if isinstance(conf, dict) else 0.5
            if comp >= 0.62:
                return "BUY"
            if comp <= 0.38:
                return "SELL"
        return "HOLD"

    # ---------- 10. دلالة الأداء من المعرفة ----------
    def _significance_from_knowledge(self, knowledge) -> dict:
        """اختبار دلالة معدّل نجاح النظام التاريخي إن توفّر."""
        if not knowledge:
            return {"available": False}
        wins = knowledge.get("wins")
        losses = knowledge.get("losses")
        if wins is None or losses is None:
            return {"available": False}
        n = int(wins) + int(losses)
        if n < 5:
            return {"available": False, "note": "عدد صفقات غير كافٍ"}
        p, lo, hi = wilson_interval(int(wins), n)
        sig = binomial_significance(int(wins), n, 0.5)
        return {
            "available": True,
            "win_rate": round(p, 3),
            "ci_95": [round(lo, 3), round(hi, 3)],
            "n": n,
            "p_value": sig["p_value"],
            "better_than_random": sig["significant"] and p > 0.5,
        }

    # ---------- 11. تحسين المخاطرة/العائد ----------
    def _risk_reward_optimization(self, monte_carlo, volatility, df) -> dict:
        if not monte_carlo.get("enabled"):
            return {"available": False}
        p = monte_carlo["p_tp_before_sl"]
        q = 1 - p
        entry = monte_carlo["entry"]; sl = monte_carlo["sl"]; tp = monte_carlo["tp"]
        risk = abs(entry - sl); reward = abs(tp - entry)
        rr = reward / risk if risk > 0 else 0.0
        # معيار Kelly الجزئي
        kelly = (p * rr - q) / rr if rr > 0 else 0.0
        kelly = max(0.0, min(0.25, kelly))  # سقف متحفّظ
        # RR الأمثل بحيث تكون القيمة المتوقعة موجبة بهامش
        min_rr = (q / p) if p > 0 else 99
        return {
            "available": True,
            "current_rr": round(rr, 2),
            "min_profitable_rr": round(min_rr, 2),
            "kelly_fraction": round(kelly, 3),
            "recommended_risk_pct": round(kelly * 100 / 4, 2),  # ربع Kelly
            "edge": round(monte_carlo["expected_value_R"], 3),
            "verdict": "مربح إحصائياً" if monte_carlo["expected_value_R"] > 0.1 else "هامش ضعيف/سلبي",
        }

    # ---------- 12. درجة جودة الإشارة ----------
    def _signal_quality_score(
        self, signal, atie_report, bayesian, monte_carlo, regime,
        distribution, significance, correlation,
    ) -> dict:
        """درجة 0-100 تجمع عوامل الجودة بأوزان شفّافة."""
        components = {}

        # 1) قوة بايزي (انحراف عن 0.5)
        post = bayesian.get("posterior_up", 0.5)
        components["bayesian"] = abs(post - 0.5) * 2 * 100

        # 2) مونت كارلو (القيمة المتوقعة)
        ev = monte_carlo.get("expected_value_R", 0) if monte_carlo.get("enabled") else 0
        components["monte_carlo"] = float(np.clip((ev + 0.5) * 100, 0, 100))

        # 3) ملاءمة النظام
        comp_dir = self._signal_direction(signal, atie_report)
        if "اتجاهي" in regime["regime"] and regime["persistence"] == "اتجاهي":
            components["regime_fit"] = 80
        elif "ارتدادي" in regime["regime"]:
            components["regime_fit"] = 55
        else:
            components["regime_fit"] = 40

        # 4) توافق LLM+ATIE
        agree = 50
        if signal and atie_report and atie_report.get("enabled"):
            atie_dir = self._signal_direction(None, atie_report)
            if signal.get("signal") == atie_dir and signal.get("signal") in ("BUY", "SELL"):
                agree = 90
            elif signal.get("signal") == "HOLD":
                agree = 45
            else:
                agree = 25
        components["engine_agreement"] = agree

        # 5) دلالة تاريخية
        components["historical_edge"] = 70 if significance.get("better_than_random") else 45

        # 6) جودة الأدلة الإحصائية
        sig_rel = sum(1 for r in correlation.get("relations", []) if r.get("significant"))
        components["evidence_quality"] = float(np.clip(40 + sig_rel * 15, 0, 100))

        weights = {
            "bayesian": 0.25, "monte_carlo": 0.25, "regime_fit": 0.15,
            "engine_agreement": 0.15, "historical_edge": 0.10, "evidence_quality": 0.10,
        }
        score = sum(components[k] * weights[k] for k in weights)
        grade = ("ممتازة" if score >= 75 else "جيدة" if score >= 60
                 else "متوسطة" if score >= 45 else "ضعيفة")
        return {
            "score": round(float(score), 1),
            "grade": grade,
            "components": {k: round(v, 1) for k, v in components.items()},
            "weights": weights,
            "direction": comp_dir,
        }

    # ---------- دمج الاحتمال النهائي ----------
    def _fuse_probability(self, bayesian, monte_carlo, quality) -> tuple[float, str]:
        post = bayesian.get("posterior_up", 0.5)
        mc_dir = monte_carlo.get("direction", "BUY") if monte_carlo.get("enabled") else "BUY"
        p_tp = monte_carlo.get("p_tp_before_sl", 0.5) if monte_carlo.get("enabled") else 0.5
        # احتمال صعود من مونت كارلو حسب الاتجاه
        mc_up = p_tp if mc_dir == "BUY" else 1 - p_tp
        fused = 0.55 * post + 0.45 * mc_up
        direction = "BUY" if fused >= 0.5 else "SELL"
        prob = fused if direction == "BUY" else 1 - fused
        return round(float(prob), 3), direction

    # ---------- ملخّص عربي ----------
    def _summary_ar(self, direction, prob, quality, regime, monte_carlo, bayesian) -> str:
        d = "شراء" if direction == "BUY" else "بيع"
        parts = [
            f"الاتجاه الكمّي المرجّح: {d} باحتمال {round(prob*100)}%",
            f"جودة الإشارة: {quality['grade']} ({quality['score']}/100)",
            f"نظام السوق: {regime['regime']}",
            f"الاحتمال البعدي (بايزي) للصعود: {round(bayesian.get('posterior_up',0.5)*100)}%",
        ]
        if monte_carlo.get("enabled"):
            parts.append(
                f"مونت كارلو: P(TP قبل SL)={round(monte_carlo['p_tp_before_sl']*100)}% · "
                f"القيمة المتوقعة={monte_carlo['expected_value_R']}R"
            )
        return " | ".join(parts)
