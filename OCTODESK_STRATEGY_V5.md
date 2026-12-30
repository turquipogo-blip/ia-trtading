# OctoDesk V5 — Pullback / Retest (PAPER)

## Strategy pipeline
1. Discover Solana pairs from the existing DexScreener read-only feed.
2. Reject unknown pair age, weak liquidity/volume, excessive FDV-to-liquidity, weak transaction-count pressure, and overextended 5-minute moves.
3. Score candidates using liquidity, turnover, volume acceleration, transaction-count buy ratios, moderate trend, and valuation/liquidity. Manual priority and token youth add no score.
4. Track each candidate: impulse high → 0.6–2.8% pullback → rebound of at least 0.6%, reclaim to within 0.25% of the impulse high → three distinct observations holding that reclaim. Expired/deep/invalid setups reset.
5. Paper entry only after retest confirmation, subject to risk caps and the five-entry rolling hourly ceiling.

## Data limitations
DexScreener snapshots are not OHLCV candles, tick trades, USD buy/sell flow, or executable order-book depth. The retest state machine uses successive snapshots as a proxy. Buy ratio is based on transaction counts, not USD volume. It can miss fast moves between polls and is not a validated execution signal.

## Risk defaults
- PAPER only; leverage capped at x1.
- Maximum 2 concurrent positions.
- Maximum 5 entries in a rolling 60-minute window (not a target or quota).
- Dynamic sizing: 3% equity for tier A, 2% for tier B, capped at €3; minimum €2.
- Initial stop -3%; partial targets +6% and +12%; 6% equity drawdown circuit breaker.
- Pause after 2 consecutive losing trades.

These are conservative test parameters, not a claim that losses cannot exceed the simulated stop. Thin pools, gaps, stale data, and real slippage can make actual outcomes worse.

## Promotion criteria
Do not enable live trading from this commit. First run a reproducible out-of-sample replay with fees, slippage, latency, failed fills, and delisted/rugged tokens. Require positive net expectancy, profit factor above 1 after all costs, bounded drawdown, and stable performance across multiple market regimes. A frequency ceiling must never force an entry when no qualified setup exists.
