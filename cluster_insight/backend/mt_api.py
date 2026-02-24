"""
Multi-tenant FastAPI application.
Replaces/extends the original main.py with full tenant isolation,
JWT auth, cluster onboarding, and per-cluster dashboards.
"""

import asyncio
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Optional, List

from fastapi import FastAPI, HTTPException, Depends, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from jose import JWTError
from pydantic import BaseModel

from backend.mt_auth import (
    verify_password, create_access_token, decode_token,
    encrypt_credential,
)
from backend.mt_database import (
    init_mt_db,
    create_tenant, get_tenant_by_slug, get_tenant_by_id, list_tenants, set_tenant_active,
    create_user, get_user_by_email, get_user_by_id, get_user_hashed_password,
    list_users_for_tenant, update_user_last_login,
    create_cluster, get_cluster, list_clusters, delete_cluster,
    get_metric_history, write_audit, get_audit_logs,
    save_diagnostic_report, get_diagnostic_report, list_diagnostic_reports, get_latest_remedies,
)
from backend.mt_cluster_manager import (
    refresh_cluster, get_cached, get_cache_age_seconds, background_refresh_loop,
    get_namespaces_from_cache, run_namespace_diagnostic, _filter_snapshot_by_namespace,
)
from backend.database import init_db  # original DB for incidents/analysis tables

import os

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(name)s] %(levelname)s: %(message)s")
logger = logging.getLogger("cluster_insight.mt_api")

# ---------- Lifespan ----------

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("ClusterInsight Multi-Tenant starting...")
    init_db()
    init_mt_db()
    # Seed a demo tenant + cluster on first run
    _seed_demo_data()
    # Start background refresh
    task = asyncio.create_task(background_refresh_loop(interval_seconds=30))
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
    logger.info("ClusterInsight shut down.")


def _seed_demo_data():
    """Create a demo tenant with a demo cluster if none exist."""
    existing = get_tenant_by_slug("demo")
    if existing:
        return
    tenant = create_tenant(slug="demo", name="Demo Organization", admin_email="demo@example.com")
    user = create_user(
        tenant_id=tenant["id"], email="demo@example.com",
        password="demo123", full_name="Demo Admin", role="org-admin",
    )
    create_cluster(
        tenant_id=tenant["id"],
        name="Demo GPU Cluster",
        is_demo=True,
        namespace_scope="all",
    )
    logger.info("Seeded demo tenant: demo@example.com / demo123")


# ---------- App ----------

app = FastAPI(
    title="ClusterInsight Multi-Tenant",
    description="AI-Powered Multi-Tenant Kubernetes Monitoring",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

bearer_scheme = HTTPBearer(auto_error=False)


# ---------- Auth Helpers ----------

def _get_current_user(credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme)) -> dict:
    if not credentials:
        raise HTTPException(status_code=401, detail="Not authenticated")
    try:
        payload = decode_token(credentials.credentials)
        user_id = payload.get("sub")
        if not user_id:
            raise HTTPException(status_code=401, detail="Invalid token")
        user = get_user_by_id(user_id)
        if not user or not user["is_active"]:
            raise HTTPException(status_code=401, detail="User not found or inactive")
        return user
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")


def _require_role(*roles):
    def dep(user: dict = Depends(_get_current_user)):
        if user["role"] not in roles:
            raise HTTPException(status_code=403, detail=f"Requires role: {roles}")
        return user
    return dep


def _require_tenant_access(tenant_id: str, user: dict):
    """Ensure user belongs to the tenant (or is super-admin)."""
    if user["role"] == "super-admin":
        return
    if user["tenant_id"] != tenant_id:
        raise HTTPException(status_code=403, detail="Access denied to this tenant")


def _require_cluster_access(cluster_id: str, user: dict):
    """Ensure cluster belongs to user's tenant."""
    tenant_id = user["tenant_id"]
    if user["role"] == "super-admin":
        # Super-admin: find tenant from cluster
        from backend.mt_database import SessionLocal
        from backend.mt_models import ClusterCredential
        db = SessionLocal()
        c = db.query(ClusterCredential).filter(ClusterCredential.id == cluster_id).first()
        db.close()
        if not c:
            raise HTTPException(status_code=404, detail="Cluster not found")
        return c.tenant_id
    cluster = get_cluster(cluster_id, tenant_id)
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    return tenant_id


# ---------- Pydantic Request Models ----------

class TenantCreate(BaseModel):
    slug: str
    name: str
    admin_email: str = ""
    logo_url: str = ""


class UserCreate(BaseModel):
    email: str
    password: str
    full_name: str = ""
    role: str = "viewer"
    tenant_id: Optional[str] = None


class LoginRequest(BaseModel):
    email: str
    password: str
    tenant_slug: Optional[str] = None  # Optional: scope login to a tenant


class ClusterCreate(BaseModel):
    name: str
    api_server_url: str = ""
    bearer_token: str = ""
    kubeconfig_yaml: str = ""
    namespace_scope: str = "all"
    is_demo: bool = False


# ============================================================
# AUTH ROUTES
# ============================================================

@app.post("/api/auth/login")
async def login(req: LoginRequest, request: Request):
    user = get_user_by_email(req.email)
    if not user:
        raise HTTPException(status_code=401, detail="Invalid credentials")

    hashed = get_user_hashed_password(req.email)
    if not verify_password(req.password, hashed):
        raise HTTPException(status_code=401, detail="Invalid credentials")

    if not user["is_active"]:
        raise HTTPException(status_code=403, detail="Account disabled")

    # If tenant_slug provided, verify user belongs to that tenant
    if req.tenant_slug:
        tenant = get_tenant_by_slug(req.tenant_slug)
        if not tenant:
            raise HTTPException(status_code=404, detail="Tenant not found")
        if not tenant["is_active"]:
            raise HTTPException(status_code=403, detail="Tenant disabled")
        if user["role"] != "super-admin" and user["tenant_id"] != tenant["id"]:
            raise HTTPException(status_code=403, detail="User does not belong to this tenant")

    update_user_last_login(user["id"])
    write_audit(
        tenant_id=user["tenant_id"], user_id=user["id"], user_email=user["email"],
        action="user.login", ip_address=request.client.host if request.client else "",
    )

    token = create_access_token({
        "sub": user["id"],
        "email": user["email"],
        "role": user["role"],
        "tenant_id": user["tenant_id"],
    })

    tenant_info = None
    if user["tenant_id"]:
        tenant_info = get_tenant_by_id(user["tenant_id"])

    return {
        "access_token": token,
        "token_type": "bearer",
        "user": user,
        "tenant": tenant_info,
    }


@app.get("/api/auth/me")
async def me(user: dict = Depends(_get_current_user)):
    tenant = get_tenant_by_id(user["tenant_id"]) if user["tenant_id"] else None
    return {"user": user, "tenant": tenant}


# ============================================================
# TENANT ROUTES (super-admin only)
# ============================================================

@app.post("/api/admin/tenants")
async def admin_create_tenant(
    req: TenantCreate,
    request: Request,
    user: dict = Depends(_require_role("super-admin")),
):
    existing = get_tenant_by_slug(req.slug)
    if existing:
        raise HTTPException(status_code=409, detail="Tenant slug already exists")
    tenant = create_tenant(req.slug, req.name, req.admin_email, req.logo_url)
    write_audit(
        tenant_id=None, user_id=user["id"], user_email=user["email"],
        action="tenant.create", resource_type="tenant", resource_id=tenant["id"],
        detail=f"Created tenant: {req.slug}",
        ip_address=request.client.host if request.client else "",
    )
    return tenant


@app.get("/api/admin/tenants")
async def admin_list_tenants(user: dict = Depends(_require_role("super-admin"))):
    return list_tenants()


@app.post("/api/admin/tenants/{tenant_id}/enable")
async def admin_enable_tenant(tenant_id: str, user: dict = Depends(_require_role("super-admin"))):
    set_tenant_active(tenant_id, True)
    write_audit(None, user["id"], user["email"], "tenant.enable", "tenant", tenant_id)
    return {"status": "enabled"}


@app.post("/api/admin/tenants/{tenant_id}/disable")
async def admin_disable_tenant(tenant_id: str, user: dict = Depends(_require_role("super-admin"))):
    set_tenant_active(tenant_id, False)
    write_audit(None, user["id"], user["email"], "tenant.disable", "tenant", tenant_id)
    return {"status": "disabled"}


@app.get("/api/admin/audit-logs")
async def admin_audit_logs(
    tenant_id: Optional[str] = None,
    limit: int = 100,
    user: dict = Depends(_require_role("super-admin")),
):
    return get_audit_logs(tenant_id=tenant_id, limit=limit)


@app.post("/api/admin/users")
async def admin_create_user(
    req: UserCreate,
    request: Request,
    user: dict = Depends(_require_role("super-admin")),
):
    existing = get_user_by_email(req.email)
    if existing:
        raise HTTPException(status_code=409, detail="Email already registered")
    new_user = create_user(req.tenant_id, req.email, req.password, req.full_name, req.role)
    write_audit(
        None, user["id"], user["email"], "user.create", "user", new_user["id"],
        detail=f"Created user {req.email} role={req.role}",
        ip_address=request.client.host if request.client else "",
    )
    return new_user


# ============================================================
# TENANT SELF-SERVICE ROUTES
# ============================================================

@app.post("/api/tenants/register")
async def register_tenant(req: TenantCreate, request: Request):
    """Public endpoint: any org can self-register."""
    existing = get_tenant_by_slug(req.slug)
    if existing:
        raise HTTPException(status_code=409, detail="Org slug already taken")
    tenant = create_tenant(req.slug, req.name, req.admin_email, req.logo_url)
    # Auto-create org-admin user
    if req.admin_email:
        import secrets
        temp_password = secrets.token_urlsafe(12)
        admin_user = create_user(
            tenant_id=tenant["id"], email=req.admin_email,
            password=temp_password, full_name="Org Admin", role="org-admin",
        )
        write_audit(
            tenant["id"], admin_user["id"], req.admin_email,
            "tenant.register", "tenant", tenant["id"],
            ip_address=request.client.host if request.client else "",
        )
        return {"tenant": tenant, "admin_user": admin_user, "temp_password": temp_password}
    return {"tenant": tenant}


@app.post("/api/tenants/{tenant_id}/users")
async def invite_user(
    tenant_id: str,
    req: UserCreate,
    request: Request,
    user: dict = Depends(_require_role("org-admin", "super-admin")),
):
    _require_tenant_access(tenant_id, user)
    existing = get_user_by_email(req.email)
    if existing:
        raise HTTPException(status_code=409, detail="Email already registered")
    new_user = create_user(tenant_id, req.email, req.password, req.full_name, req.role)
    write_audit(
        tenant_id, user["id"], user["email"], "user.invite", "user", new_user["id"],
        detail=f"Invited {req.email} as {req.role}",
        ip_address=request.client.host if request.client else "",
    )
    return new_user


@app.get("/api/tenants/{tenant_id}/users")
async def list_tenant_users(
    tenant_id: str,
    user: dict = Depends(_require_role("org-admin", "super-admin")),
):
    _require_tenant_access(tenant_id, user)
    return list_users_for_tenant(tenant_id)


# ============================================================
# CLUSTER ROUTES (tenant-scoped)
# ============================================================

@app.post("/api/clusters")
async def add_cluster(
    req: ClusterCreate,
    request: Request,
    user: dict = Depends(_get_current_user),
):
    if user["role"] not in ("org-admin", "super-admin", "editor"):
        raise HTTPException(status_code=403, detail="Insufficient permissions")

    tenant_id = user["tenant_id"]
    if not tenant_id and user["role"] != "super-admin":
        raise HTTPException(status_code=400, detail="No tenant associated with user")

    bearer_enc = encrypt_credential(req.bearer_token) if req.bearer_token else ""
    kubeconfig_enc = encrypt_credential(req.kubeconfig_yaml) if req.kubeconfig_yaml else ""

    cluster = create_cluster(
        tenant_id=tenant_id,
        name=req.name,
        api_server_url=req.api_server_url,
        bearer_token_enc=bearer_enc,
        kubeconfig_enc=kubeconfig_enc,
        namespace_scope=req.namespace_scope,
        is_demo=req.is_demo,
    )

    write_audit(
        tenant_id, user["id"], user["email"], "cluster.create",
        "cluster", cluster["id"], detail=f"Added cluster: {req.name}",
        ip_address=request.client.host if request.client else "",
    )

    # Trigger initial refresh in background
    asyncio.create_task(refresh_cluster(cluster["id"], tenant_id))

    return cluster


@app.get("/api/clusters")
async def list_my_clusters(user: dict = Depends(_get_current_user)):
    tenant_id = user["tenant_id"]
    if not tenant_id:
        return []
    clusters = list_clusters(tenant_id)
    # Enrich with cache status
    for c in clusters:
        age = get_cache_age_seconds(c["id"])
        c["cache_age_seconds"] = age
        c["has_data"] = age is not None
    return clusters


@app.delete("/api/clusters/{cluster_id}")
async def remove_cluster(
    cluster_id: str,
    request: Request,
    user: dict = Depends(_require_role("org-admin", "super-admin")),
):
    tenant_id = _require_cluster_access(cluster_id, user)
    delete_cluster(cluster_id, tenant_id)
    write_audit(
        tenant_id, user["id"], user["email"], "cluster.delete",
        "cluster", cluster_id,
        ip_address=request.client.host if request.client else "",
    )
    return {"status": "deleted"}


@app.post("/api/clusters/{cluster_id}/refresh")
async def trigger_cluster_refresh(
    cluster_id: str,
    user: dict = Depends(_get_current_user),
):
    tenant_id = _require_cluster_access(cluster_id, user)
    snapshot, analysis = await refresh_cluster(cluster_id, tenant_id)
    if not snapshot:
        raise HTTPException(status_code=500, detail="Refresh failed")
    return {
        "status": "refreshed",
        "health": analysis.overall_health if analysis else "unknown",
        "incidents": len(analysis.incidents) if analysis else 0,
    }


# ============================================================
# CLUSTER DASHBOARD ROUTES
# ============================================================

@app.get("/api/clusters/{cluster_id}/dashboard")
async def cluster_dashboard(
    cluster_id: str,
    user: dict = Depends(_get_current_user),
):
    tenant_id = _require_cluster_access(cluster_id, user)
    snapshot, analysis = get_cached(cluster_id)

    if not snapshot or not analysis:
        # Trigger sync refresh
        snapshot, analysis = await refresh_cluster(cluster_id, tenant_id)
        if not snapshot:
            raise HTTPException(status_code=503, detail="Cluster data not available")

    cluster_info = get_cluster(cluster_id, tenant_id)

    return {
        "cluster": cluster_info,
        "health": analysis.overall_health,
        "summary": analysis.summary,
        "recommendations": analysis.recommendations,
        "stats": {
            "total_nodes": len(snapshot.nodes),
            "healthy_nodes": sum(1 for n in snapshot.nodes if n.status == "Ready"),
            "total_pods": len(snapshot.pods),
            "running_pods": sum(1 for p in snapshot.pods if p.status == "Running"),
            "failing_pods": sum(1 for p in snapshot.pods if p.status not in ("Running", "Succeeded")),
            "open_incidents": len([i for i in analysis.incidents if i.status.value == "open"]),
            "total_deployments": len(snapshot.deployments),
            "degraded_deployments": sum(1 for d in snapshot.deployments if d.unavailable_replicas > 0),
        },
        "nodes": [n.model_dump() for n in snapshot.nodes],
        "pods": [p.model_dump() for p in snapshot.pods],
        "deployments": [d.model_dump() for d in snapshot.deployments],
        "pvcs": [p.model_dump() for p in snapshot.pvcs],
        "events": [e.model_dump() for e in snapshot.events if e.event_type == "Warning"],
        "incidents": [i.model_dump() for i in analysis.incidents],
        "last_updated": snapshot.timestamp.isoformat(),
    }


@app.get("/api/clusters/{cluster_id}/metrics/history")
async def cluster_metrics_history(
    cluster_id: str,
    limit: int = 60,
    user: dict = Depends(_get_current_user),
):
    tenant_id = _require_cluster_access(cluster_id, user)
    return get_metric_history(cluster_id, tenant_id, limit=limit)


@app.get("/api/clusters/{cluster_id}/pods")
async def cluster_pods(cluster_id: str, user: dict = Depends(_get_current_user)):
    tenant_id = _require_cluster_access(cluster_id, user)
    snapshot, _ = get_cached(cluster_id)
    if not snapshot:
        raise HTTPException(status_code=503, detail="No data")
    return [p.model_dump() for p in snapshot.pods]


@app.get("/api/clusters/{cluster_id}/nodes")
async def cluster_nodes(cluster_id: str, user: dict = Depends(_get_current_user)):
    tenant_id = _require_cluster_access(cluster_id, user)
    snapshot, _ = get_cached(cluster_id)
    if not snapshot:
        raise HTTPException(status_code=503, detail="No data")
    return [n.model_dump() for n in snapshot.nodes]


@app.get("/api/clusters/{cluster_id}/deployments")
async def cluster_deployments(cluster_id: str, user: dict = Depends(_get_current_user)):
    tenant_id = _require_cluster_access(cluster_id, user)
    snapshot, _ = get_cached(cluster_id)
    if not snapshot:
        raise HTTPException(status_code=503, detail="No data")
    return [d.model_dump() for d in snapshot.deployments]


@app.get("/api/clusters/{cluster_id}/incidents")
async def cluster_incidents(cluster_id: str, user: dict = Depends(_get_current_user)):
    tenant_id = _require_cluster_access(cluster_id, user)
    _, analysis = get_cached(cluster_id)
    if not analysis:
        raise HTTPException(status_code=503, detail="No data")
    return [i.model_dump() for i in analysis.incidents]


# ============================================================
# NAMESPACE MONITORING & DIAGNOSTICS
# ============================================================

@app.get("/api/clusters/{cluster_id}/namespaces")
async def list_cluster_namespaces(
    cluster_id: str,
    user: dict = Depends(_get_current_user),
):
    """List all namespaces detected in this cluster's cached snapshot."""
    _require_cluster_access(cluster_id, user)
    namespaces = get_namespaces_from_cache(cluster_id)
    if not namespaces:
        # Try a refresh first
        tenant_id = user["tenant_id"] or _require_cluster_access(cluster_id, user)
        await refresh_cluster(cluster_id, tenant_id)
        namespaces = get_namespaces_from_cache(cluster_id)
    return {"namespaces": namespaces}


@app.get("/api/clusters/{cluster_id}/namespaces/{namespace}/dashboard")
async def namespace_dashboard(
    cluster_id: str,
    namespace: str,
    user: dict = Depends(_get_current_user),
):
    """Get a namespace-scoped view of resources and health."""
    tenant_id = _require_cluster_access(cluster_id, user)
    snapshot, analysis = get_cached(cluster_id)

    if not snapshot:
        snapshot, analysis = await refresh_cluster(cluster_id, tenant_id)
        if not snapshot:
            raise HTTPException(status_code=503, detail="Cluster data not available")

    ns_snapshot = _filter_snapshot_by_namespace(snapshot, namespace)

    # Filter incidents to namespace
    ns_incidents = []
    if analysis:
        ns_incidents = [i for i in analysis.incidents if i.namespace == namespace]

    return {
        "namespace": namespace,
        "cluster_id": cluster_id,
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


@app.post("/api/clusters/{cluster_id}/namespaces/{namespace}/diagnose")
async def run_diagnostic(
    cluster_id: str,
    namespace: str,
    request: Request,
    user: dict = Depends(_get_current_user),
):
    """Run an on-demand diagnostic for a specific namespace.
    Collects resource health, performs RCA, and returns recommended fixes."""
    tenant_id = _require_cluster_access(cluster_id, user)

    report = await run_namespace_diagnostic(
        cluster_id=cluster_id,
        tenant_id=tenant_id,
        namespace=namespace,
        triggered_by=user["id"],
    )

    if not report:
        raise HTTPException(status_code=500, detail="Diagnostic failed")

    write_audit(
        tenant_id, user["id"], user["email"], "diagnostic.run",
        "namespace", namespace,
        detail=f"Ran diagnostic on namespace '{namespace}' — health: {report['overall_health']}",
        ip_address=request.client.host if request.client else "",
    )

    return report


@app.get("/api/clusters/{cluster_id}/namespaces/{namespace}/diagnostics")
async def list_namespace_diagnostics(
    cluster_id: str,
    namespace: str,
    limit: int = 20,
    user: dict = Depends(_get_current_user),
):
    """List past diagnostic reports for a namespace."""
    _require_cluster_access(cluster_id, user)
    return list_diagnostic_reports(
        cluster_id=cluster_id, namespace=namespace, limit=limit,
    )


@app.get("/api/diagnostics/{report_id}")
async def get_single_diagnostic(
    report_id: str,
    user: dict = Depends(_get_current_user),
):
    """Retrieve a specific diagnostic report by ID."""
    report = get_diagnostic_report(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    _require_cluster_access(report["cluster_id"], user)
    return report


# ============================================================
# REMEDIES API (for external AI agents)
# ============================================================

@app.get("/api/remedies")
async def get_remedies(
    cluster_id: Optional[str] = None,
    tenant_id: Optional[str] = None,
    namespace: Optional[str] = None,
    limit: int = 20,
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
    results = get_latest_remedies(
        cluster_id=cluster_id,
        tenant_id=tenant_id,
        namespace=namespace,
        limit=limit,
    )
    return {
        "remedies": results,
        "total": sum(len(r["remedies"]) for r in results),
        "schema_version": "1.0",
        "description": "ClusterInsight namespace diagnostic remedies for AI agent consumption",
    }


@app.get("/api/remedies/{report_id}")
async def get_remedies_for_report(report_id: str):
    """Get remedies from a specific diagnostic report.
    Designed for consumption by other AI agents."""
    report = get_diagnostic_report(report_id)
    if not report:
        raise HTTPException(status_code=404, detail="Report not found")
    return {
        "report_id": report["id"],
        "cluster_id": report["cluster_id"],
        "namespace": report["namespace"],
        "overall_health": report["overall_health"],
        "created_at": report["created_at"],
        "remedies": report["remedies"],
        "recommendations": report["recommendations"],
        "schema_version": "1.0",
    }


# ============================================================
# MULTI-CLUSTER OVERVIEW
# ============================================================

@app.get("/api/overview")
async def tenant_overview(user: dict = Depends(_get_current_user)):
    """Summary card for every cluster the tenant owns."""
    tenant_id = user["tenant_id"]
    if not tenant_id:
        return []

    clusters = list_clusters(tenant_id)
    result = []
    for c in clusters:
        snapshot, analysis = get_cached(c["id"])
        card = {
            "cluster_id": c["id"],
            "cluster_name": c["name"],
            "health": c["health_status"],
            "is_demo": c["is_demo"],
            "last_synced": c["last_synced_at"],
            "has_data": snapshot is not None,
        }
        if snapshot and analysis:
            card.update({
                "health": analysis.overall_health,
                "total_nodes": len(snapshot.nodes),
                "running_pods": sum(1 for p in snapshot.pods if p.status == "Running"),
                "total_pods": len(snapshot.pods),
                "open_incidents": len([i for i in analysis.incidents if i.status.value == "open"]),
                "critical_incidents": len([i for i in analysis.incidents if i.severity.value == "critical"]),
            })
        result.append(card)
    return result


# ============================================================
# HEALTH
# ============================================================

@app.get("/api/health")
def health():
    return {"status": "ok", "version": "2.0.0", "timestamp": datetime.utcnow().isoformat()}


# ============================================================
# SERVE FRONTEND
# ============================================================

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(__file__)), "frontend", "dist")

if os.path.isdir(FRONTEND_DIR):
    app.mount("/assets", StaticFiles(directory=os.path.join(FRONTEND_DIR, "assets")), name="assets")

    @app.get("/{full_path:path}")
    async def serve_frontend(full_path: str):
        file_path = os.path.join(FRONTEND_DIR, full_path)
        if os.path.isfile(file_path):
            return FileResponse(file_path)
        return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))
