# Skew Momentum v2 (research, not on the website)

Two-month options, no ladder, no single roll date. Rules are in the docstring of `model.py`. Simulated only.

    python3 model.py     # summary: ETH, BTC, both, and the same signal in plain perps
    python3 checks.py    # tenor, cost, luck and stress checks, about 20 seconds

| Dec 2021 - Dec 2026, $150k account | average month | Sharpe | drawdown | loss if prices fall 40% at once, worst day |
|---|---|---|---|---|
| published rules, published roll date (to 7 Dec) | 9,513 | 1.39 | -56,578 | -249,000 |
| v2 with 21-day options and the first hedge rule | 862 | 0.32 | -53,498 | -92,000 |
| v2 now: month-end options near 60 days, hedge follows the vote | 2,164 | 0.58 | -64,256 | -85,000 |
| the same signal in perps only, same volatility | 2,763 | 0.74 | -40,345 | -77,000 |

- **The options add nothing over the trend signal.** The book has a 0.88 correlation with the perps-only version and does worse.
- Length: option costs at 1 vol point are $563 a month at 60 days against about $950 at 21 days. Month-ends are listed 92 days ahead, so
  60 days works from any weekday. On the design half (to May 2024) 60 days beat 30, 90 and 21. After it, 21 days was better.
  Over the whole period 60 days is ahead once a fill costs more than about 2 vol points.
- Hedge: a 28-day signal goes stale while a 60-day option is open, so the perp hedge follows today's vote on all open trades. This was
  picked on the design half and also helped after it (Sharpe 0.07 to 0.65).
- The +10% call buy-back no longer earns money. It stays only to limit a 40% crash ($85k against $139k).
- Vols: one surface fitted on 370,000 Deribit trades (Nov 2024 - Dec 2026). Real ETH quotes were 8% lower in 2022 and 6% lower in 2023;
  that cut is applied to ETH and, without data, to BTC. The first v2 result (1,578 a month, Sharpe 0.58) did not have it for BTC.
- The period from June 2024 is not a clean test: it had been looked at before these changes.
- `data/` is a fixed export to 30 Dec 2026: 08:00 price, DVOL, funding. Nothing refreshes it yet.
