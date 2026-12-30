# Skew Momentum (ETH options, Derive)

Strategy page: https://zembihf.xyz/Strategies/SkewMomentum/ · live model book: https://zembihf.xyz/Strategies/SkewMomentum/status/

Two sleeves on one USDC account: a weekly ladder that sells 28-day puts 20% below spot (stop at -8%, 0.75 perp delta hedge,
plus bought ATM puts and 10% calls at 1/6 size) and a monthly "3c" sleeve that sells the ATM put after an up month or the ATM
call plus a 10% call wing (with a breakout perp hedge) after a down month. Sizes scale with 65% / implied vol.
Base sizes on $150k: ladder $432k of short puts, monthly $262k. Rules and costs are in the docstring of `engine.py`.

Update the site (needs `AWS_Key` / `AWS_Pass` in the environment; the scheduled task "Skew Momentum: daily website update" does this at 09:09 UTC):

    python3 refresh.py --dry-run   # new Deribit data, backtest, pages, compare with the live site
    python3 refresh.py             # the same, then publish and check the live page

It runs `fetch_data.py`, `report.py` and `deploy.py`, and leaves the site as it was if data is missing or another card would change.

`liquidation_check.py`, `basis_projection.py`, `derive_portfolio.py` come from the tender-brahmagupta branch (Derive PM2 margin model).
`site/backup/` holds the site files overwritten by each deploy (S3 versioning also keeps them).
