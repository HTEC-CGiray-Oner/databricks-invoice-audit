"""The two code designs, on the same model, prompt, tools and checks; only the framework differs.

native     our own tool-calling loop on the Model Serving endpoint's OpenAI-compatible API
langchain  LangChain create_agent with the tools and structured output (ToolStrategy over Verdict)

Both: once the budget is used up the tools answer BUDGET_EXHAUSTED; an answer that fails the checks goes back with
its problems, up to `retries` times, then is kept with its problems. The endpoint's Claude refuses a forced
tool_choice, so neither forces one (as in today's engine).
"""

import json
from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from tools import ClassTools
from verdict import SUBMIT, SUBMIT_SPEC, Verdict

RETRY = "The host checked your answer and found these problems:\n{problems}\nFix them and answer again."


@dataclass
class Outcome:
    answer: Optional[dict[str, Any]] = None
    problems: list[str] = field(default_factory=list)
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    error: Optional[str] = None


# ----------------------------------------------------------------------------------------------------- native
def native(client: Any, endpoint: str, system: str, context: str, tools: ClassTools,
           check: Callable[[Any], list[str]], retries: int = 2, max_tokens: int = 4096) -> Outcome:
    all_tools = [{"type": "function", "function": s} for s in [*tools.specs, SUBMIT_SPEC]]
    submit_only = [{"type": "function", "function": SUBMIT_SPEC}]
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}, {"role": "user", "content": context}]
    out, retries_left = Outcome(), retries
    for _ in range(tools.max_tool_calls + retries + 4):
        response = client.chat.completions.create(
            model=endpoint, messages=messages, tools=submit_only if tools.remaining <= 0 else all_tools,
            tool_choice="auto", max_tokens=max_tokens)
        out.model_calls += 1
        if response.usage:
            out.input_tokens += response.usage.prompt_tokens or 0
            out.output_tokens += response.usage.completion_tokens or 0
        message = response.choices[0].message
        calls = list(message.tool_calls or [])
        entry: dict[str, Any] = {"role": "assistant", "content": message.content or ""}
        if calls:
            entry["tool_calls"] = [{"id": c.id, "type": "function",
                                    "function": {"name": c.function.name, "arguments": c.function.arguments}}
                                   for c in calls]
        messages.append(entry)
        if not calls:
            messages.append({"role": "user", "content": f"Answer only by calling {SUBMIT}."})
            continue
        for c in calls:
            try:
                args = json.loads(c.function.arguments or "{}")
            except json.JSONDecodeError:
                args = None
            if not isinstance(args, dict):
                result: dict[str, Any] = {"status": "INVALID_ARGUMENT", "message": "Arguments must be one JSON object."}
            elif c.function.name == SUBMIT:
                found = check(args)
                if not found or retries_left <= 0:
                    out.answer, out.problems = args, found
                    return out
                retries_left -= 1
                result = {"status": "INVALID_ANSWER", "problems": found,
                          "message": f"Fix these and call {SUBMIT} again ({retries_left} more tries)."}
            else:
                result = tools.call(c.function.name, args)
            messages.append({"role": "tool", "tool_call_id": c.id,
                             "content": json.dumps(result, ensure_ascii=False, default=str)})
    out.error = "NO_ANSWER"
    return out


# ----------------------------------------------------------------------------------------------------- langchain
def langchain_model(endpoint: str, base_url: str, api_key: str, max_tokens: int = 4096) -> Any:
    """ChatOpenAI on the endpoint, never forcing a tool (ToolStrategy asks for "any"; the endpoint refuses it)."""
    from langchain_openai import ChatOpenAI

    class UnforcedChatOpenAI(ChatOpenAI):
        def bind_tools(self, tools: Any, *, tool_choice: Any = None, **kwargs: Any) -> Any:
            if tool_choice in ("any", "required") or isinstance(tool_choice, dict):
                tool_choice = "auto"
            return super().bind_tools(tools, tool_choice=tool_choice, **kwargs)

    return UnforcedChatOpenAI(model=endpoint, base_url=base_url, api_key=api_key, max_tokens=max_tokens,
                              max_retries=2, timeout=120)


def langchain(model: Any, system: str, context: str, tools: ClassTools, check: Callable[[Any], list[str]],
              retries: int = 2) -> Outcome:
    from langchain.agents import create_agent
    from langchain.agents.structured_output import ToolStrategy
    from langchain_core.messages import AIMessage, HumanMessage
    from langchain_core.tools import StructuredTool

    def as_tool(spec: dict[str, Any]) -> Any:
        name = spec["name"]
        return StructuredTool(name=name, description=spec["description"], args_schema=spec["parameters"],
                              func=lambda **kw: json.dumps(tools.call(name, kw), ensure_ascii=False, default=str))

    agent = create_agent(model=model, tools=[as_tool(s) for s in tools.specs], system_prompt=system,
                         response_format=ToolStrategy(Verdict))
    out = Outcome()
    messages: list[Any] = [HumanMessage(context)]
    for attempt in range(retries + 1):
        try:
            state = agent.invoke({"messages": messages}, config={"recursion_limit": 2 * tools.max_tool_calls + 8})
        except Exception as error:
            out.error = f"{type(error).__name__}: {str(error)[:200]}"
            return out
        for m in state["messages"][len(messages):]:
            if isinstance(m, AIMessage):
                out.model_calls += 1
                usage = m.usage_metadata or {}
                out.input_tokens += usage.get("input_tokens", 0)
                out.output_tokens += usage.get("output_tokens", 0)
        answer = state.get("structured_response")
        if not isinstance(answer, Verdict):
            out.error = "NO_STRUCTURED_OUTPUT"
            return out
        out.answer = answer.model_dump()
        out.problems = check(out.answer)
        if not out.problems or attempt == retries:
            return out
        listed = "\n".join(f"- {p}" for p in out.problems)
        messages = [*state["messages"], HumanMessage(RETRY.format(problems=listed))]
    return out
