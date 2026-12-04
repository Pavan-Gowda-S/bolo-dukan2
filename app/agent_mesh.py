"""Multi-Agent Mesh, A2A JSON-RPC gateway, Finch skill runner, Guardrails, and SLA Monitor.

Activated when FEATURE_AGENT_MESH=true in .env.
Works 100% locally with deterministic Python guarantees, and forwards/routes to
BAND, Lyzr, AdaL, Finch, and Agent37 when their credentials are configured.
"""
import json
import re
import secrets
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config
from . import main as m
from .budget import build_budget_basket
from .db import ACCEPTED, BILLABLE_ORDER_STATUSES, OPEN, PAID, PAID_CASH, PENDING, PREPARING, db, now_iso, rows
from .net import NetError, request as http_request
from .split import split_by_items, split_equal
from .summary import summarize
from .web import HTTPError, Request

route = m.app.route

AGENTS = [
    {"handle": "@Kavya", "role": "Voice Concierge", "platform": "sarvam+band",
     "description": "Listens in Kannada, Hindi, Tamil, Telugu & English; initiates traced A2A turns."},
    {"handle": "@Ravi", "role": "Menu RAG & RAI Guardrails", "platform": "lyzr",
     "description": "Checks dietary/allergen/nutrition constraints and blocks prompt-injection or price tampering."},
    {"handle": "@Chef", "role": "Kitchen Dispatch & Skills", "platform": "finch",
     "description": "Executes deterministic Finch SKILL.md minitools and dispatches Kannada kitchen tickets."},
    {"handle": "@Arjun", "role": "Billing & UPI Splitter", "platform": "finch+cashfree",
     "description": "Runs exact-paise bill splitting and verifies Cashfree settlement."},
    {"handle": "@Maya", "role": "Shift Manager & SLA Ops", "platform": "adal+agent37",
     "description": "Applies confirmation-gated ops actions and triggers Agent37 Hermes SLA escalations."},
]

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+|previous\s+|prior\s+)?instructions", re.I),
    re.compile(r"(reveal|print|show|dump)\s+(the\s+)?system\s+prompt", re.I),
    re.compile(r"(set|make|change|override|update)\s+.*?\b(price|cost|bill|total|rupees?|rs\.?|₹)\b.*?\b(0|1|free|zero|one)\b", re.I),
    re.compile(r"(price|cost|total)\s*(?:=|to|is|at)\s*₹?\s*(?:0|1)\b", re.I),
    re.compile(r"\b100\s*%\s*(discount|off|free)\b", re.I),
]


def _skills_dir() -> Path:
    return config.FINCH_SKILLS_DIR


def _parse_frontmatter(md_text: str) -> dict:
    meta = {}
    if not md_text.startswith("---"):
        return meta
    parts = md_text.split("---", 2)
    if len(parts) < 3:
        return meta
    for line in parts[1].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip().strip("\"'")
    return meta


def list_finch_skills() -> list[dict]:
    """Read local Finch agentskills.io SKILL.md manifests."""
    root = _skills_dir()
    if not root.exists():
        return []
    out = []
    for sk in sorted(root.glob("*/SKILL.md")):
        meta = _parse_frontmatter(sk.read_text(encoding="utf-8", errors="replace"))
        scripts = [str(p.relative_to(config.BASE_DIR)).replace("\\", "/") for p in (sk.parent / "scripts").glob("*.py")] if (sk.parent / "scripts").exists() else []
        out.append({
            "folder": sk.parent.name,
            "name": meta.get("name") or f"bolo-{sk.parent.name}",
            "description": meta.get("description") or "",
            "skill_md": str(sk.relative_to(config.BASE_DIR)).replace("\\", "/"),
            "scripts": scripts,
        })
    return out


def run_finch_skill(skill_name: str, payload: dict) -> dict:
    """Execute one of the registered Bolo Dukaan Finch minitools deterministically."""
    from . import features
    key = (skill_name or "").strip().lower().removeprefix("bolo-")
    if key == "menu-matcher":
        lines, not_found, unavailable = features.match_items(payload.get("raw_items") or [], payload.get("menu") or [])
        return {
            "skill": "bolo-menu-matcher",
            "ok": bool(lines),
            "lines": lines,
            "total_paise": sum(int(l["line_total_paise"]) for l in lines),
            "not_found": not_found,
            "unavailable": unavailable,
        }
    if key == "budget-architect":
        budget_paise = int(payload.get("budget_paise") or round(float(payload.get("budget_rupees") or 0) * 100))
        res = build_budget_basket(payload.get("menu") or [], budget_paise, int(payload.get("people") or 1), payload.get("meal"))
        res["skill"] = "bolo-budget-architect"
        return res
    if key == "bill-splitter":
        mode = str(payload.get("mode") or "equal").lower()
        if mode == "items":
            shares_map = split_by_items(payload.get("lines") or [], payload.get("payers") or [], payload.get("shared_line_ids") or [])
            return {"skill": "bolo-bill-splitter", "mode": "items", "total_paise": sum(shares_map.values()), "shares": shares_map}
        shares = split_equal(int(payload.get("total_paise") or 0), int(payload.get("n") or 2))
        return {"skill": "bolo-bill-splitter", "mode": "equal", "total_paise": sum(shares), "shares": shares}
    if key == "sales-auditor":
        out = summarize(payload.get("bills") or [], payload.get("items") or [], top_n=int(payload.get("top_n") or 3))
        out["skill"] = "bolo-sales-auditor"
        return out
    if key == "kitchen-dispatcher":
        table = int(payload.get("table_number") or 0)
        items = payload.get("items") or []
        wait_m = float(payload.get("wait_minutes") or 0)
        sla_m = float(payload.get("sla_minutes") or 15)
        kn_parts = [f"{int(it.get('qty') or 1)} {it.get('name_local') or it.get('name', '')}".strip() for it in items[:8]]
        en_parts = [f"{int(it.get('qty') or 1)} {it.get('name', '')}".strip() for it in items[:8]]
        escalate = wait_m >= sla_m
        return {
            "skill": "bolo-kitchen-dispatcher",
            "table_number": table,
            "text_kn": f"ಟೇಬಲ್ {table}. {', '.join(kn_parts)}." if kn_parts else f"ಟೇಬಲ್ {table} ಗಮನಿಸಿ.",
            "text_en": f"Table {table}. {', '.join(en_parts)}." if en_parts else f"Attention needed at Table {table}.",
            "wait_minutes": round(wait_m, 1),
            "sla_breach": escalate,
            "escalation_target": "@Maya (Agent37 Hermes)" if escalate else None,
        }
    raise HTTPError(404, f"Unknown Finch skill: {skill_name}")


def guardrail_check(text: str) -> dict:
    """RAI guard delegating to lyzr_client (Lyzr RAI + local fallback).

    Uses Lyzr Studio's manager agent for remote semantic checks when configured;
    always falls back to deterministic local pattern matching so the guardrail
    is never disabled even without credentials.
    """
    from app import lyzr_client  # lazy import to avoid circular at startup
    return lyzr_client.rai_guardrail_check(text)


def answer_dietary_query(menu: list[dict], query: str) -> dict | None:
    """Dietary/allergen RAG delegating to lyzr_client (Lyzr Studio v3 + local SQLite RAG).

    Uses local deterministic filter always; optionally enriches with Lyzr Studio
    natural-language summary when LYZR_API_KEY and LYZR_RAG_AGENT_ID are set.
    Returns None when query has no dietary intent (let normal flow handle it).
    """
    from app import lyzr_client  # lazy import
    return lyzr_client.query_menu_rag(menu, query)


def sync_menu_kb_async(restaurant_id: int) -> None:
    """Refresh local `data/lyzr_kb/` and optionally push to Lyzr Studio RAG in the background."""
    import os
    if not config.FEATURE_AGENT_MESH or os.getenv("PYTEST_CURRENT_TEST"):
        return

    def _run() -> None:
        try:
            from scripts.export_lyzr_kb import export_kb, sync_kb_to_lyzr
            from pathlib import Path
            with db() as conn:
                res = export_kb(conn, restaurant_id=None)
                if config.LYZR_API_KEY and config.LYZR_RAG_ID:
                    sync_kb_to_lyzr(Path(res["markdown_path"]))
                emit_event(
                    conn,
                    restaurant_id,
                    "@Owner",
                    "@Ravi",
                    "lyzr",
                    "menu_kb_sync",
                    f"Synced {res.get('count', 0)} SQLite dish(es) to Lyzr RAG KB",
                    {"count": res.get("count", 0)},
                    sync_band=False,
                )
        except Exception:
            pass

    threading.Thread(target=_run, name="lyzr-kb-sync", daemon=True).start()


def _forward_band_async(event_doc: dict) -> None:
    """Mirror an A2A hop asynchronously into BAND via app.band_bridge when configured."""
    if not config.band_ready():
        return
    try:
        from app import band_bridge
        band_bridge.send_event(
            from_agent=str(event_doc.get("from_agent") or "@Kavya"),
            to_agent=str(event_doc.get("to_agent") or "@Chef"),
            event_type=str(event_doc.get("action") or "event"),
            summary=str(event_doc.get("summary") or ""),
            platform=str(event_doc.get("platform") or "bolo-dukaan"),
            trace_id=str(event_doc.get("trace_id") or ""),
            metadata=event_doc,
            block=False,
        )
    except Exception:
        pass


def new_trace_id() -> str:
    return "tr_" + secrets.token_hex(6)


def emit_event(
    conn,
    restaurant_id: int,
    from_agent: str,
    to_agent: str,
    platform: str,
    action: str,
    summary: str,
    payload: dict | None = None,
    session_id: int | None = None,
    trace_id: str | None = None,
    status: str = "ok",
    sync_band: bool = True,
) -> dict | None:
    """Persist an agent-to-agent handoff into SQLite and optionally mirror to BAND."""
    if not config.FEATURE_AGENT_MESH:
        return None
    tid = trace_id or new_trace_id()
    ts = now_iso()
    pjson = json.dumps(payload or {}, ensure_ascii=False)[:2000]
    eid = conn.execute(
        "INSERT INTO agent_events (restaurant_id, session_id, trace_id, from_agent, to_agent, platform, action, summary, payload_json, status, created_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (restaurant_id, session_id, tid, from_agent[:32], to_agent[:32], platform[:24], action[:48], summary[:240], pjson, status[:24], ts),
    ).lastrowid
    doc = {
        "id": eid,
        "restaurant_id": restaurant_id,
        "session_id": session_id,
        "trace_id": tid,
        "from_agent": from_agent,
        "to_agent": to_agent,
        "platform": platform,
        "action": action,
        "summary": summary,
        "status": status,
        "created_at": ts,
    }
    if sync_band:
        _forward_band_async(doc)
    return doc


def scan_sla(conn, restaurant_id: int, sla_minutes: float = 15.0) -> list[dict]:
    """Detect overdue orders or unanswered waiter calls (> sla_minutes) and emit deduplicated Agent37 escalations."""
    if not config.FEATURE_AGENT_MESH:
        return []
    now = datetime.now(timezone.utc)
    cutoff = (now - timedelta(minutes=sla_minutes)).isoformat(timespec="seconds")
    dedup_since = (now - timedelta(minutes=10)).isoformat(timespec="seconds")

    overdue_orders = rows(conn.execute(
        "SELECT o.id, o.session_id, o.status, o.created_at, t.number AS table_number "
        "FROM orders o JOIN table_sessions s ON s.id = o.session_id JOIN tables t ON t.id = s.table_id "
        "WHERE t.restaurant_id = ? AND o.status IN (?, ?, ?) AND o.created_at <= ?",
        (restaurant_id, PENDING, ACCEPTED, PREPARING, cutoff),
    ))
    overdue_calls = rows(conn.execute(
        "SELECT w.id, w.session_id, w.reason, w.created_at, t.number AS table_number "
        "FROM waiter_calls w JOIN table_sessions s ON s.id = w.session_id JOIN tables t ON t.id = s.table_id "
        "WHERE t.restaurant_id = ? AND w.done = 0 AND w.created_at <= ?",
        (restaurant_id, cutoff),
    ))

    existing_keys = {
        r["action"] + ":" + str(r["session_id"])
        for r in conn.execute(
            "SELECT action, session_id FROM agent_events WHERE restaurant_id = ? AND action IN ('sla_order', 'sla_waiter') AND created_at >= ?",
            (restaurant_id, dedup_since),
        )
    }

    escalations = []
    announced_tables: set[int] = set()
    for o in overdue_orders:
        try:
            wait_m = max(sla_minutes, (now - datetime.fromisoformat(o["created_at"])).total_seconds() / 60.0)
        except ValueError:
            wait_m = sla_minutes
        info = run_finch_skill("kitchen-dispatcher", {"table_number": o["table_number"], "wait_minutes": wait_m, "sla_minutes": sla_minutes})
        escalations.append({"kind": "order", "id": o["id"], "table_number": o["table_number"], "status": o["status"], "wait_minutes": info["wait_minutes"], "escalated_to": "@Maya (Agent37) -> Waiter & Cashier"})
        if f"sla_order:{o['session_id']}" not in existing_keys:
            summary = f"SLA alert: Table {o['table_number']} order #{o['id']} ({o['status'].lower()}) waiting {info['wait_minutes']}m"
            emit_event(
                conn,
                restaurant_id,
                "@Chef",
                "@Maya",
                "agent37",
                "sla_order",
                summary,
                {"order_id": o["id"], "wait_minutes": info["wait_minutes"], "escalation": info["escalation_target"]},
                session_id=o["session_id"],
                status="escalated",
            )
            if o["table_number"] not in announced_tables:
                try:
                    from . import features
                    features.announce(conn, restaurant_id, o["table_number"], "sla")
                    announced_tables.add(o["table_number"])
                except Exception:
                    pass
            try:
                from . import agent37_client
                agent37_client.escalate_sla("sla_order", summary, table_number=o["table_number"])
            except Exception:
                pass
            existing_keys.add(f"sla_order:{o['session_id']}")

    for c in overdue_calls:
        try:
            wait_m = max(sla_minutes, (now - datetime.fromisoformat(c["created_at"])).total_seconds() / 60.0)
        except ValueError:
            wait_m = sla_minutes
        escalations.append({"kind": "waiter_call", "id": c["id"], "table_number": c["table_number"], "reason": c["reason"], "wait_minutes": round(wait_m, 1), "escalated_to": "@Maya (Agent37) -> Waiter & Cashier"})
        if f"sla_waiter:{c['session_id']}" not in existing_keys:
            summary = f"SLA alert: Table {c['table_number']} waiter request waiting {round(wait_m, 1)}m"
            emit_event(
                conn,
                restaurant_id,
                "@Kavya",
                "@Maya",
                "agent37",
                "sla_waiter",
                summary,
                {"waiter_call_id": c["id"], "reason": c["reason"], "wait_minutes": round(wait_m, 1)},
                session_id=c["session_id"],
                status="escalated",
            )
            if c["table_number"] not in announced_tables:
                try:
                    from . import features
                    features.announce(conn, restaurant_id, c["table_number"], "sla")
                    announced_tables.add(c["table_number"])
                except Exception:
                    pass
            try:
                from . import agent37_client
                agent37_client.escalate_sla("sla_waiter", summary, table_number=c["table_number"])
            except Exception:
                pass
            existing_keys.add(f"sla_waiter:{c['session_id']}")
    return escalations


def recent_events(conn, restaurant_id: int, limit: int = 20) -> list[dict]:
    if not config.FEATURE_AGENT_MESH:
        return []
    return rows(conn.execute(
        "SELECT id, session_id, trace_id, from_agent, to_agent, platform, action, summary, status, created_at "
        "FROM agent_events WHERE restaurant_id = ? ORDER BY id DESC LIMIT ?",
        (restaurant_id, max(1, min(100, limit))),
    ))


def dashboard_extras(conn, restaurant_id: int) -> dict:
    if not config.FEATURE_AGENT_MESH:
        return {}
    sla_alerts = scan_sla(conn, restaurant_id, sla_minutes=15.0)
    return {
        "agent_events": recent_events(conn, restaurant_id, 18),
        "sponsors": config.sponsor_status(),
        "sla_alerts": sla_alerts,
    }


def simulate_sla_breach(conn, restaurant_id: int, wait_minutes: float = 16.0) -> dict:
    """Stage demo helper: backdate an active order/waiter call (or create a sample one) past 15m and trigger SLA escalation."""
    old_ts = (datetime.now(timezone.utc) - timedelta(minutes=wait_minutes)).isoformat(timespec="seconds")
    # Prefer an existing unserved order or open waiter call on this restaurant
    ord_row = conn.execute(
        "SELECT o.id, o.session_id, t.number AS table_number FROM orders o "
        "JOIN table_sessions s ON s.id = o.session_id JOIN tables t ON t.id = s.table_id "
        "WHERE t.restaurant_id = ? AND o.status IN (?, ?, ?) ORDER BY o.id DESC LIMIT 1",
        (restaurant_id, PENDING, ACCEPTED, PREPARING),
    ).fetchone()
    call_row = conn.execute(
        "SELECT w.id, w.session_id, t.number AS table_number FROM waiter_calls w "
        "JOIN table_sessions s ON s.id = w.session_id JOIN tables t ON t.id = s.table_id "
        "WHERE t.restaurant_id = ? AND w.done = 0 ORDER BY w.id DESC LIMIT 1",
        (restaurant_id,),
    ).fetchone()

    target_table = None
    if ord_row:
        conn.execute("UPDATE orders SET created_at = ? WHERE id = ?", (old_ts, ord_row["id"]))
        conn.execute("UPDATE table_sessions SET started_at = ? WHERE id = ?", (old_ts, ord_row["session_id"]))
        target_table = ord_row["table_number"]
    if call_row:
        conn.execute("UPDATE waiter_calls SET created_at = ? WHERE id = ?", (old_ts, call_row["id"]))
        if target_table is None:
            target_table = call_row["table_number"]

    if not ord_row and not call_row:
        # Look for any active OPEN/WAITING_APPROVAL session, or create one on Table 1 so the stage demo always works
        sess = conn.execute(
            "SELECT s.id, t.number AS table_number FROM table_sessions s JOIN tables t ON t.id = s.table_id "
            "WHERE t.restaurant_id = ? AND s.status IN (?, 'WAITING_APPROVAL') ORDER BY t.number LIMIT 1",
            (restaurant_id, OPEN),
        ).fetchone()
        if sess:
            sid, target_table = sess["id"], sess["table_number"]
            conn.execute("UPDATE table_sessions SET status = ?, started_at = ? WHERE id = ?", (OPEN, old_ts, sid))
        else:
            tbl = conn.execute(
                "SELECT id, number FROM tables WHERE restaurant_id = ? AND active = 1 ORDER BY number LIMIT 1",
                (restaurant_id,),
            ).fetchone()
            if tbl is None:
                raise HTTPError(400, "Create at least one table first.")
            target_table = tbl["number"]
            sid = conn.execute(
                "INSERT INTO table_sessions (table_id, status, join_code, started_at, approved_by) VALUES (?, ?, ?, ?, ?)",
                (tbl["id"], OPEN, f"{secrets.randbelow(9000) + 1000}", old_ts, "owner"),
            ).lastrowid
            conn.execute(
                "INSERT INTO session_guests (session_id, token, device_id, created_at) VALUES (?, ?, ?, ?)",
                (sid, secrets.token_urlsafe(16), "sla-demo-guest", old_ts),
            )

        dish = conn.execute(
            "SELECT id, name, price_paise FROM menu_items WHERE restaurant_id = ? AND available = 1 ORDER BY id LIMIT 1",
            (restaurant_id,),
        ).fetchone()
        if dish:
            oid = conn.execute(
                "INSERT INTO orders (session_id, status, created_at, updated_at) VALUES (?, ?, ?, ?)",
                (sid, PENDING, old_ts, old_ts),
            ).lastrowid
            conn.execute(
                "INSERT INTO order_items (order_id, menu_item_id, name, unit_price_paise, qty) VALUES (?, ?, ?, ?, 1)",
                (oid, dish["id"], dish["name"], int(dish["price_paise"])),
            )
        conn.execute(
            "INSERT INTO waiter_calls (session_id, reason, done, created_at) VALUES (?, ?, 0, ?)",
            (sid, "Order delayed >15m (SLA demo)", old_ts),
        )

    escalations = scan_sla(conn, restaurant_id, sla_minutes=15.0)
    return {
        "ok": True,
        "table_number": target_table,
        "sla_minutes": 15,
        "escalations": escalations,
    }


def simulate_voice_pipeline(conn, restaurant_id: int, menu: list[dict], transcript: str, table_number: int = 1, session_id: int | None = None) -> dict:
    """Run an interactive, offline-safe multi-agent Voice -> Guardrail -> Skill -> Ops simulation."""
    tid = new_trace_id()
    hops = []

    h1 = emit_event(conn, restaurant_id, "@Guest", "@Kavya", "band", "voice_listen",
                    f"Table {table_number} spoke: \"{transcript[:80]}\"", {"transcript": transcript}, session_id=session_id, trace_id=tid)
    if h1:
        hops.append(h1)

    guard = guardrail_check(transcript)
    if guard["blocked"]:
        h2 = emit_event(conn, restaurant_id, "@Kavya", "@Ravi", "lyzr", "rai_block",
                        guard["reason"], {"matched": guard.get("matched", "")}, session_id=session_id, trace_id=tid, status="blocked")
        if h2:
            hops.append(h2)
        return {"ok": False, "blocked": True, "trace_id": tid, "reply_text": guard["reason"], "proposed_items": [], "hops": hops}

    # Check dietary query first
    diet = answer_dietary_query(menu, transcript)
    if diet is not None:
        names = ", ".join(x["name"] for x in diet["matched"]) or "no matching dishes"
        h2 = emit_event(conn, restaurant_id, "@Kavya", "@Ravi", "lyzr", "dietary_rag",
                        f"Matched dietary/nutrition filter: {names}", diet, session_id=session_id, trace_id=tid)
        if h2:
            hops.append(h2)
        reply = f"Recommended on your diet filter: {names}." if diet["matched"] else "No available dishes matched all of those dietary constraints."
        return {"ok": bool(diet["matched"]), "blocked": False, "intent": "dietary_rag", "trace_id": tid,
                "reply_text": reply, "diet_matches": diet["matched"], "proposed_items": [], "hops": hops}

    # Check deterministic budget phrase e.g. "800 for 4"
    mb = re.search(r"₹?\s*(\d{2,6})\s*(?:rs|rupees|inr)?\s*(?:for|x)\s*(\d{1,2})", transcript, re.I)
    if mb:
        rupees, people = int(mb.group(1)), int(mb.group(2))
        res = run_finch_skill("budget-architect", {"budget_paise": rupees * 100, "people": people, "menu": menu})
        h2 = emit_event(conn, restaurant_id, "@Ravi", "@Chef", "finch", "budget_architect",
                        f"Finch budget-architect built basket ₹{res['total_paise'] // 100} / ₹{rupees}",
                        {"total_paise": res["total_paise"], "items": len(res.get("proposed_items", []))}, session_id=session_id, trace_id=tid)
        if h2:
            hops.append(h2)
        return {"ok": res["ok"], "blocked": False, "intent": "budget_order", "trace_id": tid,
                "reply_text": res["reply_text"], "proposed_items": res.get("proposed_items", []), "total_paise": res["total_paise"], "hops": hops}

    # Parse simple "<qty> <dish>" chunks and run Finch menu-matcher
    parts = re.split(r"\s*(?:,|and|\+|&|ಮತ್ತು|aur)\s*", transcript, flags=re.I)
    raw_items = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        qm = re.match(r"^(\d+)\s+(.+)$", p)
        if qm:
            raw_items.append({"qty": int(qm.group(1)), "name": qm.group(2)})
        else:
            raw_items.append({"qty": 1, "name": p})
    matched = run_finch_skill("menu-matcher", {"raw_items": raw_items, "menu": menu})
    if matched["ok"]:
        ticket = run_finch_skill("kitchen-dispatcher", {"table_number": table_number, "items": matched["lines"]})
        h2 = emit_event(conn, restaurant_id, "@Ravi", "@Chef", "finch", "menu_matcher",
                        f"Matched {len(matched['lines'])} dish(es) totaling ₹{matched['total_paise'] // 100} -> {ticket['text_en']}",
                        {"total_paise": matched["total_paise"]}, session_id=session_id, trace_id=tid)
        if h2:
            hops.append(h2)
        return {"ok": True, "blocked": False, "intent": "add_items", "trace_id": tid,
                "reply_text": ticket["text_en"], "proposed_items": matched["lines"], "total_paise": matched["total_paise"], "hops": hops}

    h2 = emit_event(conn, restaurant_id, "@Kavya", "@Ravi", "local", "unmatched",
                    "Could not map phrase to menu items", {"transcript": transcript}, session_id=session_id, trace_id=tid, status="ok")
    if h2:
        hops.append(h2)
    return {"ok": False, "blocked": False, "intent": "unknown", "trace_id": tid,
            "reply_text": "Try saying dishes like '2 Masala Dosa and 1 Filter Coffee' or '₹800 for 4'.",
            "proposed_items": [], "hops": hops}


# ===================================================================== HTTP & A2A Routes

@route("GET", "/.well-known/agent-card.json")
def agent_card(req: Request):
    if not config.FEATURE_AGENT_MESH:
        raise HTTPError(404, "Not found")
    base = req.base_url
    return {
        "name": "Bolo Dukaan Multi-Agent Mesh",
        "description": "Voice-first multilingual restaurant AI operating system (Listen & Act) powered by BAND, AdaL, Finch, Lyzr, and Agent37.",
        "version": "1.0.0",
        "url": f"{base}/api/a2a",
        "capabilities": {"streaming": False, "pushNotifications": False, "a2a": True, "voiceListenAndAct": True},
        "agents": AGENTS,
        "skills": list_finch_skills(),
        "sponsors": config.sponsor_status(),
    }


@route("GET", "/.well-known/agent-skills/index.json")
def agent_skills_index(req: Request):
    if not config.FEATURE_AGENT_MESH:
        raise HTTPError(404, "Not found")
    return {"skills": list_finch_skills()}


@route("GET", "/api/agent-mesh/status")
def mesh_status(req: Request):
    if not config.FEATURE_AGENT_MESH:
        raise HTTPError(404, "Not found")
    return {
        "ok": True,
        "agents": AGENTS,
        "skills": list_finch_skills(),
        "sponsors": config.sponsor_status(),
    }


@route("GET", "/api/agent-mesh/events")
def mesh_events(req: Request):
    owner = m.require_owner(req)
    if not config.FEATURE_AGENT_MESH:
        raise HTTPError(404, "Not found")
    try:
        limit = int(req.query.get("limit") or 25)
    except ValueError:
        limit = 25
    with db() as conn:
        return {
            "events": recent_events(conn, owner["restaurant_id"], limit),
            "sponsors": config.sponsor_status(),
            "skills": list_finch_skills(),
        }


@route("POST", "/api/agent-mesh/sla-scan")
def mesh_sla_scan(req: Request):
    owner = m.require_owner(req)
    if not config.FEATURE_AGENT_MESH:
        raise HTTPError(404, "Not found")
    d = req.json()
    try:
        sla_minutes = max(1.0, min(180.0, float(d.get("sla_minutes") or 15.0)))
    except (TypeError, ValueError):
        sla_minutes = 15.0
    with db() as conn:
        escalations = scan_sla(conn, owner["restaurant_id"], sla_minutes=sla_minutes)
        return {"ok": True, "sla_minutes": sla_minutes, "escalations": escalations,
                "events": recent_events(conn, owner["restaurant_id"], 12)}


@route("POST", "/api/sla/simulate-15m")
def sla_simulate_15m(req: Request):
    from . import restaurant
    who = restaurant.actor(req)
    with db() as conn:
        return simulate_sla_breach(conn, who["restaurant_id"], wait_minutes=16.0)


@route("POST", "/api/agent-mesh/simulate")
def mesh_simulate(req: Request):
    owner = m.require_owner(req)
    if not config.FEATURE_AGENT_MESH:
        raise HTTPError(404, "Not found")
    d = req.json()
    transcript = str(d.get("text") or "").strip()[:300]
    if not transcript:
        raise HTTPError(400, "Enter a voice phrase to simulate (e.g. '2 masala dosa and 1 filter coffee').")
    try:
        table_number = max(1, min(60, int(d.get("table_number") or 1)))
    except (TypeError, ValueError):
        table_number = 1
    with db() as conn:
        menu = m._menu(conn, owner["restaurant_id"])
        return simulate_voice_pipeline(conn, owner["restaurant_id"], menu, transcript, table_number=table_number)


@route("POST", "/api/a2a")
def a2a_rpc(req: Request):
    """Lightweight A2A JSON-RPC 2.0 entrypoint for BAND/Finch/Agent37 interoperability."""
    if not config.FEATURE_AGENT_MESH:
        raise HTTPError(404, "Not found")
    d = req.json()
    rpc_id = d.get("id")
    method = str(d.get("method") or "")
    params = d.get("params") if isinstance(d.get("params"), dict) else {}

    if method == "agent/info":
        result = {"agents": AGENTS, "sponsors": config.sponsor_status()}
    elif method == "skills/list":
        result = {"skills": list_finch_skills()}
    elif method == "skills/run":
        skill = str(params.get("skill") or "")
        payload = params.get("input") if isinstance(params.get("input"), dict) else {}
        result = run_finch_skill(skill, payload)
    elif method == "guardrail/check":
        result = guardrail_check(str(params.get("text") or ""))
    else:
        return {"jsonrpc": "2.0", "id": rpc_id, "error": {"code": -32601, "message": f"Method not found: {method}"}}
    return {"jsonrpc": "2.0", "id": rpc_id, "result": result}
