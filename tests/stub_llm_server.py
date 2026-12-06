"""
Deterministic stand-in for an OpenAI-compatible chat-completions endpoint.

FOR TESTING ONLY: lets the whole system run without an LLM backend, e.g. to
smoke-test discovery, delegation and failover. It is never used for the
evaluation reported in the paper.

    python tests/stub_llm_server.py            # listens on :8099
    LLM_API_BASE=http://localhost:8099/v1 LLM_API_KEY=stub ./start_system.sh
"""

import json
import re
import time

import uvicorn
from fastapi import FastAPI

app = FastAPI()


def _reply(prompt: str, wants_json: bool) -> str:
    query = re.search(r'USER QUERY: "(.*?)"', prompt, re.S)
    if wants_json and query:
        q = query.group(1)
        return json.dumps({"capability_description": q, "query_type": "retrieval",
                           "key_requirements": [q], "domain": "general"})
    if wants_json:
        return json.dumps({"answer": "stub"})
    if prompt.lower().startswith(("summarize", "provide a scientific summary", "summarise")):
        words = re.sub(r"\s+", " ", prompt).split(" ")
        return "STUB SUMMARY: " + " ".join(words[8:60])
    return "STUB ANSWER: " + re.sub(r"\s+", " ", prompt)[:300]


@app.post("/v1/chat/completions")
async def chat(body: dict):
    prompt = "\n".join(m.get("content", "") for m in body.get("messages", []) if isinstance(m.get("content"), str))
    wants_json = (body.get("response_format") or {}).get("type") == "json_object"
    content = _reply(prompt, wants_json)
    return {
        "id": "stub", "object": "chat.completion", "created": int(time.time()), "model": body.get("model", "stub"),
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": len(prompt) // 4, "completion_tokens": len(content) // 4,
                  "total_tokens": (len(prompt) + len(content)) // 4},
    }


if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8099)
