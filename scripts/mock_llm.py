"""Stand-in LLM provider for load tests: an OpenAI-compatible endpoint with controllable latency.

Run: uvicorn mock_llm:app --port 9000   (MOCK_LLM_LATENCY_MS sets the mean response time, default 400)
"""

import asyncio
import json
import os
import random

from fastapi import FastAPI, Request

MEAN_LATENCY = float(os.environ.get("MOCK_LLM_LATENCY_MS", "400")) / 1000

app = FastAPI()


@app.post("/v1/chat/completions")
async def completions(request: Request):
    body = await request.json()
    await asyncio.sleep(max(0.0, random.gauss(MEAN_LATENCY, MEAN_LATENCY * 0.2)))
    system_prompt = body["messages"][0]["content"]
    if "modera avaliações" in system_prompt:
        content = json.dumps({"category": "ok", "confidence": 0.95, "reason": "simulado"})
    else:
        content = "Resposta simulada com base no catálogo da loja."
    return {"choices": [{"index": 0, "message": {"role": "assistant", "content": content}}]}
