"""
ClusterInsight — Main FastAPI Application
Combines K8s data collection, log aggregation, AI analysis, and alerting
into a single API serving the dashboard.
"""

import asyncio
import logging
import json
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse, JSONResponse

from backend.config import settings
from backend.database import (
    init_db, get_incidents, update_incident_status, get_latest_analysis,
    save_diagnostic_report, get_diagnostic_report, list_diagnostic_reports, get_latest_remedies,
    register_tenant, verify_user, create_session, validate_session,
    list_clusters, get_cluster, add_cluster, update_cluster, delete_cluster,
    get_active_cluster, list_all_active_clusters,
)
from backend.k8s_collector import K8sDataCollector, DemoDataCollector
from backend.log_aggregator import LogAggregator, DemoLogAggregator, build_structured_context
from backend.llm_engine import get_llm_engine
from backend.alerting import alert_manager
from backend.models import (
    ClusterSnapshot, StructuredContext, AIAnalysis,
    ClusterHealthResponse, DashboardResponse, IncidentResponse,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger("cluster_insight")

# ---------- Global State (per-cluster) ----------

# Keyed by cluster_id
_collectors: dict = {}      # cluster_id -> K8sDataCollector
_log_aggs: dict = {}        # cluster_id -> LogAggregator
_snapshots: dict = {}       # cluster_id -> ClusterSnapshot
_contexts: dict = {}        # cluster_id -> StructuredContext
_analyses: dict = {}        # cluster_id -> AIAnalysis
_llm_engine = None
_background_task = None


def _get_or_create_collector(cluster_cfg: dict):
    """Get or create a per-cluster collector instance."""
    cid = cluster_cfg["id"]
    if cid not in _collectors:
        if settings.DEMO_MODE:
            _collectors[cid] = DemoDataCollector()
        else:
            _collectors[cid] = K8sDataCollector(cluster_cfg)
    return _collectors[cid]


def _get_or_create_log_agg(cluster_cfg: dict):
    """Get or create a per-cluster log aggregator instance."""
    cid = cluster_cfg["id"]
    if cid not in _log_aggs:
        if settings.DEMO_MODE:
            _log_aggs[cid] = DemoLogAggregator()
        else:
            _log_aggs[cid] = LogAggregator(cluster_cfg)
    return _log_aggs[cid]


def _purge_cluster_state(cluster_id: str):
    """Remove all in-memory cached state for a cluster."""
    _collectors.pop(cluster_id, None)
    _log_aggs.pop(cluster_id, None)
    _snapshots.pop(cluster_id, None)
    _contexts.pop(cluster_id, None)
    _analyses.pop(cluster_id, None)


def _get_cluster_state(cluster_id: str = None):
    """Get (snapshot, context, analysis) for a cluster. If no cluster_id, use first available."""
    if cluster_id and cluster_id in _snapshots:
        return _snapshots.get(cluster_id), _contexts.get(cluster_id), _analyses.get(cluster_id)
    # Fallback: first available cluster
    if _snapshots:
        first_id = next(iter(_snapshots))
        return _snapshots.get(first_id), _contexts.get(first_id), _analyses.get(first_id)
    return None, None, None


async def _run_pipeline_for_cluster(cluster_cfg: dict):
    """Run the monitoring pipeline for a single cluster."""
    cid = cluster_cfg["id"]
    cname = cluster_cfg.get("name", cid[:8])

    try:
        collector = _get_or_create_collector(cluster_cfg)
        log_agg = _get_or_create_log_agg(cluster_cfg)

        # Step 1: Collect K8s data
        snapshot = collector.collect_snapshot()
        _snapshots[cid] = snapshot
        logger.info(
            f"[{cname}] Collected: {len(snapshot.pods)} pods, "
            f"{len(snapshot.nodes)} nodes, {len(snapshot.events)} events"
        )

        # Step 2: Collect logs & build context
        pod_logs = log_agg.collect_failing_pod_logs(snapshot)
        context = build_structured_context(snapshot, pod_logs)
        _contexts[cid] = context
        logger.info(f"[{cname}] Context built: health={context.cluster_health}")

        # Step 3: AI analysis
        analysis = _llm_engine.analyze(context)
        _analyses[cid] = analysis
        logger.info(f"[{cname}] Analysis: {analysis.overall_health}, {len(analysis.incidents)} incidents")

        # Step 4: Send alerts
        await alert_manager.send_alerts(analysis.incidents)

    except Exception as e:
        logger.error(f"[{cname}] Pipeline error: {e}", exc_info=True)


async def _run_pipeline():
    """Run the monitoring pipeline for ALL active clusters."""
    clusters = list_all_active_clusters()
    if not clusters:
        logger.info("Pipeline skipped — no cluster configured yet. Waiting for user to add one.")
        return
    for cfg in clusters:
        await _run_pipeline_for_cluster(cfg)


async def _background_loop():
    """Periodically run the monitoring pipeline for all clusters."""
    while True:
        await _run_pipeline()
        await asyncio.sleep(settings.COLLECTOR_INTERVAL)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _llm_engine, _background_task

    logger.info("=" * 60)
    logger.info("  ClusterInsight Starting Up")
    logger.info(f"  Demo Mode: {settings.DEMO_MODE}")
    logger.info(f"  LLM Model: {settings.LLM_MODEL}")
    logger.info(f"  Collector Interval: {settings.COLLECTOR_INTERVAL}s")
    logger.info("=" * 60)

    # Initialize database
    init_db()

    # Initialize LLM engine (collectors are created per-cluster on demand)
    _llm_engine = get_llm_engine()

    # Run initial pipeline (will skip gracefully if no cluster in DB)
    await _run_pipeline()

    # Start background loop
    _background_task = asyncio.create_task(_background_loop())

    yield

    # Shutdown
    if _background_task:
        _background_task.cancel()
        try:
            await _background_task
        except asyncio.CancelledError:
            pass
    logger.info("ClusterInsight shut down.")


# ---------- FastAPI App ----------

app = FastAPI(
    title="ClusterInsight",
    description="AI-Powered Kubernetes Cluster Monitoring & Diagnostics",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------- Auth helpers ----------

def _get_current_user(request: Request) -> dict:
    """Extract and validate session token from Authorization header."""
    auth = request.headers.get("Authorization", "")
    token = auth.replace("Bearer ", "") if auth.startswith("Bearer ") else ""
    user = validate_session(token)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    return user


# ---------- API Endpoints ----------

@app.get("/api/health")
def api_health():
    return {"status": "ok", "demo_mode": settings.DEMO_MODE, "timestamp": datetime.utcnow().isoformat()}


# ---------- Auth Endpoints ----------

@app.post("/api/auth/register")
async def api_register(request: Request):
    """Register a new organization (tenant) + admin user."""
    body = await request.json()
    org_name = body.get("org_name", "").strip()
    org_slug = body.get("org_slug", "").strip().lower()
    email = body.get("email", "").strip()
    password = body.get("password", "")
    display_name = body.get("display_name", "").strip()

    if not org_name or not org_slug:
        raise HTTPException(400, "org_name and org_slug are required")
    if not email or not password:
        raise HTTPException(400, "email and password are required")
    if len(password) < 6:
        raise HTTPException(400, "Password must be at least 6 characters")

    try:
        result = register_tenant(
            name=org_name, slug=org_slug,
            admin_email=email, admin_password=password,
            admin_name=display_name,
        )
    except ValueError as e:
        raise HTTPException(409, str(e))

    # Auto-login after registration
    user_info = result["user"]
    tenant_info = result["tenant"]
    token = create_session(user_info["id"], tenant_info["id"], user_info["email"], user_info["role"])
    return {
        "token": token,
        "user": {**user_info, "tenant_id": tenant_info["id"], "tenant_name": tenant_info["name"], "tenant_slug": tenant_info["slug"]},
        "tenant": tenant_info,
    }


@app.post("/api/auth/login")
async def api_login(request: Request):
    """Login with email + password."""
    body = await request.json()
    email = body.get("email", "").strip()
    password = body.get("password", "")
    if not email or not password:
        raise HTTPException(400, "email and password are required")
    user = verify_user(email, password)
    if not user:
        raise HTTPException(401, "Invalid email or password")
    token = create_session(user["id"], user["tenant_id"], user["email"], user["role"])
    return {
        "token": token,
        "user": user,
    }


@app.get("/api/auth/me")
def auth_me(request: Request):
    user = _get_current_user(request)
    return {"email": user["email"], "tenant_id": user["tenant_id"], "role": user["role"], "authenticated": True}


# ---------- Cluster CRUD Endpoints (multi-cluster per tenant) ----------

@app.get("/api/clusters")
def api_list_clusters(request: Request):
    user = _get_current_user(request)
    return list_clusters(user["tenant_id"])


@app.post("/api/clusters")
async def api_add_cluster(request: Request):
    """Add a new cluster to the tenant."""
    user = _get_current_user(request)
    body = await request.json()
    name = body.get("name", "").strip()
    api_server = body.get("api_server", "").strip()
    conn_type = body.get("connection_type", "token")
    bearer_token = body.get("bearer_token", "").strip()
    kubeconfig_data = body.get("kubeconfig_data", "").strip()
    skip_tls = body.get("skip_tls_verify", True)
    watch_all = body.get("watch_all_namespaces", True)
    ns_filter = body.get("namespace_filter", "")

    if not name:
        raise HTTPException(400, "Cluster name is required")
    if conn_type == "token" and not api_server:
        raise HTTPException(400, "api_server is required for token auth")

    result = add_cluster(
        tenant_id=user["tenant_id"], name=name, api_server=api_server,
        connection_type=conn_type, bearer_token=bearer_token,
        kubeconfig_data=kubeconfig_data, skip_tls_verify=skip_tls,
        watch_all_namespaces=watch_all, namespace_filter=ns_filter,
    )

    # Auto-validate connectivity
    test_result = await _do_test_cluster(result["id"], user["tenant_id"])

    # Run pipeline for this specific cluster so dashboard has data immediately
    cluster_cfg = get_cluster(result["id"], user["tenant_id"])
    if cluster_cfg:
        # Remove any stale cached collector for this cluster
        _collectors.pop(result["id"], None)
        _log_aggs.pop(result["id"], None)
        await _run_pipeline_for_cluster(cluster_cfg)

    return {"status": "created", "cluster": result, "connection_test": test_result}


@app.put("/api/clusters/{cluster_id}")
async def api_update_cluster(cluster_id: str, request: Request):
    user = _get_current_user(request)
    body = await request.json()
    allowed = ["name", "api_server", "connection_type", "bearer_token", "kubeconfig_data",
               "skip_tls_verify", "watch_all_namespaces", "namespace_filter", "is_active"]
    kwargs = {k: v for k, v in body.items() if k in allowed}
    result = update_cluster(cluster_id, user["tenant_id"], **kwargs)
    if not result:
        raise HTTPException(404, "Cluster not found")
    # Purge cached state so next pipeline cycle uses updated config
    _purge_cluster_state(cluster_id)
    return result


@app.delete("/api/clusters/{cluster_id}")
def api_delete_cluster(cluster_id: str, request: Request):
    user = _get_current_user(request)
    ok = delete_cluster(cluster_id, user["tenant_id"])
    if not ok:
        raise HTTPException(404, "Cluster not found")
    _purge_cluster_state(cluster_id)
    return {"status": "deleted"}


@app.post("/api/clusters/{cluster_id}/test")
async def api_test_cluster(cluster_id: str, request: Request):
    """Test connectivity of a specific cluster."""
    user = _get_current_user(request)
    return await _do_test_cluster(cluster_id, user["tenant_id"])


@app.post("/api/clusters/test-reachability")
async def api_test_reachability(request: Request):
    """Test if an API server IP:port is reachable (no token needed)."""
    _get_current_user(request)
    body = await request.json()
    api_server = body.get("api_server", "").strip()
    if not api_server:
        raise HTTPException(400, "api_server is required")
    import urllib.request, ssl
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        url = f"{api_server}/version"
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=8, context=ctx) as resp:
            data = json.loads(resp.read().decode())
            return {
                "status": "reachable", "server": api_server,
                "k8s_version": data.get("gitVersion", ""),
                "platform": data.get("platform", ""),
            }
    except Exception as e:
        return {"status": "unreachable", "server": api_server, "detail": str(e)}


async def _do_test_cluster(cluster_id: str, tenant_id: str) -> dict:
    """Test connectivity of a specific cluster by its ID."""
    cfg = get_cluster(cluster_id, tenant_id)
    if not cfg:
        return {"status": "error", "detail": "Cluster not found"}
    try:
        from kubernetes import client as k8s_client, config as k8s_config_mod
        conn_type = cfg.get("connection_type", "token")

        if conn_type == "kubeconfig" and cfg.get("kubeconfig_data"):
            import tempfile, os
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".yaml", mode="w")
            tmp.write(cfg["kubeconfig_data"])
            tmp.close()
            try:
                k8s_config_mod.load_kube_config(config_file=tmp.name)
                v1 = k8s_client.CoreV1Api()
            finally:
                os.unlink(tmp.name)
        else:
            configuration = k8s_client.Configuration()
            configuration.host = cfg["api_server"]
            configuration.api_key = {"authorization": f"Bearer {cfg['bearer_token']}"}
            if cfg.get("skip_tls_verify", True):
                configuration.verify_ssl = False
                import urllib3
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            api_client = k8s_client.ApiClient(configuration)
            v1 = k8s_client.CoreV1Api(api_client)

        ns_list = v1.list_namespace(_request_timeout=10)
        namespaces = [ns.metadata.name for ns in ns_list.items]
        return {"status": "connected", "namespaces": namespaces, "server": cfg.get("api_server", "kubeconfig")}
    except Exception as e:
        return {"status": "error", "detail": str(e), "server": cfg.get("api_server", "")}


@app.get("/api/dashboard", response_model=DashboardResponse)
def get_dashboard(cluster_id: Optional[str] = Query(None)):
    """Main dashboard endpoint: cluster health + incidents + AI summary."""
    snapshot, ctx, analysis = _get_cluster_state(cluster_id)
    if not snapshot or not analysis:
        raise HTTPException(status_code=503, detail="Pipeline not yet initialized for this cluster")

    health = ClusterHealthResponse(
        health=analysis.overall_health,
        total_nodes=ctx.total_nodes,
        healthy_nodes=ctx.healthy_nodes,
        total_pods=ctx.total_pods,
        running_pods=ctx.running_pods,
        failing_pods=len(ctx.failing_pods),
        open_incidents=len([i for i in analysis.incidents if i.status.value == "open"]),
        last_updated=ctx.timestamp,
    )

    return DashboardResponse(
        cluster_health=health,
        recent_incidents=analysis.incidents[:10],
        ai_summary=analysis.summary,
        recommendations=analysis.recommendations,
        nodes=snapshot.nodes,
        warning_events=[e for e in snapshot.events if e.event_type == "Warning"],
        all_namespaces=_get_namespaces_from_snapshot(snapshot),
        last_analysis=analysis.timestamp,
    )


@app.get("/api/cluster/snapshot")
def get_cluster_snapshot(cluster_id: Optional[str] = Query(None)):
    """Raw cluster snapshot data."""
    snapshot, _, _ = _get_cluster_state(cluster_id)
    if not snapshot:
        raise HTTPException(status_code=503, detail="No snapshot available")
    return snapshot.model_dump()


@app.get("/api/cluster/context")
def get_cluster_context(cluster_id: Optional[str] = Query(None)):
    """Structured context sent to AI."""
    _, ctx, _ = _get_cluster_state(cluster_id)
    if not ctx:
        raise HTTPException(status_code=503, detail="No context available")
    return ctx.model_dump()


@app.get("/api/incidents", response_model=IncidentResponse)
def list_incidents(
    status: Optional[str] = Query(None, description="Filter by status: open, acknowledged, resolved"),
    limit: int = Query(50, ge=1, le=200),
):
    """List incidents from the database."""
    incidents = get_incidents(status=status, limit=limit)
    return IncidentResponse(incidents=incidents, total=len(incidents))


@app.post("/api/incidents/{incident_id}/acknowledge")
def acknowledge_incident(incident_id: str):
    update_incident_status(incident_id, "acknowledged")
    return {"status": "acknowledged", "incident_id": incident_id}


@app.post("/api/incidents/{incident_id}/resolve")
def resolve_incident(incident_id: str):
    update_incident_status(incident_id, "resolved")
    return {"status": "resolved", "incident_id": incident_id}


@app.get("/api/incidents/export")
def export_incidents(
    status: Optional[str] = Query(None),
    namespace: Optional[str] = Query(None),
    limit: int = Query(200, ge=1, le=1000),
):
    """Export incidents as JSON (for download or REST consumption)."""
    all_incidents = get_incidents(status=status, limit=limit)
    if namespace:
        all_incidents = [i for i in all_incidents if i.get("namespace") == namespace]
    # Also include live incidents from latest analysis
    _, _, cur_analysis = _get_cluster_state()
    live_incidents = []
    if cur_analysis:
        for inc in cur_analysis.incidents:
            d = inc.model_dump(mode="json")
            d["severity"] = d["severity"].value if hasattr(d["severity"], "value") else d["severity"]
            d["status"] = d["status"].value if hasattr(d["status"], "value") else d["status"]
            if namespace and d.get("namespace") != namespace:
                continue
            live_incidents.append(d)
    export_data = {
        "export_timestamp": datetime.utcnow().isoformat(),
        "cluster_health": cur_analysis.overall_health if cur_analysis else "unknown",
        "filters": {"status": status, "namespace": namespace},
        "live_incidents": live_incidents,
        "stored_incidents": all_incidents,
        "total_live": len(live_incidents),
        "total_stored": len(all_incidents),
    }
    return JSONResponse(
        content=export_data,
        headers={"Content-Disposition": "attachment; filename=cluster_insight_incidents.json"},
    )


@app.get("/api/analysis/latest")
def get_latest_analysis_endpoint():
    """Get the latest AI analysis from the database."""
    analysis = get_latest_analysis()
    if not analysis:
        raise HTTPException(status_code=404, detail="No analysis available")
    return analysis


@app.post("/api/analysis/trigger")
async def trigger_analysis():
    """Manually trigger a new analysis cycle."""
    await _run_pipeline()
    _, _, cur_analysis = _get_cluster_state()
    if cur_analysis:
        return {
            "status": "completed",
            "overall_health": cur_analysis.overall_health,
            "incidents_found": len(cur_analysis.incidents),
            "timestamp": cur_analysis.timestamp.isoformat(),
        }
    raise HTTPException(status_code=500, detail="Analysis failed")


@app.get("/api/pods")
def list_pods(cluster_id: Optional[str] = Query(None)):
    snapshot, _, _ = _get_cluster_state(cluster_id)
    if not snapshot:
        raise HTTPException(status_code=503, detail="No data")
    return [p.model_dump() for p in snapshot.pods]


@app.get("/api/nodes")
def list_nodes(cluster_id: Optional[str] = Query(None)):
    snapshot, _, _ = _get_cluster_state(cluster_id)
    if not snapshot:
        raise HTTPException(status_code=503, detail="No data")
    return [n.model_dump() for n in snapshot.nodes]


@app.get("/api/deployments")
def list_deployments(cluster_id: Optional[str] = Query(None)):
    snapshot, _, _ = _get_cluster_state(cluster_id)
    if not snapshot:
        raise HTTPException(status_code=503, detail="No data")
    return [d.model_dump() for d in snapshot.deployments]


@app.get("/api/events")
def list_events(cluster_id: Optional[str] = Query(None)):
    snapshot, _, _ = _get_cluster_state(cluster_id)
    if not snapshot:
        raise HTTPException(status_code=503, detail="No data")
    return [e.model_dump() for e in snapshot.events]


@app.get("/api/pvcs")
def list_pvcs(cluster_id: Optional[str] = Query(None)):
    snapshot, _, _ = _get_cluster_state(cluster_id)
    if not snapshot:
        raise HTTPException(status_code=503, detail="No data")
    return [p.model_dump() for p in snapshot.pvcs]


# ---------- Namespace Monitoring & Diagnostics ----------

def _get_namespaces_from_snapshot(snapshot: ClusterSnapshot) -> list:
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


def _filter_snapshot_by_namespace(snapshot: ClusterSnapshot, namespace: str) -> ClusterSnapshot:
    return ClusterSnapshot(
        timestamp=snapshot.timestamp,
        pods=[p for p in snapshot.pods if p.namespace == namespace],
        nodes=snapshot.nodes,
        deployments=[d for d in snapshot.deployments if d.namespace == namespace],
        pvcs=[p for p in snapshot.pvcs if p.namespace == namespace],
        events=[e for e in snapshot.events if e.namespace == namespace],
    )


@app.get("/api/namespaces")
def get_namespaces(cluster_id: Optional[str] = Query(None)):
    """List all namespaces detected in the current cluster snapshot."""
    snapshot, _, _ = _get_cluster_state(cluster_id)
    if not snapshot:
        raise HTTPException(status_code=503, detail="No data")
    return {"namespaces": _get_namespaces_from_snapshot(snapshot)}


@app.get("/api/namespaces/{namespace}/dashboard")
def namespace_dashboard(namespace: str, cluster_id: Optional[str] = Query(None)):
    """Get a namespace-scoped view of resources and health."""
    snapshot, _, analysis = _get_cluster_state(cluster_id)
    if not snapshot:
        raise HTTPException(status_code=503, detail="No data")

    ns_snapshot = _filter_snapshot_by_namespace(snapshot, namespace)
    ns_incidents = []
    if analysis:
        ns_incidents = [i for i in analysis.incidents if i.namespace == namespace]

    return {
        "namespace": namespace,
        "stats": {
            "total_pods": len(ns_snapshot.pods),
            "running_pods": sum(1 for p in ns_snapshot.pods if p.status == "Running"),
            "failing_pods": sum(1 for p in ns_snapshot.pods if p.status not in ("Running", "Succeeded")),
            "total_deployments": len(ns_snapshot.deployments),
            "degraded_deployments": sum(1 for d in ns_snapshot.deployments if d.unavailable_replicas > 0),
            "total_pvcs": len(ns_snapshot.pvcs),
            "pending_pvcs": sum(1 for p in ns_snapshot.pvcs if p.status == "Pending"),
            "warning_events": len([e for e in ns_snapshot.events if e.event_type == "Warning"]),
            "open_incidents": len([i for i in ns_incidents if i.status.value == "open"]),
        },
        "pods": [p.model_dump() for p in ns_snapshot.pods],
        "deployments": [d.model_dump() for d in ns_snapshot.deployments],
        "pvcs": [p.model_dump() for p in ns_snapshot.pvcs],
        "events": [e.model_dump() for e in ns_snapshot.events if e.event_type == "Warning"],
        "incidents": [i.model_dump() for i in ns_incidents],
    }


@app.post("/api/namespaces/{namespace}/diagnose")
async def run_namespace_diagnostic(namespace: str, cluster_id: Optional[str] = Query(None)):
    """Run an on-demand diagnostic for a specific namespace.
    Collects resource health, performs RCA, and returns recommended fixes."""
    snapshot, _, _ = _get_cluster_state(cluster_id)
    if not snapshot:
        raise HTTPException(status_code=503, detail="No snapshot available")

    # Find the right log aggregator for this cluster
    log_agg = None
    if cluster_id and cluster_id in _log_aggs:
        log_agg = _log_aggs[cluster_id]
    elif _log_aggs:
        log_agg = next(iter(_log_aggs.values()))
    else:
        log_agg = DemoLogAggregator() if settings.DEMO_MODE else LogAggregator()

    ns_snapshot = _filter_snapshot_by_namespace(snapshot, namespace)
    pod_logs = log_agg.collect_failing_pod_logs(ns_snapshot)
    context = build_structured_context(ns_snapshot, pod_logs)

    analysis = _llm_engine.analyze(context)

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

    incidents_data = [inc.model_dump() for inc in analysis.incidents]
    report = save_diagnostic_report(
        namespace=namespace,
        triggered_by="dashboard",
        overall_health=analysis.overall_health,
        summary=analysis.summary,
        incidents=incidents_data,
        remedies=remedies,
        recommendations=analysis.recommendations,
        resource_snapshot=resource_snapshot,
    )

    return report


@app.get("/api/namespaces/{namespace}/diagnostics")
def list_ns_diagnostics(namespace: str, limit: int = Query(20, ge=1, le=100)):
    """List past diagnostic reports for a namespace."""
    return list_diagnostic_reports(namespace=namespace, limit=limit)


@app.get("/api/diagnostics/{report_id}")
def get_single_diagnostic(report_id: str):
    """Retrieve a specific diagnostic report by ID."""
    report = get_diagnostic_report(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return report


# ---------- Remedies API (for external AI agents) ----------

@app.get("/api/remedies")
def get_remedies_endpoint(
    namespace: Optional[str] = Query(None),
    limit: int = Query(20, ge=1, le=100),
):
    """Public endpoint exposing recommended remedies from diagnostics.
    Designed for consumption by other AI agents or automation tools.

    Returns structured remedy objects with:
    - resource_kind, resource_name, namespace
    - severity, title
    - root_cause (RCA)
    - recommended_fix (actionable steps)
    - status (proposed / applied / rejected)
    """
    results = get_latest_remedies(namespace=namespace, limit=limit)
    return {
        "remedies": results,
        "total": sum(len(r["remedies"]) for r in results),
        "schema_version": "1.0",
        "description": "ClusterInsight namespace diagnostic remedies for AI agent consumption",
    }


@app.get("/api/remedies/{report_id}")
def get_remedies_for_report(report_id: str):
    """Get remedies from a specific diagnostic report.
    Designed for consumption by other AI agents."""
    report = get_diagnostic_report(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return {
        "report_id": report["id"],
        "namespace": report["namespace"],
        "overall_health": report["overall_health"],
        "created_at": report["created_at"],
        "remedies": report["remedies"],
        "recommendations": report["recommendations"],
        "schema_version": "1.0",
    }


# ---------- Auto-Remediation API ----------

from backend.remediation import RemediationEngine
from backend.nl_query import NLQueryEngine

_nl_engine = NLQueryEngine()


@app.post("/api/incidents/{incident_id}/actions")
def get_incident_actions(incident_id: str, cluster_id: Optional[str] = Query(None)):
    """Get suggested remediation actions for an incident."""
    _, _, analysis = _get_cluster_state(cluster_id)
    if not analysis:
        raise HTTPException(503, "No analysis available")

    incident = None
    for inc in analysis.incidents:
        if inc.id == incident_id:
            incident = inc
            break
    if not incident:
        raise HTTPException(404, "Incident not found in current analysis")

    cluster_cfg = None
    if cluster_id:
        clusters = list_all_active_clusters()
        for c in clusters:
            if c["id"] == cluster_id:
                cluster_cfg = c
                break
    if not cluster_cfg:
        clusters = list_all_active_clusters()
        if clusters:
            cluster_cfg = clusters[0]

    if not cluster_cfg:
        raise HTTPException(503, "No cluster configuration available")

    engine = RemediationEngine(cluster_cfg)
    actions = engine.suggest_actions(incident.model_dump())
    return {"incident_id": incident_id, "actions": actions}


@app.post("/api/remediate")
async def execute_remediation(request: Request, cluster_id: Optional[str] = Query(None)):
    """Execute a remediation action on the cluster."""
    body = await request.json()
    action = body.get("action", "")
    params = body.get("params", {})

    if not action or not params:
        raise HTTPException(400, "action and params are required")

    cluster_cfg = None
    if cluster_id:
        clusters = list_all_active_clusters()
        for c in clusters:
            if c["id"] == cluster_id:
                cluster_cfg = c
                break
    if not cluster_cfg:
        clusters = list_all_active_clusters()
        if clusters:
            cluster_cfg = clusters[0]

    if not cluster_cfg:
        raise HTTPException(503, "No cluster configuration available")

    engine = RemediationEngine(cluster_cfg)
    result = engine.execute_action(action, params)

    if result.get("success"):
        try:
            await _run_pipeline_for_cluster(cluster_cfg)
        except Exception:
            pass

    return {
        "action": action,
        "params": params,
        "result": result,
        "timestamp": datetime.utcnow().isoformat(),
    }


# ---------- Natural Language Query API ----------

@app.post("/api/query")
async def nl_query_endpoint(request: Request, cluster_id: Optional[str] = Query(None)):
    """Natural language query against cluster state."""
    body = await request.json()
    question = body.get("question", "").strip()
    if not question:
        raise HTTPException(400, "question is required")

    snapshot, ctx, analysis = _get_cluster_state(cluster_id)
    if not snapshot or not ctx or not analysis:
        raise HTTPException(503, "No cluster data available")

    result = _nl_engine.query(question, snapshot, ctx, analysis)
    return result


# ---------- Incident Timeline / Event Correlation API ----------

@app.get("/api/timeline")
def get_incident_timeline(cluster_id: Optional[str] = Query(None)):
    """Build a correlated event timeline showing how events cascade into incidents."""
    snapshot, ctx, analysis = _get_cluster_state(cluster_id)
    if not snapshot or not analysis:
        raise HTTPException(503, "No data available")

    timeline_entries = []

    for e in snapshot.events:
        if e.event_type != "Warning":
            continue
        timeline_entries.append({
            "type": "event",
            "timestamp": (e.last_seen or e.first_seen or snapshot.timestamp).isoformat(),
            "sort_ts": (e.last_seen or e.first_seen or snapshot.timestamp).isoformat(),
            "resource": f"{e.kind}/{e.name}",
            "namespace": e.namespace,
            "title": e.reason,
            "detail": e.message,
            "severity": "warning",
            "count": e.count,
            "related_to": e.name,
        })

    for inc in analysis.incidents:
        timeline_entries.append({
            "type": "incident",
            "timestamp": inc.detected_at.isoformat(),
            "sort_ts": inc.detected_at.isoformat(),
            "resource": f"{inc.resource_kind}/{inc.resource_name}",
            "namespace": inc.namespace,
            "title": inc.title,
            "detail": inc.ai_root_cause or inc.description,
            "severity": inc.severity.value if hasattr(inc.severity, 'value') else inc.severity,
            "recommendation": inc.ai_recommendation,
            "incident_id": inc.id,
            "related_to": inc.resource_name,
        })

    for p in snapshot.pods:
        if p.status in ("Running", "Succeeded"):
            continue
        timeline_entries.append({
            "type": "pod_state",
            "timestamp": snapshot.timestamp.isoformat(),
            "sort_ts": snapshot.timestamp.isoformat(),
            "resource": f"Pod/{p.name}",
            "namespace": p.namespace,
            "title": f"Pod {p.status}",
            "detail": f"Pod '{p.name}' is {p.status}, {p.restarts} restarts, ready={p.ready}",
            "severity": "critical" if p.is_crashlooping or p.is_oom_killed else "warning",
            "related_to": p.name,
        })

    for pvc in snapshot.pvcs:
        if pvc.status == "Pending":
            timeline_entries.append({
                "type": "pvc_state",
                "timestamp": snapshot.timestamp.isoformat(),
                "sort_ts": snapshot.timestamp.isoformat(),
                "resource": f"PVC/{pvc.name}",
                "namespace": pvc.namespace,
                "title": "PVC Pending",
                "detail": f"PVC '{pvc.name}' pending (storage class: {pvc.storage_class})",
                "severity": "warning",
                "related_to": pvc.name,
            })

    timeline_entries.sort(key=lambda x: x["sort_ts"])

    chains = {}
    for entry in timeline_entries:
        key = entry["related_to"]
        if key not in chains:
            chains[key] = []
        chains[key].append(entry)

    for entry in timeline_entries:
        entry.pop("sort_ts", None)

    return {
        "timeline": timeline_entries,
        "chains": chains,
        "total_entries": len(timeline_entries),
        "total_chains": len(chains),
    }


# ---------- Serve Frontend ----------

import os

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend", "dist")

if os.path.isdir(FRONTEND_DIR):
    app.mount("/assets", StaticFiles(directory=os.path.join(FRONTEND_DIR, "assets")), name="assets")

    @app.get("/{full_path:path}")
    async def serve_frontend(full_path: str):
        file_path = os.path.join(FRONTEND_DIR, full_path)
        if os.path.isfile(file_path):
            return FileResponse(file_path)
        return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))
