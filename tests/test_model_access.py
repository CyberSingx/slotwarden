import json

import httpx
import pytest
from pydantic import SecretStr

from slotwarden.ai.client import ATTEMPTS, HttpModel
from slotwarden.ai.keys import load_key
from slotwarden.ai.model import (
    Request,
    Stop,
    ToolMessage,
    ToolResult,
    ToolSpec,
    Usage,
    UserMessage,
)
from slotwarden.ai.pricing import Budget, cost, prices_for
from slotwarden.config import Ai, Prices, Provider, load_config
from slotwarden.errors import BudgetError, ConfigError, ModelError

KEY = "sk-test-0123456789"
TOOL = ToolSpec("read", "Read a file.", {"type": "object", "properties": {}})
ASK = Request("Be exact.", (UserMessage("Hello"),), (TOOL,))


def deepseek(content="Hi", finish="stop", calls=None, prompt=100, hit=40, output=20):
    """An answer with the fields of the DeepSeek API reference."""
    message = {"role": "assistant", "content": content, "reasoning_content": "Let me think."}
    if calls:
        message["tool_calls"] = [
            {"id": i, "type": "function", "function": {"name": n, "arguments": a}}
            for i, n, a in calls
        ]
    return {
        "id": "x",
        "object": "chat.completion",
        "model": "deepseek-flash",
        "choices": [{"index": 0, "message": message, "logprobs": None, "finish_reason": finish}],
        "usage": {
            "prompt_tokens": prompt,
            "completion_tokens": output,
            "total_tokens": prompt + output,
            "prompt_tokens_details": {"cached_tokens": hit},
            "prompt_cache_hit_tokens": hit,
            "prompt_cache_miss_tokens": prompt - hit,
            "completion_tokens_details": {"reasoning_tokens": 5},
        },
    }


class Server:
    """Answers with the given responses in order and remembers the requests."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.requests = []
        self.waits = []

    def __call__(self, request):
        self.requests.append(request)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, httpx.Response) else httpx.Response(200, json=answer)

    def model(self, **options):
        return HttpModel(
            Ai(**options), SecretStr(KEY), httpx.MockTransport(self), sleep=self.waits.append
        )

    def body(self, index=-1):
        return json.loads(self.requests[index].content)


def test_deepseek_request_and_answer():
    server = Server(deepseek(finish="tool_calls", calls=[("c1", "read", '{"path": "a"}')]))
    model = server.model()
    done = model.complete(ASK)
    request, body = server.requests[0], server.body()
    assert str(request.url) == "https://api.deepseek.com/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert body["model"] == "deepseek-flash"
    assert body["thinking"] == {"type": "enabled"}
    assert body["reasoning_effort"] == "high"
    assert body["messages"][0] == {"role": "system", "content": "Be exact."}
    assert body["tools"][0]["function"]["name"] == "read"
    assert done.stop is Stop.TOOLS
    assert done.message.tool_calls[0].arguments == {"path": "a"}
    assert done.usage == Usage(input_tokens=60, cached_tokens=40, output_tokens=20)
    assert model.budget.spent == pytest.approx((60 * 0.30 + 40 * 0.006 + 20 * 1.20) / 1e6)


def test_reasoning_and_tool_results_go_back_unchanged():
    first = deepseek("", "tool_calls", [("c1", "read", "{}"), ("c2", "read", "not json")])
    server = Server(first, deepseek())
    model = server.model()
    done = model.complete(ASK)
    assert done.message.tool_calls[1].arguments is None
    results = ToolMessage((ToolResult("c1", "text"), ToolResult("c2", "bad", failed=True)))
    model.complete(Request(ASK.system, (*ASK.messages, done.message, results), ASK.tools))
    _, _, assistant, one, two = server.body()["messages"]
    assert assistant == first["choices"][0]["message"]
    assert one == {"role": "tool", "tool_call_id": "c1", "content": "text"}
    assert two["content"] == "Error: bad"


def test_anthropic_format():
    blocks = [
        {"type": "thinking", "thinking": "", "signature": "abc"},
        {"type": "text", "text": "Reading."},
        {"type": "tool_use", "id": "t1", "name": "read", "input": {"path": "a"}},
    ]
    usage = {
        "input_tokens": 10,
        "cache_read_input_tokens": 1000,
        "cache_creation_input_tokens": 200,
        "output_tokens": 30,
    }
    answer = {"model": "claude-opus-5-6", "content": blocks, "stop_reason": "tool_use"}
    end = {"model": "claude-opus-5-6", "content": blocks[1:2], "stop_reason": "end_turn"}
    server = Server({**answer, "usage": usage}, {**end, "usage": usage})
    model = server.model(provider="anthropic")
    done = model.complete(ASK)
    request, body = server.requests[0], server.body()
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["x-api-key"] == KEY
    assert "authorization" not in request.headers
    assert body["system"] == "Be exact."
    assert body["output_config"] == {"effort": "high"}
    assert not {"temperature", "top_p", "thinking", "tool_choice"} & set(body)
    assert done.stop is Stop.TOOLS
    assert done.usage == Usage(10, 1000, 200, 30)
    assert model.budget.spent == pytest.approx((10 * 4 + 1000 * 0.2 + 200 * 5 + 30 * 20) / 1e6)
    results = ToolMessage((ToolResult("t1", "text", failed=True),))
    model.complete(Request(ASK.system, (*ASK.messages, done.message, results), ASK.tools))
    assert server.body()["messages"][1] == {"role": "assistant", "content": blocks}
    assert server.body()["messages"][2]["content"][0]["is_error"] is True


def test_openai_needs_a_model_and_prices():
    with pytest.raises(ConfigError, match=r"ai\.model must be set"):
        Server().model(provider="openai")
    with pytest.raises(ConfigError, match="prices of some-model are not known"):
        Server().model(provider="openai", model="some-model")
    server = Server(deepseek())
    prices = Prices(input=1, cached_input=0.1, output=2)
    server.model(provider="openai", model="some-model", prices=prices).complete(ASK)
    assert str(server.requests[0].url) == "https://api.openai.com/v1/chat/completions"
    assert "max_completion_tokens" in server.body()
    assert "thinking" not in server.body()


def test_known_prices_are_not_used_for_another_address():
    with pytest.raises(ConfigError, match="not known"):
        prices_for(Ai(base_url="https://proxy.example"))


@pytest.mark.parametrize(
    "answer",
    [
        httpx.Response(429, headers={"retry-after": "7"}, json={"error": {"message": "slow"}}),
        httpx.Response(503, text="overloaded"),
        httpx.ConnectError("no route"),
    ],
)
def test_retries_that_cost_nothing(answer):
    server = Server(answer, deepseek())
    model = server.model()
    assert model.complete(ASK).message.text == "Hi"
    assert server.waits == [7.0 if getattr(answer, "status_code", 0) == 429 else 1.0]
    assert model.budget.calls == 1


@pytest.mark.parametrize(
    "answer",
    [
        httpx.ReadTimeout("slow"),
        httpx.RemoteProtocolError("closed"),
        httpx.Response(200, text="\n\n<html>"),
        httpx.Response(200, json={"choices": []}),
    ],
)
def test_calls_without_usage_count_with_the_most_they_can_cost(answer):
    server = Server(answer, deepseek())
    model = server.model()
    model.complete(ASK)
    assert model.budget.calls == 2
    assert model.budget.spent > 32_000 * 1.20 / 1e6


def test_gives_up_after_some_attempts():
    server = Server(*[httpx.Response(500)] * ATTEMPTS)
    with pytest.raises(ModelError, match="HTTP 500"):
        server.model().complete(ASK)
    assert server.waits == [1.0, 2.0, 4.0]
    broken = Server(*[deepseek(finish="insufficient_system_resource")] * ATTEMPTS)
    with pytest.raises(ModelError, match="breaking off"):
        broken.model().complete(ASK)


def test_permanent_errors_are_not_repeated_and_hide_the_key():
    for status in (400, 401, 402):
        text = {"error": {"message": f"bad request with {KEY}"}}
        server = Server(httpx.Response(status, json=text))
        with pytest.raises(ModelError, match=f"HTTP {status}") as caught:
            server.model().complete(ASK)
        assert KEY not in str(caught.value)
        assert len(server.requests) == 1


def test_redirects_are_not_followed():
    server = Server(httpx.Response(307, headers={"location": "https://evil.example"}))
    with pytest.raises(ModelError, match="HTTP 307"):
        server.model().complete(ASK)
    assert len(server.requests) == 1


def test_an_endless_answer_is_stopped():
    times = iter(range(0, 10_000, 400))

    def blank_lines():
        while True:
            yield b"\n"

    server = Server(*[httpx.Response(200, content=blank_lines()) for _ in range(ATTEMPTS)])
    model = HttpModel(
        Ai(), SecretStr(KEY), httpx.MockTransport(server), lambda _: None, lambda: next(times)
    )
    with pytest.raises(ModelError, match="within 600 seconds"):
        model.complete(ASK)


def test_spending_limit_is_checked_before_the_call():
    server = Server()
    model = server.model(budget_usd=0.001)
    with pytest.raises(BudgetError, match="spending limit"):
        model.complete(ASK)
    assert server.requests == []


def test_the_answer_is_shortened_to_what_is_affordable():
    server = Server(deepseek())
    model = server.model(budget_usd=0.015)
    model.complete(ASK)
    allowed = server.body()["max_tokens"]
    assert 1024 <= allowed < 32_000
    most = len(server.requests[0].content) * 0.30 + allowed * 1.20
    assert most / 1e6 <= 0.015


def test_retries_cannot_pass_the_limit():
    server = Server(*[httpx.ReadTimeout("slow")] * ATTEMPTS)
    model = server.model(budget_usd=0.06)
    with pytest.raises(BudgetError):
        model.complete(ASK)
    assert model.budget.spent <= 0.06
    assert len(server.requests) < ATTEMPTS


def test_reported_tokens_replace_the_estimate_for_the_known_part():
    long = Request("s", (UserMessage("word " * 40_000),))
    server = Server(deepseek(prompt=40_000, hit=0), deepseek(prompt=40_050))
    model = server.model()
    done = model.complete(long)
    more = Request("s", (*long.messages, done.message, UserMessage("go on")))
    assert model._prepare(more)[0] < 45_000
    assert model._prepare(Request("other", long.messages))[0] > 200_000


def test_cost_and_budget():
    prices = Prices(input=1, cached_input=0.5, output=10, cache_write=2)
    assert cost(prices, Usage(1_000_000, 1_000_000, 1_000_000, 100_000)) == pytest.approx(4.5)
    budget = Budget(1.0, prices)
    budget.charge(Usage(output_tokens=90_000))
    assert budget.allowed_output(0, 32_000) == pytest.approx(10_000, abs=1)
    with pytest.raises(BudgetError, match=r"0\.9000 of 1\.00 USD"):
        budget.allowed_output(50_000, 32_000)


def test_key_comes_from_the_environment_or_a_local_file(tmp_path):
    work, audited = tmp_path / "work", tmp_path / "audited"
    work.mkdir()
    audited.mkdir()
    text = f"OTHER=1\n# comment\nexport DEEPSEEK_API_KEY='{KEY}' # mine\n"
    (work / ".env").write_text(text)
    (audited / ".env").write_text(text)
    found = load_key(Provider.DEEPSEEK, audited, {}, work)
    assert found.get_secret_value() == KEY
    assert KEY not in repr(found)
    env = {"DEEPSEEK_API_KEY": "from-env"}
    assert load_key(Provider.DEEPSEEK, audited, env, work).get_secret_value() == "from-env"
    with pytest.raises(ConfigError, match="set ANTHROPIC_API_KEY"):
        load_key(Provider.ANTHROPIC, audited, {}, work)
    with pytest.raises(ConfigError, match="audited repository is not used"):
        load_key(Provider.DEEPSEEK, audited, {}, audited)


def test_a_broken_key_is_not_shown(tmp_path):
    with pytest.raises(ConfigError, match="no API key has") as caught:
        load_key(Provider.DEEPSEEK, tmp_path / "a", {"DEEPSEEK_API_KEY": "abc\nxyz"}, tmp_path)
    assert "xyz" not in str(caught.value)


@pytest.mark.parametrize(
    "options",
    [
        {"base_url": "http://api.example"},
        {"base_url": "https://user:pw@api.example"},
        {"budget_usd": 0},
        {"budget_usd": float("inf")},
        {"effort": "medium"},
        {"model": "a b"},
    ],
)
def test_unsafe_settings_are_refused(options):
    values = {
        "repo": ".",
        "old_ref": "a",
        "new_ref": "b",
        "contract": "a.sol:A",
        "proxy_kind": "uups",
        "ai": options,
    }
    with pytest.raises(ConfigError, match="ai"):
        load_config(None, values)
