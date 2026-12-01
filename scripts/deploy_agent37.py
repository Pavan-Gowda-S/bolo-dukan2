"""scripts/deploy_agent37.py — Provision Bolo Dukaan sandboxes on Agent37.

Provisions:
  1. `agent37-base`   — Bolo Dukaan Flask app + BAND crew runner sandbox
  2. `agent37-hermes` — `@Maya` Hermes Shift Manager & SLA escalation daemon

Usage:
  python scripts/deploy_agent37.py --dry-run
  python scripts/deploy_agent37.py
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import agent37_client, config  # noqa: E402


def deploy(*, dry_run: bool = False) -> dict:
    if dry_run or not config.AGENT37_API_KEY:
        return {
            "ok": False if not dry_run else True,
            "dry_run": True,
            "configured": bool(config.AGENT37_API_KEY),
            "planned_instances": [
                {"template": "agent37-base", "label": "bolo-dukaan-app", "expose_port": 8000},
                {"template": "agent37-hermes", "label": "bolo-dukaan-maya-sla", "expose_port": 8644},
            ],
            "note": "Set AGENT37_API_KEY in .env to provision live Agent37 instances.",
        }

    base = agent37_client.provision_instance(
        template="agent37-base",
        label="bolo-dukaan-app",
        env={"FEATURE_AGENT_MESH": "true"},
    )
    hermes = agent37_client.provision_instance(
        template="agent37-hermes",
        label="bolo-dukaan-maya-sla",
    )
    webhook_info = {}
    if hermes.get("ok") and hermes.get("id"):
        webhook_info = agent37_client.expose_public_port(hermes["id"], port=8644, prefix="webhooks")

    return {
        "ok": bool(base.get("ok") or hermes.get("ok")),
        "base": base,
        "hermes": hermes,
        "hermes_webhooks": webhook_info,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Provision Bolo Dukaan sandboxes on Agent37.")
    parser.add_argument("--dry-run", action="store_true", help="Print deployment plan without calling Agent37 API.")
    args = parser.parse_args()
    res = deploy(dry_run=args.dry_run)
    print(json.dumps(res, indent=2))
    return 0 if res.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
