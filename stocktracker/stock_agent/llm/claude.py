"""Claude through the API with a key. A call here spends paid API credit."""
from __future__ import annotations

import json
import os

DEFAULT_MODEL = "claude-opus-5-5"
MAX_TOKENS = 16000  # includes the model's thinking
FALLBACK_BETA = "server-side-fallback-2026-07-01"

# USD per million tokens: (input, output)
PRICES = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-opus-4-8": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-fable-5-2": (8.0, 40.0),
}
HAS_FALLBACK = ("claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5", "claude-fable-5-2")
TYPICAL_TOKENS = ((1500, 700), (2500, 3000))  # (input, output) per stock: low, high


class ClaudeProvider:
    name = "claude"
    agreement = "I understand this uses paid API credit"

    def __init__(self, model: str | None = None, client=None):
        self.model = model or DEFAULT_MODEL
        self._client = client

    def missing(self) -> str | None:
        """Why a run is impossible, or None."""
        if self._client:
            return None
        try:
            import anthropic  # noqa: F401
        except ImportError:
            return "The anthropic package is not installed: run `python -m pip install anthropic`."
        if not (os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")):
            return "`ANTHROPIC_API_KEY` is not set. Add it to `.env`, then restart the app."
        return None

    def cost(self, usage: dict, model: str | None = None) -> float | None:
        price = PRICES.get(model or self.model) or PRICES.get(self.model)
        if not price:
            return None
        return (usage["input_tokens"] * price[0] + usage["output_tokens"] * price[1]) / 1e6

    def notice(self, count: int, unit: str = "stock", tokens: tuple | None = None) -> str:
        """`tokens`: typical (input, output) per item, low and high."""
        cost = "an amount this app cannot estimate for this model"
        if self.model in PRICES:
            low, high = (self.cost({"input_tokens": i, "output_tokens": o}) * count
                         for i, o in tokens or TYPICAL_TOKENS)
            cost = f"about ${low:.2f} to ${high:.2f}"
        return (f"This uses paid API credit: {count} {unit}(s) with `{self.model}`, {cost}. "
                "The estimate is rough; your provider's bill is what counts.")

    def analyse(self, system: str, data: dict, schema: dict) -> tuple[dict, dict]:
        """(answer matching `schema`, {input_tokens, output_tokens, model})."""
        client = self._client
        if client is None:
            import anthropic
            client = anthropic.Anthropic()
        extra = ({"betas": [FALLBACK_BETA], "fallbacks": "default"}
                 if self.model in HAS_FALLBACK else {})
        response = client.beta.messages.create(
            model=self.model, max_tokens=MAX_TOKENS, system=system,
            messages=[{"role": "user", "content": json.dumps(data, ensure_ascii=False)}],
            output_config={"effort": "medium",
                           "format": {"type": "json_schema", "schema": schema}},
            **extra)
        if response.stop_reason == "refusal":
            raise RuntimeError("The model declined to analyse this stock.")
        if response.stop_reason == "max_tokens":
            raise RuntimeError("The model's answer was cut off.")
        text = next((b.text for b in response.content if b.type == "text"), "")
        usage = {"input_tokens": response.usage.input_tokens,
                 "output_tokens": response.usage.output_tokens, "model": response.model}
        return json.loads(text), usage
