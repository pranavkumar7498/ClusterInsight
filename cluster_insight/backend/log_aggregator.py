"""
M2: Log & Metric Aggregator
Collects logs from failing pods (crashloops, OOMKills) and basic metrics.
Normalizes them into structured context for LLM analysis.
"""

import logging
from datetime import datetime
from typing import List, Optional, Dict, Any

from backend.config import settings
from backend.models import (
    ClusterSnapshot, PodLogEntry, StructuredContext, PodInfo,
)

logger = logging.getLogger("cluster_insight.log_aggregator")

try:
    from kubernetes import client, config as k8s_config
    K8S_AVAILABLE = True
except ImportError:
    K8S_AVAILABLE = False


class LogAggregator:
    """Collects pod logs from the K8s API for failing containers.
    
    Each instance is bound to a specific cluster config dict.
    """

    def __init__(self, cluster_cfg: dict = None):
        self._cluster_cfg = cluster_cfg
        self._api_client = None
        self._core_v1 = None
        self._initialized = False

    def reset(self):
        """Force re-initialization on next call."""
        self._initialized = False
        if self._api_client:
            try:
                self._api_client.close()
            except Exception:
                pass
        self._api_client = None
        self._core_v1 = None

    def _init_client(self):
        if self._initialized:
            return
        if not K8S_AVAILABLE:
            raise RuntimeError("kubernetes package not installed")
        if settings.K8S_IN_CLUSTER:
            k8s_config.load_incluster_config()
            self._core_v1 = client.CoreV1Api()
            self._initialized = True
            return

        cfg = self._cluster_cfg
        if not cfg:
            raise RuntimeError("No cluster config provided to log aggregator")

        conn_type = cfg.get("connection_type", "token")

        if conn_type == "kubeconfig" and cfg.get("kubeconfig_data"):
            import tempfile, os
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".yaml", mode="w")
            tmp.write(cfg["kubeconfig_data"])
            tmp.close()
            try:
                self._api_client = k8s_config.new_client_from_config(config_file=tmp.name)
            finally:
                os.unlink(tmp.name)
        else:
            api_server = cfg.get("api_server", "")
            bearer_token = cfg.get("bearer_token", "")
            skip_tls = cfg.get("skip_tls_verify", True)
            if not api_server or not bearer_token:
                raise RuntimeError("Cluster has no api_server or token")
            configuration = client.Configuration()
            configuration.host = api_server
            configuration.api_key = {"authorization": f"Bearer {bearer_token}"}
            if skip_tls:
                configuration.verify_ssl = False
            self._api_client = client.ApiClient(configuration)
        self._core_v1 = client.CoreV1Api(self._api_client)
        self._initialized = True

    def collect_pod_logs(self, pod_name: str, namespace: str,
                         container: Optional[str] = None,
                         tail_lines: int = 50) -> PodLogEntry:
        self._init_client()
        try:
            kwargs = {
                "name": pod_name,
                "namespace": namespace,
                "tail_lines": tail_lines,
                "timestamps": True,
            }
            if container:
                kwargs["container"] = container

            log_text = self._core_v1.read_namespaced_pod_log(**kwargs)
            lines = log_text.strip().split("\n") if log_text else []
            error_lines = [
                line for line in lines
                if any(kw in line.lower() for kw in [
                    "error", "exception", "fatal", "panic", "oom",
                    "killed", "crash", "traceback", "failed",
                ])
            ]

            return PodLogEntry(
                pod_name=pod_name,
                namespace=namespace,
                container=container or "",
                log_lines=lines[-tail_lines:],
                error_lines=error_lines,
            )
        except Exception as e:
            logger.error(f"Error collecting logs for {namespace}/{pod_name}: {e}")
            return PodLogEntry(
                pod_name=pod_name, namespace=namespace,
                container=container or "",
                log_lines=[f"[Error fetching logs: {str(e)}]"],
                error_lines=[],
            )

    def collect_failing_pod_logs(self, snapshot: ClusterSnapshot,
                                  tail_lines: int = 50) -> List[PodLogEntry]:
        logs = []
        for pod in snapshot.pods:
            if pod.is_crashlooping or pod.is_oom_killed or pod.status in ("Failed", "Error", "CrashLoopBackOff"):
                for c in pod.containers:
                    entry = self.collect_pod_logs(
                        pod.name, pod.namespace,
                        container=c.get("name"), tail_lines=tail_lines,
                    )
                    logs.append(entry)
        return logs


class DemoLogAggregator:
    """Generates simulated logs for demo mode."""

    def collect_pod_logs(self, pod_name: str, namespace: str,
                         container: Optional[str] = None,
                         tail_lines: int = 50) -> PodLogEntry:
        return self._generate_demo_logs(pod_name, namespace, container)

    def collect_failing_pod_logs(self, snapshot: ClusterSnapshot,
                                  tail_lines: int = 50) -> List[PodLogEntry]:
        logs = []
        for pod in snapshot.pods:
            if pod.is_crashlooping or pod.is_oom_killed or pod.status in ("Failed", "Error", "CrashLoopBackOff", "Pending"):
                for c in pod.containers:
                    entry = self._generate_demo_logs(pod.name, pod.namespace, c.get("name"))
                    logs.append(entry)
        return logs

    def _generate_demo_logs(self, pod_name: str, namespace: str,
                            container: Optional[str] = None) -> PodLogEntry:
        now = datetime.utcnow().isoformat()

        if "crash" in pod_name.lower() or "model-server-v2" in pod_name.lower():
            lines = [
                f"{now} INFO  Loading model weights from /models/v2/checkpoint.bin",
                f"{now} INFO  Model loaded: 14.2GB VRAM allocated",
                f"{now} INFO  Starting gRPC server on port 8001...",
                f"{now} ERROR CUDA error: out of memory. Tried to allocate 2.4GB but only 512MB free",
                f"{now} ERROR RuntimeError: CUDA out of memory. GPU 0 has 24GB total, 23.5GB allocated",
                f"{now} FATAL Failed to initialize inference engine - insufficient GPU memory",
                f"{now} ERROR Traceback (most recent call last):",
                f"{now} ERROR   File \"/app/server.py\", line 142, in initialize",
                f"{now} ERROR     self.engine = InferenceEngine(model_path, device='cuda:0')",
                f"{now} ERROR   File \"/app/engine.py\", line 89, in __init__",
                f"{now} ERROR     torch.cuda.OutOfMemoryError: CUDA out of memory",
                f"{now} FATAL Server shutting down due to initialization failure",
            ]
            error_lines = [l for l in lines if "ERROR" in l or "FATAL" in l]

        elif "oom" in pod_name.lower() or "feature-extraction" in pod_name.lower():
            lines = [
                f"{now} INFO  Starting feature extraction pipeline",
                f"{now} INFO  Loading dataset: 2.4M samples from /data/training-set",
                f"{now} INFO  Batch 1/1000 processed (2400 samples)",
                f"{now} INFO  Batch 50/1000 processed (120000 samples)",
                f"{now} WARNING Memory usage at 85% (217GB / 256GB)",
                f"{now} INFO  Batch 100/1000 processed (240000 samples)",
                f"{now} WARNING Memory usage at 94% (240GB / 256GB)",
                f"{now} ERROR Memory allocation failed: cannot allocate 8GB for batch buffer",
                f"{now} FATAL OOMKilled: container exceeded memory limit of 250Gi",
                f"{now} ERROR Process killed by kernel OOM killer (score: 980)",
            ]
            error_lines = [l for l in lines if "ERROR" in l or "FATAL" in l or "WARNING" in l]

        elif "pending" in pod_name.lower() or "batch-job" in pod_name.lower():
            lines = [
                f"{now} INFO  Pod scheduled but waiting for resources",
                f"{now} WARNING 0/4 nodes available: Insufficient nvidia.com/gpu",
                f"{now} WARNING Pod has been in Pending state for 15 minutes",
            ]
            error_lines = [l for l in lines if "WARNING" in l]

        else:
            lines = [f"{now} INFO  Container running normally"]
            error_lines = []

        return PodLogEntry(
            pod_name=pod_name,
            namespace=namespace,
            container=container or "",
            log_lines=lines,
            error_lines=error_lines,
        )


# ---------- Context Builder ----------

def build_structured_context(snapshot: ClusterSnapshot,
                              pod_logs: List[PodLogEntry]) -> StructuredContext:
    """Normalize cluster snapshot + logs into a structured context for the LLM."""

    total_nodes = len(snapshot.nodes)
    healthy_nodes = sum(1 for n in snapshot.nodes if n.status == "Ready")
    total_pods = len(snapshot.pods)
    running_pods = sum(1 for p in snapshot.pods if p.status == "Running")

    failing_pods = [
        {"name": p.name, "namespace": p.namespace, "status": p.status,
         "node": p.node, "restarts": p.restarts, "containers": p.containers}
        for p in snapshot.pods
        if p.status not in ("Running", "Succeeded")
    ]

    crashlooping = [
        {"name": p.name, "namespace": p.namespace, "restarts": p.restarts,
         "node": p.node, "containers": p.containers}
        for p in snapshot.pods if p.is_crashlooping
    ]

    oom_killed = [
        {"name": p.name, "namespace": p.namespace, "restarts": p.restarts,
         "node": p.node, "containers": p.containers}
        for p in snapshot.pods if p.is_oom_killed
    ]

    unhealthy_nodes = [
        {"name": n.name, "status": n.status, "conditions": n.conditions}
        for n in snapshot.nodes if n.status != "Ready"
    ]

    pending_pvcs = [
        {"name": p.name, "namespace": p.namespace, "storage_class": p.storage_class}
        for p in snapshot.pvcs if p.status == "Pending"
    ]

    warning_events = [
        {"kind": e.kind, "name": e.name, "namespace": e.namespace,
         "reason": e.reason, "message": e.message, "count": e.count}
        for e in snapshot.events if e.event_type == "Warning"
    ]

    degraded_deployments = [
        {"name": d.name, "namespace": d.namespace,
         "replicas": d.replicas, "ready": d.ready_replicas,
         "unavailable": d.unavailable_replicas, "conditions": d.conditions}
        for d in snapshot.deployments
        if d.unavailable_replicas > 0
    ]

    log_context = [
        {"pod": l.pod_name, "namespace": l.namespace,
         "container": l.container, "error_lines": l.error_lines[:10]}
        for l in pod_logs if l.error_lines
    ]

    # Determine overall health
    if unhealthy_nodes or crashlooping or oom_killed:
        health = "critical"
    elif failing_pods or degraded_deployments or pending_pvcs:
        health = "degraded"
    elif warning_events:
        health = "warning"
    else:
        health = "healthy"

    return StructuredContext(
        timestamp=snapshot.timestamp,
        cluster_health=health,
        total_nodes=total_nodes,
        healthy_nodes=healthy_nodes,
        total_pods=total_pods,
        running_pods=running_pods,
        failing_pods=failing_pods,
        crashlooping_pods=crashlooping,
        oom_killed_pods=oom_killed,
        unhealthy_nodes=unhealthy_nodes,
        pending_pvcs=pending_pvcs,
        warning_events=warning_events,
        degraded_deployments=degraded_deployments,
        pod_logs=log_context,
    )


def get_log_aggregator():
    """Factory: returns the appropriate log aggregator based on config."""
    if settings.DEMO_MODE:
        return DemoLogAggregator()
    return LogAggregator()
