"""Lance tout le pipeline depuis le terminal.

  python cli.py "Nom" --url https://exemple.fr --desc "..." --city Ajaccio [--ref URL ...] [--fresh] [--no-publish] [--judge]
"""
import argparse

from gbgen.models import BusinessInput
from gbgen.pipeline import run

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--url")
    ap.add_argument("--desc", default="")
    ap.add_argument("--city")
    ap.add_argument("--ref", action="append", default=[])
    ap.add_argument("--fresh", action="store_true", help="ignore cache")
    ap.add_argument("--no-publish", action="store_true")
    ap.add_argument("--judge", action="store_true", help="fait noter l'app par le panel de juges IA")
    a = ap.parse_args()
    plan = run(BusinessInput(name=a.name, url=a.url, description=a.desc, city=a.city, references=a.ref),
               fresh=a.fresh, publish=not a.no_publish)
    print(f"\nPlan: runs/{plan.run_id}/app_plan.json\nAperçu: runs/{plan.run_id}/preview.html")
    if a.judge:
        from gbgen.judge import judge_run
        judge_run(plan.run_id)
        print(f"Juges: runs/{plan.run_id}/judge.json")
