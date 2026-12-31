"""Prices and the spending limit.

The limit is enforced before each call, against the most that the call can cost.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from slotwarden.ai.model import Usage
from slotwarden.config import Ai, Prices, Provider
from slotwarden.errors import BudgetError, ConfigError

PRICES_CHECKED = "2026-12-30"
DEFAULT_MODELS = {
    Provider.DEEPSEEK: "deepseek-flash",
    Provider.ANTHROPIC: "claude-opus-5-6",
}
# DeepSeek charges half of this outside its peak hours. The peak price keeps the limit safe.
_PRICES = {
    (Provider.DEEPSEEK, "deepseek-v4-pro"): Prices(input=1.32, cached_input=0.044, output=3.96),
    (Provider.DEEPSEEK, "deepseek-flash"): Prices(input=0.30, cached_input=0.006, output=1.20),
    (Provider.ANTHROPIC, "claude-opus-5-6"): Prices(
        input=4.0, cached_input=0.20, output=20.0, cache_write=5.0
    ),
    (Provider.ANTHROPIC, "claude-sonnet-5-6"): Prices(
        input=2.0, cached_input=0.10, output=10.0, cache_write=2.5
    ),
}
_MILLION = 1_000_000
_SMALLEST_ANSWER = 1024


def model_name(config: Ai) -> str:
    name = config.model or DEFAULT_MODELS.get(config.provider)
    if name is None:
        raise ConfigError(f"ai.model must be set for {config.provider.value}")
    return name


def prices_for(config: Ai) -> Prices:
    name = model_name(config)
    # Known prices only hold for the provider's own address.
    known = None if config.base_url else _PRICES.get((config.provider, name))
    prices = config.prices or known
    if prices is None:
        raise ConfigError(
            f"the prices of {name} are not known, so the spending limit cannot be enforced; "
            "set ai.prices in the configuration file"
        )
    return prices


def cost(prices: Prices, usage: Usage) -> float:
    write = prices.input if prices.cache_write is None else prices.cache_write
    return (
        usage.input_tokens * prices.input
        + usage.cached_tokens * prices.cached_input
        + usage.cache_write_tokens * write
        + usage.output_tokens * prices.output
    ) / _MILLION


@dataclass
class Budget:
    limit: float
    prices: Prices
    spent: float = 0.0
    """Upper estimate: a call whose real price is unknown counts with the most it can cost."""
    calls: int = 0
    usage: Usage = field(default_factory=Usage)

    def _input_cost(self, tokens: int) -> float:
        dearest = max(self.prices.input, self.prices.cache_write or 0, self.prices.cached_input)
        return tokens * dearest / _MILLION

    def allowed_output(self, input_tokens: int, wanted: int) -> int:
        """How long the answer may be, or ``BudgetError`` if the call is not affordable."""
        left = self.limit - self.spent - self._input_cost(input_tokens)
        affordable = int(left * _MILLION / self.prices.output) if left > 0 else 0
        if affordable < min(wanted, _SMALLEST_ANSWER):
            raise BudgetError(
                f"stopped at the spending limit: {self.spent:.4f} of {self.limit:.2f} USD used, "
                "and the next call could exceed it"
            )
        return min(wanted, affordable)

    def charge(self, usage: Usage) -> None:
        self.calls += 1
        self.usage += usage
        self.spent += cost(self.prices, usage)

    def charge_unknown(self, input_tokens: int, output_tokens: int) -> None:
        """For a call that may have been billed, although no usage was reported."""
        self.calls += 1
        self.spent += self._input_cost(input_tokens)
        self.spent += output_tokens * self.prices.output / _MILLION
