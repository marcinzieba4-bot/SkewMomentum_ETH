# Skew Momentum: research models

`mix.py` is the strategy on the website since 30 Dec 2026 (`../mix_report.py` uses it). The rest is research that led to it. Simulated only.
`model.py` is the two-month options version: no ladder, no single roll date; its rules are in the docstring.
Averages and Sharpe use complete months. Until 30 Dec 2026 they left out the first and last month of a period, which made them about 5% too high.

    python3 model.py     # summary: ETH, BTC, both, and the same signal in plain perps
    python3 checks.py    # tenor, cost, luck and stress checks, about 20 seconds
    python3 perps.py     # perps only from May 2019, a few seconds
    python3 mix.py       # the same signal with options: perp + bought call + sold put, and options only

| Dec 2021 - Dec 2026, $150k account | average month | Sharpe | drawdown | loss if prices fall 40% at once, worst day |
|---|---|---|---|---|
| published rules, published roll date (to 7 Dec) * | 9,513 | 1.39 | -56,578 | -249,000 |
| v2 with 21-day options and the first hedge rule * | 862 | 0.32 | -53,498 | -92,000 |
| v2 now: month-end options near 60 days, hedge follows the vote | 1,964 | 0.53 | -64,256 | -85,000 |
| the same signal in perps only, same volatility | 2,639 | 0.71 | -40,505 | -77,000 |

\* Old month count, December 2021 left out; not rerun.

- **The options add nothing over the trend signal.** The book has a 0.88 correlation with the perps-only version and does worse.
- **08:00 UTC is the luckiest hour for perps.** The table checks prices at 08:00. `perps.py` averages 12 check times: 2,241 a month, Sharpe
  0.62, drawdown -40,966 since Dec 2021 (single hours: Sharpe 0.42 to 0.71). Four checks a day narrow that to 0.60 to 0.64. May 2019 to
  Mar 2021, not used before: 12,520 a month, Sharpe 2.11, in a strong bull market. The options version was only tested at 08:00.
- Length: option costs at 1 vol point are $563 a month at 60 days against about $950 at 21 days. Month-ends are listed 92 days ahead, so
  60 days works from any weekday. On the design half (to May 2024) 60 days beat 30, 90 and 21. After it, 21 days was better.
  Over the whole period 60 days is ahead once a fill costs more than about 2 vol points.
- Hedge: a 28-day signal goes stale while a 60-day option is open, so the perp hedge follows today's vote on all open trades. This was
  picked on the design half and also helped after it (Sharpe 0.07 to 0.65, old month count).
- The +10% call buy-back no longer earns money. It stays only to limit a 40% crash ($85k against $139k).
- Vols: one surface fitted on 370,000 Deribit trades (Nov 2024 - Dec 2026). Real ETH quotes were 8% lower in 2022 and 6% lower in 2023;
  that cut is applied to ETH and, without data, to BTC. The first v2 result (1,578 a month, Sharpe 0.58) did not have it for BTC.
- The period from June 2024 is not a clean test: it had been looked at before these changes.
- `data/` is a fixed export to 30 Dec 2026: 08:00 price, DVOL, funding, and the same every two hours for `perps.py` and `mix.py`.
  `../mix_data.py` extends the last two files every day in `../data/live/`; these stay as tested.

## The trend signal with other instruments (`mix.py`)

| Dec 2021 - Dec 2026, 12 check times averaged | average month | from Jun 2024 | Sharpe | drawdown | prices fall 40% at once |
|---|---|---|---|---|---|
| perps only | 2,241 | 2,015 | 0.62 | -40,966 | -75,833 |
| mix: half perp, half-size bought 110% call and sold 90% put | 2,592 | 2,161 | 0.75 | -41,387 | -66,831 |
| options only: bought 110% call and sold 90% put at 0.85 size | 2,501 | 1,961 | 0.86 | -39,204 | -74,766 |

- Options must be kept to expiry. Closing them when the signal ends costs more than any option edge (sold 90% put: Sharpe 0.25 against 1.14).
- Sold puts alone have the best Sharpe but lose $239k in a 40% fall at the same swings, more than the account.
- More than 200 versions were tried. The mix earned no more than perps in 8% of block reshuffles, and the gain is gone if puts are 10% cheaper and
  calls 10% dearer than the weekly quotes. May - Nov 2021, before the test period: perps 17,500, mix 9,697, options only 1,609.
- `data/option_quotes_weekly.csv`: traded vol divided by the model vol in `model.py` (without its EARLY cut), per week, coin, tenor (about 42 and 63
  days) and strike. Hourly Deribit trade bars for Apr 2021 - Nov 2024, all trades after that.
- With these quotes the 60-day version at the top makes 2,348 a month, Sharpe 0.65, drawdown -57,412, instead of 2,164, 0.58 and -64,256
  (old month count for both). It still trails perps checked at the same hour.
