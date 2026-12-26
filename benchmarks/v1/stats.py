"""Exact binomial intervals, in plain Python (no dependency added).

Clopper-Pearson: the bounds are the values of p at which the observed
count sits exactly on the edge of the binomial tail. They are found by
bisection on the exact binomial sum, so no approximation is involved
beyond floating point.
"""
from __future__ import annotations

from math import comb


def _cdf(k: int, n: int, p: float) -> float:
    """P(X <= k) for X ~ Binomial(n, p)."""
    return sum(comb(n, i) * p**i * (1.0 - p) ** (n - i) for i in range(k + 1))


def _bisect(fn, target: float, increasing: bool) -> float:
    lo, hi = 0.0, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if (fn(mid) < target) == increasing:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2.0


def clopper_pearson(k: int, n: int, level: float = 0.95) -> tuple[float, float] | None:
    """Exact two-sided interval for k successes in n trials.

    Returns None when n is 0: with no data the rate is undefined, and an
    undefined rate has no interval.
    """
    if n == 0:
        return None
    if not 0 <= k <= n:
        raise ValueError(f"need 0 <= k <= n, got k={k}, n={n}")
    tail = (1.0 - level) / 2.0
    # Lower bound: P(X >= k) = tail, which rises with p.
    low = 0.0 if k == 0 else _bisect(lambda p: 1.0 - _cdf(k - 1, n, p), tail, True)
    # Upper bound: P(X <= k) = tail, which falls as p rises.
    high = 1.0 if k == n else _bisect(lambda p: _cdf(k, n, p), tail, False)
    return low, high


def fmt_rate(k: int, n: int, level: float = 0.95) -> str:
    """'k/n = 0.xxx (95% exact CI a to b)', or 'undefined' with no data."""
    interval = clopper_pearson(k, n, level)
    if interval is None:
        return "undefined (0 cases, no rate and no interval)"
    low, high = interval
    return f"{k}/{n} = {k / n:.3f} ({level:.0%} exact CI {low:.3f} to {high:.3f})"
