# AWS Production Deployment Plan — NexusOps-AI

This guide outlines how to deploy **NexusOps** (decoupled FastAPI backend + Mail MCP SMTP sidecar + React/Nginx frontend) to **AWS** using **Amazon ECS Fargate**, **Application Load Balancer (ALB)**, **Amazon EFS** (for SQLite, ChromaDB, and logs persistence), **AWS Secrets Manager**, and **Route 53** with HTTPS.

---

## 1. Target AWS Architecture

    Internet Users (HTTPS :443)
            |
            v
    [Route 53 DNS + ACM TLS Certificate]
            |
            v
    [Application Load Balancer (Public Subnets)]
       |-- Path /api/*, /health, /docs*, /openapi.json ---> [ECS Service: nexusops-api]
       |                                                       |-- Container: nexusops-api      (:8000)
       |                                                       |-- Sidecar:   nexusops-mail-mcp (:8001, localhost)
       |-- Default /* (Stateless React + Nginx)         ---> [ECS Service: nexusops-ui  (:80)]
                                                                           |
                                                                  (Browser calls same-origin
                                                                   /api/v1/* routed by ALB)
                                                                           |
                                                      [Amazon EFS Shared Volume: /app/data & /app/logs]

### Why This Architecture Fits NexusOps
1. **Stateful SQLite + ChromaDB Persistence:** Mounting **Amazon EFS** access points at `/app/data` and `/app/logs` ensures SQLite databases (`it_ops.db`, `checkpoints.db`, `doc_refiner_checkpoints.db`), uploaded documents, ChromaDB vector indexes, and daily JSONL audit logs survive container restarts and deployments.
2. **KB Docs Seeding:** `backend/Dockerfile` copies `backend/data/kb_docs/` into `/app/data/kb_docs`. If you mount an empty EFS volume at `/app/data` on first boot, either copy `backend/data/kb_docs/` into EFS once or update `backend/Dockerfile` to copy to `/app/seed_kb_docs/` and set `KB_DOCS_DIR=/app/seed_kb_docs` so the EFS mount never masks your Markdown policy documents.
3. **Single-Worker Consistency:** Run `nexusops-api` with `desiredCount = 1` so SQLite write locks and the embedded background batch assigner thread run safely without duplicate sweeps.
4. **Mail MCP Sidecar Pattern (No Public Port Needed):** Running `nexusops-mail-mcp` as a **sidecar container inside the same ECS task** as `nexusops-api` lets both containers share the `awsvpc` loopback interface. `nexusops-api` calls `MAIL_MCP_URL=http://127.0.0.1:8001/mcp` privately with zero extra ALB rules, service discovery setup, or public exposure.
5. **Stateless React + Nginx Frontend:** Because the React app is compiled to static files and served by Nginx on port `80`, there are no WebSockets and **no ALB sticky sessions** are required. Same-origin `/api/v1/*` calls route cleanly through the ALB (note that `frontend/nginx.conf` proxies `/api/*` for local Docker Compose, while the ALB handles that routing in AWS).

---

## 2. Step-by-Step Deployment Commands

### Step 1: Create ECR Repositories & Push Docker Images

    export AWS_REGION=ap-south-1
    export AWS_ACCOUNT_ID=$(aws sts get-caller-identity --query Account --output text)

    # 1. Create repositories
    aws ecr create-repository --repository-name nexusops-api      --region $AWS_REGION
    aws ecr create-repository --repository-name nexusops-mail-mcp --region $AWS_REGION
    aws ecr create-repository --repository-name nexusops-ui       --region $AWS_REGION

    # 2. Authenticate Docker to ECR
    aws ecr get-login-password --region $AWS_REGION | \
      docker login --username AWS --password-stdin $AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com

    # 3. Build & push AMD64 images (required for ECS Fargate x86_64)
    # Run from the repository root so backend/data/kb_docs/ is in context
    docker buildx build --platform linux/amd64 -f backend/Dockerfile \
      -t $AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/nexusops-api:latest --push .

    # Mail MCP sidecar expects backend/ as the build context
    docker buildx build --platform linux/amd64 -f backend/Dockerfile.mail-mcp \
      -t $AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/nexusops-mail-mcp:latest --push backend/

    docker buildx build --platform linux/amd64 -f frontend/Dockerfile \
      -t $AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/nexusops-ui:latest --push frontend/

### Step 2: Store API Keys & SMTP Credentials in AWS Secrets Manager
Include `OPENAI_API_KEY`, `GOOGLE_API_KEY` (dedicated Gemini Judge & fallback provider), `JIRA_API_TOKEN`, `LANGSMITH_API_KEY`, `JWT_SECRET_KEY`, and `SMTP_PASSWORD`:

    aws secretsmanager create-secret \
      --name nexusops/prod/secrets \
      --region $AWS_REGION \
      --secret-string '{
        "OPENAI_API_KEY": "sk-...",
        "GOOGLE_API_KEY": "AIza...",
        "JIRA_API_TOKEN": "your-jira-token",
        "LANGSMITH_API_KEY": "lsv2_...",
        "JWT_SECRET_KEY": "replace-with-a-long-random-string",
        "SMTP_PASSWORD": "your-16-char-app-password"
      }'

### Step 3: Provision Amazon EFS for `/app/data` and `/app/logs`
1. Create an EFS file system (`nexusops-efs`) in your VPC private subnets with a security group allowing inbound **NFS (TCP 2049)** from the ECS tasks security group.
2. Create two EFS Access Points (or mount subpaths) with POSIX UID/GID `1000:1000`:
   * `/nexusops/data` -> mounted at container path `/app/data`
   * `/nexusops/logs` -> mounted at container path `/app/logs`
3. Ensure `backend/data/kb_docs/` is copied into the EFS `/app/data/kb_docs/` directory on first boot (or set `KB_DOCS_DIR=/app/seed_kb_docs` if seeding outside the mount).

### Step 4: Configure ECS Cluster & Task Definitions
1. Create an ECS Fargate cluster named `nexusops-cluster`.
2. **`nexusops-api` Task Definition (1 vCPU, 2 GB RAM — multi-container task with Mail MCP sidecar):**

   **Container A: `nexusops-api` (Essential: `true`)**
   * Image: `$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/nexusops-api:latest`
   * Port mapping: `8000`
   * EFS Mounts: `/app/data` and `/app/logs`
   * Secrets injected from `nexusops/prod/secrets`: `OPENAI_API_KEY`, `GOOGLE_API_KEY`, `JIRA_API_TOKEN`, `LANGSMITH_API_KEY`, `JWT_SECRET_KEY`
   * Environment variables:
     * `OPENAI_MODEL=gpt-4o-mini`
     * `GEMINI_MODEL=gemini-2.5-flash`
     * `JIRA_ENABLED=true`
     * `JIRA_BASE_URL=https://kamalkantshrivastava.atlassian.net`
     * `JIRA_EMAIL=kamalkantshrivastava@gmail.com`
     * `JIRA_IT_PROJECT_KEY=CORPIT`
     * `JIRA_HR_PROJECT_KEY=CORPHR`
     * `ENABLE_EMBEDDED_BATCH_WORKER=true`
     * `BATCH_INTERVAL_SECONDS=120`
     * `JWT_EXPIRE_MINUTES=480`
     * `DEFAULT_DEMO_PASSWORD=ChangeMe123!`
     * `APP_BASE_URL=https://nexusops.yourdomain.com`
     * `MAIL_ENABLED=true`
     * `MAIL_MCP_URL=http://127.0.0.1:8001/mcp`

   **Container B: `nexusops-mail-mcp` (Sidecar, Essential: `false` so email outages never crash the API)**
   * Image: `$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/nexusops-mail-mcp:latest`
   * Port mapping: `8001` *(internal loopback only; do **not** attach to the ALB)*
   * Secrets injected from `nexusops/prod/secrets`: `SMTP_PASSWORD`
   * Environment variables:
     * `FASTMCP_HOST=0.0.0.0`
     * `FASTMCP_PORT=8001`
     * `MAIL_ENABLED=true`
     * `SMTP_HOST=smtp.gmail.com`
     * `SMTP_PORT=587`
     * `SMTP_USERNAME=your-nexusops-bot@gmail.com`
     * `SMTP_FROM_NAME=NexusOps AI (No-Reply)`
     * `SMTP_FROM_EMAIL=`

   > **Note:** To run without email in AWS, omit Container B and set `MAIL_ENABLED=false` on `nexusops-api`.

3. **`nexusops-ui` Task Definition (0.25 vCPU, 0.5 GB RAM):**
   * Image: `$AWS_ACCOUNT_ID.dkr.ecr.$AWS_REGION.amazonaws.com/nexusops-ui:latest`
   * Port mapping: `80`
   * No backend URL env var needed (`frontend/src/lib/api.ts` defaults to same-origin `/api/v1/*`).

### Step 5: Configure Application Load Balancer (ALB) & HTTPS
1. Create an internet-facing ALB (`nexusops-alb`) in your public subnets with security group allowing **TCP 80** and **TCP 443** from `0.0.0.0/0`.
2. Create two IP-based Target Groups:
   * `tg-nexusops-api`: Port `8000`, health check path `/health` (matches `backend/Dockerfile` `HEALTHCHECK` and ALB listener rule).
   * `tg-nexusops-ui`: Port `80`, health check path `/` (**no stickiness required**).
3. Add HTTPS (`:443`) listener rules (using an **ACM** certificate for your domain):
   * Rule 1: If Path is `/api/*` OR `/health` OR `/docs*` OR `/openapi.json` -> Forward to `tg-nexusops-api`.
   * Default Rule: Forward to `tg-nexusops-ui`.
4. Add an HTTP (`:80`) listener rule redirecting `301` to `HTTPS :443`.

### Step 6: Point Custom Domain in Route 53
1. In **Route 53**, create an **A (Alias)** record (e.g., `nexusops.yourdomain.com`) pointing to `nexusops-alb`.
2. Verify live access:
   * Web App: `https://nexusops.yourdomain.com`
   * API Health: `https://nexusops.yourdomain.com/health`

---

## 3. Estimated Monthly AWS Cost (Capstone / Demo Sizing)
* **ECS Fargate (`nexusops-api` + `nexusops-mail-mcp` sidecar 1 vCPU/2GB + `nexusops-ui` 0.25 vCPU/0.5GB):** ~$31/month (scale `desiredCount` to `0` when not demoing to pay $0 for compute).
* **Application Load Balancer:** ~$16/month.
* **Amazon EFS (< 1 GB):** <$0.50/month.
* **Secrets Manager & ECR:** <$1/month.