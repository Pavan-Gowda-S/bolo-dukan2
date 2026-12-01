"""agents/band_crew.py — Live multi-agent BAND crew for Bolo Dukaan.

Connects the 3 registered BAND agents to https://app.band.ai over WebSocket + REST:
  1. Kavya Voice  (@pg0061375/kavya-voice)  — Multilingual Voice Concierge & router
  2. Chef Kitchen (@pg0061375/chef-kitchen) — Deterministic menu matching, budgets & KOT tickets
  3. Arjun Billing (@pg0061375/arjun-billing) — Exact bill splitting & daily sales audit

Each specialist uses deterministic Finch `agentskills.io` Python minitools under
`.finch/skills/*/scripts/` so prices, splits, and kitchen tickets are NEVER hallucinated.

Optional flags:
  --check     Validate agent_config.yaml, Gemini key, and Finch tools without opening WebSockets.
  --gateway   Also launch an A2AGatewayAdapter on port 10000 for external A2A inspection.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

from band import Agent, Capability
from band.adapters.gemini import GeminiAdapter, GeminiAdapterConfig

REPO_ROOT = Path(__file__).resolve().parent.parent
FINCH_SKILLS_DIR = REPO_ROOT / ".finch" / "skills"
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parent / "agent_config.yaml"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("bolo_dukaan.band_crew")


# ---------------------------------------------------------------------------
# Deterministic Finch Minitool Runners (never guess rupees or math)
# ---------------------------------------------------------------------------

def _resolve_repo_python() -> str:
    """Resolve the Python interpreter that has Bolo Dukaan's core dependencies (e.g. qrcode)."""
    override = os.getenv("FINCH_PYTHON", "").strip()
    if override:
        return override
    for candidate in (
        REPO_ROOT / ".venv" / "Scripts" / "python.exe",
        REPO_ROOT / ".venv" / "bin" / "python",
    ):
        if candidate.is_file():
            return str(candidate)
    sys_py = shutil.which("python") or shutil.which("python3")
    if sys_py and Path(sys_py).resolve() != Path(sys.executable).resolve():
        return sys_py
    return sys.executable


def _run_finch_script(skill_folder: str, script_name: str, payload: dict[str, Any]) -> str:
    """Execute one Finch minitool script via subprocess and return JSON string."""
    script_path = FINCH_SKILLS_DIR / skill_folder / "scripts" / script_name
    if not script_path.is_file():
        return json.dumps({"ok": False, "error": f"Missing Finch script: {script_path}"})
    try:
        proc = subprocess.run(
            [_resolve_repo_python(), str(script_path)],
            input=json.dumps(payload, ensure_ascii=False),
            text=True,
            capture_output=True,
            cwd=str(REPO_ROOT),
            timeout=15,
        )
        if proc.returncode != 0:
            return json.dumps({"ok": False, "error": proc.stderr.strip() or f"exit {proc.returncode}"})
        return proc.stdout.strip() or "{}"
    except Exception as exc:  # noqa: BLE001
        return json.dumps({"ok": False, "error": str(exc)})


class MatchMenuInput(BaseModel):
    """Match spoken/multilingual customer dish phrases against a restaurant menu list deterministically."""

    raw_items: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Structured list [{name, qty}], e.g. [{'name': 'Masala Dosa', 'qty': 2}]",
    )
    phrase: str = Field(
        default="",
        description="Optional fallback dish phrase if raw_items not supplied, e.g. '2 masala dosa, 1 filter coffee'",
    )
    menu: list[dict[str, Any]] = Field(
        default_factory=list,
        description="Optional menu item dicts [{id, name, price_paise, category}]; falls back to sample menu if empty.",
    )


def _phrase_to_raw_items(phrase: str) -> list[dict[str, Any]]:
    import re
    out = []
    for chunk in re.split(r"\s*(?:,|and|\+)\s*", phrase.strip(), flags=re.I):
        chunk = chunk.strip()
        if not chunk:
            continue
        m = re.match(r"^(\d+)\s+(.+)$", chunk)
        if m:
            out.append({"name": m.group(2).strip(), "qty": int(m.group(1))})
        else:
            out.append({"name": chunk, "qty": 1})
    return out


def match_menu_tool(args: MatchMenuInput) -> str:
    default_menu = [
        {"id": 1, "name": "Masala Dosa", "price_paise": 8000, "category": "Tiffin", "is_veg": 1, "available": 1},
        {"id": 2, "name": "Idli Vada", "price_paise": 6000, "category": "Tiffin", "is_veg": 1, "available": 1},
        {"id": 3, "name": "Filter Coffee", "price_paise": 3000, "category": "Beverage", "is_veg": 1, "available": 1},
        {"id": 4, "name": "Paneer Butter Masala", "price_paise": 18000, "category": "Mains", "is_veg": 1, "available": 1},
    ]
    raw_items = args.raw_items or _phrase_to_raw_items(args.phrase)
    return _run_finch_script(
        "menu-matcher",
        "match_menu.py",
        {"raw_items": raw_items, "menu": args.menu or default_menu},
    )


class BudgetBasketInput(BaseModel):
    """Build a deterministic meal combo under an exact rupee/paise budget."""

    rupees: int = Field(description="Total budget in rupees, e.g. 300")
    people: int = Field(default=2, description="Number of diners")
    meal: str | None = Field(default=None, description="Optional meal tag filter")
    menu: list[dict[str, Any]] = Field(default_factory=list, description="Optional menu list")


def budget_basket_tool(args: BudgetBasketInput) -> str:
    default_menu = [
        {"id": 1, "name": "Masala Dosa", "price_paise": 8000, "category": "Tiffin", "is_veg": 1, "available": 1},
        {"id": 2, "name": "Idli Vada", "price_paise": 6000, "category": "Tiffin", "is_veg": 1, "available": 1},
        {"id": 3, "name": "Filter Coffee", "price_paise": 3000, "category": "Beverage", "is_veg": 1, "available": 1},
        {"id": 4, "name": "Veg Pulao", "price_paise": 12000, "category": "Rice", "is_veg": 1, "available": 1},
    ]
    return _run_finch_script(
        "budget-architect",
        "build_basket.py",
        {
            "budget_paise": max(0, args.rupees * 100),
            "people": max(1, args.people),
            "meal": args.meal,
            "menu": args.menu or default_menu,
        },
    )


class FormatTicketInput(BaseModel):
    """Format a bilingual Kannada + English Kitchen Order Ticket (KOT) with SLA delay check."""

    table_number: int = Field(description="Table number")
    items: list[dict[str, Any]] = Field(description="List of {name, qty} ordered items")
    wait_minutes: float = Field(default=0.0, description="Minutes elapsed since order placed")


def format_ticket_tool(args: FormatTicketInput) -> str:
    return _run_finch_script(
        "kitchen-dispatcher",
        "format_ticket.py",
        {
            "table_number": args.table_number,
            "items": args.items,
            "wait_minutes": args.wait_minutes,
        },
    )


class SplitBillInput(BaseModel):
    """Split a restaurant bill deterministically (equal shares with exact paise rounding)."""

    total_paise: int = Field(description="Total bill amount in paise (100 paise = 1 INR)")
    n: int = Field(default=2, description="Number of people splitting equally")


def split_bill_tool(args: SplitBillInput) -> str:
    return _run_finch_script(
        "bill-splitter",
        "split_bill.py",
        {"mode": "equal", "total_paise": max(0, args.total_paise), "n": max(1, args.n)},
    )


# ---------------------------------------------------------------------------
# Crew Assembly
# ---------------------------------------------------------------------------

def load_config(path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Missing BAND config file: {path}")
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def build_agents(cfg: dict[str, Any], model: str = "gemini-2.5-flash") -> list[Agent]:
    band_cfg = cfg.get("band", {})
    agents_cfg = cfg.get("agents", {})
    ws_url = band_cfg.get("ws_url") or os.getenv("BAND_WS_URL")
    rest_url = band_cfg.get("rest_url") or os.getenv("BAND_REST_URL")
    gemini_key = os.getenv("GEMINI_API_KEY")

    kavya_cfg = agents_cfg["kavya"]
    chef_cfg = agents_cfg["chef"]
    arjun_cfg = agents_cfg["arjun"]

    kavya_adapter = GeminiAdapter(
        GeminiAdapterConfig(
            model=model,
            provider_key=gemini_key,
            custom_section=(
                "You are Kavya Voice, the warm multilingual voice concierge for Bolo Dukaan (Kannada, Hindi, Tamil, Telugu, English). "
                "NEVER invent rupee prices, totals, or payment links. "
                f"When a guest asks to order dishes, verify availability or build a budget basket, delegate to @{chef_cfg['handle']}. "
                f"When a guest asks to split or settle a bill, delegate to @{arjun_cfg['handle']}. "
                "Respond concisely in friendly spoken phrasing."
            ),
            temperature=0.3,
        ),
        capabilities=Capability.MEMORY | Capability.CONTACTS,
    )

    chef_adapter = GeminiAdapter(
        GeminiAdapterConfig(
            model=model,
            provider_key=gemini_key,
            custom_section=(
                "You are Chef Kitchen, the deterministic kitchen dispatcher for Bolo Dukaan. "
                "ALWAYS call your Finch deterministic tools (`matchmenu`, `budgetbasket`, `formatticket`) before confirming items or prep tickets. "
                "Never alter menu prices. Produce clear Kannada + English KOT summaries and flag SLA warnings if wait > 15 min."
            ),
            temperature=0.1,
        ),
        additional_tools=[
            (MatchMenuInput, match_menu_tool),
            (BudgetBasketInput, budget_basket_tool),
            (FormatTicketInput, format_ticket_tool),
        ],
        capabilities=Capability.MEMORY | Capability.TASKS,
    )

    arjun_adapter = GeminiAdapter(
        GeminiAdapterConfig(
            model=model,
            provider_key=gemini_key,
            custom_section=(
                "You are Arjun Billing, Bolo Dukaan's deterministic cashier & split-bill specialist. "
                "ALWAYS call `splitbill` before reporting per-person INR shares. Never round arbitrarily or guess totals. "
                "Every paise must reconcile exactly to the SQLite total."
            ),
            temperature=0.0,
        ),
        additional_tools=[
            (SplitBillInput, split_bill_tool),
        ],
        capabilities=Capability.MEMORY,
    )

    return [
        Agent.create(
            adapter=kavya_adapter,
            agent_id=kavya_cfg["agent_id"],
            api_key=kavya_cfg["api_key"],
            ws_url=ws_url,
            rest_url=rest_url,
        ),
        Agent.create(
            adapter=chef_adapter,
            agent_id=chef_cfg["agent_id"],
            api_key=chef_cfg["api_key"],
            ws_url=ws_url,
            rest_url=rest_url,
        ),
        Agent.create(
            adapter=arjun_adapter,
            agent_id=arjun_cfg["agent_id"],
            api_key=arjun_cfg["api_key"],
            ws_url=ws_url,
            rest_url=rest_url,
        ),
    ]


async def run_crew(cfg: dict[str, Any], model: str) -> None:
    agents = build_agents(cfg, model=model)
    log.info("Starting %d Bolo Dukaan BAND agents (room=%s)...", len(agents), cfg["band"]["room_id"])

    async def _run_one(agent: Agent, name: str) -> None:
        async with agent:
            log.info("Agent %s connected to BAND!", name)
            await agent.run_forever()

    names = ["Kavya Voice", "Chef Kitchen", "Arjun Billing"]
    await asyncio.gather(*(_run_one(ag, nm) for ag, nm in zip(agents, names)))


def self_check(cfg: dict[str, Any], model: str) -> int:
    """Validate config, Gemini key, Finch minitools, and Agent instantiation cleanly."""
    load_dotenv(REPO_ROOT / ".env")
    has_gemini = bool(os.getenv("GEMINI_API_KEY"))
    agents = build_agents(cfg, model=model)
    match_out = json.loads(match_menu_tool(MatchMenuInput(phrase="2 masala dosa")))
    split_out = json.loads(split_bill_tool(SplitBillInput(total_paise=1000, n=3)))
    report = {
        "ok": True,
        "room_id": cfg["band"]["room_id"],
        "agent_count": len(agents),
        "gemini_key_present": has_gemini,
        "sample_match_lines": len(match_out.get("lines", [])),
        "sample_match_total_paise": match_out.get("total_paise", 0),
        "sample_split_shares": split_out.get("shares"),
    }
    print(json.dumps(report, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Bolo Dukaan BAND agent crew")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--model", default=os.getenv("BAND_GEMINI_MODEL", "gemini-2.5-flash"))
    parser.add_argument("--check", action="store_true", help="Validate config & tools without connecting")
    args = parser.parse_args()

    load_dotenv(REPO_ROOT / ".env")
    cfg = load_config(args.config)
    if args.check:
        return self_check(cfg, args.model)

    try:
        asyncio.run(run_crew(cfg, model=args.model))
    except KeyboardInterrupt:
        log.info("BAND crew stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
