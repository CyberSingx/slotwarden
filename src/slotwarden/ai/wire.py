"""Translate requests and answers to the two formats that providers use.

DeepSeek and OpenAI share the Chat Completions format, with small differences. Anthropic has its
own Messages format.
"""

from __future__ import annotations

import json
from typing import Any, ClassVar, Protocol

from slotwarden.ai.model import (
    AssistantMessage,
    Completion,
    Message,
    Request,
    Stop,
    ToolCall,
    ToolMessage,
    Usage,
    UserMessage,
)
from slotwarden.config import Provider

Json = dict[str, Any]


class Wire(Protocol):
    base_url: str
    path: str

    def headers(self, key: str) -> dict[str, str]: ...

    def body(self, request: Request, model: str, max_tokens: int, effort: str) -> Json: ...

    def parse(self, data: Json) -> Completion:
        """May raise KeyError, TypeError, ValueError or IndexError on an unexpected answer."""
        ...


def _arguments(text: object) -> Json | None:
    try:
        value = json.loads(text) if isinstance(text, str) else text
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


class ChatCompletions:
    path = "/chat/completions"
    _STOPS: ClassVar[dict[str, Stop]] = {
        "stop": Stop.END,
        "tool_calls": Stop.TOOLS,
        "length": Stop.LENGTH,
        "content_filter": Stop.REFUSED,
    }
    # DeepSeek needs reasoning_content back in every later request that offers tools.
    _KEPT = ("role", "content", "reasoning_content", "tool_calls", "refusal")

    def __init__(self, provider: Provider) -> None:
        self.deepseek = provider is Provider.DEEPSEEK
        self.base_url = "https://api.deepseek.com" if self.deepseek else "https://api.openai.com/v1"

    def headers(self, key: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {key}"}

    def _messages(self, message: Message) -> list[Json]:
        if isinstance(message, UserMessage):
            return [{"role": "user", "content": message.text}]
        if isinstance(message, AssistantMessage):
            return [message.raw]
        return [
            {
                "role": "tool",
                "tool_call_id": result.call_id,
                "content": f"Error: {result.content}" if result.failed else result.content,
            }
            for result in message.results
        ]

    def body(self, request: Request, model: str, max_tokens: int, effort: str) -> Json:
        body: Json = {
            "model": model,
            "messages": [
                {"role": "system", "content": request.system},
                *(item for message in request.messages for item in self._messages(message)),
            ],
            "max_tokens" if self.deepseek else "max_completion_tokens": max_tokens,
            "reasoning_effort": effort,
        }
        if self.deepseek:
            body["thinking"] = {"type": "enabled"}
        if request.tools:
            body["tools"] = [
                {
                    "type": "function",
                    "function": {
                        "name": tool.name,
                        "description": tool.description,
                        "parameters": tool.parameters,
                    },
                }
                for tool in request.tools
            ]
        return body

    def parse(self, data: Json) -> Completion:
        choice = data["choices"][0]
        message, counts = choice["message"], data["usage"]
        calls = tuple(
            ToolCall(c["id"], c["function"]["name"], _arguments(c["function"].get("arguments")))
            for c in message.get("tool_calls") or []
        )
        details = counts.get("prompt_tokens_details") or {}
        cached = counts.get("prompt_cache_hit_tokens", details.get("cached_tokens")) or 0
        raw = {key: message[key] for key in self._KEPT if message.get(key) is not None}
        return Completion(
            message=AssistantMessage(
                text=(message.get("content") or "").strip(),
                tool_calls=calls,
                raw={"content": None, **raw, "role": "assistant"},
            ),
            stop=self._STOPS.get(choice["finish_reason"], Stop.INTERRUPTED),
            usage=Usage(
                input_tokens=int(counts["prompt_tokens"]) - int(cached),
                cached_tokens=int(cached),
                output_tokens=int(counts["completion_tokens"]),
            ),
            model=str(data["model"]),
        )


class Messages:
    base_url = "https://api.anthropic.com"
    path = "/v1/messages"
    _STOPS: ClassVar[dict[str, Stop]] = {
        "end_turn": Stop.END,
        "stop_sequence": Stop.END,
        "tool_use": Stop.TOOLS,
        "max_tokens": Stop.LENGTH,
        "refusal": Stop.REFUSED,
    }

    def headers(self, key: str) -> dict[str, str]:
        return {"x-api-key": key, "anthropic-version": "2026-10-21"}

    def _message(self, message: Message) -> Json:
        if isinstance(message, UserMessage):
            return {"role": "user", "content": message.text}
        if isinstance(message, AssistantMessage):
            return message.raw
        return {"role": "user", "content": self._results(message)}

    @staticmethod
    def _results(message: ToolMessage) -> list[Json]:
        return [
            {
                "type": "tool_result",
                "tool_use_id": result.call_id,
                "content": result.content,
                "is_error": result.failed,
            }
            for result in message.results
        ]

    def body(self, request: Request, model: str, max_tokens: int, effort: str) -> Json:
        body: Json = {
            "model": model,
            "max_tokens": max_tokens,
            "system": request.system,
            "messages": [self._message(message) for message in request.messages],
            "output_config": {"effort": effort},
            "cache_control": {"type": "ephemeral"},
        }
        if request.tools:
            body["tools"] = [
                {
                    "name": tool.name,
                    "description": tool.description,
                    "input_schema": tool.parameters,
                }
                for tool in request.tools
            ]
        return body

    def parse(self, data: Json) -> Completion:
        blocks, counts = data["content"], data["usage"]
        return Completion(
            message=AssistantMessage(
                text="\n".join(b["text"] for b in blocks if b["type"] == "text").strip(),
                tool_calls=tuple(
                    ToolCall(b["id"], b["name"], _arguments(b["input"]))
                    for b in blocks
                    if b["type"] == "tool_use"
                ),
                raw={"role": "assistant", "content": blocks},
            ),
            stop=self._STOPS.get(data["stop_reason"], Stop.INTERRUPTED),
            usage=Usage(
                input_tokens=int(counts["input_tokens"]),
                cached_tokens=int(counts.get("cache_read_input_tokens") or 0),
                cache_write_tokens=int(counts.get("cache_creation_input_tokens") or 0),
                output_tokens=int(counts["output_tokens"]),
            ),
            model=str(data["model"]),
        )


def wire_for(provider: Provider) -> Wire:
    return Messages() if provider is Provider.ANTHROPIC else ChatCompletions(provider)
