---
name: bolo-kitchen-dispatcher
description: Generate deterministic Kannada and English kitchen dispatch tickets, waiter voice prompts, and SLA wait-time escalation flags for Agent37 Hermes and BAND rooms.
---

# Bolo Dukaan Kitchen Dispatcher

Use this skill when `@Chef` accepts a table order or when `@Maya` checks pending orders / unanswered waiter calls for >15 minute SLA escalation.

## Rules
- Spoken Kannada and English lines come exclusively from verified templates and DB item names.
- Never include guest phone numbers or raw payment secrets in kitchen display broadcasts.

## Minitool Command
Run from repository root:
```bash
python .finch/skills/kitchen-dispatcher/scripts/format_ticket.py --json '{"table_number":4,"items":[{"qty":2,"name":"Masala Dosa","name_local":"ಮಸಾಲೆ ದೋಸೆ"}],"wait_minutes":17}'
```
