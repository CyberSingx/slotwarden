"""One agent that reviews permissions and business logic.

The graph has two nodes. ``ask`` calls the model, and ``act`` runs the tools that it asked for. It
ends when a submission passes the checks, or when the model, the money or the steps give out.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langsmith import tracing_context

from slotwarden.ai.model import (
    AssistantMessage,
    Message,
    Model,
    Request,
    Stop,
    ToolCall,
    ToolMessage,
    ToolResult,
    ToolSpec,
    UserMessage,
)
from slotwarden.ai.prompts import Prompt, load_prompt
from slotwarden.ai.review import SubmitReview, check_submission
from slotwarden.ai.tools import Toolbox, parse, schema
from slotwarden.errors import ModelError, SlotWardenError
from slotwarden.models import Finding

SUBMIT = "submit_review"
MAX_CALLS_PER_STEP = 16
_REMIND_AT = (3, 1)


@dataclass(frozen=True)
class Review:
    findings: tuple[Finding, ...]
    problem: str
    """Why the review is incomplete, or an empty string."""
    steps: int
    models: tuple[str, ...]
    """What the provider says it used."""


class _State(TypedDict):
    messages: tuple[Message, ...]
    pending: tuple[ToolCall, ...]
    steps: int
    models: tuple[str, ...]
    findings: tuple[Finding, ...]
    problem: str
    done: bool


class Agent:
    def __init__(self, model: Model, toolbox: Toolbox, max_steps: int) -> None:
        self._model = model
        self._toolbox = toolbox
        self._max_steps = max_steps
        self._system = load_prompt("auditor")
        self._reminder = load_prompt("reminder")
        submit = ToolSpec(SUBMIT, SubmitReview.__doc__ or "", schema(SubmitReview))
        self._tools = (*toolbox.specs, submit)

        graph = StateGraph(_State)
        graph.add_node("ask", self._ask)
        graph.add_node("act", self._act)
        graph.add_edge(START, "ask")
        graph.add_conditional_edges("ask", self._after_ask, ["ask", "act", END])
        graph.add_conditional_edges("act", self._after_act, ["ask", END])
        self._graph = graph.compile()

    @property
    def prompts(self) -> tuple[Prompt, ...]:
        return (self._system, self._reminder)

    def review(self, task: str) -> Review:
        start = _State(
            messages=(UserMessage(task),),
            pending=(),
            steps=0,
            models=(),
            findings=(),
            problem="",
            done=False,
        )
        # LangGraph can send every message to LangSmith if some environment variables are set. The
        # audited code must only go to the provider that the user chose.
        with tracing_context(enabled=False):
            end = self._graph.invoke(start, {"recursion_limit": 2 * self._max_steps + 5})
        return Review(end["findings"], end["problem"], end["steps"], end["models"])

    # Nodes. Each returns the part of the state that it changes.

    def _ask(self, state: _State) -> dict[str, object]:
        if state["steps"] >= self._max_steps:
            reason = f"the model did not finish within {self._max_steps} steps"
            return {"done": True, "problem": reason}
        request = Request(self._system.text, state["messages"], self._tools)
        try:
            answer = self._model.complete(request)
        except ModelError as exc:
            return {"done": True, "problem": str(exc)}
        steps = state["steps"] + 1
        update: dict[str, object] = {
            "steps": steps,
            "models": tuple(dict.fromkeys((*state["models"], answer.model))),
            "pending": (),
        }
        if answer.stop is Stop.REFUSED:
            return {**update, "done": True, "problem": "the model refused to review this code"}
        message = answer.message
        if answer.stop is not Stop.LENGTH and message.tool_calls:
            messages = (*state["messages"], message)
            return {**update, "messages": messages, "pending": message.tool_calls}
        cut = answer.stop is Stop.LENGTH
        reason = "Your answer was cut off." if cut else "You ended without submitting."
        added = self._without_calls(message, reason, self._max_steps - steps)
        return {**update, "messages": (*state["messages"], *added)}

    def _without_calls(
        self, message: AssistantMessage, reason: str, left: int
    ) -> tuple[Message, ...]:
        reminder = UserMessage(self._reminder.render(reason=reason, steps=str(left)))
        if message.tool_calls:
            # Providers insist on a result for every call, also for one that is incomplete.
            results = tuple(ToolResult(c.id, reason, failed=True) for c in message.tool_calls)
            return (message, ToolMessage(results), reminder)
        if message.text:
            return (message, reminder)
        # Nothing to answer to. An empty message would be rejected.
        return (reminder,)

    def _act(self, state: _State) -> dict[str, object]:
        results: list[ToolResult] = []
        update: dict[str, object] = {"pending": ()}
        for number, call in enumerate(state["pending"]):
            if call.name == SUBMIT:
                result, findings = self._submit(call)
                results.append(result)
                if findings is not None:
                    update["findings"] = tuple(findings)
                if not result.failed:
                    update["done"] = True
            elif number >= MAX_CALLS_PER_STEP:
                results.append(ToolResult(call.id, "too many calls in one turn", failed=True))
            else:
                results.append(self._toolbox.run(call))
        messages: list[Message] = [*state["messages"], ToolMessage(tuple(results))]
        left = self._max_steps - state["steps"]
        if left in _REMIND_AT and not update.get("done"):
            text = self._reminder.render(reason="Your turns are running out.", steps=str(left))
            messages.append(UserMessage(text))
        return {**update, "messages": tuple(messages)}

    def _submit(self, call: ToolCall) -> tuple[ToolResult, list[Finding] | None]:
        """The answer to the model, and the findings with a correct citation."""
        try:
            submission = parse(SubmitReview, call.arguments)
        except SlotWardenError as exc:
            return ToolResult(call.id, str(exc), failed=True), None
        findings, problems = check_submission(self._toolbox.files, submission.findings)
        if not problems:
            return ToolResult(call.id, "Accepted."), findings
        text = "\n".join(
            [
                "Not accepted. Correct or drop these, then submit all findings again:",
                *problems,
            ]
        )
        return ToolResult(call.id, text, failed=True), findings

    # Edges

    @staticmethod
    def _after_ask(state: _State) -> str:
        if state["done"]:
            return END
        return "act" if state["pending"] else "ask"

    @staticmethod
    def _after_act(state: _State) -> str:
        return END if state["done"] else "ask"
