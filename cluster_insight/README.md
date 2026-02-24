# ClusterInsight — AI-Powered Kubernetes Cluster Monitoring & Diagnostics

ClusterInsight is an intelligent system that continuously monitors Kubernetes clusters, detects issues (CrashLoops, OOMKills, node failures, PVC issues, degraded deployments), and explains them in **plain English** using AI/LLM analysis.

## Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                     ClusterInsight                          │
│                                                             │
│  ┌──────────────┐   ┌──────────────┐   ┌────────────────┐  │
│  │ M1: K8s Data │──▶│ M2: Log &    │──▶│ M3: AI/LLM    │  │
│  │   Collector  │   │   Metric     │   │   Integration  │  │
│  │              │   │   Aggregator │   │                │  │
│  │ - Pods       │   │ - Pod Logs   │   │ - GPT-4 /     │  │
│  │ - Nodes      │   │ - Error      │   │   Built-in    │  │
│  │ - Events     │   │   Extraction │   │ - Root Cause  │  │
│  │ - PVCs       │   │ - Structured │   │ - Remediation │  │
│  │ - Deploys    │   │   Context    │   │   Steps       │  │
│  └──────────────┘   └──────────────┘   └───────┬────────┘  │
│                                                 │           │
│  ┌──────────────────────────────────────────────▼────────┐  │
│  │              M4: API + Dashboard (FastAPI + React)     │  │
│  │  - Cluster health overview     - Node status          │  │
│  │  - AI-generated summaries      - Warning events       │  │
│  │  - Incident list with details  - Recommendations      │  │
│  └──────────────────────────────────────────────┬────────┘  │
│                                                 │           │
│  ┌──────────────────────────────────────────────▼────────┐  │
│  │          M5: Alerting + Integration                   │  │
│  │  - Webhook alerts    - Slack notifications            │  │
│  │  - Severity filtering - Alert deduplication           │  │
│  └───────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────┘
```

## Features

- **Real-time K8s Monitoring**: Watches pods, nodes, deployments, PVCs, and events
- **Log Collection**: Extracts error logs from failing/crashing containers
- **AI-Powered Diagnostics**: Generates plain-English root cause analysis and remediation steps
- **Built-in Analysis Engine**: Works without an LLM API key (rule-based fallback)
- **Modern Dashboard**: React + TailwindCSS UI with cluster health visualization
- **Alerting**: Webhook and Slack notifications for critical incidents
- **Demo Mode**: Runs with simulated cluster data — no real K8s cluster needed

## Quick Start

### Option 1: Demo Mode (No K8s Required)

```bash
# 1. Install Python dependencies
cd cluster_insight
pip install -r requirements.txt

# 2. Start the backend (demo mode is enabled by default)
uvicorn backend.main:app --host 0.0.0.0 --port 8000

# 3. In another terminal, install & start the frontend
cd frontend
npm install
npm run dev
```

Open http://localhost:5173 to see the dashboard.

### Option 2: Docker Compose

```bash
cd cluster_insight
cp .env.example .env
# Edit .env if you want to set OPENAI_API_KEY for LLM-powered analysis

docker-compose up --build
```

- **Dashboard**: http://localhost:3000
- **API**: http://localhost:8000/api/dashboard

### Option 3: Deploy to Kubernetes

```bash
# Apply RBAC, ConfigMap, Deployment, Service
kubectl apply -f k8s/rbac.yaml
kubectl apply -f k8s/configmap.yaml
kubectl apply -f k8s/deployment.yaml
kubectl apply -f k8s/service.yaml

# Access via NodePort
# API: http://<node-ip>:30800
# UI:  http://<node-ip>:30801
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/api/health` | Health check |
| GET | `/api/dashboard` | Full dashboard data (health, incidents, AI summary) |
| GET | `/api/cluster/snapshot` | Raw K8s resource snapshot |
| GET | `/api/cluster/context` | Structured context sent to AI |
| GET | `/api/incidents` | List incidents (filter by `?status=open`) |
| POST | `/api/incidents/{id}/acknowledge` | Acknowledge an incident |
| POST | `/api/incidents/{id}/resolve` | Resolve an incident |
| GET | `/api/analysis/latest` | Latest AI analysis from database |
| POST | `/api/analysis/trigger` | Manually trigger new analysis cycle |
| GET | `/api/pods` | List all pods |
| GET | `/api/nodes` | List all nodes |
| GET | `/api/deployments` | List all deployments |
| GET | `/api/events` | List recent events |
| GET | `/api/pvcs` | List PVCs |

## Demo Chaos Scenarios

Inject real failures into a K8s cluster for demonstration:

```bash
# Deploy all chaos scenarios
python -m demo.chaos_scenarios --scenario all

# Individual scenarios
python -m demo.chaos_scenarios --scenario crashloop
python -m demo.chaos_scenarios --scenario oom
python -m demo.chaos_scenarios --scenario pvc
python -m demo.chaos_scenarios --scenario unschedulable

# Clean up
python -m demo.chaos_scenarios --scenario cleanup
```

## Configuration

Copy `.env.example` to `.env` and configure:

| Variable | Default | Description |
|----------|---------|-------------|
| `DEMO_MODE` | `true` | Use simulated data (no real K8s needed) |
| `OPENAI_API_KEY` | `` | OpenAI API key for LLM analysis (optional) |
| `LLM_MODEL` | `gpt-4` | LLM model to use |
| `COLLECTOR_INTERVAL` | `30` | Seconds between data collection cycles |
| `WEBHOOK_URL` | `` | Generic webhook URL for alerts |
| `SLACK_WEBHOOK_URL` | `` | Slack incoming webhook URL |
| `ALERT_SEVERITY_THRESHOLD` | `warning` | Minimum severity to trigger alerts |

## Tech Stack

- **Backend**: Python, FastAPI, SQLAlchemy
- **Frontend**: React 18, TailwindCSS, Lucide Icons, Vite
- **K8s Integration**: Official Kubernetes Python client
- **AI/LLM**: OpenAI GPT-4 (with built-in fallback)
- **Database**: SQLite
- **Deployment**: Docker, Docker Compose, Kubernetes manifests
- **Monitoring Integration**: Prometheus-compatible, Grafana-ready

## Team Roles

| Member | Role | Focus |
|--------|------|-------|
| M1 | K8s Data Collector | `backend/k8s_collector.py` |
| M2 | Log & Metric Aggregator | `backend/log_aggregator.py` |
| M3 | AI/LLM Integration | `backend/llm_engine.py` |
| M4 | API + Dashboard | `backend/main.py` + `frontend/` |
| M5 | Alerting + Demo | `backend/alerting.py` + `demo/` |

## License

Part of the Omnia project.
