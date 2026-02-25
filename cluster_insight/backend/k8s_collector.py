"""
M1: Kubernetes Data Collector
Watches cluster resources (events, pods, nodes, PVCs, deployments) via K8s API.
Supports both real K8s clusters and a demo/simulation mode.
"""

import logging
from datetime import datetime, timedelta
from typing import List, Optional

from backend.config import settings
from backend.models import (
    PodInfo, NodeInfo, DeploymentInfo, PVCInfo, K8sEvent, ClusterSnapshot,
)

logger = logging.getLogger("cluster_insight.k8s_collector")

# Attempt to import kubernetes client
try:
    from kubernetes import client, config as k8s_config, watch
    K8S_AVAILABLE = True
except ImportError:
    K8S_AVAILABLE = False
    logger.warning("kubernetes package not available; only demo mode will work")


class K8sDataCollector:
    """Collects snapshots of K8s cluster resources.
    
    Each instance is bound to a specific cluster config dict.
    """

    def __init__(self, cluster_cfg: dict = None):
        self._cluster_cfg = cluster_cfg
        self._api_client = None
        self._core_v1 = None
        self._apps_v1 = None
        self._initialized = False

    def reset(self):
        """Force re-initialization on next call (used when admin updates config)."""
        self._initialized = False
        if self._api_client:
            try:
                self._api_client.close()
            except Exception:
                pass
        self._api_client = None
        self._core_v1 = None
        self._apps_v1 = None

    def _init_client(self):
        if self._initialized:
            return
        if not K8S_AVAILABLE:
            raise RuntimeError("kubernetes package not installed")
        if settings.K8S_IN_CLUSTER:
            k8s_config.load_incluster_config()
            self._core_v1 = client.CoreV1Api()
            self._apps_v1 = client.AppsV1Api()
            self._initialized = True
            return

        cfg = self._cluster_cfg
        if not cfg:
            raise RuntimeError("No cluster config provided to collector")

        conn_type = cfg.get("connection_type", "token")

        if conn_type == "kubeconfig" and cfg.get("kubeconfig_data"):
            import tempfile, os
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".yaml", mode="w")
            tmp.write(cfg["kubeconfig_data"])
            tmp.close()
            try:
                self._api_client = k8s_config.new_client_from_config(config_file=tmp.name)
                logger.info(f"Connected to K8s via kubeconfig (cluster: {cfg.get('name', '?')})")
            finally:
                os.unlink(tmp.name)
        else:
            api_server = cfg.get("api_server", "")
            bearer_token = cfg.get("bearer_token", "")
            skip_tls = cfg.get("skip_tls_verify", True)

            if not api_server or not bearer_token:
                raise RuntimeError(f"Cluster '{cfg.get('name', '?')}' has no api_server or token")

            configuration = client.Configuration()
            configuration.host = api_server
            configuration.api_key = {"authorization": f"Bearer {bearer_token}"}
            if skip_tls:
                configuration.verify_ssl = False
                import urllib3
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            self._api_client = client.ApiClient(configuration)
            logger.info(f"Connected to K8s via API server: {api_server} (cluster: {cfg.get('name', '?')})")

        self._core_v1 = client.CoreV1Api(self._api_client)
        self._apps_v1 = client.AppsV1Api(self._api_client)
        self._initialized = True

    # ---------- Pods ----------

    def collect_pods(self, namespace: Optional[str] = None) -> List[PodInfo]:
        self._init_client()
        try:
            if namespace and not settings.WATCH_ALL_NAMESPACES:
                pod_list = self._core_v1.list_namespaced_pod(namespace)
            else:
                pod_list = self._core_v1.list_pod_for_all_namespaces()

            pods = []
            for p in pod_list.items:
                restarts = 0
                is_crashlooping = False
                is_oom = False
                containers = []

                if p.status.container_statuses:
                    for cs in p.status.container_statuses:
                        restarts += cs.restart_count or 0
                        container_info = {
                            "name": cs.name,
                            "ready": cs.ready,
                            "restart_count": cs.restart_count,
                            "state": "unknown",
                        }
                        if cs.state:
                            if cs.state.waiting:
                                container_info["state"] = "waiting"
                                container_info["reason"] = cs.state.waiting.reason or ""
                                if cs.state.waiting.reason == "CrashLoopBackOff":
                                    is_crashlooping = True
                            elif cs.state.terminated:
                                container_info["state"] = "terminated"
                                container_info["reason"] = cs.state.terminated.reason or ""
                                if cs.state.terminated.reason == "OOMKilled":
                                    is_oom = True
                            elif cs.state.running:
                                container_info["state"] = "running"
                        containers.append(container_info)

                ready_count = sum(1 for c in containers if c.get("ready"))
                total_count = len(containers)

                conditions = []
                if p.status.conditions:
                    conditions = [
                        {"type": c.type, "status": c.status, "reason": c.reason or ""}
                        for c in p.status.conditions
                    ]

                creation = p.metadata.creation_timestamp
                age = str(datetime.utcnow() - creation.replace(tzinfo=None)) if creation else ""

                pods.append(PodInfo(
                    name=p.metadata.name,
                    namespace=p.metadata.namespace,
                    status=p.status.phase or "Unknown",
                    node=p.spec.node_name,
                    restarts=restarts,
                    ready=f"{ready_count}/{total_count}",
                    age=age,
                    containers=containers,
                    conditions=conditions,
                    labels=p.metadata.labels or {},
                    is_crashlooping=is_crashlooping,
                    is_oom_killed=is_oom,
                ))
            return pods
        except Exception as e:
            logger.error(f"Error collecting pods: {e}")
            return []

    # ---------- Nodes ----------

    def collect_nodes(self) -> List[NodeInfo]:
        self._init_client()
        try:
            node_list = self._core_v1.list_node()
            nodes = []
            for n in node_list.items:
                status = "Unknown"
                conditions = []
                if n.status.conditions:
                    for c in n.status.conditions:
                        conditions.append({
                            "type": c.type,
                            "status": c.status,
                            "reason": c.reason or "",
                        })
                        if c.type == "Ready":
                            status = "Ready" if c.status == "True" else "NotReady"

                roles = []
                if n.metadata.labels:
                    for label in n.metadata.labels:
                        if label.startswith("node-role.kubernetes.io/"):
                            roles.append(label.split("/")[-1])

                taints = []
                if n.spec.taints:
                    taints = [
                        {"key": t.key, "effect": t.effect, "value": t.value or ""}
                        for t in n.spec.taints
                    ]

                cap = n.status.capacity or {}
                alloc = n.status.allocatable or {}

                nodes.append(NodeInfo(
                    name=n.metadata.name,
                    status=status,
                    roles=roles if roles else ["worker"],
                    cpu_capacity=cap.get("cpu", ""),
                    memory_capacity=cap.get("memory", ""),
                    cpu_allocatable=alloc.get("cpu", ""),
                    memory_allocatable=alloc.get("memory", ""),
                    conditions=conditions,
                    taints=taints,
                ))
            return nodes
        except Exception as e:
            logger.error(f"Error collecting nodes: {e}")
            return []

    # ---------- Deployments ----------

    def collect_deployments(self, namespace: Optional[str] = None) -> List[DeploymentInfo]:
        self._init_client()
        try:
            if namespace and not settings.WATCH_ALL_NAMESPACES:
                dep_list = self._apps_v1.list_namespaced_deployment(namespace)
            else:
                dep_list = self._apps_v1.list_deployment_for_all_namespaces()

            deployments = []
            for d in dep_list.items:
                conditions = []
                if d.status.conditions:
                    conditions = [
                        {"type": c.type, "status": c.status, "reason": c.reason or "", "message": c.message or ""}
                        for c in d.status.conditions
                    ]
                deployments.append(DeploymentInfo(
                    name=d.metadata.name,
                    namespace=d.metadata.namespace,
                    replicas=d.spec.replicas or 0,
                    ready_replicas=d.status.ready_replicas or 0,
                    available_replicas=d.status.available_replicas or 0,
                    unavailable_replicas=d.status.unavailable_replicas or 0,
                    strategy=d.spec.strategy.type if d.spec.strategy else "",
                    conditions=conditions,
                ))
            return deployments
        except Exception as e:
            logger.error(f"Error collecting deployments: {e}")
            return []

    # ---------- PVCs ----------

    def collect_pvcs(self, namespace: Optional[str] = None) -> List[PVCInfo]:
        self._init_client()
        try:
            if namespace and not settings.WATCH_ALL_NAMESPACES:
                pvc_list = self._core_v1.list_namespaced_persistent_volume_claim(namespace)
            else:
                pvc_list = self._core_v1.list_persistent_volume_claim_for_all_namespaces()

            pvcs = []
            for p in pvc_list.items:
                cap = ""
                if p.status.capacity:
                    cap = p.status.capacity.get("storage", "")
                pvcs.append(PVCInfo(
                    name=p.metadata.name,
                    namespace=p.metadata.namespace,
                    status=p.status.phase or "Unknown",
                    capacity=cap,
                    access_modes=p.spec.access_modes or [],
                    storage_class=p.spec.storage_class_name or "",
                ))
            return pvcs
        except Exception as e:
            logger.error(f"Error collecting PVCs: {e}")
            return []

    # ---------- Events ----------

    def collect_events(self, namespace: Optional[str] = None) -> List[K8sEvent]:
        self._init_client()
        try:
            if namespace and not settings.WATCH_ALL_NAMESPACES:
                event_list = self._core_v1.list_namespaced_event(namespace)
            else:
                event_list = self._core_v1.list_event_for_all_namespaces()

            events = []
            for e in event_list.items:
                # Only recent events (last 1 hour)
                last = e.last_timestamp
                if last:
                    last_dt = last.replace(tzinfo=None) if last.tzinfo else last
                    if datetime.utcnow() - last_dt > timedelta(hours=1):
                        continue

                events.append(K8sEvent(
                    uid=e.metadata.uid or "",
                    kind=e.involved_object.kind if e.involved_object else "",
                    name=e.involved_object.name if e.involved_object else "",
                    namespace=e.metadata.namespace or "",
                    reason=e.reason or "",
                    message=e.message or "",
                    event_type=e.type or "",
                    source=(e.source.component or "") if e.source else "",
                    first_seen=e.first_timestamp,
                    last_seen=e.last_timestamp,
                    count=e.count or 1,
                ))
            return events
        except Exception as e:
            logger.error(f"Error collecting events: {e}")
            return []

    # ---------- Full Snapshot ----------

    def collect_snapshot(self, namespace: Optional[str] = None) -> ClusterSnapshot:
        ns = namespace or (settings.K8S_NAMESPACE if not settings.WATCH_ALL_NAMESPACES else None)
        return ClusterSnapshot(
            timestamp=datetime.utcnow(),
            pods=self.collect_pods(ns),
            nodes=self.collect_nodes(),
            deployments=self.collect_deployments(ns),
            pvcs=self.collect_pvcs(ns),
            events=self.collect_events(ns),
        )


# ---------- Demo/Simulation Collector ----------

class DemoDataCollector:
    """Generates realistic simulated cluster data for demos without a real K8s cluster."""

    def __init__(self):
        self._tick = 0

    def collect_snapshot(self, namespace: Optional[str] = None) -> ClusterSnapshot:
        self._tick += 1
        now = datetime.utcnow()

        nodes = [
            NodeInfo(
                name="gpu-node-01", status="Ready", roles=["worker", "gpu"],
                cpu_capacity="64", memory_capacity="256Gi",
                cpu_allocatable="62", memory_allocatable="250Gi",
                conditions=[{"type": "Ready", "status": "True", "reason": "KubeletReady"}],
                pod_count=18, collected_at=now,
            ),
            NodeInfo(
                name="gpu-node-02", status="Ready", roles=["worker", "gpu"],
                cpu_capacity="64", memory_capacity="256Gi",
                cpu_allocatable="62", memory_allocatable="250Gi",
                conditions=[{"type": "Ready", "status": "True", "reason": "KubeletReady"}],
                pod_count=15, collected_at=now,
            ),
            NodeInfo(
                name="gpu-node-03", status="NotReady" if self._tick % 5 == 0 else "Ready",
                roles=["worker", "gpu"],
                cpu_capacity="64", memory_capacity="256Gi",
                cpu_allocatable="62", memory_allocatable="250Gi",
                conditions=[
                    {"type": "Ready",
                     "status": "False" if self._tick % 5 == 0 else "True",
                     "reason": "NodeNotReady" if self._tick % 5 == 0 else "KubeletReady"},
                    {"type": "MemoryPressure", "status": "True" if self._tick % 5 == 0 else "False", "reason": ""},
                ],
                pod_count=12, collected_at=now,
            ),
            NodeInfo(
                name="control-plane-01", status="Ready", roles=["control-plane"],
                cpu_capacity="16", memory_capacity="64Gi",
                cpu_allocatable="14", memory_allocatable="60Gi",
                conditions=[{"type": "Ready", "status": "True", "reason": "KubeletReady"}],
                pod_count=8, collected_at=now,
            ),
        ]

        # --- Pods with various states ---
        pods = [
            PodInfo(
                name="training-job-7f8d9-worker-0", namespace="ml-training", status="Running",
                node="gpu-node-01", restarts=0, ready="1/1", age="2h30m",
                containers=[{"name": "pytorch-trainer", "ready": True, "restart_count": 0, "state": "running"}],
                labels={"app": "training-job", "job-id": "7f8d9"}, collected_at=now,
            ),
            PodInfo(
                name="training-job-7f8d9-worker-1", namespace="ml-training", status="Running",
                node="gpu-node-02", restarts=0, ready="1/1", age="2h30m",
                containers=[{"name": "pytorch-trainer", "ready": True, "restart_count": 0, "state": "running"}],
                labels={"app": "training-job"}, collected_at=now,
            ),
            PodInfo(
                name="inference-server-abc12-0", namespace="ml-serving", status="Running",
                node="gpu-node-01", restarts=0, ready="2/2", age="5d",
                containers=[
                    {"name": "triton-server", "ready": True, "restart_count": 0, "state": "running"},
                    {"name": "model-monitor", "ready": True, "restart_count": 0, "state": "running"},
                ],
                labels={"app": "inference-server"}, collected_at=now,
            ),
            PodInfo(
                name="data-pipeline-xyz-4k9m2", namespace="data-eng", status="Running",
                node="gpu-node-02", restarts=1, ready="1/1", age="1d",
                containers=[{"name": "spark-executor", "ready": True, "restart_count": 1, "state": "running"}],
                labels={"app": "data-pipeline"}, collected_at=now,
            ),
            # CrashLooping pod
            PodInfo(
                name="model-server-v2-crash-pod", namespace="ml-serving",
                status="CrashLoopBackOff",
                node="gpu-node-03", restarts=47, ready="0/1", age="3h",
                containers=[{
                    "name": "model-server", "ready": False, "restart_count": 47,
                    "state": "waiting", "reason": "CrashLoopBackOff",
                }],
                conditions=[{"type": "Ready", "status": "False", "reason": "ContainersNotReady"}],
                labels={"app": "model-server-v2"}, is_crashlooping=True, collected_at=now,
            ),
            # OOMKilled pod
            PodInfo(
                name="feature-extraction-oom-pod", namespace="ml-training",
                status="Error",
                node="gpu-node-03", restarts=3, ready="0/1", age="45m",
                containers=[{
                    "name": "feature-extractor", "ready": False, "restart_count": 3,
                    "state": "terminated", "reason": "OOMKilled",
                }],
                conditions=[{"type": "Ready", "status": "False", "reason": "ContainersNotReady"}],
                labels={"app": "feature-extraction"}, is_oom_killed=True, collected_at=now,
            ),
            # Pending pod
            PodInfo(
                name="batch-job-pending-9x8z", namespace="ml-training",
                status="Pending",
                node=None, restarts=0, ready="0/1", age="15m",
                containers=[{
                    "name": "batch-processor", "ready": False, "restart_count": 0,
                    "state": "waiting", "reason": "Unschedulable",
                }],
                conditions=[{"type": "PodScheduled", "status": "False", "reason": "Unschedulable"}],
                labels={"app": "batch-job"}, collected_at=now,
            ),
            PodInfo(
                name="prometheus-server-0", namespace="monitoring", status="Running",
                node="control-plane-01", restarts=0, ready="1/1", age="10d",
                containers=[{"name": "prometheus", "ready": True, "restart_count": 0, "state": "running"}],
                labels={"app": "prometheus"}, collected_at=now,
            ),
            PodInfo(
                name="grafana-6f4d7b-k2m9x", namespace="monitoring", status="Running",
                node="control-plane-01", restarts=0, ready="1/1", age="10d",
                containers=[{"name": "grafana", "ready": True, "restart_count": 0, "state": "running"}],
                labels={"app": "grafana"}, collected_at=now,
            ),
        ]

        deployments = [
            DeploymentInfo(
                name="inference-server", namespace="ml-serving",
                replicas=3, ready_replicas=2, available_replicas=2, unavailable_replicas=1,
                strategy="RollingUpdate",
                conditions=[
                    {"type": "Available", "status": "False", "reason": "MinimumReplicasUnavailable",
                     "message": "Deployment does not have minimum availability."},
                ],
                collected_at=now,
            ),
            DeploymentInfo(
                name="model-server-v2", namespace="ml-serving",
                replicas=2, ready_replicas=0, available_replicas=0, unavailable_replicas=2,
                strategy="RollingUpdate",
                conditions=[
                    {"type": "Available", "status": "False", "reason": "MinimumReplicasUnavailable",
                     "message": "Deployment does not have minimum availability."},
                    {"type": "Progressing", "status": "False", "reason": "ProgressDeadlineExceeded",
                     "message": "ReplicaSet has timed out progressing."},
                ],
                collected_at=now,
            ),
            DeploymentInfo(
                name="data-pipeline", namespace="data-eng",
                replicas=3, ready_replicas=3, available_replicas=3, unavailable_replicas=0,
                strategy="RollingUpdate",
                conditions=[{"type": "Available", "status": "True", "reason": "MinimumReplicasAvailable", "message": ""}],
                collected_at=now,
            ),
            DeploymentInfo(
                name="prometheus-server", namespace="monitoring",
                replicas=1, ready_replicas=1, available_replicas=1, unavailable_replicas=0,
                strategy="Recreate",
                conditions=[{"type": "Available", "status": "True", "reason": "MinimumReplicasAvailable", "message": ""}],
                collected_at=now,
            ),
        ]

        pvcs = [
            PVCInfo(
                name="training-data-pvc", namespace="ml-training",
                status="Bound", capacity="500Gi",
                access_modes=["ReadWriteMany"], storage_class="nfs-fast",
                collected_at=now,
            ),
            PVCInfo(
                name="model-checkpoints-pvc", namespace="ml-training",
                status="Bound", capacity="200Gi",
                access_modes=["ReadWriteOnce"], storage_class="ssd",
                collected_at=now,
            ),
            PVCInfo(
                name="pending-storage-claim", namespace="ml-training",
                status="Pending", capacity="",
                access_modes=["ReadWriteOnce"], storage_class="premium-ssd",
                collected_at=now,
            ),
        ]

        events = [
            K8sEvent(
                uid="evt-001", kind="Pod", name="model-server-v2-crash-pod",
                namespace="ml-serving", reason="BackOff",
                message="Back-off restarting failed container model-server in pod model-server-v2-crash-pod",
                event_type="Warning", source="kubelet",
                first_seen=now - timedelta(hours=3), last_seen=now - timedelta(minutes=2),
                count=47, collected_at=now,
            ),
            K8sEvent(
                uid="evt-002", kind="Pod", name="feature-extraction-oom-pod",
                namespace="ml-training", reason="OOMKilling",
                message="Memory cgroup out of memory: Killed process 4521 (python) total-vm:32456780kB",
                event_type="Warning", source="kernel",
                first_seen=now - timedelta(minutes=45), last_seen=now - timedelta(minutes=10),
                count=3, collected_at=now,
            ),
            K8sEvent(
                uid="evt-003", kind="Pod", name="batch-job-pending-9x8z",
                namespace="ml-training", reason="FailedScheduling",
                message="0/4 nodes are available: 1 node(s) had untolerated taint, 3 Insufficient nvidia.com/gpu.",
                event_type="Warning", source="default-scheduler",
                first_seen=now - timedelta(minutes=15), last_seen=now - timedelta(minutes=1),
                count=8, collected_at=now,
            ),
            K8sEvent(
                uid="evt-004", kind="Node", name="gpu-node-03",
                namespace="", reason="NodeNotReady" if self._tick % 5 == 0 else "NodeReady",
                message="Node gpu-node-03 status is now: NodeNotReady" if self._tick % 5 == 0 else "Node is healthy",
                event_type="Warning" if self._tick % 5 == 0 else "Normal",
                source="node-controller",
                first_seen=now - timedelta(minutes=5), last_seen=now,
                count=1, collected_at=now,
            ),
            K8sEvent(
                uid="evt-005", kind="PersistentVolumeClaim", name="pending-storage-claim",
                namespace="ml-training", reason="ProvisioningFailed",
                message="Failed to provision volume: no matching storage pool found for storage class premium-ssd",
                event_type="Warning", source="persistent-volume-controller",
                first_seen=now - timedelta(minutes=30), last_seen=now - timedelta(minutes=5),
                count=4, collected_at=now,
            ),
            K8sEvent(
                uid="evt-006", kind="Deployment", name="model-server-v2",
                namespace="ml-serving", reason="ProgressDeadlineExceeded",
                message="ReplicaSet \"model-server-v2-7c9f\" has timed out progressing.",
                event_type="Warning", source="deployment-controller",
                first_seen=now - timedelta(hours=1), last_seen=now - timedelta(minutes=15),
                count=2, collected_at=now,
            ),
        ]

        return ClusterSnapshot(
            timestamp=now,
            pods=pods,
            nodes=nodes,
            deployments=deployments,
            pvcs=pvcs,
            events=events,
        )


def get_collector():
    """Factory: returns the appropriate collector based on config."""
    if settings.DEMO_MODE:
        return DemoDataCollector()
    return K8sDataCollector()
