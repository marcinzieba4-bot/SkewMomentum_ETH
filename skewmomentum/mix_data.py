"""Bring the market data of the mix (v2/mix.py) up to date from Deribit's public API, no keys. Writes data/live/ (not in git).

  perps_2h.csv.gz            tested history (v2/data, to 30 Dec 2026) + new two-hourly rows: price, implied vol (DVOL) of the hour before, funding of the next two hours
  option_quotes_weekly.csv   tested history + one block per new Friday: traded / model vol by strike, from all trades 08:00 - 14:00 UTC.
                             A Friday's quotes are used from the next day until the following Friday, so a booked trade never changes later.
  note.json                  a warning for the page when the implied vol is an estimate (see volatility()); empty otherwise
  next_quotes.json           bid, ask, mark and vol of the call and put the next signal would trade
Safe to re-run: it always starts from the tested history. Stops with an error if a row is missing or the overlap with the tested history differs.
"""
import datetime as dt, json, math, sys, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np, pandas as pd

ROOT = Path(__file__).resolve().parent; sys.path.insert(0, str(ROOT / "v2"))
from fetch_data import API, HIST, MONTHS, ms
from mix import CALL, DAYS, LT, PUT
from model import SURF, ZS, expiry, interp
BASE, LIVE, UTC, COINS = ROOT / "v2" / "data", ROOT / "data" / "live", dt.timezone.utc, ("ETH", "BTC")


def ask(base, method, waits=(1, 2, 3, 5, 10, 20, 30, 45, 60, 0), **q):
    """One Deribit request. Refusals (too many requests, a method switched off for a few minutes) are retried for three minutes and then stop the update: never "no data"."""
    why = ""
    for wait in waits:
        try:
            with urllib.request.urlopen(base + method + "?" + urllib.parse.urlencode(q), timeout=30) as r: return json.loads(r.read())["result"]
        except urllib.error.HTTPError as ex: why = f"{ex.code} {ex.read()[:160].decode('utf-8', 'replace')}"
        except Exception as ex: why = str(ex)[:160]
        time.sleep(wait)
    raise RuntimeError(f"HELD: Deribit does not answer {method} {q.get('instrument_name') or q.get('currency')}: {why}")


def hourly(coin, start, end):
    """Hourly candles, DVOL and funding from start to end, indexed by the hour they begin. DVOL is left empty if Deribit has switched its history off."""
    o = []; a = start
    while a < end:
        z = min(a + dt.timedelta(days=25), end); q = dict(start_timestamp=ms(a), end_timestamp=ms(z)); p = ask(API, "get_tradingview_chart_data", instrument_name=f"{coin}-PERPETUAL", resolution=60, **q); v = dvol(coin, q); f = ask(API, "get_funding_rate_history", instrument_name=f"{coin}-PERPETUAL", **q)
        o.append(pd.DataFrame({"open": p["open"]}, p["ticks"]).join(pd.Series({x[0]: x[4] / 100 for x in v["data"]}, name="dvol", dtype=float)).join(pd.Series({x["timestamp"] - 3600000: x["interest_1h"] for x in f}, name="funding", dtype=float))); a = z
    d = pd.concat(o); d = d.groupby(level=0).agg(lambda x: x.dropna().iloc[-1] if x.notna().any() else np.nan); d.index = pd.to_datetime(d.index, unit="ms"); return d.sort_index()


def dvol(coin, q):
    if NO_VOL: return dict(data=[])
    try: return ask(API, "get_volatility_index_data", (1, 3, 6, 10, 20, 30, 0), currency=coin, resolution=3600, **q)
    except RuntimeError as ex: NO_VOL.append(str(ex)); print("note:", ex); return dict(data=[])


def volatility(coin, b, want):
    """Without Deribit's DVOL history: the tested history, then what this site published before (site/data/skewmomentum_vol.csv), then a straight line to
    the DVOL index of this moment. Only sizes and option prices of the last day depend on it, never the signal; the next run replaces it with real values."""
    known = b.vol.copy()
    try:
        req = urllib.request.Request(f"https://zembihf.xyz/data/skewmomentum_vol.csv?t={time.time():.0f}", headers={"User-Agent": "desk-check"})
        with urllib.request.urlopen(req, timeout=40) as r: p = pd.read_csv(r, parse_dates=["time"])
        p = p[p.coin == coin].set_index("time").vol; known = pd.concat([known, p[p.index > known.index[-1]]])
    except Exception as ex: print("note: no published volatility:", str(ex)[:80])
    if want[-1] - known.index[-1] > pd.Timedelta(hours=50): raise RuntimeError(f"HELD: no {coin} volatility since {known.index[-1]}")
    v = known.reindex(want)
    if known.index[-1] < want[-1]: v.iloc[-1] = ask(API, "get_index_price", index_name=f"{coin.lower()}dvol_usdc")["index_price"] / 100
    ESTIMATED[coin] = known.index[-1]; return v.interpolate("time").round(4)


NO_VOL, ESTIMATED = [], {}


def perps(now):
    base = pd.read_csv(BASE / "perps_2h.csv.gz", index_col="time", parse_dates=True); out = []
    for coin in COINS:
        b = base[base.coin == coin]; last = b.index[-1]; h = hourly(coin, (last - pd.Timedelta(days=3)).to_pydatetime().replace(tzinfo=UTC), now); want = pd.date_range(h.index[0], h.index[-1], freq="h")
        if len(want) != len(h) or h.open.isna().any(): raise RuntimeError(f"HELD: {coin} price hours missing")
        gap = h.funding.isna(); gap.iloc[-3:] = False
        if gap.any() or not NO_VOL and h.dvol.ffill(limit=3).isna().any(): raise RuntimeError(f"HELD: {coin} funding or DVOL hours missing")
        g = h.funding.fillna(0); n = pd.DataFrame(dict(coin=coin, price=h.open, vol=h.dvol.ffill().shift(1).round(4), funding=(g + g.shift(-1).fillna(0)).round(9)))[1:]; n = n[n.index.hour % 2 == 0]
        if NO_VOL: n["vol"] = volatility(coin, b, n.index)
        j = n.index.intersection(b.index)[:-2]                                                             # the last two rows of the history had unfinished funding
        if len(j) < 24 or (n.price[j] / b.price[j] - 1).abs().max() > 1e-6 or (n.vol[j] - b.vol[j]).abs().max() > 2e-4 or (n.funding[j] - b.funding[j]).abs().max() > 1e-7: raise RuntimeError(f"HELD: {coin} no longer matches the tested history")
        k = n.index[0]; out.append(pd.concat([b[b.index < k], n]))
        if pd.Timestamp(now.replace(tzinfo=None)) - n.index[-1] > pd.Timedelta(hours=2): raise RuntimeError(f"HELD: {coin} prices end {n.index[-1]}")
    d = pd.concat(out); d.index.name = "time"; d.to_csv(LIVE / "perps_2h.csv.gz"); return d


def friday(job):
    """Median traded / model vol per tenor and strike bucket for one coin on one Friday."""
    coin, day, spot8, dvol, basis, zs = job; a = dt.datetime(day.year, day.month, day.day, 8, tzinfo=UTC); s, e, seen, o = ms(a), ms(a + dt.timedelta(hours=6)), set(), []; P = SURF[coin]
    for _ in range(80):
        r = ask(HIST, "get_last_trades_by_currency_and_time", currency=coin, kind="option", start_timestamp=s, end_timestamp=e, count=1000, sorting="asc", include_old="true"); new = [x for x in r["trades"] if x["trade_id"] not in seen]
        for x in new:
            seen.add(x["trade_id"]); p = x["instrument_name"].split("-")
            if len(p) != 4 or not p[2].isdigit() or not x.get("iv"): continue
            days = (dt.date(2000 + int(p[1][-2:]), MONTHS.index(p[1][-5:-2]) + 1, int(p[1][:-5])) - day).days; k = float(p[2]) / x["index_price"]
            if not 28 <= days <= 100 or not .55 < k < 1.65 or not 10 < x["iv"] < 250 or (p[3] == "P") != (k < 1): continue
            T = days / 365; z = (math.log(k) - basis * T) / math.sqrt(T); l = math.log(days); v = dvol * min(max(interp(l, LT, P["level"]) + interp(l, LT, P["slope"]) * (dvol - P["mean"]), .75), 1.2) * interp(z, ZS, P["smile"]); o.append((days, z, x["iv"] / 100 / v))
        if not r.get("has_more") or not new: break
        s = new[-1]["timestamp"]
    d = pd.DataFrame(o, columns=["days", "z", "r"]); res = {}
    for t, lo, hi in ((42, 28, 61), (63, 43, 100)):
        for c in zs: q = d[(d.days >= lo) & (d.days <= hi) & ((d.z - c).abs() < (.4 if c < -1 else .12))]; res[t, c] = q.r.median() if len(q) >= 5 else None      # quiet strike: the week before is kept
    return coin, day, res, len(d)


def quotes(d, now):
    base = pd.read_csv(BASE / "option_quotes_weekly.csv"); cols = list(base.columns[3:]); zs = [float(c[1:]) for c in cols]; last = max(base.date); F, x = [], dt.date.fromisoformat(last) + dt.timedelta(days=1)
    while dt.datetime(x.year, x.month, x.day, 14, 5, tzinfo=UTC) <= now: F += [x] * (x.weekday() == 4); x += dt.timedelta(days=1)
    J = []
    for coin in COINS:
        c = d[d.coin == coin]; b = (.032 + .49 * c.funding.rolling(360).sum().shift(1) / 720 * 8760).clip(-.3, .4)
        for f in F: t = pd.Timestamp(f) + pd.Timedelta(hours=8); J.append((coin, f, c.price[t], c.vol[t], b[t], zs))
    with ThreadPoolExecutor(3) as ex: R = {(c, f): (r, n) for c, f, r, n in ex.map(friday, J)}
    if len(F) > 26: print(f"note: {len(F)} Fridays are downloaded again every day. Copy data/live/*.csv* to v2/data/ and commit them to make the update faster.")
    rows = []
    for coin in COINS:
        cur = {t: base[(base.coin == coin) & (base.days == t)].iloc[-1, 3:].tolist() for t in (42, 63)}
        for f in F:
            r, n = R[coin, f]
            if n < 10: print(f"note: only {n} {coin} option trades on Friday {f}, the quotes of the week before are kept")
            for t in cur:
                rows.append([str(f), coin, t, *cur[t]]); cur[t] = [round(r[t, c], 4) if r[t, c] is not None else v for c, v in zip(zs, cur[t])]; rows.append([str(f + dt.timedelta(days=1)), coin, t, *cur[t]])
            print(f"option quotes {coin} {f}: {n} trades, vol against model at 90% / 100% / 110%: " + " / ".join(f"{cur[42][zs.index(c)]:.3f}" for c in (-.26, 0., .235)))
    out = pd.concat([base, pd.DataFrame(rows, columns=base.columns)]).sort_values(["coin", "days", "date"], kind="stable"); out.to_csv(LIVE / "option_quotes_weekly.csv", index=False)


def next_quotes(d, now):
    """What the next signal would trade, at today's prices: nearest listed strikes to +10% and -10%."""
    out = {}
    for coin in COINS:
        s = float(d[d.coin == coin].price.iloc[-1]); e = expiry(now.date(), DAYS); tag = f"{coin}-{e.day}{MONTHS[e.month - 1]}{e.year % 100:02d}-"; K = [x["strike"] for x in ask(API, "get_instruments", currency=coin, kind="option", expired="false") if x["instrument_name"].startswith(tag) and x["option_type"] == "call"]; out[coin] = dict(spot=s, expiry=str(e))
        for leg, m, cp in (("call", CALL, "C"), ("put", PUT, "P")):
            k = min(K, key=lambda x: abs(x - s * m)); q = ask(API, "ticker", instrument_name=f"{tag}{int(k)}-{cp}"); u = q["underlying_price"]; out[coin][leg] = dict(name=f"{tag}{int(k)}-{cp}", strike=k, mark=q["mark_price"] * q["index_price"], iv=q["mark_iv"], bid=(q.get("best_bid_price") or 0) * q["index_price"] or None, ask=(q.get("best_ask_price") or 0) * q["index_price"] or None)
    (LIVE / "next_quotes.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    LIVE.mkdir(parents=True, exist_ok=True); now = dt.datetime.now(UTC); d = perps(now); quotes(d, now)
    (LIVE / "note.json").write_text(json.dumps(dict(estimated_since=str(min(ESTIMATED.values())), text=f"Deribit’s volatility history was not available at this update. Implied volatility after {min(ESTIMATED.values()):%-d %B, %H:%M} UTC is an estimate from the current DVOL index, so sizes and option prices can change slightly at the next update. The signal does not depend on it.") if ESTIMATED else {}))
    try: next_quotes(d, now)
    except Exception as ex: (LIVE / "next_quotes.json").write_text("{}"); print("next quotes not available:", str(ex)[:100])
    print("mix data to", d.index[-1], "| rows added", len(d) - len(pd.read_csv(BASE / "perps_2h.csv.gz", usecols=["coin"])), "|", (LIVE / "next_quotes.json").read_text().replace("\n", "")[:420])
