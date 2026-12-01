---
name: bolo-budget-architect
description: Build a guaranteed-within-budget multi-course restaurant basket (main, drink, dessert, starter) from integer paise menu prices without AI arithmetic.
---

# Bolo Dukaan Budget Architect

Use this skill when a guest speaks or requests a group meal budget (e.g., `"₹800 dinner for 4"`, `"₹500 breakfast for 2"`).

## Rules
- `total_paise` MUST NEVER exceed `budget_paise`.
- Optional leftover upsells go only in `suggestion` (never auto-added to the order).

## Minitool Command
Run from repository root:
```bash
python .finch/skills/budget-architect/scripts/build_basket.py --json '{"budget_paise":80000,"people":4,"meal":"dinner","menu":[...]}'
```
