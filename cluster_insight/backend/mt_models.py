"""
Multi-tenant database models (SQLAlchemy ORM).
Extends the existing ClusterInsight schema with:
  Tenant, User, ClusterCredential, MetricHistory, AuditLog
"""

import uuid
from datetime import datetime
from sqlalchemy import (
    Column, String, DateTime, Text, Boolean, Integer,
    ForeignKey, create_engine
)
from sqlalchemy.orm import relationship, sessionmaker, declarative_base

Base = declarative_base()


def _uuid():
    return str(uuid.uuid4())


class Tenant(Base):
    __tablename__ = "tenants"

    id = Column(String, primary_key=True, default=_uuid)
    slug = Column(String, unique=True, nullable=False)          # e.g. "dell", "acme"
    name = Column(String, nullable=False)                       # Display name
    logo_url = Column(String, default="")
    admin_email = Column(String, default="")
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_active_at = Column(DateTime, default=datetime.utcnow)

    users = relationship("User", back_populates="tenant", cascade="all, delete-orphan")
    clusters = relationship("ClusterCredential", back_populates="tenant", cascade="all, delete-orphan")


class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=_uuid)
    tenant_id = Column(String, ForeignKey("tenants.id"), nullable=True)  # NULL = super-admin
    email = Column(String, unique=True, nullable=False)
    hashed_password = Column(String, nullable=False)
    full_name = Column(String, default="")
    role = Column(String, default="viewer")                     # super-admin | org-admin | editor | viewer
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_login_at = Column(DateTime, nullable=True)

    tenant = relationship("Tenant", back_populates="users")


class ClusterCredential(Base):
    __tablename__ = "cluster_credentials"

    id = Column(String, primary_key=True, default=_uuid)
    tenant_id = Column(String, ForeignKey("tenants.id"), nullable=False)
    name = Column(String, nullable=False)                       # Human-readable cluster name
    api_server_url = Column(String, default="")                 # K8s API server URL
    bearer_token_enc = Column(Text, default="")                 # AES-encrypted bearer token
    kubeconfig_enc = Column(Text, default="")                   # AES-encrypted kubeconfig YAML
    namespace_scope = Column(String, default="all")             # "all" or comma-separated namespaces
    is_demo = Column(Boolean, default=False)                    # Use DemoDataCollector
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow)
    last_synced_at = Column(DateTime, nullable=True)
    health_status = Column(String, default="unknown")           # healthy | degraded | critical | unknown

    tenant = relationship("Tenant", back_populates="clusters")
    metrics = relationship("MetricHistory", back_populates="cluster", cascade="all, delete-orphan")


class MetricHistory(Base):
    __tablename__ = "metric_history"

    id = Column(String, primary_key=True, default=_uuid)
    cluster_id = Column(String, ForeignKey("cluster_credentials.id"), nullable=False)
    tenant_id = Column(String, nullable=False)
    recorded_at = Column(DateTime, default=datetime.utcnow)
    total_nodes = Column(Integer, default=0)
    healthy_nodes = Column(Integer, default=0)
    total_pods = Column(Integer, default=0)
    running_pods = Column(Integer, default=0)
    failing_pods = Column(Integer, default=0)
    open_incidents = Column(Integer, default=0)
    health_status = Column(String, default="unknown")
    # Serialized per-node CPU/memory usage (JSON string)
    node_metrics_json = Column(Text, default="[]")

    cluster = relationship("ClusterCredential", back_populates="metrics")


class DiagnosticReport(Base):
    __tablename__ = "diagnostic_reports"

    id = Column(String, primary_key=True, default=_uuid)
    cluster_id = Column(String, ForeignKey("cluster_credentials.id"), nullable=False)
    tenant_id = Column(String, ForeignKey("tenants.id"), nullable=False)
    namespace = Column(String, nullable=False)
    triggered_by = Column(String, default="")                   # user_id who triggered
    overall_health = Column(String, default="unknown")          # healthy | degraded | critical
    summary = Column(Text, default="")
    incidents_json = Column(Text, default="[]")                 # JSON array of incidents with RCA
    remedies_json = Column(Text, default="[]")                  # JSON array of remedy objects
    recommendations_json = Column(Text, default="[]")           # JSON array of top-level recommendations
    resource_snapshot_json = Column(Text, default="{}")         # JSON snapshot of namespace resources
    created_at = Column(DateTime, default=datetime.utcnow)
    expires_at = Column(DateTime, nullable=True)                # optional TTL


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(String, primary_key=True, default=_uuid)
    tenant_id = Column(String, nullable=True)
    user_id = Column(String, nullable=True)
    user_email = Column(String, default="")
    action = Column(String, nullable=False)                     # e.g. "cluster.create", "user.login"
    resource_type = Column(String, default="")
    resource_id = Column(String, default="")
    detail = Column(Text, default="")
    ip_address = Column(String, default="")
    created_at = Column(DateTime, default=datetime.utcnow)
