---
name: bolo-bill-splitter
description: Split a restaurant bill equally or by phone-ordered items with exact integer-paise conservation so individual Cashfree UPI links always equal the exact bill total.
---

# Bolo Dukaan Bill Splitter

Use this skill when `@Arjun` (Billing Agent) splits a requested table bill either equally among `2..20` guests or per-phone with shared dishes.

## Rules
- `sum(shares) == total_paise` strictly (remainder paise go deterministically to early shares).
- Only billable (`ACCEPTED`, `PREPARING`, `SERVED`) line items are included.

## Minitool Command
Run from repository root:
```bash
python .finch/skills/bill-splitter/scripts/split_bill.py --json '{"mode":"equal","total_paise":10000,"n":3}'
```
