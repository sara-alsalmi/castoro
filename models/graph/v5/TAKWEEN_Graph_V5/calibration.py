"""Probability calibration on out-of-fold scores, and reliability reporting.

Isotonic regression is fitted on out-of-fold scores only (never on the drawing being evaluated).
Calibrated values are model probabilities. They are not accuracy. Accuracy is measured separately
with the verified metrics.
"""
from __future__ import annotations

import numpy as np
from sklearn.isotonic import IsotonicRegression


def fit_isotonic(scores, labels):
    scores = np.asarray(scores, float)
    labels = np.asarray(labels, float)
    if len(scores) < 10 or labels.min() == labels.max():
        raise ValueError("calibration needs >= 10 out-of-fold scores with both classes present")
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
    iso.fit(scores, labels)
    return iso


def expected_calibration_error(probs, labels, bins=10):
    probs = np.asarray(probs, float)
    labels = np.asarray(labels, float)
    edges = np.linspace(0, 1, bins + 1)
    ece, rows = 0.0, []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (probs >= lo) & (probs < hi if hi < 1 else probs <= hi)
        n = int(m.sum())
        if n == 0:
            rows.append(dict(lo=float(lo), hi=float(hi), n=0, mean_prob=None, observed=None))
            continue
        mp, ob = float(probs[m].mean()), float(labels[m].mean())
        ece += n / len(probs) * abs(mp - ob)
        rows.append(dict(lo=float(lo), hi=float(hi), n=n, mean_prob=mp, observed=ob))
    return float(ece), rows
