"""
Demo Chaos Scenarios
Injects simulated failures into a real K8s cluster for demonstration purposes.
Usage: python -m demo.chaos_scenarios --scenario <name>
"""

import argparse
import sys
import time
import yaml

try:
    from kubernetes import client, config as k8s_config
    K8S_AVAILABLE = True
except ImportError:
    K8S_AVAILABLE = False
    print("WARNING: kubernetes package not available. Install with: pip install kubernetes")


NAMESPACE = "cluster-insight-demo"


def ensure_namespace(core_v1):
    """Create the demo namespace if it doesn't exist."""
    try:
        core_v1.read_namespace(NAMESPACE)
    except client.exceptions.ApiException:
        ns = client.V1Namespace(metadata=client.V1ObjectMeta(name=NAMESPACE))
        core_v1.create_namespace(ns)
        print(f"Created namespace: {NAMESPACE}")


def scenario_crashloop(apps_v1, core_v1):
    """Deploy a pod that will CrashLoop."""
    print("Deploying CrashLoop scenario...")
    ensure_namespace(core_v1)

    deployment = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": "crashloop-demo", "namespace": NAMESPACE},
        "spec": {
            "replicas": 1,
            "selector": {"matchLabels": {"app": "crashloop-demo"}},
            "template": {
                "metadata": {"labels": {"app": "crashloop-demo"}},
                "spec": {
                    "containers": [{
                        "name": "crasher",
                        "image": "busybox",
                        "command": ["sh", "-c", "echo 'Starting...'; sleep 2; echo 'FATAL ERROR: Config not found'; exit 1"],
                    }],
                },
            },
        },
    }

    try:
        apps_v1.create_namespaced_deployment(NAMESPACE, deployment)
        print("CrashLoop deployment created. Pod will start crash-looping in ~30s.")
    except client.exceptions.ApiException as e:
        if e.status == 409:
            print("CrashLoop deployment already exists.")
        else:
            raise


def scenario_oom(apps_v1, core_v1):
    """Deploy a pod that will get OOMKilled."""
    print("Deploying OOM scenario...")
    ensure_namespace(core_v1)

    deployment = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": "oom-demo", "namespace": NAMESPACE},
        "spec": {
            "replicas": 1,
            "selector": {"matchLabels": {"app": "oom-demo"}},
            "template": {
                "metadata": {"labels": {"app": "oom-demo"}},
                "spec": {
                    "containers": [{
                        "name": "memory-hog",
                        "image": "python:3.11-slim",
                        "command": ["python", "-c",
                                    "import time; data = []; "
                                    "[data.append('x' * 10**6) for _ in range(500)]; "
                                    "time.sleep(3600)"],
                        "resources": {
                            "limits": {"memory": "64Mi"},
                            "requests": {"memory": "32Mi"},
                        },
                    }],
                },
            },
        },
    }

    try:
        apps_v1.create_namespaced_deployment(NAMESPACE, deployment)
        print("OOM deployment created. Pod will be OOMKilled shortly.")
    except client.exceptions.ApiException as e:
        if e.status == 409:
            print("OOM deployment already exists.")
        else:
            raise


def scenario_pending_pvc(core_v1):
    """Create a PVC that will stay in Pending state."""
    print("Deploying Pending PVC scenario...")
    ensure_namespace(core_v1)

    pvc = client.V1PersistentVolumeClaim(
        metadata=client.V1ObjectMeta(name="nonexistent-storage", namespace=NAMESPACE),
        spec=client.V1PersistentVolumeClaimSpec(
            access_modes=["ReadWriteOnce"],
            resources=client.V1ResourceRequirements(requests={"storage": "100Gi"}),
            storage_class_name="nonexistent-storage-class",
        ),
    )

    try:
        core_v1.create_namespaced_persistent_volume_claim(NAMESPACE, pvc)
        print("Pending PVC created. It will stay in Pending state (storage class doesn't exist).")
    except client.exceptions.ApiException as e:
        if e.status == 409:
            print("PVC already exists.")
        else:
            raise


def scenario_unschedulable(apps_v1, core_v1):
    """Deploy a pod requesting resources that don't exist."""
    print("Deploying Unschedulable Pod scenario...")
    ensure_namespace(core_v1)

    deployment = {
        "apiVersion": "apps/v1",
        "kind": "Deployment",
        "metadata": {"name": "unschedulable-demo", "namespace": NAMESPACE},
        "spec": {
            "replicas": 1,
            "selector": {"matchLabels": {"app": "unschedulable-demo"}},
            "template": {
                "metadata": {"labels": {"app": "unschedulable-demo"}},
                "spec": {
                    "containers": [{
                        "name": "gpu-requester",
                        "image": "busybox",
                        "command": ["sleep", "3600"],
                        "resources": {
                            "limits": {"nvidia.com/gpu": "100"},
                        },
                    }],
                },
            },
        },
    }

    try:
        apps_v1.create_namespaced_deployment(NAMESPACE, deployment)
        print("Unschedulable deployment created. Pod will stay Pending (requesting 100 GPUs).")
    except client.exceptions.ApiException as e:
        if e.status == 409:
            print("Unschedulable deployment already exists.")
        else:
            raise


def cleanup(apps_v1, core_v1):
    """Remove all demo resources."""
    print(f"Cleaning up namespace {NAMESPACE}...")
    try:
        core_v1.delete_namespace(NAMESPACE, body=client.V1DeleteOptions())
        print(f"Namespace {NAMESPACE} deleted.")
    except client.exceptions.ApiException as e:
        if e.status == 404:
            print("Namespace already deleted.")
        else:
            raise


def main():
    parser = argparse.ArgumentParser(description="ClusterInsight Demo Chaos Scenarios")
    parser.add_argument("--scenario", choices=["crashloop", "oom", "pvc", "unschedulable", "all", "cleanup"],
                        required=True, help="Scenario to run")
    parser.add_argument("--kubeconfig", default=None, help="Path to kubeconfig")
    args = parser.parse_args()

    if not K8S_AVAILABLE:
        print("ERROR: kubernetes package required. pip install kubernetes")
        sys.exit(1)

    if args.kubeconfig:
        k8s_config.load_kube_config(config_file=args.kubeconfig)
    else:
        try:
            k8s_config.load_incluster_config()
        except k8s_config.ConfigException:
            k8s_config.load_kube_config()

    core_v1 = client.CoreV1Api()
    apps_v1 = client.AppsV1Api()

    scenarios = {
        "crashloop": lambda: scenario_crashloop(apps_v1, core_v1),
        "oom": lambda: scenario_oom(apps_v1, core_v1),
        "pvc": lambda: scenario_pending_pvc(core_v1),
        "unschedulable": lambda: scenario_unschedulable(apps_v1, core_v1),
        "cleanup": lambda: cleanup(apps_v1, core_v1),
    }

    if args.scenario == "all":
        for name in ["crashloop", "oom", "pvc", "unschedulable"]:
            scenarios[name]()
            time.sleep(2)
        print("\nAll chaos scenarios deployed! ClusterInsight should detect them within 1-2 minutes.")
    else:
        scenarios[args.scenario]()


if __name__ == "__main__":
    main()
