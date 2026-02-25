"""
Natural Language Query Engine for ClusterInsight
Parses user questions and returns relevant cluster data.
Keyword matching for structured queries, LLM for conversational/complex questions.
"""

import json
import re
import logging
from typing import Optional
from backend.config import settings
from backend.models import ClusterSnapshot, StructuredContext, AIAnalysis

logger = logging.getLogger("cluster_insight.nl_query")

try:
    from openai import OpenAI
    _OPENAI_OK = True
except ImportError:
    _OPENAI_OK = False

_CHAT_SYSTEM = """You are ClusterInsight AI, a Kubernetes cluster assistant.
You answer questions about the cluster using the provided telemetry context.
Rules:
- Be concise — 2-4 sentences max unless the user asks for detail.
- Reference actual resource names, namespaces, and counts from the data.
- If the data shows an issue, explain the root cause briefly and suggest a fix.
- If the cluster is healthy, say so confidently.
- Use markdown bold for emphasis. Do not use code blocks unless showing a kubectl command.
- Never make up data that isn't in the context."""


def _build_compact_context(snapshot: ClusterSnapshot, context: StructuredContext, analysis: AIAnalysis) -> str:
    """Build a compact text summary of cluster state for the LLM (token-efficient)."""
    lines = [
        f"Cluster health: {analysis.overall_health}",
        f"Nodes: {context.healthy_nodes}/{context.total_nodes} healthy",
        f"Pods: {context.running_pods}/{context.total_pods} running",
    ]
    if context.failing_pods:
        names = [p['name'] + '(' + p.get('namespace','') + '): ' + p.get('status','?') for p in context.failing_pods[:8]]
        lines.append(f"Failing pods: {', '.join(names)}")
    if context.crashlooping_pods:
        names = [p['name'] + '(' + p.get('namespace','') + ')' for p in context.crashlooping_pods[:5]]
        lines.append(f"CrashLooping: {', '.join(names)}")
    if context.oom_killed_pods:
        names = [p['name'] + '(' + p.get('namespace','') + ')' for p in context.oom_killed_pods[:5]]
        lines.append(f"OOMKilled: {', '.join(names)}")
    if context.pending_pvcs:
        names = [p['name'] + '(' + p.get('namespace','') + '): sc=' + p.get('storage_class','?') for p in context.pending_pvcs[:5]]
        lines.append(f"Pending PVCs: {', '.join(names)}")
    if context.degraded_deployments:
        names = [d['name'] + '(' + d.get('namespace','') + '): ' + str(d.get('ready',0)) + '/' + str(d.get('replicas',0)) for d in context.degraded_deployments[:5]]
        lines.append(f"Degraded deployments: {', '.join(names)}")
    if context.unhealthy_nodes:
        names = [n['name'] + ': ' + n.get('status','?') for n in context.unhealthy_nodes[:5]]
        lines.append(f"Unhealthy nodes: {', '.join(names)}")
    if analysis.incidents:
        lines.append(f"Active incidents ({len(analysis.incidents)}):")
        for inc in analysis.incidents[:6]:
            sev = inc.severity.value if hasattr(inc.severity, 'value') else inc.severity
            lines.append(f"  - [{sev}] {inc.title} ({inc.resource_kind}/{inc.resource_name} in {inc.namespace})")
            if inc.ai_root_cause:
                lines.append(f"    RCA: {inc.ai_root_cause[:150]}")
    if context.warning_events:
        lines.append(f"Warning events ({len(context.warning_events)}):")
        for ev in context.warning_events[:8]:
            lines.append(f"  - [{ev.get('reason','')}] {ev.get('kind','')}/{ev.get('name','')} in {ev.get('namespace','')}: {ev.get('message','')[:100]}")
    if analysis.recommendations:
        lines.append("Recommendations: " + "; ".join(analysis.recommendations[:4]))
    return "\n".join(lines)


class NLQueryEngine:
    """Process natural language queries against cluster state."""

    def __init__(self):
        self._client = None
        self._llm_available = False
        self._init_llm()

    def _init_llm(self):
        if not _OPENAI_OK or not settings.OPENAI_API_KEY:
            return
        try:
            kwargs = {"api_key": settings.OPENAI_API_KEY}
            if settings.OPENAI_BASE_URL:
                kwargs["base_url"] = settings.OPENAI_BASE_URL
            self._client = OpenAI(**kwargs)
            self._llm_available = True
        except Exception as e:
            logger.warning(f"NL Query LLM init failed: {e}")

    def query(self, question: str, snapshot: ClusterSnapshot,
              context: StructuredContext, analysis: AIAnalysis) -> dict:
        q = question.lower().strip()
        # Fast path: keyword matching for structured data queries
        result = self._keyword_query(q, snapshot, context, analysis)
        if result.get("results") or result.get("answer"):
            return result
        # LLM path: send question + compact context to get a real AI answer
        if self._llm_available:
            return self._llm_answer(question, snapshot, context, analysis)
        # Fallback: static summary
        return self._general_answer(q, snapshot, context, analysis)

    def _llm_answer(self, question, snapshot, context, analysis):
        """Send the question + compact cluster context to the LLM."""
        compact = _build_compact_context(snapshot, context, analysis)
        user_msg = f"Cluster telemetry:\n{compact}\n\nUser question: {question}"
        try:
            resp = self._client.chat.completions.create(
                model=settings.LLM_MODEL,
                temperature=0.3,
                messages=[
                    {"role": "system", "content": _CHAT_SYSTEM},
                    {"role": "user", "content": user_msg},
                ],
                max_tokens=400,
            )
            answer = resp.choices[0].message.content.strip()
            return {
                "query": question,
                "title": "AI Answer",
                "answer": answer,
                "results": [],
                "result_type": "ai",
                "count": 0,
            }
        except Exception as e:
            logger.warning(f"NL Query LLM call failed: {e}")
            return self._general_answer(question.lower(), snapshot, context, analysis)

    def _keyword_query(self, q, snapshot, context, analysis):
        if re.search(r'crash\s*loop|crashloop|crashing', q):
            pods = [p for p in snapshot.pods if p.is_crashlooping]
            if not pods:
                pods = [p for p in snapshot.pods if p.status == "CrashLoopBackOff"]
            return self._pod_result("Crashlooping Pods", pods, q)

        if re.search(r'oom|out.of.memory|memory.killed', q):
            pods = [p for p in snapshot.pods if p.is_oom_killed]
            return self._pod_result("OOMKilled Pods", pods, q)

        if re.search(r'pending\s+pod|pod.+pending|stuck\s+pod', q):
            pods = [p for p in snapshot.pods if p.status == "Pending"]
            return self._pod_result("Pending Pods", pods, q)

        if re.search(r'fail(ing|ed)?\s+pod|pod.+fail|unhealthy\s+pod|broken\s+pod', q):
            pods = [p for p in snapshot.pods if p.status not in ("Running", "Succeeded")]
            return self._pod_result("Failing Pods", pods, q)

        if re.search(r'all\s+pods?\s+in\s+(\S+)', q):
            ns = re.search(r'all\s+pods?\s+in\s+(\S+)', q).group(1)
            pods = [p for p in snapshot.pods if p.namespace == ns]
            return self._pod_result(f"Pods in {ns}", pods, q)

        if re.search(r'pods?\s+on\s+node\s+(\S+)', q):
            node = re.search(r'pods?\s+on\s+node\s+(\S+)', q).group(1)
            pods = [p for p in snapshot.pods if p.node and node in p.node]
            return self._pod_result(f"Pods on node {node}", pods, q)

        if re.search(r'pods?\s+in\s+namespace\s+(\S+)', q) or re.search(r'pods?\s+in\s+(\S+)\s+namespace', q):
            m = re.search(r'pods?\s+in\s+namespace\s+(\S+)', q) or re.search(r'pods?\s+in\s+(\S+)\s+namespace', q)
            ns = m.group(1)
            pods = [p for p in snapshot.pods if p.namespace == ns]
            return self._pod_result(f"Pods in namespace {ns}", pods, q)

        if re.search(r'(show|list|get)\s+(all\s+)?pods', q):
            return self._pod_result("All Pods", snapshot.pods, q)

        if re.search(r'(why|what).+(pod|deployment|pvc)\s+(\S+).+(fail|crash|pending|error|wrong|stuck|down)', q):
            m = re.search(r'(pod|deployment|pvc)\s+(\S+)', q)
            if m:
                resource_name = m.group(2)
                return self._why_resource(resource_name, snapshot, context, analysis)

        if re.search(r'(why|what).+(fail|crash|pending|error|wrong|stuck|down|broken|not.work)', q):
            return self._why_failing(snapshot, context, analysis)

        if re.search(r'(unhealthy|notready|not.ready|down)\s+node|node.+(unhealthy|notready|not.ready|down)', q):
            nodes = [n for n in snapshot.nodes if n.status != "Ready"]
            return self._node_result("Unhealthy Nodes", nodes, q)

        if re.search(r'(show|list|get)\s+(all\s+)?nodes?|node\s+status', q):
            return self._node_result("All Nodes", snapshot.nodes, q)

        if re.search(r'pending\s+pvc|pvc.+pending|stuck\s+pvc|pvc.+stuck', q):
            pvcs = [p for p in snapshot.pvcs if p.status == "Pending"]
            return self._pvc_result("Pending PVCs", pvcs, q)

        if re.search(r'(show|list|get)\s+(all\s+)?pvcs?', q):
            return self._pvc_result("All PVCs", snapshot.pvcs, q)

        if re.search(r'(degraded|unhealthy|fail|unavailable)\s+deploy|deploy.+(degraded|unhealthy|fail|unavailable)', q):
            deps = [d for d in snapshot.deployments if d.unavailable_replicas > 0]
            return self._deployment_result("Degraded Deployments", deps, q)

        if re.search(r'(show|list|get)\s+(all\s+)?deploy', q):
            return self._deployment_result("All Deployments", snapshot.deployments, q)

        if re.search(r'warning\s+event|event.+warning|recent\s+event', q):
            events = [e for e in snapshot.events if e.event_type == "Warning"]
            return self._event_result("Warning Events", events, q)

        if re.search(r'event.+in\s+(\S+)', q):
            ns = re.search(r'event.+in\s+(\S+)', q).group(1)
            events = [e for e in snapshot.events if e.namespace == ns and e.event_type == "Warning"]
            return self._event_result(f"Events in {ns}", events, q)

        if re.search(r'incident|alert|issue|problem', q):
            return self._incident_result(analysis)

        if re.search(r'rca|root\s*cause|diagnosis|diagnos', q):
            return self._rca_result(analysis)

        if re.search(r'recommend|fix|remed|action|suggest|what\s+should', q):
            return self._recommendation_result(analysis)

        if re.search(r'health|status|overview|summary|how.+cluster', q):
            return self._health_summary(context, analysis)

        if re.search(r'namespace|ns\b', q):
            ns_set = set()
            for p in snapshot.pods:
                ns_set.add(p.namespace)
            return {
                "query": q, "title": "Namespaces",
                "answer": f"Found {len(ns_set)} namespaces in the cluster.",
                "results": sorted(ns_set), "result_type": "namespaces",
            }

        return {"query": q, "results": [], "answer": ""}

    def _general_answer(self, q, snapshot, context, analysis):
        health = analysis.overall_health
        n_pods = len(snapshot.pods)
        n_nodes = len(snapshot.nodes)
        failing = len([p for p in snapshot.pods if p.status not in ("Running", "Succeeded")])
        incidents = len(analysis.incidents)
        answer = (
            f"Cluster is **{health}**. "
            f"{n_nodes} nodes, {n_pods} pods ({failing} not running), "
            f"{incidents} active incident(s). "
        )
        if analysis.incidents:
            answer += "Top issues: " + "; ".join(inc.title for inc in analysis.incidents[:3])
        if analysis.recommendations:
            answer += "\n\nRecommendations: " + "; ".join(analysis.recommendations[:3])
        return {"query": q, "title": "Cluster Overview", "answer": answer, "results": [], "result_type": "summary"}

    def _pod_result(self, title, pods, q):
        ns_match = re.search(r'in\s+(\S+)', q)
        if ns_match and not any(kw in q for kw in ['node', 'cluster']):
            ns = ns_match.group(1)
            if ns not in ('the', 'a', 'all', 'any', 'this', 'namespace'):
                pods = [p for p in pods if p.namespace == ns]
                title = f"{title} in {ns}"
        results = []
        for p in pods[:50]:
            results.append({
                "name": p.name, "namespace": p.namespace, "status": p.status,
                "node": p.node or "unscheduled", "restarts": p.restarts, "ready": p.ready,
                "is_crashlooping": p.is_crashlooping, "is_oom_killed": p.is_oom_killed,
            })
        return {"query": q, "title": title, "answer": f"Found {len(pods)} pod(s)." if pods else "No matching pods found.",
                "results": results, "result_type": "pods", "count": len(pods)}

    def _node_result(self, title, nodes, q):
        results = [{"name": n.name, "status": n.status, "roles": n.roles,
                     "cpu_capacity": n.cpu_capacity, "memory_capacity": n.memory_capacity} for n in nodes]
        return {"query": q, "title": title, "answer": f"Found {len(nodes)} node(s)." if nodes else "No matching nodes found.",
                "results": results, "result_type": "nodes", "count": len(nodes)}

    def _pvc_result(self, title, pvcs, q):
        results = [{"name": p.name, "namespace": p.namespace, "status": p.status,
                     "capacity": p.capacity, "storage_class": p.storage_class} for p in pvcs]
        return {"query": q, "title": title, "answer": f"Found {len(pvcs)} PVC(s)." if pvcs else "No matching PVCs found.",
                "results": results, "result_type": "pvcs", "count": len(pvcs)}

    def _deployment_result(self, title, deps, q):
        results = [{"name": d.name, "namespace": d.namespace, "replicas": d.replicas,
                     "ready_replicas": d.ready_replicas, "unavailable_replicas": d.unavailable_replicas} for d in deps]
        return {"query": q, "title": title, "answer": f"Found {len(deps)} deployment(s)." if deps else "No matching deployments found.",
                "results": results, "result_type": "deployments", "count": len(deps)}

    def _event_result(self, title, events, q):
        results = [{"kind": e.kind, "name": e.name, "namespace": e.namespace, "reason": e.reason,
                     "message": e.message, "count": e.count,
                     "last_seen": e.last_seen.isoformat() if e.last_seen else ""} for e in events[:30]]
        return {"query": q, "title": title, "answer": f"Found {len(events)} event(s)." if events else "No matching events found.",
                "results": results, "result_type": "events", "count": len(events)}

    def _incident_result(self, analysis):
        results = [{"title": inc.title, "severity": inc.severity.value if hasattr(inc.severity, 'value') else inc.severity,
                     "namespace": inc.namespace, "resource": f"{inc.resource_kind}/{inc.resource_name}",
                     "root_cause": inc.ai_root_cause, "recommendation": inc.ai_recommendation} for inc in analysis.incidents]
        return {"query": "incidents", "title": "Active Incidents",
                "answer": f"{len(analysis.incidents)} active incident(s) detected." if analysis.incidents else "No active incidents.",
                "results": results, "result_type": "incidents", "count": len(analysis.incidents)}

    def _rca_result(self, analysis):
        results = [{"title": inc.title, "severity": inc.severity.value if hasattr(inc.severity, 'value') else inc.severity,
                     "resource": f"{inc.resource_kind}/{inc.resource_name}", "namespace": inc.namespace,
                     "root_cause": inc.ai_root_cause, "description": inc.description} for inc in analysis.incidents]
        answer = f"Root cause analysis for {len(analysis.incidents)} incident(s):\n\n"
        for inc in analysis.incidents:
            answer += f"**{inc.title}**: {inc.ai_root_cause}\n\n"
        return {"query": "rca", "title": "Root Cause Analysis", "answer": answer.strip(),
                "results": results, "result_type": "rca", "count": len(analysis.incidents)}

    def _recommendation_result(self, analysis):
        results = [{"title": inc.title, "resource": f"{inc.resource_kind}/{inc.resource_name}",
                     "namespace": inc.namespace, "recommendation": inc.ai_recommendation}
                    for inc in analysis.incidents if inc.ai_recommendation]
        answer = "Recommendations:\n\n"
        for rec in analysis.recommendations:
            answer += f"- {rec}\n"
        for inc in analysis.incidents:
            if inc.ai_recommendation:
                answer += f"\n**{inc.title}**:\n{inc.ai_recommendation}\n"
        return {"query": "recommendations", "title": "Recommended Actions", "answer": answer.strip(),
                "results": results, "result_type": "recommendations", "count": len(results)}

    def _why_resource(self, resource_name, snapshot, context, analysis):
        matching = [inc for inc in analysis.incidents if resource_name in inc.resource_name.lower()]
        events = [e for e in snapshot.events if resource_name in e.name.lower() and e.event_type == "Warning"]
        pods = [p for p in snapshot.pods if resource_name in p.name.lower()]
        answer = ""
        if matching:
            for inc in matching:
                answer += f"**{inc.title}**\nRoot Cause: {inc.ai_root_cause}\nRecommendation: {inc.ai_recommendation}\n\n"
        elif pods:
            for p in pods:
                answer += f"Pod **{p.name}** is in **{p.status}** state"
                if p.is_crashlooping: answer += " (CrashLoopBackOff)"
                if p.is_oom_killed: answer += " (OOMKilled)"
                answer += f", {p.restarts} restarts\n"
        else:
            answer = f"No issues found for resource matching '{resource_name}'."
        if events:
            answer += "\nRelated events:\n"
            for e in events[:5]:
                answer += f"- [{e.reason}] {e.message} ({e.count}x)\n"
        results = [inc.model_dump() for inc in matching] if matching else []
        return {"query": f"why {resource_name}", "title": f"Analysis: {resource_name}", "answer": answer.strip(),
                "results": results, "result_type": "analysis", "count": len(matching)}

    def _why_failing(self, snapshot, context, analysis):
        answer = ""
        if analysis.incidents:
            answer = f"**{len(analysis.incidents)} issue(s) detected:**\n\n"
            for inc in analysis.incidents:
                answer += f"- **{inc.title}** ({inc.severity.value if hasattr(inc.severity, 'value') else inc.severity})\n"
                answer += f"  Root Cause: {inc.ai_root_cause}\n\n"
        else:
            answer = "No failures detected. The cluster appears healthy."
        if analysis.recommendations:
            answer += "\n**Recommendations:**\n"
            for rec in analysis.recommendations:
                answer += f"- {rec}\n"
        return {"query": "why failing", "title": "Failure Analysis", "answer": answer.strip(),
                "results": [{"title": inc.title, "root_cause": inc.ai_root_cause} for inc in analysis.incidents],
                "result_type": "analysis", "count": len(analysis.incidents)}

    def _health_summary(self, context, analysis):
        answer = (
            f"**Cluster Health: {analysis.overall_health.upper()}**\n\n"
            f"- Nodes: {context.healthy_nodes}/{context.total_nodes} healthy\n"
            f"- Pods: {context.running_pods}/{context.total_pods} running\n"
            f"- Failing pods: {len(context.failing_pods)}\n"
            f"- CrashLooping: {len(context.crashlooping_pods)}\n"
            f"- OOMKilled: {len(context.oom_killed_pods)}\n"
            f"- Pending PVCs: {len(context.pending_pvcs)}\n"
            f"- Warning events: {len(context.warning_events)}\n"
            f"- Active incidents: {len(analysis.incidents)}\n"
        )
        if analysis.summary:
            answer += f"\n**AI Summary:** {analysis.summary}"
        return {"query": "health", "title": "Cluster Health Summary", "answer": answer,
                "results": [], "result_type": "summary", "count": 0}
