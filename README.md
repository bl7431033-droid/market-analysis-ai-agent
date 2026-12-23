# Market Analysis AI Agent

A Python agent that writes two kinds of US stock market reports:

- **Daily pre-market outlook**: bullish, bearish, or neutral, with a confidence level, evidence, overnight news, and the day's events.
- **Weekly event report**: the coming week's earnings, FOMC meetings, economic releases, options expiration, and market holidays.

Reports are generated in Chinese by design. See an [English translation of a real report](docs/sample-report-en.md) or the [original](reports/daily/2026-11-16.md).

> For reference only. Not investment advice.

## How it works

```mermaid
flowchart TD
    A[main.py daily / weekly] --> B[Collect data<br/>Yahoo Finance, Finnhub, Federal Reserve, NYSE calendar]
    B --> C[LLM call 1: research<br/>web search, cited notes]
    C --> D[LLM call 2: structure<br/>JSON matching a fixed schema]
    B --> D
    D --> E[Validate sources and timestamps]
    B --> E
    C -- URLs returned by search --> E
    E --> F[Markdown report]
```

The pipeline is fixed. The model acts on its own only in the research step, where it decides what to search for.

## Design choices

- **Two LLM calls instead of one.** Research has web search enabled. Structuring has no tools and must return JSON that matches a schema.
- **Interchangeable backends.** The OpenAI and Claude classes both provide `research()` and `structure()`, so the report code does not depend on the provider.
- **Source validation in code.** An item is dropped if it links to a URL that did not come from the data APIs or web search. News items also need a valid timestamp, and daily news must fall after the previous market close.
- **Price tables bypass the LLM.** They are rendered directly from the market data.

## Setup

Developed with Python 3.11. You need an OpenAI (or Anthropic) API key and a Finnhub API key.

```bash
pip install -r requirements.txt
cp .env.example .env    # then add your API keys
```

To switch provider, set `llm.provider` in `config.yaml` to `openai` or `anthropic`. The watchlist and model names are in the same file.

## Usage

```bash
python main.py daily                     # today's outlook (skips non-trading days)
python main.py weekly                    # next week's events (this week's if run on a Monday)
python main.py daily --date 2026-11-16   # a specific date
python main.py daily --no-llm            # market data only, no LLM calls
```

Reports are saved to `reports/daily/` and `reports/weekly/`. LLM calls cost money.

With `--date`, prices are still the latest available, not historical prices for that date.

To schedule both reports with Windows Task Scheduler:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\register_tasks.ps1
```

## Project structure

| Path | Purpose |
|---|---|
| `main.py` | Command-line entry point |
| `config.yaml` | Watchlist, LLM provider, and models |
| `market_agent/daily.py`, `weekly.py` | Data collection, prompts, schema, and layout for each report |
| `market_agent/data/` | Prices, news, earnings, and macro calendar |
| `market_agent/llm.py` | Provider selection and Claude backend |
| `market_agent/llm_openai.py` | OpenAI backend |
| `market_agent/render.py` | Source and time validation, formatting helpers |
| `market_agent/prompts/rules.md` | System prompt with sourcing and accuracy rules |

## Limitations

- Validation confirms that a link was actually retrieved, not that the article supports the claim.
- Items without a link are accepted if they name a known data source, such as Yahoo Finance.
- Outlook accuracy has not been measured.
- If an LLM call fails, no report is written, even though the market data is already available.
- There is no automated test suite yet.
