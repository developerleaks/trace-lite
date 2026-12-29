"""Метрики качества: precision / recall, если в данных есть разметка (колонка label / is_suspicious)."""
from __future__ import annotations

import pandas as pd


def evaluate(tx: pd.DataFrame, threshold: int = 70) -> dict:
    if "label" not in tx.columns:
        return {}
    y = tx["label"].astype(int)
    p = (tx["risk_score"] >= threshold).astype(int)
    tp = int(((p == 1) & (y == 1)).sum())
    fp = int(((p == 1) & (y == 0)).sum())
    fn = int(((p == 0) & (y == 1)).sum())
    tn = int(((p == 0) & (y == 0)).sum())
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    out = {"threshold": threshold, "tp": tp, "fp": fp, "fn": fn, "tn": tn,
           "precision": precision, "recall": recall, "f1": f1}
    if "pattern" in tx.columns:
        rows = []
        for pat, g in tx.groupby("pattern"):
            if pat in ("", "normal"):
                continue
            flagged = (g["risk_score"] >= threshold).mean()
            rows.append({"pattern": pat, "n": len(g), "label": int(g["label"].max()),
                         "share_flagged": flagged})
        out["by_pattern"] = pd.DataFrame(rows)
    return out


def threshold_curve(tx: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for t in range(10, 100, 5):
        m = evaluate(tx, t)
        rows.append({"порог": t, "precision": m["precision"], "recall": m["recall"], "f1": m["f1"]})
    return pd.DataFrame(rows)
