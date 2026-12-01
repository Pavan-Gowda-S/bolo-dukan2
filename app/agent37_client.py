"""app/agent37_client.py — Agent37 Cloud Sandbox & Hermes SLA Escalation client.

Pure-stdlib HTTPS client over `app.net.request` supporting:
  1. Sandbox Management API (`https://api.agent37.com/v1`):
     - `provision_instance(template, label, env=...)` -> `POST /v1/instances`
     - `list_instances()` -> `GET /v1/instances`
     - `expose_public_port(instance_id, port=8644, prefix="webhooks")` -> `POST /v1/instances/{id}/public-ports`
  2. Hermes Instance Agent API (`https://{instanceId}.agent37.app/v1/responses`):
     - `hermes_respond(prompt, hermes_url=..., hermes_key=...)`
     - `escalate_sla(alert_type, details, block=False)` -> notifies Hermes Shift Manager on overdue orders/calls

Gracefully falls back to local telemetry when Agent37 credentials are absent,
and never lets an external HTTP timeout stall `scan_sla()`.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from app import config
from app.net import NetError, request as http_request

log = logging.getLogger(__name__)


def _mgmt_headers(api_key: str | None = None) -> dict[str, str]:
    key = (api_key or config.AGENT37_API_KEY).strip()
    return {"Authorization": f"Bearer {key}"}


def list_instances(*, api_key: str | None = None, timeout: float = 10.0) -> dict[str, Any]:
    key = (api_key or config.AGENT37_API_KEY).strip()
    if not key:
        return {"ok": False, "instances": [], "error": "AGENT37_API_KEY not configured"}
    url = f"{config.AGENT37_API_URL}/instances"
    try:
        status, data = http_request("GET", url, None, _mgmt_headers(key), timeout=timeout)
        if status >= 400:
            return {"ok": False, "instances": [], "status": status, "raw": data}
        items = data.get("instances", data) if isinstance(data, dict) else (data if isinstance(data, list) else [])
        return {"ok": True, "instances": items, "status": status}
    except NetError as exc:
        log.warning("Agent37 list_instances failed: %s", exc)
        return {"ok": False, "instances": [], "error": str(exc)}


def provision_instance(
    template: str = "agent37-hermes",
    label: str = "bolo-dukaan-hermes",
    *,
    env: dict[str, str] | None = None,
    api_key: str | None = None,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Create a persistent Agent37 sandbox (`agent37-base` or `agent37-hermes`)."""
    key = (api_key or config.AGENT37_API_KEY).strip()
    if not key:
        return {"ok": False, "provider": "local-sla", "error": "AGENT37_API_KEY not configured"}

    url = f"{config.AGENT37_API_URL}/instances"
    body: dict[str, Any] = {"template": template, "label": label}
    if env:
        body["env"] = env
    try:
        status, data = http_request("POST", url, body, _mgmt_headers(key), timeout=timeout)
        if status >= 400:
            log.warning("Agent37 provision_instance HTTP %s: %s", status, str(data)[:200])
            return {"ok": False, "provider": "agent37", "status": status, "raw": data}
        inst = data.get("instance", data) if isinstance(data, dict) else {}
        inst_id = str(inst.get("id") or inst.get("instanceId") or "")
        hermes_url = str(inst.get("responses_url") or (f"https://{inst_id}.agent37.app/v1/responses" if inst_id else ""))
        return {
            "ok": True,
            "provider": "agent37",
            "id": inst_id,
            "template": template,
            "label": label,
            "hermes_url": hermes_url,
            "raw": data,
        }
    except NetError as exc:
        log.warning("Agent37 provision_instance network error: %s", exc)
        return {"ok": False, "provider": "agent37", "error": str(exc)}


def expose_public_port(
    instance_id: str,
    *,
    port: int = 8644,
    prefix: str = "webhooks",
    api_key: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Expose a sandbox port (e.g., Hermes webhook listener 8644) via Agent37 public-ports."""
    key = (api_key or config.AGENT37_API_KEY).strip()
    if not (key and instance_id):
        return {"ok": False, "error": "AGENT37_API_KEY and instance_id required"}
    url = f"{config.AGENT37_API_URL}/instances/{instance_id}/public-ports"
    try:
        status, data = http_request("POST", url, {"port": int(port), "prefix": prefix}, _mgmt_headers(key), timeout=timeout)
        if status >= 400:
            return {"ok": False, "status": status, "raw": data}
        return {"ok": True, "url": f"https://{prefix}-{instance_id}.agent37.app", "raw": data}
    except NetError as exc:
        return {"ok": False, "error": str(exc)}


def _extract_reply_text(data: Any) -> str:
    if isinstance(data, str):
        return data.strip()
    if not isinstance(data, dict):
        return ""
    if data.get("output_text"):
        return str(data["output_text"]).strip()
    if data.get("response"):
        return str(data["response"]).strip()
    out = data.get("output")
    if isinstance(out, str):
        return out.strip()
    if isinstance(out, list):
        chunks = []
        for item in out:
            if isinstance(item, dict):
                for c in item.get("content") or []:
                    if isinstance(c, dict) and c.get("text"):
                        chunks.append(str(c["text"]))
        if chunks:
            return " ".join(chunks).strip()
    return ""


def hermes_respond(
    prompt: str,
    *,
    hermes_url: str | None = None,
    hermes_key: str | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    """Send a turn to a running `agent37-hermes` instance via `/v1/responses`."""
    target_url = (hermes_url or config.AGENT37_HERMES_URL).strip()
    if not target_url:
        return {"ok": False, "provider": "local-sla", "response": "", "error": "AGENT37_HERMES_URL not configured"}
    if not target_url.endswith("/v1/responses"):
        target_url = target_url.rstrip("/") + "/v1/responses"

    key = (hermes_key or config.AGENT37_HERMES_KEY or config.AGENT37_API_KEY).strip()
    headers = {}
    if key:
        headers["X-Agent37-Key"] = key
        headers["Authorization"] = f"Bearer {key}"

    body = {"input": str(prompt or "")[:2000]}
    try:
        status, data = http_request("POST", target_url, body, headers, timeout=timeout)
        if status >= 400:
            log.warning("Hermes /v1/responses HTTP %s: %s", status, str(data)[:200])
            return {"ok": False, "provider": "agent37-hermes", "response": "", "status": status, "raw": data}
        return {
            "ok": True,
            "provider": "agent37-hermes",
            "response": _extract_reply_text(data),
            "status": status,
            "raw": data,
        }
    except NetError as exc:
        log.warning("Hermes request failed: %s", exc)
        return {"ok": False, "provider": "agent37-hermes", "response": "", "error": str(exc)}


def escalate_sla(
    alert_type: str,
    details: str,
    *,
    table_number: int | None = None,
    block: bool = False,
) -> bool:
    """Escalate an SLA breach to Agent37 Hermes Shift Manager (`@Maya`).

    Never raises; falls back silently when `AGENT37_HERMES_URL` is unconfigured.
    """
    if not config.AGENT37_HERMES_URL:
        return False

    table_tag = f" [Table {table_number}]" if table_number is not None else ""
    prompt = (
        f"BOLO_DUKAAN SLA ESCALATION ({alert_type}){table_tag}: {details}\n"
        "Respond concisely with 1 immediate floor-manager action (do NOT alter prices or bills)."
    )

    def _send() -> bool:
        res = hermes_respond(prompt, timeout=6.0)
        return bool(res.get("ok"))

    if block:
        return _send()
    threading.Thread(target=_send, name="agent37-hermes-sla", daemon=True).start()
    return True
