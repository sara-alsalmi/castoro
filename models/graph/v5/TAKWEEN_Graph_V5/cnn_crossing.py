"""Interface for the CNN junction-vs-crossing classifier.

The classifier's weights are NOT in the project repository or in any uploaded file. This module
therefore never produces predictions on its own:

- With no checkpoint attached, `available` is False and `predict` returns None for every point.
  Callers must treat None as "unknown", never as a probability.
- Attach a checkpoint by setting `paths.cnn_crossing_checkpoint` (config.yaml) or by passing
  the path explicitly. Its SHA-256 is recorded in the preflight report.

The expected model contract (to be confirmed against the real checkpoint before use):
input  = grayscale crop of size `crop_px`, centred on the point, scaled to [0, 1];
output = probability that the point is a crossing (1) rather than a junction (0).
"""
from __future__ import annotations

import hashlib
from pathlib import Path

import numpy as np

CROP_PX = 64  # contract value; confirm against the training code before first use


class CrossingClassifier:
    def __init__(self, checkpoint=None, crop_px=CROP_PX):
        self.crop_px = crop_px
        self.checkpoint = Path(checkpoint) if checkpoint else None
        self.model = None
        self.status = "NOT ATTACHED: no checkpoint path given"
        if self.checkpoint is not None:
            if not self.checkpoint.exists():
                self.status = f"MISSING: {self.checkpoint}"
            else:
                self.status = f"found (sha256 {self._sha()}); not loaded: load_fn not registered"

    @property
    def available(self):
        return self.model is not None

    def _sha(self):
        return hashlib.sha256(self.checkpoint.read_bytes()).hexdigest()

    def register_loader(self, load_fn):
        """Attach a loader once the checkpoint format is confirmed: load_fn(path) -> callable(crop)->prob."""
        if self.checkpoint is None or not self.checkpoint.exists():
            raise FileNotFoundError(self.status)
        self.model = load_fn(self.checkpoint)
        self.status = f"loaded (sha256 {self._sha()})"

    def predict(self, gray, points_xy):
        """Return a list of probabilities (or None entries) for the given (x, y) points."""
        if not self.available:
            return [None] * len(points_xy)
        h, w = gray.shape[:2]
        r = self.crop_px // 2
        out = []
        for x, y in points_xy:
            x, y = int(round(x)), int(round(y))
            x0, y0 = max(0, x - r), max(0, y - r)
            crop = gray[y0:min(h, y + r), x0:min(w, x + r)]
            if crop.size == 0:
                out.append(None)
                continue
            crop = np.asarray(crop, np.float32) / 255.0
            out.append(float(self.model(crop)))
        return out

    def as_callable(self, gray):
        """Adapter for reconstruct(crossing_prob=...): callable(y, x) -> probability or None."""
        def fn(y, x):
            return self.predict(gray, [(x, y)])[0]
        return fn if self.available else None
