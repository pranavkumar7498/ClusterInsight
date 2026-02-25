# ClusterInsight — AI-Powered Kubernetes Cluster Monitoring & Diagnostics

ClusterInsight is a multi-tenant, multi-cluster Kubernetes monitoring platform that continuously watches your clusters, detects issues (CrashLoops, OOMKills, node failures, PVC issues, degraded deployments), performs **automated root cause analysis**, and provides **one-click remediation** — all through a modern web dashboard.

## Key Features

- **Multi-Cluster, Multi-Tenant** — Register your organization, add multiple K8s clusters via API server + bearer token, and monitor them all from a single dashboard
- **Real-Time Monitoring** — Continuous collection of pods, nodes, deployments, PVCs, and events across all clusters (configurable interval)
- **AI-Powered Root Cause Analysis** — Built-in rule engine correlates events, logs, and container states to produce specific RCA. Optionally uses an LLM (HuggingFace, OpenAI, etc.) for deeper analysis
- **One-Click Auto-Remediation** — Quick Actions on every incident: restart pods, rolling restart deployments, scale replicas, delete stuck PVCs — with confirmation prompts and risk labels
- **Namespace-Level Diagnostics** — Deep-dive into any namespace: run a diagnostic to get per-resource RCA, remedies, and Quick Actions
- **AI Chat (Natural Language Queries)** — Ask questions like "why is my pod failing?" or "show crashlooping pods" and get answers grounded in live cluster data
- **Incident Timeline** — Correlated event cascade visualization showing how failures propagate
- **JSON Export** — Export all incidents, RCA, remedies, and cluster health as JSON from the UI or via API

## Architecture

```
┌──────────────────────────────────────────────────────────────┐
│                       ClusterInsight                         │
│                                                              │
│  ┌──────────────┐  ┌──────────────┐  ┌─────────────────┐    │
│  │  K8s Data    │─▶│  Log & Event │─▶│  AI / LLM       │    │
│  │  Collector   │  │  Aggregator  │  │  Analysis Engine │    │
│  │              │  │              │  │                  │    │
│  │ Pods, Nodes  │  │ Error Logs   │  │ Rule-based RCA   │    │
│  │ Events, PVCs │  │ Structured   │  │ + optional LLM   │    │
│  │ Deployments  │  │ Context      │  │ (HuggingFace /   │    │
│  │              │  │              │  │  OpenAI / any)    │    │
│  └──────────────┘  └──────────────┘  └────────┬──────────┘   │
│                                                │              │
│  ┌─────────────────────────────────────────────▼───────────┐  │
│  │           FastAPI Backend + React Dashboard              │  │
│  │  Dashboard  │ Incidents  │ Diagnostics │ AI Chat         │  │
│  │  Remediation│ Timeline   │ Export      │ Cluster Settings│  │
│  └─────────────────────────────────────────────────────────┘  │
└──────────────────────────────────────────────────────────────┘
```

## Quick Start

### Prerequisites

- **Python 3.10+**
- **Node.js 18+** and npm
- Access to one or more Kubernetes clusters (API server URL + bearer token)

### 1. Install Dependencies

```bash
cd cluster_insight

# Backend
pip install -r requirements.txt

# Frontend
cd frontend
npm install
cd ..
```

### 2. Configure Environment

```bash
# Edit .env with your settings
vi .env
```

Key settings in `.env`:

| Variable | Default | Description |
|----------|---------|-------------|
| `DEMO_MODE` | `false` | Set `true` to run with simulated data (no real K8s needed) |
| `OPENAI_API_KEY` | *(empty)* | HuggingFace or OpenAI API key (optional — built-in analysis works without it) |
| `OPENAI_BASE_URL` | *(empty)* | LLM provider base URL (e.g. `https://router.huggingface.co/v1/` for HuggingFace) |
| `LLM_MODEL` | `gpt-4` | Model name (e.g. `meta-llama/Llama-3.3-70B-Instruct` for HuggingFace) |
| `COLLECTOR_INTERVAL` | `30` | Seconds between data collection cycles |
| `WEBHOOK_URL` | *(empty)* | Webhook URL for alerts |
| `SLACK_WEBHOOK_URL` | *(empty)* | Slack incoming webhook URL |

### 3. Start the Services

```bash
# Terminal 1 — Backend
cd cluster_insight
uvicorn backend.main:app --host 0.0.0.0 --port 8000

# Terminal 2 — Frontend
cd cluster_insight/frontend
npx vite --host 0.0.0.0
```

### 4. Open the Dashboard

Open **http://localhost:5173** in your browser.

### 5. First-Time Setup

1. **Register** your organization (org name, slug, admin email, password)
2. **Add a cluster** — go to Cluster Settings, enter your K8s API server URL and bearer token
3. The pipeline starts automatically — within 30 seconds you'll see live cluster data on the dashboard

## How to Use

### Dashboard
- Select a cluster from the dropdown to view health, incidents, nodes, and events
- Expand any incident card to see **RCA**, **AI Summary**, and **Quick Actions**
- Click Quick Actions (Restart Pod, Rolling Restart, Scale, etc.) with confirmation prompts
- Use the **Export** button to download all data as JSON

### Namespace Diagnostics
- Click **Diagnostics** from the dashboard header
- Select a namespace and click **Run Diagnostic**
- View per-resource RCA, remedies, and Quick Actions for each issue

### AI Chat
- Click the chat icon (bottom-right corner)
- Ask questions like:
  - *"Why is wrong-deployment-pod failing?"*
  - *"Show crashlooping pods"*
  - *"What are the pending PVCs?"*
  - *"Give me cluster health summary"*
- Keyword queries return structured results instantly; complex questions are sent to the LLM (if configured)

### Export Data (CLI)
```bash
# Export all incidents with RCA
curl -s http://localhost:8000/api/incidents/export | python3 -m json.tool

# Filter by namespace
curl -s "http://localhost:8000/api/incidents/export?namespace=powermax" | python3 -m json.tool

# Export remedies
curl -s http://localhost:8000/api/remedies | python3 -m json.tool
```

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| POST | `/api/auth/register` | Register a new organization |
| POST | `/api/auth/login` | Login and get JWT token |
| GET | `/api/auth/me` | Get current user info |
| GET | `/api/clusters` | List clusters for your tenant |
| POST | `/api/clusters` | Add a new cluster |
| DELETE | `/api/clusters/{id}` | Remove a cluster |
| GET | `/api/dashboard?cluster_id=` | Full dashboard data |
| GET | `/api/namespaces?cluster_id=` | List namespaces |
| GET | `/api/namespaces/{ns}/dashboard?cluster_id=` | Namespace overview |
| POST | `/api/namespaces/{ns}/diagnose?cluster_id=` | Run namespace diagnostic |
| GET | `/api/incidents/export` | Export incidents as JSON |
| GET | `/api/remedies` | Export remedies as JSON |
| POST | `/api/incidents/{id}/actions?cluster_id=` | Get remediation actions for an incident |
| POST | `/api/remediate?cluster_id=` | Execute a remediation action |
| POST | `/api/query?cluster_id=` | Natural language query |
| GET | `/api/timeline?cluster_id=` | Incident timeline |
| GET | `/api/health` | Health check |

## Tech Stack

- **Backend**: Python 3, FastAPI, SQLAlchemy, Pydantic
- **Frontend**: React 18, TailwindCSS, Lucide Icons, Vite
- **K8s Integration**: Official Kubernetes Python client
- **AI/LLM**: OpenAI-compatible API (HuggingFace, OpenAI, Ollama, vLLM) + built-in rule engine
- **Database**: SQLite
- **Auth**: JWT-based multi-tenant authentication

## Project Structure

```
cluster_insight/
├── backend/
│   ├── main.py              # FastAPI app, routes, pipeline orchestration
│   ├── k8s_collector.py     # Kubernetes data collector
│   ├── log_aggregator.py    # Log & event aggregator, context builder
│   ├── llm_engine.py        # AI/LLM analysis engine + built-in RCA
│   ├── nl_query.py          # Natural language query engine
│   ├── remediation.py       # Auto-remediation engine
│   ├── alerting.py          # Webhook & Slack alerting
│   ├── models.py            # Pydantic models
│   ├── database.py          # SQLAlchemy database layer
│   └── config.py            # Configuration
├── frontend/
│   ├── src/
│   │   ├── App.jsx          # Main dashboard
│   │   ├── api.js           # API client
│   │   ├── pages/
│   │   │   ├── LoginPage.jsx
│   │   │   ├── ClusterSettingsPage.jsx
│   │   │   └── NamespaceDiagnosticPage.jsx
│   │   └── components/
│   │       ├── NLQueryChat.jsx
│   │       └── IncidentTimeline.jsx
│   ├── package.json
│   └── vite.config.js
├── .env                     # Environment configuration
└── requirements.txt         # Python dependencies
```

## License

Apache 2.0
