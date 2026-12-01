"""app/adal_ops.py — AdaL Action Copilot: shift operation executor with confirmation gates.

Provides the `/api/adal/ops` endpoint (GET for read-only ops, POST for mutations)
and `can_use_tool(tool_name, args)` programmatic confirmation gate hook.

All destructive ops (`free_table`, `mark_item_unavailable`, `cash_settle`) use a
two-phase `confirm_token` gate:
  1. First call stages a human-readable proposal + returns `confirm_token`.
  2. Second call with `confirm_token` executes the actual DB mutation.

INVARIANT: This module NEVER accepts, generates, or modifies prices, totals,
discounts, or payment amounts. All ₹ values come strictly from SQLite.
"""

from __future__ import annotations

import logging
import secrets
import time
from typing import Any

from . import agent_mesh, cashfree, config, upgrades
from . import main as m
from .auth import require_owner
from .db import (
    ACTIVE_SESSION_STATUSES,
    BILL_REQUESTED,
    CLOSED,
    OPEN,
    ORDER_REJECTED,
    PAID,
    PAID_CASH,
    PENDING,
    db,
    now_iso,
    row,
    rows,
)
from .web import HTTPError, Request

route = m.app.route
log = logging.getLogger(__name__)

# In-memory confirmation token store: {token: {op, args, restaurant_id, expires_at}}
_PENDING_CONFIRMS: dict[str, dict[str, Any]] = {}
_TOKEN_TTL = 90.0  # seconds

DESTRUCTIVE_TOOLS = frozenset({"free_table", "mark_item_unavailable", "cash_settle"})
READ_ONLY_TOOLS = frozenset({"get_shift_summary", "list_active_tables", "list_pending_calls"})
LOW_RISK_TOOLS = frozenset({"waiter_call_done", "mark_item_available"})
FORBIDDEN_PRICE_KEYS = frozenset({"price", "price_paise", "unit_price_paise", "total", "total_paise", "amount", "amount_paise", "discount"})


def can_use_tool(tool_name: str, args: dict[str, Any] | None = None) -> bool:
    """AdaL `can_use_tool` hook enforcing confirmation gates & price immutability.

    - Returns False if any forbidden price/amount override key is present.
    - Returns False if `tool_name` is destructive and lacks a valid `confirm_token`.
    - Returns True for read-only / low-risk tools (or confirmed destructive tools).
    """
    payload = args or {}
    if any(k in payload for k in FORBIDDEN_PRICE_KEYS):
        return False
    if tool_name in DESTRUCTIVE_TOOLS:
        tok = str(payload.get("confirm_token") or "").strip()
        if not tok:
            return False
        _prune_expired()
        pending = _PENDING_CONFIRMS.get(tok)
        return bool(pending and pending.get("op") == tool_name)
    return tool_name in READ_ONLY_TOOLS or tool_name in LOW_RISK_TOOLS


def _prune_expired() -> None:
    now = time.monotonic()
    stale = [k for k, v in _PENDING_CONFIRMS.items() if v["expires_at"] < now]
    for k in stale:
        _PENDING_CONFIRMS.pop(k, None)


def _gen_token(op: str, args: dict[str, Any], restaurant_id: int) -> str:
    """Stage a single-use confirm token for a destructive shift operation."""
    _prune_expired()
    token = secrets.token_urlsafe(16)
    _PENDING_CONFIRMS[token] = {
        "op": op,
        "args": args,
        "restaurant_id": restaurant_id,
        "expires_at": time.monotonic() + _TOKEN_TTL,
    }
    return token


def _consume_token(token: str, restaurant_id: int) -> dict[str, Any] | None:
    """Consume a staged confirm token if valid for `restaurant_id`."""
    _prune_expired()
    pending = _PENDING_CONFIRMS.pop(token, None)
    if pending is None or pending["restaurant_id"] != restaurant_id:
        return None
    return pending


def _emit_adal(conn, restaurant_id: int, action: str, summary: str, payload: dict, *, session_id: int | None = None, status: str = "ok") -> None:
    agent_mesh.emit_event(
        conn,
        restaurant_id,
        "@Kavya",
        "@AdaL",
        "adal",
        action,
        summary,
        payload,
        session_id=session_id,
        status=status,
    )


# ---------------------------------------------------------------------------
# Read-only operations
# ---------------------------------------------------------------------------

def _get_shift_summary(conn, restaurant_id: int) -> dict:
    """Today's SQLite-verified sales totals, top items, active occupancy, pending calls."""
    sales = upgrades.restaurant_sales(conn, restaurant_id, top_n=5)
    sales.pop("_items", None)
    placeholders = ",".join("?" * len(ACTIVE_SESSION_STATUSES))
    occupied = conn.execute(
        f"SELECT COUNT(*) FROM table_sessions s JOIN tables t ON t.id = s.table_id "
        f"WHERE t.restaurant_id = ? AND s.status IN ({placeholders})",
        (restaurant_id, *ACTIVE_SESSION_STATUSES),
    ).fetchone()[0]
    pending_calls = conn.execute(
        "SELECT COUNT(*) FROM waiter_calls wc "
        "JOIN table_sessions s ON s.id = wc.session_id "
        "JOIN tables t ON t.id = s.table_id "
        "WHERE t.restaurant_id = ? AND wc.done = 0",
        (restaurant_id,),
    ).fetchone()[0]
    return {
        "ok": True,
        "op": "get_shift_summary",
        "total_revenue_paise": sales.get("collected_paise", 0),
        "online_paise": sales.get("online_paise", 0),
        "cash_paise": sales.get("cash_paise", 0),
        "bills_today": sales.get("bills", 0),
        "top_items": sales.get("top_items", []),
        "occupied_tables": occupied,
        "pending_waiter_calls": pending_calls,
    }


def _list_active_tables(conn, restaurant_id: int) -> list[dict]:
    placeholders = ",".join("?" * len(ACTIVE_SESSION_STATUSES))
    active_rows = rows(conn.execute(
        "SELECT s.id AS session_id, t.id AS table_id, t.number AS table_number, s.status, s.started_at "
        "FROM table_sessions s JOIN tables t ON t.id = s.table_id "
        f"WHERE t.restaurant_id = ? AND s.status IN ({placeholders}) "
        "ORDER BY t.number, s.id",
        (restaurant_id, *ACTIVE_SESSION_STATUSES),
    ))
    return [
        {
            "session_id": r["session_id"],
            "table_id": r["table_id"],
            "table_number": r["table_number"],
            "status": r["status"],
            "started_at": r["started_at"],
            "running_total_paise": m._bill_paise(conn, r["session_id"]),
        }
        for r in active_rows
    ]


def _list_pending_calls(conn, restaurant_id: int) -> list[dict]:
    call_rows = rows(conn.execute(
        "SELECT wc.id AS call_id, s.id AS session_id, t.number AS table_number, wc.reason, wc.created_at "
        "FROM waiter_calls wc "
        "JOIN table_sessions s ON s.id = wc.session_id "
        "JOIN tables t ON t.id = s.table_id "
        "WHERE t.restaurant_id = ? AND wc.done = 0 "
        "ORDER BY wc.created_at",
        (restaurant_id,),
    ))
    return [
        {
            "call_id": r["call_id"],
            "session_id": r["session_id"],
            "table_number": r["table_number"],
            "reason": r["reason"] or "Waiter requested",
            "created_at": r["created_at"],
        }
        for r in call_rows
    ]


# ---------------------------------------------------------------------------
# Resolution helpers & Two-phase gated operations
# ---------------------------------------------------------------------------

def _resolve_active_session(conn, restaurant_id: int, *, session_id: int = 0, table_id: int = 0, table_number: int = 0) -> dict:
    placeholders = ",".join("?" * len(ACTIVE_SESSION_STATUSES))
    if session_id:
        s = row(conn.execute(
            f"SELECT s.*, t.number AS table_number, t.restaurant_id "
            f"FROM table_sessions s JOIN tables t ON t.id = s.table_id "
            f"WHERE s.id = ? AND t.restaurant_id = ? AND s.status IN ({placeholders})",
            (session_id, restaurant_id, *ACTIVE_SESSION_STATUSES),
        ).fetchone())
    elif table_id or table_number:
        col = "t.id" if table_id else "t.number"
        val = table_id or table_number
        s = row(conn.execute(
            f"SELECT s.*, t.number AS table_number, t.restaurant_id "
            f"FROM table_sessions s JOIN tables t ON t.id = s.table_id "
            f"WHERE {col} = ? AND t.restaurant_id = ? AND s.status IN ({placeholders}) "
            "ORDER BY s.id DESC LIMIT 1",
            (val, restaurant_id, *ACTIVE_SESSION_STATUSES),
        ).fetchone())
    else:
        raise HTTPError(400, "Provide session_id, table_id, or table_number.")
    if s is None:
        raise HTTPError(404, "No active session found for that table.")
    return s


def _stage_free_table(conn, restaurant_id: int, *, session_id: int = 0, table_id: int = 0, table_number: int = 0, force: bool = False) -> dict:
    s = _resolve_active_session(conn, restaurant_id, session_id=session_id, table_id=table_id, table_number=table_number)
    unpaid = m._bill_paise(conn, s["id"]) if s["status"] != PAID else 0
    if unpaid > 0 and not force:
        raise HTTPError(409, f"Table {s['table_number']} has an unpaid bill of ₹{unpaid // 100}. Settle first or pass force=true.")
    token = _gen_token("free_table", {"session_id": s["id"], "table_number": s["table_number"], "force": force}, restaurant_id)
    _emit_adal(
        conn, restaurant_id, "propose_free_table",
        f"AdaL proposed freeing Table {s['table_number']} (awaiting owner confirm)",
        {"session_id": s["id"], "table_number": s["table_number"]},
        session_id=s["id"], status="proposed",
    )
    return {
        "ok": True,
        "requires_confirmation": True,
        "op": "free_table",
        "session_id": s["id"],
        "table_number": s["table_number"],
        "proposal": f"Free Table {s['table_number']} and close session #{s['id']}?",
        "confirm_token": token,
        "expires_in_seconds": int(_TOKEN_TTL),
    }


def _execute_free_table(conn, restaurant_id: int, args: dict[str, Any]) -> dict:
    sid = int(args["session_id"])
    s = m._owner_session(conn, sid, {"restaurant_id": restaurant_id})
    if s["status"] in ACTIVE_SESSION_STATUSES:
        unpaid = m._bill_paise(conn, sid)
        if s["status"] != PAID and unpaid > 0 and not args.get("force"):
            raise HTTPError(409, "This table has an unpaid bill.")
        ts = now_iso()
        conn.execute(
            "UPDATE orders SET status = ?, reject_reason = 'Table closed', updated_at = ? "
            "WHERE session_id = ? AND status = ?",
            (ORDER_REJECTED, ts, sid, PENDING),
        )
        conn.execute("UPDATE table_sessions SET status = ?, closed_at = ? WHERE id = ?", (CLOSED, ts, sid))
        conn.execute("UPDATE tables SET merged_into = NULL WHERE merged_into = ?", (s["table_id"],))
        conn.execute("UPDATE payments SET status = 'CANCELLED' WHERE session_id = ? AND status = 'ACTIVE'", (sid,))
        conn.execute("UPDATE waiter_calls SET done = 1 WHERE session_id = ?", (sid,))
    _emit_adal(
        conn, restaurant_id, "free_table",
        f"Owner confirmed: AdaL freed Table {s['table_number']}",
        {"session_id": sid, "table_number": s["table_number"]},
        session_id=sid, status="ok",
    )
    return {"ok": True, "op": "free_table", "session_id": sid, "table_number": s["table_number"], "status": "freed"}


def _stage_mark_item_unavailable(conn, restaurant_id: int, item_id: int) -> dict:
    item = row(conn.execute(
        "SELECT id, name, available FROM menu_items WHERE id = ? AND restaurant_id = ? AND deleted = 0",
        (item_id, restaurant_id),
    ).fetchone())
    if item is None:
        raise HTTPError(404, f"Menu item {item_id} not found for this restaurant.")
    token = _gen_token("mark_item_unavailable", {"item_id": item_id, "name": item["name"]}, restaurant_id)
    _emit_adal(
        conn, restaurant_id, "propose_mark_unavailable",
        f"AdaL proposed marking '{item['name']}' out of stock (awaiting owner confirm)",
        {"item_id": item_id, "name": item["name"]},
        status="proposed",
    )
    return {
        "ok": True,
        "requires_confirmation": True,
        "op": "mark_item_unavailable",
        "item_id": item_id,
        "name": item["name"],
        "proposal": f"Mark '{item['name']}' as unavailable for this shift?",
        "confirm_token": token,
        "expires_in_seconds": int(_TOKEN_TTL),
    }


def _execute_mark_item_unavailable(conn, restaurant_id: int, args: dict[str, Any]) -> dict:
    item_id = int(args["item_id"])
    cur = conn.execute(
        "UPDATE menu_items SET available = 0 WHERE id = ? AND restaurant_id = ? AND deleted = 0",
        (item_id, restaurant_id),
    )
    if not cur.rowcount:
        raise HTTPError(404, f"Menu item {item_id} not found.")
    name_row = conn.execute("SELECT name FROM menu_items WHERE id = ?", (item_id,)).fetchone()
    name = name_row["name"] if name_row else str(item_id)
    _emit_adal(
        conn, restaurant_id, "mark_item_unavailable",
        f"Owner confirmed: AdaL marked '{name}' unavailable",
        {"item_id": item_id, "name": name},
        status="ok",
    )
    return {"ok": True, "op": "mark_item_unavailable", "item_id": item_id, "name": name, "available": False}


def _stage_cash_settle(conn, restaurant_id: int, session_id: int) -> dict:
    s = m._owner_session(conn, session_id, {"restaurant_id": restaurant_id})
    if s["status"] not in (OPEN, BILL_REQUESTED):
        raise HTTPError(409, "This table can't be marked as paid in cash now.")
    total_paise = m._bill_paise(conn, session_id)
    token = _gen_token("cash_settle", {"session_id": session_id, "table_number": s["table_number"]}, restaurant_id)
    _emit_adal(
        conn, restaurant_id, "propose_cash_settle",
        f"AdaL proposed cash settlement of ₹{total_paise // 100} for Table {s['table_number']} (awaiting owner confirm)",
        {"session_id": session_id, "total_paise": total_paise},
        session_id=session_id, status="proposed",
    )
    return {
        "ok": True,
        "requires_confirmation": True,
        "op": "cash_settle",
        "session_id": session_id,
        "table_number": s["table_number"],
        "total_paise": total_paise,
        "proposal": f"Record SQLite-verified cash payment of ₹{total_paise // 100} for Table {s['table_number']}?",
        "confirm_token": token,
        "expires_in_seconds": int(_TOKEN_TTL),
    }


def _execute_cash_settle(req: Request, owner: dict, args: dict[str, Any]) -> dict:
    sid = int(args["session_id"])
    with db() as conn:
        amount = m._bill_paise(conn, sid)
    # Reuse the verified cashier_cash flow (checks online Cashfree payments too)
    m.cashier_cash(req, sid)
    with db() as conn:
        _emit_adal(
            conn, owner["restaurant_id"], "cash_settle",
            f"Owner confirmed: AdaL settled Table {args.get('table_number')} in cash (₹{amount // 100})",
            {"session_id": sid, "total_paise": amount},
            session_id=sid, status="ok",
        )
    return {"ok": True, "op": "cash_settle", "session_id": sid, "total_paise": amount, "settled": True}


def _resolve_waiter_call(conn, restaurant_id: int, call_id: int) -> dict:
    cur = conn.execute(
        "UPDATE waiter_calls SET done = 1 WHERE id = ? AND session_id IN ("
        "  SELECT s.id FROM table_sessions s JOIN tables t ON t.id = s.table_id WHERE t.restaurant_id = ?"
        ")",
        (call_id, restaurant_id),
    )
    if not cur.rowcount:
        raise HTTPError(404, f"Waiter call {call_id} not found.")
    _emit_adal(
        conn, restaurant_id, "waiter_call_done",
        f"AdaL resolved waiter call #{call_id}",
        {"call_id": call_id},
    )
    return {"ok": True, "op": "waiter_call_done", "call_id": call_id, "status": "resolved"}


# ---------------------------------------------------------------------------
# HTTP Routes: /api/adal/ops
# ---------------------------------------------------------------------------

@route("GET", "/api/adal/ops")
def adal_ops_read(req: Request):
    """Read-only AdaL operations (`get_shift_summary`, `list_active_tables`, `list_pending_calls`)."""
    owner = require_owner(req)
    restaurant_id = owner["restaurant_id"]
    op = str(req.query.get("op") or "").strip()
    if op not in READ_ONLY_TOOLS:
        raise HTTPError(400, f"Unknown read op: {op!r}. Use: get_shift_summary, list_active_tables, list_pending_calls.")
    with db() as conn:
        if op == "get_shift_summary":
            return _get_shift_summary(conn, restaurant_id)
        if op == "list_active_tables":
            return {"ok": True, "op": op, "tables": _list_active_tables(conn, restaurant_id)}
        return {"ok": True, "op": op, "calls": _list_pending_calls(conn, restaurant_id)}


@route("POST", "/api/adal/ops")
def adal_ops_write(req: Request):
    """Mutation / dispatch endpoint for AdaL Action Copilot.

    Phase 1 (stage): POST {"op": "...", ...} -> returns {proposal, confirm_token, ...}
    Phase 2 (execute): POST {"confirm_token": "..."} -> executes the staged op.
    """
    owner = require_owner(req)
    restaurant_id = owner["restaurant_id"]
    body = req.json()

    # Guard: block any attempt by an agent or caller to pass/override prices or totals
    if any(k in body for k in FORBIDDEN_PRICE_KEYS):
        with db() as conn:
            _emit_adal(
                conn, restaurant_id, "price_tamper_blocked",
                "Blocked AdaL op containing forbidden price/amount parameter",
                {"keys": sorted(k for k in body if k in FORBIDDEN_PRICE_KEYS)},
                status="blocked",
            )
        raise HTTPError(403, "Prices are locked to verified restaurant records and cannot be set or modified by AI.")

    confirm_token = str(body.get("confirm_token") or "").strip()
    if confirm_token:
        pending = _consume_token(confirm_token, restaurant_id)
        if pending is None:
            raise HTTPError(400, "Invalid or expired confirm_token. Stage the operation again.")
        op = pending["op"]
        args = pending["args"]
        if op == "cash_settle":
            return _execute_cash_settle(req, owner, args)
        with db() as conn:
            if op == "free_table":
                return _execute_free_table(conn, restaurant_id, args)
            if op == "mark_item_unavailable":
                return _execute_mark_item_unavailable(conn, restaurant_id, args)
        raise HTTPError(400, f"Unknown pending op: {op!r}")

    op = str(body.get("op") or "").strip()
    with db() as conn:
        if op == "free_table":
            return _stage_free_table(
                conn,
                restaurant_id,
                session_id=int(body.get("session_id") or 0),
                table_id=int(body.get("table_id") or 0),
                table_number=int(body.get("table_number") or 0),
                force=bool(body.get("force")),
            )
        if op == "mark_item_unavailable":
            item_id = int(body.get("item_id") or 0)
            if not item_id:
                raise HTTPError(400, "item_id is required.")
            return _stage_mark_item_unavailable(conn, restaurant_id, item_id)
        if op == "cash_settle":
            sid = int(body.get("session_id") or 0)
            if not sid and (body.get("table_number") or body.get("table_id")):
                s = _resolve_active_session(
                    conn, restaurant_id,
                    table_id=int(body.get("table_id") or 0),
                    table_number=int(body.get("table_number") or 0),
                )
                sid = s["id"]
            if not sid:
                raise HTTPError(400, "session_id or table_number is required.")
            return _stage_cash_settle(conn, restaurant_id, sid)
        if op == "waiter_call_done":
            call_id = int(body.get("call_id") or 0)
            if not call_id:
                raise HTTPError(400, "call_id is required.")
            return _resolve_waiter_call(conn, restaurant_id, call_id)
        if op == "get_shift_summary":
            return _get_shift_summary(conn, restaurant_id)
        if op == "list_active_tables":
            return {"ok": True, "op": op, "tables": _list_active_tables(conn, restaurant_id)}
        if op == "list_pending_calls":
            return {"ok": True, "op": op, "calls": _list_pending_calls(conn, restaurant_id)}

    raise HTTPError(400, f"Unknown op: {op!r}")
