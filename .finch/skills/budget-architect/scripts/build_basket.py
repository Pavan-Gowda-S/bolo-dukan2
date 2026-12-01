"""Finch Minitool: deterministic budget basket builder wrapping app.budget.build_budget_basket."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.budget import build_budget_basket  # noqa: E402


def run(payload: dict) -> dict:
    menu = payload.get("menu") or []
    budget_paise = int(payload.get("budget_paise") or round(float(payload.get("budget_rupees") or 0) * 100))
    people = int(payload.get("people") or 1)
    meal = payload.get("meal")
    res = build_budget_basket(menu, budget_paise, people, meal)
    res["skill"] = "bolo-budget-architect"
    return res


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a strict-budget meal basket from menu prices.")
    parser.add_argument("--json", help="JSON payload string", default="")
    args = parser.parse_args()
    raw = args.json.strip() if args.json else sys.stdin.read().strip()
    payload = json.loads(raw or "{}")
    print(json.dumps(run(payload), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
