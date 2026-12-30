# The 51-strategy book on our own data, 14 December 2026

Research. What was installed from it is in the last section.

## How it was tested

- **Options and intraday index rules:** 67 NIFTY sessions, 2026-08-31 to 2026-12-11, one lot of 65. Every fill is one minute after the signal, at the recorded ask (buy) or bid (sell), less real per-order charges. Three sessions with poor quote coverage were left out.
- **Stress column:** half a point worse on every leg, each way.
- **Capped:** short options with a wing bought 300 points out. **Naked:** the book's version.
- **Daily rules:** 218 stock futures, entries 2025-05-02 to 2026-12-09, 0.131% a round trip plus rolls. A random-entry control lost 0.3% to 0.7% a trade.
- **Not tested:** 3.3 Elliott Wave, 3.5 Renko, 3.7 Gann Fan (no fixed rule to code), 5.6 Martingale (breaks the risk cap), 7.5 Repo rate (no rate-change history here).
- **Judgement calls:** where the book is vague, the choice is written beside the rule in research/strategies51_options.py and strategies51_daily.py.

## Intraday and option rules, Rs per lot after charges

First part is before 2026-11-03; second part is from that date.

| Rule | Days traded | Net | First part | Second part | Stress | Won % | Profit factor | Max drawdown | t |
|---|--:|--:|--:|--:|--:|--:|--:|--:|--:|
| OR Opening-range continuation (ours, frozen in Oct) | 67 | 71,599 | 48,449 | 23,150 | 67,801 | 46 | 1.94 | 13,215 | 1.89 |
| 6.6 Momentum option buying | 67 | 52,614 | 40,904 | 11,710 | 43,644 | 45 | 1.4 | 25,691 | 1.11 |
| 6.10 BTST ITM call buying | 65 | 41,237 | -10,141 | 51,378 | 39,419 | 20 | 1.68 | 29,000 | 0.97 |
| 2.2 Supertrend + pivots | 38 | 40,853 | 9,484 | 31,369 | 37,800 | 47 | 1.95 | 12,093 | 1.55 |
| 3.6 Donchian pullback | 65 | 29,796 | 15,173 | 14,624 | 22,587 | 48 | 1.26 | 27,912 | 0.77 |
| 5.1 SAR + RSI + Heikin Ashi | 67 | 25,158 | -18,284 | 43,442 | 18,013 | 51 | 1.23 | 27,101 | 0.63 |
| 5.5 5 EMA first hour | 66 | 21,137 | 11,407 | 9,730 | 13,863 | 39 | 1.27 | 20,077 | 0.75 |
| 6.7 naked Expiry decay strangle | 14 | 20,362 | 14,510 | 5,852 | 18,742 | 57 | 2.42 | 6,042 | 1.21 |
| 6.13 Swing ATM straddle buying | 14 | 18,406 | -385 | 18,791 | 16,587 | 21 | 1.25 | 42,358 | 0.25 |
| 7.7 Two-legged pullback | 49 | 17,986 | 1,183 | 16,803 | 14,024 | 55 | 1.43 | 10,636 | 0.94 |
| 2.6 Double RSI | 40 | 14,916 | 17,667 | -2,750 | 11,019 | 40 | 1.3 | 12,007 | 0.59 |
| 3.2 Smart Money order blocks | 51 | 13,211 | 13,564 | -353 | 9,314 | 47 | 1.33 | 17,627 | 0.76 |
| 1.3 MACD + Fibonacci | 11 | 11,184 | 739 | 10,445 | 10,469 | 64 | 2.34 | 3,454 | 0.99 |
| 2.5 Pivot pullback | 40 | 10,928 | 11,542 | -614 | 6,966 | 40 | 1.32 | 10,906 | 0.67 |
| 3.1 Dow Theory breaks | 40 | 8,791 | -10,833 | 19,624 | 5,998 | 42 | 1.17 | 24,750 | 0.38 |
| 7.1 9/21 EMA + range break | 38 | 5,510 | 25,871 | -20,361 | 2,003 | 45 | 1.09 | 40,795 | 0.21 |
| 2.7 CPR trend / range day | 47 | 4,533 | 8,092 | -3,559 | -793 | 38 | 1.08 | 26,328 | 0.21 |
| 6.7 capped Expiry decay strangle | 14 | 4,031 | 6,761 | -2,730 | 443 | 50 | 1.28 | 7,027 | 0.36 |
| 5.3 RSI + VWAP scalp | 22 | 6 | 5,782 | -5,776 | -1,813 | 36 | 1.0 | 6,314 | 0.0 |
| 2.4 RSI + volume oscillator | 7 | -1,553 | 3,856 | -5,409 | -2,007 | 29 | 0.84 | 5,409 | -0.17 |
| 1.2 Williams %R pullback | 25 | -2,259 | -2,537 | 277 | -3,948 | 40 | 0.93 | 12,441 | -0.15 |
| 6.11 naked 3:00 PM decay selling | 65 | -3,348 | 2,726 | -6,074 | -12,958 | 48 | 0.92 | 9,639 | -0.27 |
| 1.1 Bollinger gap-to-band | 5 | -3,618 | 894 | -4,512 | -3,943 | 40 | 0.61 | 8,035 | -0.42 |
| 5.2 RSI divergence + Bollinger | 62 | -3,961 | -5,639 | 1,678 | -11,366 | 42 | 0.89 | 11,211 | -0.35 |
| 5.4 1-minute consolidation | 67 | -6,444 | 3,555 | -9,999 | -15,148 | 42 | 0.83 | 10,763 | -0.55 |
| 1.6 Bollinger squeeze breakout | 14 | -7,263 | -4,205 | -3,058 | -8,172 | 50 | 0.67 | 13,325 | -0.58 |
| 6.3 Option buying from highest OI | 62 | -7,730 | -2,027 | -5,704 | -11,715 | 37 | 0.71 | 8,322 | -0.92 |
| 6.9 naked Theta decay straddle (ATM) | 67 | -8,556 | -17,345 | 8,790 | -35,958 | 54 | 0.85 | 27,313 | -0.53 |
| 3.4 Fractals + 50 SMA | 66 | -8,904 | 2,352 | -11,256 | -15,789 | 42 | 0.93 | 30,404 | -0.25 |
| 2.3 VWAP 2-SD reversion | 49 | -10,595 | -3,599 | -6,996 | -16,181 | 31 | 0.66 | 12,124 | -1.12 |
| 7.3 Pin bar in a range | 38 | -11,358 | -336 | -11,022 | -14,216 | 32 | 0.79 | 22,737 | -0.56 |
| 6.11 capped 3:00 PM decay selling | 65 | -14,037 | -5,540 | -8,497 | -34,703 | 37 | 0.65 | 15,409 | -1.3 |
| 6.1 VIX-based weekly calendar | 14 | -17,995 | -10,935 | -7,060 | -21,632 | 29 | 0.26 | 20,567 | -1.95 |
| 6.8 naked Combined stop strangle | 67 | -18,000 | -14,943 | -3,058 | -29,198 | 54 | 0.78 | 26,542 | -0.89 |
| 6.9b naked Theta decay (Rs 125) | 67 | -22,610 | -22,000 | -611 | -38,296 | 49 | 0.68 | 35,234 | -1.22 |
| 6.12 naked Momentum selling | 67 | -23,424 | 12,373 | -35,797 | -23,666 | 48 | 0.74 | 50,350 | -1.01 |
| 6.5 naked Straddle premium vs VWAP | 60 | -24,163 | -15,935 | -8,228 | -37,673 | 45 | 0.58 | 28,049 | -1.53 |
| 6.12 capped Momentum selling | 67 | -26,146 | 4,910 | -31,055 | -34,619 | 43 | 0.63 | 43,577 | -1.6 |
| 6.8 capped Combined stop strangle | 67 | -29,743 | -17,771 | -11,972 | -48,372 | 52 | 0.51 | 31,370 | -2.18 |
| 6.9 capped Theta decay straddle (ATM) | 67 | -31,833 | -23,123 | -8,710 | -71,220 | 36 | 0.27 | 31,833 | -3.58 |
| 6.4 naked Supertrend option selling | 67 | -36,294 | -35,890 | -404 | -51,168 | 49 | 0.76 | 51,428 | -0.83 |
| 6.9b capped Theta decay (Rs 125) | 67 | -38,511 | -27,092 | -11,420 | -70,166 | 40 | 0.33 | 38,511 | -3.06 |
| 6.5 capped Straddle premium vs VWAP | 60 | -41,217 | -20,897 | -20,320 | -68,101 | 20 | 0.23 | 41,882 | -3.52 |
| 2.1 200 MA + Fibonacci | 58 | -43,233 | -22,321 | -20,912 | -49,858 | 33 | 0.48 | 47,236 | -2.21 |
| 6.4 capped Supertrend option selling | 67 | -54,798 | -39,444 | -15,354 | -84,345 | 48 | 0.56 | 60,150 | -1.67 |
| 6.2 naked Multi-time option selling | 67 | -63,356 | -19,721 | -43,635 | -101,948 | 45 | 0.58 | 66,217 | -1.88 |
| 6.2 capped Multi-time option selling | 67 | -106,608 | -42,498 | -64,110 | -179,418 | 42 | 0.29 | 106,608 | -4.07 |

No rule stands clear of luck: with this many rules on the same days, the best would reach t = 1.98 half the time with no edge at all, and the best here is 1.89.

## Daily rules, average % per trade after charges

| Rule | Trades | Average | First part | Second part | Won % | t (months) |
|---|--:|--:|--:|--:|--:|--:|
| 4.4 long M and W on RSI | 354 | -0.09 | -0.63 | 0.54 | 21 | -0.74 |
| 7.4 long Retest of breakout | 133 | -0.35 | -0.16 | -1.05 | 23 | -1.93 |
| 1.6 short Bollinger squeeze (daily) | 637 | -0.57 | -0.71 | -0.38 | 34 | -1.01 |
| 1.7 long Ichimoku cloud | 912 | -0.6 | -0.61 | -0.59 | 24 | -2.83 |
| 4.1 short Pivots, positional | 1135 | -0.6 | -0.41 | -0.83 | 35 | -0.82 |
| 4.3 long Relative strength | 727 | -0.6 | -0.72 | -0.4 | 28 | -1.6 |
| 4.2 long Supertrend + RSI 60/40 | 1042 | -0.65 | -0.78 | -0.46 | 34 | -1.91 |
| 7.2 long Rally-base-breakout | 20 | -0.75 | -1.8 | 1.2 | 40 | -1.35 |
| 1.5 long Institutional gap zones | 272 | -0.76 | -1.71 | 0.2 | 23 | -1.45 |
| 4.1 long Pivots, positional | 1099 | -0.78 | -0.68 | -0.95 | 29 | -1.16 |
| 4.4 short M and W on RSI | 276 | -0.8 | -0.85 | -0.75 | 24 | -2.32 |
| 1.7 short Ichimoku cloud | 878 | -0.84 | -1.06 | -0.49 | 22 | -3.28 |
| 1.6 long Bollinger squeeze (daily) | 522 | -0.92 | -1.01 | -0.77 | 30 | -2.22 |
| 4.2 short Supertrend + RSI 60/40 | 984 | -1.27 | -1.5 | -0.92 | 35 | -2.42 |
| 1.4 long Triangle breakout | 36 | -1.4 | -2.24 | 0.1 | 31 | 0.16 |
| 1.5 short Institutional gap zones | 176 | -1.67 | -2.77 | -0.6 | 23 | -1.52 |
| 7.6 long Volatility contraction | 31 | -2.31 | -2.29 | -2.38 | 29 | -2.09 |

## The paper book overcharges itself

tracking/paper_book.py multiplies the catalogue's one-lot cost by the number of lots, so the Rs 20 brokerage is billed per lot and not per order, and it adds 1 point of slippage per leg per side.

| Book | Trades | Gross | Costs booked | Net booked |
|---|--:|--:|--:|--:|
| Intraday | 42 | 31,813 | 114,906 | -83,093 |
| Hold | 15 | 33,714 | 33,842 | -128 |

NIFTY trades re-priced at recorded bid/ask with real charges: intraday 21 trades, +14,965 (booked -43,695); hold 11 trades, -6,944 (booked -31,380). BANKNIFTY was not re-priced: its intraday gross of 4,061 is already below its estimated real charges of 18,006.

## Opening-range continuation (confirmation_long_forward_v1)

Rules frozen in October, so results from 27 October are out of sample. The server's forward log shows +24,213 a lot over 31 eligible sessions to 11 December (+20,316 with slippage and delay). This replay gives +23,443 over 32. Without its best three days that is -12,190, so it depends on a few big moves.

## Strategies found online, replayed on our quotes

Code: research/web_strategies.py. One lot (NIFTY 65, BANKNIFTY 30), same 67 sessions, fills and charges. The two YouTube methods are our fixed-rule reading of discretionary trading. Not testable: P R Sundar's put calendar (the January leg was not recorded) and the cheap-option channel (its levels are chosen by hand).

| Rule | Days | Net | First part | Second part | Stress | Won % | Max drawdown | 9 / 10 / 11 Dec |
|---|--:|--:|--:|--:|--:|--:|--:|---|
| NIFTY Straddle, stop to cost | 67 | 26,083 | 26,329 | -246 | 15,906 | 58 | 23,023 | -3,487 / -2,774 / 3,370 |
| NIFTY Stacking straddle (expiry) | 14 | 8,952 | 10,187 | -1,235 | 4,390 | 57 | 11,053 | 0 / 0 / 0 |
| NIFTY First 5-min breakout | 67 | 2,384 | 4,521 | -2,136 | -1,968 | 42 | 17,948 | -1,046 / -334 / -1,229 |
| NIFTY OI pin fade (expiry) | 8 | -1,924 | -909 | -1,015 | -2,444 | 38 | 5,835 | 0 / 0 / 0 |
| NIFTY Trailing-stop straddle | 67 | -2,224 | 6,782 | -9,006 | -4,740 | 54 | 15,272 | -1,689 / 1,140 / 3,092 |
| BANK Straddle, Rs 3,000 stop | 67 | -2,507 | 12,883 | -15,390 | -5,411 | 61 | 21,949 | 1,023 / -256 / -719 |
| BANK Trailing-stop straddle | 67 | -4,335 | -15,350 | 11,015 | -12,889 | 58 | 23,304 | 880 / 295 / 3,119 |
| NIFTY 20 EMA break | 62 | -22,510 | -2,060 | -20,450 | -30,305 | 26 | 32,096 | -1,274 / -1,476 / -799 |
| NIFTY Trend + retrace | 58 | -25,649 | -15,344 | -10,305 | -31,560 | 36 | 26,816 | -1,012 / -1,803 / 1,167 |
| NIFTY Straddle, Rs 3,000 stop | 67 | -39,678 | -29,151 | -10,527 | -44,011 | 48 | 43,113 | 1,065 / -3,018 / -3,981 |
| NIFTY Straddle, no stop | 67 | -60,647 | -41,067 | -19,579 | -69,350 | 54 | 79,660 | 1,065 / -1,903 / -3,701 |
| BANK Straddle, no stop | 67 | -66,112 | 25,523 | -91,634 | -70,129 | 63 | 98,521 | 1,023 / -256 / -719 |
| BANK Strangle, 500 out | 67 | -67,288 | 15,270 | -82,558 | -71,305 | 64 | 90,273 | 1,045 / -124 / -635 |

BANKNIFTY's unstopped straddle lost 63,984 of its 66,112 on two days, 20 and 23 November, when the index moved about 1,900 and 2,650 points.

## What was installed

- **Scoring:** the 40 option rules run every trading day at 16:45 IST (options-strategies.timer); the 11 daily stock rules run with the Swing Lab at 22:00. Old days are never rewritten. New sessions count from 14 December.
- **Intraday paper trade, from 15 December:** tracking/opening_range.py on NIFTY only, half a percent of the paper book at risk at the stop. Stepping the live code through the 67 recorded sessions gave 63,961 a lot against 71,598 in the research, with the same sign on 66 days. The index agents no longer day-trade spreads; the hold book is unchanged.
- **Costs:** measured half-spread plus one order per leg. Earlier trades were re-priced at recorded quotes with tools/restate_paper_costs.py; the first figures stay on each trade. To 11 December: intraday -83,093 became -20,936, hold -128 became 23,544.
- **Promotion is not automatic.** A rule is marked "Ready to review" after 20 new sessions in profit, if it is also ahead overall without its three best days.
