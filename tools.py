from datetime import datetime
from zoneinfo import ZoneInfo

import sentry_sdk

from search import search


def search_rules(query: str, seen: set[str]) -> str:
    hits = search(query)
    new = [h for h in hits if h["id"] not in seen]
    repeats = [h["id"] for h in hits if h["id"] in seen]
    seen.update(h["id"] for h in new)
    span = sentry_sdk.get_current_span()
    if span:
        span.set_attribute("rag.chunk_ids", [h["id"] for h in new])
        span.set_attribute("rag.scores", [h["score"] for h in new])
        span.set_attribute("rag.repeat_ids", repeats)
    parts = [f"[{h['id']}]\n{h['text']}" for h in new]
    if repeats:
        parts.append(f"Already returned above: {', '.join(repeats)}")
    return "\n\n".join(parts) or "No matches."


def convert_time(time: str, from_tz: str, to_tz: str) -> str:
    dt = datetime.fromisoformat(time).replace(tzinfo=ZoneInfo(from_tz))
    return dt.astimezone(ZoneInfo(to_tz)).isoformat()


TOOLS = {"search_rules": search_rules, "convert_time": convert_time}

SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "search_rules",
            "description": (
                "Search the contest rules. Returns matching chunks with ids. "
                "The rules are legal text, so query in their wording: "
                "'Entrant eligibility' not 'who can join', 'Entry Period' not 'contest dates'."
            ),
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string"}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "convert_time",
            "description": "Convert a time between IANA timezones, e.g. America/Los_Angeles to Asia/Kolkata.",
            "parameters": {
                "type": "object",
                "properties": {
                    "time": {"type": "string", "description": "ISO 8601, e.g. 2026-12-27T23:59"},
                    "from_tz": {"type": "string"},
                    "to_tz": {"type": "string"},
                },
                "required": ["time", "from_tz", "to_tz"],
            },
        },
    },
]
