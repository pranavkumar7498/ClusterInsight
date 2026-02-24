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


SYSTEM_PROMPT = """You are ClusterInsight, an expert Kubernetes cluster diagnostics AI.
You analyze structured cluster telemetry data and provide:

1. A concise overall health summary (2-3 sentences)
2. For each detected issue, provide:
   - A clear title
   - Severity (info / warning / critical)
   - Plain-English explanation of what is happening
   - Root cause analysis
   - Specific remediation steps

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
      "recommendation": "Specific steps to fix this"
    }
  ],
  "recommendations": ["Top-level recommendation 1", "Recommendation 2"]
}

Be specific, actionable, and avoid jargon where possible. Reference actual resource names.
If the cluster is healthy, still provide a brief positive summary."""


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
        self._client = OpenAI(api_key=settings.OPENAI_API_KEY)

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


def _builtin_analysis(context: StructuredContext) -> AIAnalysis:
    """Rule-based analysis that generates human-readable diagnostics without an LLM."""
    incidents = []
    recommendations = []

    # CrashLooping pods
    for pod in context.crashlooping_pods:
        containers = pod.get("containers", [])
        reason = ""
        for c in containers:
            if c.get("reason"):
                reason = c["reason"]
        incidents.append(Incident(
            id=str(uuid.uuid4()),
            title=f"CrashLoopBackOff: {pod['name']}",
            severity=Severity.CRITICAL,
            status=IncidentStatus.OPEN,
            resource_kind="Pod",
            resource_name=pod["name"],
            namespace=pod.get("namespace", ""),
            description=(
                f"Pod '{pod['name']}' in namespace '{pod.get('namespace', '')}' is in a CrashLoopBackOff state "
                f"with {pod.get('restarts', 0)} restarts. The container keeps crashing and Kubernetes is "
                f"backing off before restarting it."
            ),
            ai_summary=(
                f"The pod is repeatedly crashing. With {pod.get('restarts', 0)} restarts, this indicates "
                f"a persistent issue preventing the container from running successfully."
            ),
            ai_root_cause=(
                f"The container '{reason}' is failing during startup or shortly after. "
                f"Common causes: application configuration error, missing dependencies, "
                f"insufficient resources (GPU/memory), or incompatible container image."
            ),
            ai_recommendation=(
                f"1. Check container logs: kubectl logs {pod['name']} -n {pod.get('namespace', 'default')} --previous\n"
                f"2. Describe the pod: kubectl describe pod {pod['name']} -n {pod.get('namespace', 'default')}\n"
                f"3. Verify resource limits and GPU availability\n"
                f"4. Check if the container image is correct and accessible"
            ),
        ))

    # OOMKilled pods
    for pod in context.oom_killed_pods:
        incidents.append(Incident(
            id=str(uuid.uuid4()),
            title=f"OOMKilled: {pod['name']}",
            severity=Severity.CRITICAL,
            status=IncidentStatus.OPEN,
            resource_kind="Pod",
            resource_name=pod["name"],
            namespace=pod.get("namespace", ""),
            description=(
                f"Pod '{pod['name']}' in namespace '{pod.get('namespace', '')}' was killed by the OOM "
                f"(Out of Memory) killer. The container exceeded its memory limit."
            ),
            ai_summary=(
                f"The container was terminated because it exceeded its memory allocation. "
                f"This happened {pod.get('restarts', 0)} time(s), indicating the workload "
                f"needs more memory than currently allocated."
            ),
            ai_root_cause=(
                "The container's memory usage exceeded the configured limit. This is common with "
                "large ML model loading, large dataset processing, or memory leaks. "
                "The kernel OOM killer terminates the process to protect the node."
            ),
            ai_recommendation=(
                f"1. Increase memory limits: kubectl edit pod {pod['name']} -n {pod.get('namespace', 'default')}\n"
                f"2. Profile the application's memory usage to find the peak requirement\n"
                f"3. Consider batch processing to reduce memory footprint\n"
                f"4. Check for memory leaks in the application code"
            ),
        ))

    # Unhealthy nodes
    for node in context.unhealthy_nodes:
        conditions_str = ", ".join([
            f"{c.get('type')}={c.get('status')}" for c in node.get("conditions", [])
        ])
        incidents.append(Incident(
            id=str(uuid.uuid4()),
            title=f"Node NotReady: {node['name']}",
            severity=Severity.CRITICAL,
            status=IncidentStatus.OPEN,
            resource_kind="Node",
            resource_name=node["name"],
            namespace="",
            description=(
                f"Node '{node['name']}' is in '{node['status']}' state. "
                f"Conditions: {conditions_str}. Pods on this node may be disrupted."
            ),
            ai_summary=(
                f"The node is not healthy and may not be able to run workloads. "
                f"Any pods scheduled on this node could experience failures or evictions."
            ),
            ai_root_cause=(
                "Node NotReady can be caused by: kubelet failure, network issues, "
                "resource exhaustion (memory/disk pressure), or hardware problems. "
                "Check node conditions for specific indicators."
            ),
            ai_recommendation=(
                f"1. Check node status: kubectl describe node {node['name']}\n"
                f"2. SSH into the node and check kubelet: systemctl status kubelet\n"
                f"3. Check system resources: free -h, df -h, nvidia-smi\n"
                f"4. Review system logs: journalctl -u kubelet --since '1 hour ago'"
            ),
        ))

    # Failing pods (non-crashloop, non-OOM)
    for pod in context.failing_pods:
        name = pod["name"]
        # Skip if already handled
        if any(i.resource_name == name for i in incidents):
            continue
        incidents.append(Incident(
            id=str(uuid.uuid4()),
            title=f"Pod Issue: {name} ({pod['status']})",
            severity=Severity.WARNING,
            status=IncidentStatus.OPEN,
            resource_kind="Pod",
            resource_name=name,
            namespace=pod.get("namespace", ""),
            description=(
                f"Pod '{name}' in namespace '{pod.get('namespace', '')}' is in '{pod['status']}' state."
            ),
            ai_summary=f"This pod is not running successfully. Current status: {pod['status']}.",
            ai_root_cause=(
                f"Pod is in {pod['status']} state. If Pending, likely due to insufficient resources "
                f"or scheduling constraints. Check events for details."
            ),
            ai_recommendation=(
                f"1. kubectl describe pod {name} -n {pod.get('namespace', 'default')}\n"
                f"2. Check events: kubectl get events -n {pod.get('namespace', 'default')} --field-selector involvedObject.name={name}"
            ),
        ))

    # Pending PVCs
    for pvc in context.pending_pvcs:
        incidents.append(Incident(
            id=str(uuid.uuid4()),
            title=f"PVC Pending: {pvc['name']}",
            severity=Severity.WARNING,
            status=IncidentStatus.OPEN,
            resource_kind="PersistentVolumeClaim",
            resource_name=pvc["name"],
            namespace=pvc.get("namespace", ""),
            description=(
                f"PersistentVolumeClaim '{pvc['name']}' in namespace '{pvc.get('namespace', '')}' "
                f"is stuck in Pending state with storage class '{pvc.get('storage_class', 'default')}'."
            ),
            ai_summary="Storage claim cannot be fulfilled. This may block pod scheduling.",
            ai_root_cause=(
                f"No available PersistentVolume matches the claim, or the storage class "
                f"'{pvc.get('storage_class', '')}' does not exist or has no available capacity."
            ),
            ai_recommendation=(
                f"1. Check available PVs: kubectl get pv\n"
                f"2. Verify storage class: kubectl get sc {pvc.get('storage_class', '')}\n"
                f"3. Check storage provisioner logs\n"
                f"4. Consider creating a PV manually or changing the storage class"
            ),
        ))

    # Degraded deployments
    for dep in context.degraded_deployments:
        incidents.append(Incident(
            id=str(uuid.uuid4()),
            title=f"Deployment Degraded: {dep['name']}",
            severity=Severity.WARNING,
            status=IncidentStatus.OPEN,
            resource_kind="Deployment",
            resource_name=dep["name"],
            namespace=dep.get("namespace", ""),
            description=(
                f"Deployment '{dep['name']}' has {dep.get('unavailable', 0)} unavailable replicas "
                f"out of {dep.get('replicas', 0)} desired. Only {dep.get('ready', 0)} are ready."
            ),
            ai_summary=(
                f"This deployment is not running at full capacity. "
                f"{dep.get('ready', 0)}/{dep.get('replicas', 0)} replicas are ready."
            ),
            ai_root_cause="Underlying pods may be failing, insufficient resources, or image pull issues.",
            ai_recommendation=(
                f"1. kubectl rollout status deployment/{dep['name']} -n {dep.get('namespace', 'default')}\n"
                f"2. kubectl describe deployment {dep['name']} -n {dep.get('namespace', 'default')}\n"
                f"3. Check the ReplicaSet and pod statuses"
            ),
        ))

    # Build summary
    issue_count = len(incidents)
    critical_count = sum(1 for i in incidents if i.severity == Severity.CRITICAL)

    if context.cluster_health == "critical":
        summary = (
            f"🔴 CRITICAL: The cluster has {issue_count} active issues ({critical_count} critical). "
            f"{context.healthy_nodes}/{context.total_nodes} nodes healthy, "
            f"{context.running_pods}/{context.total_pods} pods running. "
            f"Immediate attention required for CrashLooping/OOMKilled pods and unhealthy nodes."
        )
    elif context.cluster_health == "degraded":
        summary = (
            f"🟡 DEGRADED: The cluster has {issue_count} issues requiring attention. "
            f"{context.healthy_nodes}/{context.total_nodes} nodes healthy, "
            f"{context.running_pods}/{context.total_pods} pods running. "
            f"Some workloads are not functioning correctly."
        )
    elif context.cluster_health == "warning":
        summary = (
            f"🟠 WARNING: The cluster is operational but has {issue_count} warnings. "
            f"All nodes healthy, {context.running_pods}/{context.total_pods} pods running."
        )
    else:
        summary = (
            f"🟢 HEALTHY: The cluster is operating normally. "
            f"{context.total_nodes}/{context.total_nodes} nodes healthy, "
            f"{context.running_pods}/{context.total_pods} pods running. No issues detected."
        )

    # Top-level recommendations
    if critical_count > 0:
        recommendations.append(
            "Address critical incidents first — CrashLoopBackOff and OOMKilled pods need immediate attention."
        )
    if context.unhealthy_nodes:
        recommendations.append(
            "Investigate unhealthy nodes. Workloads may need to be drained and rescheduled."
        )
    if context.pending_pvcs:
        recommendations.append(
            "Resolve pending PVCs to unblock storage-dependent workloads."
        )
    if context.degraded_deployments:
        recommendations.append(
            "Scale or repair degraded deployments to restore full availability."
        )
    if not recommendations:
        recommendations.append("No action required. Continue monitoring.")

    # Add log-based insights
    for log_ctx in context.pod_logs:
        error_lines = log_ctx.get("error_lines", [])
        if error_lines:
            pod = log_ctx.get("pod", "unknown")
            # Find matching incident and enrich
            for inc in incidents:
                if inc.resource_name == pod:
                    log_snippet = "\n".join(error_lines[:5])
                    inc.ai_root_cause += f"\n\nRelevant log lines:\n{log_snippet}"

    return AIAnalysis(
        overall_health=context.cluster_health,
        summary=summary,
        incidents=incidents,
        recommendations=recommendations,
        raw_prompt=json.dumps(context.model_dump(), indent=2, default=str),
        raw_response="[Built-in analysis engine — no LLM call]",
    )


def get_llm_engine():
    """Factory: returns the appropriate analysis engine."""
    if settings.DEMO_MODE or not settings.OPENAI_API_KEY:
        logger.info("Using built-in analysis engine (demo mode or no API key)")
        return BuiltinAnalysisEngine()
    return LLMEngine()
