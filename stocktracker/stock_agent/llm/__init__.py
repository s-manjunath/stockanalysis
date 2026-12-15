"""The judging model, chosen by ANALYSIS_PROVIDER and ANALYSIS_MODEL in .env.

"claude_code" (the default) uses the `claude` command on your Claude plan; "claude"
uses the Claude API with a key.

A provider has `name`, `model`, `agreement`, `missing()`, `notice(count, unit, tokens)`,
`cost(usage, model)` and `analyse(system, data, schema) -> (answer, usage)`. To add
one (Ollama, say), write it next to these and list it in PROVIDERS.
"""
from __future__ import annotations

import os

from stocktracker.stock_agent.llm.claude import ClaudeProvider
from stocktracker.stock_agent.llm.claude_code import ClaudeCodeProvider

PROVIDERS = {"claude_code": ClaudeCodeProvider, "claude": ClaudeProvider}


def get_provider():
    name = (os.getenv("ANALYSIS_PROVIDER") or "claude_code").strip().lower()
    if name not in PROVIDERS:
        raise ValueError(f"Unknown ANALYSIS_PROVIDER {name!r}; known: {', '.join(PROVIDERS)}")
    return PROVIDERS[name]((os.getenv("ANALYSIS_MODEL") or "").strip() or None)
