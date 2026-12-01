"""Tests for app/agent37_client.py and scripts/deploy_agent37.py."""
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from app import agent37_client, db as database
from scripts.deploy_agent37 import deploy
from tests.test_restaurant_upgrades import Base, call, config


class Agent37ClientTests(Base):
    def setUp(self):
        super().setUp()
        self._a37_saved = (
            config.FEATURE_AGENT_MESH,
            config.AGENT37_API_KEY,
            config.AGENT37_HERMES_URL,
            config.AGENT37_HERMES_KEY,
        )
        config.FEATURE_AGENT_MESH = True
        config.AGENT37_API_KEY = ""
        config.AGENT37_HERMES_URL = ""
        config.AGENT37_HERMES_KEY = ""

    def tearDown(self):
        (
            config.FEATURE_AGENT_MESH,
            config.AGENT37_API_KEY,
            config.AGENT37_HERMES_URL,
            config.AGENT37_HERMES_KEY,
        ) = self._a37_saved
        super().tearDown()

    def test_offline_graceful_fallback(self):
        res = agent37_client.provision_instance("agent37-hermes", "test-hermes")
        self.assertFalse(res["ok"])
        self.assertEqual(res["provider"], "local-sla")
        self.assertFalse(agent37_client.escalate_sla("sla_order", "Table 1 slow", block=True))
        dry = deploy(dry_run=True)
        self.assertTrue(dry["ok"])
        self.assertEqual(len(dry["planned_instances"]), 2)

    def test_provision_and_hermes_respond_mock(self):
        config.AGENT37_API_KEY = "sk_live_test_123"
        config.AGENT37_HERMES_URL = "https://inst-abc.agent37.app"
        config.AGENT37_HERMES_KEY = "hk_secret_99"

        calls = []

        def fake_http(method, url, body=None, headers=None, timeout=10.0):
            calls.append((method, url, body, headers))
            if "/v1/instances" in url and "/public-ports" not in url:
                return 201, {"id": "inst-abc", "template": body.get("template")}
            if "/public-ports" in url:
                return 200, {"port": 8644, "prefix": "webhooks"}
            if "/v1/responses" in url:
                return 200, {"output_text": "Assign Runner 2 to Table 3 immediately."}
            return 200, {}

        with patch.object(agent37_client, "http_request", side_effect=fake_http):
            prov = agent37_client.provision_instance("agent37-hermes", "bolo-maya")
            self.assertTrue(prov["ok"])
            self.assertEqual(prov["id"], "inst-abc")
            self.assertEqual(prov["hermes_url"], "https://inst-abc.agent37.app/v1/responses")

            pub = agent37_client.expose_public_port("inst-abc")
            self.assertTrue(pub["ok"])
            self.assertEqual(pub["url"], "https://webhooks-inst-abc.agent37.app")

            sent = agent37_client.escalate_sla("sla_order", "Table 3 waiting 20m", table_number=3, block=True)
            self.assertTrue(sent)

        self.assertEqual(calls[0][3]["Authorization"], "Bearer sk_live_test_123")
        self.assertEqual(calls[2][1], "https://inst-abc.agent37.app/v1/responses")
        self.assertEqual(calls[2][3]["X-Agent37-Key"], "hk_secret_99")

    def test_sla_scan_triggers_hermes_hook(self):
        config.AGENT37_HERMES_URL = "https://inst-sla.agent37.app/v1/responses"
        config.AGENT37_HERMES_KEY = "hk_sla"

        sid, g = self.start(0)
        oid = self.order(sid, g, ((0, 1),))[1]["order_id"]
        call("POST", f"/api/orders/{oid}/status", {"status": "ACCEPTED"}, self.owner)
        old_ts = (datetime.now(timezone.utc) - timedelta(minutes=22)).isoformat(timespec="seconds")
        with database.db() as conn:
            conn.execute("UPDATE orders SET created_at = ? WHERE id = ?", (old_ts, oid))

        seen = []

        def fake_escalate(alert_type, details, *, table_number=None, block=False):
            seen.append((alert_type, table_number, details))
            return True

        with patch.object(agent37_client, "escalate_sla", side_effect=fake_escalate):
            s, sla, _ = call("POST", "/api/agent-mesh/sla-scan", {"sla_minutes": 15}, self.owner)
        self.assertEqual(s, 200, sla)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0][0], "sla_order")
        self.assertEqual(seen[0][1], 1)
