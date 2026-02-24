import json
import uuid
import hashlib
import secrets
from datetime import datetime, timedelta
from typing import List, Optional

from sqlalchemy import create_engine, Column, String, DateTime, Text, Integer, Boolean
from sqlalchemy.orm import sessionmaker, declarative_base

from backend.config import settings

Base = declarative_base()


class Tenant(Base):
    __tablename__ = "tenants"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String, nullable=False)          # Display name e.g. "Dell Technologies"
    slug = Column(String, unique=True, nullable=False)  # URL-safe e.g. "dell"
    created_at = Column(DateTime, default=datetime.utcnow)


class TenantUser(Base):
    __tablename__ = "tenant_users"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id = Column(String, nullable=False)
    email = Column(String, nullable=False)
    display_name = Column(String, default="")
    password_hash = Column(String, nullable=False)
    role = Column(String, default="admin")         # admin | viewer
    created_at = Column(DateTime, default=datetime.utcnow)


class SessionToken(Base):
    __tablename__ = "session_tokens"

    token = Column(String, primary_key=True)
    user_id = Column(String, nullable=False)
    tenant_id = Column(String, nullable=False)
    email = Column(String, nullable=False)
    role = Column(String, default="admin")
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=False)


class IncidentRecord(Base):
    __tablename__ = "incidents"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(String, nullable=False)
    severity = Column(String, default="warning")
    status = Column(String, default="open")
    resource_kind = Column(String, default="")
    resource_name = Column(String, default="")
    namespace = Column(String, default="")
    description = Column(Text, default="")
    ai_summary = Column(Text, default="")
    ai_root_cause = Column(Text, default="")
    ai_recommendation = Column(Text, default="")
    detected_at = Column(DateTime, default=datetime.utcnow)
    resolved_at = Column(DateTime, nullable=True)
    raw_context = Column(Text, default="{}")


class AnalysisRecord(Base):
    __tablename__ = "analyses"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    timestamp = Column(DateTime, default=datetime.utcnow)
    overall_health = Column(String, default="healthy")
    summary = Column(Text, default="")
    recommendations = Column(Text, default="[]")
    raw_prompt = Column(Text, default="")
    raw_response = Column(Text, default="")


class DiagnosticReportRecord(Base):
    __tablename__ = "diagnostic_reports"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    namespace = Column(String, nullable=False)
    triggered_by = Column(String, default="")
    overall_health = Column(String, default="unknown")
    summary = Column(Text, default="")
    incidents_json = Column(Text, default="[]")
    remedies_json = Column(Text, default="[]")
    recommendations_json = Column(Text, default="[]")
    resource_snapshot_json = Column(Text, default="{}")
    created_at = Column(DateTime, default=datetime.utcnow)


class Cluster(Base):
    __tablename__ = "clusters"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    tenant_id = Column(String, nullable=False)
    name = Column(String, default="")                            # user-given cluster name
    connection_type = Column(String, default="token")            # "token" or "kubeconfig"
    api_server = Column(String, default="")                     # e.g. https://10.0.0.1:6443
    bearer_token = Column(Text, default="")
    kubeconfig_data = Column(Text, default="")                  # raw kubeconfig YAML
    skip_tls_verify = Column(Boolean, default=True)
    watch_all_namespaces = Column(Boolean, default=True)
    namespace_filter = Column(String, default="")               # comma-separated namespaces to watch
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    updated_at = Column(DateTime, default=datetime.utcnow)


class AlertRecord(Base):
    __tablename__ = "alerts"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    incident_id = Column(String, nullable=False)
    channel = Column(String, default="webhook")
    sent_at = Column(DateTime, default=datetime.utcnow)
    status = Column(String, default="sent")
    response_code = Column(Integer, nullable=True)


# Use synchronous SQLite for simplicity
DB_URL = settings.DATABASE_URL.replace("sqlite+aiosqlite", "sqlite")
engine = create_engine(DB_URL, connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine)


def init_db():
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------- CRUD helpers ----------

def save_incident(incident_data: dict) -> str:
    db = SessionLocal()
    try:
        record = IncidentRecord(
            id=incident_data.get("id", str(uuid.uuid4())),
            title=incident_data.get("title", ""),
            severity=incident_data.get("severity", "warning"),
            status=incident_data.get("status", "open"),
            resource_kind=incident_data.get("resource_kind", ""),
            resource_name=incident_data.get("resource_name", ""),
            namespace=incident_data.get("namespace", ""),
            description=incident_data.get("description", ""),
            ai_summary=incident_data.get("ai_summary", ""),
            ai_root_cause=incident_data.get("ai_root_cause", ""),
            ai_recommendation=incident_data.get("ai_recommendation", ""),
            detected_at=incident_data.get("detected_at", datetime.utcnow()),
            raw_context=json.dumps(incident_data.get("raw_context", {})),
        )
        db.merge(record)
        db.commit()
        return record.id
    finally:
        db.close()


def get_incidents(status: Optional[str] = None, limit: int = 50) -> List[dict]:
    db = SessionLocal()
    try:
        query = db.query(IncidentRecord)
        if status:
            query = query.filter(IncidentRecord.status == status)
        records = query.order_by(IncidentRecord.detected_at.desc()).limit(limit).all()
        return [
            {
                "id": r.id,
                "title": r.title,
                "severity": r.severity,
                "status": r.status,
                "resource_kind": r.resource_kind,
                "resource_name": r.resource_name,
                "namespace": r.namespace,
                "description": r.description,
                "ai_summary": r.ai_summary,
                "ai_root_cause": r.ai_root_cause,
                "ai_recommendation": r.ai_recommendation,
                "detected_at": r.detected_at.isoformat() if r.detected_at else None,
                "resolved_at": r.resolved_at.isoformat() if r.resolved_at else None,
                "raw_context": json.loads(r.raw_context) if r.raw_context else {},
            }
            for r in records
        ]
    finally:
        db.close()


def update_incident_status(incident_id: str, status: str):
    db = SessionLocal()
    try:
        record = db.query(IncidentRecord).filter(IncidentRecord.id == incident_id).first()
        if record:
            record.status = status
            if status == "resolved":
                record.resolved_at = datetime.utcnow()
            db.commit()
    finally:
        db.close()


def save_analysis(analysis_data: dict) -> str:
    db = SessionLocal()
    try:
        record = AnalysisRecord(
            id=str(uuid.uuid4()),
            timestamp=analysis_data.get("timestamp", datetime.utcnow()),
            overall_health=analysis_data.get("overall_health", "healthy"),
            summary=analysis_data.get("summary", ""),
            recommendations=json.dumps(analysis_data.get("recommendations", [])),
            raw_prompt=analysis_data.get("raw_prompt", ""),
            raw_response=analysis_data.get("raw_response", ""),
        )
        db.add(record)
        db.commit()
        return record.id
    finally:
        db.close()


def get_latest_analysis() -> Optional[dict]:
    db = SessionLocal()
    try:
        record = db.query(AnalysisRecord).order_by(AnalysisRecord.timestamp.desc()).first()
        if not record:
            return None
        return {
            "id": record.id,
            "timestamp": record.timestamp.isoformat() if record.timestamp else None,
            "overall_health": record.overall_health,
            "summary": record.summary,
            "recommendations": json.loads(record.recommendations) if record.recommendations else [],
            "raw_prompt": record.raw_prompt,
            "raw_response": record.raw_response,
        }
    finally:
        db.close()


def save_diagnostic_report(
    namespace: str, triggered_by: str, overall_health: str, summary: str,
    incidents: list, remedies: list, recommendations: list, resource_snapshot: dict,
) -> dict:
    db = SessionLocal()
    try:
        record = DiagnosticReportRecord(
            id=str(uuid.uuid4()),
            namespace=namespace,
            triggered_by=triggered_by,
            overall_health=overall_health,
            summary=summary,
            incidents_json=json.dumps(incidents, default=str),
            remedies_json=json.dumps(remedies, default=str),
            recommendations_json=json.dumps(recommendations, default=str),
            resource_snapshot_json=json.dumps(resource_snapshot, default=str),
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return _diag_dict(record)
    finally:
        db.close()


def get_diagnostic_report(report_id: str) -> Optional[dict]:
    db = SessionLocal()
    try:
        r = db.query(DiagnosticReportRecord).filter(DiagnosticReportRecord.id == report_id).first()
        return _diag_dict(r) if r else None
    finally:
        db.close()


def list_diagnostic_reports(namespace: Optional[str] = None, limit: int = 50) -> list:
    db = SessionLocal()
    try:
        q = db.query(DiagnosticReportRecord)
        if namespace:
            q = q.filter(DiagnosticReportRecord.namespace == namespace)
        rows = q.order_by(DiagnosticReportRecord.created_at.desc()).limit(limit).all()
        return [_diag_dict(r) for r in rows]
    finally:
        db.close()


def get_latest_remedies(namespace: Optional[str] = None, limit: int = 20) -> list:
    """Return remedies from recent diagnostics, structured for AI agent consumption."""
    db = SessionLocal()
    try:
        q = db.query(DiagnosticReportRecord)
        if namespace:
            q = q.filter(DiagnosticReportRecord.namespace == namespace)
        rows = q.order_by(DiagnosticReportRecord.created_at.desc()).limit(limit).all()
        results = []
        for r in rows:
            remedies = json.loads(r.remedies_json) if r.remedies_json else []
            if remedies:
                results.append({
                    "report_id": r.id,
                    "namespace": r.namespace,
                    "overall_health": r.overall_health,
                    "created_at": r.created_at.isoformat() if r.created_at else None,
                    "remedies": remedies,
                })
        return results
    finally:
        db.close()


def _diag_dict(r: DiagnosticReportRecord) -> dict:
    return {
        "id": r.id,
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


# ---------- Tenant & User Auth ----------

def _hash_password(password: str) -> str:
    return hashlib.sha256(password.encode()).hexdigest()


def register_tenant(name: str, slug: str, admin_email: str, admin_password: str, admin_name: str = "") -> dict:
    """Create a new tenant org + its admin user. Returns dict with tenant + user info."""
    db = SessionLocal()
    try:
        existing = db.query(Tenant).filter(Tenant.slug == slug).first()
        if existing:
            raise ValueError(f"Organization '{slug}' already exists")
        existing_email = db.query(TenantUser).filter(TenantUser.email == admin_email).first()
        if existing_email:
            raise ValueError(f"Email '{admin_email}' is already registered")

        tenant = Tenant(id=str(uuid.uuid4()), name=name, slug=slug.lower())
        db.add(tenant)
        db.flush()

        user = TenantUser(
            id=str(uuid.uuid4()),
            tenant_id=tenant.id,
            email=admin_email,
            display_name=admin_name or admin_email.split("@")[0],
            password_hash=_hash_password(admin_password),
            role="admin",
        )
        db.add(user)
        db.commit()
        return {
            "tenant": {"id": tenant.id, "name": tenant.name, "slug": tenant.slug},
            "user": {"id": user.id, "email": user.email, "display_name": user.display_name, "role": user.role},
        }
    finally:
        db.close()


def verify_user(email: str, password: str) -> Optional[dict]:
    """Verify user credentials. Returns user+tenant dict or None."""
    db = SessionLocal()
    try:
        user = db.query(TenantUser).filter(TenantUser.email == email).first()
        if not user:
            return None
        if user.password_hash != _hash_password(password):
            return None
        tenant = db.query(Tenant).filter(Tenant.id == user.tenant_id).first()
        return {
            "id": user.id, "email": user.email,
            "display_name": user.display_name, "role": user.role,
            "tenant_id": user.tenant_id,
            "tenant_name": tenant.name if tenant else "",
            "tenant_slug": tenant.slug if tenant else "",
        }
    finally:
        db.close()


def create_session(user_id: str, tenant_id: str, email: str, role: str = "admin") -> str:
    """Create a session token valid for 24 hours."""
    db = SessionLocal()
    try:
        token = secrets.token_hex(32)
        session = SessionToken(
            token=token, user_id=user_id, tenant_id=tenant_id,
            email=email, role=role,
            created_at=datetime.utcnow(),
            expires_at=datetime.utcnow() + timedelta(hours=24),
        )
        db.add(session)
        db.commit()
        return token
    finally:
        db.close()


def validate_session(token: str) -> Optional[dict]:
    """Validate a session token. Returns user dict or None."""
    if not token:
        return None
    db = SessionLocal()
    try:
        session = db.query(SessionToken).filter(SessionToken.token == token).first()
        if not session:
            return None
        if session.expires_at < datetime.utcnow():
            db.delete(session)
            db.commit()
            return None
        return {
            "id": session.user_id, "tenant_id": session.tenant_id,
            "email": session.email, "role": session.role,
        }
    finally:
        db.close()


# ---------- Cluster CRUD (multi-cluster per tenant) ----------

def _cluster_dict(r) -> dict:
    return {
        "id": r.id, "tenant_id": r.tenant_id, "name": r.name,
        "connection_type": r.connection_type or "token",
        "api_server": r.api_server,
        "bearer_token": r.bearer_token,
        "kubeconfig_data": r.kubeconfig_data or "",
        "skip_tls_verify": r.skip_tls_verify,
        "watch_all_namespaces": r.watch_all_namespaces,
        "namespace_filter": r.namespace_filter or "",
        "is_active": r.is_active,
        "created_at": r.created_at.isoformat() if r.created_at else None,
        "updated_at": r.updated_at.isoformat() if r.updated_at else None,
    }


def _cluster_safe(d: dict) -> dict:
    """Return cluster dict with sensitive fields masked for API responses."""
    out = {**d}
    tok = out.pop("bearer_token", "")
    out["has_token"] = bool(tok)
    out["token_preview"] = (tok[:12] + "..." + tok[-6:]) if len(tok) > 20 else ("***" if tok else "")
    kc = out.pop("kubeconfig_data", "")
    out["has_kubeconfig"] = bool(kc)
    return out


def list_clusters(tenant_id: str) -> list:
    db = SessionLocal()
    try:
        rows = db.query(Cluster).filter(Cluster.tenant_id == tenant_id).order_by(Cluster.created_at.desc()).all()
        return [_cluster_safe(_cluster_dict(r)) for r in rows]
    finally:
        db.close()


def get_cluster(cluster_id: str, tenant_id: str) -> Optional[dict]:
    db = SessionLocal()
    try:
        r = db.query(Cluster).filter(Cluster.id == cluster_id, Cluster.tenant_id == tenant_id).first()
        return _cluster_dict(r) if r else None
    finally:
        db.close()


def add_cluster(tenant_id: str, name: str, api_server: str, connection_type: str = "token",
               bearer_token: str = "", kubeconfig_data: str = "",
               skip_tls_verify: bool = True, watch_all_namespaces: bool = True,
               namespace_filter: str = "") -> dict:
    db = SessionLocal()
    try:
        c = Cluster(
            id=str(uuid.uuid4()), tenant_id=tenant_id, name=name,
            connection_type=connection_type, api_server=api_server,
            bearer_token=bearer_token, kubeconfig_data=kubeconfig_data,
            skip_tls_verify=skip_tls_verify, watch_all_namespaces=watch_all_namespaces,
            namespace_filter=namespace_filter, is_active=True,
        )
        db.add(c)
        db.commit()
        return _cluster_safe(_cluster_dict(c))
    finally:
        db.close()


def update_cluster(cluster_id: str, tenant_id: str, **kwargs) -> Optional[dict]:
    db = SessionLocal()
    try:
        r = db.query(Cluster).filter(Cluster.id == cluster_id, Cluster.tenant_id == tenant_id).first()
        if not r:
            return None
        for k, v in kwargs.items():
            if v is not None and hasattr(r, k):
                setattr(r, k, v)
        r.updated_at = datetime.utcnow()
        db.commit()
        return _cluster_safe(_cluster_dict(r))
    finally:
        db.close()


def delete_cluster(cluster_id: str, tenant_id: str) -> bool:
    db = SessionLocal()
    try:
        r = db.query(Cluster).filter(Cluster.id == cluster_id, Cluster.tenant_id == tenant_id).first()
        if not r:
            return False
        db.delete(r)
        db.commit()
        return True
    finally:
        db.close()


def get_active_cluster(tenant_id: str = None) -> Optional[dict]:
    """Get the first active cluster (for the pipeline). If tenant_id given, scoped."""
    db = SessionLocal()
    try:
        q = db.query(Cluster).filter(Cluster.is_active == True)
        if tenant_id:
            q = q.filter(Cluster.tenant_id == tenant_id)
        r = q.order_by(Cluster.updated_at.desc()).first()
        return _cluster_dict(r) if r else None
    finally:
        db.close()


def list_all_active_clusters() -> list:
    """Return ALL active clusters across all tenants (for the background pipeline)."""
    db = SessionLocal()
    try:
        rows = db.query(Cluster).filter(Cluster.is_active == True).all()
        return [_cluster_dict(r) for r in rows]
    finally:
        db.close()


def seed_cluster_from_env():
    """On first run, seed a cluster from .env values if no clusters exist."""
    db = SessionLocal()
    try:
        existing = db.query(Cluster).first()
        if existing:
            return
        api_server = settings.K8S_API_SERVER
        bearer_token = settings.K8S_BEARER_TOKEN
        if not api_server or not bearer_token:
            return
        # Create a default tenant if none exists
        tenant = db.query(Tenant).first()
        if not tenant:
            tenant = Tenant(id=str(uuid.uuid4()), name="Default", slug="default")
            db.add(tenant)
            db.flush()
        c = Cluster(
            id=str(uuid.uuid4()), tenant_id=tenant.id, name="Default Cluster",
            connection_type="token", api_server=api_server, bearer_token=bearer_token,
            skip_tls_verify=getattr(settings, "K8S_SKIP_TLS_VERIFY", True),
            watch_all_namespaces=getattr(settings, "WATCH_ALL_NAMESPACES", True),
            is_active=True,
        )
        db.add(c)
        db.commit()
    finally:
        db.close()


def save_alert(alert_data: dict) -> str:
    db = SessionLocal()
    try:
        record = AlertRecord(
            id=str(uuid.uuid4()),
            incident_id=alert_data.get("incident_id", ""),
            channel=alert_data.get("channel", "webhook"),
            sent_at=datetime.utcnow(),
            status=alert_data.get("status", "sent"),
            response_code=alert_data.get("response_code"),
        )
        db.add(record)
        db.commit()
        return record.id
    finally:
        db.close()
