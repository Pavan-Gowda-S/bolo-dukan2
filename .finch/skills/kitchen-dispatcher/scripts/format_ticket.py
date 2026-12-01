"""Finch Minitool: deterministic Kannada/English kitchen dispatch ticket & SLA escalation checker."""
import argparse
import json
import sys


def run(payload: dict) -> dict:
    table = int(payload.get("table_number") or 0)
    items = payload.get("items") or []
    wait_minutes = float(payload.get("wait_minutes") or 0)
    sla_minutes = float(payload.get("sla_minutes") or 15)
    kn_parts = [f"{int(it.get('qty') or 1)} {it.get('name_local') or it.get('name', '')}".strip() for it in items[:8]]
    en_parts = [f"{int(it.get('qty') or 1)} {it.get('name', '')}".strip() for it in items[:8]]
    text_kn = f"ಟೇಬಲ್ {table}. {', '.join(kn_parts)}." if kn_parts else f"ಟೇಬಲ್ {table} ಗಮನಿಸಿ."
    text_en = f"Table {table}. {', '.join(en_parts)}." if en_parts else f"Attention needed at Table {table}."
    escalate = wait_minutes >= sla_minutes
    return {
        "skill": "bolo-kitchen-dispatcher",
        "table_number": table,
        "text_kn": text_kn,
        "text_en": text_en,
        "wait_minutes": round(wait_minutes, 1),
        "sla_breach": escalate,
        "escalation_target": "@Maya (Agent37 Hermes)" if escalate else None,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Build Kannada/English kitchen alert and SLA check.")
    parser.add_argument("--json", help="JSON payload string", default="")
    args = parser.parse_args()
    raw = args.json.strip() if args.json else sys.stdin.read().strip()
    payload = json.loads(raw or "{}")
    print(json.dumps(run(payload), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
