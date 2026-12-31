"""What the rest of SlotWarden knows about a language model, whoever provides it."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, auto
from typing import Any, Protocol


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]
    """JSON schema of an object."""


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any] | None
    """None if the model did not write a JSON object."""


@dataclass(frozen=True)
class UserMessage:
    text: str


@dataclass(frozen=True)
class AssistantMessage:
    text: str
    tool_calls: tuple[ToolCall, ...] = ()
    raw: dict[str, Any] = field(default_factory=dict)
    """The message as the provider sent it. It goes back unchanged, because providers reject a
    conversation in which the reasoning of earlier turns is missing or edited."""


@dataclass(frozen=True)
class ToolResult:
    call_id: str
    content: str
    failed: bool = False


@dataclass(frozen=True)
class ToolMessage:
    results: tuple[ToolResult, ...]


Message = UserMessage | AssistantMessage | ToolMessage


@dataclass(frozen=True)
class Request:
    system: str
    messages: tuple[Message, ...]
    tools: tuple[ToolSpec, ...] = ()


class Stop(Enum):
    END = auto()
    TOOLS = auto()
    LENGTH = auto()
    """Cut off, so the text and the tool calls may be incomplete."""
    REFUSED = auto()
    INTERRUPTED = auto()
    """The provider gave up. Asking again can help."""


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    """Without the two cache counts below."""
    cached_tokens: int = 0
    cache_write_tokens: int = 0
    output_tokens: int = 0
    """Includes the tokens spent on reasoning."""

    @property
    def prompt_tokens(self) -> int:
        return self.input_tokens + self.cached_tokens + self.cache_write_tokens

    def __add__(self, other: Usage) -> Usage:
        return Usage(
            self.input_tokens + other.input_tokens,
            self.cached_tokens + other.cached_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
            self.output_tokens + other.output_tokens,
        )


@dataclass(frozen=True)
class Completion:
    message: AssistantMessage
    stop: Stop
    usage: Usage
    model: str
    """The model that answered, as reported by the provider."""


class Model(Protocol):
    def complete(self, request: Request) -> Completion:
        """Answer one request, or raise ``ModelError``."""
        ...
