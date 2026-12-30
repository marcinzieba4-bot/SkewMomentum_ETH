#!/usr/bin/env python3
"""Skew Momentum v2 (research version, not the published site): two-month options, no ladder, no roll date.

Every weekday at 08:00 UTC, for ETH and for BTC, open one small trade in the listed month-end expiry nearest 60 days (43 to 77 days):
  vote     = share of the 14-, 28- and 42-day returns that are up (0, 1/3, 2/3 or 1)
  up part  : sell ATM puts, buy the same number of 0.70 puts (crash cover)
  down part: sell ATM calls, buy the same number of 1.10 calls; if the 08:00 price is 10% above entry, buy back the sold
             calls and keep the bought ones
Perp hedge, reset once a day to TODAY's vote, for every open trade:
  sold puts : short perp for 50% of their delta when the vote is fully up, rising to 100% when it is fully down
  sold calls: long perp for 0% of their delta when the vote is fully down, rising to 100% when it is fully up
Everything else is held to expiry. Size: BASE dollars per coin open on average, times min(1.5, 65% / implied vol).
Costs: 1 vol point per option side, 0.03% option fee (cap 12.5% of premium), 0.07% on perps, real funding.
Simulated only: no orders are placed.

  python3 model.py                 summary
  python3 model.py --spread 0.005  the same with half a vol point
"""
import argparse, bisect, datetime as dt, math
from pathlib import Path
import pandas as pd
HERE = Path(__file__).resolve().parent
BASE, ACCOUNT = 131000., 150000.                                           # dollars per coin; account
SHOCKS = {"-30%": (-.3, 1.5), "-40%": (-.4, 1.75), "-50%": (-.5, 2.), "+30%": (.3, 1.2)}      # price move, vol multiplier
CFG = dict(target=60, lookbacks=(14, 28, 42), put_hedge=(.5, 1.), call_hedge=(0., 1.), crash_put=.70, call_wing=1.10, buyback=.10, spread=.01, opt_fee=.0003, perp_cost=.0007, weekdays=(0, 1, 2, 3, 4))
# Vol surface fitted on 370,000 Deribit trades, Fridays Nov 2024 - Dec 2026: iv = DVOL x (level + slope x (DVOL - mean)) x smile(z), z = ln(K/F)/sqrt(T)
TERM = [18, 30, 44, 60, 80, 110, 160]; ZS = [-1.5, -1.05, -.78, -.55, -.37, -.22, 0, .22, .37, .55, .78, 1.05, 1.5]
SURF = {"ETH": dict(mean=.65, level=[.940, .953, .963, .962, .968, .961, .982], slope=[.21, 0, -.11, -.25, -.37, -.50, -.52], smile=[1.29, 1.16, 1.10, 1.055, 1.03, 1.012, 1, 1, 1, 1.02, 1.045, 1.085, 1.17]),
        "BTC": dict(mean=.46, level=[.928, .944, .968, .973, .993, .999, 1.055], slope=[.10, -.04, -.12, -.26, -.45, -.52, -.60], smile=[1.62, 1.38, 1.25, 1.15, 1.087, 1.037, 1, .985, .985, 1.01, 1.07, 1.165, 1.36])}

# Real ETH month-end quotes were 8% below this surface in 2022 and 6% below in 2023, and match it from 2024. BTC has no early quotes: the same cut is assumed.
EARLY = [dt.date(2022, 7, 1).toordinal(), dt.date(2023, 7, 1).toordinal(), dt.date(2024, 7, 1).toordinal()], [.92, .94, 1.]


def interp(x, xs, ys):
    if x <= xs[0]: return ys[0]
    if x >= xs[-1]: return ys[-1]
    j = bisect.bisect_right(xs, x); return ys[j-1] + (ys[j] - ys[j-1]) * (x - xs[j-1]) / (xs[j] - xs[j-1])


def month_end(y, m):
    """Last Friday of the month."""
    d = dt.date(y + m // 12, m % 12 + 1, 1) - dt.timedelta(days=1); return d - dt.timedelta(days=(d.weekday() - 4) % 7)


def expiry(t, target):
    """Listed month-end expiry nearest `target` days, at least 28 days away. Month-ends are listed 92 days ahead, quarter-ends a year. target=21: weekly Friday (v2 before)."""
    if target == 21: return t + dt.timedelta(days={0: 18, 1: 17, 2: 16, 3: 22, 4: 21}[t.weekday()])
    c = [month_end(t.year + (t.month - 1 + k) // 12, (t.month - 1 + k) % 12 + 1) for k in range(7)]
    return min((e for e in c if (e - t).days >= 28 and ((e - t).days <= 91 or e.month % 3 == 0)), key=lambda e: abs((e - t).days - target))


def N(x): return .5 * math.erfc(-x / math.sqrt(2))


def price(S, K, T, v, cp, b):
    """Black-76 on the forward S*exp(b*T), in dollars; returns value and delta."""
    if T <= 0: return (max(K - S, 0.), 0.) if cp == "P" else (max(S - K, 0.), 0.)
    g = math.exp(b * T); F = S * g; sd = v * math.sqrt(T); d1 = (math.log(F / K) + sd * sd / 2) / sd; d2 = d1 - sd
    return (K * N(-d2) - F * N(-d1), g * (N(d1) - 1)) if cp == "P" else (F * N(d1) - K * N(d2), g * N(d1))


class Coin:
    def __init__(self, name):
        d = pd.read_csv(HERE / "data" / f"{name}_daily.csv"); self.t = [dt.date.fromisoformat(x) for x in d.date]; self.S = d.price.tolist(); self.dv = d.dvol.tolist(); self.p = SURF[name]
        self.b = [min(max(.032 + .49 * x, -.3), .4) for x in d.funding30]; self.F = d.funding_next_day.tolist()      # futures premium, measured on dated futures against funding
        self.lt = [math.log(x) for x in TERM]

    def vol(self, i, K, T):
        T = max(T, 1 / 365.); x = math.log(T * 365); p = self.p; a = interp(x, self.lt, p["level"]) + interp(x, self.lt, p["slope"]) * (self.dv[i] - p["mean"])
        return max(interp(self.t[i].toordinal(), *EARLY) * self.dv[i] * min(max(a, .75), 1.2) * interp((math.log(K / self.S[i]) - self.b[i] * T) / math.sqrt(T), ZS, p["smile"]), .05)


def run(name, cfg=None, books=None):
    """Daily P&L (dollars) of one coin at BASE size, and what an instant price shock would do to each day's book."""
    c = {**CFG, **(cfg or {})}; m = Coin(name); sp = c["spread"]; book = []; perp = 0.; out = []; fee = lambda S, v: min(c["opt_fee"] * S, .125 * v)
    exp = {i: expiry(t, c["target"]) for i, t in enumerate(m.t) if t.weekday() in c["weekdays"]}; w = (len(m.t) - 1) / sum((e - m.t[i]).days for i, e in exp.items())      # so that BASE is open on average
    for i, t in enumerate(m.t):
        S, b, pnl, cost = m.S[i], m.b[i], 0., 0.
        up = (1 + sum((S > m.S[i-l]) - (S < m.S[i-l]) for l in c["lookbacks"] if i >= l) / len(c["lookbacks"])) / 2                  # today's vote
        if i: pnl += perp * (S - m.S[i-1]) - perp * m.S[i-1] * m.F[i-1]
        keep = []
        for x in book:                                                      # mark, settle, call-side buy-back
            T = (x["exp"] - t).days / 365.; v = m.vol(i, x["K"], T); val, x["delta"] = price(S, x["K"], T, v, x["cp"], b); pnl += x["q"] * (val - x["val"]); x["val"] = val
            if T <= 0: continue
            if x["leg"] == "sold call" and S >= x["S0"] * (1 + c["buyback"]): cost += abs(x["q"]) * (price(S, x["K"], T, v + sp, "C", b)[0] - val + fee(S, val)); continue
            keep.append(x)
        book = keep
        if i in exp:                                                        # open today's trade
            T = (exp[i] - t).days / 365.; u = w * BASE / S * min(1.5, .65 / m.vol(i, S, T))
            for leg, cp, k, q in (("sold put", "P", 1., -u * up), ("crash put", "P", c["crash_put"], u * up), ("sold call", "C", 1., -u * (1 - up)), ("bought call", "C", c["call_wing"], u * (1 - up))):
                if abs(q) < 1e-12 or not k: continue
                K = S * k; v = m.vol(i, K, T); val, dl = price(S, K, T, v, cp, b)
                cost += abs(q) * (abs(price(S, K, T, max(v + (sp if q > 0 else -sp), .05), cp, b)[0] - val) + fee(S, val)); book.append(dict(leg=leg, cp=cp, K=K, q=q, S0=S, exp=exp[i], val=val, delta=dl))
        h = {"sold put": c["put_hedge"][0] + (c["put_hedge"][1] - c["put_hedge"][0]) * (1 - up), "sold call": c["call_hedge"][0] + (c["call_hedge"][1] - c["call_hedge"][0]) * up}
        new = -sum(h[x["leg"]] * x["q"] * x["delta"] for x in book if x["leg"] in h); pc = abs(new - perp) * S * c["perp_cost"]; perp = new
        r = dict(date=pd.Timestamp(t), pnl=pnl - cost - pc, option_cost=cost, perp_cost=pc, perp=perp, vote=up, delta=perp + sum(x["q"] * x["delta"] for x in book))
        for k, (a, vm) in SHOCKS.items(): r[k] = perp * S * a + sum(x["q"] * (price(S * (1 + a), x["K"], (x["exp"] - t).days / 365., m.vol(i, x["K"], (x["exp"] - t).days / 365.) * vm, x["cp"], b)[0] - x["val"]) for x in book)
        out.append(r)
        if books is not None: books.append((t, S, perp, [(x["leg"], x["cp"], x["K"], x["q"], x["exp"], x["S0"], m.vol(i, x["K"], (x["exp"] - t).days / 365.), x["val"]) for x in book]))
    return pd.DataFrame(out).set_index("date")


def trend(name, lookbacks=CFG["lookbacks"], notional=BASE, perp_cost=CFG["perp_cost"]):
    """Benchmark without options: long perp in proportion to the vote when most of the 14/28/42-day returns are up, flat otherwise. Same sizing rule, reset daily."""
    m = Coin(name); out = []; p = 0.
    for i, t in enumerate(m.t):
        S = m.S[i]; pnl = p * (S - m.S[i-1]) - p * m.S[i-1] * m.F[i-1] if i else 0.
        v = sum((S > m.S[i-l]) - (S < m.S[i-l]) for l in lookbacks if i >= l) / len(lookbacks); new = max(v, 0.) * notional / S * min(1.5, .65 / m.dv[i]); pc = abs(new - p) * S * perp_cost; p = new
        out.append({"date": pd.Timestamp(t), "pnl": pnl - pc, "option_cost": 0., "perp_cost": pc, "perp": p, "vote": v, "delta": p, **{k: p * S * a for k, (a, _) in SHOCKS.items()}})
    return pd.DataFrame(out).set_index("date")


def monthly(x, a="2021-12-01", b=None): x = x.loc[a:b]; g = x.groupby(x.index.to_period("M")).agg(["sum", "count"]); return g["sum"][g["count"] == g.index.days_in_month]  # complete months only


def stats(x, a=None, b=None):
    """Average full month, Sharpe (monthly, annualised), deepest fall from a peak, worst month."""
    x = x.loc[a:b]; g = monthly(x, None); c = x.cumsum(); return dict(avg=g.mean(), sharpe=g.mean() / g.std() * math.sqrt(12), dd=(c - c.cummax().clip(lower=0)).min(), worst=g.min(), up=(g > 0).mean(), n=len(g))


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--spread", type=float, default=CFG["spread"]); p.add_argument("--target", type=int, default=CFG["target"], help="days to expiry: 30, 60, 90, or 21 for weeklies"); a = p.parse_args()
    R = {k: run(k, dict(spread=a.spread, target=a.target)) for k in ("ETH", "BTC")}; B = R["ETH"] + R["BTC"]
    for n, x in (("ETH", R["ETH"]), ("BTC", R["BTC"]), ("Both", B)):
        for lab, s, e in (("design Dec 2021 - May 2024", "2021-12-01", "2024-05-31"), ("later  Jun 2024 - today", "2024-06-01", None), ("all    Dec 2021 - today", "2021-12-01", None)):
            r = stats(x.pnl, s, e); print(f"{n:5s}{lab:28s} month {r['avg']:7,.0f}  Sharpe {r['sharpe']:5.2f}  drawdown {r['dd']:9,.0f}  worst month {r['worst']:8,.0f}  up months {r['up']:.0%} of {r['n']}")
    Q = trend("ETH") + trend("BTC"); k = monthly(B.pnl).std() / monthly(Q.pnl).std(); r = stats(Q.pnl * k, "2021-12-01")
    print(f"Trend perps only, same volatility ({k:.2f}x size): month {r['avg']:,.0f}  Sharpe {r['sharpe']:.2f}  drawdown {r['dd']:,.0f}  | correlation with the options book {monthly(B.pnl).corr(monthly(Q.pnl)):.2f}")
    y = B.loc["2021-12-01":]; print("worst instant shock on any day since Dec 2021:", {k: round(y[k].min()) for k in SHOCKS}, "| a month: option costs", round(y.option_cost.sum() / len(y) * 30.4), "perp costs", round(y.perp_cost.sum() / len(y) * 30.4))
