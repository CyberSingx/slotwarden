"""Call a provider over HTTPS, with retries, a time limit and a spending limit."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from typing import Any

import httpx
from pydantic import SecretStr

from slotwarden.ai.keys import KEY_NAMES
from slotwarden.ai.model import Completion, Request, Stop
from slotwarden.ai.pricing import Budget, model_name, prices_for
from slotwarden.ai.wire import wire_for
from slotwarden.config import Ai
from slotwarden.errors import ModelError

ATTEMPTS = 4
MAX_ANSWER_BYTES = 32 * 1024**2
MAX_WAIT = 60.0
# Providers add a few instructions of their own to a request that offers tools.
_HIDDEN_TOKENS = 2000
_RETRY = {408, 429, 500, 502, 503, 529}
# The provider was working on the request when it gave up, so it may charge for it.
_MAYBE_BILLED = {408, 504}


class _Failure(Exception):
    def __init__(self, reason: str, retry: bool, billed: bool, wait: float | None = None) -> None:
        super().__init__(reason)
        self.retry = retry
        self.billed = billed
        self.wait = wait


class HttpModel:
    def __init__(
        self,
        config: Ai,
        key: SecretStr,
        transport: httpx.BaseTransport | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.config = config
        self.name = model_name(config)
        self.budget = Budget(config.budget_usd, prices_for(config))
        self._wire = wire_for(config.provider)
        self.url = (config.base_url or self._wire.base_url) + self._wire.path
        self._key = key
        self._sleep = sleep
        self._clock = clock
        # Redirects stay off, because they could carry the key and the code to another host.
        self._http = httpx.Client(
            transport=transport,
            timeout=httpx.Timeout(config.timeout_seconds, connect=30),
            follow_redirects=False,
        )
        self._last: tuple[Request, int, int] | None = None

    def close(self) -> None:
        self._http.close()

    def complete(self, request: Request) -> Completion:
        for attempt in range(1, ATTEMPTS + 1):
            limit, size, payload = self._prepare(request)
            try:
                completion = self._call(payload)
            except _Failure as failure:
                if failure.billed:
                    self.budget.charge_unknown(limit, size)
                if not failure.retry or attempt == ATTEMPTS:
                    raise ModelError(self._clean(str(failure))) from None
                self._sleep(failure.wait or 2.0 ** (attempt - 1))
                continue
            self.budget.charge(completion.usage)
            if completion.stop is not Stop.INTERRUPTED:
                tokens = completion.usage.prompt_tokens + completion.usage.output_tokens
                self._last = (request, len(payload), tokens)
                return completion
            if attempt < ATTEMPTS:
                self._sleep(2.0 ** (attempt - 1))
        raise ModelError(f"{self.name} kept breaking off its answer")

    def _payload(self, request: Request, max_tokens: int) -> bytes:
        body = self._wire.body(request, self.name, max_tokens, self.config.effort)
        return json.dumps(body, ensure_ascii=False).encode("utf-8", "replace")

    def _prepare(self, request: Request) -> tuple[int, int, bytes]:
        """Most input tokens, most output tokens, and the request itself."""
        wanted = self.config.max_output_tokens
        length = len(self._payload(request, wanted))
        limit = self._input_limit(request, length)
        size = self.budget.allowed_output(limit, wanted)
        return limit, size, self._payload(request, size)

    def _input_limit(self, request: Request, length: int) -> int:
        """A token is at least one byte, so the length in bytes is a safe upper limit.

        If the request continues the previous one, the provider's own count is used for the part
        that it has already seen.
        """
        if self._last is not None:
            before, seen_length, seen_tokens = self._last
            continues = (
                request.system == before.system
                and request.tools == before.tools
                and request.messages[: len(before.messages)] == before.messages
            )
            if continues:
                return seen_tokens + max(0, length - seen_length) + _HIDDEN_TOKENS
        return length + _HIDDEN_TOKENS

    def _call(self, payload: bytes) -> Completion:
        status, headers, body = self._post(payload)
        if status != 200:
            raise self._http_failure(status, headers, body)
        try:
            data = json.loads(body)
            return self._wire.parse(data)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
            reason = f"unexpected answer from {self.config.provider.value} ({type(exc).__name__})"
            raise _Failure(reason, retry=True, billed=True) from None

    def _post(self, payload: bytes) -> tuple[int, httpx.Headers, bytes]:
        provider = self.config.provider.value
        deadline = self._clock() + self.config.timeout_seconds
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "slotwarden",
            **self._wire.headers(self._key.get_secret_value()),
        }
        body = bytearray()
        try:
            with self._http.stream("POST", self.url, content=payload, headers=headers) as response:
                # DeepSeek sends blank lines while it works, so a read timeout is not enough.
                for chunk in response.iter_bytes():
                    body += chunk
                    if self._clock() > deadline:
                        raise httpx.ReadTimeout("too slow")
                    if len(body) > MAX_ANSWER_BYTES:
                        raise _Failure(f"the answer of {provider} is too long", False, True)
                return response.status_code, response.headers, bytes(body)
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            reason = f"cannot connect to {provider} ({type(exc).__name__})"
            raise _Failure(reason, retry=True, billed=False) from None
        except httpx.TimeoutException:
            reason = f"{provider} did not answer within {self.config.timeout_seconds} seconds"
            raise _Failure(reason, retry=True, billed=True) from None
        except httpx.HTTPError as exc:
            reason = f"the connection to {provider} failed ({type(exc).__name__})"
            raise _Failure(reason, retry=True, billed=True) from None

    def _http_failure(self, status: int, headers: httpx.Headers, body: bytes) -> _Failure:
        provider = self.config.provider
        reason = f"{provider.value} answered with HTTP {status}"
        if status in (401, 403):
            # The message of the provider can contain a part of the key.
            return _Failure(f"{reason}; check {KEY_NAMES[provider]}", False, False)
        if status == 402:
            return _Failure(f"{reason}; the account has no credit left", False, False)
        if detail := _error_message(body):
            reason += f": {detail}"
        try:
            wait = min(MAX_WAIT, max(0.0, float(headers.get("retry-after", ""))))
        except ValueError:
            wait = None
        retry = status in _RETRY or status in _MAYBE_BILLED
        return _Failure(reason, retry, status in _MAYBE_BILLED, wait)

    def _clean(self, text: str) -> str:
        return text.replace(self._key.get_secret_value(), "[key]")


def _error_message(body: bytes) -> str:
    try:
        error: Any = json.loads(body)["error"]
        message = error["message"] if isinstance(error, dict) else error
    except (ValueError, KeyError, TypeError):
        return ""
    flat = " ".join(str(message).split())
    return "".join(c for c in flat if c.isprintable())[:300]
