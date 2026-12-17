*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)*

I built an agent to read hackathon rules for me. The first thing it did was tell me I could reuse old code in this contest, which would have disqualified me. Here's how Sentry traces showed me why it got that wrong, and the three bugs I fixed along the way.

## What I Built

Before I enter a hackathon I have the same questions every time. When does it close in my timezone? Can I enter from India? Can I reuse code I already have? The answers are in the official rules, spread across two pages of legal text.

**Rules Lawyer** is a small agent for hackathon participants that answers those questions and cites the clause it used. Ask "Can I use code written before the contest?" and it answers "No", quoting clause (iv) and citing `[dev-official#8]`.

- **Model:** `openai/gpt-oss-20b` on Groq. Any OpenAI-compatible API works, so open-weight models are fine.
- **Harness:** no framework. My own tool-calling loop (under 100 lines) on the OpenAI Python SDK, served by FastAPI at `POST /ask`.
- **Tools:** `search_rules` (local `bge-small-en-v1.5` embeddings over the rules, via fastembed) and `convert_time` (zoneinfo).

## Demo

{% embed https://www.loom.com/share/18942f4dd5aa42daad105b99e54ca54f %}

Run it yourself:

```sh
cp .env.example .env   # SENTRY_DSN, LLM_BASE_URL, LLM_API_KEY, LLM_MODEL
uv run --env-file .env uvicorn main:app --port 8765
curl -X POST localhost:8765/ask -H "content-type: application/json" \
  -d '{"question": "When does the Sentry challenge close in IST?", "conversation_id": "demo"}'
```

`uv run eval.py` sends the 10 questions from the Postman collection in `postman/`. Each run gets its own conversation ids, so every run shows up as its own set of conversations in Sentry.

## Code

https://github.com/belphegor-s/rules-lawyer (MIT)

## How I Traced My Agent with Sentry

The Sentry Python SDK (`sentry-sdk[fastapi,openai]` 3.1) with `traces_sample_rate=1.0`. Its OpenAI integration traces every chat call for free: model, input and output tokens, latency. I added the two spans around it that make it an *agent* trace:

```python
with sentry_sdk.start_span(
    name=f"invoke_agent {AGENT}",
    attributes={"sentry.op": "gen_ai.invoke_agent", "gen_ai.agent.name": AGENT, ...},
):
    for step in range(MAX_STEPS):
        res = client.chat.completions.create(...)  # traced by the integration
        for call in msg.tool_calls:
            call_tool(call.function.name, call.function.arguments, seen)  # execute_tool span
```

Plus `set_conversation_id(...)`, so a question and its follow-ups group into one conversation. Inside `search_rules` I tag the current span with what retrieval actually returned:

```python
span.set_attribute("rag.chunk_ids", [h["id"] for h in new])
span.set_attribute("rag.scores", [h["score"] for h in new])
span.set_attribute("rag.repeat_ids", repeats)
```

Where it shows up:
- **Explore → Agents → a conversation:** the transcript with every search query, LLM calls, tokens, cost and errors for that conversation.
- **The trace waterfall:** `invoke_agent` → `gen_ai.chat` (with its `http.client` calls to Groq) → `execute_tool`.
- **Explore → Traces:** `sum(gen_ai.usage.total_tokens)` grouped by `gen_ai.conversation.id`, which is how I compared runs.

The three `rag.*` attributes did most of the debugging below. I could see exactly which chunks a wrong answer was built from.

## What the Traces Showed

### How it performs

| | Before fixes | After fixes |
|---|---|---|
| Tokens, 8 comparable questions | 42.4K | 26.2K (−38%) |
| Worst question (ties) | 10.1K tokens, 7 LLM calls | 3.1K, 4 |
| Latency | one request took 9.36s | 2.7–5.7s per question |
| Cost | under a cent per question | under a cent per question |
| Answered | 9 of 10, one "Gave up" | 10 of 10, 0 errors |

To be fair about latency: most of that gain came from moving to Groq's paid tier, which ended the rate limits behind bug 2. The token savings came from the fixes below.

### What went wrong, and how I fixed it

**Bug 1: a confident wrong answer.** The question that matters most for this contest: *can I use code written before the contest?* Clause (iv) of the [DEV Official Hackathon Rules](https://dev.to/page/official-hackathon-rules) says development must start "during, and not prior to, the Entry Period". My agent said:

> "...the rules neither forbid nor explicitly permit its use... you can safely assume the rules do not prohibit such use."

![Before: wrong answer, the same search run twice](https://raw.githubusercontent.com/belphegor-s/rules-lawyer/main/docs/before-1.png)

The transcript shows why. The model searched `"pre-written code"` and got 2.98 kB of chunks without the rule. Then it searched **the same query again** and got the same 2.98 kB. `rag.chunk_ids` confirmed `dev-official#8` never came back.

*Fix:* the tool description now says the rules are legal text and gives examples ("Entry Period", not "contest dates"), and the prompt says to reword a missed search instead of repeating it.

**Bug 2: 9.4 seconds, but the model only worked for 0.8.**

![Before: chat span 6.79s, HTTP calls 64ms + 719ms](https://raw.githubusercontent.com/belphegor-s/rules-lawyer/main/docs/before-2.png)

Each `gen_ai.chat` span has **two** `http.client` children. The first fails in about 65 ms (a Groq 429 rate limit on the free tier), then the OpenAI SDK waits out a backoff and retries. The second chat span is 6.79s long while its HTTP calls add up to about 0.8s. The rest is the SDK sleeping, which no log of mine would have shown. When the retries ran out, the request crashed with a 500 (issue `RULES-LAWYER-1`).

*Fix:* a handler that turns `RateLimitError` into a clean 429 ("try again in a minute") instead of a crash, plus Groq's paid tier.

**Bug 3: the fix for bug 1 doubled the tokens, and the fix for that hid a 400.** With the new prompt the answer was right, but prior-code tokens went from 3K to 5.8K, and some questions hit 8–10K. The conversation view showed 4–7 LLM calls per question, each resending every chunk found so far. The model ignored "search at most 3 times".

So I tried `tool_choice="none"` after 3 searches. Questions started ending with "Gave up after 5 steps", and the conversation in Sentry had **Errors 2** and no answer:

![Hidden 400: Errors 2, no answer](https://raw.githubusercontent.com/belphegor-s/rules-lawyer/main/docs/hidden-400.png)

The failed chat spans held the real error: `400 - Tool choice is none, but model called a tool`. gpt-oss calls a tool anyway, and Groq rejects the response. Even with **no tools sent at all**, it copies the tool calls from earlier in the conversation. My loop had `except BadRequestError: continue` for a different Groq quirk, so it swallowed the error and burned the remaining steps.

*Fix:* stop fighting the model and enforce the cap inside the conversation. A 4th search still runs as a tool call, but its result says "Search limit reached. Answer now from the results above." No 400 can happen. Also, `search_rules` now skips chunks it already returned in the same turn, and follow-up turns keep only the question and answer, not old tool output.

### What's still broken

It still misses the prior-code question sometimes. In one run it searched "code written before contest", "source code written" and "preexisting code", and `rag.chunk_ids` never included `dev-official#8`, so it said the rules are silent. That's retrieval, not the model: the rules say "not prior to", people say "before", and a small embedding model doesn't connect the two. Better retrieval is next, and the span attributes already show exactly which chunks each search found.

## Traces and Screenshots

The "before" screenshots are above, next to each bug. These are the "after" runs.

![After: correct answer citing dev-official#8, 3 LLM calls, 3.2K tokens, 0 errors](https://raw.githubusercontent.com/belphegor-s/rules-lawyer/main/docs/after-prior-code.png)

The prior-code question now costs about the same as the wrong answer did (3.2K tokens, 3 LLM calls, 0 errors), and it's right. One thing it still gets wrong: it labels the clause "(v)" when it's "(iv)". The chunk id is correct, so a reader can check it in one click. That's the point of citing chunks.

![After: ties plus a follow-up, 3.1K tokens, 0 errors](https://raw.githubusercontent.com/belphegor-s/rules-lawyer/main/docs/after-ties.png)

How are ties decided, plus a follow-up in the same conversation: 3.1K tokens across 4 LLM calls, down from 10.1K and 7 calls before the fixes.

Token comparison per question, from Explore → Traces with `span.op:gen_ai.chat`, grouped by `gen_ai.conversation.id` (run `1216-1800` is before, `1216-1831` after):

| Question | Before | After |
|---|---|---|
| How are ties decided? | 10.1K tokens, 7 LLM calls | 3.1K, 4 |
| Open-source license? | 8.5K, 5 | 2.6K, 3 |
| Code from before the contest? | 5.8K, 4 | 3.2K, 3 |
| **8 comparable questions** | **42.4K** | **26.2K (−38%)** |

## Bonus

- **Conversations:** yes. `set_conversation_id` groups follow-ups, and each eval run gets unique ids, so every run is its own set of conversations. That made before/after comparisons a query, not a guess.
- **Broken tool calls:** yes, the hidden `400 - Tool choice is none, but model called a tool` in bug 3. My code swallowed it; Sentry didn't.
- **Wasted tokens:** yes. The model repeated identical searches, so the same chunks were resent each step. Per-turn dedupe (`rag.repeat_ids` records what was skipped; the 75 B result in the bug 3 screenshot is one) plus the search cap cut tokens 38%.

What I'd tell someone tracing their first agent:
- **Put your retrieval results on the span.** Token counts tell you something is expensive; `rag.chunk_ids` tells you *why* an answer is wrong.
- **Look at `http.client` under `gen_ai.chat`.** A chat span much longer than its HTTP calls means retries you never wrote.
- **Don't trust `except: continue` in an agent loop.** The trace marked the span as an error even though my code pretended nothing happened.

Thanks to Sentry and DEV for the challenge.
