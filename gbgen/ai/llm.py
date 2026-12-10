"""Fine surcouche LLM : demande un JSON conforme à un modèle Pydantic.

Deux fournisseurs : Anthropic (appel d'outil forcé) si ANTHROPIC_API_KEY est défini,
sinon Gemini (sortie JSON) si GOOGLE_API_KEY est défini. LLM_PROVIDER force le choix.
"""
from __future__ import annotations

import contextvars
import copy
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Type, TypeVar

from pydantic import BaseModel

from .. import config

T = TypeVar("T", bound=BaseModel)

# fichier où consigner les erreurs complètes de l'IA (runs/<id>/llm_errors.log), fixé par le pipeline
ERROR_LOG: contextvars.ContextVar[Path | None] = contextvars.ContextVar("llm_error_log", default=None)


def log_error(where: str, detail: str) -> None:
    p = ERROR_LOG.get()
    if p is None:
        return
    try:
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"--- {datetime.now().isoformat(timespec='seconds')} {where}\n{detail}\n\n")
    except OSError:
        pass


def _parse_lenient(model: Type[T], text: str) -> T:
    """Valide la réponse ; sinon tente une lecture tolérante (blocs ```json, éléments de liste invalides écartés)."""
    try:
        return model.model_validate_json(text)
    except Exception as first:  # noqa: BLE001
        m = re.search(r"\{.*\}", text, re.S)
        if not m:
            raise first
        obj = json.loads(m.group(0))
        try:
            return model.model_validate(obj)
        except Exception:  # noqa: BLE001
            pass
        # listes d'objets : on garde les éléments valides (ex. une section mal formée parmi 7)
        for name, field in model.model_fields.items():
            item_t = getattr(field.annotation, "__args__", [None])[0]
            if isinstance(obj.get(name), list) and isinstance(item_t, type) and issubclass(item_t, BaseModel):
                kept = []
                for it in obj[name]:
                    if isinstance(it, dict) and "type" in it and "type" in item_t.model_fields:
                        ann = item_t.model_fields["type"].annotation
                        vals = {e.value for e in ann} if isinstance(ann, type) and hasattr(ann, "__members__") else None
                        if vals and it["type"] not in vals:
                            it["type"] = "custom_page"  # type inconnu -> simple page
                    if isinstance(it, dict) and isinstance(it.get("items"), list):
                        it["items"] = [x for x in it["items"] if isinstance(x, dict) and x.get("title")]
                    try:
                        kept.append(item_t.model_validate(it))
                    except Exception:  # noqa: BLE001
                        continue
                if kept:
                    obj[name] = kept
        return model.model_validate(obj)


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
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema,
                             "maxOutputTokens": max_tokens, "temperature": 0.4},
    }
    headers = {"x-goog-api-key": config.GOOGLE_API_KEY}
    models = list(dict.fromkeys([config.GEMINI_MODEL] + [m.strip() for m in config.GEMINI_FALLBACK_MODEL.split(",") if m.strip()]))

    def post(mdl: str):
        """Appel avec deux nouvelles tentatives sur surcharge (429/5xx) : 2 s puis 5 s, puis modèle suivant."""
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{mdl}:generateContent"
        for wait in (2, 5, None):
            try:
                r = httpx.post(url, json=body, headers=headers, timeout=90)
            except httpx.TransportError as e:
                if wait is None:
                    raise
                log_error(f"gemini {mdl} réseau", repr(e))
                time.sleep(wait)
                continue
            if r.status_code == 400 and "responseSchema" in body["generationConfig"]:
                # schéma refusé : on garde le mode JSON et on décrit le schéma dans la consigne
                log_error(f"gemini {mdl} schéma refusé", r.text[:2000])
                body["generationConfig"].pop("responseSchema")
                body["contents"][0]["parts"][0]["text"] = prompt + "\n\nRéponds en JSON valide conforme à ce schéma :\n" + json.dumps(schema, ensure_ascii=False)
                continue
            if r.status_code in (429, 500, 502, 503, 504) and wait is not None:
                log_error(f"gemini {mdl} HTTP {r.status_code}", r.text[:1000])
                time.sleep(wait)
                continue
            return r
        return r

    last: Exception | None = None
    for mdl in models:  # modèle principal, puis modèle de secours
        for _ in range(2):  # une nouvelle tentative si le JSON est invalide (sinon modèle suivant)
            try:
                r = post(mdl)
                r.raise_for_status()
            except Exception as e:  # noqa: BLE001
                last = e
                log_error(f"gemini {mdl} échec", repr(e))
                break  # on passe au modèle de secours
            text = ""
            try:
                data = r.json()
                text = "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])
                return _parse_lenient(model, text)
            except Exception as e:  # noqa: BLE001
                last = e
                log_error(f"gemini {mdl} {model.__name__} invalide", f"{e}\n--- réponse ---\n{text[:20000] or r.text[:5000]}")
    raise RuntimeError(f"Gemini : réponse JSON invalide ou service indisponible ({str(last)[:200]})")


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
