#!/usr/bin/env python3
"""The perps-only trend signal traded with options. Simulated only. Runs in seconds.

Signal, once a day per coin: is the price above 14, 28 and 42 days ago? Two of three up = 1/3 of full size, all three up = full size, otherwise nothing.
Each of the two steps (the first 1/3, the other 2/3) buys its own options when it switches on:
  mix       perp at half size, only while the signal is on; plus, at half size, buy a call 10% above and sell a put 10% below the price
  options   no perp: buy the call 10% above, sell the put 10% below, at 0.85 size
Options: first listed month-end at least 28 days away, kept to expiry even if the signal goes off. One set per step at a time.
Prices: model surface x real Deribit quotes of that week (data/option_quotes_weekly.csv: traded / model vol, about 42 and 63 days, by strike).
Costs: 1 vol point per option trade, option fee, 0.07% on perps, real funding. Results average 12 check times, 00:00 to 22:00 UTC.

The website (../mix_report.py) uses path() with the daily data of ../mix_data.py.
"""
import bisect, datetime as dt, math, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import pandas as pd
from model import SURF, TERM, ZS, expiry, interp, price
from perps import stats
HERE, SIZE, START = Path(__file__).resolve().parent, 65000., "2021-05-10"; LT = [math.log(x) for x in TERM]
BOOKS = {"perps only": (1., 0., 0.), "mix": (.5, .5, .5), "options": (0., .85, .85)}                    # perp, bought calls, sold puts
CALL, PUT, DAYS, SPREAD, FEE, PERP, LOOK = 1.10, .90, 30, .01, .0003, .0007, (14, 28, 42)


class Quotes:
    def __init__(self, coin, data=HERE / "data"):
        q = pd.read_csv(data / "option_quotes_weekly.csv"); q = q[q.coin == coin]; self.z = [float(c[1:]) for c in q.columns[3:]]
        self.t = [dt.date.fromisoformat(x).toordinal() for x in q[q.days == 42].date]; self.v = {d: q[q.days == d].iloc[:, 3:].values.tolist() for d in (42, 63)}

    def ratio(self, day, z, days):
        j = min(max(bisect.bisect_right(self.t, day), 1), len(self.t) - 1); w = min(max((day - self.t[j-1]) / (self.t[j] - self.t[j-1]), 0), 1); u = min(max((days - 42) / 21, 0), 1)
        g = lambda d: interp(z, self.z, self.v[d][j-1]) * (1 - w) + interp(z, self.z, self.v[d][j]) * w
        return g(42) * (1 - u) + g(63) * u


def path(job):
    """One coin checked at one hour. Returns per book the daily P&L and the loss if the price fell 40% at once (option vols x 1.75), and `now`:
    the state at the last price, every option trade, daily P&L by leg and the perp position. Amounts in `now` are for perps at full size and 1 option per coin of it.
    job: coin, hour, data folder, and for tests a dict with look (days back), spread, fee, tilt (call and put vol x)."""
    coin, hour, data, o = (*job, *(HERE / "data", {})[len(job) - 2:])[:4]; look, spread, fee, tilt = o.get("look", LOOK), o.get("spread", SPREAD), o.get("fee", FEE), dict(zip(("call", "put"), o.get("tilt", (1., 1.)))); d = pd.read_csv(data / "perps_2h.csv.gz", index_col="time", parse_dates=True); d = d[d.coin == coin]; b = (.032 + .49 * d.funding.rolling(360).sum().shift(1) / 720 * 8760).clip(-.3, .4)
    settle = {t.date(): p for t, p in d.price[d.index.hour == 8].items()}; cum = d.funding.cumsum().shift(1).fillna(0); m = d.index.hour == hour; T, S, V, B, C = [x.date() for x in d.index[m]], d.price[m].tolist(), d.vol[m].tolist(), b[m].tolist(), cum[m].tolist()
    Q, P = Quotes(coin, data), SURF[coin]; perp = 0.; live = {}; out = []; trades = []; legs = []

    def vol(k, day, s, v, b, K, yrs):
        yrs = max(yrs, 1 / 365.); x = math.log(yrs * 365); z = (math.log(K / s) - b * yrs) / math.sqrt(yrs); a = interp(x, LT, P["level"]) + interp(x, LT, P["slope"]) * (v - P["mean"])
        return max(v * min(max(a, .75), 1.2) * interp(z, ZS, P["smile"]) * Q.ratio(day.toordinal(), z, yrs * 365) * tilt[k], .05)

    def value(x, k, day, hr, s, v, b):
        """Price of a leg, or its settlement value at 08:00 UTC on the expiry day; and whether it has expired."""
        yrs = (x["exp"] - day).days / 365. - (hr - 8) / 8760.; K = x[k][0]
        if yrs <= 0: return (max(settle[x["exp"]] - K, 0.) if k == "call" else max(K - settle[x["exp"]], 0.)), True
        return price(s, K, yrs, vol(k, day, s, v, b, K, yrs), "C" if k == "call" else "P", b)[0], False

    for i in range(T.index(dt.date.fromisoformat(START)), len(T)):
        s, up = S[i], sum(S[i] > S[i-l] for l in look); g = dict(perp=perp * (s - S[i-1]) - perp * S[i-1] * (C[i] - C[i-1]) if perp else 0., call=0., put=0.); cost = dict(perp=0., call=0., put=0.); crash = dict(perp=0., call=0., put=0.); mv = (T[i], hour, s, V[i], B[i])
        size = SIZE / s * min(1.5, .65 / V[i]); new = size * (up == 3 or (up == 2) / 3); cost["perp"] = abs(new - perp) * s * PERP; perp = new; crash["perp"] = -.4 * perp * s
        for step, on, w in ((0, up >= 2, 1 / 3), (1, up == 3, 2 / 3)):
            x = live.get(step)
            if x:
                over = False
                for k in ("call", "put"):
                    val, over = value(x, k, *mv); g[k] += x["n"] * (val - x[k][1]); x[k][1] = val
                    if over: fe = min(fee * s, .125 * val); cost[k] += x["n"] * fe; trades.append(dict(time=pd.Timestamp(x["exp"]) + pd.Timedelta(hours=8), coin=coin, check=hour, step=step + 1, action="expiry", leg=k, strike=x[k][0], expiry=x["exp"], n=x["n"], price=val, cost=fe, spot=settle[x["exp"]], opened=x["time"], entry=x[k][2]))
                if over: del live[step]; x = None
            if on and not x:
                e = expiry(T[i], DAYS); yrs = (e - T[i]).days / 365. - (hour - 8) / 8760.; x = live[step] = dict(exp=e, n=size * w, time=pd.Timestamp(T[i]) + pd.Timedelta(hours=hour), spot=s)
                for k, cp, mny, sg in (("call", "C", CALL, 1), ("put", "P", PUT, -1)):
                    K = s * mny; v = vol(k, T[i], s, V[i], B[i], K, yrs); val = price(s, K, yrs, v, cp, B[i])[0]; c1 = abs(price(s, K, yrs, v + sg * spread, cp, B[i])[0] - val) + min(fee * s, .125 * val); cost[k] += x["n"] * c1; x[k] = [K, val, val]
                    trades.append(dict(time=x["time"], coin=coin, check=hour, step=step + 1, action="buy" if sg > 0 else "sell", leg=k, strike=K, expiry=e, n=x["n"], price=val, cost=c1, spot=s, opened=x["time"], entry=val))
            if x:
                yrs = (x["exp"] - T[i]).days / 365. - (hour - 8) / 8760.
                for k, cp in (("call", "C"), ("put", "P")): crash[k] += x["n"] * (price(.6 * s, x[k][0], yrs, 1.75 * vol(k, T[i], s, V[i], B[i], x[k][0], yrs), cp, B[i])[0] - x[k][1])
        r = dict(date=pd.Timestamp(T[i]))
        for n, (a, c, p) in BOOKS.items(): r[n] = a * (g["perp"] - cost["perp"]) + c * (g["call"] - cost["call"]) - p * g["put"] - p * cost["put"]; r[n + " -40%"] = a * crash["perp"] + c * crash["call"] - p * crash["put"]; r[n + " costs"] = a * cost["perp"] + c * cost["call"] + p * cost["put"]
        out.append(r); legs.append(dict(date=pd.Timestamp(T[i]), perp=g["perp"] - cost["perp"], call=g["call"] - cost["call"], put=-g["put"] - cost["put"], position=perp, up=up))
    # mark at the last price in the file, without trading
    t = d.index[-1]; s, v, bb = d.price.iloc[-1], d.vol.iloc[-1], b.iloc[-1]; g = dict(perp=perp * (s - S[-1]) - perp * S[-1] * (cum.iloc[-1] - C[-1]), call=0., put=0.); sets = []
    for step, x in live.items():
        for k, sg in (("call", 1), ("put", -1)):
            val, over = value(x, k, t.date(), t.hour, s, v, bb); g[k] += sg * x["n"] * (val - x[k][1])
            yrs = max((x["exp"] - t.date()).days / 365. - (t.hour - 8) / 8760., 1e-6)
            sets.append(dict(coin=coin, check=hour, step=step + 1, leg=k, strike=x[k][0], expiry=x["exp"], n=x["n"], opened=x["time"], spot=x["spot"], entry=x[k][2], now=val, delta=price(s, x[k][0], yrs, vol(k, t.date(), s, v, bb, x[k][0], yrs), "C" if k == "call" else "P", bb)[1], expired=over))
    state = dict(time=t, spot=s, vol=v, basis=bb, perp=perp, up=up, mark=g, sets=sets, trades=trades, legs=pd.DataFrame(legs).set_index("date"))
    return coin, hour, pd.DataFrame(out).set_index("date"), state


if __name__ == "__main__":
    J = [(c, h) for c in ("ETH", "BTC") for h in range(0, 24, 2)]
    with ProcessPoolExecutor() as ex: R = list(ex.map(path, J))
    ix = pd.date_range(START, max(r[2].index[-1] for r in R)); Z = sum(r[2].reindex(ix).fillna(0) for r in R) / 12; A = "2021-12-01"
    for n in BOOKS:
        for lab, a, b in (("Dec 2021 - Dec 2026", A, None), ("  to May 2024", A, "2024-05-31"), ("  from Jun 2024", "2024-06-01", None)): print(f"{n:11s}{lab:20s} {stats(Z[n].loc[a:b])}")
        print(f"{'':11s}worst day for a 40% fall {Z[n + ' -40%'].loc[A:].min():,.0f}, costs {Z[n + ' costs'].loc[A:].sum() / 61:,.0f} a month, May-Nov 2021 {Z[n].loc[:'2021-11-30'].sum():,.0f}")
    if len(sys.argv) > 1: Z.to_csv(sys.argv[1])
    print("open now, checked at 08:00:", {r[0]: (r[3]["up"], [(x["leg"], round(x["strike"], 1), str(x["expiry"]), round(x["n"], 3)) for x in r[3]["sets"]]) for r in R if r[1] == 8})
