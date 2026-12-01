"""Bolo Dukaan <-> BAND REST bridge (pure stdlib HTTP via app.net).

Publishes structured A2A handoff events into a BAND collaboration room using
either:
  1. `BAND_BRIDGE_WEBHOOK` (custom webhook URL if configured), or
  2. Official BAND Human API `POST {BAND_API_URL}/me/chats/{BAND_ROOM_ID}/messages`
     authenticated with `X-API-Key: <BAND_API_KEY>` and a verified `@mention`
     array matching room participants (`Kavya Voice`, `Chef Kitchen`, `Arjun Billing`).

Safe to import and run with zero third-party packages; async fire-and-forget
by default so guest/owner HTTP latency is never impacted.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from typing import Any

from app import config
from app.net import NetError, request as http_request

log = logging.getLogger(__name__)

# Default BAND room agent handles/IDs loaded from agents/agent_config.yaml when present,
# or resolved cleanly via short alias (@Kavya, @Chef, @Arjun, @Maya, @KitchenTV).
_DEFAULT_PARTICIPANTS: dict[str, dict[str, str]] = {
    "kavya": {
        "id": "e8998266-4edf-4cfb-a09a-076036ea0f8d",
        "handle": "pg0061375/kavya-voice",
        "name": "Kavya Voice",
    },
    "chef": {
        "id": "a54f58ba-a5d5-4171-822d-1d417ab0a4d0",
        "handle": "pg0061375/chef-kitchen",
        "name": "Chef Kitchen",
    },
    "arjun": {
        "id": "1e7d7404-8499-496a-a28c-28595898fa94",
        "handle": "pg0061375/arjun-billing",
        "name": "Arjun Billing",
    },
}

_ALIAS_MAP = {
    "kavya": "kavya",
    "kavya voice": "kavya",
    "guest": "kavya",
    "chef": "chef",
    "chef kitchen": "chef",
    "kitchentv": "chef",
    "arjun": "arjun",
    "arjun billing": "arjun",
    "ravi": "kavya",
    "maya": "kavya",
    "sla": "chef",
}

_CACHED_CREDS: dict[str, dict[str, Any]] | None = None


def load_agent_credentials(force_reload: bool = False) -> dict[str, dict[str, Any]]:
    """Load per-agent IDs/handles/keys from gitignored `agents/agent_config.yaml` if present.

    Does not fail if PyYAML is absent in the main server environment; parses
    simple YAML keys gracefully when needed.
    """
    global _CACHED_CREDS
    if _CACHED_CREDS is not None and not force_reload:
        return _CACHED_CREDS

    cfg_path = os.path.normpath(
        os.path.join(os.path.dirname(__file__), "..", "agents", "agent_config.yaml")
    )
    if not os.path.isfile(cfg_path):
        _CACHED_CREDS = {}
        return _CACHED_CREDS

    try:
        import yaml  # type: ignore

        with open(cfg_path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh) or {}
        _CACHED_CREDS = data.get("agents", {}) or {}
        return _CACHED_CREDS
    except ImportError:
        # Lightweight fallback parser if PyYAML isn't installed in core venv
        parsed: dict[str, dict[str, Any]] = {}
        current: str | None = None
        in_agents = False
        try:
            with open(cfg_path, encoding="utf-8") as fh:
                for raw in fh:
                    line = raw.rstrip("\r\n")
                    stripped = line.strip()
                    if not stripped or stripped.startswith("#"):
                        continue
                    if not line.startswith(" "):
                        in_agents = stripped.startswith("agents:")
                        current = None
                        continue
                    if not in_agents:
                        continue
                    indent = len(line) - len(line.lstrip(" "))
                    if indent == 2 and stripped.endswith(":"):
                        current = stripped[:-1].strip()
                        parsed[current] = {}
                    elif indent >= 4 and current and ":" in stripped:
                        k, v = stripped.split(":", 1)
                        parsed[current][k.strip()] = v.strip().strip('"').strip("'")
            _CACHED_CREDS = parsed
        except OSError:
            _CACHED_CREDS = {}
        return _CACHED_CREDS
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not load agent_config.yaml: %s", exc)
        _CACHED_CREDS = {}
        return _CACHED_CREDS


def resolve_mention(target_agent: str) -> dict[str, str]:
    """Map an agent label like '@Chef', 'Arjun', or '@Maya' to a BAND mention object."""
    key_norm = target_agent.lstrip("@").strip().lower()
    slot = _ALIAS_MAP.get(key_norm, "kavya")

    creds = load_agent_credentials()
    entry = creds.get(slot) or {}
    fallback = _DEFAULT_PARTICIPANTS[slot]
    return {
        "id": str(entry.get("agent_id") or fallback["id"]),
        "handle": str(entry.get("handle") or fallback["handle"]),
        "name": str(entry.get("display_name") or fallback["name"]),
    }


def build_chat_message_payload(
    *,
    from_agent: str,
    to_agent: str,
    event_type: str,
    summary: str,
    platform: str = "bolo-dukaan",
    trace_id: str = "",
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build exact BAND `POST /api/v1/me/chats/{chat_id}/messages` ChatMessageRequest body."""
    mention = resolve_mention(to_agent)
    handle = mention["handle"]
    trace_part = f" [trace:{trace_id}]" if trace_id else ""
    meta_bits = ""
    if metadata:
        compact = {k: v for k, v in metadata.items() if k in ("table_id", "table_number", "order_id", "status")}
        if compact:
            meta_bits = " " + json.dumps(compact, ensure_ascii=False)

    content = f"@{handle} [{platform}:{event_type}] {from_agent} -> {to_agent}: {summary}{trace_part}{meta_bits}"
    return {
        "message": {
            "content": content[:4000],
            "mentions": [mention],
        }
    }


def send_event(
    *,
    from_agent: str,
    to_agent: str,
    event_type: str,
    summary: str,
    platform: str = "bolo-dukaan",
    trace_id: str = "",
    metadata: dict[str, Any] | None = None,
    block: bool = False,
) -> bool:
    """Publish an A2A hop event to the BAND room or webhook. Never raises on network failure."""
    if not config.band_ready():
        return False

    webhook = config.BAND_BRIDGE_WEBHOOK
    if webhook:
        url = webhook
        headers: dict[str, str] = {}
        body: dict[str, Any] = {
            "platform": platform,
            "from_agent": from_agent,
            "to_agent": to_agent,
            "action": event_type,
            "summary": summary,
            "trace_id": trace_id,
            "ts": int(time.time()),
            **(metadata or {}),
        }
    elif config.BAND_API_KEY and config.BAND_ROOM_ID:
        url = f"{config.BAND_API_URL}/me/chats/{config.BAND_ROOM_ID}/messages"
        headers = {"X-API-Key": config.BAND_API_KEY}
        body = build_chat_message_payload(
            from_agent=from_agent,
            to_agent=to_agent,
            event_type=event_type,
            summary=summary,
            platform=platform,
            trace_id=trace_id,
            metadata=metadata,
        )
    else:
        return False

    if block:
        return _dispatch(url, body, headers)
    threading.Thread(target=_dispatch, args=(url, body, headers), daemon=True).start()
    return True


def _dispatch(url: str, body: dict[str, Any], headers: dict[str, str]) -> bool:
    try:
        status, resp = http_request("POST", url, body, headers, timeout=8.0)
        if status >= 400:
            log.warning("BAND bridge HTTP %s: %s", status, str(resp)[:200])
            return False
        return True
    except NetError as exc:
        log.warning("BAND bridge network error: %s", exc)
        return False


def send_voice_intent(
    *,
    table_id: int,
    intent: str,
    transcript: str,
    matched_items: list[dict] | None = None,
    trace_id: str = "",
) -> bool:
    summary = f"Table {table_id}: {intent}"
    if matched_items:
        names = ", ".join(str(i.get("name", "?")) for i in matched_items[:3])
        summary += f" -> [{names}]"
    return send_event(
        from_agent="@Kavya",
        to_agent="@Chef",
        event_type="voice_intent",
        summary=summary,
        trace_id=trace_id,
        metadata={"table_id": table_id, "intent": intent, "transcript": transcript[:240]},
    )


def send_order_placed(*, table_id: int, order_id: int, item_count: int, trace_id: str = "") -> bool:
    return send_event(
        from_agent="@Guest",
        to_agent="@Chef",
        event_type="order_placed",
        summary=f"Order #{order_id} placed for Table {table_id} ({item_count} items)",
        trace_id=trace_id,
        metadata={"table_id": table_id, "order_id": order_id, "item_count": item_count},
    )


def send_bill_requested(*, table_id: int, trace_id: str = "") -> bool:
    return send_event(
        from_agent="@Kavya",
        to_agent="@Arjun",
        event_type="bill_requested",
        summary=f"Bill requested for Table {table_id}",
        trace_id=trace_id,
        metadata={"table_id": table_id},
    )
