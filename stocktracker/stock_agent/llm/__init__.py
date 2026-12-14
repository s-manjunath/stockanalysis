"""The judging model, chosen by ANALYSIS_PROVIDER and ANALYSIS_MODEL in .env.

A provider has `name`, `model`, `missing()`, `estimate(stocks)`, `cost(usage, model)`
and `analyse(system, data, schema) -> (answer, usage)`. To add one (a local model,
say), write it next to claude.py and list it in PROVIDERS.
"""
from __future__ import annotations

import os

from stocktracker.stock_agent.llm.claude import ClaudeProvider

PROVIDERS = {"claude": ClaudeProvider}


def get_provider():
    name = (os.getenv("ANALYSIS_PROVIDER") or "claude").strip().lower()
    if name not in PROVIDERS:
        raise ValueError(f"Unknown ANALYSIS_PROVIDER {name!r}; known: {', '.join(PROVIDERS)}")
    return PROVIDERS[name]((os.getenv("ANALYSIS_MODEL") or "").strip() or None)
