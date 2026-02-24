"""
M5: Alerting + Integration
Sends alerts via webhooks, Slack, and logs.
"""

import json
import logging
from datetime import datetime
from typing import List, Optional

import httpx

from backend.config import settings
from backend.models import Incident, Severity
from backend.database import save_alert

logger = logging.getLogger("cluster_insight.alerting")

SEVERITY_ORDER = {"info": 0, "warning": 1, "critical": 2}


class AlertManager:
    """Manages sending alerts for detected incidents."""

    def __init__(self):
        self._sent_cache = set()  # Track recently sent alerts to avoid spam
        self._threshold = SEVERITY_ORDER.get(settings.ALERT_SEVERITY_THRESHOLD, 1)

    def should_alert(self, incident: Incident) -> bool:
        """Check if this incident should trigger an alert."""
        severity_level = SEVERITY_ORDER.get(incident.severity.value, 0)
        if severity_level < self._threshold:
            return False
        if incident.id in self._sent_cache:
            return False
        return True

    async def send_alerts(self, incidents: List[Incident]):
        """Send alerts for all qualifying incidents."""
        for incident in incidents:
            if not self.should_alert(incident):
                continue
            try:
                if settings.WEBHOOK_URL:
                    await self._send_webhook(incident)
                if settings.SLACK_WEBHOOK_URL:
                    await self._send_slack(incident)
                self._log_alert(incident)
                self._sent_cache.add(incident.id)
            except Exception as e:
                logger.error(f"Failed to send alert for {incident.id}: {e}")

    async def _send_webhook(self, incident: Incident):
        """Send a generic webhook alert."""
        payload = {
            "event": "cluster_insight_alert",
            "timestamp": datetime.utcnow().isoformat(),
            "incident": {
                "id": incident.id,
                "title": incident.title,
                "severity": incident.severity.value,
                "resource_kind": incident.resource_kind,
                "resource_name": incident.resource_name,
                "namespace": incident.namespace,
                "description": incident.description,
                "root_cause": incident.ai_root_cause,
                "recommendation": incident.ai_recommendation,
            },
        }
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                settings.WEBHOOK_URL,
                json=payload,
                headers={"Content-Type": "application/json"},
            )
            save_alert({
                "incident_id": incident.id,
                "channel": "webhook",
                "status": "sent" if resp.status_code < 300 else "failed",
                "response_code": resp.status_code,
            })
            logger.info(f"Webhook alert sent for {incident.id}: HTTP {resp.status_code}")

    async def _send_slack(self, incident: Incident):
        """Send a Slack alert via incoming webhook."""
        severity_emoji = {
            "critical": "🔴",
            "warning": "🟡",
            "info": "🔵",
        }
        emoji = severity_emoji.get(incident.severity.value, "⚪")

        blocks = [
            {
                "type": "header",
                "text": {
                    "type": "plain_text",
                    "text": f"{emoji} ClusterInsight Alert: {incident.title}",
                },
            },
            {
                "type": "section",
                "fields": [
                    {"type": "mrkdwn", "text": f"*Severity:*\n{incident.severity.value.upper()}"},
                    {"type": "mrkdwn", "text": f"*Resource:*\n{incident.resource_kind}/{incident.resource_name}"},
                    {"type": "mrkdwn", "text": f"*Namespace:*\n{incident.namespace or 'N/A'}"},
                    {"type": "mrkdwn", "text": f"*Detected:*\n{incident.detected_at.strftime('%Y-%m-%d %H:%M UTC')}"},
                ],
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Description:*\n{incident.description}"},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Root Cause:*\n{incident.ai_root_cause[:500]}"},
            },
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": f"*Recommendation:*\n{incident.ai_recommendation[:500]}"},
            },
        ]

        payload = {"blocks": blocks}
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                settings.SLACK_WEBHOOK_URL,
                json=payload,
                headers={"Content-Type": "application/json"},
            )
            save_alert({
                "incident_id": incident.id,
                "channel": "slack",
                "status": "sent" if resp.status_code < 300 else "failed",
                "response_code": resp.status_code,
            })
            logger.info(f"Slack alert sent for {incident.id}: HTTP {resp.status_code}")

    def _log_alert(self, incident: Incident):
        """Always log alerts locally."""
        logger.warning(
            f"ALERT [{incident.severity.value.upper()}] {incident.title} | "
            f"{incident.resource_kind}/{incident.resource_name} in {incident.namespace} | "
            f"{incident.description[:200]}"
        )


alert_manager = AlertManager()
