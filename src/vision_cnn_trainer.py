"""
vision_cnn_trainer.py — تدريب CNN لصور الشارت من OHLCV + تسميات مستقبلية.
"""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import numpy as np
import pandas as pd
from loguru import logger

from src.chart_renderer import render_candlestick_chart
from src.vision_cnn import CLASS_TO_SIGNAL, TORCH_AVAILABLE, ChartVisionCNN, NUM_CLASSES, preprocess_chart_image

ROOT = Path(__file__).parent.parent
_train_lock = threading.Lock()
_last_train: Optional[dict] = None

SIGNAL_TO_CLASS = {"SELL": 0, "HOLD": 1, "BUY": 2}


def _label_from_future(df: pd.DataFrame, idx: int, future_bars: int, threshold: float) -> int:
    if idx + future_bars >= len(df):
        return 1
    entry = float(df["close"].iloc[idx])
    if entry <= 0:
        return 1
    ret = (float(df["close"].iloc[idx + future_bars]) - entry) / entry
    if ret >= threshold:
        return SIGNAL_TO_CLASS["BUY"]
    if ret <= -threshold:
        return SIGNAL_TO_CLASS["SELL"]
    return SIGNAL_TO_CLASS["HOLD"]


class VisionCNNTrainer:
    """تدريب ChartVisionCNN على صور شموع مرسومة."""

    def __init__(self, config: Optional[dict] = None):
        config = config or {}
        vc = config.get("chart_vision_engine", {})
        train_cfg = vc.get("cnn_train", {})
        trading = config.get("trading", {})

        self.symbol = trading.get("symbol", "XAUUSD")
        self.timeframe = vc.get("timeframe", trading.get("timeframe", "M5"))
        self.model_dir = Path(vc.get("model_dir", ROOT / "data" / "vision_models"))
        self.render_bars = int(train_cfg.get("render_bars", vc.get("render_bars", 80)))
        self.future_bars = int(train_cfg.get("future_bars", 10))
        self.profit_threshold = float(train_cfg.get("profit_threshold", 0.0015))
        self.max_samples = int(train_cfg.get("max_samples", 400))
        bt_cfg = vc.get("backtest", {})
        self.step = int(train_cfg.get("step", bt_cfg.get("step", 5)))
        self.warmup = int(train_cfg.get("warmup_bars", 100))
        self.epochs = int(train_cfg.get("epochs", 12))
        self.batch_size = int(train_cfg.get("batch_size", 16))
        self.lr = float(train_cfg.get("learning_rate", 0.001))
        self.val_split = float(train_cfg.get("val_split", 0.2))

    def train(self, df: Optional[pd.DataFrame] = None) -> dict:
        global _last_train
        with _train_lock:
            try:
                result = self._train_locked(df)
                _last_train = result
                return result
            except Exception as e:
                logger.warning(f"Vision CNN train: {e}")
                err = {"enabled": False, "error": str(e), "trained_at": datetime.now().isoformat()}
                _last_train = err
                return err

    def _train_locked(self, df: Optional[pd.DataFrame] = None) -> dict:
        if not TORCH_AVAILABLE:
            return {"enabled": False, "error": "PyTorch غير متاح — pip install torch"}

        import torch
        import torch.nn as nn
        from torch.utils.data import DataLoader, TensorDataset

        if df is None:
            from src.data_fetcher import fetch_historical_data
            df = fetch_historical_data(self.symbol, self.timeframe, bars=2500)

        if df is None or len(df) < self.warmup + self.future_bars + 50:
            return {"enabled": False, "error": "بيانات غير كافية للتدريب"}

        images: list[np.ndarray] = []
        labels: list[int] = []
        end = len(df) - self.future_bars - 1
        count = 0

        for idx in range(self.warmup, end, self.step):
            if count >= self.max_samples:
                break
            chunk = df.iloc[max(0, idx - self.render_bars + 1): idx + 1]
            if len(chunk) < 30:
                continue
            img = render_candlestick_chart(chunk, bars=min(self.render_bars, len(chunk)), width=320, height=200)
            if img is None:
                continue
            lbl = _label_from_future(df, idx, self.future_bars, self.profit_threshold)
            images.append(img)
            labels.append(lbl)
            count += 1

        min_samples = 40
        if len(images) < min_samples:
            return {
                "enabled": False,
                "error": (
                    f"عيّنات غير كافية ({len(images)}) — تحتاج ≥{min_samples}. "
                    f"جرّب تقليل profit_threshold أو step في chart_vision_engine.cnn_train"
                ),
                "samples": len(images),
            }

        n_val = max(8, int(len(images) * self.val_split))
        n_train = len(images) - n_val
        perm = np.random.default_rng(42).permutation(len(images))
        train_idx, val_idx = perm[n_val:], perm[:n_val]

        def _to_tensor(imgs, lbls):
            xs, ys = [], []
            for img, lbl in zip(imgs, lbls):
                t = preprocess_chart_image(img, size=128)
                if t is None:
                    raise ValueError("فشل تحضير صورة للتدريب")
                xs.append(t.squeeze(0).numpy())
                ys.append(lbl)
            return torch.from_numpy(np.stack(xs)), torch.tensor(ys, dtype=torch.long)

        x_train, y_train = _to_tensor([images[i] for i in train_idx], [labels[i] for i in train_idx])
        x_val, y_val = _to_tensor([images[i] for i in val_idx], [labels[i] for i in val_idx])

        train_loader = DataLoader(TensorDataset(x_train, y_train), batch_size=self.batch_size, shuffle=True)
        val_loader = DataLoader(TensorDataset(x_val, y_val), batch_size=self.batch_size)

        model = ChartVisionCNN()
        opt = torch.optim.Adam(model.parameters(), lr=self.lr)
        criterion = nn.CrossEntropyLoss()

        best_acc = 0.0
        for epoch in range(self.epochs):
            model.train()
            for xb, yb in train_loader:
                opt.zero_grad()
                loss = criterion(model(xb), yb)
                loss.backward()
                opt.step()

            model.eval()
            correct = total = 0
            with torch.no_grad():
                for xb, yb in val_loader:
                    pred = model(xb).argmax(dim=1)
                    correct += (pred == yb).sum().item()
                    total += len(yb)
            acc = correct / total if total else 0
            best_acc = max(best_acc, acc)

        self.model_dir.mkdir(parents=True, exist_ok=True)
        weights_path = self.model_dir / "chart_cnn.pt"
        meta_path = self.model_dir / "chart_cnn.json"
        torch.save(model.state_dict(), weights_path)

        label_counts = {"SELL": 0, "HOLD": 0, "BUY": 0}
        for lbl in labels:
            label_counts[CLASS_TO_SIGNAL.get(lbl, "HOLD")] += 1

        meta = {
            "trained_at": datetime.now().isoformat(),
            "symbol": self.symbol,
            "timeframe": self.timeframe,
            "samples": len(images),
            "train_samples": n_train,
            "val_samples": n_val,
            "val_accuracy": round(best_acc, 4),
            "epochs": self.epochs,
            "label_distribution": label_counts,
            "future_bars": self.future_bars,
            "profit_threshold": self.profit_threshold,
        }
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)

        return {"enabled": True, **meta, "weights_path": str(weights_path)}

    @staticmethod
    def get_last() -> Optional[dict]:
        return _last_train
