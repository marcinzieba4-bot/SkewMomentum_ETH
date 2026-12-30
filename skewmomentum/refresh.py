"""Update zembihf.xyz from this project: new market data, backtest, pages, guarded publish, live check.

  python3 refresh.py [--dry-run]        needs AWS_Key / AWS_Pass (used by deploy.py)

Publishes only if the data is complete and current, no other strategy's card would change, and year to date moves by
less than 15 points. Otherwise the site stays as it was. The last line is "SKEW MOMENTUM OK: ..." or "... FAILED: ...".
Run it after 09:00 UTC: the 08:00 candle is then complete, and a monthly roll (last Friday, 08:00 UTC) is booked the same day.
The guard is the one in StrategiesCoordinator/desk.py, which refreshed this card until 30 Dec 2026.
"""
import datetime as dt
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SITE, CARD, DRY = "https://zembihf.xyz", "skew-momentum", ROOT / "site" / "dry"


def step(*cmd):
    p = subprocess.run([sys.executable, *cmd], cwd=ROOT, env={**os.environ, "DEPLOY_DRY_DIR": str(DRY)}, text=True, capture_output=True)
    print(p.stdout.rstrip(), flush=True)
    if p.returncode:
        raise RuntimeError(f"{cmd[0]} exit {p.returncode}: {' / '.join(p.stderr.strip().splitlines()[-3:])}")


def live(path):
    req = urllib.request.Request(f"{SITE}/{path}?t={time.time():.0f}", headers={"Cache-Control": "no-cache", "User-Agent": "desk-check"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return r.read().decode("utf-8")


def cards(page):
    """Every strategy card on the home page: id -> (signal, year to date, note)."""
    out = {}
    for i in re.findall(r'id="sd-pfval-([a-z0-9-]+)"', page):
        def g(k):
            m = re.search(rf'id="sd-{k}-{i}"[^>]*>(.*?)(?:<a |</span>|</div>)', page, re.S)
            return html.unescape(m[1] if m else "").strip(" ·")
        out[i] = (g("sigtext"), g("pfval"), g("pfnote"))
    return out


def percent(s):
    m = re.search(r"([+−-]?)([\d.]+)%", s)
    return float(m[2]) * (-1 if m[1] in ("−", "-") else 1) if m else None


def check_data():
    """report.py carries old DVOL and funding forward without a warning, so check every file's last row here."""
    now = dt.datetime.now(dt.timezone.utc)
    for f in ("eth_hourly.csv", "dvol_hourly.csv", "funding_hourly.csv"):
        last = dt.datetime.fromisoformat((ROOT / "data" / f).read_text().rstrip().rsplit("\n", 1)[1].split(",")[0])
        if now - last > dt.timedelta(hours=3):
            raise RuntimeError(f"HELD: {f} ends {last:%Y-%m-%d %H:%M}")
    from fetch_data import monthly_expiries
    roll = max(e for e in monthly_expiries(now.date()) if dt.datetime(e.year, e.month, e.day, 9, tzinfo=dt.timezone.utc) <= now)
    for f in ("atm_quotes.csv", "otmcall_trades.csv"):
        if f"\n{roll}," not in (ROOT / "data" / f).read_text():
            raise RuntimeError(f"HELD: {f} has no trades for the {roll} roll")


def guard():
    """Compare the dry run with the live site; raise if anything but this card would change."""
    page, live_page = (DRY / "index.html").read_text(), live("")
    a, b = cards(live_page), cards(page)
    if list(a) != list(b):
        raise RuntimeError(f"HELD: the cards on the page would change from {list(a)} to {list(b)}")
    x, y = (json.loads(s)["strategies"] for s in (live("data/strategy_desk.json"), (DRY / "data__strategy_desk.json").read_text()))
    others = sorted({k for k in b if k != CARD and a[k] != b[k]} | {k for k in x | y if k != CARD and x.get(k) != y.get(k)})
    if others:
        raise RuntimeError(f"HELD: would also change {others}")
    if len(page) < 0.9 * len(live_page):
        raise RuntimeError("HELD: the home page would lose more than 10% of its size")
    p, q = percent(a[CARD][1]), percent(b[CARD][1])
    if p is not None and q is not None and abs(p - q) > 15 and dt.date.today().timetuple().tm_yday > 10:   # year to date restarts in January
        raise RuntimeError(f"HELD: year to date would jump from {a[CARD][1]} to {b[CARD][1]}")
    return a[CARD], b[CARD]


def main():
    step("fetch_data.py")
    check_data()
    step("report.py")
    step("deploy.py", "--dry-run")
    try:
        old, new = guard()
    except RuntimeError as ex:                      # another job may have published a moment ago: compare once more
        if "would" not in str(ex):
            raise
        time.sleep(90)
        step("deploy.py", "--dry-run")
        old, new = guard()
    asof = json.loads((ROOT / "site" / "data" / "skewmomentum_status.json").read_text())["asof"]
    if "--dry-run" not in sys.argv:
        step("deploy.py")
        for _ in range(12):
            if cards(live("")).get(CARD) == new and json.loads(live("data/skewmomentum_status.json"))["asof"] == asof:
                break
            time.sleep(10)
        else:
            raise RuntimeError("published, but the live site does not show it after 2 minutes")
    print(f"signal was: {old[0]}")
    print(f"SKEW MOMENTUM {'DRY RUN ' if '--dry-run' in sys.argv else ''}OK: as of {asof} | YTD {new[1]} | {new[0]} | {new[2]}")


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:
        sys.exit(f"SKEW MOMENTUM FAILED: {ex}")
