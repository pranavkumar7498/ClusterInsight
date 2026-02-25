import os
from dotenv import load_dotenv

load_dotenv()


class Settings:
    # Kubernetes
    K8S_IN_CLUSTER: bool = os.getenv("K8S_IN_CLUSTER", "false").lower() == "true"
    K8S_KUBECONFIG: str = os.getenv("KUBECONFIG", os.path.expanduser("~/.kube/config"))
    K8S_API_SERVER: str = os.getenv("K8S_API_SERVER", "")          # e.g. https://10.0.0.1:6443
    K8S_BEARER_TOKEN: str = os.getenv("K8S_BEARER_TOKEN", "")      # service account token
    K8S_SKIP_TLS_VERIFY: bool = os.getenv("K8S_SKIP_TLS_VERIFY", "true").lower() == "true"
    K8S_NAMESPACE: str = os.getenv("K8S_NAMESPACE", "default")
    WATCH_ALL_NAMESPACES: bool = os.getenv("WATCH_ALL_NAMESPACES", "true").lower() == "true"

    # LLM
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "")
    OPENAI_BASE_URL: str = os.getenv("OPENAI_BASE_URL", "")
    LLM_MODEL: str = os.getenv("LLM_MODEL", "gpt-4")
    LLM_TEMPERATURE: float = float(os.getenv("LLM_TEMPERATURE", "0.3"))

    # Database
    DATABASE_URL: str = os.getenv("DATABASE_URL", "sqlite+aiosqlite:///./cluster_insight.db")

    # Polling intervals (seconds)
    COLLECTOR_INTERVAL: int = int(os.getenv("COLLECTOR_INTERVAL", "30"))
    LOG_AGGREGATOR_INTERVAL: int = int(os.getenv("LOG_AGGREGATOR_INTERVAL", "60"))
    ANALYSIS_INTERVAL: int = int(os.getenv("ANALYSIS_INTERVAL", "120"))

    # Alerting
    WEBHOOK_URL: str = os.getenv("WEBHOOK_URL", "")
    SLACK_WEBHOOK_URL: str = os.getenv("SLACK_WEBHOOK_URL", "")
    ALERT_SEVERITY_THRESHOLD: str = os.getenv("ALERT_SEVERITY_THRESHOLD", "warning")

    # Server
    HOST: str = os.getenv("HOST", "0.0.0.0")
    PORT: int = int(os.getenv("PORT", "8000"))

    # Demo mode (uses simulated data instead of real K8s)
    DEMO_MODE: bool = os.getenv("DEMO_MODE", "true").lower() == "true"


settings = Settings()
