"""اختبارات ML v3.4 — BOS/CHoCH, ML→LLM bridge."""

from tests.test_ml_engine import _sample_df


def test_smc_bos_choch_columns():
    from src.ml_pro_features import enrich_pro_features

    df = _sample_df(250)
    out = enrich_pro_features(df, config={"ml_engine": {"pro_features": {"enabled": True}, "mtf": {"enabled": False}}})
    assert "SMC_BOS_Bull" in out.columns
    assert "SMC_CHoCH" in out.columns


def test_ml_llm_bridge_format():
    from src.ml_llm_bridge import format_ml_for_prompt

    text = format_ml_for_prompt({"enabled": True, "signal": "BUY", "confidence": 0.72, "votes": []})
    assert "ML ensemble" in text
    assert "BUY" in text


def test_prompt_includes_ml_context():
    from src.prompt_builder import build_enhanced_prompt

    df = _sample_df(300).dropna()
    assert len(df) > 10
    row = df.iloc[-1]
    prompt = build_enhanced_prompt(row, df, ml_context="=== ML ENGINE CONTEXT ===\nML ensemble: BUY")
    assert "ML ENGINE CONTEXT" in prompt
