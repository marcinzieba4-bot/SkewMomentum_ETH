#!/usr/bin/env python3
"""Luck and stress checks of the v2 rules (about 30 seconds on 4 cores). Every line is the same model with one thing changed."""
import math
from multiprocessing import Pool
import numpy as np
from model import ACCOUNT, SHOCKS, monthly, run, stats, trend

SPLIT = (("2021-12-01", "2024-05-31"), ("2024-06-01", None), ("2021-12-01", None))
TESTS = {
    "v2 (60 days)": {}, "month-end nearest 30 days": dict(target=30), "month-end nearest 90 days": dict(target=90), "weekly, about 21 days": dict(target=21),
    "option cost 0.5 vol points": dict(spread=.005), "option cost 2 vol points": dict(spread=.02), "option cost 3 vol points": dict(spread=.03),
    "21 days, 2 vol points": dict(target=21, spread=.02), "21 days, 3 vol points": dict(target=21, spread=.03),
    "hedge ignores the vote (old v2)": dict(put_hedge=(.5, .5), call_hedge=(0., 0.)), "21 days, old v2 hedge": dict(target=21, put_hedge=(.5, .5), call_hedge=(0., 0.)), "no perp hedge": dict(put_hedge=(0., 0.), call_hedge=(0., 0.)),
    "no crash put": dict(crash_put=0.), "no call buy-back": dict(buyback=9.), "buy-back at +7.5%": dict(buyback=.075), "buy-back at +12.5%": dict(buyback=.125),
    "votes 12/25/38 days": dict(lookbacks=(12, 25, 38)), "votes 16/32/48 days": dict(lookbacks=(16, 32, 48)), "28 days only": dict(lookbacks=(28,)),
    **{f"trade on {n} only": dict(weekdays=(i,)) for i, n in enumerate("Mon Tue Wed Thu Fri".split())},
}


def job(a): return run(*a)


if __name__ == "__main__":
    with Pool(4) as p: r = p.map(job, [(c, k) for k in TESTS.values() for c in ("ETH", "BTC")])
    B = {n: r[2*i] + r[2*i+1] for i, n in enumerate(TESTS)}
    print(f"{'average month / Sharpe / drawdown':34s}{'to May 2024':>24s}{'from June 2024':>26s}{'all':>26s}   worst day if prices jump -30/-40/-50%, $k")
    for n, z in B.items():
        print(f"{n:34s}" + "  ".join("%7.0f %5.2f %10.0f" % (s["avg"], s["sharpe"], s["dd"]) for s in (stats(z.pnl, *q) for q in SPLIT)) + "   " + "/".join(f"{z[k].loc['2021-12-01':].min()/1000:.0f}" for k in ("-30%", "-40%", "-50%")))
    T = trend("ETH") + trend("BTC"); O = B["v2 (60 days)"]; k = monthly(O.pnl).std() / monthly(T.pnl).std()
    for lb in ((14, 28, 42), (7, 14, 28), (12, 25, 38), (16, 32, 48), (21, 42, 63), (28,)):
        z = (trend("ETH", lb) + trend("BTC", lb)) * k
        print(f"{'trend perps only ' + '/'.join(map(str, lb)):34s}" + "  ".join("%7.0f %5.2f %10.0f" % (s["avg"], s["sharpe"], s["dd"]) for s in (stats(z.pnl, *q) for q in SPLIT)) + "   " + "/".join(f"{z[q].loc['2021-12-01':].min()/1000:.0f}" for q in ("-30%", "-40%", "-50%")))
    for n, z in (("options book", O), ("trend perps only, same volatility", T * k)):
        g = monthly(z.pnl); s = g.sort_values()[:-5]; a, rng = g.values, np.random.default_rng(1); b = np.array([[a[(np.arange(3) + q) % len(a)] for q in rng.integers(0, len(a), len(a)//3)] for _ in range(5000)]).reshape(5000, -1); q = b.mean(1) / b.std(1) * math.sqrt(12)
        c = z.pnl.loc["2021-06-01":].cumsum(); dd = c - c.cummax(); y = z.loc["2021-12-01":]
        print(f"\n{n}: without its best 5 months {s.mean():.0f} a month, Sharpe {s.mean()/s.std()*math.sqrt(12):.2f}; worst month {g.min():.0f}; up months {(g > 0).mean():.0%}\n  resampled history: Sharpe 5-95% {np.quantile(q, .05):.2f} to {np.quantile(q, .95):.2f}; average at or below zero in {(b.mean(1) <= 0).mean():.0%}")
        print("  equity left after the jump, having started $150k at the worst peak:", {j: round((ACCOUNT + dd + z[j].reindex(dd.index)).min()) for j in SHOCKS}, "\n  by year:", y.pnl.groupby(y.index.year).sum().round(-2).to_dict(), "option/perp cost a month:", round(y.option_cost.sum() / len(y) * 30.4), round(y.perp_cost.sum() / len(y) * 30.4))
