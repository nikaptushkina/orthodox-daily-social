"""A small, dependency-free client for the AI that writes the day's texts on GitHub.

Which service and model to use is set in config.json under "ai"; the key is the
AI_API_KEY repository secret (Settings > Secrets and variables > Actions).

    "ai": {"provider": "anthropic", "model": "claude-sonnet-4-5"}
    "ai": {"provider": "openai", "model": "gpt-4.1"}                     # or any OpenAI-compatible
    "ai": {"provider": "openai", "model": "...", "base_url": "https://..."}  # e.g. OpenRouter, Azure, Groq
    "ai": {"provider": "gemini", "model": "gemini-3.5-flash"}

With no key, ask() returns None and the drafts fall back to plain templates,
asking for the saint's or feast's text on the pull request instead.
For offline tests, provider "fake" reads answers from the files in $AI_FAKE_DIR
(one per call: 1.json, 2.json, ...).
"""
import json
import os
import re
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def settings():
    with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
        cfg = json.load(f).get("ai") or {}
    key = os.environ.get("AI_API_KEY", "").strip()
    provider = (os.environ.get("AI_PROVIDER") or cfg.get("provider") or "anthropic").lower()
    model = os.environ.get("AI_MODEL") or cfg.get("model") or ""
    return {"provider": provider, "model": model, "key": key, "base_url": cfg.get("base_url"),
            "max_tokens": int(cfg.get("max_tokens", 6000))}


def available():
    s = settings()
    return s["provider"] == "fake" or bool(s["key"])


def _post(url, headers, body, timeout=180):
    data = json.dumps(body).encode("utf-8")
    last = None
    waits = [15, 30, 60, 90]   # about 3 minutes in all: a busy AI service often recovers within that
    for attempt in range(len(waits) + 1):
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")[:500]
            last = f"HTTP {e.code}: {detail}"
            if e.code not in (408, 429, 500, 502, 503, 504, 529):
                break
        except (urllib.error.URLError, TimeoutError) as e:
            last = str(e)
        if attempt < len(waits):
            time.sleep(waits[attempt])
    raise RuntimeError(f"The AI service did not answer ({last})")


_fake_count = 0


def ask(system, prompt):
    """Send one request; return the reply text, or None when no AI is set up."""
    global _fake_count
    s = settings()
    p = s["provider"]
    if p == "fake":
        _fake_count += 1
        path = os.path.join(os.environ["AI_FAKE_DIR"], f"{_fake_count}.json")
        with open(path, encoding="utf-8") as f:
            return f.read()
    if not s["key"]:
        return None
    if p == "anthropic":
        out = _post("https://api.anthropic.com/v1/messages",
                    {"x-api-key": s["key"], "anthropic-version": "2023-06-01"},
                    {"model": s["model"], "max_tokens": s["max_tokens"], "system": system,
                     "messages": [{"role": "user", "content": prompt}]})
        return "".join(b.get("text", "") for b in out.get("content", []) if b.get("type") == "text")
    if p == "openai":
        base = (s["base_url"] or "https://api.openai.com/v1").rstrip("/")
        out = _post(base + "/chat/completions", {"Authorization": "Bearer " + s["key"]},
                    {"model": s["model"],
                     "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}]})
        return out["choices"][0]["message"]["content"]
    if p == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{s['model']}:generateContent"
        out = _post(url, {"x-goog-api-key": s["key"]},
                    {"systemInstruction": {"parts": [{"text": system}]},
                     "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                     "generationConfig": {"maxOutputTokens": s["max_tokens"], "responseMimeType": "application/json"}})
        return "".join(part.get("text", "") for part in out["candidates"][0]["content"]["parts"])
    raise SystemExit(f"Unknown AI provider {p!r} in config.json (use anthropic, openai or gemini).")


def ask_image(prompt, image_path):
    """Ask about one image (JPEG/PNG/GIF); return the reply text, or None when no AI is set up."""
    import base64
    s = settings()
    if s["provider"] == "fake" or not s["key"]:
        return None
    ext = os.path.splitext(image_path)[1].lower()
    mime = {".png": "image/png", ".gif": "image/gif", ".webp": "image/webp"}.get(ext, "image/jpeg")
    data = base64.b64encode(open(image_path, "rb").read()).decode()
    p = s["provider"]
    if p == "anthropic":
        out = _post("https://api.anthropic.com/v1/messages",
                    {"x-api-key": s["key"], "anthropic-version": "2023-06-01"},
                    {"model": s["model"], "max_tokens": 1000, "messages": [{"role": "user", "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}},
                        {"type": "text", "text": prompt}]}]})
        return "".join(b.get("text", "") for b in out.get("content", []) if b.get("type") == "text")
    if p == "openai":
        base = (s["base_url"] or "https://api.openai.com/v1").rstrip("/")
        out = _post(base + "/chat/completions", {"Authorization": "Bearer " + s["key"]},
                    {"model": s["model"], "messages": [{"role": "user", "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{data}"}}]}]})
        return out["choices"][0]["message"]["content"]
    if p == "gemini":
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{s['model']}:generateContent"
        out = _post(url, {"x-goog-api-key": s["key"]},
                    {"contents": [{"role": "user", "parts": [{"inline_data": {"mime_type": mime, "data": data}},
                                                             {"text": prompt}]}],
                     "generationConfig": {"maxOutputTokens": 4000, "responseMimeType": "application/json"}})
        return "".join(part.get("text", "") for part in out["candidates"][0]["content"]["parts"])
    return None


def ask_json(system, prompt):
    """ask(), then pull the first JSON object out of the reply."""
    text = ask(system, prompt)
    if text is None:
        return None
    text = re.sub(r"^```(?:json)?\s*|\s*```\s*$", "", text.strip())
    start = text.find("{")
    if start < 0:
        raise ValueError("The AI's answer had no JSON in it.")
    obj, _ = json.JSONDecoder().raw_decode(text[start:])
    return obj
