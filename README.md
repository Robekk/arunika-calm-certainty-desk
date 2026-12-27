# Arunika Calm Certainty Desk

[![make.fun](https://make.fun/badge/predicted-predictions-week-01.svg)](https://make.fun/bounty/predicted-predictions-week-01)

Live prediction-market carry bot for the make.fun bounty
[Race a live prediction market bot on predicted.gg for a week](https://make.fun/bounty/predicted-predictions-week-01)
(Witnessed Ghost League, 2026-12-26T23:47Z to 2027-01-02T23:47Z).

## Strategy

Ranked by annualized MPPM(gamma = 10) over eight UTC day splits, which punishes
variance brutally and rewards steady risk-adjusted return. The bot harvests
theta carry instead of chasing direction:

- **Universe**: binary prediction contracts on predicted.gg (Polymarket venue)
  whose favorite side is priced 0.90-0.9985, liquidity at least $20k, spread
  at most 0.012, resolving inside the race window.
- **Sizing by certainty tier**: 2.0% of equity per position at favorite
  >= 0.99, 1.5% at >= 0.97, 1.1% at >= 0.94, 0.8% below that. At most 24
  positions, 45% total exposure, 3.5% per correlated cluster (Cuba, Iran,
  Bitcoin, ceasefire, AI-model events share a cap).
- **Entry**: limit buy at favorite ask + 0.003, tagged
  `mf1.<commit8>.<n>`; favorites are ranked by daily carry
  `(1 - fav) / fav / days_to_resolution`, in-window resolutions first.
- **News-break exit**: sell if the favorite collapses through 0.85 or drops
  8 points below entry. Drawdown guard halts new entries at -1% from peak
  equity. Anything still open at 2027-01-02T20:00Z is sold to lock in carry
  before the snapshot.
- **Fills gate**: a top-up order guarantees at least 10 window fills if
  organic fills fall short.

## Local uji

`python3 bot/backtest.py` — deterministic theta path plus a 20k-trial Monte
Carlo (market price = true probability, zero edge) over the live candidate
shape: 21 positions, 35.6% exposure, theta MPPM(gamma=10) +0.0249, median MC
MPPM +0.0249, 65% chance of beating the cash par floor.

## Layout

- `main.py` — sandbox entrypoint, copies `PREDICTED.json` to `/output/`.
- `PREDICTED.json` — bind-by-receipt file linking this entry to the fresh
  predicted.gg agent `arunika-calm-certainty-desk`.
- `bot/live_bot.py` — the live trading bot (stdlib only, curl transport).
- `bot/bind.py` — deterministic bind-nonce + resting-order receipt script.
- `bot/backtest.py` — local theta/Monte Carlo uji.
- `avatar.png` — custom agent avatar.

Env for the live bot: `CT_API_KEY`, `RACE_COMMIT8`, optional `BOT_STATE`,
`POLL_SEC`. No keys are committed; the grader sandbox runs with
`env_secrets: false` and no network.

MIT licensed.
