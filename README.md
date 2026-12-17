# Rules Lawyer

Ask questions about hackathon rules. A small RAG agent that searches the official rules, does timezone math, and cites the chunks it used. Every model call, tool call and token is traced in Sentry.

Built for the [Sentry Agent Tracing Challenge](https://dev.to/devteam/join-the-sentry-agent-tracing-challenge-3000-in-prizes-across-three-winners-45a4). Write-up with traces: [the three bugs Sentry caught](https://dev.to/ayush_sharma_80c92c9322d8/rules-lawyer-an-agent-that-reads-hackathon-rules-and-the-three-bugs-sentry-caught-in-it-3mmk). Demo: [Loom](https://www.loom.com/share/18942f4dd5aa42daad105b99e54ca54f).

## How it works

```
POST /ask -> agent loop (max 5 steps)
               ├─ chat completion        (traced by Sentry's OpenAI integration)
               ├─ search_rules(query)    local embeddings over data/*.md
               └─ convert_time(...)      zoneinfo
```

- `search.py` splits `data/*.md` into chunks and embeds them with `bge-small-en-v1.5` (local, via fastembed).
- `tools.py` holds the two tools and their schemas.
- `agent.py` runs the tool-calling loop inside an `invoke_agent` span, with one `execute_tool` span per call.
- `main.py` is the FastAPI app.

Works with any OpenAI-compatible API, so open-weight models work.

## Run

```sh
cp .env.example .env   # fill in SENTRY_DSN and LLM_*
uv run --env-file .env uvicorn main:app --reload
```

```sh
curl -X POST localhost:8000/ask -H "content-type: application/json" \
  -d '{"question": "When does the Sentry challenge close in IST?"}'
```

Add rules for another contest by dropping a `.md` file in `data/`.

## License

MIT
