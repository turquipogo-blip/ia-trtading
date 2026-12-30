# OctoDesk hardening — paper validation only

This branch applies conservative defaults and guardrails. It is not a profitability claim and it does not authorize live trading.

## Changes
- Hard cap of five automatic paper entries per UTC day and two per hour.
- At most two simultaneous positions.
- Leverage and maximum leverage default to 1x.
- Smaller dynamic sizing (3% of equity for A+ and 1.5% for B, capped at the configured maximum).
- More selective momentum window: 0.5–8% over 5m and 1–40% over 1h.
- Minimum pair age 30 minutes; unknown pair age is rejected (fail-closed).
- Entry confirmation remains at three observations with a 0.995 price-hold ratio.
- Stop-loss setting tightened to -3% and circuit breaker to 8%.
- Missing age data cannot pass either the RISK gate or entry filter.

## Important limits
- DexScreener snapshots are not an order book and do not prove executable depth.
- The current entry logic is still a momentum/confirmation strategy, not a fully validated pullback/retest strategy. A 5m candle snapshot cannot reliably prove a retest without stored intrabar price history.
- Stop-losses are simulated and cannot guarantee a fill or prevent gaps/liquidations in a live venue.
- The five-trade limit counts recorded automatic entries in the current UTC day. Manual bot paper-buy commands should be treated as operator overrides and are not represented as a proven daily cap.
- This branch must remain paper-only. Do not raise leverage based on these code changes.

## Validation
Run on Python 3.11+:
```bash
python -m py_compile octodesk_paper_trader.py octodesk_common.py
python -m unittest discover -s tests -v
```

Then run paper-only out-of-sample replay with realistic fees, slippage and missing-data handling. Promote nothing unless the independent sample has positive net expectancy, profit factor above 1 after costs, acceptable drawdown, and enough trades across multiple market regimes. Keep the existing default branch untouched until review and local tests pass.
