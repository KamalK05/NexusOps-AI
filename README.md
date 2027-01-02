<div align="center">

# ⚡ NexusOps-AI — AI IT & HR Operations

**Automate ticket triage, Jira Cloud dispatch & webhooks, leave & approval workflows, enterprise policy Q&A, SOP document polishing, feedback-to-eval loops, and real-time observability — all from one decoupled AI command center.**

![Python](https://img.shields.io/badge/Python-3.12-3776AB?style=for-the-badge&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-Backend-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![React](https://img.shields.io/badge/React%20%2B%20Vite-UI-61DAFB?style=for-the-badge&logo=react&logoColor=black)
![Recharts](https://img.shields.io/badge/Recharts-Observability-22B5BF?style=for-the-badge)
![LangGraph](https://img.shields.io/badge/LangGraph-Agentic-7C3AED?style=for-the-badge)
![ChromaDB](https://img.shields.io/badge/ChromaDB-Hybrid%20RAG-F97316?style=for-the-badge)

</div>

---

## ✨ Why NexusOps-AI?

Modern IT & HR teams juggle repetitive tickets, scattered runbooks, leave approvals, and messy incident drafts. **NexusOps-AI** brings them together behind a clean **FastAPI + React (Vite)** monorepo architecture powered by stateful **LangGraph** agents, **hybrid RAG**, **Recharts** telemetry dashboards, and production-grade guardrails.

| Capability | What It Does |
| :--- | :--- |
| 🎫 **Smart Ticket Triage & Bidirectional Jira Sync** | Classifies IT (`CORPIT-*`) & HR (`CORPHR-*`) requests, creates Jira Cloud issues, keeps SQLite in two-phase sync, and receives secret-verified Jira Cloud webhooks (`/api/v1/webhooks/jira`) with atomic `BEGIN IMMEDIATE` updates and clean, deduplicated logging. |
| 🗓️ **Leave Management & Self-Service** | Weekend-aware business-day calculation (Mon–Fri), overlap blocking across `PENDING`/`APPROVED` requests, pending-balance accounting (`effective_available = remaining - pending`), and atomic deduction on manager approval without creating redundant `CORPHR-*` tickets. |
| ✅ **Manager Approval Chains & RBAC** | Role-based approval workflows (`LEAVE_REQUEST`, `HARDWARE_UPGRADE`, etc.) with pre-LLM HR/Admin lifecycle gating, generic follow-up question protection (`is_reply_to_assistant_question`), and strict anti-spoofing (`approver_id`/`employee_id`/`triggered_by` enforced from session identity). |
| 🚀 **Lifecycle Workflows** | Automated employee **Onboarding** and **Offboarding** ticket fan-out (`CORPIT-*` & `CORPHR-*`) with authenticated `triggered_by` audit records and Mail MCP notifications. |
| 🤖 **Automated Batch Dispatch & SLA Monitor** | Background workers assign unassigned `Open` tickets to specialists with the lowest workload and send idempotent SLA warning/breach alerts. |
| 📚 **Hybrid Policy & Runbook Q&A** | Fuses **ChromaDB** cosine similarity with **BM25** lexical search, applies a `0.55` relevance threshold to suppress out-of-KB false positives, supports typo-tolerant semantic routing (`"VPN pilocy"`), and cites exact local Markdown policy anchors while bypassing KB search on multi-turn self-service follow-ups. |
| ⚡ **Node-Level NDJSON Streaming & Fast-Paths** | `/api/v1/chat/stream` emits clean `stream_mode="updates"` node traces rendered as a vertical pulse timeline in `ChatTab.tsx`, paired with intent-scoped tool binding (`INTENT_TOOL_MAP`) and deterministic fast-paths for empty `list_approvals` lookups. |
| 👍 **User Feedback & Promote-to-Eval Loop** | Thumbs up/down ratings per assistant turn persisted in SQLite `message_feedback`, RBAC-scoped `FeedbackReviewPanel.tsx`, and one-click promotion of dislikes to `backend/evals/promoted_feedback_evals.jsonl` (gitignored runtime staging inbox). |
| 📧 **Mail MCP Integration** | Standalone FastMCP Streamable HTTP server (`0.0.0.0:8001`) paired with `mail_mcp_client.py` for user-initiated emails and automated ticket/approval/SLA notifications. |
| 📝 **HITL Document Polisher** | Streams a 6-node **Plan → Approve → Execute → Review → Judge → Grounding** pipeline for `.md`, `.txt`, and `.docx` files. |
| 📊 **Observability & Analytics** | Stores structured telemetry in indexed SQLite `telemetry_events` and visualizes tool usage, avg latency, prompt/completion tokens, estimated USD cost, SLA compliance, and process/node breakdown with **Recharts**. |
| 🛡️ **Enterprise Guardrails** | JWT authentication, reversible PII redaction, multi-provider LLM fallbacks (OpenAI → Gemini → Ollama), and `pybreaker` circuit breakers. |

---

## 🧭 Quick Navigation

- [Project Architecture Flow](#-project-architecture-flow)
- [Main Agentic Workflow](#-main-agentic-workflow)
- [Document Polisher Workflow](#-document-polisher-workflow)
- [Project Structure](#-project-structure)
- [Try It With Sample Docs](#-try-it-with-sample-docs)
- [Quick Start](#-quick-start)
- [Testing & Evaluation](#-testing--evaluation)
- [Documentation Map](#-documentation-map)

---

## 🏗️ Project Architecture Flow

```mermaid
flowchart LR
    subgraph UI["Frontend (frontend/)"]
        A["React + Vite App\nfrontend/src/App.tsx"] --> B["Tab Components\nSidebar · Login · Chat · Tickets · Approvals · Leaves · Polisher · Logs · Feedback"]
        B --> B2["Analytics & Observability\nAnalyticsCards · ObservabilityDashboard · FeedbackReviewPanel"]
        A --> C["API Client Modules\nfrontend/src/lib/{http,auth,chat,tickets,approvals,leaves,notifications,ops,quickActions}.ts"]
    end

    subgraph API["Backend API (backend/api/)"]
        C -->|HTTP / JSON & NDJSON| D["FastAPI Gateway & Routers\nmain.py · deps.py · auth_router.py · chat_router.py · tickets_router.py · approvals_router.py · leaves_router.py · documents_router.py · notifications_router.py · ops_router.py · webhooks.py · schemas.py"]
    end

    subgraph Core["Orchestration (backend/src/)"]
        D --> E["Main Agent Graph\nbackend/src/agents/main_graph.py"]
        D --> F["Workflows\ndoc_refiner · approval_service · lifecycle_service"]
        D --> G["Background Workers\nbatch_assigner · sla_monitor"]
        E --> H["Tools Package\nbackend/src/tools/"]
        F --> I["Doc I/O\nbackend/src/workflows/doc_io.py"]
    end

    subgraph Data["Storage & External Services"]
        H --> J[("ChromaDB\nbackend/data/chroma_db")]
        H --> K["Jira Cloud Client\nbackend/src/client/jira_client.py"]
        H --> N["Mail MCP Client\nbackend/src/client/mail_mcp_client.py"]
        N --> O["Mail MCP Server (:8001)\nbackend/mail_mcp_server.py"]
        E --> L[("SQLite Checkpoints & App DB\nbackend/data/sqlite-db/")]
        G --> K
        M["KB Ingestion\nbackend/src/knowledge/kb_ingestion.py"] --> J
    end
```

---

## 🔄 Main Agentic Workflow

```mermaid
stateDiagram-v2
    [*] --> LoadState : Thread ID / Checkpointer (checkpoints.db)
    LoadState --> InputGuardrail : PII Scrubbing (backend/src/security/pii_guard.py)
    InputGuardrail --> IntentRouter : Pre-LLM RBAC + Follow-Up Guard + Intent Router
    IntentRouter --> KBSearch : ChromaDB + BM25 (min_hybrid_score=0.55)
    IntentRouter --> SelfServiceTool : Leave / Approvals / Expenses / HR Letter
    IntentRouter --> JiraTool : backend/src/tools/ -> client/jira_client.py
    IntentRouter --> MailTool : backend/src/tools/ -> client/mail_mcp_client.py
    IntentRouter --> DirectReply : General IT Ops Q&A / Fast-Path Replies
    KBSearch --> SynthesizeResponse
    SelfServiceTool --> SynthesizeResponse
    JiraTool --> SynthesizeResponse
    MailTool --> SynthesizeResponse
    DirectReply --> SynthesizeResponse
    SynthesizeResponse --> RestorePII : Tool Guardrails + Restore Placeholders
    RestorePII --> [*] : Persist Checkpoint & Return
```

---

## 📝 Document Polisher Workflow

```mermaid
flowchart TD
    A["Upload Draft\n.md / .txt / .docx"] --> B["Parse Document\nbackend/src/workflows/doc_io.py"]
    B --> C["PII Scrub / Guardrail\nbackend/src/security/pii_guard.py"]
    C --> D["Plan & Human Approval\nlanggraph interrupt/resume"]
    D --> E["Execute & Review\nResilient LLM Chain"]
    E --> F{"Judge Score >= 8.5?"}
    F -->|Needs Revision| E
    F -->|Pass| G["Grounding Check & Export\nbackend/src/workflows/doc_io.py"]
    G --> H["UI Preview & Download\nfrontend/src/components/PolisherTab.tsx"]
```

---

## 📂 Project Structure

```text
NexusOps-AI/
├── backend/
│   ├── api/
│   │   ├── __init__.py
│   │   ├── main.py                      # FastAPI gateway, lifespan bootstrap & router registration
│   │   ├── deps.py                      # Shared auth/RBAC & request dependencies
│   │   ├── auth_router.py               # JWT login & session endpoints
│   │   ├── chat_router.py               # Chat, NDJSON node streaming, sessions & feedback routes
│   │   ├── tickets_router.py            # Ticket CRUD, transitions & Jira sync endpoints
│   │   ├── approvals_router.py          # Manager approval queue & decision endpoints
│   │   ├── leaves_router.py             # Leave balances, requests & calendar endpoints
│   │   ├── documents_router.py          # HITL Document Polisher upload/stream/export routes
│   │   ├── notifications_router.py      # In-app notification feed & read-state routes
│   │   ├── ops_router.py                # Logs, analytics & observability endpoints
│   │   ├── webhooks.py                  # Secret-verified Jira Cloud webhook endpoint
│   │   └── schemas.py                   # Pydantic request/response contracts
│   ├── evals/
│   │   ├── golden_kb_eval.json          # 20 retrieval + typo, OOB, routing & multi-turn cases
│   │   ├── promote_feedback.py          # Feedback-to-eval promotion helper
│   │   ├── promoted_feedback_evals.jsonl  # Runtime promoted dislikes inbox (gitignored / EFS)
│   │   └── run_evals.py                 # Offline RAG, routing & regression evaluation runner
│   ├── data/
│   │   ├── kb_docs/                     # Versioned enterprise Markdown policies & runbooks
│   │   ├── chroma_db/                   # Runtime ChromaDB vector store (gitignored / EFS)
│   │   └── sqlite-db/                   # Runtime App DB & LangGraph checkpoints (gitignored / EFS)
│   ├── logs/                            # Runtime daily structured JSONL logs (gitignored / EFS)
│   ├── src/
│   │   ├── agents/
│   │   │   ├── __init__.py              # Re-exports build_assistant_graph & checkpointer
│   │   │   ├── main_graph.py            # StateGraph wiring & SQLite checkpointer
│   │   │   ├── nodes.py                 # Thin orchestrator delegating guards, routing & flows
│   │   │   ├── intent_router.py         # Structured Pydantic intent classifier
│   │   │   ├── flows/                   # Modular deterministic workflow handlers
│   │   │   │   ├── __init__.py
│   │   │   │   ├── guards.py            # Pre-LLM RBAC gate, follow-up guard, Mail MCP gate, fast-paths & tool guardrails
│   │   │   │   ├── ticket_completion.py # Verified ticket completion ('Done') flow
│   │   │   │   ├── ticket_lookup.py     # Assigned tickets & employee lookup flows
│   │   │   │   ├── ticket_creation.py   # Guided escalation, direct ticket & KB-first check
│   │   │   │   └── kb_search.py         # Standalone hybrid KB search handler w/ 0.55 filter
│   │   │   ├── helpers.py               # Intent classifiers, build_agent_messages, extract_token_usage & summarizer
│   │   │   └── prompts/
│   │   │       ├── __init__.py
│   │   │       └── system_prompts.py    # Versioned system & summary prompts
│   │   ├── client/
│   │   │   ├── jira_client.py           # Jira Cloud REST API client & transitions
│   │   │   └── mail_mcp_client.py       # Client for Mail MCP Server (:8001)
│   │   ├── tools/
│   │   │   ├── __init__.py              # Re-exports TOOLS, schemas & helpers
│   │   │   ├── triage_helpers.py        # Keyword triage & LLM subject/desc synthesis
│   │   │   ├── kb_tools.py              # Hybrid KB search tool
│   │   │   ├── employee_tools.py        # Employee directory lookup tool
│   │   │   ├── ticket_tools.py          # Ticket lookup, create & Done transition tools
│   │   │   ├── self_service_tools.py    # Leave submission, balance checks & HR self-service
│   │   │   ├── approval_tool.py         # Manager approval decision tool (RBAC-guarded)
│   │   │   ├── lifecycle_tool.py        # Onboarding/offboarding tool w/ injected triggered_by audit ID
│   │   │   ├── email_tools.py           # Employee-to-employee email tool (Mail MCP)
│   │   │   └── doc_tools.py             # Document polisher tool
│   │   ├── batch/
│   │   │   ├── batch_assigner.py        # Background workload-aware ticket dispatch worker
│   │   │   ├── sla_monitor.py           # SLA warning/breach detection & alerting sweep
│   │   │   └── worker.py                # Standalone single-instance worker CLI
│   │   ├── config/
│   │   │   └── config.py                # Settings, BACKEND_DIR path resolution & env config
│   │   ├── database/
│   │   │   ├── db.py                    # Re-export facade & backward-compatible entry point
│   │   │   ├── connection.py            # SQLite connection & transaction context manager
│   │   │   ├── schema.py                # Table creation, foreign keys & seed data
│   │   │   ├── employees.py             # Employee directory & shift/role queries
│   │   │   ├── tickets.py               # Ticket CRUD, transitions & SLA updates
│   │   │   ├── approvals.py             # Approval request CRUD & decision persistence
│   │   │   ├── leaves.py                # Business days, overlap checks, pending days & atomic deduction
│   │   │   ├── notifications.py         # Notification persistence & read-state queries
│   │   │   ├── telemetry.py             # Telemetry event recording & log queries
│   │   │   ├── documents.py             # Document Polisher job audit log persistence
│   │   │   ├── feedback.py              # User message feedback CRUD & eval promotion flag
│   │   │   ├── jira_sync.py             # Atomic BEGIN IMMEDIATE Jira webhook sync
│   │   │   └── analytics.py             # Ops, SLA compliance & telemetry aggregations
│   │   ├── knowledge/
│   │   │   ├── kb_ingestion.py          # ChromaDB + BM25 hybrid RAG & SHA-256 manifest sync
│   │   │   └── kb_viewer.py             # Local Markdown policy reader
│   │   ├── logging/
│   │   │   └── logger.py                # Structured JSONL + SQLite telemetry logger
│   │   ├── model/
│   │   │   ├── llm_factory.py           # Multi-provider fallback chain & circuit breakers
│   │   │   └── state.py                 # LangGraph state definition
│   │   ├── security/
│   │   │   ├── auth.py                  # JWT authentication & RBAC dependencies
│   │   │   └── pii_guard.py             # Reversible PII redaction guardrail
│   │   ├── workflows/
│   │   │   ├── approval_service.py      # Manager approval chain & atomic leave resolution
│   │   │   ├── lifecycle_service.py     # Onboarding/offboarding ticket fan-out workflow
│   │   │   ├── doc_io.py                # .md / .txt / .docx parsing & export
│   │   │   └── doc_refiner.py           # HITL Plan→Execute→Review→Judge→Grounding subgraph
│   │   └── graph.py                     # Backward-compatible re-export shim
│   ├── tests/
│   │   ├── conftest.py                  # Shared offline pytest fixtures
│   │   ├── unit/                        # Fast unit tests (RBAC, SLA, approvals, PII, leave norm, etc.)
│   │   └── integration/                 # FastAPI, SQLite, leave management & hybrid RAG tests
│   ├── mail_mcp_server.py               # FastMCP Streamable HTTP SMTP email server (:8001)
│   ├── Dockerfile.mail-mcp              # Mail MCP container image (binds 0.0.0.0:8001)
│   ├── Dockerfile                       # Backend container image
│   └── requirements.txt                 # Python dependencies
├── frontend/
│   ├── src/
│   │   ├── App.tsx                      # Thin shell: layout, routing & shared state
│   │   ├── components/
│   │   │   ├── Sidebar.tsx              # Navigation rail, user profile & service status
│   │   │   ├── EmployeeAvatar.tsx       # Reusable employee avatar badge
│   │   │   ├── LoginView.tsx            # JWT login view
│   │   │   ├── ChatTab.tsx              # Ops Assistant chat & vertical node-trace viewer
│   │   │   ├── TicketsTab.tsx           # Tickets dashboard table
│   │   │   ├── ApprovalsTab.tsx         # Manager approvals queue (approve/reject)
│   │   │   ├── LeavesTab.tsx            # Employee leave balances & requests view
│   │   │   ├── PolisherTab.tsx          # HITL Document Polisher UI
│   │   │   ├── LogsTab.tsx              # Searchable telemetry log viewer + analytics
│   │   │   ├── NotificationBell.tsx     # In-app notification popover & read toggles
│   │   │   ├── FeedbackReviewPanel.tsx  # RBAC-scoped feedback review & Promote to Eval UI
│   │   │   ├── AnalyticsCards.tsx       # Summary KPI cards for ops/SLA/approvals
│   │   │   ├── KbDocDrawer.tsx          # Slide-over Markdown policy viewer
│   │   │   └── ObservabilityDashboard.tsx  # Recharts KPIs, Tool/Token/Cost & Process charts
│   │   ├── lib/
│   │   │   ├── http.ts                  # Shared fetch wrapper & auth header injection
│   │   │   ├── auth.ts                  # Auth & session API helpers
│   │   │   ├── chat.ts                  # Chat & NDJSON streaming API helpers
│   │   │   ├── tickets.ts               # Tickets API helpers
│   │   │   ├── approvals.ts             # Approvals API helpers
│   │   │   ├── leaves.ts                # Leaves API helpers
│   │   │   ├── notifications.ts         # Notifications API helpers
│   │   │   ├── ops.ts                   # Logs, analytics & feedback API helpers
│   │   │   └── quickActions.ts          # Chat quick-action prompt definitions
│   │   ├── index.css                    # Tailwind CSS entry
│   │   └── main.tsx                     # React root mount
│   ├── Dockerfile                       # Multi-stage Node 20 build -> Nginx Alpine image
│   ├── nginx.conf                       # SPA routing & /api/* reverse proxy config
│   ├── package.json                     # React, Vite, Tailwind, Lucide & Recharts deps
│   └── vite.config.ts                   # Vite dev proxy & vendor chunk splitting
├── docs/
│   ├── SYSTEM_DESIGN.md                 # Deep-dive architecture specification
│   └── AWS_DEPLOYMENT_PLAN.md           # Production deployment plan for AWS ECS Fargate
├── sample_docs/                         # Ready-to-test drafts for the Document Polisher
├── .github/workflows/                   # CI & deployment workflows (ci.yml, deploy-ecs.yml)
├── .dockerignore                        # Docker build context exclusions
├── .env.example                         # Environment variable template
├── docker-compose.yml                   # One-command local parity stack
└── README.md
```

> **Committed vs. Runtime Data:** `backend/data/kb_docs/` and `sample_docs/` are versioned source assets. `backend/data/chroma_db/`, `backend/data/sqlite-db/`, `backend/logs/`, and `backend/evals/promoted_feedback_evals.jsonl` are generated at runtime (gitignored locally and mounted on persistent volumes in production).

---

## 🧪 Try It With Sample Docs

Test the **Document Polisher** right away using the bundled drafts:

- `sample_docs/sample_incident_postmortem_draft.md`
- `sample_docs/sample_hr_payroll_request.txt`
- `sample_docs/sample_onboarding_sop_draft.docx`

---

## 🚀 Quick Start

### 1. Clone & Configure Environment (`.env`)

Copy `.env.example` to `.env` in the project root and fill in your keys:

```bash
cp .env.example .env
```

```env
# --- LLM Providers (at least one recommended; falls back automatically) ---
OPENAI_API_KEY=sk-...
GOOGLE_API_KEY=...
ENABLE_OLLAMA_FALLBACK=true
OLLAMA_MODEL=llama3.2

# --- Jira Cloud Integration (optional; runs in local SQLite mode if unset) ---
JIRA_ENABLED=false
JIRA_BASE_URL=https://your-domain.atlassian.net
JIRA_EMAIL=you@company.com
JIRA_API_TOKEN=your_jira_api_token
JIRA_WEBHOOK_SECRET=your_jira_webhook_secret
JIRA_IT_PROJECT_KEY=CORPIT
JIRA_HR_PROJECT_KEY=CORPHR

# --- Background Worker & Storage (resolved relative to backend/) ---
ENABLE_EMBEDDED_BATCH_WORKER=true
BATCH_INTERVAL_SECONDS=120
DB_PATH=data/sqlite-db/it_ops.db
CHECKPOINT_DB_PATH=data/sqlite-db/checkpoints.db
CHROMA_PATH=data/chroma_db
KB_DOCS_DIR=data/kb_docs
LOG_DIR=logs

# --- Authentication (JWT) ---
JWT_SECRET_KEY=replace-with-a-long-random-string
JWT_EXPIRE_MINUTES=480
DEFAULT_DEMO_PASSWORD=ChangeMe123!

# --- Mail MCP Sidecar (optional SMTP email notifications) ---
MAIL_ENABLED=false
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USERNAME=your-nexusops-bot@gmail.com
SMTP_PASSWORD=your-16-char-app-password
SMTP_FROM_NAME=NexusOps AI (No-Reply)
SMTP_FROM_EMAIL=
MAIL_MCP_URL=http://127.0.0.1:8001/mcp

# --- Observability (optional) ---
LANGSMITH_TRACING=false
LANGSMITH_API_KEY=...
LANGSMITH_PROJECT=it-ops-assistant
```

> **Note:** On first boot, the FastAPI backend automatically initializes SQLite (`backend/data/sqlite-db/`), seeds sample employees, and indexes all Markdown policies in `backend/data/kb_docs/` into ChromaDB.

### 2. Local Setup (FastAPI + Mail MCP + React)

```bash
# Terminal 1: FastAPI backend (http://127.0.0.1:8000)
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r backend/requirements.txt
PYTHONPATH=backend uvicorn api.main:app --reload --port 8000

# Terminal 2 (optional): Mail MCP Server (http://127.0.0.1:8001/mcp)
# Required only when MAIL_ENABLED=true
source .venv/bin/activate   # Windows: .venv\Scripts\activate
python backend/mail_mcp_server.py

# Terminal 3: React + Vite frontend (http://localhost:5173)
cd frontend
npm install
npm run dev
```

*(If running with `ENABLE_EMBEDDED_BATCH_WORKER=false`, start the standalone worker in a third terminal: `PYTHONPATH=backend python -m src.batch.worker`.)*

### 3. Docker Setup (Recommended: Docker Compose)

Run from the **repository root** so `backend/data/kb_docs/` stays in the build context. This starts all three containers (`nexusops-mail-mcp`, `nexusops-api`, and `nexusops-ui`) together:

```bash
docker compose up --build
```

<details>
<summary><b>Manual Docker Build & Run (optional)</b></summary>

```bash
# Build images
# Run api from the repo root so backend/data/kb_docs/ is in context
docker build -f backend/Dockerfile -t nexusops-api .
docker build -f backend/Dockerfile.mail-mcp -t nexusops-mail-mcp backend/
docker build -f frontend/Dockerfile -t nexusops-ui frontend/

# Run containers
docker run -d --name nexusops-mail-mcp --env-file .env -p 8001:8001 nexusops-mail-mcp
docker run -d --name nexusops-api --env-file .env -p 8000:8000 nexusops-api
docker run -d --name nexusops-ui -p 80:80 nexusops-ui
```
</details>

---

## Testing & Evaluation

NexusOps-AI includes an offline, zero-cost unit/integration test suite plus a Hybrid RAG retrieval, routing, and regression evaluation harness so regressions can be caught without calling live LLM or Jira APIs.

### Running Tests & Evals

```bash
# Run from inside backend/ (recommended)
cd backend
PYTHONPATH=. python3 -m pytest tests/unit -v
PYTHONPATH=. python3 -m pytest tests/integration -v
LANGCHAIN_TRACING_V2=false PYTHONPATH=. python3 evals/run_evals.py

# Or from the repository root
PYTHONPATH=backend .venv/bin/python -m pytest backend/tests -v
LANGCHAIN_TRACING_V2=false PYTHONPATH=backend .venv/bin/python backend/evals/run_evals.py
```

### Latest Offline Eval Benchmarks (`backend/evals/run_evals.py`)

| Eval Suite | Cases | Result | Key Metrics |
| :--- | :--- | :--- | :--- |
| **Hybrid RAG Retrieval (`top_k=3`)** | 20 (incl. typo cases) | **20 / 20 PASS** | `Hit@3 = 1.0`, `MRR = 0.9167` |
| **Routing / KB-Bypass Eval** | 10 (incl. typos, lifecycle & approvals) | **10 / 10 PASS** | `Pass Rate = 1.0` |
| **Ticket & Out-of-KB Regression Eval** | 2 (context-pollution & no-double-confirm) | **2 / 2 PASS** | `Pass Rate = 1.0` |

### Test Coverage (`backend/tests/`)

| File | Scope |
| :--- | :--- |
| `backend/tests/integration/test_assistant.py` | Department ticket prefixes (`CORPIT-`/`CORPHR-`), triage routing, hybrid KB grounding, ownership guard + `In Progress → Done`, and FastAPI smoke tests |
| `backend/tests/integration/test_leave_management.py` | Weekend-aware business days, overlap blocking (`PENDING`/`APPROVED`), pending-balance tracking & over-commit blocking, and atomic deduction on manager approval |
| `backend/tests/unit/test_rbac_guards.py` | RBAC guards on lifecycle/approvals/logs/analytics, anti-spoofing (`approver_id`/`employee_id`), and multi-turn self-service KB-bypass |
| `backend/tests/unit/test_approval_chain.py` | Approval workflow authorization, `APPROVED`/`REJECTED` transitions, and ticket creation for non-leave requests |
| `backend/tests/unit/test_lifecycle_workflow.py` | Onboarding & offboarding ticket fan-out (`CORPIT-*`/`CORPHR-*`) and email notification dispatch |
| `backend/tests/unit/test_leave_single_day_normalization.py` | Single-day leave `end_date` normalization and session-bound `employee_id` enforcement |
| `backend/tests/unit/test_ops_analytics.py` | Ticket, SLA breach/compliance, and approval summary aggregations |
| `backend/tests/unit/test_sla_monitor.py` | SLA warning/breach detection and idempotent no-duplicate alert sweeps |
| `backend/tests/unit/test_email_tool.py` | Employee email validation, `reply_to` handling, and `on_behalf_of` footer |
| `backend/tests/unit/test_pii_guard.py` | Reversible PII redaction/restoration and placeholder reuse |
| `backend/tests/unit/test_batch_assigner.py` | Workload-aware agent selection tie-breaking and offline SQLite assignment sweeps |
| `backend/tests/unit/test_doc_refiner.py` | `.md`/`.txt` I/O, protected tokens, JSON fence parsing, and Judge/HITL routing |
| `backend/tests/unit/test_jira_and_llm.py` | Offline Jira skip mode, project key resolution, LLM fallback chain, and circuit breaker wrapper |

---

## 📖 Documentation Map

| File | Purpose |
| :--- | :--- |
| `docs/SYSTEM_DESIGN.md` | Architecture, node-level streaming, feedback-to-eval loop, bidirectional Jira webhook sync, leave & approval workflows, Document Polisher design, PII guardrails, and circuit breakers |
| `docs/AWS_DEPLOYMENT_PLAN.md` | Production deployment plan for AWS ECS Fargate (FastAPI + Mail MCP sidecar + React/Nginx + EFS) |