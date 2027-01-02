# System Design Specification — NexusOps-AI

## 1. Architectural Overview

**NexusOps** enforces a strict separation of concerns between the presentation layer (`frontend/`) and the agentic orchestration, persistence, and background dispatch layers (`backend/`). All client interactions occur over REST JSON and NDJSON node-trace streams.

    +-------------------------------------------------------------------+
    |             React + Vite + Nginx UI Layer (frontend/)             |
    | Sidebar | Login | Chat | Tickets | Approvals | Leaves | Polisher  |
    | NotificationBell | FeedbackReviewPanel | ObservabilityDashboard   |
    +---------------------------------+---------------------------------+
                                      | REST JSON & NDJSON Node Streams
                                      v
    +-------------------------------------------------------------------+
    |       FastAPI Gateway & Routers (backend/api/*_router.py)         |
    | main | deps | auth | chat | tickets | approvals | leaves | docs    |
    | notifications | ops | webhooks | schemas                          |
    +--------+------------------------+------------------------+--------+
             |                        |                        |
             v                        v                        v
    +------------------+   +--------------------+   +-------------------+
    | Main LangGraph   |   | Workflows:         |   | Background Jobs:  |
    | Assistant Graph  |   | Doc Refiner (HITL) |   | Batch Assigner &  |
    | (SqliteSaver)    |   | Approval/Lifecycle |   | SLA Monitor       |
    +--------+---------+   +---------+----------+   +---------+---------+
             |                       |                        |
             +-----------+-----------+------------------------+
                         |
                         v
    +-------------------------------------------------------------------+
    |               Persistence & External Integrations                 |
    |  SQLite (backend/data/sqlite-db/) | ChromaDB + BM25 | JIRA Client |
    |  Mail MCP Client --> Mail MCP Server (backend/mail_mcp_server.py) |
    +-------------------------------------------------------------------+

### Layer Responsibilities

| Layer | Directory / Entry Point | Primary Responsibility |
| :--- | :--- | :--- |
| **Presentation** | `frontend/src/App.tsx`, `frontend/src/components/{Sidebar,EmployeeAvatar,LoginView,ChatTab,TicketsTab,ApprovalsTab,LeavesTab,PolisherTab,LogsTab,NotificationBell,FeedbackReviewPanel,AnalyticsCards,KbDocDrawer,ObservabilityDashboard}.tsx`, `frontend/src/lib/{http,auth,chat,tickets,approvals,leaves,notifications,ops,quickActions}.ts` | Renders auth view, navigation sidebar, modular tab dashboards (incl. Leaves, Approvals queue, NotificationBell & Feedback review panel), KPI cards, slide-over KB policy viewer, Recharts observability analytics, and modular API clients. |
| **API Gateway** | `backend/api/{main,deps,auth_router,chat_router,tickets_router,approvals_router,leaves_router,documents_router,notifications_router,ops_router,webhooks,schemas}.py` | Composes modular FastAPI routers, validates Pydantic contracts, enforces JWT/RBAC dependencies, verifies inbound Jira Cloud webhook signatures (`X-Hub-Signature` / `X-Jira-Webhook-Secret` / `?token=`), manages app lifespan startup, and streams NDJSON node updates. |
| **Orchestration** | `backend/src/agents/` (incl. `flows/`), `backend/src/tools/`, `backend/src/workflows/` | Executes stateful LangGraph workflows with checkpointing, memory compression, semantic intent routing, intent-scoped tool binding, modular deterministic flow handlers, approval chains, lifecycle fan-out, and HITL interrupts. |
| **External Clients** | `backend/src/client/jira_client.py`, `backend/src/client/mail_mcp_client.py` | Encapsulates outbound Jira Cloud REST API calls/transitions and communication with the Mail MCP Server. |
| **Background Jobs** | `backend/src/batch/{batch_assigner,sla_monitor,worker}.py` | Periodically routes unassigned `Open` tickets to working specialists and runs idempotent SLA warning/breach alert sweeps. |
| **Knowledge & DB** | `backend/src/knowledge/`, `backend/src/database/{db,connection,schema,employees,tickets,approvals,leaves,notifications,telemetry,documents,feedback,analytics,jira_sync}.py` | Modular SQLite persistence layer (connection pooling, schema, employees, tickets, approvals, leave accounting, notifications, telemetry events, document jobs, user feedback, analytics, atomic Jira webhook sync) behind a `db.py` facade, plus hybrid vector + lexical search over Markdown policies. |
| **MCP Integrations** | `backend/mail_mcp_server.py`, `backend/Dockerfile.mail-mcp` | Standalone FastMCP Streamable HTTP server (`0.0.0.0:8001`) handling SMTP/API email dispatch. |
| **Security & Resilience** | `backend/src/security/{auth.py,pii_guard.py}`, `backend/src/model/` | Handles JWT authentication, RBAC guards, reversible PII redaction, multi-provider LLM fallbacks, and circuit breakers. |

---

## 2. Core Workflows & State Machines

### 2.1 Main Conversational & Triage Graph (`backend/src/agents/`)

The main assistant is organized into a modular package with a backward-compatible re-export shim at `backend/src/graph.py`:
* `main_graph.py` — Wires the `StateGraph` and SQLite checkpointer (`build_assistant_graph`, `create_sqlite_checkpointer`).
* `intent_router.py` — Structured Pydantic intent classifier (`policy_lookup`, `incident_report`, `self_service`, `lifecycle_action`, `approval_action`, `email_send`).
* `nodes.py` — Thin orchestrator exporting `context_and_intent_node`, `agent_decision_node`, and `record_tool_events_node`; delegates all confirmation guards, pre-LLM RBAC checks, follow-up detection, and post-LLM tool guardrails to `flows/guards.py`, and delegates prompt assembly/PII redaction and token extraction to `helpers.py`.
* `flows/` — Modular deterministic workflow handlers:
  * `guards.py` — Centralizes safety, fast-path, and routing guards:
    * `handle_empty_approvals_fast_path` — Short-circuits empty `list_approvals` tool returns without an extra LLM call.
    * `handle_duplicate_email_confirmation` / `handle_email_cancellation` — Guards against duplicate `"yes"` sends and handles `"no"`/`"cancel"` email aborts.
    * `handle_mail_disabled_gate` — Blocks email flows early when `settings.mail_enabled` is `False` while preserving drafts.
    * `handle_lifecycle_rbac_precheck` — Blocks non-HR/non-Admin onboarding/offboarding requests **before** LLM invocation.
    * `is_reply_to_assistant_question` — Generic multi-turn follow-up detector; suppresses broad heuristics (`handle_direct_ticket_request`, `handle_kb_search`) and binds the full `TOOLS` set when answering open assistant questions while yielding to explicit command pivots.
    * `apply_tool_guardrails` — Post-LLM defense-in-depth enforcing HR/Admin and Manager RBAC, deduplicating `create_ticket` alongside `trigger_lifecycle_workflow`, normalizing single-day leave `end_date`, and deterministically injecting authenticated session IDs (`triggered_by`, `approver_id`, `employee_id`).
  * `ticket_completion.py` — Verified ticket completion (`Done`) workflow.
  * `ticket_lookup.py` — Assigned tickets lookup and employee profile lookup.
  * `ticket_creation.py` — Guided escalation, direct ticket creation, and KB-first check (`check_kb_before_ticket` with `min_hybrid_score=0.55` relevance filtering and `kb_checked` loop guard).
  * `kb_search.py` — Standalone hybrid KB search handler for issue and policy queries with relevance filtering (`_filter_relevant_kb_articles`).
* `helpers.py` — Pure helpers including intent classifiers, `_filter_relevant_kb_articles`, `build_agent_messages`, `extract_token_usage`, ID extractors, KB response formatting, step tracing, and history summarization.
* `prompts/system_prompts.py` — Versioned `SYSTEM_PROMPT` and `SUMMARY_SYSTEM_PROMPT`.

**Key Mechanics:**
* **State (`AssistantState`):** Tracks `messages`, `employee_id`, `employee_profile`, `pending_escalation`, `pending_completion`, `pending_assigned_lookup`, `conversation_summary`, `tool_events`, `token_usage_log`, `flow_steps`, and `last_intent`.
* **Checkpointing:** Backed by `SqliteSaver` (`backend/data/sqlite-db/checkpoints.db`) keyed by `thread_id`.
* **Memory Compression:** Once conversation history exceeds `SUMMARIZE_THRESHOLD = 20` messages, older turns are incrementally compressed into `conversation_summary` while keeping the most recent `KEEP_RECENT_MESSAGES = 5` verbatim.
* **Latency & Token Optimizations:**
  * **Intent-Scoped Tool Binding:** `INTENT_TOOL_MAP` and `_select_tools_for_intent()` bind only the relevant tool schemas for the classified intent (`approval_action`, `self_service`, `lifecycle_action`, `email_send`) unless `is_followup_reply` requires the full `TOOLS` set.
  * **Deterministic Post-Tool Fast-Path:** When `list_approvals` returns an empty list on a post-tool return, `agent_decision_node` responds directly (`"You currently have no pending approvals."`) without issuing a second LLM call.
  * **Node-Level Streaming (`Option B`):** `chat_router.py` exposes `POST /api/v1/chat/stream` using `stream_mode="updates"` to emit clean NDJSON node-transition events (`start` → `node` → `completed` / `error`) rendered as a vertical pulse timeline in `ChatTab.tsx`, avoiding token-level Markdown jitter.
* **Deterministic Guardrails:**
  * **RBAC & Anti-Spoofing:** Blocks non-HR/non-admin users from lifecycle workflows before and after LLM invocation, blocks non-managers from `decide_approval`, `/logs`, `/feedback`, and `/analytics/summary`, and overwrites spoofed `triggered_by`, `approver_id`, and `employee_id` arguments with the authenticated session identity.
  * **Self-Service KB Bypass:** Multi-turn follow-ups and direct self-service, lifecycle, and approval actions bypass `handle_kb_search` so policy docs cannot hijack active workflows.
  * **Multi-Turn Context-Pollution Guard:** `handle_direct_ticket_request()` only reuses a prior human message as ticket context when `last_intent == "troubleshooting_yes_no_prompt"`, never after `"policy_lookup_answered"`.
  * **No-Double-Confirmation Escalation:** In `awaiting_description`, `check_kb_before_ticket()` filters candidates with `min_hybrid_score=0.55`; when 0 relevant guides exist, it proceeds straight to `_create_ticket_and_format()` with no extra `YES/NO` prompt.
  * **Mail MCP Gate & Isolation:** Blocks email workflows early when `MAIL_ENABLED=false` and prevents stale pending ticket/lookup states from hijacking active email turns.
  * **Employee Profile Isolation:** Queries for staff details route strictly to SQLite (`employee_lookup`) and bypass ChromaDB vector search.
  * **Completion Precondition & Notifications:** Moving a ticket to `Done` verifies Employee ID association, requires current status `== "In Progress"`, executes the JIRA transition before updating SQLite, and sends deduplicated completion emails via Mail MCP.

### 2.2 Leave Management & Approval Rules (`backend/src/database/leaves.py`, `backend/src/workflows/approval_service.py`)

* **Weekend-Aware Business Days:** All leave requests compute working days strictly Monday–Friday via `count_business_days(start_date, end_date)`.
* **Per-Year Balance Lookup:** Balances are queried for the leave request's target year (`start_date.year`) rather than defaulting to the current calendar year.
* **Overlap Blocking:** `find_overlapping_leave_request()` blocks exact and partial date overlaps (`existing_start <= new_end AND existing_end >= new_start`) across both `PENDING` and `APPROVED` requests.
* **Pending-Balance Accounting:** `get_pending_leave_days()` sums working days across existing `PENDING` requests of the same `(employee_id, year, leave_type)`. New requests are blocked if `working_days > (remaining_days - already_pending_days)`.
* **Atomic Deduction on Approval:** Leave days are deducted atomically inside SQLite only when an authorized manager approves the `LEAVE_REQUEST`, without creating a redundant `CORPHR-*` ticket. Non-leave approvals auto-create the corresponding ticket upon approval.

### 2.3 Modular Tools & Clients (`backend/src/tools/`, `backend/src/client/`)

**Tools (`backend/src/tools/`):**
* `triage_helpers.py` — Keyword-based IT/HR & priority triage, vague-request detection, and LLM-powered subject/description synthesis.
* `kb_tools.py` — `knowledge_search_tool` (`hybrid_kb_search`).
* `employee_tools.py` — `employee_lookup_tool` (SQLite directory lookup).
* `ticket_tools.py` — `ticket_lookup_tool`, `create_ticket_tool`, and `complete_ticket_tool` with Jira enrichment and Mail MCP notifications.
* `self_service_tools.py` — `submit_leave_request_tool`, balance checks, expense claims, and HR letter requests.
* `approval_tool.py` — `decide_approval_tool` for RBAC-guarded manager approvals/rejections.
* `lifecycle_tool.py` — `trigger_lifecycle_workflow_tool` for HR/admin onboarding and offboarding fan-out; accepts an internal `triggered_by` audit ID injected deterministically by `apply_tool_guardrails`.
* `email_tools.py` — `send_employee_email_tool` for user-initiated employee-to-employee emails via Mail MCP.
* `doc_tools.py` — `polish_document_tool` wrapper for the document refiner workflow.

**Clients (`backend/src/client/`):**
* `jira_client.py` — Jira Cloud REST API client for issue creation, lookup, assignment, and status transitions.
* `mail_mcp_client.py` — Client connecting agent workflows to the standalone Mail MCP Server (`backend/mail_mcp_server.py`, port `8001`).

### 2.4 Hybrid Knowledge Retrieval (`backend/src/knowledge/kb_ingestion.py`)

* **Hybrid Scoring:** Combines dense vector similarity (**ChromaDB** cosine space, `alpha = 0.6`) with sparse lexical matching (**BM25**, `1 - alpha = 0.4`).
* **Relevance Thresholding:** `_filter_relevant_kb_articles(..., min_hybrid_score=0.55)` suppresses low-relevance top-k fallback noise on out-of-KB queries.
* **Automatic Startup Sync:** Computes a SHA-256 manifest hash (`.kb_manifest.json`) over all `*.md` files in `backend/data/kb_docs/` and re-indexes on change.
* **Local Grounded Citations:** Citations resolve directly to local Markdown file paths and section anchors rendered in `frontend/src/components/KbDocDrawer.tsx`.

### 2.5 Human-in-the-Loop Document Polisher (`backend/src/workflows/`)

* **`doc_io.py`:** Handles parsing and exporting `.md`, `.txt`, and `.docx` files while preserving structure and formatting.
* **`doc_refiner.py`:** Executes a 6-node stateful LangGraph pipeline (`plan -> human_confirm_plan -> execute -> review -> judge -> grounding`) with real-time NDJSON streaming.

---

## 3. Data Model (`backend/src/database/`)

All relational state is persisted in SQLite (`backend/data/sqlite-db/it_ops.db`) with foreign key enforcement (`PRAGMA foreign_keys = ON`) and transactional context management via `connection.py` and `schema.py`, re-exported through the `db.py` facade.

| Table | Module | Primary Key | Key Columns | Purpose |
| :--- | :--- | :--- | :--- | :--- |
| **`employees`** | `employees.py` | `employee_id` | `full_name`, `email`, `phone_number`, `address`, `department`, `role_title`, `location`, `is_support_agent`, `is_working_today`, `jira_account_id`, `is_admin` | Employee directory, shift availability, RBAC flags, and JIRA account mapping. |
| **`tickets`** | `tickets.py` | `ticket_id` | `employee_id (FK)`, `support_team`, `category`, `priority`, `subject`, `description`, `status` (`Open` -> `In Progress` -> `Done`), `assigned_to (FK)`, `assignment_reason`, `created_at`, `sla_due_at`, `sla_warning_sent_at`, `sla_breach_sent_at`, `jira_issue_key` | Local mirror of IT (`CORPIT-*`) and HR (`CORPHR-*`) support tickets and SLA timestamps. |
| **`pending_approvals`** | `approvals.py` | `approval_id` | `requester_id (FK)`, `approver_id (FK)`, `request_type`, `title`, `justification`, `payload_json`, `status` (`PENDING` -> `APPROVED` / `REJECTED`), `decision_comment`, `created_at` | Stores manager-approval chains (`LEAVE_REQUEST`, `HARDWARE_UPGRADE`, etc.) and feeds overlap & pending-day checks. |
| **`leave_balances`** | `leaves.py` | `(employee_id, year, leave_type)` | `allocated_days`, `used_days`, `remaining_days` | Per-year leave ledger (`CSL`, `PL`). Deducted atomically only when a `LEAVE_REQUEST` is `APPROVED`. |
| **`notifications`** | `notifications.py` | `notification_id` | `recipient_id (FK)`, `category`, `title`, `body`, `read_at`, `created_at` | Stores in-app alerts and read/unread state for `NotificationBell.tsx`. |
| **`document_jobs`** | `documents.py` | `job_id` | `employee_id`, `original_filename`, `input_path`, `output_path`, `tone_target`, `status`, `judge_score`, `grounding_verified`, `revision_count`, `result_json`, `error_message`, `created_at` | Audit log, quality metrics, and file paths for Document Polisher runs. |
| **`message_feedback`** | `feedback.py` | `feedback_id` | `thread_id`, `message_index`, `employee_id`, `user_query`, `assistant_response`, `last_intent`, `rating` (`-1` / `1`), `comment`, `promoted_to_eval`, `created_at` | Stores one thumbs-up/down rating per turn per user (unique index on `(thread_id, message_index, employee_id)`) and tracks promotion to the eval suite. |
| **`telemetry_events`** | `telemetry.py` / `analytics.py` | `id` | `timestamp`, `level`, `logger`, `node`, `employee_id`, `tool`, `latency_ms`, `message` | Indexed structured event storage for cross-platform observability reporting. |

* **`jira_sync.py`** executes atomic inbound Jira Cloud webhook updates using a dedicated autocommit SQLite connection (`isolation_level=None`, `PRAGMA busy_timeout=5000`, `BEGIN IMMEDIATE`) so concurrent webhook deliveries and batch sweeps never collide.
* **`analytics.py`** provides read-only aggregation queries across `tickets`, `pending_approvals`, `telemetry_events`, and SLA compliance metrics for the dashboard.

---

## 4. Security & Resilience

### 4.1 PII Guardrail (`backend/src/security/pii_guard.py`)
All user prompts, uploaded documents, and batch-triage inputs pass through `pii_redactor.redact(...)` before reaching any external LLM. Detected emails, phone numbers, SSN/PAN IDs, card numbers, IPv4 addresses, and API tokens are replaced with reversible placeholders (`<EMAIL_1>`, `<PHONE_1>`, etc.) and restored only after the model responds.

### 4.2 Multi-Provider LLM Fallback (`backend/src/model/llm_factory.py`)
`get_resilient_llm()` builds a LangChain `.with_fallbacks()` chain ordered across configured providers:
1. **Primary:** OpenAI (`max_retries=1`, short timeout)
2. **Secondary:** Google Gemini
3. **Local Safety Net:** Ollama (`llama3.2`)

### 4.3 Circuit Breakers (`backend/src/model/llm_factory.py`)
External network calls use `pybreaker` circuit breakers (`fail_max=3`, `reset_timeout=60`):
* **`jira_api_breaker`:** Protects `tickets_router.py`, `webhooks.py`, and `backend/src/batch/batch_assigner.py` from cascading hangs on `429`/`5xx` JIRA Cloud responses.
* **`primary_llm_breaker`:** Fails fast when the primary LLM provider is degraded, immediately triggering the fallback chain.
* **Local Storage Exclusion:** SQLite and ChromaDB intentionally bypass circuit breakers because local disk calls fail fast with standard exception handling.

---

## 5. Consistency & Observability

* **Two-Phase & Webhook JIRA Synchronization:** Outbound transitions (`batch_assigner.py`, ticket completion) apply JIRA Cloud updates *before* committing to SQLite; inbound board updates flow through `webhooks.py` (`POST /api/v1/webhooks/jira`) with HMAC-SHA256 / token verification and atomic `BEGIN IMMEDIATE` updates (`jira_sync.py`). No-op `no_changes` Jira webhook pings are silently suppressed to keep observability logs clean.
* **Idempotent SLA Alerts:** `sla_monitor.py` tracks warned/breached notifications so repeated sweeps never send duplicate warning or breach emails.
* **Feedback-to-Eval Loop:** Users submit thumbs-up/down ratings via `chat_router.py` (`POST /api/v1/chat/feedback`, persisted in `message_feedback`). Managers/Admins inspect team- or org-scoped feedback via `ops_router.py` (`GET /api/v1/feedback`) in `FeedbackReviewPanel.tsx` and promote disliked responses to the runtime staging dataset (`backend/evals/promoted_feedback_evals.jsonl`, gitignored) via `promote_feedback.py` / `POST /api/v1/feedback/{feedback_id}/promote`.
* **Structured Telemetry & Dashboards:** Every node, tool call, latency measurement, and token count is persisted in indexed SQLite `telemetry_events` (plus JSONL in `backend/logs/`), visualized in `frontend/src/components/ObservabilityDashboard.tsx` and `AnalyticsCards.tsx`, and optionally traced in **LangSmith**.
* **Automated Startup Lifespan:** `backend/api/main.py` initializes SQLite (`init_db()`), syncs ChromaDB policy vectors (`ingest_knowledge_base()`), starts the background batch/SLA scheduler, and compiles the LangGraph checkpointer automatically on boot.