# Third-party code

## Market Lab

- Source: https://github.com/heysanjeevv/market-lab
- Licence: MIT, Copyright (c) 2026 Market Lab contributors. Full text below and in
  `firebase/next/ml/LICENSE-market-lab.txt`, which is published next to the pages that use it.

| Here | From Market Lab | Changes |
|---|---|---|
| `quant/smc.py` | `sm/structure.py`, `sm/smc.py`, `sm/feed.py` (`_read`) | One module; only what the read needs; stable sort of swing pivots. Output checked identical to the original on real bars. |
| `firebase/next/ml/mlsmc.js` | the same, ported to JavaScript | New code following the same algorithms; `tests/test_smc.py` holds it to the Python version. |
| `firebase/next/ml/smart.html` | `web/smart.html` | Data from `mlapi.js` instead of a local server; header links to Nifty Desk; charts open on 5-minute candles; replay button hidden (now shown, driven by `/replay`); research note under the chart reads `/research` (Yahoo Finance labels, return on equity in place of NSE delivery); note and footer updated; index label width held. |
| `research/swing_lab.py` | `lab/swing.py`, `lab/features.py` (ema, rma, shift, supertrend) | Run on continuous stock futures, not cash bars; shorts by running each rule on inverted prices; our futures charges; in/out-of-sample report with 90% intervals. Rules, exits and features unchanged. |
| `research/industries.py` | `lab/industries.py` | Unchanged. |
| `research/nse_classification.json` | `data/classification.json` | Only NSE's macro/sector/industry/basic-industry labels for the F&O stocks; UJJIVANSFB added by hand. |
| `research/research_note.py` | `lab/research.py` (`build`) | Company figures from Yahoo instead of NSE filings (NSE refuses our requests); scores, weights, SWOT and summary sentences kept. |

```
MIT License

Copyright (c) 2026 Market Lab contributors

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation
the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and
to permit persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of
the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```
