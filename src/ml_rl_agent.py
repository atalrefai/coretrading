"""
ml_rl_agent.py — وكيل تعلم معزز مبسّط لتحسين قرارات الدخول/الخروج.
"""

from __future__ import annotations

import ast
import json
import random
from pathlib import Path
from typing import Optional

import numpy as np
from loguru import logger

ROOT = Path(__file__).parent.parent
DEFAULT_RL_PATH = ROOT / "data" / "ml_models" / "rl_agent.json"

ACTIONS = ["HOLD", "BUY", "SELL"]
ACTION_TO_IDX = {a: i for i, a in enumerate(ACTIONS)}


def _barrier_reward(
    future: "pd.DataFrame",
    entry: float,
    atr: float,
    action: int,
    atr_sl_mult: float = 1.5,
    atr_tp_mult: float = 3.0,
) -> float:
    """مكافأة متسقة مع Triple-Barrier."""
    if atr <= 0 or future.empty:
        return -0.0001

    sl_dist = atr * atr_sl_mult
    tp_dist = atr * atr_tp_mult

    if action == ACTION_TO_IDX["BUY"]:
        tp, sl = entry + tp_dist, entry - sl_dist
        for _, bar in future.iterrows():
            if float(bar["low"]) <= sl:
                return -1.0
            if float(bar["high"]) >= tp:
                return 1.0
        return -0.1
    if action == ACTION_TO_IDX["SELL"]:
        tp, sl = entry - tp_dist, entry + sl_dist
        for _, bar in future.iterrows():
            if float(bar["high"]) >= sl:
                return -1.0
            if float(bar["low"]) <= tp:
                return 1.0
        return -0.1
    return -0.0001


class TradingRLEnvironment:
    """بيئة تداول مع مكافآت Triple-Barrier."""

    def __init__(
        self,
        df,
        feature_cols: list[str],
        future_bars: int = 10,
        atr_sl_mult: float = 1.5,
        atr_tp_mult: float = 3.0,
    ):
        self.df = df.reset_index(drop=True)
        self.feature_cols = [c for c in feature_cols if c in df.columns]
        self.future_bars = future_bars
        self.atr_sl_mult = atr_sl_mult
        self.atr_tp_mult = atr_tp_mult
        self._idx = 0
        self._max_idx = len(df) - future_bars - 1

    def reset(self) -> np.ndarray:
        self._idx = 50
        return self._state()

    def _state(self) -> np.ndarray:
        row = self.df.iloc[self._idx]
        return np.array([float(row.get(c, 0) or 0) for c in self.feature_cols], dtype=np.float32)

    def step(self, action: int) -> tuple[np.ndarray, float, bool]:
        row = self.df.iloc[self._idx]
        entry = float(row["close"])
        atr = float(row.get("ATR", 0) or 0)
        end = min(self._idx + 1 + self.future_bars, len(self.df))
        future = self.df.iloc[self._idx + 1: end]

        reward = _barrier_reward(
            future, entry, atr, action,
            self.atr_sl_mult, self.atr_tp_mult,
        )

        self._idx += 1
        done = self._idx >= self._max_idx
        return self._state(), float(reward), done


class TabularQLAgent:
    """Q-Learning مع تقريب الحالة (تقسيم bins)."""

    def __init__(self, n_features: int, n_bins: int = 5, alpha: float = 0.1, gamma: float = 0.95):
        self.n_bins = n_bins
        self.alpha = alpha
        self.gamma = gamma
        self.epsilon = 0.2
        self.q_table: dict = {}
        self.n_features = n_features

    def _discretize(self, state: np.ndarray) -> tuple:
        bins = []
        for v in state:
            v = float(np.clip(v, -3, 3))
            b = int((v + 3) / 6 * (self.n_bins - 1))
            bins.append(b)
        return tuple(bins)

    def choose_action(self, state: np.ndarray, explore: bool = True) -> int:
        key = self._discretize(state)
        if explore and random.random() < self.epsilon:
            return random.randint(0, 2)
        if key not in self.q_table:
            self.q_table[key] = np.zeros(3)
        return int(np.argmax(self.q_table[key]))

    def update(self, state, action, reward, next_state, done):
        s = self._discretize(state)
        ns = self._discretize(next_state)
        if s not in self.q_table:
            self.q_table[s] = np.zeros(3)
        if ns not in self.q_table:
            self.q_table[ns] = np.zeros(3)
        target = reward if done else reward + self.gamma * np.max(self.q_table[ns])
        self.q_table[s][action] += self.alpha * (target - self.q_table[s][action])

    def predict_action(self, state: np.ndarray) -> tuple[str, float]:
        action = self.choose_action(state, explore=False)
        key = self._discretize(state)
        q_vals = self.q_table.get(key, np.zeros(3))
        conf = float(np.exp(q_vals[action]) / (np.exp(q_vals).sum() + 1e-10))
        return ACTIONS[action], conf

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        serializable = {str(k): v.tolist() for k, v in self.q_table.items()}
        path.write_text(json.dumps({
            "type": "tabular_q",
            "n_bins": self.n_bins,
            "n_features": self.n_features,
            "q_table": serializable,
        }, indent=2), encoding="utf-8")

    def load(self, path: Path) -> None:
        data = json.loads(path.read_text(encoding="utf-8"))
        self.n_bins = data.get("n_bins", 5)
        self.n_features = data.get("n_features", 0)
        self.q_table = {
            ast.literal_eval(k): np.array(v)
            for k, v in data.get("q_table", {}).items()
        }


class RLTradingAgent:
    """واجهة موحدة لوكيل RL."""

    def __init__(self, config: Optional[dict] = None):
        config = config or {}
        self._config = config
        rl_cfg = config.get("ml_engine", {}).get("reinforcement_learning", {})
        self.enabled = rl_cfg.get("enabled", True)
        self.episodes = int(rl_cfg.get("episodes", 50))
        self.model_path = Path(rl_cfg.get("model_path", str(DEFAULT_RL_PATH)))
        self.use_policy_net = rl_cfg.get("use_policy_network", False)
        self.algorithm = str(rl_cfg.get("algorithm", "auto")).lower()
        self._agent: Optional[TabularQLAgent] = None
        self._policy = None
        self._policy_meta: dict = {}

    def _policy_path(self) -> Path:
        algo = self._policy_meta.get("algorithm", "policy_gradient")
        name = "rl_ppo.pt" if algo == "ppo" else "rl_policy.pt"
        return self.model_path.with_name(name)

    def _load_policy_net(self, state: np.ndarray) -> Optional[dict]:
        for path in (self.model_path.with_name("rl_ppo.pt"), self.model_path.with_name("rl_sac.pt"), self.model_path.with_name("rl_policy.pt")):
            if not path.exists():
                continue
            try:
                import torch
                import torch.nn as nn
                ckpt = torch.load(path, map_location="cpu", weights_only=False)
                n_feat = int(ckpt.get("n_features", len(state)))
                net = nn.Sequential(
                    nn.Linear(n_feat, 64), nn.ReLU(),
                    nn.Linear(64, 32), nn.ReLU(),
                    nn.Linear(32, 3),
                )
                net.load_state_dict(ckpt["state_dict"])
                net.eval()
                self._policy = net
                self._policy_meta = {"path": str(path), "algorithm": ckpt.get("algorithm", "policy_gradient")}
                st = torch.tensor(state[:n_feat], dtype=torch.float32).unsqueeze(0)
                with torch.no_grad():
                    probs = torch.softmax(net(st), dim=1)[0].numpy()
                action = int(probs.argmax())
                return {
                    "signal": ACTIONS[action],
                    "confidence": round(float(probs[action]), 3),
                    "enabled": True,
                    "method": self._policy_meta.get("algorithm", "policy_network"),
                }
            except Exception as e:
                logger.debug(f"policy load {path.name}: {e}")
        return None

    def _train_ppo(self, df, feature_cols: list[str], env: TradingRLEnvironment) -> dict:
        try:
            import torch
            import torch.nn as nn
            from src.ml_deep_models import is_torch_available
            if not is_torch_available():
                raise RuntimeError("no torch")
        except Exception:
            return {}

        n_feat = len(feature_cols)
        actor = nn.Sequential(nn.Linear(n_feat, 64), nn.ReLU(), nn.Linear(64, 32), nn.ReLU(), nn.Linear(32, 3))
        critic = nn.Sequential(nn.Linear(n_feat, 64), nn.ReLU(), nn.Linear(64, 32), nn.ReLU(), nn.Linear(32, 1))
        opt_a = torch.optim.Adam(actor.parameters(), lr=3e-4)
        opt_c = torch.optim.Adam(critic.parameters(), lr=1e-3)
        clip = 0.2
        total_reward = 0.0

        for _ in range(self.episodes):
            states, actions, rewards, values, logps = [], [], [], [], []
            state = env.reset()
            done = False
            ep_r = 0.0
            while not done:
                st = torch.tensor(state, dtype=torch.float32)
                logits = actor(st)
                dist = torch.distributions.Categorical(logits=logits)
                action = dist.sample()
                logp = dist.log_prob(action)
                val = critic(st)
                next_state, reward, done = env.step(int(action.item()))
                states.append(st)
                actions.append(action)
                rewards.append(reward)
                values.append(val)
                logps.append(logp)
                ep_r += reward
                state = next_state
            total_reward += ep_r
            if not rewards:
                continue
            returns = []
            g = 0.0
            for r in reversed(rewards):
                g = r + 0.95 * g
                returns.insert(0, g)
            ret_t = torch.tensor(returns, dtype=torch.float32)
            val_t = torch.stack(values).squeeze()
            adv = ret_t - val_t.detach()
            old_logps = torch.stack(logps)
            for _ in range(4):
                logits = actor(torch.stack(states))
                dist = torch.distributions.Categorical(logits=logits)
                new_logps = dist.log_prob(torch.stack(actions))
                ratio = torch.exp(new_logps - old_logps.detach())
                surr1 = ratio * adv
                surr2 = torch.clamp(ratio, 1 - clip, 1 + clip) * adv
                loss_a = -torch.min(surr1, surr2).mean()
                loss_c = ((critic(torch.stack(states)).squeeze() - ret_t) ** 2).mean()
                opt_a.zero_grad()
                loss_a.backward()
                opt_a.step()
                opt_c.zero_grad()
                loss_c.backward()
                opt_c.step()

        policy_path = self.model_path.with_name("rl_ppo.pt")
        torch.save({"state_dict": actor.state_dict(), "n_features": n_feat, "algorithm": "ppo"}, policy_path)
        self._policy = actor
        self._policy_meta = {"algorithm": "ppo", "path": str(policy_path)}
        avg = total_reward / max(self.episodes, 1)
        return {"method": "ppo", "avg_reward": round(avg, 6), "path": str(policy_path), "policy_network": True}

    def _train_sac(self, df, feature_cols: list[str], env: TradingRLEnvironment) -> dict:
        """Discrete SAC مبسّط مع entropy bonus."""
        try:
            import torch
            import torch.nn as nn
            import torch.nn.functional as F
            from src.ml_deep_models import is_torch_available
            if not is_torch_available():
                raise RuntimeError("no torch")
        except Exception:
            return {}

        n_feat = len(feature_cols)
        actor = nn.Sequential(nn.Linear(n_feat, 64), nn.ReLU(), nn.Linear(64, 32), nn.ReLU(), nn.Linear(32, 3))
        critic1 = nn.Sequential(nn.Linear(n_feat, 64), nn.ReLU(), nn.Linear(64, 32), nn.ReLU(), nn.Linear(32, 1))
        critic2 = nn.Sequential(nn.Linear(n_feat, 64), nn.ReLU(), nn.Linear(64, 32), nn.ReLU(), nn.Linear(32, 1))
        opt_a = torch.optim.Adam(actor.parameters(), lr=3e-4)
        opt_c = torch.optim.Adam(list(critic1.parameters()) + list(critic2.parameters()), lr=3e-4)
        alpha = 0.2
        total_reward = 0.0

        for _ in range(self.episodes):
            state = env.reset()
            done = False
            ep_r = 0.0
            while not done:
                st = torch.tensor(state, dtype=torch.float32)
                logits = actor(st)
                probs = F.softmax(logits, dim=-1)
                dist = torch.distributions.Categorical(probs=probs)
                action = dist.sample()
                logp = dist.log_prob(action)
                next_state, reward, done = env.step(int(action.item()))
                st2 = torch.tensor(next_state, dtype=torch.float32)
                with torch.no_grad():
                    next_logits = actor(st2)
                    next_probs = F.softmax(next_logits, dim=-1)
                    next_dist = torch.distributions.Categorical(probs=next_probs)
                    next_v = torch.min(critic1(st2), critic2(st2)).squeeze()
                    target = reward + (0 if done else 0.95 * (next_v - alpha * next_dist.entropy()))
                q1 = critic1(st).squeeze()
                q2 = critic2(st).squeeze()
                loss_c = F.mse_loss(q1, target) + F.mse_loss(q2, target)
                opt_c.zero_grad()
                loss_c.backward()
                opt_c.step()
                q = torch.min(critic1(st), critic2(st)).squeeze().detach()
                loss_a = (alpha * logp - q).mean()
                opt_a.zero_grad()
                loss_a.backward()
                opt_a.step()
                ep_r += reward
                state = next_state
            total_reward += ep_r

        policy_path = self.model_path.with_name("rl_sac.pt")
        torch.save({"state_dict": actor.state_dict(), "n_features": n_feat, "algorithm": "sac"}, policy_path)
        self._policy = actor
        self._policy_meta = {"algorithm": "sac", "path": str(policy_path)}
        avg = total_reward / max(self.episodes, 1)
        return {"method": "sac", "avg_reward": round(avg, 6), "path": str(policy_path), "policy_network": True}

    def _train_policy_network(self, df, feature_cols: list[str], env: TradingRLEnvironment) -> dict:
        try:
            import torch
            import torch.nn as nn
            from src.ml_deep_models import is_torch_available
            if not is_torch_available():
                raise RuntimeError("no torch")
        except Exception:
            return {}

        n_feat = len(feature_cols)
        net = nn.Sequential(
            nn.Linear(n_feat, 64), nn.ReLU(),
            nn.Linear(64, 32), nn.ReLU(),
            nn.Linear(32, 3),
        )
        opt = torch.optim.Adam(net.parameters(), lr=1e-3)
        total_reward = 0.0
        for _ in range(self.episodes):
            state = env.reset()
            done = False
            ep_r = 0.0
            while not done:
                st = torch.tensor(state, dtype=torch.float32).unsqueeze(0)
                logits = net(st)
                probs = torch.softmax(logits, dim=1)
                action = int(torch.multinomial(probs, 1).item())
                next_state, reward, done = env.step(action)
                loss = -torch.log(probs[0, action] + 1e-8) * reward
                opt.zero_grad()
                loss.backward()
                opt.step()
                ep_r += reward
                state = next_state
            total_reward += ep_r

        policy_path = self.model_path.with_name("rl_policy.pt")
        torch.save({"state_dict": net.state_dict(), "n_features": n_feat, "algorithm": "policy_gradient"}, policy_path)
        self._policy = net
        self._policy_meta = {"algorithm": "policy_gradient", "path": str(policy_path)}
        avg = total_reward / max(self.episodes, 1)
        return {"method": "policy_gradient", "avg_reward": round(avg, 6), "path": str(policy_path)}

    def train(self, df, feature_cols: list[str]) -> dict:
        ml_cfg = (getattr(self, "_config") or {}).get("ml_engine", {})
        risk_cfg = (getattr(self, "_config") or {}).get("risk", {})
        future_bars = int(ml_cfg.get("future_bars", 10))
        atr_sl = float(ml_cfg.get("atr_sl_mult", risk_cfg.get("atr_sl_multiplier", 1.5)))
        atr_tp = float(ml_cfg.get("atr_tp_mult", risk_cfg.get("atr_tp_multiplier", 3.0)))

        env = TradingRLEnvironment(
            df, feature_cols,
            future_bars=future_bars,
            atr_sl_mult=atr_sl,
            atr_tp_mult=atr_tp,
        )

        algo = self.algorithm
        if algo == "auto":
            algo = "ppo" if self.use_policy_net else "tabular"

        if algo == "ppo":
            ppo = self._train_ppo(df, feature_cols, env)
            if ppo:
                logger.info(f"RL PPO: avg_reward={ppo.get('avg_reward')}")
                return {"episodes": self.episodes, **ppo, "algorithm": "ppo"}
        elif algo == "sac":
            sac = self._train_sac(df, feature_cols, env)
            if sac:
                logger.info(f"RL SAC: avg_reward={sac.get('avg_reward')}")
                return {"episodes": self.episodes, **sac, "algorithm": "sac"}
        elif algo in ("policy_gradient", "policy_net") or self.use_policy_net:
            pg = self._train_policy_network(df, feature_cols, env)
            if pg:
                logger.info(f"RL Policy Net: avg_reward={pg.get('avg_reward')}")
                return {"episodes": self.episodes, **pg, "policy_network": True, "algorithm": "policy_gradient"}

        state = env.reset()
        agent = TabularQLAgent(len(feature_cols))
        total_reward = 0.0

        for ep in range(self.episodes):
            state = env.reset()
            ep_reward = 0.0
            done = False
            while not done:
                action = agent.choose_action(state)
                next_state, reward, done = env.step(action)
                agent.update(state, action, reward, next_state, done)
                ep_reward += reward
                state = next_state
            total_reward += ep_reward
            agent.epsilon = max(0.05, agent.epsilon * 0.99)

        agent.save(self.model_path)
        self._agent = agent
        avg_reward = total_reward / max(self.episodes, 1)
        logger.info(f"RL تدريب: {self.episodes} حلقة — متوسط مكافأة {avg_reward:.4f}")
        return {"episodes": self.episodes, "avg_reward": round(avg_reward, 6), "states": len(agent.q_table), "policy_network": False, "algorithm": "tabular"}

    def predict(self, state: np.ndarray) -> dict:
        if not self.enabled:
            return {"signal": "HOLD", "confidence": 0, "enabled": False}

        policy_pred = self._load_policy_net(state)
        if policy_pred:
            return policy_pred

        if self._agent is None and self.model_path.exists():
            self._agent = TabularQLAgent(len(state))
            self._agent.load(self.model_path)
        if self._agent is None:
            return {"signal": "HOLD", "confidence": 0, "enabled": False, "error": "لا وكيل مدرب"}
        sig, conf = self._agent.predict_action(state)
        return {"signal": sig, "confidence": round(conf, 3), "enabled": True, "method": "tabular_q_learning"}


RLAgent = RLTradingAgent
