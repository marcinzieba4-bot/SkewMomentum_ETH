#!/usr/bin/env python3
"""Luck and stress checks of the v2 rules (about 10 seconds on 4 cores). Every line is the same model with one thing changed."""
import math
from multiprocessing import Pool
import numpy as np
from model import ACCOUNT, DAYS, SHOCKS, run, stats

SPLIT = (("2021-12-01", "2024-05-31"), ("2024-06-01", None), ("2021-12-01", None))
TESTS = {
    "v2": {}, "option cost 2 vol points": dict(spread=.02), "option cost 3 vol points": dict(spread=.03),
    "no put hedge": dict(put_hedge=0.), "full put hedge": dict(put_hedge=1.), "no crash put": dict(crash_put=0.), "no call buy-back": dict(buyback=9.),
    "buy-back at +7.5%": dict(buyback=.075), "buy-back at +12.5%": dict(buyback=.125),
    "votes 12/25/38 days": dict(lookbacks=(12, 25, 38)), "votes 16/32/48 days": dict(lookbacks=(16, 32, 48)), "28 days only": dict(lookbacks=(28,)),
    **{f"trade on {n} only": dict(days={i: DAYS[i]}) for i, n in enumerate("Mon Tue Wed Thu Fri".split())},
    "with ladder put, no cover": dict(lad=131000., lad_stops=(.94, .92, .90, .88), lad_cover=0.), "with ladder put, 0.65 cover": dict(lad=131000., lad_stops=(.94, .92, .90, .88)),
}


def job(a): return run(*a)


if __name__ == "__main__":
    with Pool(4) as p: r = p.map(job, [(c, k) for k in TESTS.values() for c in ("ETH", "BTC")])
    B = {n: r[2*i] + r[2*i+1] for i, n in enumerate(TESTS)}
    print(f"{'average month / Sharpe / drawdown':32s}{'to May 2024':>24s}{'from June 2024':>26s}{'all':>26s}   worst day if prices jump -30/-40/-50%, $k")
    for n, z in B.items():
        print(f"{n:32s}" + "  ".join("%7.0f %5.2f %10.0f" % (s["avg"], s["sharpe"], s["dd"]) for s in (stats(z.pnl, *q) for q in SPLIT)) + "   " + "/".join(f"{z[k].loc['2021-12-01':].min()/1000:.0f}" for k in ("-30%", "-40%", "-50%")))
    x = B["v2"].pnl.loc["2021-12-01":]; g = x.groupby([x.index.year, x.index.month]).sum()[1:-1]; s = g.sort_values()[:-5]
    print(f"\nwithout its best 5 months: average month {s.mean():.0f}, Sharpe {s.mean()/s.std()*math.sqrt(12):.2f}")
    a, rng = g.values, np.random.default_rng(1); b = np.array([[a[(np.arange(3) + q) % len(a)] for q in rng.integers(0, len(a), len(a)//3)] for _ in range(5000)]).reshape(5000, -1); q = b.mean(1) / b.std(1) * math.sqrt(12)
    print(f"resampled history (3-month blocks): Sharpe 5-95% {np.quantile(q, .05):.2f} to {np.quantile(q, .95):.2f}; average month at or below zero in {(b.mean(1) <= 0).mean():.0%}")
    z = B["v2"]; c = z.pnl.loc["2021-05-01":].cumsum(); dd = c - c.cummax()
    print("equity left after the jump, having started $150k at the worst peak:", {k: round((ACCOUNT + dd + z[k].reindex(dd.index)).min()) for k in SHOCKS})
