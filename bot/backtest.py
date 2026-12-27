"""Local uji for the certainty-carry strategy (no network).

Two lenses on the live candidate shape (favorites 0.90-0.9985 resolving
inside the window, certainty-tier sizing, cluster caps):

1. Deterministic theta path: every favorite drifts linearly to 1.0 at its
   resolution day; daily equity splits feed the race MPPM(gamma=10).
2. Monte Carlo: each contract resolves against the favorite with probability
   (1 - fav) (market price = true probability, zero edge) and the position
   is marked down on the resolution day; 20k trials give the MPPM
   distribution and the chance of beating the cash par floor (MPPM > 0).

MPPM(gamma) over daily log excess returns r_t (365 periods/year):
    (365 / ((1-gamma) * T)) * log(mean(exp((1-gamma) * r_t)))  ... per-day
annualized the way the sealed scorer describes (eight UTC day splits).
"""
from __future__ import annotations

import math
import random
import statistics

# (name, favorite price, resolution day index 0..7, equity fraction)
BOOK = [
    ("Jesus NO", 0.9985, 4, 0.020), ("Xi NO", 0.9985, 4, 0.020),
    ("Variational NO", 0.9985, 4, 0.020), ("Iran regime NO", 0.9975, 4, 0.020),
    ("Trump NO", 0.9975, 4, 0.020), ("Putin NO", 0.9975, 4, 0.020),
    ("Hormuz NO", 0.9975, 4, 0.020), ("US invade Iran NO", 0.9955, 4, 0.020),
    ("Clarity NO", 0.9955, 4, 0.020), ("Jensen NO", 0.9950, 4, 0.020),
    ("Maduro YES", 0.9935, 4, 0.020), ("BTC dip35k NO", 0.9925, 4, 0.020),
    ("RU ceasefire NO", 0.9920, 4, 0.020), ("Hegseth NO", 0.9915, 4, 0.020),
    ("Ceasefire Dec28 YES", 0.9700, 2, 0.015),
    ("Cuban regime NO", 0.9705, 4, 0.015),
    ("BTC dip46k NO", 0.9525, 1, 0.011), ("Diaz custody NO", 0.9510, 4, 0.011),
    ("Cuba invade NO", 0.9395, 4, 0.008), ("Google AI NO", 0.9380, 4, 0.008),
    ("Ceasefire Dec31 YES", 0.9250, 4, 0.008),
]
DAYS = 8
GAMMA = 10.0
SPREAD_COST = 0.0015  # fraction of notional paid crossing the spread


def mppm(daily_returns: list[float], gamma: float = GAMMA) -> float:
    t = len(daily_returns)
    m = statistics.fmean(math.exp((1 - gamma) * r) for r in daily_returns)
    return (365.0 / ((1 - gamma) * t)) * math.log(m)


def theta_path() -> list[float]:
    equity = [1.0] * DAYS
    for _name, fav, res_day, frac in BOOK:
        qty_value = frac / fav  # payout if favorite wins, per unit equity
        for d in range(DAYS):
            if d >= res_day:
                price = 1.0
            else:
                price = fav + (1.0 - fav) * (d + 1) / (res_day + 1)
            equity[d] += qty_value * price - frac - frac * SPREAD_COST
    returns, prev = [], 1.0
    for e in equity:
        returns.append(math.log(e / prev))
        prev = e
    return returns


def monte_carlo(trials: int = 20000, seed: int = 20261227) -> dict:
    rng = random.Random(seed)
    scores, finals = [], []
    for _ in range(trials):
        equity = [1.0] * DAYS
        for _name, fav, res_day, frac in BOOK:
            win = rng.random() < fav
            for d in range(DAYS):
                if d < res_day:
                    price = fav + (1.0 - fav) * (d + 1) / (res_day + 1)
                else:
                    price = 1.0 if win else 0.0
                equity[d] += (frac / fav) * price - frac - frac * SPREAD_COST
        returns, prev = [], 1.0
        for e in equity:
            returns.append(math.log(max(e, 1e-9) / prev))
            prev = e
        scores.append(mppm(returns))
        finals.append(equity[-1] - 1.0)
    scores.sort()
    return {
        "mean_mppm": statistics.fmean(scores),
        "median_mppm": scores[len(scores) // 2],
        "p10_mppm": scores[len(scores) // 10],
        "p90_mppm": scores[9 * len(scores) // 10],
        "prob_beat_par": sum(1 for s in scores if s > 0) / len(scores),
        "mean_return": statistics.fmean(finals),
        "worst_return": min(finals),
    }


if __name__ == "__main__":
    exposure = sum(f for *_x, f in BOOK)
    theta = theta_path()
    print(f"book: {len(BOOK)} positions, exposure {exposure:.1%} of equity")
    print("theta daily returns:", [f"{r:+.5f}" for r in theta])
    print(f"theta total return {math.exp(sum(theta)) - 1:+.4%}  "
          f"MPPM(gamma=10) {mppm(theta):+.4f}")
    mc = monte_carlo()
    for k, v in mc.items():
        print(f"MC {k}: {v:+.4f}" if "prob" not in k else f"MC {k}: {v:.1%}")
