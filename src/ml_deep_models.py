"""
ml_deep_models.py — نماذج التعلم العميق (LSTM / CNN / Transformer+Attention).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import numpy as np
from loguru import logger

TORCH_AVAILABLE = False
try:
    import torch
    import torch.nn as nn
    from torch.utils.data import DataLoader, TensorDataset

    TORCH_AVAILABLE = True
except ImportError:
    torch = None  # type: ignore
    nn = None  # type: ignore


SEQ_LEN = 20
NUM_CLASSES = 3  # SELL=0, HOLD=1, BUY=2


def label_to_class(y: np.ndarray) -> np.ndarray:
    mapping = {-1: 0, 0: 1, 1: 2}
    return np.array([mapping.get(int(v), 1) for v in y], dtype=np.int64)


def class_to_signal(cls: int) -> str:
    return {0: "SELL", 1: "HOLD", 2: "BUY"}.get(int(cls), "HOLD")


def _class_weights(y_cls: np.ndarray) -> Optional["torch.Tensor"]:
    if not TORCH_AVAILABLE or len(y_cls) == 0:
        return None
    counts = np.bincount(y_cls, minlength=NUM_CLASSES).astype(np.float64)
    counts = np.maximum(counts, 1.0)
    weights = len(y_cls) / (NUM_CLASSES * counts)
    return torch.tensor(weights, dtype=torch.float32)


if TORCH_AVAILABLE:

    class _LSTMModel(nn.Module):
        def __init__(self, n_features: int, hidden: int = 64, layers: int = 2, dropout: float = 0.2):
            super().__init__()
            self.lstm = nn.LSTM(
                n_features, hidden, num_layers=layers,
                batch_first=True, dropout=dropout if layers > 1 else 0,
            )
            self.attn = nn.Linear(hidden, 1)
            self.head = nn.Sequential(
                nn.Linear(hidden, 32),
                nn.ReLU(),
                nn.Dropout(dropout),
                nn.Linear(32, NUM_CLASSES),
            )

        def forward(self, x):
            out, _ = self.lstm(x)
            weights = torch.softmax(self.attn(out), dim=1)
            context = (out * weights).sum(dim=1)
            return self.head(context)

    class _CNNModel(nn.Module):
        def __init__(self, n_features: int, channels: int = 32):
            super().__init__()
            self.conv = nn.Sequential(
                nn.Conv1d(n_features, channels, kernel_size=3, padding=1),
                nn.ReLU(),
                nn.Conv1d(channels, channels * 2, kernel_size=3, padding=1),
                nn.ReLU(),
                nn.AdaptiveAvgPool1d(1),
            )
            self.head = nn.Linear(channels * 2, NUM_CLASSES)

        def forward(self, x):
            x = x.transpose(1, 2)
            x = self.conv(x).squeeze(-1)
            return self.head(x)

    class _TransformerModel(nn.Module):
        def __init__(self, n_features: int, d_model: int = 64, nhead: int = 4, layers: int = 2):
            super().__init__()
            self.input_proj = nn.Linear(n_features, d_model)
            enc_layer = nn.TransformerEncoderLayer(
                d_model=d_model, nhead=nhead, dim_feedforward=128,
                batch_first=True, dropout=0.1,
            )
            self.encoder = nn.TransformerEncoder(enc_layer, num_layers=layers)
            self.attn_pool = nn.Linear(d_model, 1)
            self.head = nn.Linear(d_model, NUM_CLASSES)

        def forward(self, x):
            x = self.input_proj(x)
            x = self.encoder(x)
            w = torch.softmax(self.attn_pool(x), dim=1)
            pooled = (x * w).sum(dim=1)
            return self.head(pooled)


def build_sequences(X: np.ndarray, y: np.ndarray, seq_len: int = SEQ_LEN):
    xs, ys = [], []
    for i in range(seq_len, len(X)):
        xs.append(X[i - seq_len:i])
        ys.append(y[i])
    if not xs:
        return np.empty((0, seq_len, X.shape[1])), np.empty(0)
    return np.array(xs, dtype=np.float32), np.array(ys, dtype=np.int64)


class DeepModelTrainer:
    """تدريب وحفظ نموذج عميق واحد مع تحقق زمني."""

    def __init__(self, model_type: str = "lstm", device: Optional[str] = None):
        if not TORCH_AVAILABLE:
            raise RuntimeError("PyTorch غير مثبت — pip install torch")
        self.model_type = model_type.lower()
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model = None
        self.n_features = 0
        self.seq_len = SEQ_LEN

    def _build_model(self, n_features: int):
        builders = {
            "lstm": lambda: _LSTMModel(n_features),
            "cnn": lambda: _CNNModel(n_features),
            "transformer": lambda: _TransformerModel(n_features),
        }
        if self.model_type not in builders:
            raise ValueError(f"نوع غير مدعوم: {self.model_type}")
        self.n_features = n_features
        self.model = builders[self.model_type]().to(self.device)

    def train(
        self,
        X: np.ndarray,
        y: np.ndarray,
        epochs: int = 30,
        batch_size: int = 64,
        lr: float = 1e-3,
        seq_len: int = SEQ_LEN,
        val_split: float = 0.2,
        patience: int = 5,
    ) -> dict:
        self.seq_len = seq_len
        y_cls = label_to_class(y)
        X_seq, y_seq = build_sequences(X, y_cls, seq_len)
        if len(X_seq) < batch_size * 2:
            raise ValueError(f"عينات غير كافية للتسلسل ({len(X_seq)})")

        split_idx = max(batch_size, int(len(X_seq) * (1 - val_split)))
        X_tr, X_va = X_seq[:split_idx], X_seq[split_idx:]
        y_tr, y_va = y_seq[:split_idx], y_seq[split_idx:]

        self._build_model(X.shape[1])
        cw = _class_weights(y_tr)
        criterion = nn.CrossEntropyLoss(weight=cw.to(self.device) if cw is not None else None)

        train_loader = DataLoader(
            TensorDataset(torch.tensor(X_tr), torch.tensor(y_tr, dtype=torch.long)),
            batch_size=batch_size,
            shuffle=False,
        )
        val_loader = DataLoader(
            TensorDataset(torch.tensor(X_va), torch.tensor(y_va, dtype=torch.long)),
            batch_size=batch_size,
            shuffle=False,
        )
        optimizer = torch.optim.Adam(self.model.parameters(), lr=lr)

        best_val_acc = 0.0
        best_state = None
        wait = 0
        losses = []
        last_epoch = 0

        for epoch in range(epochs):
            last_epoch = epoch + 1
            self.model.train()
            epoch_loss = 0.0
            for xb, yb in train_loader:
                xb, yb = xb.to(self.device), yb.to(self.device)
                optimizer.zero_grad()
                loss = criterion(self.model(xb), yb)
                loss.backward()
                optimizer.step()
                epoch_loss += loss.item()
            avg_loss = epoch_loss / max(len(train_loader), 1)
            losses.append(avg_loss)

            val_acc = self._accuracy(val_loader)
            if val_acc > best_val_acc:
                best_val_acc = val_acc
                best_state = {k: v.cpu().clone() for k, v in self.model.state_dict().items()}
                wait = 0
            else:
                wait += 1
                if wait >= patience:
                    logger.debug(f"{self.model_type}: early stop epoch {epoch + 1}")
                    break

            if (epoch + 1) % 10 == 0:
                logger.debug(
                    f"{self.model_type} epoch {epoch + 1}/{epochs} "
                    f"loss={avg_loss:.4f} val_acc={val_acc:.2%}"
                )

        if best_state:
            self.model.load_state_dict(best_state)

        train_acc = self._accuracy(train_loader)
        val_acc_final = self._accuracy(val_loader)
        return {
            "train_accuracy": round(train_acc, 4),
            "val_accuracy": round(val_acc_final, 4),
            "best_val_accuracy": round(best_val_acc, 4),
            "final_loss": round(losses[-1], 4) if losses else 0.0,
            "epochs": last_epoch,
            "early_stopped": wait >= patience,
        }

    def _accuracy(self, loader) -> float:
        self.model.eval()
        correct, total = 0, 0
        with torch.no_grad():
            for xb, yb in loader:
                xb, yb = xb.to(self.device), yb.to(self.device)
                preds = self.model(xb).argmax(dim=1)
                correct += (preds == yb).sum().item()
                total += len(yb)
        return correct / total if total else 0.0

    def predict(self, X_seq: np.ndarray) -> tuple[str, float]:
        if self.model is None:
            return "HOLD", 0.0
        self.model.eval()
        with torch.no_grad():
            t = torch.tensor(X_seq, dtype=torch.float32).to(self.device)
            probs = torch.softmax(self.model(t), dim=1).cpu().numpy()[0]
        cls = int(probs.argmax())
        return class_to_signal(cls), float(probs[cls])

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        torch.save({
            "model_type": self.model_type,
            "state_dict": self.model.state_dict(),
            "n_features": self.n_features,
            "seq_len": self.seq_len,
        }, path)
        meta = path.with_suffix(".json")
        meta.write_text(json.dumps({
            "model_type": self.model_type,
            "n_features": self.n_features,
            "seq_len": self.seq_len,
            "framework": "pytorch",
        }, indent=2), encoding="utf-8")

    def load(self, path: Path) -> None:
        ckpt = torch.load(path, map_location=self.device, weights_only=False)
        self.model_type = ckpt["model_type"]
        self.n_features = ckpt["n_features"]
        self.seq_len = ckpt.get("seq_len", SEQ_LEN)
        self._build_model(self.n_features)
        self.model.load_state_dict(ckpt["state_dict"])
        self.model.eval()


def is_torch_available() -> bool:
    return TORCH_AVAILABLE
