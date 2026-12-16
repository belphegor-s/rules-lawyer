import json
import os
from datetime import date

import sentry_sdk
from openai import BadRequestError, OpenAI
from sentry_sdk.ai import set_conversation_id

from tools import SCHEMAS, TOOLS

client = OpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.environ["LLM_API_KEY"])
MODEL = os.environ["LLM_MODEL"]
AGENT = "Rules Lawyer"
MAX_STEPS = 6
MAX_SEARCHES = 3

history: dict[str, list] = {}


def system_prompt() -> str:
    return (
        "You answer questions about hackathon rules. "
        f"Today is {date.today()}. "
        "Search the rules before answering and cite chunk ids like [sentry#3]. "
        "Use convert_time for any timezone math. "
        "If a search misses, retry with different wording, not the same query. "
        "Search at most 3 times, then answer. If nothing matched, say the rules are silent."
    )


def call_tool(name: str, args: str, seen: set[str]) -> str:
    with sentry_sdk.start_span(
        name=f"execute_tool {name}",
        attributes={
            "sentry.op": "gen_ai.execute_tool",
            "gen_ai.operation.name": "execute_tool",
            "gen_ai.tool.name": name,
            "gen_ai.tool.call.arguments": args,
        },
    ) as span:
        try:
            kwargs = json.loads(args)
            if name == "search_rules":
                kwargs["seen"] = seen
            result = TOOLS[name](**kwargs)
        except Exception as e:
            span.status = "error"
            span.set_attribute("error.type", type(e).__name__)
            result = f"Tool error: {e}"
        span.set_attribute("gen_ai.tool.call.result", result)
        return result


def run(question: str, conversation_id: str) -> str:
    set_conversation_id(conversation_id)
    past = history.setdefault(conversation_id, [])
    messages = [*past, {"role": "user", "content": question}]
    seen: set[str] = set()
    searches = 0

    with sentry_sdk.start_span(
        name=f"invoke_agent {AGENT}",
        attributes={
            "sentry.op": "gen_ai.invoke_agent",
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.agent.name": AGENT,
            "gen_ai.request.model": MODEL,
        },
    ):
        for step in range(MAX_STEPS):
            try:
                res = client.chat.completions.create(
                    model=MODEL,
                    messages=[{"role": "system", "content": system_prompt()}, *messages],
                    tools=SCHEMAS,
                )
            except BadRequestError:
                continue
            msg = res.choices[0].message
            messages.append(msg.model_dump(exclude_none=True))
            if not msg.tool_calls:
                past += [{"role": "user", "content": question}, {"role": "assistant", "content": msg.content}]
                return msg.content

            for call in msg.tool_calls:
                # The prompt asks for at most 3 searches but gpt-oss ignores it, and it
                # also ignores tool_choice="none" (Groq then 400s). So enforce the cap
                # inside the conversation: extra searches get told to stop.
                searches += call.function.name == "search_rules"
                if searches > MAX_SEARCHES and call.function.name == "search_rules":
                    result = "Search limit reached. Answer now from the results above, or say the rules are silent."
                else:
                    result = call_tool(call.function.name, call.function.arguments, seen)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

    return f"Gave up after {MAX_STEPS} steps."
