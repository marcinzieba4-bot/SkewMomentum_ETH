"""Build the Skew Momentum pages for zembihf.xyz from the mix (v2/mix.py) and the data of mix_data.py.

Writes site/SkewMomentum.html (full report), site/SkewMomentum_status.html (what is on now) and in site/data: skewmomentum.json (headline stats),
skewmomentum_status.json (signal, position, performance, events) and skewmomentum_trades.csv (every position of the 08:00 version).
Performance is the average of 12 versions that check at 00:00, 02:00 ... 22:00 UTC, so no hour can be lucky. The position shown is the 08:00 version.
Every number on the pages is computed here, the robustness table included.
"""
import datetime as dt, html, json, math, sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np, pandas as pd

ROOT = Path(__file__).resolve().parent; sys.path.insert(0, str(ROOT / "v2"))
import mix
from perps import months
LIVE, SITE, COINS, E0, A = ROOT / "data" / "live", ROOT / "site", ("ETH", "BTC"), 150000., "2021-12-01"
NAME, SUB = "Skew Momentum", "ETH and BTC trend · half perp, half bought calls and sold puts"
W = dict(zip(("perp", "call", "put"), mix.BOOKS["mix"])); HOURS = range(0, 24, 2)
TESTS = {"base": {}, "cost": dict(spread=2 * mix.SPREAD, fee=2 * mix.FEE), "tilt": dict(tilt=(1.1, .9)), **{f"look {a}/{b}/{c}": dict(look=(a, b, c)) for a, b, c in ((7, 14, 28), (12, 25, 38), (16, 32, 48), (21, 42, 63))}}


def money(v, sign=True):
    if v is None or math.isnan(v): return "–"
    a = abs(v); s = "−" if v < -.5 else "+" if sign and v > .5 else ""
    return f"{s}${a / 1000:,.1f}k" if a >= 10_000 else f"{s}${a:,.0f}"


def pct(v, d=1): return "–" if v is None or math.isnan(v) else ("" if round(abs(v), d) == 0 else "+" if v > 0 else "−") + f"{abs(v):.{d}f}%"
def cls(v): return "pos" if v > .5 else "neg" if v < -.5 else ""
def day(t, y=True): t = pd.Timestamp(t); return f"{t.day} {t:%b}" + (f" {t.year}" if y else "")
def td(v, f=money, **k): return f'<td class="{cls(v)}">{f(v, **k)}</td>'
def wide(rows): return [r.replace("<td>", '<td style="white-space:normal;min-width:6.5rem">', 1) for r in rows]                 # long first column wraps on a phone
def table(head, rows, h=""): return f'<div class="tscroll"{h}><table><thead><tr>' + "".join(f"<th>{x}</th>" for x in head) + "</tr></thead><tbody>" + "".join(f"<tr>{r}</tr>" for r in rows) + "</tbody></table></div>"
def cells(*x): return "".join(v if str(v).startswith("<td") else f"<td>{v}</td>" for v in x)
def tile(k, v, s="", c=""): return f'<div class="tile"><div class="k">{k}</div><div class="v {c}">{v}</div><div class="s">{s}</div></div>'
def sharpe(m): return m.mean() / m.std() * math.sqrt(12)
def falls(c): return c - c.cummax().clip(lower=0)


def page(title, cur, body, desc):
    tabs = "".join(f'<a href="/Strategies/SkewMomentum/{u}"{" class=\"cur\"" if cur == k else ""}>{t}</a>' for k, u, t in (("full", "", "Full report"), ("status", "status/", "What is on now")))
    return ('<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{html.escape(title)} — ZembiHF</title><meta name="description" content="{html.escape(desc)}"><link rel="preconnect" href="https://fonts.googleapis.com">'
            '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap">'
            '<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script>'
            f'{(ROOT / "site_style.css").read_text()}</head><body><div class="wrap"><div class="eyebrow"><a href="/">ZembiHF</a> · <a href="/strategies/">Strategies</a> · Crypto · {NAME}</div>'
            f'<div class="tabs">{tabs}</div>{body}</div><script src="/strategy-desk.js" defer></script></body></html>')


def positions(R):
    """Every position of the 08:00 version: option sets and perp spells, newest first; P&L in dollars after costs."""
    out = []
    for coin, _, _, n in R:
        T = pd.DataFrame(n["trades"]); g = n["legs"]
        for (o, step), x in T.groupby(["opened", "step"]):
            new, end = x[x.action != "expiry"].set_index("leg"), x[x.action == "expiry"].set_index("leg"); q = new.n.iloc[0]; closed = len(end) > 0
            now = {k["leg"]: k["now"] for k in n["sets"] if k["opened"] == o and k["step"] == step} if not closed else end.price.to_dict()
            pl = {k: W[k] * q * s * (now[k] - new.price[k]) - W[k] * q * x[x.leg == k].cost.sum() for k, s in (("call", 1), ("put", -1))}
            out.append(dict(opened=o, closed=end.time.iloc[0] if closed else pd.NaT, coin=coin, type="options", step=step, size=W["call"] * q, call_strike=new.strike["call"], put_strike=new.strike["put"], expiry=new.expiry.iloc[0], call_paid=new.price["call"], put_received=new.price["put"], call_end=now["call"], put_end=now["put"],
                            price_in=new.spot.iloc[0], price_out=end.spot.iloc[0] if closed else n["spot"], pnl=pl["call"] + pl["put"]))
        on = g.position > 0; i = 0; D = g.index
        price = pd.read_csv(LIVE / "perps_2h.csv.gz", index_col="time", parse_dates=True).query("coin == @coin").price; h = pd.Timedelta(hours=8)
        while i < len(g):
            if not on.iloc[i]: i += 1; continue
            j = i
            while j < len(g) and on.iloc[j]: j += 1
            closed = j < len(g); k = min(j, len(g) - 1); pl = W["perp"] * (g.perp.iloc[i:k + 1].sum() + (0 if closed else n["mark"]["perp"]))
            out.append(dict(opened=D[i] + h, closed=D[k] + h if closed else pd.NaT, coin=coin, type="perp", step=None, size=W["perp"] * (g.position.iloc[i:k + (not closed)].mean()), price_in=price[D[i] + h], price_out=price[D[k] + h] if closed else n["spot"], pnl=pl)); i = j + 1
    return pd.DataFrame(out).sort_values(["opened", "coin", "type"], ascending=[False, False, True]).reset_index(drop=True)


def main():
    J = [(c, h, LIVE, o) for o in TESTS.values() for c in COINS for h in HOURS]
    with ProcessPoolExecutor(4) as ex: X = list(ex.map(mix.path, J, chunksize=6))
    R = {k: X[24 * i:24 * i + 24] for i, k in enumerate(TESTS)}; base = R["base"]; t = base[0][3]["time"]; today = t.normalize(); ix = pd.date_range(mix.START, today)

    def total(rows, col, mark=True):
        """Daily P&L of a book summed over the paths given, marked at the last price."""
        z = sum(r[2][col].reindex(ix).fillna(0) for r in rows)
        if mark: a, c, p = mix.BOOKS[col]; z.iloc[-1] += sum(a * r[3]["mark"]["perp"] + c * r[3]["mark"]["call"] + p * r[3]["mark"]["put"] for r in rows)
        return z
    M, Q = total(base, "mix") / 12, total(base, "perps only") / 12; L = {k: sum(W[k] * r[3]["legs"][k].reindex(ix).fillna(0) for r in base) / 12 for k in W}
    for k in W: L[k].iloc[-1] += sum(W[k] * r[3]["mark"][k] for r in base) / 12
    assert abs(sum(L.values()) - M).max() < 1e-6, "the legs do not add up to the mix"
    m, q = M[A:], Q[A:]; mm, qm = months(m), months(q); mm, qm = (z[z.index < today.to_period("M")] for z in (mm, qm)); c, cq = m.cumsum(), q.cumsum(); dd = falls(c); crash = (total(base, "mix -40%", False) / 12)[A:]; crashq = (total(base, "perps only -40%", False) / 12)[A:]; costs = (total(base, "mix costs", False) / 12)[A:]
    lo = dd.idxmin(); pk = c[:lo].idxmax() if c[:lo].max() > 0 else c.index[0]; back = c[lo:][c[lo:] >= c[:lo].max()]; years = (today - pd.Timestamp(A)).days / 365.25
    S = dict(start=A, end=str(today.date()), months=len(mm), avg_month=mm.mean(), median_month=mm.median(), stdev_month=mm.std(), best_month=mm.max(), best_month_when=mm.idxmax().strftime("%b %Y"), worst_month=mm.min(), worst_month_when=mm.idxmin().strftime("%b %Y"), win_rate=(mm > 0).mean(), annual=12 * mm.mean(), annual_pct=1200 * mm.mean() / E0, max_dd=dd.min(), max_dd_pct=100 * dd.min() / E0,
             dd_peak=str(pk.date()), dd_trough=str(lo.date()), dd_recovered=str(back.index[0].date()) if len(back) else None, sharpe=sharpe(mm), calmar=12 * mm.mean() / -dd.min(), total=m.sum(), worst_day=m.min(), worst_day_when=str(m.idxmin().date()), crash40=crash.min(), low_after_crash40=(E0 + dd + crash).min(), cost_month=costs.sum() / years / 12, below_peak=dd.iloc[-1],
             perps_avg_month=qm.mean(), perps_sharpe=sharpe(qm), perps_max_dd=falls(cq).min(), perps_worst_month=qm.min(), perps_total=q.sum(), perps_crash40=crashq.min(), correlation=mm.corr(qm))
    eight = [r for r in base if r[1] == 8]; P = positions(eight); Z8 = total(eight, "mix"); chk = P.pnl.sum() - Z8.sum(); assert abs(chk) < 1, f"positions and daily P&L of the 08:00 version differ by {chk:.2f}"

    # ---------------------------------------------------------------- where things stand, 08:00 version
    px = pd.read_csv(LIVE / "perps_2h.csv.gz", index_col="time", parse_dates=True); nq, note = (json.loads((LIVE / f).read_text()) for f in ("next_quotes.json", "note.json")); H8 = pd.Timedelta(hours=8); last8 = today + H8 if t >= today + H8 else today - pd.Timedelta(hours=16); nxt = last8 + pd.Timedelta(days=1); C = {}
    for coin, _, _, n in eight:
        p = px[px.coin == coin].price; back_ = {l: float(p[nxt - pd.Timedelta(days=l)]) for l in mix.LOOK}; v = sorted(back_.values()); mult = min(1.5, .65 / n["vol"]); pos = n["legs"].position; b4 = n["legs"].up.iloc[-2]
        C[coin] = dict(price=float(n["spot"]), checked_price=float(p[last8]), vol=float(n["vol"]), up=int(n["up"]), up_before=int(b4), size=mult, look_back=back_, step1_above=v[1], step2_above=v[2], perp_coins=W["perp"] * n["perp"], perp_usd=W["perp"] * n["perp"] * n["spot"], perp_usd_before=W["perp"] * float(pos.iloc[-2]) * n["spot"],
                       options=[dict(step=k["step"], leg=k["leg"], side="long" if k["leg"] == "call" else "short", coins=W[k["leg"]] * k["n"], strike=k["strike"], expiry=str(k["expiry"]), opened=str(k["opened"]), entry=k["entry"], now=k["now"], delta=k["delta"]) for k in n["sets"] if not k["expired"]], open_steps=sorted({k["step"] for k in n["sets"] if not k["expired"]}))
    def sig(coin):
        x = C[coin]; f = f"{coin} "
        return f + (f"flat, buys above {x['step1_above']:,.0f}" if x["up"] < 2 else f"long 1/3, adds above {x['step2_above']:,.0f}, out below {x['step1_above']:,.0f}" if x["up"] == 2 else "long full, " + (f"cuts below {x['step2_above']:,.0f}, " if round(x["step2_above"]) != round(x["step1_above"]) else "") + f"out below {x['step1_above']:,.0f}")
    exps = sorted({o["expiry"] for x in C.values() for o in x["options"]}); opts = f"options to {day(exps[-1], False)}" if exps else "no options open"; signal = " · ".join([sig(k) for k in COINS] + [opts])

    # events of the last 60 days, in words, for the page and for the daily message
    ev = []
    for coin, _, _, n in eight:
        g = n["legs"]; g = g[g.index >= today - pd.Timedelta(days=61)]; p = px[px.coin == coin].price
        for a, b_ in zip(g.index[:-1], g.index[1:]):
            u, w = max(g.up[a] - 1, 0), max(g.up[b_] - 1, 0); usd = W["perp"] * g.position[b_] * p[b_ + H8]
            if u != w: ev.append((b_ + H8, coin, (f"{coin} signal {'on' if not u else 'up to full size' if w > u else 'down to one third' if w else 'off'}: " + (f"{'buy perp to' if w > u else 'cut perp to'} {money(usd, False)} ({W['perp'] * g.position[b_]:,.3f} {coin})" if w else "close the perp, keep the options"))))
        tr = pd.DataFrame(n["trades"])
        for (tt, step), x in tr[tr.time >= today - pd.Timedelta(days=60)].groupby(["time", "step"]):
            y = x[x.action != "expiry"].set_index("leg"); z = x[x.action == "expiry"].set_index("leg")
            if len(z): ev.append((tt, coin, f"{coin} step {step} options expire at {z.spot.iloc[0]:,.0f}: call {z.strike['call']:,.0f} pays {z.price['call']:,.0f}, put {z.strike['put']:,.0f} costs {z.price['put']:,.0f} per coin"))
            if len(y): ev.append((tt, coin, f"{coin} step {step}: buy {.5 * y.n.iloc[0]:,.3f} calls at {y.strike['call']:,.0f} and sell {.5 * y.n.iloc[0]:,.3f} puts at {y.strike['put']:,.0f}, expiry {day(y.expiry.iloc[0])} (nearest listed strikes; model prices {y.price['call']:,.0f} and {y.price['put']:,.0f})"))
    ev.sort(key=lambda x: x[0], reverse=True)

    PER = {}
    for k, a in (("MTD", today.replace(day=1)), ("QTD", today.to_period("Q").start_time), ("YTD", today.replace(month=1, day=1))): PER[k] = dict(total=M[a:].sum(), pct=100 * M[a:].sum() / E0, **{f"{x}s": L[x][a:].sum() for x in L}, perps_only=Q[a:].sum(), at_0800=Z8[a:].sum())
    asof = f"{t:%Y-%m-%d %H:%M} UTC"; status = dict(asof=asof, signal_text=signal, perf=PER, next_check=f"{nxt:%Y-%m-%d %H:%M} UTC", next_expiry=exps[0] if exps else None, coins=C, next_trade=nq, note=note.get("text"), events=[dict(time=f"{a:%Y-%m-%d %H:%M}", text=x) for a, _, x in ev])

    # ================================================================ full report
    halves = [("Dec 2021 to May 2024", A, "2024-05-31"), ("from June 2024", "2024-06-01", None)]
    cut = lambda z, a, b: (lambda g: g[g.index < today.to_period("M")])(months(z[a:b])); sh = lambda rows, col: sharpe(cut(total(rows, col), A, None))
    hr = {n: [sharpe(cut(total([r for r in base if r[1] == h], n), A, None)) for h in HOURS] for n in ("mix", "perps only")}; lk = {n: [sh(R[k], n) for k in TESTS if k.startswith("look")] for n in hr}; rng = lambda v: f"{min(v):.2f} to {max(v):.2f}"
    rob = [cells(f"Sharpe, {a}", f"{sharpe(cut(Q, x, y)):.2f}", f"{sharpe(cut(M, x, y)):.2f}") for a, x, y in halves]
    rob += [cells("Sharpe, worst to best hour of the day to check", rng(hr["perps only"]), rng(hr["mix"])), cells("Sharpe, worst to best of four other look-back sets", rng(lk["perps only"]), rng(lk["mix"])), cells("Sharpe, option costs doubled", f"{S['perps_sharpe']:.2f}", f"{sh(R['cost'], 'mix'):.2f}"), cells("Sharpe, sold puts 10% cheaper and bought calls 10% dearer", f"{S['perps_sharpe']:.2f}", f"{sh(R['tilt'], 'mix'):.2f}"),
            cells("Average month without the best five", money(qm.sort_values()[:-5].mean()), money(mm.sort_values()[:-5].mean())), cells("Worst loss if both coins fell 40% at once", money(S["perps_crash40"]), money(S["crash40"])), cells("Profit May to November 2021, before the test starts", money(Q[:"2021-11-30"].sum()), money(M[:"2021-11-30"].sum()))]
    G = (m.groupby(m.index.to_period("M")).sum() / E0 * 100); heat = []
    for y in sorted({k.year for k in G.index}):
        r = f"<td>{y}</td>"
        for k in range(1, 13):
            v = G.get(pd.Period(year=y, month=k, freq="M")); r += "<td></td>" if v is None else f'<td class="c" style="background:color-mix(in srgb,var(--{"pos" if v >= 0 else "neg"}) {min(abs(v) / 20 * 55, 55):.0f}%,transparent)">{"+" if v > .05 else "−" if v < -.05 else ""}{abs(v):.1f}</td>'
        v = G[[k for k in G.index if k.year == y]].sum(); heat.append(r + f'<td class="{cls(v * 100)}"><b>{pct(v)}</b></td>')
    yr = []; close = {k: px[px.coin == k].price for k in COINS}
    for y in range(int(A[:4]), today.year + 1):
        s_, e_ = max(pd.Timestamp(A), pd.Timestamp(f"{y}-01-01")), min(today, pd.Timestamp(f"{y}-12-31")); z = m[s_:e_]; cc = z.cumsum(); mv = [100 * (float(close[k].asof(min(e_ + pd.Timedelta(days=1), t))) / float(close[k].asof(s_)) - 1) for k in COINS]
        yr.append(cells(f"{y}" + (" (December)" if y == 2021 else " (to date)" if y == today.year else ""), f'<td class="{cls(z.sum())}"><b>{money(z.sum())}</b></td>', *[td(L[k][s_:e_].sum()) for k in L], td(q[s_:e_].sum()), td(falls(cc).min()), pct(mv[0], 0), pct(mv[1], 0)))
    D = []; x = c.copy(); hi = x.cummax().clip(lower=0); grp = (x >= hi).cumsum()
    for _, z in x.groupby(grp):
        if len(z) > 1: h_ = max(z.iloc[0], 0); d_ = z - h_; D.append((d_.min(), z.index[0], d_.idxmin(), z.index[-1] + pd.Timedelta(days=1) if z.index[-1] < today else None))
    D = sorted(D, key=lambda v: v[0])[:5]; deep = [cells(day(a), day(b_), day(e) if e is not None else "not yet", td(v), f"{((e if e is not None else today) - a).days}") for v, a, b_, e in D]
    move = sum(close[k][close[k].index.hour == 0].groupby(lambda i: i.to_period("M")).first().pct_change().shift(-1) for k in COINS) / 2 * 100; B = []
    for lab, a, b_ in (("Fell more than 10%", -999, -10), ("−10% to 0%", -10, 0), ("0% to +10%", 0, 10), ("Rose more than 10%", 10, 999)):
        k = [i for i in mm.index if i in move.index and a <= move[i] < b_]; B.append(cells(lab, len(k), pct(move[k].mean(), 0), td(mm[k].mean()), td(qm[k].mean()), f"{100 * (mm[k] > 0).mean():.0f}%"))
    shown = P[(P.closed >= A) | P.closed.isna()].copy(); pr = lambda v: "–" if pd.isna(v) else f"{v:,.0f}"; rows = []
    for r in shown.itertuples():
        what = f"long {r.size:,.3f} call {r.call_strike:,.0f}, short {r.size:,.3f} put {r.put_strike:,.0f}" if r.type == "options" else f"long {r.size:,.3f} perp (average)"
        rows.append(cells(day(r.opened), "open" if pd.isna(r.closed) else day(r.closed), r.coin, f"options, step {int(r.step)}" if r.type == "options" else "perp", what, f"{r.price_in:,.0f} → {r.price_out:,.0f}", td(r.pnl)))
    n5 = mm.sort_values()[-5:]; J_ = json.dumps(dict(d=[f"{k:%Y-%m-%d}" for k in c.index], mix=c.round().astype(int).tolist(), perps=cq.round().astype(int).tolist(), dd=dd.round().astype(int).tolist()), separators=(",", ":"))
    full = f"""<h1>{NAME}</h1><p class="lede">A daily trend signal on ETH and BTC, traded half with a perpetual future and half with options: a bought call above the price, paid for by a sold put below it. Simulated on a $150,000 account from {day(A)} to {day(today)}, with real Deribit prices, funding and weekly option quotes. No orders are placed.</p>
<div class="grid">{tile("Average month", money(S["avg_month"]), f"{pct(100 * S['avg_month'] / E0)} of $150k · median {money(S['median_month'])}", cls(S["avg_month"]))}{tile("Per year", pct(S["annual_pct"], 0), f"{money(S['annual'])}, fixed size")}{tile("Sharpe", f"{S['sharpe']:.2f}", f"perps only {S['perps_sharpe']:.2f}")}{tile("Largest fall", money(S["max_dd"]), f"{pct(S['max_dd_pct'], 0)} of $150k", "neg")}{tile("Worst month", money(S["worst_month"]), S["worst_month_when"], "neg")}{tile("Winning months", f"{100 * S['win_rate']:.0f}%", f"{S['months']} full months")}</div>
<h2>How it works</h2><div class="sleeves"><div class="panel sleeve"><h3>Signal, once a day per coin</h3><ul class="m"><li>Is the price above where it was 14, 28 and 42 days ago?</li><li><b>Two of three</b> higher: step 1 is on, one third of full size.</li><li><b>All three</b> higher: step 2 is on too, the other two thirds.</li><li>Otherwise no perp and no new options. It never goes short.</li></ul></div>
<div class="panel sleeve"><h3>What it holds</h3><ul class="m"><li><b>Perp</b>, up to $32,500 per coin, only while the signal is on.</li><li><b>Options</b>, when a step turns on: buy a call 10% above the price and sell a put 10% below it, each for the same coin amount as the perp.</li><li>Expiry is the first month-end at least 28 days away. Options are <b>kept to expiry</b>, even if the signal turns off. A step opens its next set only after the old one expires.</li></ul></div>
<div class="panel sleeve"><h3>Size and costs</h3><ul class="m"><li>Sizes are multiplied by 65% ÷ implied volatility (DVOL), at most 1.5 times: smaller when markets are violent.</li><li>Costs: 0.07% of every perp trade, 1 volatility point and the exchange fee on every option trade, and real funding. About {money(S["cost_month"], False)} a month.</li><li>Results are the average of 12 versions that check at different hours, so they do not depend on a lucky hour.</li></ul></div></div>
<h2>Profit on a $150k account</h2><div class="panel"><div class="legend"><span style="--c:var(--book)">Skew Momentum {money(c.iloc[-1])}</span><span style="--c:var(--spy)">Perps only, same signal {money(cq.iloc[-1])}</span></div><div class="chart"><canvas id="eq" role="img" aria-label="Total profit of Skew Momentum and of the same signal with perps only"></canvas></div></div>
<div class="panel"><div class="chart sm"><canvas id="dd" role="img" aria-label="Distance below the previous high"></canvas></div><p class="note">Distance below the previous high, in dollars. Now {money(S["below_peak"])}.</p></div>
<h2>Monthly returns (% of $150k)</h2><div class="panel heat">{table(["Year", *"Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split(), "Year"], heat)}</div>
<h2>By year</h2><div class="panel">{table(["Year", "Total", "Perp", "Bought calls", "Sold puts", "Perps only", "Largest fall in year", "ETH", "BTC"], yr)}<p class="note">“Perps only” is the same signal with $65,000 of perp per coin and no options, for comparison.</p></div>
<h2>Is it luck?</h2><div class="panel">{table(["Test", "Perps<br>only", "Skew<br>Momentum"], wide(rob))}<p class="note">The options improve the result a little in most tests, not by much, and the improvement disappears if sold puts are 10% cheaper and bought calls 10% dearer than on Deribit. More than 200 versions were tried before this one was chosen, so some of the gain is luck.</p></div>
<h2>When it earns</h2><div class="panel">{table(["ETH and BTC that month, average", "Months", "Average move", "Skew Momentum", "Perps only", "Months positive"], B)}<p class="note">It earns in strong rises and loses in most other months, typically 2% to 3% of the account. The best five months ({", ".join(f"{k.to_timestamp():%b %Y} {money(v)}" for k, v in n5[::-1].items())}) made {100 * n5.sum() / S["total"]:.0f}% of the total.</p></div>
<h2>Risk</h2><div class="panel">{table(["Previous high", "Bottom", "Back to high", "Fall", "Days"], deep)}<ul><li>If both coins had fallen 40% at once on the worst possible day, the loss would have been about <b>{money(-S["crash40"], False)}</b>. Someone who had started at the worst moment and then met such a crash would have had {money(S["low_after_crash40"], False)} of the $150k left.</li><li>Worst day {money(S["worst_day"])} ({day(S["worst_day_when"])}). Best month {money(S["best_month"])} ({S["best_month_when"]}).</li><li>It moves almost in step with the perps-only version (correlation {S["correlation"]:.2f}), so running both does not spread risk.</li><li>Selling puts alone scored better in the test, but a 40% fall could have cost more than the whole account. That is why every sold put here comes with a bought call and a small size.</li></ul></div>
<h2>Every position</h2><div class="panel">{table(["Opened", "Closed", "Coin", "Type", "Position", "Price in → out", "P&L"], rows, ' style="max-height:420px;overflow-y:auto"')}<p class="note">{len(rows)} positions of the version that checks at 08:00 UTC, newest first, after costs. Strikes are the model’s, exactly 10% away; listed strikes are close to them. All details: <a href="/data/skewmomentum_trades.csv">skewmomentum_trades.csv</a>. The results above average 12 check hours, so they differ from the sum of this list.</p></div>
<h2>Limits</h2><div class="panel"><ul><li>This is a simulation. Option prices follow real Deribit trades of each week for one- and two-month options; prices in the last weeks before expiry are modelled.</li><li>Expect less than the test shows. The average month was {money(cut(M, *halves[0][1:]).mean())} up to May 2024 and {money(cut(M, *halves[1][1:]).mean())} since.</li><li>There were losing stretches of a year and more. About two months in three lose money while it waits for a few large rises.</li><li>On 30 December 2026 this page replaced an earlier strategy (weekly put ladder and monthly options), whose results depended on lucky days and dates.</li></ul></div>
<script>const X={J_};const F=v=>(v<0?'−$':'$')+Math.abs(v/1000).toFixed(Math.abs(v)<10000&&v?1:0)+'k';
const O=(leg)=>({{responsive:true,maintainAspectRatio:false,animation:false,interaction:{{mode:'index',intersect:false}},plugins:{{legend:{{display:false}},tooltip:{{callbacks:{{label:c=>c.dataset.label+' '+F(c.parsed.y)}}}}}},scales:{{x:{{ticks:{{maxTicksLimit:window.innerWidth<600?4:9,maxRotation:0,callback(v){{const d=new Date(this.getLabelForValue(v)+'T00:00Z');return d.toLocaleDateString('en-GB',{{month:'short',year:'numeric',timeZone:'UTC'}})}}}},grid:{{display:false}}}},y:{{ticks:{{callback:F,maxTicksLimit:7}},grid:{{color:'rgba(11,11,11,0.07)'}}}}}}}});
const l=(label,data,c,f)=>({{label,data,borderColor:c,backgroundColor:f||c,borderWidth:2,pointRadius:0,pointHoverRadius:4,fill:!!f,tension:0}});
new Chart(document.getElementById('eq'),{{type:'line',data:{{labels:X.d,datasets:[l('Skew Momentum',X.mix,'#257de0'),l('Perps only',X.perps,'#f47230')]}},options:O()}});
new Chart(document.getElementById('dd'),{{type:'line',data:{{labels:X.d,datasets:[l('Below high',X.dd,'#ec4647','rgba(236,70,71,0.15)')]}},options:O()}});</script>"""
    (SITE / "data").mkdir(parents=True, exist_ok=True); (SITE / "SkewMomentum.html").write_text(page(NAME, "full", full, SUB))

    # ================================================================ what is on now
    def pill(x): return '<span class="pill off">flat</span>' if x["up"] < 2 else f'<span class="pill on">long, {"one third" if x["up"] == 2 else "full size"}</span>'
    play = []
    for k, x in C.items():
        if x["perp_coins"]: play.append(cells(k, "perp", f"long {x['perp_coins']:,.3f} {k} ({money(x['perp_usd'], False)})", "–", "–", "–", f"{x['price']:,.1f}", "while the signal is on"))
        for o in x["options"]: play.append(cells(k, f"{o['leg']}, step {o['step']}", f"{o['side']} {o['coins']:,.3f} at strike {o['strike']:,.0f}", day(o["opened"]), day(o["expiry"]), f"{o['entry']:,.1f}", f"{o['now']:,.1f}", "keep to expiry"))
    playing = table(["Coin", "Type", "Position", "Opened", "Expiry", "Price paid or received", "Price now", "Rule"], play) if play else "<p><b>Nothing.</b> No perp and no options are open. The book is waiting for a signal.</p>"
    ind = []
    for k, x in C.items():
        lo_, hi_ = .8 * min(*x["look_back"].values(), x["price"]), 1.08 * max(*x["look_back"].values(), x["price"]); g = lambda v: 100 * (v - lo_) / (hi_ - lo_)
        ind.append(f"<h3>{k} {x['price']:,.0f} {pill(x)}</h3>" + "".join(f'<p style="margin:.6rem 0 0"><b>{l} days before the next check: {v:,.0f}</b> — {k} is {pct(100 * (x["price"] / v - 1))} from it, {"above: counts as up" if x["price"] > v else "below: counts as down"}</p><div class="gauge"><i style="width:{g(x["price"]):.1f}%"></i><b style="left:{g(v):.1f}%"></b></div>' for l, v in x["look_back"].items())
                   + f'<p>At {nxt:%H:%M} UTC on {day(nxt)}: above <b>{x["step1_above"]:,.0f}</b> step 1 is on, above <b>{x["step2_above"]:,.0f}</b> step 2 is on too. Below {x["step1_above"]:,.0f} there is no perp.</p>')
    tick = []
    for k, x in C.items():
        o = nq.get(k)
        for step, a, w in ((1, x["step1_above"], 1 / 3), (2, x["step2_above"], 2 / 3)):
            usd = 32500 * w * x["size"]; far = a > 1.03 * x["price"]; at = a if far else x["price"]; n_ = usd / at; busy = step in x["open_steps"]; on = x["up"] >= step + 1   # far: priced at the trigger, not at today's price
            say = lambda leg, side: f"{n_:,.3f} × {o[leg]['name']}" + (f" at about ${o[leg][side]:,.0f}" if o[leg].get(side) else "")
            tick.append(cells(k, f"step {step}", "on now" if on else f"above {a:,.0f} ({pct(100 * (a / x['price'] - 1))})", "held" if on else f"buy {money(usd, False)}", "already open: no new set" if busy else say("call", "ask") if o and not far else f"{n_:,.3f} near strike {1.1 * at:,.0f}", "–" if busy else say("put", "bid") if o and not far else f"{n_:,.3f} near strike {.9 * at:,.0f}"))
    perf = [cells(k, f'<td class="{cls(v["total"])}"><b>{money(v["total"])}</b></td>', td(v["pct"] * 100, lambda z: pct(z / 100, 2)), td(v["perps"]), td(v["calls"]), td(v["puts"]), td(v["perps_only"]), td(v["at_0800"])) for k, v in PER.items()]
    evs = [cells(f"{a:%Y-%m-%d %H:%M}", f'<td style="text-align:left;white-space:normal">{x}</td>') for a, _, x in ev]
    due = [f"<li>{day(e)} 08:00 UTC: options expire. If the step is on at that check, the next set opens the same day.</li>" for e in exps]
    st = f"""<h1>{NAME} — what is on now</h1><p class="lede">Model book on a $150k account, marked {asof}. The signal is checked once a day at 08:00 UTC; next check {day(nxt)}.</p>{f'<p class="note"><b>Note.</b> {note["text"]}</p>' if note else ""}
<div class="grid">{"".join(tile(f"{k} signal", pill(x), f"{x['up']} of 3 look-backs up at the last check") for k, x in C.items())}{tile("Open options", (lambda n: f"{n} set{'s' * (n > 1)}" if n else "none")(len({(k, s) for k, x in C.items() for s in x["open_steps"]})), f"next expiry {day(exps[0])}" if exps else "a set opens when a step turns on")}{tile("Volatility size", " / ".join(f"×{x['size']:.2f}" for x in C.values()), "65% ÷ DVOL " + " / ".join(f"{100 * x['vol']:.0f}" for x in C.values()) + " (ETH / BTC)")}{tile("Year to date", pct(PER["YTD"]["pct"]), f"{money(PER['YTD']['total'])} · QTD {pct(PER['QTD']['pct'])}", cls(PER["YTD"]["total"]))}</div>
<h2>What the book is playing</h2><div class="panel">{playing}</div>
<h2>Indicators we are waiting on</h2><div class="panel">{"".join(ind)}</div>
<h2>The next trade</h2><div class="panel">{table(["Coin", "Step", f"Turns on at {nxt:%H:%M} UTC, {day(nxt, False)}", "Perp", "Buy calls", "Sell puts"], tick)}<p class="note">Sizes at today’s volatility. Option prices, where shown, are the best Deribit offer and bid at the last update, in dollars per coin. When a signal turns off: close the perp, keep the options.</p></div>
<h2>Performance</h2><div class="panel">{table(["Period", "Total", "% of $150k", "Perp", "Bought calls", "Sold puts", "Perps only", "Checked at 08:00"], perf)}<p class="note">Simulated. The total is the average of 12 check hours, the same as in the full report. The last column is the version whose positions are shown on this page.</p></div>
<h2>Trades in the last 60 days</h2><div class="panel">{table(["Time (UTC)", '<span style="display:block;text-align:left">Trade</span>'], evs, ' style="max-height:380px;overflow-y:auto"') if evs else "<p>None.</p>"}<p class="note">Signal changes and option trades of the 08:00 version. The perp is also reset to its target size every day; those small trades are not listed.</p></div>
<h2>What’s next</h2><ul>{"".join(due)}<li>{day(nxt)} 08:00 UTC: next signal check. This page is updated soon after 09:00 UTC.</li><li>Never close an option because the signal turned off. Doing so costs more than it saves.</li><li>Skip the options if the put pays much less than the call costs: the gain over plain perps depends on the two being priced about alike.</li></ul>"""
    (SITE / "SkewMomentum_status.html").write_text(page(f"{NAME} — what is on now", "status", st, SUB))
    v = px[["coin", "vol"]].reset_index(); v = v[(v.time > "2026-12-30 12:00") & (v.time <= note.get("estimated_since", "2100"))]; v.to_csv(SITE / "data" / "skewmomentum_vol.csv", index=False)   # real values only, for mix_data.volatility()
    P.assign(opened=P.opened.dt.strftime("%Y-%m-%d %H:%M"), closed=P.closed.dt.strftime("%Y-%m-%d %H:%M")).round(4).to_csv(SITE / "data" / "skewmomentum_trades.csv", index=False)
    clean = lambda o: json.loads(json.dumps(o, default=lambda v: v.item() if hasattr(v, "item") else str(v)))
    (SITE / "data" / "skewmomentum.json").write_text(json.dumps(clean(dict(name=NAME, subtitle=SUB, asof=asof, stats={k: round(float(v), 4) if isinstance(v, (float, np.floating)) else v for k, v in S.items()}, sizes=dict(account=E0, perp_per_coin=32500, options_per_coin=32500))), indent=1))
    (SITE / "data" / "skewmomentum_status.json").write_text(json.dumps(clean(status), indent=1, allow_nan=False))
    print("built pages; asof", asof, "| YTD", pct(PER["YTD"]["pct"]), "QTD", pct(PER["QTD"]["pct"]), "MTD", pct(PER["MTD"]["pct"]), "| average month", money(S["avg_month"]), "Sharpe", f"{S['sharpe']:.2f}", "largest fall", money(S["max_dd"]), "| signal:", signal)


if __name__ == "__main__": main()
