"""
Auto-Remediation Engine
Generates and executes remediation actions for Kubernetes incidents.
Supports: pod restart, deployment scale/restart, PVC cleanup, etc.
"""

import logging
from datetime import datetime
from typing import Optional

logger = logging.getLogger("cluster_insight.remediation")

try:
    from kubernetes import client, config as k8s_config
    K8S_AVAILABLE = True
except ImportError:
    K8S_AVAILABLE = False


class RemediationEngine:
    """Executes remediation actions against a Kubernetes cluster."""

    # Supported action types
    ACTIONS = {
        "restart_pod": "Delete and let controller recreate the pod",
        "restart_deployment": "Trigger a rolling restart of the deployment",
        "scale_deployment": "Scale a deployment to a target replica count",
        "delete_pod": "Force-delete a stuck/pending pod",
        "delete_pvc": "Delete a stuck PVC so it can be recreated",
        "cordon_node": "Cordon a node to prevent new pod scheduling",
        "uncordon_node": "Uncordon a node to allow pod scheduling",
        "drain_node": "Drain a node (evict all pods)",
    }

    def __init__(self, cluster_cfg: dict):
        self._cluster_cfg = cluster_cfg
        self._api_client = None
        self._core_v1 = None
        self._apps_v1 = None
        self._initialized = False

    def _init_client(self):
        if self._initialized:
            return
        if not K8S_AVAILABLE:
            raise RuntimeError("kubernetes package not installed")

        cfg = self._cluster_cfg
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

            configuration = client.Configuration()
            configuration.host = api_server
            configuration.api_key = {"authorization": f"Bearer {bearer_token}"}
            if skip_tls:
                configuration.verify_ssl = False
                import urllib3
                urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
            self._api_client = client.ApiClient(configuration)

        self._core_v1 = client.CoreV1Api(self._api_client)
        self._apps_v1 = client.AppsV1Api(self._api_client)
        self._initialized = True

    def suggest_actions(self, incident: dict) -> list:
        """Given an incident dict, suggest possible remediation actions.
        Prefers LLM-suggested actions when available, falls back to rule-based."""
        # Check for LLM-suggested actions first
        llm_actions = incident.get("ai_suggested_actions", [])
        if llm_actions:
            logger.info(f"Using {len(llm_actions)} LLM-suggested actions for {incident.get('resource_name', '?')}")
            # Merge: LLM actions first, then add any rule-based actions not already covered
            rule_actions = self._rule_based_actions(incident)
            llm_action_types = {a["action"] for a in llm_actions}
            for ra in rule_actions:
                if ra["action"] not in llm_action_types:
                    ra["source"] = "rule"
                    llm_actions.append(ra)
            return llm_actions

        # Fall back to pure rule-based
        logger.debug(f"No LLM actions for {incident.get('resource_name', '?')}, using rule-based")
        actions = self._rule_based_actions(incident)
        for a in actions:
            a["source"] = "rule"
        return actions

    def _rule_based_actions(self, incident: dict) -> list:
        """Generate remediation actions using rule-based pattern matching."""
        actions = []
        kind = incident.get("resource_kind", "")
        name = incident.get("resource_name", "")
        ns = incident.get("namespace", "default")
        title = incident.get("title", "").lower()
        desc = incident.get("description", "").lower()
        root_cause = incident.get("ai_root_cause", "").lower()

        if kind == "Pod":
            if "crashloop" in title or "crashloop" in desc or "crashloop" in root_cause:
                actions.append({
                    "action": "restart_pod",
                    "label": f"Restart Pod {name}",
                    "description": "Delete the crashlooping pod to let its controller recreate it",
                    "params": {"name": name, "namespace": ns},
                    "risk": "low",
                })
            if "pending" in title or "pending" in desc:
                actions.append({
                    "action": "delete_pod",
                    "label": f"Delete Stuck Pod {name}",
                    "description": "Force-delete the pending pod",
                    "params": {"name": name, "namespace": ns},
                    "risk": "low",
                })
            if "oom" in title or "oom" in desc or "oomkilled" in root_cause:
                actions.append({
                    "action": "restart_pod",
                    "label": f"Restart OOMKilled Pod {name}",
                    "description": "Delete the OOMKilled pod so it restarts with fresh memory",
                    "params": {"name": name, "namespace": ns},
                    "risk": "low",
                })
            if "image" in root_cause or "imagepull" in root_cause:
                actions.append({
                    "action": "restart_pod",
                    "label": f"Retry Image Pull for {name}",
                    "description": "Delete pod to retry image pull",
                    "params": {"name": name, "namespace": ns},
                    "risk": "low",
                })

        elif kind == "Deployment":
            actions.append({
                "action": "restart_deployment",
                "label": f"Rolling Restart {name}",
                "description": "Trigger a rolling restart of all pods in the deployment",
                "params": {"name": name, "namespace": ns},
                "risk": "medium",
            })
            actions.append({
                "action": "scale_deployment",
                "label": f"Scale {name} to 1 replica",
                "description": "Scale down to 1 replica, then scale back up",
                "params": {"name": name, "namespace": ns, "replicas": 1},
                "risk": "medium",
            })

        elif kind == "PersistentVolumeClaim":
            if "pending" in title or "pending" in desc:
                actions.append({
                    "action": "delete_pvc",
                    "label": f"Delete PVC {name}",
                    "description": "Delete the pending PVC so it can be recreated with correct storage class",
                    "params": {"name": name, "namespace": ns},
                    "risk": "high",
                })

        elif kind == "Node":
            actions.append({
                "action": "cordon_node",
                "label": f"Cordon Node {name}",
                "description": "Prevent new pods from being scheduled on this node",
                "params": {"name": name},
                "risk": "medium",
            })
            actions.append({
                "action": "uncordon_node",
                "label": f"Uncordon Node {name}",
                "description": "Allow pods to be scheduled on this node again",
                "params": {"name": name},
                "risk": "low",
            })

        # Fallback: if it's a pod-related incident, always offer restart
        if not actions and kind == "Pod":
            actions.append({
                "action": "restart_pod",
                "label": f"Restart Pod {name}",
                "description": "Delete the pod to trigger a restart",
                "params": {"name": name, "namespace": ns},
                "risk": "low",
            })

        return actions

    def execute_action(self, action: str, params: dict) -> dict:
        """Execute a remediation action. Returns result dict."""
        self._init_client()
        try:
            if action == "restart_pod" or action == "delete_pod":
                return self._delete_pod(params["name"], params["namespace"])
            elif action == "restart_deployment":
                return self._restart_deployment(params["name"], params["namespace"])
            elif action == "scale_deployment":
                return self._scale_deployment(params["name"], params["namespace"], params.get("replicas", 1))
            elif action == "delete_pvc":
                return self._delete_pvc(params["name"], params["namespace"])
            elif action == "cordon_node":
                return self._cordon_node(params["name"], True)
            elif action == "uncordon_node":
                return self._cordon_node(params["name"], False)
            else:
                return {"success": False, "error": f"Unknown action: {action}"}
        except Exception as e:
            logger.error(f"Remediation failed: {action} {params} — {e}")
            return {"success": False, "error": str(e)}

    def _delete_pod(self, name: str, namespace: str) -> dict:
        self._core_v1.delete_namespaced_pod(
            name=name, namespace=namespace,
            body=client.V1DeleteOptions(grace_period_seconds=30)
        )
        logger.info(f"Remediation: Deleted pod {name} in {namespace}")
        return {"success": True, "message": f"Pod '{name}' deleted in namespace '{namespace}'. Controller will recreate it."}

    def _restart_deployment(self, name: str, namespace: str) -> dict:
        now = datetime.utcnow().isoformat()
        body = {
            "spec": {
                "template": {
                    "metadata": {
                        "annotations": {
                            "cluster-insight/restartedAt": now
                        }
                    }
                }
            }
        }
        self._apps_v1.patch_namespaced_deployment(name=name, namespace=namespace, body=body)
        logger.info(f"Remediation: Rolling restart of deployment {name} in {namespace}")
        return {"success": True, "message": f"Deployment '{name}' rolling restart triggered in namespace '{namespace}'."}

    def _scale_deployment(self, name: str, namespace: str, replicas: int) -> dict:
        body = {"spec": {"replicas": replicas}}
        self._apps_v1.patch_namespaced_deployment_scale(name=name, namespace=namespace, body=body)
        logger.info(f"Remediation: Scaled deployment {name} in {namespace} to {replicas}")
        return {"success": True, "message": f"Deployment '{name}' scaled to {replicas} replica(s) in namespace '{namespace}'."}

    def _delete_pvc(self, name: str, namespace: str) -> dict:
        self._core_v1.delete_namespaced_persistent_volume_claim(name=name, namespace=namespace)
        logger.info(f"Remediation: Deleted PVC {name} in {namespace}")
        return {"success": True, "message": f"PVC '{name}' deleted in namespace '{namespace}'."}

    def _cordon_node(self, name: str, cordon: bool) -> dict:
        body = {"spec": {"unschedulable": cordon}}
        self._core_v1.patch_node(name=name, body=body)
        action_word = "cordoned" if cordon else "uncordoned"
        logger.info(f"Remediation: {action_word} node {name}")
        return {"success": True, "message": f"Node '{name}' {action_word}."}
