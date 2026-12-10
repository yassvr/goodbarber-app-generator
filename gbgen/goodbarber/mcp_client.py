"""Client MCP GoodBarber (Streamable HTTP + OAuth 2.1).

Serveur : https://mcp.goodbarber.dev/v2/mcp (spécification vérifiée sur la server card
https://mcp.goodbarber.dev/.well-known/mcp/server-card.json).

Authentification : OAuth 2.1 avec enregistrement dynamique du client et PKCE.
Au premier appel, le navigateur s'ouvre sur la page d'autorisation GoodBarber : on y colle la
**clé Public API** de l'app (back-office > Public API / serveur MCP), on valide, et GoodBarber
redirige vers un petit serveur local (http://127.0.0.1:<port>/callback) qui récupère le code.
Les jetons sont ensuite stockés dans GOODBARBER_TOKEN_FILE et réutilisés (rafraîchis tout seuls).

Outils utilisés (34 au total sur le serveur) :
- myapp_get_app / myapp_add / myapp_change / myapp_get_preview / myapp_propose / myapp_create
  : structure de l'app (pages, menu, couleurs, polices, nom).
- content_get / content_add : contenu (articles, événements, lieux, photos, vidéos, pages À propos).
"""
from __future__ import annotations

import asyncio
import html
import json
import time
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from .. import cancel, config


def token_file() -> Path:
    return Path(config.GOODBARBER_TOKEN_FILE)


def has_credentials() -> bool:
    """Vrai si une connexion OAuth a déjà été faite (jetons enregistrés)."""
    try:
        data = json.loads(token_file().read_text(encoding="utf-8"))
        return bool(data.get("tokens", {}).get("access_token"))
    except Exception:
        return False


# ---------- Stockage des jetons (fichier JSON local, jamais commité) ----------
class FileTokenStorage:
    def __init__(self, path: Path):
        self.path = path

    def _read(self) -> dict:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {}

    def _write(self, data: dict) -> None:
        self.path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    async def get_tokens(self):
        from mcp.shared.auth import OAuthToken
        t = self._read().get("tokens")
        return OAuthToken.model_validate(t) if t else None

    async def set_tokens(self, tokens) -> None:
        d = self._read()
        d["tokens"] = tokens.model_dump(mode="json", exclude_none=True)
        d["obtained_at"] = time.time()  # pour savoir quand le jeton expire (expires_in est relatif)
        self._write(d)

    async def get_client_info(self):
        from mcp.shared.auth import OAuthClientInformationFull
        c = self._read().get("client")
        return OAuthClientInformationFull.model_validate(c) if c else None

    async def set_client_info(self, client_info) -> None:
        d = self._read()
        d["client"] = client_info.model_dump(mode="json", exclude_none=True)
        self._write(d)


# ---------- Récupération du code OAuth via un serveur HTTP local ----------
class _CallbackServer:
    def __init__(self, port: int):
        self.port = port
        self.result: dict[str, str] = {}
        self.done = threading.Event()

    def start(self) -> None:
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                u = urlparse(self.path)
                # Le navigateur demande aussi /favicon.ico : on ignore tout sauf /callback,
                # sinon cette requête écrase le code OAuth reçu juste avant.
                if u.path.rstrip("/") != "/callback" or outer.done.is_set():
                    self.send_response(404)
                    self.end_headers()
                    return
                q = parse_qs(u.query)
                outer.result = {k: v[0] for k, v in q.items()}
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                msg = ("Code GoodBarber reçu, retournez dans le terminal pour voir le résultat."
                       if "code" in q else f"Erreur OAuth : {html.escape(str(outer.result))}")
                self.wfile.write(f"<html><body><h2>{msg}</h2></body></html>".encode("utf-8"))
                outer.done.set()

            def log_message(self, *_):
                pass

        self.httpd = HTTPServer(("127.0.0.1", self.port), Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def stop(self) -> None:
        try:
            self.httpd.shutdown()
        except Exception:
            pass


def _messages(e: BaseException) -> str:
    out = [str(e)] + [_messages(x) for x in (getattr(e, "exceptions", None) or [])]
    if e.__cause__:
        out.append(_messages(e.__cause__))
    return " | ".join(out)


def forget_client() -> None:
    """Efface l'enregistrement du client OAuth et les jetons (ils seront recréés au prochain login)."""
    try:
        token_file().unlink()
    except FileNotFoundError:
        pass


# Seul « python gb_mcp.py login » ouvre le navigateur. Ailleurs (API web, pipeline), une connexion
# expirée échoue tout de suite avec un message clair au lieu d'attendre une page que personne ne voit.
INTERACTIVE = False
LOGIN_HINT = "Connexion GoodBarber expirée : lance python gb_mcp.py login"


async def _token_endpoint(client) -> str:
    """Point d'émission des jetons, lu dans les métadonnées OAuth du serveur."""
    from urllib.parse import urlparse as _up
    u = _up(config.GOODBARBER_MCP_URL)
    base = f"{u.scheme}://{u.netloc}"
    try:
        r = await client.get(f"{base}/.well-known/oauth-protected-resource{u.path}")
        auth = r.json()["authorization_servers"][0].rstrip("/")
        au = _up(auth)
        r = await client.get(f"{au.scheme}://{au.netloc}/.well-known/oauth-authorization-server{au.path}")
        return r.json()["token_endpoint"]
    except Exception:
        return f"{base}/v2/token"


async def refresh_if_needed(log=lambda *_: None) -> None:
    """Le SDK ne connaît pas l'âge d'un jeton relu sur disque : il l'envoie même expiré, reçoit 401 et
    relance une connexion complète. On rafraîchit donc nous-mêmes un jeton expiré (ou presque) avant."""
    import httpx
    path = token_file()
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return
    tok, client = d.get("tokens") or {}, d.get("client") or {}
    exp = tok.get("expires_in")
    age = time.time() - float(d.get("obtained_at") or path.stat().st_mtime)
    if not tok.get("access_token") or (exp and age < float(exp) - 120) or (not exp and age < 3000):
        return
    if not tok.get("refresh_token") or not client.get("client_id"):
        raise RuntimeError(LOGIN_HINT)
    async with httpx.AsyncClient(timeout=20) as c:
        url = await _token_endpoint(c)
        r = await c.post(url, data={"grant_type": "refresh_token", "refresh_token": tok["refresh_token"],
                                    "client_id": client["client_id"], "resource": config.GOODBARBER_MCP_URL})
    if r.status_code != 200:
        if "invalid_client" in r.text or "redirect_uri" in r.text or "invalid_grant" in r.text:
            forget_client()  # client ou jeton oublié par GoodBarber : le prochain login repart de zéro
        raise RuntimeError(f"{LOGIN_HINT} (rafraîchissement refusé : HTTP {r.status_code})")
    new = r.json()
    new.setdefault("refresh_token", tok["refresh_token"])
    d["tokens"], d["obtained_at"] = new, time.time()
    path.write_text(json.dumps(d, indent=2), encoding="utf-8")
    log("  jeton GoodBarber rafraîchi")


def _redirect_uri() -> str:
    return f"http://127.0.0.1:{config.GOODBARBER_OAUTH_PORT}/callback"


def _make_auth(log):
    from mcp.client.auth import OAuthClientProvider
    from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata

    cb = _CallbackServer(config.GOODBARBER_OAUTH_PORT)

    async def redirect_handler(url: str) -> None:
        if not INTERACTIVE:
            raise RuntimeError(LOGIN_HINT)
        cb.start()
        log("  OAuth : ouvrez cette page, collez la clé Public API de l'app et validez :")
        log(f"  {url}")
        try:
            webbrowser.open(url)
        except Exception:
            pass

    async def callback_handler():
        # attend la redirection du navigateur (5 minutes max)
        ok = await asyncio.to_thread(cb.done.wait, 300)
        cb.stop()
        if not ok or "code" not in cb.result:
            err = json.dumps(cb.result)
            if any(w in err for w in ("redirect_uri", "invalid_client", "unauthorized_client")):
                forget_client()
                raise RuntimeError("GoodBarber ne reconnaît plus ce client OAuth : il a été effacé, relance "
                                   "python gb_mcp.py login")
            raise RuntimeError(f"OAuth GoodBarber annulé ou expiré : {cb.result or 'pas de réponse'}")
        return AuthorizationCodeResult(code=cb.result["code"], state=cb.result.get("state"),
                                       iss=cb.result.get("iss"))

    meta = OAuthClientMetadata(
        client_name="GoodBarber App Generator",
        redirect_uris=[_redirect_uri()],
        grant_types=["authorization_code", "refresh_token"],
        response_types=["code"],
        token_endpoint_auth_method="none",
        scope="myapp:read myapp:write",
    )
    return OAuthClientProvider(
        server_url=config.GOODBARBER_MCP_URL,
        client_metadata=meta,
        storage=FileTokenStorage(token_file()),
        redirect_handler=redirect_handler,
        callback_handler=callback_handler,
    )


# ---------- Lecture tolérante des réponses ----------
def _unwrap(p: Any) -> Any:
    """Le serveur renvoie {"status": "ok", ..., "text": "<json en texte>"} (ou {"result": "..."}) :
    on décode ce texte et on le fusionne avec le reste."""
    for _ in range(3):
        if isinstance(p, dict) and len(p) == 1 and isinstance(next(iter(p.values())), str):
            p = next(iter(p.values()))
        if isinstance(p, str) and p.strip()[:1] in ("{", "["):
            try:
                p = json.loads(p)
                continue
            except Exception:
                pass
        if isinstance(p, dict) and isinstance(p.get("text"), str) and p["text"].strip()[:1] in ("{", "["):
            try:
                inner = json.loads(p["text"])
            except Exception:
                break
            rest = {k: v for k, v in p.items() if k != "text"}
            p = {**rest, **inner} if isinstance(inner, dict) else {**rest, "items": inner}
            continue
        break
    return p


def payload_of(res: Any) -> Any:
    """Renvoie le contenu utile d'un CallToolResult : JSON structuré si possible, sinon le texte."""
    sc = getattr(res, "structuredContent", None) or getattr(res, "structured_content", None)
    if sc:
        return _unwrap(sc)
    texts = [getattr(c, "text", "") for c in (getattr(res, "content", None) or []) if getattr(c, "text", None)]
    return _unwrap("\n".join(texts))


def text_of(res: Any) -> str:
    p = payload_of(res)
    return p if isinstance(p, str) else json.dumps(p, ensure_ascii=False)


class GoodBarberMCP:
    """Session MCP asynchrone. Utilisation :

        async with GoodBarberMCP(log) as gb:
            ok, data = await gb.call("myapp_get_app", {})
    """

    def __init__(self, log=lambda *_: None):
        self.log = log
        self._stack = None
        self.client = None
        self.tools: dict[str, dict] = {}

    async def __aenter__(self):
        from contextlib import AsyncExitStack

        from mcp import Client
        from mcp.client.streamable_http import streamable_http_client
        from mcp.shared._httpx_utils import create_mcp_http_client

        if not INTERACTIVE:
            await refresh_if_needed(self.log)
        self._stack = AsyncExitStack()
        try:
            http = await self._stack.enter_async_context(create_mcp_http_client(auth=_make_auth(self.log)))
            self.client = await self._stack.enter_async_context(
                Client(streamable_http_client(config.GOODBARBER_MCP_URL, http_client=http)))
        except BaseException as e:
            await self._stack.aclose()
            txt = _messages(e)
            if any(w in txt for w in ("invalid_client", "redirect_uri", "unauthorized_client")):
                forget_client()  # client OAuth oublié par GoodBarber : on le recrée au prochain login
                raise RuntimeError(f"{LOGIN_HINT} (client OAuth effacé, il sera recréé)") from e
            raise
        lt = await self.client.list_tools()
        self.tools = {t.name: (t.inputSchema if hasattr(t, "inputSchema") else {}) for t in lt.tools}
        return self

    async def __aexit__(self, *exc):
        if self._stack:
            await self._stack.aclose()

    async def call(self, name: str, args: dict | None = None) -> tuple[bool, Any]:
        """Appelle un outil. Renvoie (ok, payload). Les refus « Refused (<code>): ... » sont des ok=False."""
        cancel.check()  # bouton « Arrêter » : pas de nouvel appel GoodBarber
        if self.tools and name not in self.tools:
            return False, f"outil {name} absent de ce serveur (famille de produit non couverte ?)"
        try:
            res = await self.client.call_tool(name, args or {})
        except Exception as e:  # erreur réseau / protocole
            return False, f"{type(e).__name__}: {e}"
        p = payload_of(res)
        bad = bool(getattr(res, "isError", False) or getattr(res, "is_error", False))
        if isinstance(p, str) and p.lstrip().startswith("Refused"):
            bad = True
        if isinstance(p, dict) and p.get("status") == "error":
            bad = True
        if DEBUG_LOG is not None:  # trace brute pour le débogage (runs/<id>/mcp_debug.json)
            DEBUG_LOG.append({"tool": name, "args": args, "ok": not bad, "answer": p})
        return not bad, p


DEBUG_LOG: list | None = None


def run_async(coro):
    """Lance une coroutine depuis du code synchrone (pipeline, thread de l'API)."""
    return asyncio.run(coro)
