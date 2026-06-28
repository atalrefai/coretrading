"""اختبارات ML v3.3 — SMC/VP v2, tracking, PPO config."""

import numpy as np

from tests.test_ml_engine import _sample_df


def test_smc_v2_features():
    from src.ml_pro_features import enrich_pro_features

    df = _sample_df(200)
    out = enrich_pro_features(df, config={"ml_engine": {"pro_features": {"enabled": True}, "mtf": {"enabled": False}}})
    for col in ("SMC_Liq_Sweep", "SMC_Mitigation", "VP_HVN_Dist"):
        assert col in out.columns


def test_ml_tracking_jsonl(tmp_path):
    from src.ml_tracking import log_training_run, is_mlflow_available

    cfg = {"ml_engine": {"tracking": {"enabled": True, "mlflow": False}}}
    r = log_training_run(cfg, metrics={"acc": 0.6}, params={"v": "3.3"}, model_dir=tmp_path)
    assert r.get("jsonl") is True
    assert is_mlflow_available() in (True, False)


def test_rl_algorithm_config():
    from src.ml_rl_agent import RLTradingAgent

    agent = RLTradingAgent({"ml_engine": {"reinforcement_learning": {"algorithm": "ppo", "enabled": True}}})
    assert agent.algorithm == "ppo"
