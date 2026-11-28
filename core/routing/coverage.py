"""Patrol coverage and greedy max-coverage placement.

Travel time here is straight-line distance x detour factor at a fixed speed: a placeholder
until the OSM road graph (context §5.6) replaces `travel_min`.
"""

from __future__ import annotations

import numpy as np

from core.config import load_params

DETOUR = 1.3  # road distance / straight-line distance
SPEED_KMH = 60.0


def travel_min(dist_km: np.ndarray) -> np.ndarray:
    delay = load_params()["interception"]["dispatch_delay_min"]
    return delay + dist_km * DETOUR / SPEED_KMH * 60.0


def p_intercept(t_min: np.ndarray, helper: tuple[float, float]) -> np.ndarray:
    """P(patrol_time < helper_time) with helper_time ~ Uniform(lo, hi)."""
    lo, hi = helper
    return np.clip((hi - t_min) / (hi - lo), 0.0, 1.0)


def _reach(px: np.ndarray, py: np.ndarray, x: np.ndarray, y: np.ndarray, helper) -> np.ndarray:
    """(n_points, n_cells) interception probability. Coordinates in metres."""
    d_km = np.hypot(px[:, None] - x[None, :], py[:, None] - y[None, :]) / 1000.0
    return p_intercept(travel_min(d_km), helper)


def coverage(px, py, x, y, p, helper) -> float:
    """Expected intercepted share: sum_cells p * max_k P(reach | patrol k)."""
    if len(px) == 0:
        return 0.0
    r = _reach(np.asarray(px), np.asarray(py), x, y, helper)
    return float(np.sum(p * r.max(axis=0)) / max(p.sum(), 1e-12))


def greedy_positions(
    x, y, p, n: int, helper, n_candidates: int = 400
) -> tuple[list[int], list[float]]:
    """Pick n cell indices (into x/y/p) greedily; return indices and marginal gains."""
    cand = np.argsort(p)[::-1][:n_candidates]
    r = _reach(x[cand], y[cand], x, y, helper)  # (n_cand, n_cells)
    total = max(p.sum(), 1e-12)
    best = np.zeros_like(p)
    chosen, gains = [], []
    for _ in range(min(n, len(cand))):
        gain = (p[None, :] * np.maximum(r - best[None, :], 0)).sum(axis=1) / total
        k = int(np.argmax(gain))
        chosen.append(int(cand[k]))
        gains.append(float(gain[k]))
        best = np.maximum(best, r[k])
    return chosen, gains
