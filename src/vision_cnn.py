"""
vision_cnn.py — شبكة عصبية خفيفة لتصنيف صور الشارت (اختياري — PyTorch).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

import numpy as np

TORCH_AVAILABLE = False
try:
    import torch
    import torch.nn as nn
    TORCH_AVAILABLE = True
except ImportError:
    torch = None  # type: ignore
    nn = None  # type: ignore

NUM_CLASSES = 3  # SELL=0, HOLD=1, BUY=2
CLASS_TO_SIGNAL = {0: "SELL", 1: "HOLD", 2: "BUY"}


if TORCH_AVAILABLE:

    class ChartVisionCNN(nn.Module):
        """CNN مخصّص لصور الشموع — 3 طبقات conv + classifier."""

        def __init__(self, in_channels: int = 3, base_filters: int = 16):
            super().__init__()
            self.features = nn.Sequential(
                nn.Conv2d(in_channels, base_filters, 5, stride=2, padding=2),
                nn.BatchNorm2d(base_filters),
                nn.ReLU(inplace=True),
                nn.MaxPool2d(2),
                nn.Conv2d(base_filters, base_filters * 2, 3, padding=1),
                nn.BatchNorm2d(base_filters * 2),
                nn.ReLU(inplace=True),
                nn.MaxPool2d(2),
                nn.Conv2d(base_filters * 2, base_filters * 4, 3, padding=1),
                nn.BatchNorm2d(base_filters * 4),
                nn.ReLU(inplace=True),
                nn.AdaptiveAvgPool2d((4, 4)),
            )
            self.classifier = nn.Sequential(
                nn.Flatten(),
                nn.Linear(base_filters * 4 * 16, 64),
                nn.ReLU(inplace=True),
                nn.Dropout(0.3),
                nn.Linear(64, NUM_CLASSES),
            )

        def forward(self, x):
            return self.classifier(self.features(x))


def preprocess_chart_image(img: np.ndarray, size: int = 128) -> Optional["torch.Tensor"]:
    """تحضير صورة للشبكة: resize + normalize."""
    if not TORCH_AVAILABLE or img is None:
        return None
    try:
        import cv2
        resized = cv2.resize(img, (size, size), interpolation=cv2.INTER_AREA)
    except ImportError:
        from PIL import Image
        pil = Image.fromarray(img.astype(np.uint8))
        resized = np.array(pil.resize((size, size)))

    arr = resized.astype(np.float32) / 255.0
    if arr.ndim == 2:
        arr = np.stack([arr] * 3, axis=-1)
    arr = arr.transpose(2, 0, 1)
    return torch.from_numpy(arr).unsqueeze(0)


class ChartVisionCNNPredictor:
    """تحميل وتشغيل CNN المدرب على صور الشارت."""

    def __init__(self, model_dir: Path):
        self.model_dir = Path(model_dir)
        self.model: Optional[ChartVisionCNN] = None
        self._loaded = False

    def load(self) -> bool:
        if not TORCH_AVAILABLE:
            return False
        weights = self.model_dir / "chart_cnn.pt"
        meta_path = self.model_dir / "chart_cnn.json"
        if not weights.exists():
            return False
        try:
            self.model = ChartVisionCNN()
            self.model.load_state_dict(torch.load(weights, map_location="cpu"))
            self.model.eval()
            if meta_path.exists():
                with open(meta_path, "r", encoding="utf-8") as f:
                    self._meta = json.load(f)
            self._loaded = True
            return True
        except Exception:
            self.model = None
            self._loaded = False
            return False

    @property
    def is_loaded(self) -> bool:
        return self._loaded and self.model is not None

    def predict(self, img: np.ndarray) -> Optional[dict]:
        if not self.is_loaded:
            return None
        tensor = preprocess_chart_image(img)
        if tensor is None:
            return None
        with torch.no_grad():
            logits = self.model(tensor)
            probs = torch.softmax(logits, dim=1).numpy()[0]
        cls = int(np.argmax(probs))
        conf = float(probs[cls])
        return {
            "signal": CLASS_TO_SIGNAL.get(cls, "HOLD"),
            "confidence": conf,
            "probabilities": {
                "SELL": round(float(probs[0]), 3),
                "HOLD": round(float(probs[1]), 3),
                "BUY": round(float(probs[2]), 3),
            },
            "method": "chart_cnn",
        }
