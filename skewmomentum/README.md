# Skew Momentum (ETH and BTC, Deribit)

Strategy page: https://zembihf.xyz/Strategies/SkewMomentum/ · live model book: https://zembihf.xyz/Strategies/SkewMomentum/status/ · simulated, no orders

Since 30 Dec 2026 the site shows the "mix": a daily trend signal (price above 14, 28 and 42 days ago) traded with a half-size perp, plus a bought call
10% above and a sold put 10% below the price, about one month long and kept to expiry. Rules and costs are in the docstring of `v2/mix.py`, results and
checks in `v2/README.md`.

Update the site (needs `AWS_Key` / `AWS_Pass` in the environment; the scheduled task "Skew Momentum: daily website update" does this at 09:09 UTC):

    python3 refresh.py --dry-run   # new Deribit data, backtest, pages, compare with the live site
    python3 refresh.py             # the same, then publish and check the live page

| file | what it does |
|---|---|
| `mix_data.py` | adds new prices, implied vol, funding and Friday option quotes to the tested history in `v2/data`; writes `data/live/` (not in git) |
| `mix_report.py` | runs the backtest and its robustness tests, writes the two pages and the data files in `site/` |
| `deploy.py` | puts them on the site: home card, strategies page, the two pages, data files |
| `refresh.py` | runs the three, and leaves the site as it was if data is missing, another card would change or year to date jumps |

- Every run starts from the tested history to 30 Dec 2026 and downloads what came after. `mix_data.py` says when that gets slow (after 26 Fridays):
  copy `data/live/*.csv*` to `v2/data/` and commit.
- Performance is the average of 12 versions that check at different hours. The position and the `TRADE:` lines are the version that checks at 08:00 UTC.
- Deribit sometimes switches off its volatility history for minutes. After a minute the update uses what the site published before
  (`data/skewmomentum_vol.csv`) plus the current DVOL index, and says so on the page. The next run replaces the estimate. Any other gap stops the update.

The strategy shown before (weekly put ladder and monthly "3c" options) is still here but no longer runs: `engine.py`, `report.py`, `fetch_data.py` (only
its constants are used), `data/*.csv`, `liquidation_check.py`, `basis_projection.py`, `derive_portfolio.py`.
`site/backup/` holds site files overwritten by a deploy (S3 versioning also keeps them).
