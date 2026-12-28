import json
import os
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import httpx

from app.config import ALERT_WEBHOOK_URL, ALERTS_LOG

SMART_NOTIFY_PATH = Path(os.getenv("CLINICFLOW_SMART_NOTIFY_PATH", "/workspaces/mcp-gateway/smart_notify.sh"))


def _trigger_smart_notify(event_type: str, title: str, content: str, metadata: Dict[str, Any]) -> Dict[str, Any]:
    """Send live phone notification through TermuxDroid smart_notify.sh when available."""
    if not SMART_NOTIFY_PATH.exists() or not os.access(SMART_NOTIFY_PATH, os.X_OK):
        return {"phone_notified": False, "reason": "smart_notify_unavailable"}

    urgency = str(metadata.get("urgency", "")).lower()
    priority = str(metadata.get("priority", "")).lower()
    if urgency == "urgent" or priority == "high":
        level = "critical"
    elif urgency == "priority":
        level = "warning"
    else:
        level = "info"

    tag = f"clinicflow_{metadata.get('reference_code', event_type)}"
    try:
        res = subprocess.run(
            [str(SMART_NOTIFY_PATH), level, title, content, tag, "auto"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        return {
            "phone_notified": res.returncode == 0,
            "phone_level": level,
            "phone_output": (res.stdout or res.stderr).strip()[:200],
        }
    except Exception as exc:
        return {"phone_notified": False, "phone_error": str(exc)}


def dispatch_alert(event_type: str, title: str, content: str, metadata: Dict[str, Any], webhook_url: str = "", whatsapp_api_url: str = "", whatsapp_api_token: str = "") -> Dict[str, Any]:
    """Persist alert to local JSONL log, fire phone smart_notify, and optionally POST to webhook."""
    target_url = (webhook_url or ALERT_WEBHOOK_URL or "").strip()
    record: Dict[str, Any] = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "event_type": event_type,
        "title": title,
        "content": content,
        "metadata": metadata,
        "webhook_configured": bool(target_url),
        "webhook_delivered": False,
    }

    # Skip live phone push during isolated unit tests (temp data dir)
    if os.getenv("CLINICFLOW_DISABLE_PHONE_NOTIFY", "0") != "1":
        record.update(_trigger_smart_notify(event_type, title, content, metadata))

    if target_url and (target_url.startswith("http://") or target_url.startswith("https://")):
        try:
            with httpx.Client(timeout=4.0) as client:
                resp = client.post(target_url, json=record)
                record["webhook_delivered"] = 200 <= resp.status_code < 300
                record["webhook_status"] = resp.status_code
        except Exception as exc:
            record["webhook_error"] = str(exc)

    if whatsapp_api_url and (whatsapp_api_url.startswith("http://") or whatsapp_api_url.startswith("https://")):
        try:
            wa_headers = {"Authorization": f"Bearer {whatsapp_api_token}"} if whatsapp_api_token else {}
            with httpx.Client(timeout=4.0) as client:
                wresp = client.post(whatsapp_api_url, json={"to": metadata.get("phone", ""), "title": title, "text": content, "event_type": event_type}, headers=wa_headers)
                record["whatsapp_delivered"] = 200 <= wresp.status_code < 300
                record["whatsapp_status"] = wresp.status_code
        except Exception as exc:
            record["whatsapp_error"] = str(exc)

    ALERTS_LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(ALERTS_LOG, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record
