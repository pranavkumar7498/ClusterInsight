from datetime import datetime
from typing import Optional, List, Dict, Any
from pydantic import BaseModel, Field
from enum import Enum


# ---------- Enums ----------

class Severity(str, Enum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class IncidentStatus(str, Enum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"


class ResourceKind(str, Enum):
    POD = "Pod"
    NODE = "Node"
    DEPLOYMENT = "Deployment"
    EVENT = "Event"
    PVC = "PersistentVolumeClaim"
    SERVICE = "Service"


# ---------- K8s Resource Snapshots ----------

class PodInfo(BaseModel):
    name: str
    namespace: str
    status: str
    node: Optional[str] = None
    restarts: int = 0
    ready: str = "0/0"
    age: str = ""
    containers: List[Dict[str, Any]] = Field(default_factory=list)
    conditions: List[Dict[str, Any]] = Field(default_factory=list)
    labels: Dict[str, str] = Field(default_factory=dict)
    is_crashlooping: bool = False
    is_oom_killed: bool = False
    collected_at: datetime = Field(default_factory=datetime.utcnow)


class NodeInfo(BaseModel):
    name: str
    status: str
    roles: List[str] = Field(default_factory=list)
    cpu_capacity: str = ""
    memory_capacity: str = ""
    cpu_allocatable: str = ""
    memory_allocatable: str = ""
    conditions: List[Dict[str, Any]] = Field(default_factory=list)
    taints: List[Dict[str, Any]] = Field(default_factory=list)
    pod_count: int = 0
    collected_at: datetime = Field(default_factory=datetime.utcnow)


class DeploymentInfo(BaseModel):
    name: str
    namespace: str
    replicas: int = 0
    ready_replicas: int = 0
    available_replicas: int = 0
    unavailable_replicas: int = 0
    strategy: str = ""
    conditions: List[Dict[str, Any]] = Field(default_factory=list)
    collected_at: datetime = Field(default_factory=datetime.utcnow)


class PVCInfo(BaseModel):
    name: str
    namespace: str
    status: str
    capacity: str = ""
    access_modes: List[str] = Field(default_factory=list)
    storage_class: str = ""
    collected_at: datetime = Field(default_factory=datetime.utcnow)


class K8sEvent(BaseModel):
    uid: str = ""
    kind: str = ""
    name: str = ""
    namespace: str = ""
    reason: str = ""
    message: str = ""
    event_type: str = ""  # Normal, Warning
    source: str = ""
    first_seen: Optional[datetime] = None
    last_seen: Optional[datetime] = None
    count: int = 1
    collected_at: datetime = Field(default_factory=datetime.utcnow)


# ---------- Aggregated Context ----------

class ClusterSnapshot(BaseModel):
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    pods: List[PodInfo] = Field(default_factory=list)
    nodes: List[NodeInfo] = Field(default_factory=list)
    deployments: List[DeploymentInfo] = Field(default_factory=list)
    pvcs: List[PVCInfo] = Field(default_factory=list)
    events: List[K8sEvent] = Field(default_factory=list)


class PodLogEntry(BaseModel):
    pod_name: str
    namespace: str
    container: str = ""
    log_lines: List[str] = Field(default_factory=list)
    error_lines: List[str] = Field(default_factory=list)
    collected_at: datetime = Field(default_factory=datetime.utcnow)


class StructuredContext(BaseModel):
    """Normalized context sent to the LLM for analysis."""
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    cluster_health: str = "unknown"
    total_nodes: int = 0
    healthy_nodes: int = 0
    total_pods: int = 0
    running_pods: int = 0
    failing_pods: List[Dict[str, Any]] = Field(default_factory=list)
    crashlooping_pods: List[Dict[str, Any]] = Field(default_factory=list)
    oom_killed_pods: List[Dict[str, Any]] = Field(default_factory=list)
    unhealthy_nodes: List[Dict[str, Any]] = Field(default_factory=list)
    pending_pvcs: List[Dict[str, Any]] = Field(default_factory=list)
    warning_events: List[Dict[str, Any]] = Field(default_factory=list)
    degraded_deployments: List[Dict[str, Any]] = Field(default_factory=list)
    pod_logs: List[Dict[str, Any]] = Field(default_factory=list)


# ---------- Incident & AI Analysis ----------

class Incident(BaseModel):
    id: str = ""
    title: str
    severity: Severity = Severity.WARNING
    status: IncidentStatus = IncidentStatus.OPEN
    resource_kind: str = ""
    resource_name: str = ""
    namespace: str = ""
    description: str = ""
    ai_summary: str = ""
    ai_root_cause: str = ""
    ai_recommendation: str = ""
    ai_suggested_actions: List[Dict[str, Any]] = Field(default_factory=list)
    detected_at: datetime = Field(default_factory=datetime.utcnow)
    resolved_at: Optional[datetime] = None
    raw_context: Dict[str, Any] = Field(default_factory=dict)


class AIAnalysis(BaseModel):
    timestamp: datetime = Field(default_factory=datetime.utcnow)
    overall_health: str = "healthy"
    summary: str = ""
    incidents: List[Incident] = Field(default_factory=list)
    recommendations: List[str] = Field(default_factory=list)
    raw_prompt: str = ""
    raw_response: str = ""


# ---------- API Response Models ----------

class ClusterHealthResponse(BaseModel):
    health: str
    total_nodes: int
    healthy_nodes: int
    total_pods: int
    running_pods: int
    failing_pods: int
    open_incidents: int
    last_updated: datetime


class IncidentResponse(BaseModel):
    incidents: List[Incident]
    total: int


class DashboardResponse(BaseModel):
    cluster_health: ClusterHealthResponse
    recent_incidents: List[Incident]
    ai_summary: str
    recommendations: List[str]
    nodes: List[NodeInfo]
    warning_events: List[K8sEvent]
    all_namespaces: List[str] = Field(default_factory=list)
    last_analysis: Optional[datetime] = None
