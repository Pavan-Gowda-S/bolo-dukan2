"""Tests for .finch/skills/* agentskills.io SKILL.md manifests and runnable minitools."""
import json
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / ".finch" / "skills"


def run_tool(rel_path: str, payload: dict) -> dict:
    proc = subprocess.run(
        [sys.executable, str(ROOT / rel_path), "--json", json.dumps(payload)],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


class FinchSkillTests(unittest.TestCase):
    def test_index_and_manifests_exist(self):
        idx = json.loads((SKILLS_DIR / "index.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(idx["skills"]), 5)
        for entry in idx["skills"]:
            md = (ROOT / entry["url"].lstrip("/")).read_text(encoding="utf-8")
            self.assertTrue(md.startswith("---\n"), entry["name"])
            self.assertIn(f"name: {entry['name']}", md)
            self.assertTrue((ROOT / entry["script"]).exists(), entry["script"])

    def test_menu_matcher_minitool(self):
        menu = [
            {"id": 1, "name": "Masala Dosa", "name_local": "ಮಸಾಲೆ ದೋಸೆ", "price_paise": 8000, "available": 1},
            {"id": 2, "name": "Filter Coffee", "name_local": "ಕಾಫಿ", "price_paise": 3000, "available": 1},
        ]
        res = run_tool(
            ".finch/skills/menu-matcher/scripts/match_menu.py",
            {"raw_items": [{"name": "masala dose", "qty": 2}, {"name": "kaapi", "qty": 1}], "menu": menu},
        )
        self.assertTrue(res["ok"])
        self.assertEqual(res["total_paise"], 19000)
        self.assertEqual([(l["name"], l["qty"]) for l in res["lines"]], [("Masala Dosa", 2), ("Filter Coffee", 1)])

    def test_budget_architect_minitool(self):
        menu = [
            {"id": 1, "name": "Masala Dosa", "category": "Main Course", "price_paise": 8000, "available": 1},
            {"id": 2, "name": "Filter Coffee", "category": "Beverages", "price_paise": 3000, "available": 1},
        ]
        res = run_tool(
            ".finch/skills/budget-architect/scripts/build_basket.py",
            {"budget_paise": 25000, "people": 2, "meal": "dinner", "menu": menu},
        )
        self.assertTrue(res["ok"])
        self.assertLessEqual(res["total_paise"], 25000)

    def test_bill_splitter_and_sales_auditor_and_kitchen(self):
        split_res = run_tool(".finch/skills/bill-splitter/scripts/split_bill.py", {"mode": "equal", "total_paise": 10000, "n": 3})
        self.assertEqual(sum(split_res["shares"]), 10000)
        self.assertEqual(split_res["shares"], [3334, 3333, 3333])

        audit_res = run_tool(
            ".finch/skills/sales-auditor/scripts/audit_sales.py",
            {
                "bills": [{"session_id": 1, "table": 1, "amount_paise": 19000, "method": "online", "link_id": "cf_1", "settled_at": "2026-11-30T10:00:00+00:00"}],
                "items": [{"name": "Masala Dosa", "qty": 2, "unit_price_paise": 8000}, {"name": "Quiz Tea", "qty": 1, "unit_price_paise": 0}],
            },
        )
        self.assertEqual(audit_res["collected_paise"], 19000)
        self.assertEqual(audit_res["top_items"], [{"name": "Masala Dosa", "qty": 2}])

        kit_res = run_tool(
            ".finch/skills/kitchen-dispatcher/scripts/format_ticket.py",
            {"table_number": 4, "items": [{"qty": 2, "name": "Masala Dosa", "name_local": "ಮಸಾಲೆ ದೋಸೆ"}], "wait_minutes": 18},
        )
        self.assertTrue(kit_res["sla_breach"])
        self.assertIn("ಟೇಬಲ್ 4", kit_res["text_kn"])
        self.assertEqual(kit_res["escalation_target"], "@Maya (Agent37 Hermes)")
