"""
M3: AI/LLM Integration
Takes structured context → prompts an LLM → returns plain-English summaries
and root-cause suggestions.
"""

import json
import logging
import uuid
from datetime import datetime
from typing import List, Optional

from backend.config import settings
from backend.models import (
    StructuredContext, AIAnalysis, Incident, Severity, IncidentStatus,
)
from backend.database import save_incident, save_analysis

logger = logging.getLogger("cluster_insight.llm_engine")

try:
    from openai import OpenAI
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False
    logger.warning("openai package not available; using built-in analysis fallback")


# Supported remediation action types for the LLM to suggest
SUPPORTED_ACTIONS = {
    "restart_pod": {"description": "Delete pod to let controller recreate it", "params": ["name", "namespace"]},
    "delete_pod": {"description": "Force-delete a stuck/pending pod", "params": ["name", "namespace"]},
    "restart_deployment": {"description": "Trigger rolling restart of a deployment", "params": ["name", "namespace"]},
    "scale_deployment": {"description": "Scale deployment to target replicas", "params": ["name", "namespace", "replicas"]},
    "delete_pvc": {"description": "Delete a stuck PVC so it can be recreated", "params": ["name", "namespace"]},
    "cordon_node": {"description": "Cordon a node to prevent new pod scheduling", "params": ["name"]},
    "uncordon_node": {"description": "Uncordon a node to allow scheduling", "params": ["name"]},
    "drain_node": {"description": "Drain a node (evict all pods)", "params": ["name"]},
}

SYSTEM_PROMPT = """You are ClusterInsight, an expert Kubernetes cluster diagnostics AI.
You analyze structured cluster telemetry data and provide:

1. A concise overall health summary (2-3 sentences)
2. For each detected issue, provide:
   - A clear title
   - Severity (info / warning / critical)
   - Plain-English explanation of what is happening
   - Root cause analysis
   - Specific remediation steps
   - Suggested executable actions from the supported action list

Supported remediation actions you can suggest:
  - restart_pod: Delete pod to let its controller recreate it (params: name, namespace)
  - delete_pod: Force-delete a stuck/pending pod (params: name, namespace)
  - restart_deployment: Trigger a rolling restart of a deployment (params: name, namespace)
  - scale_deployment: Scale a deployment to target replicas (params: name, namespace, replicas)
  - delete_pvc: Delete a stuck PVC so it can be recreated (params: name, namespace)
  - cordon_node: Cordon a node to prevent new pod scheduling (params: name)
  - uncordon_node: Uncordon a node to allow scheduling (params: name)
  - drain_node: Drain a node and evict all pods (params: name)

For each incident, suggest 1-3 appropriate actions from the above list. Include the action type,
a human-readable label, a brief reason why this action helps, the risk level (low/medium/high),
and the exact params needed.

Respond in valid JSON with this schema:
{
  "overall_health": "healthy|degraded|critical",
  "summary": "Overall cluster health summary in plain English",
  "incidents": [
    {
      "title": "Short descriptive title",
      "severity": "info|warning|critical",
      "resource_kind": "Pod|Node|Deployment|PVC|Event",
      "resource_name": "name of resource",
      "namespace": "namespace",
      "description": "What is happening in plain English",
      "root_cause": "Root cause analysis",
      "recommendation": "Specific steps to fix this",
      "suggested_actions": [
        {
          "action": "restart_pod",
          "label": "Restart Pod pod-name",
          "reason": "Why this action will help",
          "risk": "low|medium|high",
          "params": {"name": "pod-name", "namespace": "default"}
        }
      ]
    }
  ],
  "recommendations": ["Top-level recommendation 1", "Recommendation 2"]
}

Be specific, actionable, and avoid jargon where possible. Reference actual resource names.
If the cluster is healthy, still provide a brief positive summary with an empty incidents list."""


def _build_analysis_prompt(context: StructuredContext) -> str:
    """Build the user prompt from structured context."""
    ctx = {
        "timestamp": context.timestamp.isoformat(),
        "cluster_health": context.cluster_health,
        "nodes": {
            "total": context.total_nodes,
            "healthy": context.healthy_nodes,
            "unhealthy": context.unhealthy_nodes,
        },
        "pods": {
            "total": context.total_pods,
            "running": context.running_pods,
            "failing": context.failing_pods,
            "crashlooping": context.crashlooping_pods,
            "oom_killed": context.oom_killed_pods,
        },
        "deployments": {
            "degraded": context.degraded_deployments,
        },
        "pvcs": {
            "pending": context.pending_pvcs,
        },
        "warning_events": context.warning_events,
        "pod_error_logs": context.pod_logs,
    }
    return f"Analyze this Kubernetes cluster telemetry:\n\n```json\n{json.dumps(ctx, indent=2, default=str)}\n```"


def _validate_llm_actions(raw_actions: list) -> list:
    """Validate and sanitize LLM-suggested actions against supported action types.
    Only allows actions that map to real executable K8s operations."""
    validated = []
    if not isinstance(raw_actions, list):
        return validated
    for act in raw_actions:
        if not isinstance(act, dict):
            continue
        action_type = act.get("action", "")
        if action_type not in SUPPORTED_ACTIONS:
            logger.debug(f"LLM suggested unsupported action '{action_type}', skipping")
            continue
        params = act.get("params", {})
        if not isinstance(params, dict):
            continue
        # Ensure required params are present
        required = SUPPORTED_ACTIONS[action_type]["params"]
        if not all(params.get(p) for p in required if p != "replicas"):
            logger.debug(f"LLM action '{action_type}' missing required params {required}, skipping")
            continue
        validated.append({
            "action": action_type,
            "label": act.get("label", f"{action_type} {params.get('name', '')}"),
            "description": act.get("reason", SUPPORTED_ACTIONS[action_type]["description"]),
            "risk": act.get("risk", "medium"),
            "params": params,
            "source": "llm",
        })
    return validated


def _parse_llm_response(raw_response: str, context: StructuredContext) -> AIAnalysis:
    """Parse the LLM JSON response into an AIAnalysis object."""
    try:
        # Extract JSON from potential markdown code blocks
        text = raw_response.strip()
        if "```json" in text:
            text = text.split("```json")[1].split("```")[0].strip()
        elif "```" in text:
            text = text.split("```")[1].split("```")[0].strip()

        data = json.loads(text)
    except (json.JSONDecodeError, IndexError) as e:
        logger.error(f"Failed to parse LLM response as JSON: {e}")
        return AIAnalysis(
            overall_health=context.cluster_health,
            summary=raw_response[:500],
            incidents=[],
            recommendations=["LLM response could not be parsed. Raw response saved for review."],
            raw_response=raw_response,
        )

    incidents = []
    for inc_data in data.get("incidents", []):
        severity_str = inc_data.get("severity", "warning").lower()
        severity = Severity.CRITICAL if severity_str == "critical" else (
            Severity.WARNING if severity_str == "warning" else Severity.INFO
        )
        # Parse and validate LLM-suggested actions
        suggested_actions = _validate_llm_actions(inc_data.get("suggested_actions", []))

        incident = Incident(
            id=str(uuid.uuid4()),
            title=inc_data.get("title", "Unknown Issue"),
            severity=severity,
            status=IncidentStatus.OPEN,
            resource_kind=inc_data.get("resource_kind", ""),
            resource_name=inc_data.get("resource_name", ""),
            namespace=inc_data.get("namespace", ""),
            description=inc_data.get("description", ""),
            ai_summary=inc_data.get("description", ""),
            ai_root_cause=inc_data.get("root_cause", ""),
            ai_recommendation=inc_data.get("recommendation", ""),
            ai_suggested_actions=suggested_actions,
            detected_at=datetime.utcnow(),
        )
        incidents.append(incident)

    return AIAnalysis(
        overall_health=data.get("overall_health", context.cluster_health),
        summary=data.get("summary", ""),
        incidents=incidents,
        recommendations=data.get("recommendations", []),
        raw_response=raw_response,
    )


class LLMEngine:
    """Sends structured context to OpenAI and parses the result."""

    def __init__(self):
        self._client = None

    def _init_client(self):
        if self._client:
            return
        if not OPENAI_AVAILABLE:
            raise RuntimeError("openai package not installed")
        if not settings.OPENAI_API_KEY:
            raise RuntimeError("OPENAI_API_KEY not set")
        kwargs = {"api_key": settings.OPENAI_API_KEY}
        if settings.OPENAI_BASE_URL:
            kwargs["base_url"] = settings.OPENAI_BASE_URL
        self._client = OpenAI(**kwargs)

    def analyze(self, context: StructuredContext) -> AIAnalysis:
        self._init_client()
        prompt = _build_analysis_prompt(context)

        try:
            response = self._client.chat.completions.create(
                model=settings.LLM_MODEL,
                temperature=settings.LLM_TEMPERATURE,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=2000,
            )
            raw = response.choices[0].message.content
            analysis = _parse_llm_response(raw, context)
            analysis.raw_prompt = prompt

            # Persist
            self._persist(analysis)
            return analysis
        except Exception as e:
            logger.error(f"LLM analysis failed: {e}")
            return self._fallback_analysis(context)

    def _persist(self, analysis: AIAnalysis):
        try:
            save_analysis({
                "timestamp": analysis.timestamp,
                "overall_health": analysis.overall_health,
                "summary": analysis.summary,
                "recommendations": analysis.recommendations,
                "raw_prompt": analysis.raw_prompt,
                "raw_response": analysis.raw_response,
            })
            for incident in analysis.incidents:
                save_incident(incident.model_dump())
        except Exception as e:
            logger.error(f"Failed to persist analysis: {e}")

    def _fallback_analysis(self, context: StructuredContext) -> AIAnalysis:
        """Generate a basic analysis when LLM is unavailable."""
        return _builtin_analysis(context)


class BuiltinAnalysisEngine:
    """Rule-based analysis engine that works without an external LLM.
    Used in demo mode or when OPENAI_API_KEY is not set."""

    def analyze(self, context: StructuredContext) -> AIAnalysis:
        analysis = _builtin_analysis(context)
        self._persist(analysis)
        return analysis

    def _persist(self, analysis: AIAnalysis):
        try:
            save_analysis({
                "timestamp": analysis.timestamp,
                "overall_health": analysis.overall_health,
                "summary": analysis.summary,
                "recommendations": analysis.recommendations,
                "raw_prompt": analysis.raw_prompt,
                "raw_response": analysis.raw_response,
            })
            for incident in analysis.incidents:
                save_incident(incident.model_dump())
        except Exception as e:
            logger.error(f"Failed to persist analysis: {e}")


def _find_related_events(resource_name: str, namespace: str,
                         warning_events: list, resource_kind: str = None) -> list:
    """Find warning events related to a specific resource."""
    related = []
    for ev in warning_events:
        ev_name = ev.get("name", "")
        ev_ns = ev.get("namespace", "")
        ev_kind = ev.get("kind", "")
        # Match by name (events often reference the pod/pvc/node name)
        if ev_name == resource_name and (not namespace or ev_ns == namespace):
            related.append(ev)
        # Also match partial — events for ReplicaSets or parent resources
        elif resource_name in ev_name and (not namespace or ev_ns == namespace):
            related.append(ev)
    return related


def _find_pod_logs(pod_name: str, namespace: str, pod_logs: list) -> list:
    """Find error log lines for a specific pod."""
    for entry in pod_logs:
        if entry.get("pod") == pod_name and entry.get("namespace", "") == namespace:
            return entry.get("error_lines", [])
    return []


def _extract_container_issues(containers: list) -> dict:
    """Extract waiting reasons, exit codes, and image info from container statuses."""
    issues = {"reasons": [], "messages": [], "exit_codes": [], "images": []}
    for c in containers:
        if c.get("reason"):
            issues["reasons"].append(c["reason"])
        if c.get("message"):
            issues["messages"].append(c["message"])
        if c.get("exit_code") is not None and c["exit_code"] != 0:
            issues["exit_codes"].append(f"{c.get('name', '?')} exited with code {c['exit_code']}")
        if c.get("image"):
            issues["images"].append(c["image"])
        # Waiting state details
        if c.get("waiting_reason"):
            issues["reasons"].append(c["waiting_reason"])
        if c.get("waiting_message"):
            issues["messages"].append(c["waiting_message"])
    return issues


def _format_event_evidence(events: list, max_events: int = 5) -> str:
    """Format related events into a readable evidence block."""
    if not events:
        return ""
    lines = []
    for ev in events[:max_events]:
        reason = ev.get("reason", "Unknown")
        msg = ev.get("message", "")
        count = ev.get("count", 1)
        lines.append(f"  - [{reason}] (x{count}): {msg}")
    header = f"\n\nCluster Events ({len(events)} related):\n"
    return header + "\n".join(lines)


def _format_log_evidence(error_lines: list, max_lines: int = 8) -> str:
    """Format error log lines into a readable evidence block."""
    if not error_lines:
        return ""
    header = f"\n\nPod Logs ({len(error_lines)} error lines):\n"
    return header + "\n".join(f"  | {line}" for line in error_lines[:max_lines])


def _builtin_analysis(context: StructuredContext) -> AIAnalysis:
    """Rule-based analysis that generates diagnostics by correlating events, logs,
    and container statuses to produce specific root-cause analysis."""
    incidents = []
    recommendations = []
    events = context.warning_events
    logs = context.pod_logs

    # ── CrashLooping pods ──
    for pod in context.crashlooping_pods:
        name, ns = pod["name"], pod.get("namespace", "")
        containers = pod.get("containers", [])
        cinfo = _extract_container_issues(containers)
        related_events = _find_related_events(name, ns, events)
        error_logs = _find_pod_logs(name, ns, logs)

        # Build specific root cause from actual data
        rca_parts = []
        if cinfo["reasons"]:
            rca_parts.append(f"Container status: {', '.join(set(cinfo['reasons']))}")
        if cinfo["exit_codes"]:
            rca_parts.append(f"Exit codes: {'; '.join(cinfo['exit_codes'])}")
        if cinfo["messages"]:
            rca_parts.append(f"Container messages: {'; '.join(set(cinfo['messages'][:3]))}")
        if related_events:
            for ev in related_events[:3]:
                rca_parts.append(f"Event [{ev.get('reason')}]: {ev.get('message', '')}")
        if error_logs:
            rca_parts.append(f"Log errors: {'; '.join(error_logs[:3])}")
        if not rca_parts:
            rca_parts.append(
                "Container is repeatedly crashing on startup. No specific error events found — "
                "check application logs for startup failures, missing config, or dependency issues."
            )

        # Build specific recommendation
        rec_parts = [f"1. Check previous crash logs:\n   kubectl logs {name} -n {ns or 'default'} --previous"]
        if cinfo["reasons"] and any(r in ("ImagePullBackOff", "ErrImagePull") for r in cinfo["reasons"]):
            rec_parts.append(f"2. Image pull is failing — verify the image name/tag and registry credentials:\n   kubectl describe pod {name} -n {ns or 'default'}")
        elif cinfo["exit_codes"]:
            rec_parts.append(f"2. Container is exiting with non-zero code — check application config and entrypoint:\n   kubectl describe pod {name} -n {ns or 'default'}")
        else:
            rec_parts.append(f"2. Inspect pod events and status:\n   kubectl describe pod {name} -n {ns or 'default'}")
        if error_logs:
            rec_parts.append("3. Review the application error logs above — they likely point to the startup failure")
        else:
            rec_parts.append("3. Check if required ConfigMaps/Secrets/volumes are present and accessible")
        rec_parts.append("4. Verify resource requests/limits are within node capacity")

        incidents.append(Incident(
            id=str(uuid.uuid4()),
            title=f"CrashLoopBackOff: {name}",
            severity=Severity.CRITICAL,
            status=IncidentStatus.OPEN,
            resource_kind="Pod",
            resource_name=name,
            namespace=ns,
            description=(
                f"Pod '{name}' in namespace '{ns}' is CrashLooping with {pod.get('restarts', 0)} restarts. "
                f"The container starts, fails, and Kubernetes keeps restarting it with exponential backoff."
            ),
            ai_summary=(
                f"Pod has restarted {pod.get('restarts', 0)} times. "
                + (f"Last failure reason: {cinfo['reasons'][0]}. " if cinfo['reasons'] else "")
                + (f"Related events detected: {len(related_events)}. " if related_events else "")
                + (f"Error log lines captured: {len(error_logs)}." if error_logs else "No error logs captured.")
            ),
            ai_root_cause="\n".join(rca_parts),
            ai_recommendation="\n".join(rec_parts),
        ))

    # ── OOMKilled pods ──
    for pod in context.oom_killed_pods:
        name, ns = pod["name"], pod.get("namespace", "")
        cinfo = _extract_container_issues(pod.get("containers", []))
        related_events = _find_related_events(name, ns, events)
        error_logs = _find_pod_logs(name, ns, logs)

        rca_parts = [
            f"Container was terminated by the kernel OOM killer after exceeding its memory limit.",
        ]
        if cinfo["messages"]:
            rca_parts.append(f"Container message: {'; '.join(cinfo['messages'][:2])}")
        if related_events:
            for ev in related_events[:3]:
                rca_parts.append(f"Event [{ev.get('reason')}]: {ev.get('message', '')}")
        if error_logs:
            rca_parts.append(f"Last log output before kill:\n  " + "\n  ".join(error_logs[:5]))

        incidents.append(Incident(
            id=str(uuid.uuid4()),
            title=f"OOMKilled: {name}",
            severity=Severity.CRITICAL,
            status=IncidentStatus.OPEN,
            resource_kind="Pod",
            resource_name=name,
            namespace=ns,
            description=(
                f"Pod '{name}' in namespace '{ns}' was killed by the OOM killer "
                f"({pod.get('restarts', 0)} restarts). The container exceeded its memory limit."
            ),
            ai_summary=(
                f"Memory limit exceeded — container terminated {pod.get('restarts', 0)} time(s). "
                + (f"Events: {len(related_events)} related. " if related_events else "")
            ),
            ai_root_cause="\n".join(rca_parts),
            ai_recommendation=(
                f"1. Check current memory limits:\n   kubectl describe pod {name} -n {ns or 'default'}\n"
                f"2. Increase memory limit in the pod spec or Deployment:\n"
                f"   resources.limits.memory should be increased (current usage exceeds limit)\n"
                f"3. Profile memory usage — look for leaks or large allocations:\n"
                f"   kubectl top pod {name} -n {ns or 'default'}\n"
                f"4. If the workload genuinely needs more memory, scale vertically or optimize the application"
            ),
        ))

    # ── Unhealthy nodes ──
    for node in context.unhealthy_nodes:
        conditions = node.get("conditions", [])
        related_events = _find_related_events(node["name"], "", events, "Node")

        # Parse conditions for specific pressure signals
        pressure_types = []
        for c in conditions:
            ctype = c.get("type", "")
            status = c.get("status", "")
            if ctype == "Ready" and status != "True":
                pressure_types.append("kubelet not ready")
            elif status == "True" and ctype in ("MemoryPressure", "DiskPressure", "PIDPressure"):
                pressure_types.append(f"{ctype} detected")

        rca_parts = []
        if pressure_types:
            rca_parts.append(f"Node conditions indicate: {', '.join(pressure_types)}")
        else:
            rca_parts.append(f"Node is in '{node['status']}' state — kubelet may be unresponsive")
        if related_events:
            for ev in related_events[:4]:
                rca_parts.append(f"Event [{ev.get('reason')}]: {ev.get('message', '')}")
        conditions_str = ", ".join(f"{c.get('type')}={c.get('status')}" for c in conditions)
        rca_parts.append(f"Full conditions: {conditions_str}")

        incidents.append(Incident(
            id=str(uuid.uuid4()),
            title=f"Node NotReady: {node['name']}",
            severity=Severity.CRITICAL,
            status=IncidentStatus.OPEN,
            resource_kind="Node",
            resource_name=node["name"],
            namespace="",
            description=(
                f"Node '{node['name']}' is {node['status']}. "
                + (f"Detected: {', '.join(pressure_types)}. " if pressure_types else "")
                + f"Pods on this node may be disrupted."
            ),
            ai_summary=(
                f"Node unhealthy"
                + (f" — {', '.join(pressure_types)}" if pressure_types else "")
                + f". {len(related_events)} warning events detected."
            ),
            ai_root_cause="\n".join(rca_parts),
            ai_recommendation=(
                f"1. Check node conditions and events:\n   kubectl describe node {node['name']}\n"
                + ("2. Node has MemoryPressure — check for pods consuming excessive memory:\n   kubectl top pods --all-namespaces --sort-by=memory | head -20\n"
                   if "MemoryPressure detected" in pressure_types else
                   "2. Check kubelet status on the node:\n   systemctl status kubelet && journalctl -u kubelet --since '30 min ago'\n")
                + f"3. Check system resources:\n   free -h && df -h && top -bn1 | head -20\n"
                f"4. If node is unrecoverable, drain and investigate:\n   kubectl drain {node['name']} --ignore-daemonsets --delete-emptydir-data"
            ),
        ))

    # ── Failing pods (non-crashloop, non-OOM) — THE MAIN FIX ──
    for pod in context.failing_pods:
        name, ns = pod["name"], pod.get("namespace", "")
        status = pod["status"]
        # Skip if already handled by crashloop/OOM
        if any(i.resource_name == name for i in incidents):
            continue

        cinfo = _extract_container_issues(pod.get("containers", []))
        related_events = _find_related_events(name, ns, events)
        error_logs = _find_pod_logs(name, ns, logs)

        # Determine specific root cause from events and container state
        rca_parts = []
        rec_parts = []

        # Check for scheduling failures
        sched_events = [e for e in related_events if e.get("reason") in ("FailedScheduling", "Unschedulable")]
        # Check for image issues
        image_events = [e for e in related_events if e.get("reason") in ("Failed", "ErrImagePull", "ImagePullBackOff", "BackOff")]
        # Check for volume issues
        vol_events = [e for e in related_events if "volume" in e.get("message", "").lower() or "mount" in e.get("message", "").lower() or e.get("reason") in ("FailedMount", "FailedAttachVolume")]

        if sched_events:
            for ev in sched_events[:2]:
                rca_parts.append(f"Scheduling failed: {ev.get('message', 'unknown reason')}")
            rec_parts.append(f"1. The pod cannot be scheduled. Check resource availability:\n   kubectl describe pod {name} -n {ns or 'default'}")
            rec_parts.append("2. Check node capacity and taints:\n   kubectl describe nodes | grep -A5 'Allocated resources'")
            rec_parts.append("3. Verify nodeSelector/affinity rules match available nodes")
            rec_parts.append(f"4. Check if the namespace has ResourceQuotas:\n   kubectl get resourcequota -n {ns or 'default'}")
        elif image_events:
            for ev in image_events[:2]:
                rca_parts.append(f"Image issue: {ev.get('message', '')}")
            if cinfo["images"]:
                rca_parts.append(f"Images referenced: {', '.join(cinfo['images'])}")
            rec_parts.append(f"1. Verify the container image exists and is accessible:\n   kubectl describe pod {name} -n {ns or 'default'}")
            rec_parts.append("2. Check if image pull secrets are configured:\n   kubectl get secrets -n " + (ns or 'default'))
            rec_parts.append("3. Try pulling the image manually on a node to verify access")
        elif vol_events:
            for ev in vol_events[:2]:
                rca_parts.append(f"Volume issue: {ev.get('message', '')}")
            rec_parts.append(f"1. Check PVC status and volume mounts:\n   kubectl describe pod {name} -n {ns or 'default'}")
            rec_parts.append(f"2. Verify PVCs are bound:\n   kubectl get pvc -n {ns or 'default'}")
            rec_parts.append("3. Check storage class provisioner health")
        elif cinfo["reasons"]:
            # Use container waiting reasons
            for r in set(cinfo["reasons"]):
                rca_parts.append(f"Container state: {r}")
            if cinfo["messages"]:
                for m in cinfo["messages"][:2]:
                    rca_parts.append(f"Detail: {m}")
            rec_parts.append(f"1. Inspect pod details:\n   kubectl describe pod {name} -n {ns or 'default'}")
            rec_parts.append(f"2. Check logs:\n   kubectl logs {name} -n {ns or 'default'} --all-containers")
        else:
            # Fall back to any related events
            if related_events:
                for ev in related_events[:3]:
                    rca_parts.append(f"Event [{ev.get('reason')}]: {ev.get('message', '')}")
            else:
                rca_parts.append(f"Pod is in '{status}' state. No specific warning events found for this pod.")
                rca_parts.append("This may be a transient state, or the pod may be waiting for a dependency (init containers, PVCs, etc.)")
            rec_parts.append(f"1. Describe the pod to see full status and events:\n   kubectl describe pod {name} -n {ns or 'default'}")
            rec_parts.append(f"2. Check pod logs:\n   kubectl logs {name} -n {ns or 'default'} --all-containers")
            rec_parts.append(f"3. Check events in namespace:\n   kubectl get events -n {ns or 'default'} --sort-by=.lastTimestamp | tail -20")

        # Add log evidence
        if error_logs:
            rca_parts.append(f"\nApplication log errors:\n  " + "\n  ".join(error_logs[:5]))

        incidents.append(Incident(
            id=str(uuid.uuid4()),
            title=f"Pod {status}: {name}",
            severity=Severity.WARNING if status == "Pending" else Severity.CRITICAL,
            status=IncidentStatus.OPEN,
            resource_kind="Pod",
            resource_name=name,
            namespace=ns,
            description=(
                f"Pod '{name}' in namespace '{ns}' is in '{status}' state."
                + (f" {len(related_events)} warning events detected." if related_events else "")
            ),
            ai_summary=(
                (f"Scheduling failure — " + sched_events[0].get("message", "")[:120] if sched_events else
                 f"Image pull error — " + image_events[0].get("message", "")[:120] if image_events else
                 f"Volume mount issue — " + vol_events[0].get("message", "")[:120] if vol_events else
                 f"Pod is {status}" + (f" with container state: {cinfo['reasons'][0]}" if cinfo["reasons"] else ""))
            ),
            ai_root_cause="\n".join(rca_parts),
            ai_recommendation="\n".join(rec_parts) if rec_parts else f"kubectl describe pod {name} -n {ns or 'default'}",
        ))

    # ── Pending PVCs ──
    for pvc in context.pending_pvcs:
        pvc_name, ns = pvc["name"], pvc.get("namespace", "")
        sc = pvc.get("storage_class", "")
        related_events = _find_related_events(pvc_name, ns, events, "PersistentVolumeClaim")

        rca_parts = []
        if related_events:
            for ev in related_events[:4]:
                rca_parts.append(f"Event [{ev.get('reason')}]: {ev.get('message', '')}")
        else:
            rca_parts.append(f"PVC is stuck in Pending — no matching PersistentVolume found for storage class '{sc}'")
            rca_parts.append("The storage provisioner may be offline, or the storage class may not support dynamic provisioning.")

        incidents.append(Incident(
            id=str(uuid.uuid4()),
            title=f"PVC Pending: {pvc_name}",
            severity=Severity.WARNING,
            status=IncidentStatus.OPEN,
            resource_kind="PersistentVolumeClaim",
            resource_name=pvc_name,
            namespace=ns,
            description=(
                f"PersistentVolumeClaim '{pvc_name}' in namespace '{ns}' is Pending "
                f"(storage class: '{sc}'). {len(related_events)} events found."
            ),
            ai_summary=(
                (f"PVC cannot be bound — " + related_events[0].get("message", "")[:120] if related_events else
                 f"PVC is Pending with storage class '{sc}' — no volume available")
            ),
            ai_root_cause="\n".join(rca_parts),
            ai_recommendation=(
                f"1. Check PVC events and status:\n   kubectl describe pvc {pvc_name} -n {ns or 'default'}\n"
                f"2. Verify storage class exists and has a provisioner:\n   kubectl get sc {sc} -o yaml\n"
                f"3. Check available PVs:\n   kubectl get pv | grep Available\n"
                f"4. Check the storage provisioner pod logs for errors:\n"
                f"   kubectl get pods -A | grep -i provisioner"
            ),
        ))

    # ── Degraded deployments ──
    for dep in context.degraded_deployments:
        dep_name, ns = dep["name"], dep.get("namespace", "")
        related_events = _find_related_events(dep_name, ns, events, "Deployment")
        dep_conditions = dep.get("conditions", [])

        rca_parts = []
        # Check deployment conditions
        for cond in dep_conditions:
            if cond.get("type") == "Available" and cond.get("status") != "True":
                rca_parts.append(f"Deployment condition: Available={cond.get('status')} — {cond.get('message', '')}")
            if cond.get("type") == "Progressing" and cond.get("status") == "False":
                rca_parts.append(f"Deployment stalled: {cond.get('message', '')}")
        if related_events:
            for ev in related_events[:3]:
                rca_parts.append(f"Event [{ev.get('reason')}]: {ev.get('message', '')}")
        if not rca_parts:
            rca_parts.append(
                f"{dep.get('unavailable', 0)}/{dep.get('replicas', 0)} replicas unavailable. "
                f"Underlying pods may be failing to start — check pod-level incidents above."
            )

        incidents.append(Incident(
            id=str(uuid.uuid4()),
            title=f"Deployment Degraded: {dep_name}",
            severity=Severity.WARNING,
            status=IncidentStatus.OPEN,
            resource_kind="Deployment",
            resource_name=dep_name,
            namespace=ns,
            description=(
                f"Deployment '{dep_name}' — {dep.get('ready', 0)}/{dep.get('replicas', 0)} replicas ready, "
                f"{dep.get('unavailable', 0)} unavailable."
            ),
            ai_summary=(
                f"{dep.get('ready', 0)}/{dep.get('replicas', 0)} replicas ready. "
                + (f"Condition: {dep_conditions[0].get('message', '')}" if dep_conditions else "Check underlying pods.")
            ),
            ai_root_cause="\n".join(rca_parts),
            ai_recommendation=(
                f"1. Check rollout status:\n   kubectl rollout status deployment/{dep_name} -n {ns or 'default'}\n"
                f"2. Inspect failing pods:\n   kubectl get pods -l app={dep_name} -n {ns or 'default'}\n"
                f"3. Describe the deployment for events:\n   kubectl describe deployment {dep_name} -n {ns or 'default'}\n"
                f"4. If stuck, rollback:\n   kubectl rollout undo deployment/{dep_name} -n {ns or 'default'}"
            ),
        ))

    # ── Build summary ──
    issue_count = len(incidents)
    critical_count = sum(1 for i in incidents if i.severity == Severity.CRITICAL)
    # Collect unique event reasons for summary
    top_reasons = {}
    for ev in events:
        r = ev.get("reason", "Unknown")
        top_reasons[r] = top_reasons.get(r, 0) + ev.get("count", 1)
    top_reasons_str = ", ".join(f"{r}({c}x)" for r, c in sorted(top_reasons.items(), key=lambda x: -x[1])[:5])

    if context.cluster_health == "critical":
        summary = (
            f"CRITICAL: {issue_count} active issues ({critical_count} critical). "
            f"Nodes: {context.healthy_nodes}/{context.total_nodes} healthy. "
            f"Pods: {context.running_pods}/{context.total_pods} running. "
            + (f"Top event signals: {top_reasons_str}. " if top_reasons_str else "")
            + "Immediate action required."
        )
    elif context.cluster_health == "degraded":
        summary = (
            f"DEGRADED: {issue_count} issues detected. "
            f"Nodes: {context.healthy_nodes}/{context.total_nodes} healthy. "
            f"Pods: {context.running_pods}/{context.total_pods} running. "
            + (f"Warning signals: {top_reasons_str}. " if top_reasons_str else "")
            + "Some workloads need attention."
        )
    elif context.cluster_health == "warning":
        summary = (
            f"WARNING: Cluster operational with {issue_count} warnings. "
            f"All {context.total_nodes} nodes healthy. "
            f"Pods: {context.running_pods}/{context.total_pods} running. "
            + (f"Signals: {top_reasons_str}." if top_reasons_str else "")
        )
    else:
        summary = (
            f"HEALTHY: Cluster operating normally. "
            f"{context.total_nodes} nodes healthy, "
            f"{context.running_pods}/{context.total_pods} pods running. No issues detected."
        )

    # ── Top-level recommendations ──
    if critical_count > 0:
        crash_names = [p["name"] for p in context.crashlooping_pods[:3]]
        oom_names = [p["name"] for p in context.oom_killed_pods[:3]]
        if crash_names:
            recommendations.append(f"Priority 1: Fix CrashLooping pods: {', '.join(crash_names)}")
        if oom_names:
            recommendations.append(f"Priority 1: Increase memory for OOMKilled pods: {', '.join(oom_names)}")
    if context.unhealthy_nodes:
        node_names = [n["name"] for n in context.unhealthy_nodes[:3]]
        recommendations.append(f"Investigate unhealthy nodes: {', '.join(node_names)}. Drain if unrecoverable.")
    if context.pending_pvcs:
        pvc_names = [p["name"] for p in context.pending_pvcs[:3]]
        recommendations.append(f"Unblock pending PVCs: {', '.join(pvc_names)} — check storage provisioner.")
    if context.degraded_deployments:
        dep_names = [d["name"] for d in context.degraded_deployments[:3]]
        recommendations.append(f"Restore degraded deployments: {', '.join(dep_names)}")
    if not recommendations:
        recommendations.append("No action required. Cluster is healthy — continue monitoring.")

    return AIAnalysis(
        overall_health=context.cluster_health,
        summary=summary,
        incidents=incidents,
        recommendations=recommendations,
        raw_prompt=json.dumps(context.model_dump(), indent=2, default=str),
        raw_response="[Built-in analysis engine — event/log correlation, no LLM call]",
    )


def get_llm_engine():
    """Factory: returns the appropriate analysis engine."""
    if settings.DEMO_MODE or not settings.OPENAI_API_KEY:
        logger.info("Using built-in analysis engine (demo mode or no API key)")
        return BuiltinAnalysisEngine()
    return LLMEngine()
