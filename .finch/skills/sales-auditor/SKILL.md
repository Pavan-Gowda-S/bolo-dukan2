---
name: bolo-sales-auditor
description: Compute verified-only daily restaurant revenue, online-vs-cash split, average bill size, and top-selling paid items directly from settled bill records.
---

# Bolo Dukaan Sales Auditor

Use this skill when the owner asks by voice (`@Kavya` -> `@Maya`) for daily collection, average ticket, payment method breakdown, or top items.

## Rules
- Count only settled, verified bills (`PAID`, `PAID_CASH`, `CLOSED` with `settled_paise > 0`).
- Ignore ₹0 promotional / quiz / roulette freebies in top-selling quantity rankings.

## Minitool Command
Run from repository root:
```bash
python .finch/skills/sales-auditor/scripts/audit_sales.py --json '{"bills":[...],"items":[...],"top_n":3}'
```
