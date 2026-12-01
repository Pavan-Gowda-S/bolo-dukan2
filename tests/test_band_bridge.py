"""Tests for app/band_bridge.py: BAND payload formatting, mentions, REST dispatch, and YAML fallback."""
from unittest.mock import patch

from app import band_bridge
from tests.test_restaurant_upgrades import Base, call, config


class BandBridgeTests(Base):
    def setUp(self):
        super().setUp()
        self._band_saved = (
            config.FEATURE_AGENT_MESH,
            config.BAND_API_KEY,
            config.BAND_ROOM_ID,
            config.BAND_BRIDGE_WEBHOOK,
        )
        config.FEATURE_AGENT_MESH = True
        config.BAND_API_KEY = "band_u_test_key"
        config.BAND_ROOM_ID = "room-uuid-123"
        config.BAND_BRIDGE_WEBHOOK = ""

    def tearDown(self):
        (
            config.FEATURE_AGENT_MESH,
            config.BAND_API_KEY,
            config.BAND_ROOM_ID,
            config.BAND_BRIDGE_WEBHOOK,
        ) = self._band_saved
        super().tearDown()

    def test_resolve_mention_and_payload_format(self):
        mention = band_bridge.resolve_mention("@Chef")
        self.assertEqual(mention["name"], "Chef Kitchen")
        self.assertIn("/", mention["handle"])

        payload = band_bridge.build_chat_message_payload(
            from_agent="@Kavya",
            to_agent="@Chef",
            event_type="voice_intent",
            summary="Table 2 ordered Masala Dosa",
            trace_id="tr_abc123",
            metadata={"table_id": 2},
        )
        msg = payload["message"]
        self.assertTrue(msg["content"].startswith("@" + mention["handle"]))
        self.assertIn("tr_abc123", msg["content"])
        self.assertEqual(msg["mentions"][0]["id"], mention["id"])

    def test_send_event_dispatches_to_band_human_api(self):
        captured = {}

        def fake_http(method, url, body=None, headers=None, timeout=8.0):
            captured["method"] = method
            captured["url"] = url
            captured["body"] = body
            captured["headers"] = headers
            return 201, {"ok": True}

        with patch.object(band_bridge, "http_request", side_effect=fake_http):
            ok = band_bridge.send_event(
                from_agent="@Guest",
                to_agent="@Chef",
                event_type="order_placed",
                summary="Order #7 for Table 3",
                trace_id="tr_xyz",
                block=True,
            )
        self.assertTrue(ok)
        self.assertEqual(captured["method"], "POST")
        self.assertTrue(captured["url"].endswith("/me/chats/room-uuid-123/messages"))
        self.assertEqual(captured["headers"]["X-API-Key"], "band_u_test_key")
        self.assertEqual(captured["body"]["message"]["mentions"][0]["name"], "Chef Kitchen")

    def test_send_event_prefers_webhook_when_configured(self):
        config.BAND_BRIDGE_WEBHOOK = "https://example.invalid/band-hook"
        captured = {}

        def fake_http(method, url, body=None, headers=None, timeout=8.0):
            captured["url"] = url
            captured["body"] = body
            return 200, {}

        with patch.object(band_bridge, "http_request", side_effect=fake_http):
            ok = band_bridge.send_event(
                from_agent="@Kavya",
                to_agent="@Arjun",
                event_type="bill_requested",
                summary="Bill for Table 1",
                block=True,
            )
        self.assertTrue(ok)
        self.assertEqual(captured["url"], "https://example.invalid/band-hook")
        self.assertEqual(captured["body"]["action"], "bill_requested")

    def test_agent_mesh_forwards_through_band_bridge(self):
        calls = []
        with patch.object(band_bridge, "send_event", side_effect=lambda **kw: calls.append(kw) or True):
            s, r, _ = call("POST", "/api/agent-mesh/simulate", {"text": "2 masala dosa", "table_number": 4}, self.owner)
        self.assertEqual(s, 200, r)
        self.assertGreaterEqual(len(calls), 1)
