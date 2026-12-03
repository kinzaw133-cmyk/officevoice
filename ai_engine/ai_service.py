"""Thin client for the AI provider (OpenAI, Anthropic, or Google Gemini) using only the standard library.

API keys are read from environment variables (.env) and never reach the browser.
"""
import json
import os
import urllib.error
import urllib.parse
import urllib.request


class AIServiceError(Exception):
    pass


_PROVIDER_KEYS = {
    "openai": "OPENAI_API_KEY",
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
}


def _provider():
    explicit = os.getenv("AI_PROVIDER", "openai").strip().lower()
    if explicit in _PROVIDER_KEYS and os.getenv(_PROVIDER_KEYS[explicit], "").strip():
        return explicit
    for prov, key_name in _PROVIDER_KEYS.items():
        if os.getenv(key_name, "").strip():
            return prov
    return explicit if explicit in _PROVIDER_KEYS else "openai"


def is_configured():
    key = _PROVIDER_KEYS.get(_provider(), "OPENAI_API_KEY")
    return bool(os.getenv(key, "").strip())


def _post(url, headers, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json", "User-Agent": "OfficeVoice/1.0", **headers})
    try:
        with urllib.request.urlopen(req, timeout=25) as resp:
            return json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        raise AIServiceError(f"AI service returned HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise AIServiceError("Could not reach the AI service") from None


def chat(system, messages, json_mode=False, max_tokens=700):
    if not is_configured():
        raise AIServiceError("AI API key is not configured")
    provider = _provider()
    if provider == "anthropic":
        data = _post("https://api.anthropic.com/v1/messages",
                     {"x-api-key": os.environ["ANTHROPIC_API_KEY"], "anthropic-version": "2023-06-01"},
                     {"model": os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5"), "max_tokens": max_tokens,
                      "system": system, "messages": messages})
        return "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    if provider == "gemini":
        model = urllib.parse.quote(os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip(), safe="")
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        gen_cfg = {"maxOutputTokens": max_tokens}
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        payload = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [
                {"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]}
                for m in messages
            ],
            "generationConfig": gen_cfg,
        }
        data = _post(url, {"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, payload)
        try:
            parts = data["candidates"][0]["content"]["parts"]
            return "".join(p.get("text", "") for p in parts)
        except (KeyError, IndexError, TypeError):
            raise AIServiceError("Unexpected AI response") from None
    payload = {"model": os.getenv("OPENAI_MODEL", "gpt-4o-mini"), "max_completion_tokens": max_tokens,
               "messages": [{"role": "system", "content": system}] + messages}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    data = _post("https://api.openai.com/v1/chat/completions",
                 {"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"]}, payload)
    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError):
        raise AIServiceError("Unexpected AI response") from None


def complete_json(system, messages):
    text = chat(system, messages, json_mode=True)
    try:
        return json.loads(text)
    except ValueError:
        a, b = text.find("{"), text.rfind("}")
        try:
            return json.loads(text[a:b + 1])
        except ValueError:
            raise AIServiceError("AI did not return valid JSON") from None


def complete_text(system, prompt, max_tokens=500):
    return chat(system, [{"role": "user", "content": prompt}], max_tokens=max_tokens).strip()
