# IT Helpdesk with AI Triage & RAG Knowledge Base

Service desk web application built with **FastAPI**, **Jinja2 + Bootstrap 5**, **SQLAlchemy 2.0**, and **PostgreSQL 16 + pgvector**.  
Incoming tickets are automatically vectorized, matched against historical resolutions using cosine similarity (RAG), classified by category/priority in a single structured LLM call, and presented as self-service instructions before reaching human technicians.

## Architecture (3-Layer + Strategy/Adapter AI)

```text
app/
├── core/            # Profile-based settings (.env), SQLAlchemy engine, bcrypt password hashing
├── models/          # SQLAlchemy ORM entities (User, Category, Ticket, Comment) & English enums
├── schemas/         # Pydantic input contracts & AIAnalysisResult structured output schema
├── repositories/    # Pure SQL / pgvector cosine similarity data-access layer
├── services/        # Business logic (AuthService, TicketService, AdminService)
│   └── ai/          # AIProvider ABC + OllamaProvider, OpenAIProvider, factory
└── presentation/    # FastAPI routers, RBAC dependencies, Jinja2 templates + _i18n.html (PL UI)
```

Key architectural properties:
- **Zero-cycle 3-layer separation:** `presentation -> services -> repositories -> models`.
- **Dual isolated databases in one PostgreSQL container:**
  - `AI_PROVIDER=ollama` → `helpdesk_ollama` (`Vector(768)`, local Ollama DEV profile)
  - `AI_PROVIDER=openai` → `helpdesk_openai` (`Vector(1536)`, OpenAI DEMO profile)
  - `AI_PROVIDER=disabled` → graceful fallback without AI calls (`ai_fallback_used=True`)
- **Backend/UI language separation:** all backend code, domain enums, and message codes are in English; Polish UI labels and message translations live exclusively in `app/presentation/templates/_i18n.html`.

## Prerequisites

- Python **3.11+**
- Docker & Docker Compose
- **DEV mode:** local [Ollama](https://ollama.com/) with `nomic-embed-text` and `llama3.2:3b` (or `qwen2.5:7b`)
- **DEMO mode:** OpenAI API key (`gpt-4o-mini` + `text-embedding-3-small`)

## Quick Start

### 1. Configure Environment
```powershell
Copy-Item .env.example .env
```
Update `.env` if your PostgreSQL container port is mapped to `5433` (matching `docker-compose.yml`):
```env
OLLAMA_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5433/helpdesk_ollama
OPENAI_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5433/helpdesk_openai
```

### 2. Start PostgreSQL 16 + pgvector
```powershell
docker compose up -d
```
On initial startup, `docker/init-dbs.sql` creates both `helpdesk_ollama` and `helpdesk_openai` with the `vector` extension enabled.

### 3. Install Python Dependencies
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

### 4. Pull Ollama Models (DEV Profile)
```powershell
ollama pull nomic-embed-text
ollama pull llama3.2:3b
```

### 5. Seed Active Database (3 Accounts, 5 Categories, 12 RAG Tickets)
```powershell
python -m scripts.seed
```
The script is idempotent — re-running it never duplicates data and automatically backfills missing embeddings once an AI provider is online.

### 6. Run the Web Server
```powershell
uvicorn app.main:app --reload --port 8001
```
Open **`http://127.0.0.1:8001/login`** (health status: `http://127.0.0.1:8001/health`).

## Default Test Accounts

| Role | Email | Password |
| :--- | :--- | :--- |
| Administrator | `admin@helpdesk.local` | `Admin123!` |
| Technician | `serwisant@helpdesk.local` | `Serwis123!` |
| Reporter | `jan.kowalski@helpdesk.local` | `User123!` |

## Switching to OpenAI Demo Profile

1. Set `AI_PROVIDER=openai`, `AI_TIMEOUT_SECONDS=4.0`, and your `OPENAI_API_KEY` in `.env`.
2. Seed the clean OpenAI database (`helpdesk_openai`, 1536 dims):
   ```powershell
   python -m scripts.seed
   ```
3. Restart `uvicorn`.

## 4 Key Demo Verification Scenarios

1. **AI + RAG self-service:** Log in as Reporter (`jan.kowalski@helpdesk.local`), submit a VPN certificate disconnect issue on `/tickets/new` → observe AI classification, RAG reference (`#id`), and click *„Pomogło — zamknij zgłoszenie”* (`RESOLVED_BY_AI`).
2. **Escalation, comments & RAG indexing:** Submit another ticket, click *„Przekaż do serwisu”*, log in as Technician (`serwisant@helpdesk.local`), assign the ticket, add a comment, and resolve it with *„Zapisz w bazie wiedzy RAG”* checked.
3. **Graceful AI fallback:** Stop Ollama or set `AI_PROVIDER=disabled` in `.env`, restart server, and create a ticket → ticket saves cleanly with `ai_fallback_used=True`, manual/default category (`Inne`), and warning banner.
4. **Admin account blocking:** Log in as Admin (`admin@helpdesk.local`), block `jan.kowalski@helpdesk.local` on `/admin/users`, then verify login is rejected with HTTP `403`.
