# Stock Analysis

Fundamentals, 50/200-day averages and a rating with reasons, for stocks chosen on the Stock Board.
Code: `stocktracker/stock_agent/`, `ui/stock_analysis.py`, `ui/run_analysis.py`.

## Rules
- A paid model is called only from the Run button, after its cost warning is confirmed.
  `agent.run` is the only call site. Viewing the board or the page costs nothing.
- Only public company data is sent: no tweet text, no handle names.
- A screening aid, not investment advice.

## Flow (per stock)
| Step | What | Cost |
|---|---|---|
| Collect | 730 days of closes and company figures from Yahoo Finance | free |
| Compute | indicators and the trend rating, by fixed rules | free |
| Judge | one structured call: fundamental rating, reasons, strengths, risks, data gaps | paid |

No figures from Yahoo means no call. A stock already analysed for the latest close is shown again
for free, unless "Analyse again" is ticked. At most 10 stocks per run.

## Indicators
Price against the 50 and 200 DMA, the latest golden or death cross, the 200 DMA's change over 21
sessions, distance from the 52-week high and low, RSI(14).

| Trend rating | Rule |
|---|---|
| Strong | price > 50 DMA > 200 DMA, and the 200 DMA rising |
| Weak | price < 200 DMA and 50 DMA < 200 DMA |
| Neutral | anything else |
| Not enough data | under 200 closes |

## Company figures
Market cap, P/E (trailing, forward), price/book, ROE, ROA, debt/equity, revenue and earnings
growth, profit and operating margin, dividend yield, and up to 5 quarters of revenue and net
profit. Missing values show "n/a" (common for banks).

## Model
| `.env` key | Default | Meaning |
|---|---|---|
| `ANTHROPIC_API_KEY` | empty | Empty disables the paid step |
| `ANALYSIS_PROVIDER` | `claude` | Which provider in `stock_agent/llm/` |
| `ANALYSIS_MODEL` | `claude-opus-5-5` | Model id |

The warning's estimate is rough (1.5k-2.5k input, 0.7k-3k output tokens per stock). The stored cost
is computed from the tokens used and the list prices in `llm/claude.py`.

**Adding a model** (local or another service): write a class with `name`, `model`, `missing()`,
`estimate()`, `cost()` and `analyse(system, data, schema)` next to `claude.py`, list it in
`llm.PROVIDERS` and set `ANALYSIS_PROVIDER`.

## Stored
`stock_analysis`: every run, with the figures sent, the answer, model, tokens and cost. The latest
per stock is shown.

## Not included
Browsing or news, other tool use by the model, price targets, and ratings on the board itself.
