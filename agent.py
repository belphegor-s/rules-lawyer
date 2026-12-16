import json
import os
from datetime import date

import sentry_sdk
from openai import OpenAI
from sentry_sdk.ai import set_conversation_id

from tools import SCHEMAS, TOOLS

client = OpenAI(base_url=os.environ["LLM_BASE_URL"], api_key=os.environ["LLM_API_KEY"])
MODEL = os.environ["LLM_MODEL"]
AGENT = "Rules Lawyer"
MAX_STEPS = 5

history: dict[str, list] = {}


def system_prompt() -> str:
    return (
        "You answer questions about hackathon rules. "
        f"Today is {date.today()}. "
        "Search the rules before answering and cite chunk ids like [sentry#3]. "
        "Use convert_time for any timezone math. "
        "If the rules don't say, say so."
    )


def call_tool(name: str, args: str) -> str:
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
            result = TOOLS[name](**json.loads(args))
        except Exception as e:
            span.status = "error"
            span.set_attribute("error.type", type(e).__name__)
            result = f"Tool error: {e}"
        span.set_attribute("gen_ai.tool.call.result", result)
        return result


def run(question: str, conversation_id: str) -> str:
    set_conversation_id(conversation_id)
    messages = history.setdefault(conversation_id, [])
    messages.append({"role": "user", "content": question})

    with sentry_sdk.start_span(
        name=f"invoke_agent {AGENT}",
        attributes={
            "sentry.op": "gen_ai.invoke_agent",
            "gen_ai.operation.name": "invoke_agent",
            "gen_ai.agent.name": AGENT,
            "gen_ai.request.model": MODEL,
        },
    ):
        for _ in range(MAX_STEPS):
            res = client.chat.completions.create(
                model=MODEL,
                messages=[{"role": "system", "content": system_prompt()}, *messages],
                tools=SCHEMAS,
            )
            msg = res.choices[0].message
            messages.append(msg.model_dump(exclude_none=True))
            if not msg.tool_calls:
                return msg.content

            for call in msg.tool_calls:
                result = call_tool(call.function.name, call.function.arguments)
                messages.append({"role": "tool", "tool_call_id": call.id, "content": result})

    return f"Gave up after {MAX_STEPS} steps."
