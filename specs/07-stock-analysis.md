# Stock Analysis

Fundamentals, 50/200-day averages and a rating with reasons, for stocks chosen on the Stock Board.
Code: `stocktracker/stock_agent/`, `ui/stock_analysis.py`, `ui/run_analysis.py`.

## Rules
- A model is called only from the Run button, after its usage warning is confirmed.
  `agent.run` is the only call site. Viewing the board or the page costs nothing.
- Only public company data is sent: no tweet text, no handle names.
- A screening aid, not investment advice.

## Flow (per stock)
| Step | What | Cost |
|---|---|---|
| Collect | 730 days of closes and company figures from Yahoo Finance | free |
| Compute | indicators and the trend rating, by fixed rules | free |
| Judge | one structured call: fundamental rating, reasons, strengths, risks, data gaps | plan usage or API credit |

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

## Verdict banners
Two, at the top of the analysis page: one for fundamentals (the latest stored rating, with its
close date) and one for the price trend.

| Rating | Colour | Text |
|---|---|---|
| Strong | green | Invest |
| Neutral | blue | Neutral |
| Weak | red | Don't invest |
| No rating | grey | Not analysed / Not enough data |

They are screening signals from public data, not investment advice.

## Company figures
Market cap, P/E (trailing, forward), price/book, ROE, ROA, debt/equity, revenue and earnings
growth, profit and operating margin, dividend yield, and up to 5 quarters of revenue and net
profit. Missing values show "n/a" (common for banks).

## Model
| `.env` key | Default | Meaning |
|---|---|---|
| `ANALYSIS_PROVIDER` | `claude_code` | Route: `claude_code` or `claude` |
| `ANALYSIS_MODEL` | empty | Model id or alias; empty uses the route's default |
| `ANTHROPIC_API_KEY` | empty | Only for `claude` |

| Route | How | Charged to | Stored cost |
|---|---|---|---|
| `claude_code` | `claude -p` with a JSON schema; tools, hooks, skills and MCP off | the Claude plan's usage limits | none |
| `claude` | Claude API (default model `claude-opus-5-5`) | API credit | from tokens and list prices |

`claude_code` needs a plan sign-in (`claude auth status`): an API-key sign-in is refused so a run
never bills an API account unnoticed. `ANTHROPIC_*` and `CLAUDE*` variables are not passed to the
command, except `CLAUDE_CONFIG_DIR` and `CLAUDE_CODE_OAUTH_TOKEN`.

**Adding a route** (Ollama next): write a class with `name`, `model`, `agreement`, `missing()`,
`notice()`, `cost()` and `analyse(system, data, schema)` in `stock_agent/llm/`, list it in
`llm.PROVIDERS` and set `ANALYSIS_PROVIDER`.

## Stored
`stock_analysis`: every run, with the figures sent, the answer, model, tokens and cost. The latest
per stock is shown.

## Not included
Browsing or news, other tool use by the model, price targets, and ratings on the board itself.
