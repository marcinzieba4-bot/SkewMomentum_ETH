#!/usr/bin/env python3
"""Skew Momentum v2 (research version, not the published site): the monthly idea without a roll date and without the ladder.

Every weekday at 08:00 UTC, for ETH and for BTC, open one small tranche on the listed Friday expiry nearest 21 days:
  vote     = share of the 14-, 28- and 42-day returns that are up (0, 1/3, 2/3 or 1)
  up part  : sell ATM puts, short perp for half of their delta (daily), buy the same number of 0.70 puts (crash cover)
  down part: sell ATM calls, buy the same number of 1.10 calls; if the 08:00 price is 10% above entry, buy back the sold
             calls and keep the bought ones
Everything else is held to expiry. Size: BASE dollars per coin on average, times min(1.5, 65% / implied vol).
Costs: 1 vol point per option side, 0.03% option fee (cap 12.5% of premium), 0.07% on perps, real funding.
Simulated only: no orders are placed.

  python3 model.py                 summary
  python3 model.py --spread 0.02   the same with 2 vol points
"""
import argparse, bisect, csv, datetime as dt, math, sys
from pathlib import Path
import pandas as pd
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE.parent))
from engine import ivf                                                     # Derive smile x DVOL
BASE, ACCOUNT = 131000., 150000.                                           # dollars per coin; account
DAYS = {0: 18, 1: 17, 2: 16, 3: 22, 4: 21}                                 # weekday -> days to the listed Friday nearest 21
WEIGHT = 7 / sum(DAYS.values())                                            # share of BASE per tranche, so the average open size is BASE
SHOCKS = {"-30%": (-.3, 1.5), "-40%": (-.4, 1.75), "-50%": (-.5, 2.), "+30%": (.3, 1.2)}      # price move, vol multiplier
CFG = dict(lookbacks=(14, 28, 42), put_hedge=.5, crash_put=.70, call_wing=1.10, buyback=.10, spread=.01, opt_fee=.0003, perp_cost=.0007, days=DAYS,
           lad=0., lad_stops=(.92,), lad_hedge=.75, lad_cover=.65, lad_up=False)        # ladder put: dollars per coin, stop levels, delta hedge, cover strike, only after an up week


def N(x): return .5 * math.erfc(-x / math.sqrt(2))


def price(S, K, T, v, cp, b):
    """Black-76 on the forward S*exp(b*T), in dollars; returns value and delta."""
    if T <= 0: return (max(K - S, 0.), 0.) if cp == "P" else (max(S - K, 0.), 0.)
    g = math.exp(b * T); F = S * g; sd = v * math.sqrt(T); d1 = (math.log(F / K) + sd * sd / 2) / sd; d2 = d1 - sd
    return (K * N(-d2) - F * N(-d1), g * (N(d1) - 1)) if cp == "P" else (F * N(d1) - K * N(d2), g * N(d1))


class Coin:
    def __init__(self, name):
        d = pd.read_csv(HERE / "data" / f"{name}_daily.csv"); self.t = [dt.date.fromisoformat(x) for x in d.date]; self.S = d.price.tolist(); self.dv = d.dvol.tolist()
        self.b = [min(max(.032 + .49 * x, -.3), .4) for x in d.funding30]; self.F = d.funding_next_day.tolist()      # futures premium, measured on dated futures against funding
        self.fd, self.fv = [], []
        for r in csv.DictReader(open(HERE / "data" / f"{name}_vol_factor.csv")): self.fd.append(dt.date.fromisoformat(r["date"])); self.fv.append({k: float(v or 1) for k, v in r.items() if k != "date"})

    def vol(self, i, K, leg, S=None):
        """Traded / model volatility of that kind of option (latest known Friday) x smile x DVOL."""
        j = bisect.bisect_right(self.fd, self.t[i]) - 1; return max(ivf(S or self.S[i], K, self.dv[i]) * (self.fv[j][leg] if j >= 0 else 1.), .05)


def run(name, cfg=None, start=None, books=None):
    """Daily P&L (dollars) of one coin at BASE size, and what an instant price shock would do to each day's book."""
    c = {**CFG, **(cfg or {})}; m = Coin(name); w = 7 / sum(c["days"].values()); sp = c["spread"]; book = []; perp = 0.; out = []; fee = lambda S, v: min(c["opt_fee"] * S, .125 * v)
    for i, t in enumerate(m.t):
        S, b, pnl = m.S[i], m.b[i], 0.
        if i: pnl += perp * (S - m.S[i-1]) - perp * m.S[i-1] * m.F[i-1]
        keep = []
        for x in book:                                                      # mark, settle, call-side buy-back
            T = (x["exp"] - t).days / 365.; v = m.vol(i, x["K"], x["leg"]); val, x["delta"] = price(S, x["K"], T, v, x["cp"], b); pnl += x["q"] * (val - x["val"]); x["val"] = val
            if T <= 0: continue
            if (x["leg"] == "call100" and S >= x["S0"] * (1 + c["buyback"])) or (x.get("stop") and S <= x["S0"] * x["stop"]):      # close: call buy-back, ladder stop
                pnl -= abs(x["q"]) * (abs(price(S, x["K"], T, max(v + (sp if x["q"] < 0 else -sp), .05), x["cp"], b)[0] - val) + fee(S, val)); continue
            keep.append(x)
        book = keep
        if t.weekday() in c["days"] and (start is None or t >= start):      # open today's tranche
            vote = sum((S > m.S[i-l]) - (S < m.S[i-l]) for l in c["lookbacks"] if i >= l) / len(c["lookbacks"]); up = (1 + vote) / 2
            u = w * BASE / S * min(1.5, .65 / m.vol(i, S, "put100")); exp = t + dt.timedelta(days=c["days"][t.weekday()])
            L = [("put100", "P", 1., -u * up, 0), ("put80", "P", c["crash_put"], u * up, 0), ("call100", "C", 1., -u * (1 - up), 0), ("call110", "C", c["call_wing"], u * (1 - up), 0)]
            if c["lad"] and (not c["lad_up"] or (i >= 7 and S > m.S[i-7])):
                z = u * c["lad"] / BASE / len(c["lad_stops"]); L += [("put80", "P", .80, -z, st) for st in c["lad_stops"]] + [("put80", "P", c["lad_cover"], z if c["lad_cover"] else 0., st) for st in c["lad_stops"]]
            for leg, cp, k, q, st in L:
                if not q or not k: continue
                K = S * k; T = (exp - t).days / 365.; v = m.vol(i, K, leg); val, dl = price(S, K, T, v, cp, b)
                pnl -= abs(q) * (abs(price(S, K, T, max(v + (sp if q > 0 else -sp), .05), cp, b)[0] - val) + fee(S, val)); book.append(dict(leg=leg, cp=cp, K=K, q=q, S0=S, exp=exp, val=val, delta=dl, stop=st))
        new = -c["put_hedge"] * sum(x["q"] * x["delta"] for x in book if x["leg"] == "put100") - c["lad_hedge"] * sum(x["q"] * x["delta"] for x in book if x["stop"] and x["q"] < 0); pnl -= abs(new - perp) * S * c["perp_cost"]; perp = new
        r = dict(date=pd.Timestamp(t), pnl=pnl, perp=perp, opts=len(book), delta=perp + sum(x["q"] * x["delta"] for x in book))
        for k, (a, vm) in SHOCKS.items(): r[k] = perp * S * a + sum(x["q"] * (price(S * (1 + a), x["K"], (x["exp"] - t).days / 365., m.vol(i, x["K"], x["leg"]) * vm, x["cp"], b)[0] - x["val"]) for x in book)
        out.append(r)
        if books is not None: books.append((t, S, perp, [(x["leg"], x["cp"], x["K"], x["q"], x["exp"], x["S0"], m.vol(i, x["K"], x["leg"]), x["val"]) for x in book]))
    return pd.DataFrame(out).set_index("date")


def stats(x, a=None, b=None):
    """Average full month, Sharpe (monthly, annualised), deepest fall from a peak, worst month."""
    x = x.loc[a:b]; g = x.groupby([x.index.year, x.index.month]).sum()[1:-1]; c = x.cumsum(); return dict(avg=g.mean(), sharpe=g.mean() / g.std() * math.sqrt(12), dd=(c - c.cummax().clip(lower=0)).min(), worst=g.min(), up=(g > 0).mean(), n=len(g))


if __name__ == "__main__":
    p = argparse.ArgumentParser(); p.add_argument("--spread", type=float, default=CFG["spread"]); a = p.parse_args(); R = {k: run(k, dict(spread=a.spread)) for k in ("ETH", "BTC")}; B = R["ETH"] + R["BTC"]
    for n, x in (("ETH", R["ETH"]), ("BTC", R["BTC"]), ("Both", B)):
        for lab, s, e in (("design Dec 2021 - May 2024", "2021-12-01", "2024-05-31"), ("later  Jun 2024 - today", "2024-06-01", None), ("all    Dec 2021 - today", "2021-12-01", None)):
            r = stats(x.pnl, s, e); print(f"{n:5s}{lab:28s} month {r['avg']:7,.0f}  Sharpe {r['sharpe']:5.2f}  drawdown {r['dd']:9,.0f}  worst month {r['worst']:8,.0f}  up months {r['up']:.0%} of {r['n']}")
    print("worst instant shock on any day since Dec 2021:", {k: round(B[k].loc["2021-12-01":].min()) for k in SHOCKS})
