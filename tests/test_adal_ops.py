"""Tests for app/adal_ops.py — AdaL Action Copilot confirmation gates & price immutability."""
from app import adal_ops
from app import db as database
from tests.test_restaurant_upgrades import Base, call, config


class AdalOpsTests(Base):
    def setUp(self):
        super().setUp()
        self._saved_mesh = config.FEATURE_AGENT_MESH
        config.FEATURE_AGENT_MESH = True

    def tearDown(self):
        config.FEATURE_AGENT_MESH = self._saved_mesh
        super().tearDown()

    def test_auth_required_and_can_use_tool_gate(self):
        self.assertEqual(call("GET", "/api/adal/ops?op=get_shift_summary")[0], 401)
        self.assertEqual(call("POST", "/api/adal/ops", {"op": "get_shift_summary"})[0], 401)

        # Read-only and low-risk tools allowed directly
        self.assertTrue(adal_ops.can_use_tool("get_shift_summary", {}))
        self.assertTrue(adal_ops.can_use_tool("list_active_tables", {}))
        self.assertTrue(adal_ops.can_use_tool("waiter_call_done", {"call_id": 1}))

        # Destructive tools blocked without a valid staged confirm_token
        self.assertFalse(adal_ops.can_use_tool("free_table", {"table_number": 1}))
        self.assertFalse(adal_ops.can_use_tool("mark_item_unavailable", {"item_id": 1}))
        self.assertFalse(adal_ops.can_use_tool("cash_settle", {"session_id": 1, "confirm_token": "bogus"}))

        # Forbidden price parameters ALWAYS blocked even on read-only tools
        self.assertFalse(adal_ops.can_use_tool("get_shift_summary", {"price_paise": 100}))
        self.assertFalse(adal_ops.can_use_tool("cash_settle", {"session_id": 1, "amount": 1}))

    def test_price_tampering_rejected_403(self):
        s, res, _ = call(
            "POST",
            "/api/adal/ops",
            {"op": "cash_settle", "session_id": 1, "total_paise": 100},
            self.owner,
        )
        self.assertEqual(s, 403, res)

    def test_mark_item_unavailable_two_phase_confirm_gate(self):
        item = self.menu[0]
        # Phase 1: Stage proposal — item must remain available in DB
        s, stage, _ = call("POST", "/api/adal/ops", {"op": "mark_item_unavailable", "item_id": item["id"]}, self.owner)
        self.assertEqual(s, 200, stage)
        self.assertTrue(stage["requires_confirmation"])
        tok = stage["confirm_token"]
        self.assertTrue(adal_ops.can_use_tool("mark_item_unavailable", {"confirm_token": tok}))

        menu_now = call("GET", "/api/owner/menu", cookie=self.owner)[1]["items"]
        self.assertEqual(next(m for m in menu_now if m["id"] == item["id"])["available"], 1)

        # Phase 2: Confirm token executes mutation
        s, done, _ = call("POST", "/api/adal/ops", {"confirm_token": tok}, self.owner)
        self.assertEqual(s, 200, done)
        self.assertFalse(done["available"])

        menu_after = call("GET", "/api/owner/menu", cookie=self.owner)[1]["items"]
        self.assertEqual(next(m for m in menu_after if m["id"] == item["id"])["available"], 0)

        # Token is single-use
        s_reuse, _, _ = call("POST", "/api/adal/ops", {"confirm_token": tok}, self.owner)
        self.assertEqual(s_reuse, 400)

    def test_read_ops_waiter_call_cash_settle_and_free_table(self):
        # Start table 1 session, place order (2*80 + 1*30 = 190 INR = 19000 paise), accept order, raise waiter call
        sid, g = self.start(0)
        oid = self.order(sid, g, ((0, 2), (1, 1)))[1]["order_id"]
        self.assertEqual(call("POST", f"/api/orders/{oid}/status", {"status": "ACCEPTED"}, self.owner)[0], 200)
        self.assertEqual(call("POST", f"/api/session/{sid}/call-waiter", {"reason": "Extra chutney"}, headers=g)[0], 200)

        # List active tables & pending waiter calls
        s, tbls, _ = call("GET", "/api/adal/ops?op=list_active_tables", cookie=self.owner)
        self.assertEqual(s, 200, tbls)
        self.assertEqual(len(tbls["tables"]), 1)
        self.assertEqual(tbls["tables"][0]["running_total_paise"], 19000)

        s, calls_res, _ = call("GET", "/api/adal/ops?op=list_pending_calls", cookie=self.owner)
        self.assertEqual(s, 200, calls_res)
        self.assertEqual(len(calls_res["calls"]), 1)
        call_id = calls_res["calls"][0]["call_id"]

        # Resolve waiter call (low-risk -> no confirm gate)
        s, wc_done, _ = call("POST", "/api/adal/ops", {"op": "waiter_call_done", "call_id": call_id}, self.owner)
        self.assertEqual(s, 200, wc_done)
        self.assertEqual(wc_done["status"], "resolved")

        # Cannot free table with unpaid bill unless settled or force=True
        s_unpaid, _, _ = call("POST", "/api/adal/ops", {"op": "free_table", "table_number": 1}, self.owner)
        self.assertEqual(s_unpaid, 409)

        # Stage and confirm cash_settle — amount comes purely from SQLite (19000 paise)
        s, st_cash, _ = call("POST", "/api/adal/ops", {"op": "cash_settle", "session_id": sid}, self.owner)
        self.assertEqual(s, 200, st_cash)
        self.assertEqual(st_cash["total_paise"], 19000)

        s, paid, _ = call("POST", "/api/adal/ops", {"confirm_token": st_cash["confirm_token"]}, self.owner)
        self.assertEqual(s, 200, paid)
        self.assertTrue(paid["settled"])
        self.assertEqual(paid["total_paise"], 19000)

        # Shift summary now shows SQLite-verified revenue 19000
        s, summary, _ = call("GET", "/api/adal/ops?op=get_shift_summary", cookie=self.owner)
        self.assertEqual(s, 200, summary)
        self.assertEqual(summary["total_revenue_paise"], 19000)
        self.assertEqual(summary["pending_waiter_calls"], 0)

        # Start table 2 (empty bill) and confirm free_table
        sid2, _ = self.start(1)
        s, st_free, _ = call("POST", "/api/adal/ops", {"op": "free_table", "table_number": 2}, self.owner)
        self.assertEqual(s, 200, st_free)
        s, freed, _ = call("POST", "/api/adal/ops", {"confirm_token": st_free["confirm_token"]}, self.owner)
        self.assertEqual(s, 200, freed)
        with database.db() as conn:
            status = conn.execute("SELECT status FROM table_sessions WHERE id = ?", (sid2,)).fetchone()["status"]
        self.assertEqual(status, database.CLOSED)
