"""Fine surcouche LLM : demande un JSON conforme à un modèle Pydantic.

Deux fournisseurs : Anthropic (appel d'outil forcé) si ANTHROPIC_API_KEY est défini,
sinon Gemini (sortie JSON) si GOOGLE_API_KEY est défini. LLM_PROVIDER force le choix.
"""
from __future__ import annotations

import copy
import json
from typing import Type, TypeVar

from pydantic import BaseModel

from .. import config

T = TypeVar("T", bound=BaseModel)


def provider() -> str | None:
    forced = (config.LLM_PROVIDER or "").lower()
    if forced in ("anthropic", "gemini"):
        return forced if (config.ANTHROPIC_API_KEY if forced == "anthropic" else config.GOOGLE_API_KEY) else None
    if config.ANTHROPIC_API_KEY:
        return "anthropic"
    if config.GOOGLE_API_KEY:
        return "gemini"
    return None


def available() -> bool:
    return provider() is not None


def _inline_refs(schema: dict) -> dict:
    """Résout $ref/$defs pour que le schéma de l'outil soit autonome."""
    defs = schema.pop("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                name = node["$ref"].split("/")[-1]
                return walk(copy.deepcopy(defs[name]))
            return {k: walk(v) for k, v in node.items() if k != "title"}
        if isinstance(node, list):
            return [walk(x) for x in node]
        return node

    return walk(schema)


def _gemini_schema(node):
    """Gemini n'accepte qu'un sous-ensemble d'OpenAPI : pas de default/anyOf null, types simples."""
    if isinstance(node, list):
        return [_gemini_schema(x) for x in node]
    if not isinstance(node, dict):
        return node
    node = {k: v for k, v in node.items() if k not in ("default", "title", "additionalProperties", "examples")}
    if "anyOf" in node:  # Optional[X] -> X nullable
        opts = [o for o in node.pop("anyOf") if o.get("type") != "null"]
        base = _gemini_schema(opts[0]) if opts else {"type": "string"}
        node = {**base, **{k: v for k, v in node.items()}, "nullable": True}
    if "const" in node:
        node["enum"] = [node.pop("const")]
    return {k: _gemini_schema(v) for k, v in node.items()}


def _structured_gemini(model: Type[T], system: str, prompt: str, max_tokens: int) -> T:
    import httpx

    schema = _gemini_schema(_inline_refs(model.model_json_schema()))
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{config.GEMINI_MODEL}:generateContent"
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema,
                             "maxOutputTokens": max_tokens, "temperature": 0.4},
    }
    last = None
    for attempt in range(2):  # une nouvelle tentative si le JSON est invalide
        r = httpx.post(url, json=body, headers={"x-goog-api-key": config.GOOGLE_API_KEY}, timeout=180)
        if r.status_code == 400 and "responseSchema" in body["generationConfig"]:
            # schéma refusé : on garde le mode JSON et on décrit le schéma dans la consigne
            body["generationConfig"].pop("responseSchema")
            body["contents"][0]["parts"][0]["text"] = prompt + "\n\nRéponds en JSON valide conforme à ce schéma :\n" + json.dumps(schema, ensure_ascii=False)
            r = httpx.post(url, json=body, headers={"x-goog-api-key": config.GOOGLE_API_KEY}, timeout=180)
        r.raise_for_status()
        data = r.json()
        try:
            text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
            return model.model_validate_json(text)
        except Exception as e:  # noqa: BLE001
            last = e
    raise RuntimeError(f"Gemini : réponse JSON invalide ({last})")


def structured(model: Type[T], system: str, prompt: str, max_tokens: int = 8000, tool_name: str = "submit") -> T:
    if provider() == "gemini":
        return _structured_gemini(model, system, prompt, max_tokens)
    import anthropic

    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY)
    schema = _inline_refs(model.model_json_schema())
    msg = client.messages.create(
        model=config.LLM_MODEL,
        max_tokens=max_tokens,
        system=system,
        tools=[{"name": tool_name, "description": f"Submit the {model.__name__}", "input_schema": schema}],
        tool_choice={"type": "tool", "name": tool_name},
        messages=[{"role": "user", "content": prompt}],
    )
    for block in msg.content:
        if block.type == "tool_use":
            return model.model_validate(block.input)
    raise RuntimeError(f"LLM returned no tool call (stop_reason={msg.stop_reason})")
