"""Fine surcouche LLM : demande un JSON conforme à un modèle Pydantic.

Fournisseurs : Anthropic (appel d'outil forcé), Gemini (sortie JSON) et OpenAI / ChatGPT (sortie JSON),
selon les clés définies. LLM_PROVIDER force le principal ; si le principal échoue (503, quota...),
les autres fournisseurs disponibles prennent le relais avant d'abandonner.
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

from .. import cancel, config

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


KEYS = {"anthropic": lambda: config.ANTHROPIC_API_KEY, "gemini": lambda: config.GOOGLE_API_KEY,
        "groq": lambda: config.GROQ_API_KEY, "openai": lambda: config.OPENAI_API_KEY,
        "openrouter": lambda: config.OPENROUTER_API_KEY}
# services compatibles OpenAI : (clé, adresse, modèle)
COMPAT = {"openai": lambda: (config.OPENAI_API_KEY, config.OPENAI_BASE_URL, config.OPENAI_MODEL),
          "groq": lambda: (config.GROQ_API_KEY, config.GROQ_BASE_URL, config.GROQ_MODEL),
          "openrouter": lambda: (config.OPENROUTER_API_KEY, config.OPENROUTER_BASE_URL,
                                 (openrouter_models() or ["openrouter/free"])[0])}


def providers() -> list[str]:
    """Fournisseurs disponibles, le principal d'abord (Claude si sa clé est là), puis les secours (Groq, Gemini, OpenAI)."""
    have = [p for p in ("anthropic", "groq", "openrouter", "gemini", "openai") if KEYS[p]()]
    forced = (config.LLM_PROVIDER or "").lower()
    if forced in have:
        have.remove(forced)
        have.insert(0, forced)
    return have


def provider() -> str | None:
    p = providers()
    return p[0] if p else None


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


def _structured_gemini(model: Type[T], system: str, prompt: str, max_tokens: int,
                       models: list[str] | None = None, temperature: float = 0.4) -> T:
    """`models` : liste de modèles à essayer (par défaut GEMINI_MODEL puis ses secours)."""
    import httpx

    schema = _gemini_schema(_inline_refs(model.model_json_schema()))
    body = {
        "systemInstruction": {"parts": [{"text": system}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {"responseMimeType": "application/json", "responseSchema": schema,
                             "maxOutputTokens": max_tokens, "temperature": temperature},
    }
    headers = {"x-goog-api-key": config.GOOGLE_API_KEY}
    models = models or list(dict.fromkeys([config.GEMINI_MODEL] + [m.strip() for m in config.GEMINI_FALLBACK_MODEL.split(",") if m.strip()]))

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
                cancel.sleep(wait)
                continue
            if r.status_code == 400 and "responseSchema" in body["generationConfig"]:
                # schéma refusé : on garde le mode JSON et on décrit le schéma dans la consigne
                log_error(f"gemini {mdl} schéma refusé", r.text[:2000])
                body["generationConfig"].pop("responseSchema")
                body["contents"][0]["parts"][0]["text"] = prompt + "\n\nRéponds en JSON valide conforme à ce schéma :\n" + json.dumps(schema, ensure_ascii=False)
                continue
            if r.status_code in (429, 500, 502, 503, 504) and wait is not None:
                log_error(f"gemini {mdl} HTTP {r.status_code}", r.text[:1000])
                cancel.sleep(wait)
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
                cand = (data.get("candidates") or [{}])[0]
                parts = (cand.get("content") or {}).get("parts")
                reason = cand.get("finishReason")
                if not parts:
                    gc = body["generationConfig"]
                    if reason == "MAX_TOKENS" and gc["maxOutputTokens"] < 32768:
                        # le modèle a épuisé son budget (souvent en réflexion) avant d'écrire : on l'agrandit
                        gc["maxOutputTokens"] = min(gc["maxOutputTokens"] * 2, 32768)
                        log_error(f"gemini {mdl} MAX_TOKENS", f"budget porté à {gc['maxOutputTokens']}")
                        raise RuntimeError("réponse coupée (MAX_TOKENS), nouvel essai avec plus de place")
                    raise RuntimeError(f"réponse vide (finishReason={reason or 'inconnu'})")
                text = "".join(p.get("text", "") for p in parts)
                if reason == "MAX_TOKENS" and body["generationConfig"]["maxOutputTokens"] < 32768:
                    body["generationConfig"]["maxOutputTokens"] = min(body["generationConfig"]["maxOutputTokens"] * 2, 32768)
                return _parse_lenient(model, text)
            except Exception as e:  # noqa: BLE001
                last = e
                log_error(f"gemini {mdl} {model.__name__} invalide", f"{e}\n--- réponse ---\n{text[:20000] or r.text[:5000]}")
    raise RuntimeError(f"Gemini : réponse JSON invalide ou service indisponible ({str(last)[:200]})")


# ---------- Limites de l'offre gratuite de Groq (jetons par minute, entrée + sortie demandée) ----------
GROQ_LIMITS: dict[str, int] = {}  # limite apprise par modèle (« Limit 8000 » dans les erreurs 413/429)
SRC_START, SRC_END = "\n# Sources", "\n# Fin des sources"


def est_tokens(text: str) -> int:
    """Estimation prudente (français + JSON) : ~3 caractères par jeton."""
    return len(text) // 3 + 1


def _join_sources(head: str, rest: list[str], per: int) -> str:
    return head + "".join("\n## " + (c if len(c) <= per else c[:per] + "…") for c in rest)


def fit_prompt(prompt: str, max_chars: int) -> str:
    """Ramène la consigne sous max_chars en raccourcissant les SOURCES (chaque source garde son titre, son
    adresse et son début), jamais les instructions qui suivent. En dernier recours, coupe le milieu."""
    if len(prompt) <= max_chars:
        return prompt
    need = len(prompt) - max_chars
    a = prompt.find(SRC_START)
    b = prompt.find(SRC_END, a + 1) if a >= 0 else -1
    if a >= 0 and b > a:
        chunks = prompt[a:b].split("\n## ")
        head, rest = chunks[0], chunks[1:]
        if rest:
            room = max(0, sum(len(c) for c in rest) - need)
            per = max(120, room // len(rest))
            while True:
                out = prompt[:a] + _join_sources(head, rest, per) + prompt[b:]
                if len(out) <= max_chars or len(rest) <= 3:
                    break
                rest = rest[:-1]  # encore trop long : on garde les premières sources (les plus pertinentes, 3 au moins)
            if len(out) <= max_chars:
                return out
            prompt = out
    # pas de repère : on garde le début et la fin (instructions), on coupe le milieu
    keep_tail = min(len(prompt) // 3, max_chars // 2)
    return prompt[: max(0, max_chars - keep_tail - 20)] + "\n…(raccourci)…\n" + prompt[-keep_tail:]


def groq_budget(mdl: str, system: str, schema: str, max_tokens: int) -> tuple[int, int]:
    """(caractères permis pour la consigne, jetons de sortie) pour tenir sous la limite gratuite du modèle."""
    target = int(GROQ_LIMITS.get(mdl, config.GROQ_TPM) * 0.9)
    out = min(max_tokens, max(2000, int(target * 0.45)))
    fixed = est_tokens(system) + est_tokens(schema) + 60
    return max(2000, (target - out - fixed) * 3), out


def prompt_chars(model: Type[BaseModel], system: str, mdl: str, max_tokens: int) -> int:
    """Place disponible pour une consigne envoyée à Groq (sert aux juges pour dimensionner leur dossier)."""
    schema = json.dumps(_inline_refs(model.model_json_schema()), ensure_ascii=False)
    return groq_budget(mdl, system, schema, max_tokens)[0]


_OR_FREE: list[str] | None = None
OR_SKIP = re.compile(r"guard|embed|vision|-vl\b|coder|tts|whisper|audio|image|ocr|toolcall|\b[0-3](\.\d)?b\b", re.I)
OR_PREFER = ("deepseek", "qwen", "llama-4", "gpt-oss", "glm", "kimi", "mistral", "llama", "gemma")


def openrouter_models() -> list[str]:
    """Modèles OpenRouter essayés dans l'ordre : ceux du .env, puis les meilleurs modèles gratuits du moment
    (GET /models, lu une fois). Le catalogue gratuit change souvent : rien n'est figé dans le code."""
    global _OR_FREE
    if _OR_FREE is None:
        _OR_FREE = []
        try:
            import httpx
            r = httpx.get(f"{config.OPENROUTER_BASE_URL}/models", timeout=15)
            r.raise_for_status()
            free = [m for m in r.json().get("data", []) if str(m.get("id", "")).endswith(":free")
                    and not OR_SKIP.search(m["id"])]
            rank = lambda m: (next((k for k, p in enumerate(OR_PREFER) if p in m["id"].lower()), len(OR_PREFER)),  # noqa: E731
                              -int(m.get("context_length") or 0))
            _OR_FREE = [m["id"] for m in sorted(free, key=rank)][:4]
        except Exception as e:  # noqa: BLE001
            log_error("openrouter liste des modèles", repr(e))
    mine = [m.strip() for m in f"{config.OPENROUTER_MODEL},{config.OPENROUTER_FALLBACK_MODELS}".split(",") if m.strip()]
    return list(dict.fromkeys(mine + _OR_FREE))


def _openai_models(name: str) -> list[str]:
    """Modèles essayés dans l'ordre pour un service compatible OpenAI (Groq : modèle principal puis secours)."""
    if name == "openrouter":
        return openrouter_models()[:3] or ["openrouter/free"]
    if name == "groq":
        extra = [m.strip() for m in config.GROQ_FALLBACK_MODELS.split(",") if m.strip()]
        return list(dict.fromkeys([config.GROQ_MODEL] + extra))
    return [COMPAT[name]()[2]]


def _structured_openai(model: Type[T], system: str, prompt: str, max_tokens: int, name: str = "openai",
                       endpoint: tuple[str, str, str] | None = None, temperature: float | None = None) -> T:
    """Service compatible OpenAI (ChatGPT, Groq...) en mode JSON. Sans `endpoint`, Groq essaie son modèle
    principal puis ses modèles de secours (ex. GPT-OSS 120B vide ou saturé -> Qwen -> GPT-OSS 20B)."""
    if endpoint:
        return _openai_call(model, system, prompt, max_tokens, name, *endpoint, temperature=temperature)
    key, base, _ = COMPAT[name]()
    errors = []
    for mdl in _openai_models(name):
        try:
            out = _openai_call(model, system, prompt, max_tokens, name, key, base, mdl, temperature=temperature)
            if errors:
                log_error(f"{name} secours", f"réponse obtenue avec {mdl}")
            return out
        except Exception as e:  # noqa: BLE001 - modèle suivant
            log_error(f"{name} {mdl} abandonné", repr(e))
            errors.append(f"{mdl}: {str(e)[:100]}")
    raise RuntimeError(f"{name} : réponse invalide ou service indisponible ({' | '.join(errors)[:300]})")


def _openai_call(model: Type[T], system: str, prompt: str, max_tokens: int, name: str,
                 key: str, base: str, mdl: str, temperature: float | None = None) -> T:
    """Un modèle donné, en mode JSON : le schéma est donné dans la consigne, puis validé (lecture tolérante).
    Requête trop grosse pour l'offre gratuite (Groq : jetons par minute) : budget de sortie puis consigne réduits.
    Modèle qui « réfléchit » et rend une réponse vide : réflexion réduite et budget agrandi."""
    import httpx

    schema = json.dumps(_inline_refs(model.model_json_schema()), ensure_ascii=False)
    reasoning = bool(re.search(r"gpt-oss|qwen3|deepseek-r1|o\d", mdl, re.I))
    if reasoning:
        max_tokens = max(max_tokens, 4000)  # la réflexion consomme une partie du budget
    groq = "groq.com" in base
    wanted = max_tokens

    def fit(p: str) -> str:
        """Groq gratuit : la requête (consigne + réponse demandée) doit tenir sous la limite par minute :
        on la dimensionne AVANT l'envoi au lieu d'enchaîner les refus."""
        nonlocal max_tokens
        if not groq:
            return p
        chars, max_tokens = groq_budget(mdl, system, schema, wanted)
        out = fit_prompt(p, chars)
        if len(out) < len(p):
            log_error(f"{name} {mdl} consigne ajustée", f"{len(p)} -> {len(out)} caractères, sortie {max_tokens} jetons")
        return out

    def body(p: str) -> dict:
        b = {"model": mdl,
             "messages": [{"role": "system", "content": system},
                          {"role": "user", "content": p + "\n\nRéponds uniquement en JSON valide conforme à ce schéma :\n" + schema}],
             "response_format": {"type": "json_object"}}
        # Mistral attend max_tokens ; les autres (OpenAI, Groq) max_completion_tokens
        b["max_tokens" if "mistral.ai" in base else "max_completion_tokens"] = max_tokens
        if temperature is not None:
            b["temperature"] = temperature
        if "gpt-oss" in mdl:
            b["reasoning_effort"] = "low"  # sinon la réflexion peut épuiser le budget et la réponse revient vide
        if "qwen" in mdl.lower() and "groq.com" in base:
            b["reasoning_format"] = "hidden"  # Qwen 3 réfléchit : on ne garde que la réponse JSON
        return b

    last: Exception | None = None
    cur = fit(prompt)
    waits = iter((2, 5, 10))
    for _ in range(7):
        try:
            r = httpx.post(f"{base}/chat/completions", json=body(cur), timeout=120,
                           headers={"Authorization": f"Bearer {key}"})
        except httpx.TransportError as e:
            last = e
            w = next(waits, None)
            if w is None:
                break
            cancel.sleep(w)
            continue
        # 413 / « Request too large » : la requête seule dépasse la limite. (« Used N » = quota de la minute en cours :
        # ce n'est pas la taille, on attend plus bas.)
        too_big = r.status_code == 413 or (r.status_code == 429 and re.search(r"too large", r.text, re.I)
                                           and not re.search(r"Used \d+", r.text))
        if too_big:
            last = RuntimeError(f"HTTP {r.status_code} requête trop grosse")
            log_error(f"{name} {mdl} requête trop grosse", r.text[:600])
            m = re.search(r"Limit (\d+), Requested (\d+)", r.text)
            over = int(m.group(2)) - int(m.group(1)) if m else None
            if groq:
                # limite apprise pour ce modèle (resserrée si l'estimation était optimiste) : consigne recalculée
                lim = int(m.group(1)) if m else GROQ_LIMITS.get(mdl, config.GROQ_TPM)
                prev = GROQ_LIMITS.get(mdl)
                GROQ_LIMITS[mdl] = int(min(lim, prev or lim) * 0.85)
                cur = fit(cur)
                continue
            # 1) moins de place réservée à la réponse (jamais sous 2500), 2) consigne raccourcie par la fin
            if max_tokens > 2500:
                cut = over + 200 if over else max_tokens // 2
                max_tokens = max(2500, max_tokens - cut)
                over = (over - cut) if over else None
                if over is not None and over <= 0:
                    continue
            if len(cur) > 3000:
                keep = 1 - min(0.6, ((over or 0) * 4 + 1500) / len(cur)) if over else 0.55
                cur = fit_prompt(cur, int(len(cur) * keep))  # sources raccourcies, consigne gardée
                continue
            break
        if r.status_code in (429, 500, 502, 503, 504):
            last = RuntimeError(f"HTTP {r.status_code}" + (" quota" if r.status_code == 429 else ""))
            log_error(f"{name} {mdl} HTTP {r.status_code}", r.text[:1000])
            w = next(waits, None)
            if w is None:
                break
            try:  # quota par minute : Groq indique combien de secondes attendre
                m = re.search(r"try again in ([\d.]+)s", r.text)
                w = max(w, min(30.0, float(r.headers.get("retry-after") or (m.group(1) if m else 0))))
            except ValueError:
                pass
            cancel.sleep(w)
            continue
        if r.status_code >= 400:
            log_error(f"{name} {mdl} HTTP {r.status_code}", r.text[:2000])
            raise RuntimeError(f"{name} HTTP {r.status_code} : {r.text[:150]}")
        choice = (r.json().get("choices") or [{}])[0]
        text = (choice.get("message") or {}).get("content") or ""
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()  # réflexion éventuelle laissée dans la réponse
        if not text:
            reason = choice.get("finish_reason")
            last = RuntimeError(f"réponse vide (finish_reason={reason})")
            log_error(f"{name} {mdl} réponse vide", f"finish_reason={reason}")
            if reason == "length" and max_tokens < 16000:
                # budget épuisé (souvent en réflexion) : on l'agrandit ; chez Groq, la consigne est raccourcie d'autant
                wanted = max_tokens = min(max_tokens * 2, 16000)
                if groq:
                    lim = int(GROQ_LIMITS.get(mdl, config.GROQ_TPM) * 0.9)
                    max_tokens = min(wanted, int(lim * 0.7))
                    cur = fit_prompt(cur, max(2000, (lim - max_tokens - est_tokens(system + schema)) * 3))
                continue
            if next(waits, None) is None:
                break
            continue
        try:
            return _parse_lenient(model, text)
        except Exception as e:  # noqa: BLE001
            last = e
            log_error(f"{name} {model.__name__} invalide", f"{e}\n--- réponse ---\n{text[:20000]}")
            if next(waits, None) is None:
                break
    raise RuntimeError(f"{mdl} : {str(last)[:200] if last else 'pas de réponse'}")


def _structured_anthropic(model: Type[T], system: str, prompt: str, max_tokens: int, tool_name: str = "submit",
                         mdl: str | None = None, effort: str | None = None) -> T:
    """Claude : la réponse arrive comme appel de l'outil « submit » (schéma Pydantic) ; si le modèle répond en
    texte, le JSON est lu de façon tolérante. Consigne raccourcie et consigne système en cache pour le coût."""
    import anthropic

    client = anthropic.Anthropic(api_key=config.ANTHROPIC_API_KEY, max_retries=3)
    schema = _inline_refs(model.model_json_schema())
    prompt = fit_prompt(prompt, config.ANTHROPIC_MAX_CHARS)
    msg = client.messages.create(
        model=mdl or config.LLM_MODEL,
        max_tokens=min(max_tokens, 16000),
        system=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
        tools=[{"name": tool_name, "description": f"Renvoie le résultat ({model.__name__}) au format demandé.",
                "input_schema": schema}],
        # les modèles récents refusent l'appel d'outil forcé : on le demande dans la consigne
        tool_choice={"type": "auto"},
        output_config={"effort": effort or config.ANTHROPIC_EFFORT},
        messages=[{"role": "user", "content": prompt + f"\n\nRéponds uniquement en appelant l'outil « {tool_name} »."}],
    )
    if msg.stop_reason == "refusal":
        raise RuntimeError(f"Claude a refusé la demande ({getattr(msg.stop_details, 'category', None)})")
    for block in msg.content:
        if block.type == "tool_use" and block.name == tool_name:
            return model.model_validate(block.input)
    text = "".join(b.text for b in msg.content if b.type == "text")
    if text.strip():
        return _parse_lenient(model, text)
    raise RuntimeError(f"Claude : pas de réponse exploitable (stop_reason={msg.stop_reason})")


LAST_PROVIDER: contextvars.ContextVar[str | None] = contextvars.ContextVar("llm_last_provider", default=None)


def structured(model: Type[T], system: str, prompt: str, max_tokens: int = 8000, tool_name: str = "submit") -> T:
    """Essaie le fournisseur principal, puis les autres disponibles (ex. Gemini en 503 -> ChatGPT)."""
    errors = []
    for p in providers():
        try:
            if p == "gemini":
                out = _structured_gemini(model, system, prompt, max_tokens)
            elif p in COMPAT:
                out = _structured_openai(model, system, prompt, max_tokens, name=p)
            else:
                out = _structured_anthropic(model, system, prompt, max_tokens, tool_name)
            LAST_PROVIDER.set(p)
            return out
        except Exception as e:  # noqa: BLE001 - on passe au fournisseur suivant
            log_error(f"{p} abandonné", repr(e))
            errors.append(f"{p}: {str(e)[:120]}")
    raise RuntimeError(" | ".join(errors) or "aucune clé IA")
