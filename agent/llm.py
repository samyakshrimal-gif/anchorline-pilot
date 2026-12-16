"""Minimal OpenAI-compatible chat client with token accounting.

Works with free tiers (Gemini via its OpenAI endpoint, Groq, OpenRouter).
Every call's tokens are added to USAGE so the dashboard can show daily cost."""
import json
import re
import time

import requests

from .config import LLM_API_KEY, LLM_BASE_URL, LLM_MODEL, LLM_PRICE_PER_M, LLM_PROVIDER

# If the configured model is retired (404), try these in order and remember the one that works.
FALLBACK_MODELS = {
    "gemini": ["gemini-flash-latest", "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"],
    "groq": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
}
_models = [LLM_MODEL] + [m for m in FALLBACK_MODELS.get(LLM_PROVIDER, []) if m != LLM_MODEL]

USAGE = {"calls": 0, "failures": 0, "prompt_tokens": 0, "completion_tokens": 0}


class LLMError(Exception):
    pass


def available():
    return bool(LLM_API_KEY)


def chat_json(system, user, max_tokens=4000, temperature=0.2, retries=3, session=None):
    if not available():
        raise LLMError("no LLM key configured")
    s = session or requests
    body = {
        "model": _models[0],
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
    }
    headers = {"Authorization": f"Bearer {LLM_API_KEY}", "Content-Type": "application/json"}
    last = None
    for attempt in range(retries + len(_models)):
        USAGE["calls"] += 1
        try:
            r = s.post(f"{LLM_BASE_URL}/chat/completions", json=body, headers=headers, timeout=90)
            if r.status_code == 400 and "response_format" in r.text:
                body.pop("response_format", None)
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                last = f"{r.status_code}: {r.text[:200]}"
                time.sleep(8 * (attempt + 1))
                continue
            if r.status_code == 404 and len(_models) > 1:
                _models.pop(0)
                body["model"] = _models[0]
                continue
            if r.status_code >= 400:
                raise LLMError(f"{r.status_code}: {r.text[:300]}")
            data = r.json()
            u = data.get("usage") or {}
            USAGE["prompt_tokens"] += int(u.get("prompt_tokens") or 0)
            USAGE["completion_tokens"] += int(u.get("completion_tokens") or 0)
            text = data["choices"][0]["message"]["content"] or ""
            return parse_json(text)
        except (requests.RequestException, KeyError, ValueError) as e:
            last = str(e)
            time.sleep(4 * (attempt + 1))
    USAGE["failures"] += 1
    raise LLMError(f"LLM failed after retries: {last}")


def parse_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"(\{.*\}|\[.*\])", text, re.S)
        if m:
            return json.loads(m.group(1))
        raise


def usage_cost():
    pin, pout = LLM_PRICE_PER_M
    list_cost = USAGE["prompt_tokens"] / 1e6 * pin + USAGE["completion_tokens"] / 1e6 * pout
    return {
        **USAGE,
        "provider": LLM_PROVIDER,
        "model": _models[0],
        "list_price_usd": round(list_cost, 4),
        # Free tier: what we actually pay. Set LLM_FREE_TIER=0 if on a paid key.
        "actual_usd": 0.0 if __import__("os").getenv("LLM_FREE_TIER", "1") == "1" else round(list_cost, 4),
    }
