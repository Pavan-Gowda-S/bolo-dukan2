"""Finch Minitool: deterministic multilingual menu matcher wrapping app.features.match_items."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.features import match_items  # noqa: E402


def run(payload: dict) -> dict:
    raw_items = payload.get("raw_items") or []
    menu = payload.get("menu") or []
    lines, not_found, unavailable = match_items(raw_items, menu)
    return {
        "skill": "bolo-menu-matcher",
        "ok": bool(lines),
        "lines": lines,
        "total_paise": sum(int(l["line_total_paise"]) for l in lines),
        "not_found": not_found,
        "unavailable": unavailable,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Match spoken dish names against menu prices.")
    parser.add_argument("--json", help="JSON payload string", default="")
    args = parser.parse_args()
    raw = args.json.strip() if args.json else sys.stdin.read().strip()
    payload = json.loads(raw or "{}")
    print(json.dumps(run(payload), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
