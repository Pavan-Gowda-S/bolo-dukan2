---
name: bolo-menu-matcher
description: Match spoken multilingual restaurant order phrases (Kannada, Hindi, Tamil, Telugu, English aliases) deterministically against database menu prices in paise. Never invent dishes or prices.
---

# Bolo Dukaan Menu Matcher

Use this skill whenever `@Kavya` (Voice Concierge) or `@Ravi` (Menu Specialist) extracts spoken dish names and needs verified database `menu_item_id`, canonical names, and exact integer `price_paise`.

## Rules
- Never invent menu items or guess prices.
- Quantity per item is clamped to `1..50`.
- Unavailable dishes must be reported cleanly in `unavailable` instead of silently dropped.

## Minitool Command
Run from repository root:
```bash
python .finch/skills/menu-matcher/scripts/match_menu.py --json '{"raw_items":[{"name":"masala dose","qty":2}],"menu":[{"id":1,"name":"Masala Dosa","name_local":"ಮಸಾಲೆ ದೋಸೆ","price_paise":8000,"available":1}]}'
```

## Output
JSON with `lines`, `total_paise`, `not_found`, and `unavailable`.
