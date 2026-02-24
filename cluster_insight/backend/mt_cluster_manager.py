"""
Multi-tenant cluster manager.
Manages per-cluster collectors, caches snapshots, runs analysis pipelines.
Each cluster is isolated per tenant.
"""

import asyncio
import json
import logging
import tempfile
import os
from datetime import datetime
from typing import Dict, Optional, Tuple

from backend.config import settings
from backend.k8s_collector import DemoDataCollector, K8sDataCollector
from backend.log_aggregator import DemoLogAggregator, LogAggregator, build_structured_context
from backend.llm_engine import get_llm_engine
from backend.mt_auth import decrypt_credential
from backend.mt_database import (
    update_cluster_health, save_metric_snapshot, get_metric_history,
    list_clusters, get_cluster_raw,
)
from backend.models import ClusterSnapshot, AIAnalysis

logger = logging.getLogger("cluster_insight.mt_cluster_manager")

# In-memory cache: cluster_id -> (snapshot, analysis, timestamp)
_cache: Dict[str, Tuple[ClusterSnapshot, AIAnalysis, datetime]] = {}
_locks: Dict[str, asyncio.Lock] = {}


def _get_lock(cluster_id: str) -> asyncio.Lock:
    if cluster_id not in _locks:
        _locks[cluster_id] = asyncio.Lock()
    return _locks[cluster_id]


def _build_collector(cluster_row):
    """Build the right collector for a cluster credential row."""
    if cluster_row.is_demo or not cluster_row.api_server_url:
        return DemoDataCollector(), DemoLogAggregator()

    # Real K8s cluster
    try:
        from kubernetes import client as k8s_client, config as k8s_config

        # Write kubeconfig to a temp file if provided
        kubeconfig_yaml = decrypt_credential(cluster_row.kubeconfig_enc)
        bearer_token = decrypt_credential(cluster_row.bearer_token_enc)

        if kubeconfig_yaml:
            tmp = tempfile.NamedTemporaryFile(mode="w", suffix=".yaml", delete=False)
            tmp.write(kubeconfig_yaml)
            tmp.close()
            k8s_config.load_kube_config(config_file=tmp.name)
            os.unlink(tmp.name)
        elif bearer_token and cluster_row.api_server_url:
            configuration = k8s_client.Configuration()
            configuration.host = cluster_row.api_server_url
            configuration.verify_ssl = False
            configuration.api_key = {"authorization": f"Bearer {bearer_token}"}
            k8s_client.Configuration.set_default(configuration)
        else:
            logger.warning(f"Cluster {cluster_row.id}: no credentials, falling back to demo")
            return DemoDataCollector(), DemoLogAggregator()

        collector = K8sDataCollector()
        collector._initialized = True
        collector._core_v1 = k8s_client.CoreV1Api()
        collector._apps_v1 = k8s_client.AppsV1Api()
        return collector, LogAggregator()

    except Exception as e:
        logger.error(f"Failed to build K8s collector for {cluster_row.id}: {e}")
        return DemoDataCollector(), DemoLogAggregator()


async def refresh_cluster(cluster_id: str, tenant_id: str) -> Tuple[Optional[ClusterSnapshot], Optional[AIAnalysis]]:
    """Run a full pipeline for one cluster. Returns (snapshot, analysis)."""
    async with _get_lock(cluster_id):
        cluster_row = get_cluster_raw(cluster_id, tenant_id)
        if not cluster_row:
            return None, None

        try:
            collector, log_agg = _build_collector(cluster_row)

            ns_scope = cluster_row.namespace_scope
            namespace = None if ns_scope == "all" else ns_scope.split(",")[0].strip()

            snapshot = collector.collect_snapshot(namespace=namespace)
            pod_logs = log_agg.collect_failing_pod_logs(snapshot)
            context = build_structured_context(snapshot, pod_logs)

            llm = get_llm_engine()
            analysis = llm.analyze(context)

            # Cache result
            _cache[cluster_id] = (snapshot, analysis, datetime.utcnow())

            # Persist health + metrics
            update_cluster_health(cluster_id, analysis.overall_health)

            node_metrics = [
                {
                    "name": n.name,
                    "status": n.status,
                    "cpu_capacity": n.cpu_capacity,
                    "memory_capacity": n.memory_capacity,
                    "pod_count": n.pod_count,
                }
                for n in snapshot.nodes
            ]
            save_metric_snapshot(cluster_id, tenant_id, {
                "total_nodes": context.total_nodes,
                "healthy_nodes": context.healthy_nodes,
                "total_pods": context.total_pods,
                "running_pods": context.running_pods,
                "failing_pods": len(context.failing_pods),
                "open_incidents": len([i for i in analysis.incidents if i.status.value == "open"]),
                "health_status": analysis.overall_health,
                "node_metrics": node_metrics,
            })

            logger.info(
                f"Cluster {cluster_row.name} ({cluster_id[:8]}): "
                f"{analysis.overall_health}, {len(analysis.incidents)} incidents"
            )
            return snapshot, analysis

        except Exception as e:
            logger.error(f"Pipeline failed for cluster {cluster_id}: {e}", exc_info=True)
            update_cluster_health(cluster_id, "unknown")
            return None, None


def get_cached(cluster_id: str) -> Tuple[Optional[ClusterSnapshot], Optional[AIAnalysis]]:
    """Return cached snapshot+analysis for a cluster, or (None, None)."""
    entry = _cache.get(cluster_id)
    if not entry:
        return None, None
    snapshot, analysis, _ = entry
    return snapshot, analysis


def get_cache_age_seconds(cluster_id: str) -> Optional[float]:
    entry = _cache.get(cluster_id)
    if not entry:
        return None
    _, _, ts = entry
    return (datetime.utcnow() - ts).total_seconds()


def _filter_snapshot_by_namespace(snapshot: ClusterSnapshot, namespace: str) -> ClusterSnapshot:
    """Filter a full cluster snapshot down to a single namespace."""
    return ClusterSnapshot(
        timestamp=snapshot.timestamp,
        pods=[p for p in snapshot.pods if p.namespace == namespace],
        nodes=snapshot.nodes,  # nodes are cluster-wide
        deployments=[d for d in snapshot.deployments if d.namespace == namespace],
        pvcs=[p for p in snapshot.pvcs if p.namespace == namespace],
        events=[e for e in snapshot.events if e.namespace == namespace],
    )


def get_namespaces_from_cache(cluster_id: str) -> list:
    """Extract unique namespaces from a cached snapshot."""
    entry = _cache.get(cluster_id)
    if not entry:
        return []
    snapshot, _, _ = entry
    ns_set = set()
    for p in snapshot.pods:
        ns_set.add(p.namespace)
    for d in snapshot.deployments:
        ns_set.add(d.namespace)
    for pvc in snapshot.pvcs:
        ns_set.add(pvc.namespace)
    for e in snapshot.events:
        if e.namespace:
            ns_set.add(e.namespace)
    return sorted(ns_set)


async def run_namespace_diagnostic(
    cluster_id: str, tenant_id: str, namespace: str, triggered_by: str = "",
) -> dict:
    """Run a full diagnostic for a specific namespace within a cluster.
    Returns a persisted DiagnosticReport dict with RCA and remedies."""
    from backend.mt_database import save_diagnostic_report

    cluster_row = get_cluster_raw(cluster_id, tenant_id)
    if not cluster_row:
        return None

    try:
        # Get or build snapshot
        snapshot, _ = get_cached(cluster_id)
        if not snapshot:
            collector, _ = _build_collector(cluster_row)
            ns_scope = cluster_row.namespace_scope
            ns_param = None if ns_scope == "all" else ns_scope.split(",")[0].strip()
            snapshot = collector.collect_snapshot(namespace=ns_param)

        # Filter to target namespace
        ns_snapshot = _filter_snapshot_by_namespace(snapshot, namespace)

        # Build collector/log_agg for log collection
        _, log_agg = _build_collector(cluster_row)
        pod_logs = log_agg.collect_failing_pod_logs(ns_snapshot)
        context = build_structured_context(ns_snapshot, pod_logs)

        # Run LLM / built-in analysis
        llm = get_llm_engine()
        analysis = llm.analyze(context)

        # Build structured remedies from incidents
        remedies = []
        for inc in analysis.incidents:
            remedies.append({
                "resource_kind": inc.resource_kind,
                "resource_name": inc.resource_name,
                "namespace": inc.namespace,
                "severity": inc.severity.value,
                "title": inc.title,
                "root_cause": inc.ai_root_cause,
                "recommended_fix": inc.ai_recommendation,
                "description": inc.description,
                "status": "proposed",
            })

        # Build resource snapshot summary
        resource_snapshot = {
            "total_pods": len(ns_snapshot.pods),
            "running_pods": sum(1 for p in ns_snapshot.pods if p.status == "Running"),
            "failing_pods": sum(1 for p in ns_snapshot.pods if p.status not in ("Running", "Succeeded")),
            "total_deployments": len(ns_snapshot.deployments),
            "degraded_deployments": sum(1 for d in ns_snapshot.deployments if d.unavailable_replicas > 0),
            "total_pvcs": len(ns_snapshot.pvcs),
            "pending_pvcs": sum(1 for p in ns_snapshot.pvcs if p.status == "Pending"),
            "warning_events": len([e for e in ns_snapshot.events if e.event_type == "Warning"]),
            "pods": [p.model_dump() for p in ns_snapshot.pods],
            "deployments": [d.model_dump() for d in ns_snapshot.deployments],
            "pvcs": [p.model_dump() for p in ns_snapshot.pvcs],
        }

        # Persist
        incidents_data = [inc.model_dump() for inc in analysis.incidents]
        report = save_diagnostic_report(
            cluster_id=cluster_id,
            tenant_id=tenant_id,
            namespace=namespace,
            triggered_by=triggered_by,
            overall_health=analysis.overall_health,
            summary=analysis.summary,
            incidents=incidents_data,
            remedies=remedies,
            recommendations=analysis.recommendations,
            resource_snapshot=resource_snapshot,
        )

        logger.info(
            f"Namespace diagnostic: cluster={cluster_id[:8]} ns={namespace} "
            f"health={analysis.overall_health} incidents={len(analysis.incidents)} "
            f"remedies={len(remedies)}"
        )
        return report

    except Exception as e:
        logger.error(f"Namespace diagnostic failed: cluster={cluster_id} ns={namespace}: {e}", exc_info=True)
        return None


async def refresh_all_clusters_for_tenant(tenant_id: str):
    """Refresh all active clusters for a tenant."""
    clusters = list_clusters(tenant_id)
    tasks = [refresh_cluster(c["id"], tenant_id) for c in clusters]
    await asyncio.gather(*tasks, return_exceptions=True)


async def background_refresh_loop(interval_seconds: int = 30):
    """Global background loop: refresh all clusters across all tenants."""
    from backend.mt_database import SessionLocal
    from backend.mt_models import Tenant, ClusterCredential

    while True:
        try:
            db = SessionLocal()
            active_clusters = db.query(ClusterCredential).join(
                Tenant, Tenant.id == ClusterCredential.tenant_id
            ).filter(
                ClusterCredential.is_active == True,
                Tenant.is_active == True,
            ).all()
            db.close()

            tasks = [
                refresh_cluster(c.id, c.tenant_id)
                for c in active_clusters
            ]
            if tasks:
                await asyncio.gather(*tasks, return_exceptions=True)
                logger.info(f"Background refresh: {len(tasks)} clusters refreshed")
        except Exception as e:
            logger.error(f"Background refresh error: {e}")

        await asyncio.sleep(interval_seconds)
