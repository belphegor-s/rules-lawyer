import os

import sentry_sdk
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from openai import RateLimitError
from pydantic import BaseModel

from agent import run

sentry_sdk.init(dsn=os.environ.get("SENTRY_DSN"), traces_sample_rate=1.0)

app = FastAPI(title="Rules Lawyer")


class Ask(BaseModel):
    question: str
    conversation_id: str = "default"


@app.post("/ask")
def ask(body: Ask):
    return {"answer": run(body.question, body.conversation_id)}


@app.exception_handler(RateLimitError)
def rate_limited(request, exc):
    return JSONResponse({"error": "Model rate limit hit, try again in a minute."}, status_code=429)
