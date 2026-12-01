"""Finch Minitool: deterministic daily sales auditor wrapping app.summary.summarize."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.summary import summarize  # noqa: E402


def run(payload: dict) -> dict:
    bills = payload.get("bills") or []
    items = payload.get("items") or []
    top_n = int(payload.get("top_n") or 3)
    out = summarize(bills, items, top_n=top_n)
    out["skill"] = "bolo-sales-auditor"
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Summarize verified paid bills and top items.")
    parser.add_argument("--json", help="JSON payload string", default="")
    args = parser.parse_args()
    raw = args.json.strip() if args.json else sys.stdin.read().strip()
    payload = json.loads(raw or "{}")
    print(json.dumps(run(payload), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
