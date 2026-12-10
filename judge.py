"""Fait noter un run par le panel de juges IA gratuits (LLM-as-a-judge), sans corriger le plan.

Le contrôle avec corrections a lieu dans le pipeline, avant chaque publication (étape 5).

  python judge.py <run_id>                        tous les juges disponibles
  python judge.py <run_id> --judges llama,mistral  seulement certains juges
  python judge.py --list                          juges configurés et clés manquantes
  python judge.py --last                          le run le plus récent
"""
import argparse
import json

from gbgen import config
from gbgen.judge import CRITERIA, judge_run, panel

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("run_id", nargs="?")
    ap.add_argument("--judges", help="ex. gemini,llama,mistral,gptoss")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--last", action="store_true", help="juge le dernier run")
    a = ap.parse_args()
    only = [j.strip() for j in a.judges.split(",")] if a.judges else None
    if a.list:
        for j in panel(only):
            print(f"{'✓' if j['available'] else '✕'} {j['id']:8} {j['label']:24} {j['model']}"
                  + ("" if j["available"] else f"   (ajoutez {j['key']} dans .env)"))
        raise SystemExit
    rid = a.run_id
    if a.last:
        runs = sorted((d for d in config.RUNS_DIR.iterdir() if (d / "app_plan.json").exists()),
                      key=lambda d: (d / "app_plan.json").stat().st_mtime)
        rid = runs[-1].name if runs else None
    if not rid:
        ap.error("donnez un run_id (dossier dans runs/) ou --last")
    out = judge_run(rid, only)
    ag = out["aggregate"]
    print()
    for c in CRITERIA:
        x = ag["criteria"].get(c)
        if x:
            print(f"{c:22} {x['mean']:>4}/10  {json.dumps(x['by_judge'])}{'  ⚠ désaccord' if x['disagreement'] else ''}")
    print(f"\nNote globale : {ag['overall']}/10 | verdict : {ag['verdict']} {ag['votes']}")
    for f in ag["suspect_facts"][:8]:
        print(f"  ? {f['fact']}  ({', '.join(f['judges'])})")
    print(f"\nDétail : runs/{rid}/judge.json")
