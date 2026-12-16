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
    # Gemma runs on the same free key with a far larger daily quota: the last-resort model.
    "gemini": ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-flash-latest", "gemini-flash-lite-latest"],
    "groq": ["llama-3.3-70b-versatile", "llama-3.1-8b-instant"],
}
_models = [LLM_MODEL] + [m for m in FALLBACK_MODELS.get(LLM_PROVIDER, []) if m != LLM_MODEL]

USAGE = {"calls": 0, "failures": 0, "prompt_tokens": 0, "completion_tokens": 0}
ERRORS = []   # recent per-request problems, surfaced in the run log
# gemini-2.5-flash with thinking off is fast and accurate enough for headline triage;
# flash-latest (a thinking model) is the fallback.


class LLMError(Exception):
    pass


def available():
    return bool(LLM_API_KEY)


GEMINI_NATIVE = "https://generativelanguage.googleapis.com/v1beta"


def _gemini_native(system, user, max_tokens, temperature, session=None, deadline=None):
    """Google's own generateContent API (used for the gemini provider).
    Bounded by `deadline` (a time.monotonic() value): never stalls a trading run."""
    s = session or requests
    deadline = deadline or (time.monotonic() + 100)
    last = None
    exhausted = _exhausted_today()
    for model in list(_models):
        if model in exhausted:
            continue
        gen = {"temperature": temperature, "maxOutputTokens": max(max_tokens, 1024)}
        if model.startswith("gemma"):
            # Gemma takes no system instruction or JSON mode: fold both into the prompt.
            body = {"contents": [{"role": "user", "parts": [{"text": system + "\n\nRespond with JSON only.\n\n" + user}]}],
                    "generationConfig": gen}
        else:
            gen["responseMimeType"] = "application/json"
            if "2.5-flash" in model:
                gen["thinkingConfig"] = {"thinkingBudget": 0}     # fast, no hidden reasoning tokens
            body = {"systemInstruction": {"parts": [{"text": system}]},
                    "contents": [{"role": "user", "parts": [{"text": user}]}],
                    "generationConfig": gen}
        for attempt in range(2):
            remaining = deadline - time.monotonic()
            if remaining < 5:
                raise LLMError(f"time budget used up (last: {last})")
            USAGE["calls"] += 1
            try:
                r = s.post(f"{GEMINI_NATIVE}/models/{model}:generateContent", json=body,
                           headers={"x-goog-api-key": LLM_API_KEY, "Content-Type": "application/json"},
                           timeout=min(40, remaining))
            except requests.RequestException as e:
                last = f"{model}: {type(e).__name__}"
                ERRORS.append(last)
                break                                   # slow model: try the next one
            if r.status_code == 400 and "thinking" in r.text.lower():
                gen.pop("thinkingConfig", None)
                continue
            if r.status_code == 404:
                last = f"{model}: 404"
                break
            if r.status_code == 429 and "quota" in r.text.lower():
                last = f"{model}: daily/minute quota used up"
                ERRORS.append(last)
                if "PerDay" in r.text or "per day" in r.text.lower():
                    _mark_exhausted(model)              # skip it until Google's daily reset
                break                                   # move straight to the next model
            if r.status_code in (429, 500, 503):
                last = f"{model}: {r.status_code} {r.text[:120]}"
                ERRORS.append(last)
                time.sleep(min(5, max(0, deadline - time.monotonic() - 5)))
                continue
            if r.status_code >= 400:
                ERRORS.append(f"{model}: {r.status_code} {r.text[:160]}")
                last = f"{model}: {r.status_code}"
                break
            data = r.json()
            u = data.get("usageMetadata") or {}
            USAGE["prompt_tokens"] += int(u.get("promptTokenCount") or 0)
            USAGE["completion_tokens"] += int(u.get("candidatesTokenCount") or 0) + int(u.get("thoughtsTokenCount") or 0)
            parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
            text = "".join(p.get("text", "") for p in parts if not p.get("thought"))
            if not text:
                last = f"{model}: empty response ({(data.get('candidates') or [{}])[0].get('finishReason')})"
                ERRORS.append(last)
                break
            USAGE["model_used"] = model
            try:
                return parse_json(text)
            except ValueError:
                last = f"{model}: unparseable JSON"
                ERRORS.append(last + " " + text[:100])
                break
    if not _DISCOVERED and _discover(s):
        return _gemini_native(system, user, max_tokens, temperature, session, deadline)
    raise LLMError(f"Gemini failed: {last}")


_DISCOVERED = []


def _discover(s):
    """When every configured model is out of quota or overloaded, ask the API which
    models this key can use and add a few text models (flash / gemma) not yet tried."""
    _DISCOVERED.append(True)
    try:
        r = s.get(f"{GEMINI_NATIVE}/models?pageSize=200", headers={"x-goog-api-key": LLM_API_KEY}, timeout=15)
        names = [m["name"].split("/")[-1] for m in r.json().get("models", [])
                 if "generateContent" in (m.get("supportedGenerationMethods") or [])]
    except Exception:
        return False
    skip = ("tts", "image", "audio", "live", "embedding", "vision", "thinking-exp", "computer")
    pick = [n for n in names if ("flash" in n or "gemma" in n) and not any(k in n for k in skip) and n not in _models]
    pick.sort(key=lambda n: (0 if "gemma" in n and "27b" in n else 1 if "flash" in n else 2, n))
    for n in pick[:3]:
        _models.append(n)
    if pick:
        ERRORS.append(f"discovered fallback models: {pick[:3]}")
    return bool(pick)


def _quota_file():
    from .config import STATE
    return STATE / "llm_quota.json"


def _quota_day():
    # Google's free-tier daily quotas reset at midnight Pacific time.
    from datetime import datetime
    from zoneinfo import ZoneInfo
    return datetime.now(ZoneInfo("America/Los_Angeles")).date().isoformat()


def _exhausted_today():
    try:
        d = json.load(open(_quota_file()))
        return {m for m, day in d.items() if day == _quota_day()}
    except Exception:
        return set()


def _mark_exhausted(model):
    try:
        try:
            d = json.load(open(_quota_file()))
        except Exception:
            d = {}
        d[model] = _quota_day()
        json.dump(d, open(_quota_file(), "w"))
    except Exception:
        pass


def chat_json(system, user, max_tokens=4000, temperature=0.2, retries=3, session=None, budget_s=100):
    if not available():
        raise LLMError("no LLM key configured")
    deadline = time.monotonic() + budget_s
    if LLM_PROVIDER == "gemini":
        try:
            return _gemini_native(system, user, max_tokens, temperature, session, deadline)
        except LLMError:
            USAGE["failures"] += 1
            raise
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
            r = s.post(f"{LLM_BASE_URL}/chat/completions", json=body, headers=headers, timeout=60)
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
        "model": USAGE.get("model_used") or _models[0],
        "list_price_usd": round(list_cost, 4),
        # Free tier: what we actually pay. Set LLM_FREE_TIER=0 if on a paid key.
        "actual_usd": 0.0 if __import__("os").getenv("LLM_FREE_TIER", "1") == "1" else round(list_cost, 4),
    }
