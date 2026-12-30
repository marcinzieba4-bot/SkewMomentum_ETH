# Skew Momentum v2 (research, not on the website)

The monthly idea without a roll date and without the ladder. Rules are in the docstring of `model.py`. Simulated only.

    python3 model.py     # summary: ETH, BTC, both
    python3 checks.py    # luck and stress checks, about 10 seconds

| Dec 2021 - Dec 2026, $150k account | average month | Sharpe | drawdown | loss if prices fall 40% at once, worst day |
|---|---|---|---|---|
| published rules, published roll date | 9,513 | 1.39 | -56,578 | -249,000 |
| published rules, start spread over 14 dates (crash loss: 7 dates) | 6,318 | 1.06 | -78,191 | -242,000 |
| v2 | 1,578 | 0.58 | -45,509 | -92,000 |

All three use the 08:00 UTC price, traded option vols, the futures premium and 1 vol point per option side.

- Rules were chosen on Dec 2021 - May 2024 and then checked on June 2024 onward: Sharpe 0.87 before, 0.49 after. The entry
  schedule (every weekday, listed Friday expiries) was set after a first look at the later half. The original rules had already
  been seen on the full history, so the later half is not a clean test.
- Ladder: not used. Its bought legs lose on BTC and move with the core on ETH. Its sold put moves on its own, but adds about $80 a
  month (with a 0.65 cover), lost money after June 2024 and adds about $51k to the 40% crash loss. It can be switched on with `lad`.
- Weak points: without its best 5 months it earns nothing; at 3 vol points of cost it earns almost nothing; BTC lost a little after June 2024.
- `data/` is a fixed export to 30 Dec 2026: 08:00 price, DVOL, funding, and traded / model vol by strike. Nothing refreshes it yet.
  Before Nov 2024 BTC has no traded vols (plain smile used) and ETH has monthly ones.
