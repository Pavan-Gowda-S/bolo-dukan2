---
name: bolo-shift-ops
version: "1.0.0"
description: >
  Bolo Dukaan restaurant shift operations skill for AdaL.
  Provides table management, menu availability, cash settlement,
  waiter call management, and shift reporting — all with SQLite-grounded
  prices and mandatory human confirmation gates before destructive ops.
author: Bolo Dukaan Team
platform: adal
requires_confirmation:
  - free_table
  - mark_item_unavailable
  - cash_settle
---

# bolo-shift-ops — Bolo Dukaan Shift Operations Skill

This skill gives AdaL the ability to manage real-time restaurant operations during a shift.
All ₹ prices come from SQLite — AdaL **never** generates or modifies monetary values.

## Tools

### `free_table(table_id: int) → dict`
Mark a dining table as free after guest checkout.

**Requires human confirmation before execution.**

```
Input:  { "table_id": 3 }
Output: { "ok": true, "table_id": 3, "status": "free", "confirm_token": "..." }
```

Calls: `POST /api/adal/ops` → `{ "op": "free_table", "table_id": 3, "confirm_token": "..." }`

---

### `mark_item_unavailable(item_id: int) → dict`
Mark a menu item as out-of-stock for the rest of the shift.

**Requires human confirmation before execution.**

```
Input:  { "item_id": 7 }
Output: { "ok": true, "item_id": 7, "name": "Masala Dosa", "available": false, "confirm_token": "..." }
```

Calls: `POST /api/adal/ops` → `{ "op": "mark_item_unavailable", "item_id": 7, "confirm_token": "..." }`

---

### `cash_settle(session_id: str) → dict`
Record a cash payment settlement for a dining session.

**Requires human confirmation before execution. Never modifies the ₹ total — that comes from SQLite.**

```
Input:  { "session_id": "abc123" }
Output: { "ok": true, "session_id": "abc123", "total_paise": 19000, "settled": true, "confirm_token": "..." }
```

Calls: `POST /api/adal/ops` → `{ "op": "cash_settle", "session_id": "abc123", "confirm_token": "..." }`

---

### `waiter_call_done(call_id: int) → dict`
Dismiss / resolve a waiter call notification.

**No confirmation required — non-destructive.**

```
Input:  { "call_id": 42 }
Output: { "ok": true, "call_id": 42, "status": "resolved" }
```

Calls: `POST /api/adal/ops` → `{ "op": "waiter_call_done", "call_id": 42 }`

---

### `get_shift_summary() → dict`
Get today's sales totals, top-selling items, occupancy, and waiter call stats.

**Read-only — no confirmation required.**

```
Input:  {}
Output: {
  "total_revenue_paise": 125000,
  "sessions_today": 14,
  "top_items": [{"name": "Masala Dosa", "qty": 28}],
  "occupied_tables": 2,
  "pending_waiter_calls": 1
}
```

Calls: `GET /api/adal/ops?op=get_shift_summary`

---

### `list_active_tables() → list`
List currently occupied tables with session details.

**Read-only.**

Calls: `GET /api/adal/ops?op=list_active_tables`

---

### `list_pending_calls() → list`
List unresolved waiter calls with table number and reason.

**Read-only.**

Calls: `GET /api/adal/ops?op=list_pending_calls`

## Safety Guarantees

1. `price_paise`, `total_paise` values are ALWAYS from SQLite — AdaL reads them, never writes them.
2. `confirm_token` gates: destructive ops stage a token, return a proposal, and only execute after the token is re-submitted by the owner.
3. All ops require a valid `bd_owner` session cookie — unauthenticated calls return 401.
4. Lyzr RAI guardrail screens all input before any tool is called.
