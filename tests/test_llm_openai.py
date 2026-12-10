"""Service compatible OpenAI (Groq) hors ligne : requête trop grosse, réponse vide, modèle de secours."""
import json

import httpx
from pydantic import BaseModel

from gbgen import config
from gbgen.ai import llm


class Out(BaseModel):
    ok: bool


def _resp(code, payload):
    return httpx.Response(code, text=payload if isinstance(payload, str) else json.dumps(payload),
                          request=httpx.Request("POST", "http://x"))


def _content(text, reason="stop"):
    return {"choices": [{"message": {"content": text}, "finish_reason": reason}]}


def test_groq_too_big_then_empty_then_fallback(monkeypatch):
    monkeypatch.setattr(config, "GROQ_API_KEY", "k")
    monkeypatch.setattr(config, "GROQ_MODEL", "openai/gpt-oss-120b")
    monkeypatch.setattr(config, "GROQ_FALLBACK_MODELS", "qwen/qwen3.8-27b,openai/gpt-oss-20b")
    monkeypatch.setattr(llm.time, "sleep", lambda *_: None)
    calls = []

    def post(url, json=None, **kw):
        calls.append((json["model"], json.get("max_completion_tokens"), len(json["messages"][1]["content"])))
        if json["model"] == "openai/gpt-oss-120b":
            if len(calls) == 1:
                return _resp(413, '{"error":{"message":"Request too large on tokens per minute (TPM): Limit 8000, Requested 11000"}}')
            return _resp(200, _content(None, "stop"))  # réponse vide
        assert json.get("reasoning_format") == "hidden"
        return _resp(200, _content('<think>hmm</think>{"ok": true}'))
    monkeypatch.setattr(httpx, "post", post)
    out = llm._structured_openai(Out, "sys", "x" * 20000, 8000, name="groq")
    assert out.ok
    assert calls[1][1] < 8000  # budget de sortie réduit après le 413
    assert calls[-1][0] == "qwen/qwen3.8-27b"


def test_length_doubles_budget(monkeypatch):
    monkeypatch.setattr(llm.time, "sleep", lambda *_: None)
    seen = []

    def post(url, json=None, **kw):
        seen.append(json["max_completion_tokens"])
        return _resp(200, _content(None, "length") if len(seen) == 1 else _content('{"ok": true}'))
    monkeypatch.setattr(httpx, "post", post)
    assert llm._structured_openai(Out, "s", "p", 3000, name="j", endpoint=("k", "http://g", "openai/gpt-oss-120b")).ok
    assert seen == [4000, 8000]
