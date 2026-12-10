"""Outils en ligne de commande pour le serveur MCP GoodBarber.

  python gb_mcp.py login              connexion OAuth (navigateur), puis liste des apps
  python gb_mcp.py status             adresse du serveur et présence des jetons (sans réseau)
  python gb_mcp.py apps               apps couvertes par la connexion
  python gb_mcp.py tools              liste des outils + schémas -> runs/mcp_tools.json
  python gb_mcp.py app                pages, menu et blocs de l'app (GOODBARBER_APP_ID)
  python gb_mcp.py publish <run_id>   pousse runs/<run_id>/app_plan.json dans GoodBarber
  python gb_mcp.py call <outil> '<json>'   appel brut d'un outil, pour déboguer
"""
import json
import sys

from gbgen import cache, config
from gbgen.goodbarber.mcp_client import GoodBarberMCP, has_credentials, run_async, token_file
from gbgen.models import AppPlan


def show(x):
    print(x if isinstance(x, str) else json.dumps(x, indent=2, ensure_ascii=False))


async def main(argv):
    cmd = argv[0] if argv else "login"
    if cmd == "login":
        from gbgen.goodbarber import mcp_client
        mcp_client.INTERACTIVE = True  # seule commande qui ouvre le navigateur
        # repartir de zéro : un jeton expiré ou refusé ne doit pas bloquer la reconnexion
        try:
            d = json.loads(token_file().read_text(encoding="utf-8"))
            d.pop("tokens", None)
            token_file().write_text(json.dumps(d, indent=2), encoding="utf-8")
        except Exception:
            pass
    if cmd == "status":
        print(f"Serveur : {config.GOODBARBER_MCP_URL}\nFichier de jetons : {token_file()}\n"
              f"Jetons présents : {'oui' if has_credentials() else 'non'}")
        return
    if cmd not in ("login", "apps", "tools", "app", "call"):
        print(__doc__)
        return
    async with GoodBarberMCP(log=print) as gb:
        if cmd in ("login", "apps"):
            if cmd == "login":
                if has_credentials():
                    print(f"Connecté à {config.GOODBARBER_MCP_URL}. Jetons enregistrés dans {token_file()}")
                else:
                    print(f"ATTENTION : aucun jeton enregistré dans {token_file()}, la connexion a échoué.")
            ok, data = await gb.call("myapp_get_app", {})
            show(data)
        elif cmd == "tools":
            out = config.RUNS_DIR / "mcp_tools.json"
            out.write_text(json.dumps(gb.tools, indent=2, ensure_ascii=False), encoding="utf-8")
            print(f"{len(gb.tools)} outils : {', '.join(gb.tools)}\nSchémas : {out}")
        elif cmd == "app":
            args = {"app": config.GOODBARBER_APP_ID} if config.GOODBARBER_APP_ID and not config.GOODBARBER_MCP_PER_APP else {}
            ok, data = await gb.call("myapp_get_app", args)
            show(data)
        elif cmd == "call":
            ok, data = await gb.call(argv[1], json.loads(argv[2]) if len(argv) > 2 else {})
            print("OK" if ok else "ÉCHEC")
            show(data)
        else:
            print(__doc__)


if __name__ == "__main__":
    if sys.argv[1:2] == ["publish"]:
        # publish est synchrone (l'adaptateur gère sa propre boucle asyncio)
        from gbgen.goodbarber import McpAdapter
        plan = AppPlan.model_validate(cache.load(sys.argv[2], "app_plan"))
        res = McpAdapter().publish(plan, log=print)
        cache.save(sys.argv[2], "goodbarber_result", res)
        print("\nAperçu :", res.get("preview_url"))
    else:
        run_async(main(sys.argv[1:]))
