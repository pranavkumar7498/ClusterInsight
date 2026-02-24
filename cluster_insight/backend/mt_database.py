"""
Multi-tenant database: session factory, init, CRUD helpers.
"""

import json
import uuid
from datetime import datetime
from typing import List, Optional

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.mt_models import Base, Tenant, User, ClusterCredential, MetricHistory, AuditLog, DiagnosticReport
from backend.mt_auth import hash_password

DB_URL = "sqlite:///./cluster_insight.db"
engine = create_engine(DB_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)


def init_mt_db():
    Base.metadata.create_all(bind=engine)
    _seed_superadmin()


def _seed_superadmin():
    db = SessionLocal()
    try:
        existing = db.query(User).filter(User.role == "super-admin").first()
        if not existing:
            admin = User(
                id=str(uuid.uuid4()),
                tenant_id=None,
                email="admin@clusterinsight.io",
                hashed_password=hash_password("admin123"),
                full_name="Super Admin",
                role="super-admin",
                is_active=True,
            )
            db.add(admin)
            db.commit()
    finally:
        db.close()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------- Tenant CRUD ----------

def create_tenant(slug: str, name: str, admin_email: str = "", logo_url: str = "") -> dict:
    db = SessionLocal()
    try:
        t = Tenant(
            id=str(uuid.uuid4()),
            slug=slug.lower().strip(),
            name=name,
            admin_email=admin_email,
            logo_url=logo_url,
        )
        db.add(t)
        db.commit()
        db.refresh(t)
        return _tenant_dict(t)
    finally:
        db.close()


def get_tenant_by_slug(slug: str) -> Optional[dict]:
    db = SessionLocal()
    try:
        t = db.query(Tenant).filter(Tenant.slug == slug.lower()).first()
        return _tenant_dict(t) if t else None
    finally:
        db.close()


def get_tenant_by_id(tenant_id: str) -> Optional[dict]:
    db = SessionLocal()
    try:
        t = db.query(Tenant).filter(Tenant.id == tenant_id).first()
        return _tenant_dict(t) if t else None
    finally:
        db.close()


def list_tenants() -> List[dict]:
    db = SessionLocal()
    try:
        tenants = db.query(Tenant).order_by(Tenant.created_at.desc()).all()
        result = []
        for t in tenants:
            d = _tenant_dict(t)
            d["cluster_count"] = db.query(ClusterCredential).filter(
                ClusterCredential.tenant_id == t.id
            ).count()
            d["user_count"] = db.query(User).filter(User.tenant_id == t.id).count()
            result.append(d)
        return result
    finally:
        db.close()


def set_tenant_active(tenant_id: str, is_active: bool):
    db = SessionLocal()
    try:
        t = db.query(Tenant).filter(Tenant.id == tenant_id).first()
        if t:
            t.is_active = is_active
            db.commit()
    finally:
        db.close()


def _tenant_dict(t: Tenant) -> dict:
    return {
        "id": t.id, "slug": t.slug, "name": t.name,
        "logo_url": t.logo_url, "admin_email": t.admin_email,
        "is_active": t.is_active,
        "created_at": t.created_at.isoformat() if t.created_at else None,
        "last_active_at": t.last_active_at.isoformat() if t.last_active_at else None,
    }


# ---------- User CRUD ----------

def create_user(tenant_id: Optional[str], email: str, password: str,
                full_name: str = "", role: str = "viewer") -> dict:
    db = SessionLocal()
    try:
        u = User(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            email=email.lower().strip(),
            hashed_password=hash_password(password),
            full_name=full_name,
            role=role,
        )
        db.add(u)
        db.commit()
        db.refresh(u)
        return _user_dict(u)
    finally:
        db.close()


def get_user_by_email(email: str) -> Optional[dict]:
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.email == email.lower().strip()).first()
        return _user_dict(u) if u else None
    finally:
        db.close()


def get_user_by_id(user_id: str) -> Optional[dict]:
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.id == user_id).first()
        return _user_dict(u) if u else None
    finally:
        db.close()


def get_user_hashed_password(email: str) -> Optional[str]:
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.email == email.lower().strip()).first()
        return u.hashed_password if u else None
    finally:
        db.close()


def list_users_for_tenant(tenant_id: str) -> List[dict]:
    db = SessionLocal()
    try:
        users = db.query(User).filter(User.tenant_id == tenant_id).all()
        return [_user_dict(u) for u in users]
    finally:
        db.close()


def update_user_last_login(user_id: str):
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.id == user_id).first()
        if u:
            u.last_login_at = datetime.utcnow()
            db.commit()
    finally:
        db.close()


def _user_dict(u: User) -> dict:
    return {
        "id": u.id, "tenant_id": u.tenant_id, "email": u.email,
        "full_name": u.full_name, "role": u.role, "is_active": u.is_active,
        "created_at": u.created_at.isoformat() if u.created_at else None,
        "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None,
    }


# ---------- Cluster CRUD ----------

def create_cluster(tenant_id: str, name: str, api_server_url: str = "",
                   bearer_token_enc: str = "", kubeconfig_enc: str = "",
                   namespace_scope: str = "all", is_demo: bool = False) -> dict:
    db = SessionLocal()
    try:
        c = ClusterCredential(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            name=name,
            api_server_url=api_server_url,
            bearer_token_enc=bearer_token_enc,
            kubeconfig_enc=kubeconfig_enc,
            namespace_scope=namespace_scope,
            is_demo=is_demo,
        )
        db.add(c)
        db.commit()
        db.refresh(c)
        return _cluster_dict(c)
    finally:
        db.close()


def get_cluster(cluster_id: str, tenant_id: str) -> Optional[dict]:
    db = SessionLocal()
    try:
        c = db.query(ClusterCredential).filter(
            ClusterCredential.id == cluster_id,
            ClusterCredential.tenant_id == tenant_id,
        ).first()
        return _cluster_dict(c) if c else None
    finally:
        db.close()


def get_cluster_raw(cluster_id: str, tenant_id: str) -> Optional[ClusterCredential]:
    """Return ORM object (includes encrypted credentials)."""
    db = SessionLocal()
    try:
        return db.query(ClusterCredential).filter(
            ClusterCredential.id == cluster_id,
            ClusterCredential.tenant_id == tenant_id,
        ).first()
    finally:
        db.close()


def list_clusters(tenant_id: str) -> List[dict]:
    db = SessionLocal()
    try:
        clusters = db.query(ClusterCredential).filter(
            ClusterCredential.tenant_id == tenant_id,
            ClusterCredential.is_active == True,
        ).order_by(ClusterCredential.created_at.asc()).all()
        return [_cluster_dict(c) for c in clusters]
    finally:
        db.close()


def delete_cluster(cluster_id: str, tenant_id: str):
    db = SessionLocal()
    try:
        c = db.query(ClusterCredential).filter(
            ClusterCredential.id == cluster_id,
            ClusterCredential.tenant_id == tenant_id,
        ).first()
        if c:
            c.is_active = False
            db.commit()
    finally:
        db.close()


def update_cluster_health(cluster_id: str, health: str):
    db = SessionLocal()
    try:
        c = db.query(ClusterCredential).filter(ClusterCredential.id == cluster_id).first()
        if c:
            c.health_status = health
            c.last_synced_at = datetime.utcnow()
            db.commit()
    finally:
        db.close()


def _cluster_dict(c: ClusterCredential) -> dict:
    return {
        "id": c.id, "tenant_id": c.tenant_id, "name": c.name,
        "api_server_url": c.api_server_url,
        "namespace_scope": c.namespace_scope,
        "is_demo": c.is_demo, "is_active": c.is_active,
        "health_status": c.health_status,
        "created_at": c.created_at.isoformat() if c.created_at else None,
        "last_synced_at": c.last_synced_at.isoformat() if c.last_synced_at else None,
    }


# ---------- Metric History ----------

def save_metric_snapshot(cluster_id: str, tenant_id: str, data: dict):
    db = SessionLocal()
    try:
        m = MetricHistory(
            id=str(uuid.uuid4()),
            cluster_id=cluster_id,
            tenant_id=tenant_id,
            recorded_at=datetime.utcnow(),
            total_nodes=data.get("total_nodes", 0),
            healthy_nodes=data.get("healthy_nodes", 0),
            total_pods=data.get("total_pods", 0),
            running_pods=data.get("running_pods", 0),
            failing_pods=data.get("failing_pods", 0),
            open_incidents=data.get("open_incidents", 0),
            health_status=data.get("health_status", "unknown"),
            node_metrics_json=json.dumps(data.get("node_metrics", [])),
        )
        db.add(m)
        db.commit()
    finally:
        db.close()


def get_metric_history(cluster_id: str, tenant_id: str, limit: int = 60) -> List[dict]:
    db = SessionLocal()
    try:
        rows = db.query(MetricHistory).filter(
            MetricHistory.cluster_id == cluster_id,
            MetricHistory.tenant_id == tenant_id,
        ).order_by(MetricHistory.recorded_at.desc()).limit(limit).all()
        result = []
        for r in rows:
            result.append({
                "recorded_at": r.recorded_at.isoformat(),
                "total_nodes": r.total_nodes,
                "healthy_nodes": r.healthy_nodes,
                "total_pods": r.total_pods,
                "running_pods": r.running_pods,
                "failing_pods": r.failing_pods,
                "open_incidents": r.open_incidents,
                "health_status": r.health_status,
                "node_metrics": json.loads(r.node_metrics_json) if r.node_metrics_json else [],
            })
        return list(reversed(result))
    finally:
        db.close()


# ---------- Audit Log ----------

def write_audit(tenant_id: Optional[str], user_id: Optional[str], user_email: str,
                action: str, resource_type: str = "", resource_id: str = "",
                detail: str = "", ip_address: str = ""):
    db = SessionLocal()
    try:
        log = AuditLog(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            user_id=user_id,
            user_email=user_email,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            detail=detail,
            ip_address=ip_address,
        )
        db.add(log)
        db.commit()
    finally:
        db.close()


# ---------- Diagnostic Reports ----------

def save_diagnostic_report(
    cluster_id: str, tenant_id: str, namespace: str, triggered_by: str,
    overall_health: str, summary: str, incidents: list, remedies: list,
    recommendations: list, resource_snapshot: dict,
) -> dict:
    db = SessionLocal()
    try:
        report = DiagnosticReport(
            id=str(uuid.uuid4()),
            cluster_id=cluster_id,
            tenant_id=tenant_id,
            namespace=namespace,
            triggered_by=triggered_by,
            overall_health=overall_health,
            summary=summary,
            incidents_json=json.dumps(incidents, default=str),
            remedies_json=json.dumps(remedies, default=str),
            recommendations_json=json.dumps(recommendations, default=str),
            resource_snapshot_json=json.dumps(resource_snapshot, default=str),
        )
        db.add(report)
        db.commit()
        db.refresh(report)
        return _diagnostic_dict(report)
    finally:
        db.close()


def get_diagnostic_report(report_id: str) -> Optional[dict]:
    db = SessionLocal()
    try:
        r = db.query(DiagnosticReport).filter(DiagnosticReport.id == report_id).first()
        return _diagnostic_dict(r) if r else None
    finally:
        db.close()


def list_diagnostic_reports(
    cluster_id: Optional[str] = None, tenant_id: Optional[str] = None,
    namespace: Optional[str] = None, limit: int = 50,
) -> List[dict]:
    db = SessionLocal()
    try:
        q = db.query(DiagnosticReport)
        if cluster_id:
            q = q.filter(DiagnosticReport.cluster_id == cluster_id)
        if tenant_id:
            q = q.filter(DiagnosticReport.tenant_id == tenant_id)
        if namespace:
            q = q.filter(DiagnosticReport.namespace == namespace)
        rows = q.order_by(DiagnosticReport.created_at.desc()).limit(limit).all()
        return [_diagnostic_dict(r) for r in rows]
    finally:
        db.close()


def get_latest_remedies(
    cluster_id: Optional[str] = None, tenant_id: Optional[str] = None,
    namespace: Optional[str] = None, limit: int = 20,
) -> List[dict]:
    """Return remedies from recent diagnostics, structured for AI agent consumption."""
    db = SessionLocal()
    try:
        q = db.query(DiagnosticReport)
        if cluster_id:
            q = q.filter(DiagnosticReport.cluster_id == cluster_id)
        if tenant_id:
            q = q.filter(DiagnosticReport.tenant_id == tenant_id)
        if namespace:
            q = q.filter(DiagnosticReport.namespace == namespace)
        rows = q.order_by(DiagnosticReport.created_at.desc()).limit(limit).all()
        results = []
        for r in rows:
            remedies = json.loads(r.remedies_json) if r.remedies_json else []
            if remedies:
                results.append({
                    "report_id": r.id,
                    "cluster_id": r.cluster_id,
                    "tenant_id": r.tenant_id,
                    "namespace": r.namespace,
                    "overall_health": r.overall_health,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "remedies": remedies,
                })
        return results
    finally:
        db.close()


def _diagnostic_dict(r: DiagnosticReport) -> dict:
    return {
        "id": r.id,
        "cluster_id": r.cluster_id,
        "tenant_id": r.tenant_id,
        "namespace": r.namespace,
        "triggered_by": r.triggered_by,
        "overall_health": r.overall_health,
        "summary": r.summary,
        "incidents": json.loads(r.incidents_json) if r.incidents_json else [],
        "remedies": json.loads(r.remedies_json) if r.remedies_json else [],
        "recommendations": json.loads(r.recommendations_json) if r.recommendations_json else [],
        "resource_snapshot": json.loads(r.resource_snapshot_json) if r.resource_snapshot_json else {},
        "created_at": r.created_at.isoformat() if r.created_at else None,
    }


def get_audit_logs(tenant_id: Optional[str] = None, limit: int = 100) -> List[dict]:
    db = SessionLocal()
    try:
        q = db.query(AuditLog)
        if tenant_id:
            q = q.filter(AuditLog.tenant_id == tenant_id)
        rows = q.order_by(AuditLog.created_at.desc()).limit(limit).all()
        return [
            {
                "id": r.id, "tenant_id": r.tenant_id, "user_email": r.user_email,
                "action": r.action, "resource_type": r.resource_type,
                "resource_id": r.resource_id, "detail": r.detail,
                "ip_address": r.ip_address,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    finally:
        db.close()
