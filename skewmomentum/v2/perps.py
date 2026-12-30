#!/usr/bin/env python3
"""Perps only: the 14/28/42-day vote on ETH and BTC, no options. Simulated only. Runs in seconds from data/perps_2h.csv.gz.

At each check: all three returns up = full long perp ($65,000 per coin), two of three = one third, otherwise flat. Size x min(1.5, 65% / vol).
Costs 0.07% of every trade plus real funding. Results are the average of 12 versions that check once a day at 00:00, 02:00 ... 22:00 UTC,
so no hour can be lucky. Data: Deribit perps, 14 Mar 2019 - 30 Dec 2026, every two hours: price, DVOL of the hour before (30-day realised
vol before 24 Mar 2021), and the funding paid over the next two hours (counted as zero before 30 Apr 2019, when Deribit's history starts).
"""
import math
from pathlib import Path
import numpy as np, pandas as pd
N, LOOKBACKS, COST = 65000., (14, 28, 42), .0007


def run(o, hour):
    i = np.where(o.index.hour == hour)[0]; i = i[i > 0]; S = o.price.values[i]; c = np.r_[0, np.cumsum(o.funding.values)]; F = np.r_[np.diff(c[i]), 0]; vote = np.zeros(len(i))
    for l in LOOKBACKS: vote[l:] += np.sign(S[l:] - S[:-l]) / len(LOOKBACKS)
    vote[:max(LOOKBACKS)] = 0
    p = np.nan_to_num(np.maximum(vote, 0) * N / S * np.minimum(1.5, .65 / o.vol.values[i]))  # coins held until the next check
    pnl = np.r_[0, p[:-1] * np.diff(S)] - np.r_[0, (p * S * F)[:-1]] - np.abs(np.diff(np.r_[0, p])) * S * COST
    return pd.DataFrame(dict(pnl=pnl, position=p * S), o.index[i].normalize())


def months(x):
    """P&L per month, complete months only (every day present)."""
    g = x.groupby(x.index.to_period("M")).agg(["sum", "count"]); return g["sum"][g["count"] == g.index.days_in_month]


def stats(x):
    g = months(x); c = x.cumsum()
    return "month %7.0f  Sharpe %5.2f  deepest fall %8.0f  worst month %8.0f  up months %3.0f%%" % (g.mean(), g.mean() / g.std() * math.sqrt(12), (c - c.cummax().clip(lower=0)).min(), g.min(), 100 * (g > 0).mean())


if __name__ == "__main__":
    d = pd.read_csv(Path(__file__).parent / "data/perps_2h.csv.gz", index_col="time", parse_dates=True); ix = pd.date_range("2019-05-01", d.index[-1].date())
    P = {(c, h): run(d[d.coin == c], h).reindex(ix).fillna(0) for c in ("ETH", "BTC") for h in range(0, 24, 2)}; Z = sum(P.values()) / 12
    for n, a, b in (("May 2019 - Mar 2021, not used before", None, "2021-03-31"), ("Dec 2021 - May 2024", "2021-12-01", "2024-05-31"), ("Jun 2024 - Dec 2026", "2024-06-01", None), ("Dec 2021 - Dec 2026", "2021-12-01", None), ("all", None, None)): print(f"{n:38s}{stats(Z.pnl.loc[a:b])}")
    for h in range(0, 24, 2): print(f"  checked at {h:02d}:00, from Dec 2021     {stats((P['ETH', h] + P['BTC', h]).pnl.loc['2021-12-01':])}")
