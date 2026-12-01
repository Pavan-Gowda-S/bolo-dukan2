"""Finch Minitool: deterministic bill splitter wrapping app.split."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.split import split_by_items, split_equal  # noqa: E402


def run(payload: dict) -> dict:
    mode = str(payload.get("mode") or "equal").lower()
    if mode == "items":
        lines = payload.get("lines") or []
        payers = payload.get("payers") or []
        shared_ids = payload.get("shared_line_ids") or []
        shares_map = split_by_items(lines, payers, shared_ids)
        total = sum(shares_map.values())
        return {"skill": "bolo-bill-splitter", "mode": "items", "total_paise": total, "shares": shares_map}
    total_paise = int(payload.get("total_paise") or 0)
    n = int(payload.get("n") or 2)
    shares = split_equal(total_paise, n)
    return {"skill": "bolo-bill-splitter", "mode": "equal", "total_paise": sum(shares), "shares": shares}


def main() -> int:
    parser = argparse.ArgumentParser(description="Split a restaurant bill with exact paise conservation.")
    parser.add_argument("--json", help="JSON payload string", default="")
    args = parser.parse_args()
    raw = args.json.strip() if args.json else sys.stdin.read().strip()
    payload = json.loads(raw or "{}")
    print(json.dumps(run(payload), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
